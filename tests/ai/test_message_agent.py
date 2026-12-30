"""Regressions for iterative retrieval through the real authenticated answer route."""
import json
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import Flask, jsonify

from server.ai.ai_answers import register_answer
from server.ai.message_agent import answer_with_tools
from server.ai.message_tools import MessageTools
from server.infrastructure.upstream_budget import upstream_budget, upstream_timeout

FILTER = dict(scope="all", target="", start_date=None, end_date=None, direction="either")
READ = dict(**FILTER, query="", order="newest", limit=12, offset=0)


def call(tool_name, **arguments):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_" + tool_name, "type": "function",
         "function": {"name": tool_name, "arguments": json.dumps(arguments)}},
    ]}


def finish(text, refs=(), facts=(), insufficient=False, claim_type=None):
    return {"role": "assistant", "content": json.dumps({
        "insights": [{"claim_type":claim_type or ("message" if refs else "calculation"),
                      "text": text, "source_ids": list(refs), "fact_ids": list(facts)}],
        "insufficient_evidence": insufficient, "clarification": "",
    })}


def row(guid="message", **overrides):
    return {**dict(guid=guid, timestamp="2026-11-03T22:20:00Z", direction="Received",
                   sender="+18015550001", contact_name="Mom", conversation="Family",
                   body="Would you want to move to either of these places?",
                   chat_guid="family-one", chat_kind="group"), **overrides}


def population(rows, total=None):
    return dict(messages=rows, total_count=total if total is not None else len(rows),
                sent=sum(r["direction"] == "Sent" for r in rows),
                received=sum(r["direction"] == "Received" for r in rows))


class MessageAgentTests(unittest.TestCase):
    def client(self, rest, steps, *, allowed=True, date_plan=None, subjects=(), review_result=None,
               subject_action=None,subject_change=None,scope_updates=(),evidence_strategy='investigate'):
        self.payloads = []
        self.review_payloads = []
        responses = iter(steps)
        inferred=list(subjects)
        if not inferred:
            for step in steps:
                for tool in step.get('tool_calls',[]):
                    function=tool['function']; args=json.loads(function['arguments'])
                    if function['name'] in {'find_contact','find_group'}:
                        inferred=[dict(phrase=args['name'],scope='group' if function['name']=='find_group' else 'author',direction='Received')]
                        break
                if inferred:break
        if not subjects:
            for sub in inferred:
                for step in steps:
                    found=False
                    for tool in step.get('tool_calls',[]):
                        args=json.loads(tool['function']['arguments'])
                        if args.get('scope') in {'direct','author','group'}:
                            sub.update(scope=args['scope'],direction=args.get('direction','either'));found=True;break
                    if found:break
        planned_direction=next((json.loads(tool['function']['arguments'])['direction']
            for step in steps for tool in step.get('tool_calls',[])
            if json.loads(tool['function']['arguments']).get('direction') in {'Received','Sent'}),'either')
        original_rest=rest
        def metadata_rest(path,method='GET',params=None):
            if path=='rpc/mm_contact_directory' and any(sub['scope']=='group' for sub in inferred):
                return dict(contacts=[],identity_count=0)
            if path=='rpc/mm_tool_groups' and not any(sub['scope']=='group' for sub in inferred):
                return dict(groups=[],ambiguous=False)
            return original_rest(path,method,params)
        def request_json(url, method, payload, headers):
            name=payload.get('response_format',{}).get('json_schema',{}).get('name')
            data=json.loads(payload['messages'][1]['content'])
            if name=='request_dates':
                value=date_plan or dict(message_dates=None,event_dates=None,clarification='')
            elif name=='research_references':
                value=dict(names=[] if subject_action in {'inherit','rescope'} else [sub['phrase'] for sub in inferred])
            elif name=='research_population':
                available=data['available_subjects']
                wants=bool(inferred) or subject_action in {'inherit','rescope'}
                value=dict(population=('subjects' if available else 'clarify') if wants else 'all',
                           subject_ids=[item['id'] for item in available] if wants else [])
            elif name=='research_global_scope':
                value=dict(direction=planned_direction)
            elif name=='research_evidence_strategy':
                value={'mode':evidence_strategy}
            elif name=='research_subject_scopes':
                value={}
                for i,item in enumerate(data['subjects']):
                    source=inferred[min(i,len(inferred)-1)] if inferred else dict(scope='author',direction='Received')
                    if subject_action=='inherit': source=dict(scope='keep',direction='keep')
                    if subject_action=='rescope': source=scope_updates[i]
                    value[item['id']]=dict(scope={'author':'written_by_person_in_any_chat','direct':'one_to_one_exchange','group':'named_group','keep':'keep'}[source['scope']],
                        direction={'either':'both_sides','Received':'received_from_others','Sent':'sent_by_you','keep':'keep'}[source['direction']])
            else:value=None
            if value is not None:
                return {'choices':[{'message':{'role':'assistant','content':json.dumps(value)}}]}
            if "Verify proposed claims" in payload["messages"][0]["content"]:
                data=json.loads(payload["messages"][1]["content"])
                self.review_payloads.append(payload)
                if not data["target_event_windows"]:
                    message=(review_result(data) if callable(review_result) else review_result) or {"role":"assistant","content":data["proposed_answer"]}
                    return {"choices":[{"message":message}]}
            self.payloads.append(payload)
            return {"choices": [{"message": next(responses)}]}
        app = Flask(__name__)
        register_answer(app, lambda: allowed, metadata_rest, request_json,
                        lambda _: ([[0.0]], 0), lambda stage, exc: (jsonify(error=stage), 503),
                        tool_answer=answer_with_tools)
        return app.test_client()

    def post(self, client, question, **extra):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "synthetic", "MM_AI_TOOL_WORKFLOW": "1"}):
            return client.post("/api/assistant/answer", json={
                "question": question, "timezone": "America/Denver", "consent": True, **extra,
            })

    def directory(self, name="Mom", duplicate=False):
        def contact(number):
            return dict(key="phone:" + number, address="phone:" + number,
                        names=[name], labels=[name], latest="2026-11-03T22:20:00Z")
        contacts = [contact("18015550001")]
        if duplicate:
            contacts.append(contact("18015550002"))
        return dict(contacts=contacts, identity_count=len(contacts))

    def test_moving_investigation_reads_same_thread_preview_then_cites_both(self):
        def rest(path, method, params):
            if path == "rpc/mm_contact_directory":
                return self.directory()
            if path == "rpc/mm_tool_messages":
                self.assertEqual(params["p_scope"], "author")
                self.assertEqual(params["p_identity"], "phone:18015550001")
                return population([row()])
            self.assertEqual(path, "rpc/mm_thread_context")
            self.assertEqual(params["p_anchor_guid"], "message")
            return {"available": True, "messages": [row("link", body="",
                        link_preview_title="Compare Saratoga And SLO")]}
        client = self.client(rest, [
            call("find_contact", name="my mother"),
            call("search_topic", **{**FILTER, "scope": "author", "target": "C1"}, query="moving"),
            call("open_context", source_ids=["M1"]),
            finish("Your mom asked about moving to Saratoga or SLO.", ["M1", "M2"]),
        ])
        result = self.post(client, "Has my mother brought up any places we could relocate?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(len(result.json["sources"]), 2)
        self.assertEqual(result.json["sources"][1]["link_preview_title"], "Compare Saratoga And SLO")
        self.assertEqual(result.json["tool_calls"], 3)
        trace=result.json['search_trace']
        self.assertEqual(trace['subjects'][0]['name'],'Mom')
        self.assertEqual(trace['subjects'][0]['scope'],'author')
        self.assertEqual({r['chat_id'] for r in trace['evidence']},{'family-one'})
        self.assertEqual({r['message_id'] for r in trace['evidence']},{'message','link'})
        self.assertTrue(all(r['cited'] for r in trace['evidence']))
        self.assertNotIn('Compare Saratoga',json.dumps(trace))
        self.assertNotIn('18015550001',json.dumps(trace))
        data = json.loads(self.payloads[-1]["messages"][-1]["content"])
        self.assertIn("Compare Saratoga", data["messages"][0]["link_preview_title"])

    def test_early_november_plan_is_enforced_through_real_answer_route(self):
        plan=dict(message_dates=dict(start_date="2026-11-01",end_date="2026-11-10",
                                     phrase="early November 2026"),event_dates=None,clarification="")
        queried=[]
        def rest(path, method, params):
            if path.endswith("directory"):
                return self.directory()
            if path.endswith("mm_tool_messages"):
                queried.append(params)
                self.assertEqual(params["p_start"],"2026-11-01T06:00:00+00:00")
                self.assertEqual(params["p_end"],"2026-11-11T07:00:00+00:00")
                return population([row()])
            return dict(available=True,messages=[
                row("link",body="",link_preview_title="Compare Saratoga and SLO"),
                row("late",timestamp="2026-11-18T20:00:00Z",body="casita")])
        client=self.client(rest,[
            call("find_contact",name="Mom"),
            call("read_messages",**{**READ,"scope":"author","target":"C1",
                "start_date":"2026-11-18","end_date":"2026-11-22"}),
            call("search_topic",**{**FILTER,"scope":"author","target":"C1"},query="moving"),
            call("open_context",source_ids=["M1"]),
            finish("Your mom asked about Saratoga and SLO.",["M1","M2"]),
        ],date_plan=plan)
        response=self.post(client,"What did my mom say about moving in early November 2026?")
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(len(queried),1)
        self.assertEqual([r["guid"] for r in response.json["sources"]],["message","link"])
        self.assertEqual(response.json["evidence_coverage"]["last_date"],"2026-11-03")
        self.assertIn("2026-11-10",response.json["scope_notice"])
        self.assertEqual(response.json["request_dates"]["message_dates"]["start_date"],"2026-11-01")
        trace=response.json['search_trace']
        self.assertEqual(trace['dates']['message_dates'],dict(start_date='2026-11-01',end_date='2026-11-10'))
        self.assertNotIn('phrase',trace['dates']['message_dates'])
        self.assertTrue(any(event['operation']=='read_messages' and event['status']=='invalid_result' for event in trace['events']))

    def test_invalid_date_plan_does_not_fall_back_to_unbounded_search(self):
        client=self.client(lambda *args:self.fail("Invalid plan reached database"),[],
            date_plan=dict(message_dates=dict(start_date="2026-11-01",end_date="2026-11-10",
                                             phrase="invented date"),event_dates=None,clarification=""))
        response=self.post(client,"Show my messages")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['retrieval_mode'],'date_clarification')
        self.assertIn('What time period',response.json['answer'])
        self.assertFalse(self.payloads)
        self.assertFalse(response.json['sources'])
        self.assertTrue(any(e['operation']=='request_dates' and e['status']=='invalid_result'
                            for e in response.json['search_trace']['events']))

    def test_unresolved_dates_ask_before_retrieving_any_messages(self):
        client=self.client(lambda *args:self.fail("Unresolved dates reached database"),[],
            date_plan=dict(message_dates=None,event_dates=None,clarification="Which year do you mean?"))
        response=self.post(client,"What did Mom say that November?")
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json["retrieval_mode"],"date_clarification")
        self.assertEqual(response.json["sources"],[])
        self.assertFalse(self.payloads)

    def test_database_failure_retains_private_trace_without_exception_or_key_in_logs(self):
        def rest(path,*args):
            raise RuntimeError('SECRET_DATABASE_BODY_AND_KEY')
        client=self.client(rest,[call('read_messages',**READ)])
        with self.assertLogs('server.observability.research_metrics',level='INFO') as logs:
            result=self.post(client,'Show messages about dinner')
        self.assertEqual(result.status_code,503)
        trace=result.json['search_trace']
        self.assertEqual(trace['failure_stage'],'searching')
        self.assertTrue(any(event['operation']=='database' and event['status']=='failed' for event in trace['events']))
        self.assertNotIn('SECRET_DATABASE',json.dumps(result.json))
        self.assertNotIn('search_trace',''.join(logs.output))
        self.assertNotIn('SECRET_DATABASE',''.join(logs.output))

    def test_planned_author_scope_cannot_be_narrowed_to_direct_or_global(self):
        plan=dict(message_dates=dict(start_date="2026-11-01",end_date="2026-11-10",
                                     phrase="early November 2026"),event_dates=None,clarification="")
        def rest(path,method,params):
            if path.endswith('directory'):return self.directory()
            self.assertEqual(params['p_scope'],'author')
            self.assertEqual(params['p_direction'],'Received')
            return population([row()])
        for scope,target in [('direct','C1'),('all','')]:
            client=self.client(rest,[call('read_messages',**{**READ,'scope':scope,'target':target}),
                finish('Your mom asked about moving.',['M1'])],date_plan=plan,
                subjects=[dict(scope='author',phrase='my mom',direction='Received')])
            result=self.post(client,'What did my mom say about moving in early November 2026?')
            self.assertEqual(result.status_code,200,result.json)
            self.assertEqual(result.json['planned_subjects'][0]['scope'],'author')
            self.assertEqual(result.json['sources'][0]['chat_kind'],'group')
            self.assertIn('planned_subjects',self.review_payloads[-1]['messages'][-1]['content'])

    def test_independent_review_reclassifies_source_backed_broad_negative(self):
        client=self.client(lambda *args:population([row()],total=2),[
            call('read_messages',**READ),
            finish('Mom never mentioned moving in this period.',['M1'],['F1'])],
            review_result=finish('Mom never mentioned moving in this period.',['M1'],['F1'],claim_type='absence'))
        result=self.post(client,'What did Mom say about moving?')
        self.assertTrue(result.json['insufficient_evidence'])
        self.assertNotIn('never mentioned',result.json['answer'])
        self.assertEqual(result.json['sources'],[])

    def test_partial_date_window_cannot_prove_absence_for_the_planned_period(self):
        plan=dict(message_dates=dict(start_date="2026-11-01",end_date="2026-11-10",
                                     phrase="early November 2026"),event_dates=None,clarification="")
        def rest(path,method,params):
            return self.directory() if path.endswith('directory') else population([])
        client=self.client(rest,[call('count_messages',**{**FILTER,'scope':'author','target':'C1',
             'start_date':'2026-11-03','end_date':'2026-11-03'},query=''),
             finish('Mom never discussed moving in early November.',facts=['F1'],claim_type='absence')],
             date_plan=plan,subjects=[dict(scope='author',phrase='Mom',direction='Received')])
        result=self.post(client,'What did Mom say in early November 2026?')
        self.assertTrue(result.json['insufficient_evidence'])
        self.assertNotIn('never discussed',result.json['answer'])

    def test_ambiguous_planned_contact_stops_before_investigation(self):
        def rest(path,method,params):
            self.assertTrue(path.endswith('directory'))
            return self.directory('Jordyn',True)
        client=self.client(rest,[],subjects=[dict(scope='direct',phrase='Jordyn',direction='either')])
        result=self.post(client,'Summarize my texts with Jordyn.')
        self.assertEqual(len(result.json['contact_choices']),2)
        self.assertFalse(self.payloads)
        self.assertFalse(self.review_payloads)

    def test_missing_context_does_not_invent_locations(self):
        def rest(path, method, params):
            if path.endswith("directory"):
                return self.directory()
            return population([row()]) if path.endswith("messages") else []
        client = self.client(rest, [
            call("find_contact", name="Mom"),
            call("read_messages", **{**READ, "scope": "author", "target": "C1"}),
            call("open_context", source_ids=["M1"]),
            finish("Your mom asked about moving, but the places could not be verified.", ["M1"], insufficient=True),
        ])
        result = self.post(client, "What were the places Mom was considering?")
        self.assertTrue(result.json["insufficient_evidence"])
        self.assertNotIn("Saratoga", result.json["answer"])

    def test_both_years_use_exact_local_dates_and_received_direction(self):
        for year in (2025, 2026):
            def rest(path, method, params):
                self.assertEqual(params["p_start"], f"{year}-08-15T06:00:00+00:00")
                self.assertEqual(params["p_end"], f"{year}-08-16T06:00:00+00:00")
                self.assertEqual(params["p_direction"], "Received")
                return population([row(timestamp=f"{year}-08-15T12:00:00Z")], 13)
            client = self.client(rest, [
                call("read_messages", **{**READ, "direction": "Received",
                                        "start_date": f"{year}-08-15", "end_date": f"{year}-08-15"}),
                finish("There are 13 synced received messages.", ["M1"], ["F1"]),
            ])
            result = self.post(client, f"Anything come in on August 15, {year}?")
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual(result.json["lookup_facts"][0]["total_count"], 13)

    def test_bird_mansion_uses_resolved_group_and_database_order(self):
        def rest(path, method, params):
            if path.endswith("groups"):
                return {"groups": [dict(name="Bird Mansion", chat_guid="bird-one",
                                        first_at="2026-03-10", last_at="2026-04-01", message_count=30)],
                        "truncated": False}
            self.assertEqual(params["p_chat_guid"], "bird-one")
            self.assertEqual(params["p_order"], "oldest")
            self.assertEqual(params["p_limit"], 1)
            return population([row("bird", conversation="Bird Mansion", chat_guid="bird-one")], 30)
        client = self.client(rest, [
            call("find_group", name="Bird Mansion"),
            call("read_messages", **{**READ, "scope": "group", "target": "G1", "order": "oldest", "limit": 1}),
            finish("Here is the earliest synced Bird Mansion message.", ["M1"]),
        ])
        result = self.post(client, "How did the Bird Mansion conversation begin?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["sources"][0]["guid"], "bird")

    def test_relationship_question_reuses_direct_scope_and_can_read_more(self):
        def rest(path, method, params):
            if path.endswith("directory"):
                return self.directory("Jordyn")
            self.assertEqual(params["p_scope"], "direct")
            return population([row(params["p_order"], chat_kind="direct",
                                   verified_identity="phone:18015550001", conversation="Jordyn")], 120)
        client = self.client(rest, [
            call("find_contact", name="Jordyn"),
            call("read_messages", **{**READ, "scope": "direct", "target": "C1"}),
            call("read_messages", **{**READ, "scope": "direct", "target": "C1", "order": "oldest"}),
            finish("These sampled exchanges with Jordyn are casual.", ["M1", "M2"]),
        ])
        result = self.post(client, "How do Jordyn and I come across when we text?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(len(result.json["sources"]), 2)

    def test_duplicate_contacts_return_existing_picker_and_selection_is_verified(self):
        client = self.client(lambda *args: self.directory("Sam", True), [
            call("find_contact", name="Sam"),
        ])
        result = self.post(client, "What is my dynamic with Sam?")
        self.assertEqual(len(result.json["contact_choices"]), 2)
        self.assertFalse(result.json["sources"])
        tools = MessageTools(lambda *args: self.directory("Sam", True), None, ZoneInfo("UTC"),
                             selected_key="phone:18015550002")
        self.assertTrue(tools.find_contact("Sam")["resolved"])
        self.assertEqual(tools.contacts["C1"]["address"], "phone:18015550002")

    def test_partially_replayed_group_uses_qualified_label_population(self):
        responses = iter([
            {"groups": [dict(name="Bird Mansion", chat_guid=guid, first_at="2026-01-01",
                            last_at="2026-11-01", message_count=10) for guid in (None, "bird")]},
            population([row(conversation="Bird Mansion")], 20),
        ])
        tools = MessageTools(lambda *args: next(responses), None, ZoneInfo("UTC"))
        result = tools.find_group("Bird Mansion")
        self.assertFalse(result["groups"][0]["stable_identity"])
        tools.execute("read_messages", {**READ, "scope": "group", "target": "G1"})
        self.assertTrue(tools.notices)

    def test_nickname_only_match_returns_picker_before_reading_messages(self):
        client = self.client(lambda *args: self.directory("Katie Larsen"), [
            call("find_contact", name="Kate"),
        ])
        result = self.post(client, "What are the vibes with my conversation with Kate?")
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json["retrieval_mode"],"contact_resolution")
        self.assertIn("possible nickname match",result.json["answer"])
        self.assertEqual(result.json["contact_choices"][0]["label"],"Katie Larsen")
        self.assertFalse(result.json["sources"])
        def rest(path, method, params):
            if path.endswith("directory"):
                return self.directory("Katie Larsen")
            self.assertEqual(params["p_identity"],"phone:18015550001")
            return population([row(chat_kind="direct",verified_identity="phone:18015550001")])
        client = self.client(rest, [
            call("find_contact", name="Kate"),
            call("read_messages", **{**READ,"scope":"direct","target":"C1"}),
            finish("A verified exchange.",["M1"]),
        ])
        result = self.post(client, "What are the vibes with my conversation with Kate?",
                           selected_contact_key="phone:18015550001")
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json["retrieval_mode"],"message_tools")
        self.assertEqual(len(result.json["sources"]),1)

    def test_duplicate_group_names_cannot_be_read_by_guessing_a_handle(self):
        tools = MessageTools(lambda *args: {"groups": [
            dict(name="Bird Mansion", chat_guid=key, first_at="2026-01-01",
                 last_at="2026-11-01", message_count=10) for key in ("one", "two")
        ]}, None, ZoneInfo("UTC"))
        tools.find_group("Bird")
        with self.assertRaises(ValueError):
            tools.execute("read_messages", {**READ, "scope": "group", "target": "G1"})

    def test_unverified_scope_and_forged_citations_are_rejected(self):
        client = self.client(lambda *args: population([row()]), [
            call("read_messages", **READ),
            finish("An unsupported statement", ["M999"]),
        ])
        result = self.post(client, "Tell me about my texts")
        self.assertTrue(result.json["insufficient_evidence"])
        self.assertEqual(result.json["sources"], [])
        tools = MessageTools(lambda *args: self.fail("Unresolved scope queried"), None, ZoneInfo("UTC"))
        with self.assertRaises(ValueError):
            tools.execute("read_messages", {**READ, "scope": "direct", "target": "C99"})
        with self.assertRaises(ValueError):
            tools.execute("open_context", {"source_ids": ["M1"]})

    def test_cross_person_or_cross_group_rpc_results_fail_validation(self):
        tools = MessageTools(lambda *args: population([row(chat_guid="wrong")]), None, ZoneInfo("UTC"))
        tools.groups["G1"] = dict(chat_guid="correct", ambiguous=False)
        with self.assertRaises(ValueError):
            tools.execute("read_messages", {**READ, "scope": "group", "target": "G1"})

    def test_tool_argument_errors_can_be_corrected_on_next_round(self):
        client = self.client(lambda *args: population([row()]), [
            call("read_messages", **{**READ, "limit": 50000}),
            call("read_messages", **READ),
            finish("A verified message.", ["M1"]),
        ])
        result = self.post(client, "Show a message")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["tool_calls"], 2)

    def test_empty_keyword_followup_recovers_with_same_author_and_dates(self):
        plan=dict(message_dates=dict(start_date="2026-11-18",end_date="2026-11-18",
                                     phrase="November 18, 2026"),event_dates=None,clarification="")
        requests=[]
        def rest(path,method,params):
            if path.endswith("directory"):
                return self.directory()
            requests.append(params)
            self.assertEqual(params["p_scope"],"author")
            self.assertEqual(params["p_identity"],"phone:18015550001")
            self.assertEqual(params["p_start"],"2026-11-18T07:00:00+00:00")
            self.assertEqual(params["p_end"],"2026-11-19T07:00:00+00:00")
            return population([]) if params["p_query"] else population([
                row("casita",timestamp="2026-11-18T19:08:00Z",body="The casita is available now.")])
        client=self.client(rest,[
            call("find_contact",name="Mom"),
            call("read_messages",**{**READ,"scope":"author","target":"C1","query":"Mom casita"}),
            finish("Mom did not say anything about the casita.",facts=["F1"],claim_type="absence"),
            finish("Your mom said the casita is available.",["M1"]),
        ],date_plan=plan)
        response=self.post(client,"Now only November 18, 2026. What did Mom say about the casita?")
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual([r["guid"] for r in response.json["sources"]],["casita"])
        self.assertEqual([r["p_query"] for r in requests],["Mom casita",""])
        self.assertEqual([r["query_present"] for r in response.json["retrieval_coverage"]],[True,False])
        self.assertEqual(response.json["tool_calls"],3)

    def test_keyword_count_cannot_prove_absence_or_escape_through_clarification(self):
        message=finish("Mom said nothing.",facts=["F1"],claim_type="absence")
        content=json.loads(message["content"])
        content["clarification"]="Mom said nothing."
        message["content"]=json.dumps(content)
        client=self.client(lambda *args:population([]),[
            call("count_messages",**FILTER,query="Mom casita"),message])
        response=self.post(client,"What did Mom say?")
        self.assertTrue(response.json["insufficient_evidence"])
        self.assertNotIn("Mom said nothing",response.json["answer"])

    def test_free_form_clarification_cannot_smuggle_a_negative_answer(self):
        message={"role":"assistant","content":json.dumps(dict(insights=[],
            insufficient_evidence=True,clarification="No messages were found. Should I broaden the dates?"))}
        client=self.client(lambda *args:population([row()]),[
            call("read_messages",**READ),message])
        response=self.post(client,"What did Mom say?")
        self.assertTrue(response.json["insufficient_evidence"])
        self.assertNotIn("No messages were found",response.json["answer"])
        self.assertIn("couldn't verify",response.json["answer"])

    def test_keyword_count_is_rendered_as_query_count_not_model_negative(self):
        client=self.client(lambda *args:population([]),[
            call("count_messages",**FILTER,query="Mom casita"),
            finish("Mom did not mention the casita.",facts=["F1"],claim_type="calculation")])
        response=self.post(client,"Please calculate my overall texting volume.")
        self.assertIn("matching the full-text query",response.json["answer"])
        self.assertNotIn("did not mention",response.json["answer"])
        self.assertFalse(response.json["insufficient_evidence"])

    def test_true_empty_population_can_support_a_scoped_zero(self):
        client=self.client(lambda *args:population([]),[
            call("count_messages",**FILTER,query=""),
            finish("You have never texted anyone.",facts=["F1"],claim_type="absence")])
        response=self.post(client,"Please calculate my overall texting volume.")
        self.assertIn("Found 0 synced messages",response.json["answer"])
        self.assertNotIn("never texted",response.json["answer"])
        self.assertFalse(response.json["insufficient_evidence"])

    def test_nonempty_population_and_uncited_message_claims_cannot_prove_absence(self):
        for claim_type in ("absence","message"):
            client=self.client(lambda *args:dict(messages=[],total_count=10,sent=4,received=6),[
                call("count_messages",**FILTER,query=""),
                finish("Nothing was said about the topic.",facts=["F1"],claim_type=claim_type)])
            response=self.post(client,"What was discussed?")
            self.assertTrue(response.json["insufficient_evidence"])
            self.assertNotIn("Nothing was said",response.json["answer"])

    def test_exact_count_can_be_answered_without_sending_message_bodies(self):
        client = self.client(lambda *args: dict(messages=[], total_count=10, sent=4, received=6), [
            call("count_messages", **FILTER, query=""),
            finish("There are 10 synced messages, 4 sent and 6 received.", facts=["F1"]),
        ])
        result = self.post(client, "Please calculate my overall texting volume.")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["sources"], [])
        self.assertFalse(result.json["insufficient_evidence"])

    def test_unbounded_model_loop_stops_and_returns_verified_final_answer(self):
        client = self.client(lambda *args: population([row()]), [
            *[call("read_messages", **READ) for _ in range(6)],
            finish("A retrieved message.", ["M1"]),
        ])
        result = self.post(client, "Tell me about my texts")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertNotIn("tools", self.payloads[-1])

    def test_owner_authentication_and_consent_precede_model_or_database(self):
        for allowed, consent in ((False, True), (True, False)):
            client = self.client(lambda *args: self.fail("Database touched"), [], allowed=allowed)
            result = self.post(client, "Show my messages", consent=consent)
            self.assertIn(result.status_code, (400, 401))
            self.assertFalse(self.payloads)

    def test_no_contact_filter_is_applied_to_prior_evidence_silently(self):
        tools = MessageTools(lambda *args: self.fail("Prior sources should be excluded"), None,
                             ZoneInfo("UTC"), contact_filter="Mom")
        self.assertEqual(tools.restore_history_sources([{"source_guids": ["other"]}]), [])

    def test_current_sources_are_refetched_and_previous_answers_are_not_sent(self):
        def rest(path, method='GET', params=None):
            if path.startswith('messages?'):return [dict(guid='old',timestamp='2026-11-03T22:20:00Z')]
            if path.endswith('mm_tool_messages'):return population([row('old')])
            return dict(available=True,messages=[row('old')])
        client = self.client(rest, [finish("A verified earlier message.", ["M1"])])
        result = self.post(client, "What did she mean?", history=[dict(
            question="What did Mom say?", answer="UNVERIFIED_ANSWER", source_guids=["old"],
        )])
        self.assertEqual(result.status_code, 200, result.json)
        self.assertNotIn("UNVERIFIED_ANSWER", json.dumps(self.payloads))
        self.assertEqual(result.json["sources"][0]["guid"], "old")

    def test_scoped_places_followup_receives_reverified_group_sources_and_preview(self):
        def rest(path, method='GET', params=None):
            if path.endswith('directory'):
                return self.directory()
            if path.startswith('messages?'):
                return [dict(guid='old',timestamp='2026-11-03T22:20:00Z')]
            if path.endswith('mm_tool_messages'):
                self.assertEqual(params['p_scope'],'author')
                return population([row('old')])
            return dict(available=True,messages=[row('old'),row('preview',body='',
                link_preview_title='Compare Saratoga And SLO')])
        client=self.client(rest,[call('open_context',source_ids=['M1']),
            finish('The places were Saratoga and SLO.',['M1','M2'])],
            subjects=[dict(scope='author',phrase='Mom',direction='Received')])
        result=self.post(client,'Which places were those?',history=[dict(
            question='What did Mom say about moving?',answer='UNTRUSTED',source_guids=['old'])])
        self.assertEqual(result.status_code,200,result.json)
        prompt=json.loads(self.payloads[0]['messages'][1]['content'])
        self.assertEqual(len(prompt['reverified_previous_sources']),2)
        self.assertIn('Saratoga',prompt['reverified_previous_sources'][1]['link_preview_title'])
        self.assertNotIn('UNTRUSTED',json.dumps(self.payloads))

    def test_signed_author_plan_survives_short_followup_and_date_override_through_route(self):
        baseline='What did my mom say about moving in early November 2026?'
        dates=dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10',
            phrase='early November 2026'),event_dates=None,clarification='')
        def rest(path,method='GET',params=None):
            if path.endswith('directory'):return self.directory()
            if path.startswith('messages?'):return [dict(guid='moving',timestamp='2026-11-03T22:20:00Z')]
            if path.endswith('mm_tool_messages'):
                self.assertEqual(params['p_scope'],'author')
                self.assertEqual(params['p_direction'],'Received')
                if params['p_start'].startswith('2026-11-18'):
                    return population([row('casita',timestamp='2026-11-18T19:08:00Z',body='The casita is available.')])
                return population([row('moving')])
            return dict(available=True,messages=[row('moving'),row('link',body='',
                        link_preview_title='Compare Saratoga And SLO')])
        client=self.client(rest,[call('read_messages',**READ),call('open_context',source_ids=['M1']),
            finish('Mom discussed Saratoga and SLO.',['M1','M2'])],date_plan=dates,
            subjects=[dict(scope='author',phrase='my mom',direction='Received')])
        first=self.post(client,baseline).json
        history=[dict(question=baseline,answer=first['answer'],source_guids=['moving','link'],
                      request_state=first['request_state'])]
        client=self.client(rest,[call('open_context',source_ids=['M1']),
            finish('The places were Saratoga and SLO.',['M1','M2'])],date_plan=dates,
            subjects=[dict(scope='direct',phrase='my mom',direction='either')],
            subject_action='inherit',subject_change='')
        response=self.post(client,'Which places were those?',history=history)
        self.assertEqual(response.status_code,200,response.json)
        second=response.json
        self.assertEqual(second['planned_subjects'][0]['scope'],'author')
        self.assertIn('Saratoga',second['answer'])
        history.append(dict(question='Which places were those?',answer=second['answer'],
                            source_guids=['moving','link'],request_state=second['request_state']))
        dates['message_dates']=dict(start_date='2026-11-18',end_date='2026-11-18',phrase='November 18, 2026')
        client=self.client(rest,[call('read_messages',**READ),finish('The casita is available.',['M1'])],
            date_plan=dates,subject_action='inherit',subject_change='')
        response=self.post(client,'Now only look at November 18, 2026. What did Mom say about the casita?',history=history)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual([r['guid'] for r in response.json['sources']],['casita'])
        self.assertEqual(response.json['planned_subjects'][0]['scope'],'author')

    def test_invalid_conversation_state_does_not_reach_planning_or_database(self):
        client=self.client(lambda *args:self.fail('Invalid state reached database'),[])
        response=self.post(client,'Which places were those?',history=[dict(question='What did Mom say?',
            answer='',source_guids=[],request_state='tampered-state')])
        self.assertEqual(response.status_code,400,response.json)
        self.assertIn('Start a new conversation',response.json['error'])

    def test_scope_only_followup_retains_mom_and_excludes_group_citations(self):
        from server.planning.request_dates import RequestDates,DateWindow
        from server.planning.request_plan import RequestPlan,SubjectPlan
        from server.planning.request_state import RequestStateCodec
        from datetime import date
        question='What did Mom say about moving in early November 2026?'
        plan=RequestPlan(RequestDates(messages=DateWindow(date(2026,11,1),date(2026,11,10))),
                         (SubjectPlan('author','Mom','Received'),))
        state=RequestStateCodec('synthetic').dump(plan,question,ZoneInfo('America/Denver'))
        def rest(path,method='GET',params=None):
            if path.endswith('directory'):return self.directory()
            if path.startswith('messages?'):return [dict(guid='group',timestamp='2026-11-03T22:20:00Z')]
            self.assertEqual(path,'rpc/mm_tool_messages')
            self.assertEqual(params['p_scope'],'direct')
            self.assertEqual(params['p_identity'],'phone:18015550001')
            self.assertEqual(params['p_direction'],'either')
            return population([row('checkin',timestamp='2026-11-08T20:00:00Z',chat_kind='direct',
                chat_guid='mom-direct',verified_identity='phone:18015550001',body='How was your week?')])
        client=self.client(rest,[call('read_messages',**READ),finish('Mom asked about your week.',['M1'])],
            date_plan=dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10',phrase='early November 2026'),
                           event_dates=None,clarification=''),subject_action='rescope',subject_change='one-to-one',
            scope_updates=[dict(subject_index=0,scope='direct',direction='either')])
        response=self.post(client,'Only use our one-to-one messages for the same dates. What did she say?',
            history=[dict(question=question,answer='',source_guids=['group'],request_state=state)])
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['planned_subjects'][0]['name'],'Mom')
        self.assertEqual(response.json['planned_subjects'][0]['scope'],'direct')
        self.assertEqual([r['guid'] for r in response.json['sources']],['checkin'])

    def test_unresolved_contact_has_state_and_can_transition_to_global_day(self):
        first_question='Summarize my texts with Zephyr Unknown.'
        client=self.client(lambda *args:self.directory(),[],
            subjects=[dict(scope='direct',phrase='Zephyr Unknown',direction='either')])
        first=self.post(client,first_question).json
        self.assertIn('request_state',first)
        self.assertIn("'Zephyr Unknown'",first['answer'])
        self.assertNotIn('substitutes',first['answer'])
        def rest(path,method='GET',params=None):
            if path.endswith('directory'):return self.directory()
            self.assertEqual(params['p_scope'],'all')
            self.assertEqual(params['p_direction'],'Received')
            return population([row('day',timestamp='2025-08-15T20:00:00Z',body='A historical message.')])
        client=self.client(rest,[call('read_messages',**{**READ,'direction':'Received'}),
            finish('You received this message that day.',['M1'])],
            date_plan=dict(message_dates=dict(start_date='2025-08-15',end_date='2025-08-15',phrase='August 15, 2025'),
                           event_dates=None,clarification=''))
        response=self.post(client,'New topic: show messages I received on August 15, 2025, across all conversations.',
            history=[dict(question=first_question,answer=first['answer'],source_guids=[],request_state=first['request_state'])])
        self.assertEqual(response.status_code,200,response.json)
        self.assertFalse(response.json['planned_subjects'])
        self.assertEqual([r['guid'] for r in response.json['sources']],['day'])

    def test_deployed_registration_uses_tools_without_phrase_routing(self):
        from server.api.semantic_search import register_semantic
        app = Flask(__name__)
        calls = []
        def request_json(url, method, payload, headers):
            name=payload.get('response_format',{}).get('json_schema',{}).get('name')
            values={'request_dates':dict(message_dates=None,event_dates=None,clarification=''),
                    'research_references':dict(names=[]),'research_population':dict(population='all',subject_ids=[]),
                    'research_global_scope':dict(direction='either')}
            if name in values:
                return {'choices':[{'message':{'content':json.dumps(values[name])}}]}
            calls.append(payload)
            message = (call("read_messages", **READ) if len(calls)==1
                       else finish("A verified message.", ["M1"]))
            return {"choices": [{"message": message}]}
        register_semantic(app, lambda: True, lambda *args: population([row()]), request_json)
        response = self.post(app.test_client(), "Show a text from the database please")
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json["retrieval_mode"], "message_tools")
        self.assertIn("tools", calls[0])

    def test_event_plans_search_lead_up_messages_then_context(self):
        from server.ai.message_agent import INSTRUCTIONS
        requests = []
        fixed = datetime(2026, 11, 21, 19, tzinfo=timezone.utc)
        arranged = row("arranged", timestamp="2026-11-19T20:00:00Z",
                       body="See you Saturday at six for dinner.")
        def rest(path, method, params):
            requests.append((path, params))
            if path == "rpc/mm_tool_messages":
                self.assertEqual(params["p_start"], "2026-10-31T06:00:00+00:00")
                self.assertEqual(params["p_end"], "2026-11-22T07:00:00+00:00")
                return population([arranged])
            if path == "rpc/mm_hybrid_answer_search":
                return [arranged]
            self.assertEqual(path, "rpc/mm_thread_context")
            return {"available": True, "messages": [row("accepted", timestamp="2026-11-19T20:01:00Z",
                        direction="Sent", body="Yes, see you then!")]}
        client = self.client(rest, [
            call("search_event_plans", scope="all", target="", event_start_date="2026-11-21",
                 event_end_date="2026-11-21", query="dinner Saturday"),
            call("open_context", source_ids=["M1"]),
            finish("You agreed to dinner today at six.", ["M1", "M2"]),
            finish("You agreed to dinner today at six.", ["M1", "M2"]),
        ])
        with patch("server.ai.message_tools.datetime", wraps=datetime) as clock:
            clock.now.return_value = fixed
            result = self.post(client, "Do I have any plans today?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(len(result.json["sources"]), 2)
        self.assertIn("2026-10-31", result.json["scope_notice"])
        self.assertIn("2026-11-19", result.json["evidence_coverage"]["first_date"])
        self.assertIn("MESSAGE dates from EVENT dates", INSTRUCTIONS)
        self.assertEqual(self.payloads[-1]["response_format"]["type"], "json_schema")

    def test_thread_booking_preserves_speakers_and_rejects_same_name_decoy(self):
        venue = row("venue", conversation="Kate", chat_guid="kate-thread", direction="Sent",
                    body="7:45 at Escapes in Time in Orem")
        day = row("day", conversation="Kate", chat_guid="kate-thread", contact_name="Kate",
                  timestamp="2026-11-16T22:53:00Z", body="Saturday works!")
        booked = row("booked", conversation="Kate", chat_guid="kate-thread", direction="Sent",
                     timestamp="2026-11-18T00:37:00Z", body="We got it booked and are all set")
        def rest(path, method, params):
            self.assertEqual(params["p_anchor_guid"], "venue")
            return dict(available=True, messages=[day, venue, booked], has_newer=False)
        tools = MessageTools(rest, lambda _: ([[0.0]], 0), ZoneInfo("America/Denver"))
        tools._remember([venue])
        result = tools.read_thread("M1", "around", None, 6)
        self.assertEqual([r["speaker"] for r in result["messages"]], ["Kate", "you", "you"])
        self.assertIn("Escapes in Time", result["messages"][1]["body"])
        with patch.object(tools, "rest", return_value=dict(available=True, messages=[day, row("decoy", chat_guid="other-kate")])):
            with self.assertRaises(ValueError):
                tools.read_thread("M1", "around", None, 6)

    def test_planning_review_can_correct_invitation_overstatement(self):
        invitation = row("invite", body="Are you going to the volleyball game with us?",
                         timestamp="2026-11-21T19:30:00Z")
        def rest(path, method, params):
            return [invitation] if path == "rpc/mm_hybrid_answer_search" else population([invitation])
        client = self.client(rest, [
            call("search_event_plans", scope="all", target="", event_start_date="2026-11-21",
                 event_end_date="2026-11-21", query="volleyball"),
            finish("You have confirmed volleyball plans.", ["M1"]),
            finish("Your mom asked about volleyball. Your attendance is unconfirmed.", ["M1"],
                   insufficient=True),
        ])
        result = self.post(client, "Do I have plans today?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertIn("unconfirmed", result.json["answer"])
        self.assertTrue(result.json["insufficient_evidence"])
        self.assertNotIn("tools", self.payloads[-1])
        self.assertIn("target_event_windows", self.payloads[-1]["messages"][-1]["content"])

    def test_planning_followup_is_not_intercepted_as_a_contact_presence_query(self):
        client = self.client(lambda *args: population([row()]), [
            call("read_messages", **READ),
            finish("A retrieved message.", ["M1"]),
        ])
        result = self.post(client, "Check messages from the past three weeks for arrangements for today, "
                           "November 21, 2026. Plans may have been made on an earlier day. What can you verify?")
        self.assertEqual(result.status_code, 200, result.json)
        self.assertEqual(result.json["retrieval_mode"], "message_tools")

    def test_message_activity_remains_available_as_a_typed_model_tool(self):
        def rest(path):
            self.assertIn("messages?", path)
            return []
        tools = MessageTools(rest, None, ZoneInfo("America/Denver"))
        result = tools.execute("message_activity", dict(
            kind="count_people", target="", start_date="2026-11-21", end_date="2026-11-21", direction="total",
        ))
        self.assertEqual(result["fact_id"], "F1")
        self.assertIn("0 distinct verified", result["calculation"])

    def test_message_claim_without_unused_fact_ids_is_preserved(self):
        message = finish("A supported message claim.", ["M1"])
        content = json.loads(message["content"])
        del content["insights"][0]["fact_ids"]
        message["content"] = json.dumps(content)
        client = self.client(lambda *args: population([row()]), [
            call("read_messages", **READ), message,
        ])
        result = self.post(client, "Show a text")
        self.assertEqual(len(result.json["sources"]), 1)
        self.assertFalse(result.json["insufficient_evidence"])

    def test_evidence_labels_owner_as_speaker_in_a_contacts_thread(self):
        tools = MessageTools(None, None, ZoneInfo("UTC"))
        records = tools._remember([
            row("owner", direction="Sent", sender=None, contact_name=None, conversation="Mom",
                body="I will check where we are doing the escape room"),
            row("mom", direction="Received", contact_name="Mom"),
        ])
        self.assertEqual(records[0]["speaker"], "you")
        self.assertEqual(records[1]["speaker"], "Mom")
        self.assertEqual(tools.evidence["M1"]["speaker"], "you")

    def test_shared_upstream_deadline_is_reset(self):
        self.assertEqual(upstream_timeout(), 30)
        with upstream_budget(0):
            with self.assertRaises(ValueError):
                upstream_timeout()
        self.assertEqual(upstream_timeout(), 30)


if __name__ == "__main__":
    unittest.main()
