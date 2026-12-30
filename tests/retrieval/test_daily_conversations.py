"""Daily recaps cover quiet threads and retain the day on remaining-chat follow-ups."""
from datetime import date,datetime
import json
import unittest
from zoneinfo import ZoneInfo

from server.ai.message_tools import MessageTools
from server.planning.request_dates import DateWindow,RequestDates
from server.planning.request_plan import RequestPlan
from server.planning.request_state import RequestStateCodec
from server.retrieval.daily_conversations import sample_day,conversation_key
from tests.ai import test_message_agent as fixture

DAY=RequestDates(messages=DateWindow(date(2026,12,28),date(2026,12,28)))
DATE_PLAN=dict(message_dates=dict(start_date='2026-12-28',end_date='2026-12-28',phrase='yesterday'),event_dates=None,clarification='')
TZ=ZoneInfo('America/Denver')


class DailyConversationsTests(unittest.TestCase):
    def setUp(self):
        self.rows=[fixture.row('payton-'+str(i),timestamp=f'2026-12-28T{8+i//60:02}:{i%60:02}:00Z',
                    chat_guid='payton-chat',conversation='Payton',contact_name='Payton',sender='+18015550001',
                    body='Planning a movie together.') for i in range(50)]
        self.rows += [fixture.row('dad-'+str(i),timestamp='2026-12-28T20:00:00Z',chat_guid='dad-chat',
                    conversation='Dad',contact_name='Dad',sender='+18015550002',body='Dinner is at six.') for i in range(5)]
        # Two distinct stable chats deliberately share one display label.
        self.rows += [fixture.row('group-'+str(i),timestamp='2026-12-28T21:00:00Z',chat_guid='group-'+str(i//2),
                    conversation='Friends',contact_name='Rowan' if i<2 else 'Taylor',
                    sender='+18015550003' if i<2 else '+18015550004',
                    body='Bring the board games.' if i<2 else 'The hiking trip starts at nine.') for i in range(4)]
        self.queries=[]

    def rest(self,path,method='GET',params=None):
        if path.endswith('directory'):return dict(contacts=[],identity_count=0)
        if path.endswith('groups'):return dict(groups=[],ambiguous=False)
        if path.startswith('messages?'):
            return [dict(guid='payton-0',timestamp=self.rows[0]['timestamp'],chat_guid='payton-chat')]
        self.assertEqual(path,'rpc/mm_tool_messages')
        self.queries.append(params)
        self.assertEqual(params['p_scope'],'all')
        self.assertEqual(params['p_query'],'')
        self.assertLessEqual(params['p_limit'],12)
        rows=[r for r in self.rows if (not params.get('p_start') or datetime.fromisoformat(r['timestamp'].replace('Z','+00:00'))>=datetime.fromisoformat(params['p_start']))
              and (not params.get('p_end') or datetime.fromisoformat(r['timestamp'].replace('Z','+00:00'))<datetime.fromisoformat(params['p_end']))
              and (params['p_direction']=='either' or params['p_direction']==r['direction'])]
        rows.sort(key=lambda r:(r['timestamp'],r['guid']),reverse=params['p_order']=='newest')
        return fixture.population(rows[params['p_offset']:params['p_offset']+params['p_limit']],total=len(rows)) | {
            'sent':sum(r['direction']=='Sent' for r in rows),'received':sum(r['direction']=='Received' for r in rows)}

    def tools(self):
        tools=MessageTools(self.rest,None,TZ,request_dates=DAY)
        tools.bind_prepared_subjects([],[])
        return tools

    def test_59_messages_are_paged_and_quiet_threads_get_evidence(self):
        tools=self.tools()
        sample=sample_day(tools)[0]
        self.assertEqual(len(self.queries),5)
        self.assertEqual(sample['coverage']['scanned_count'],59)
        self.assertTrue(sample['coverage']['scan_complete'])
        self.assertFalse(sample['coverage']['complete'])
        self.assertEqual(len(tools.evidence),24)
        self.assertEqual({r['chat_guid'] for r in tools.evidence.values()},
                         {'payton-chat','dad-chat','group-0','group-1'})
        self.assertEqual(sample['population_fact']['total_count'],59)
        self.assertEqual(sample['coverage']['conversation_count'],4)
        self.assertTrue(all(q['p_start']=='2026-12-28T07:00:00+00:00' and
                            q['p_end']=='2026-12-29T07:00:00+00:00' for q in self.queries))

    def test_busy_day_is_bounded_reads_both_ends_and_never_claims_complete(self):
        self.rows=[fixture.row(str(i),timestamp='2026-12-28T20:00:00Z',chat_guid='chat-'+str(i)) for i in range(300)]
        tools=self.tools()
        sample=sample_day(tools)[0]
        self.assertEqual(len(self.queries),20)
        self.assertEqual({q['p_order'] for q in self.queries},{'oldest','newest'})
        self.assertFalse(sample['coverage']['scan_complete'])
        self.assertIsNone(sample['population_fact'])
        self.assertLessEqual(len(tools.evidence),24)

    def test_local_day_edges_and_requested_direction_are_preserved(self):
        self.rows=[fixture.row('before',timestamp='2026-12-28T06:59:59Z'),
                   fixture.row('start',timestamp='2026-12-28T07:00:00Z'),
                   fixture.row('end',timestamp='2026-12-29T06:59:59Z'),
                   fixture.row('after',timestamp='2026-12-29T07:00:00Z'),
                   fixture.row('sent',timestamp='2026-12-28T20:00:00Z',direction='Sent')]
        tools=self.tools()
        tools.global_direction='Received'
        sample=sample_day(tools)[0]
        self.assertEqual({r['guid'] for r in tools.evidence.values()},{'start','end'})
        self.assertEqual(sample['population_fact']['total_count'],2)

    def test_whole_review_repairs_a_draft_that_omits_quiet_conversations_once(self):
        agent=fixture.MessageAgentTests()
        draft=fixture.finish('You discussed a movie with Payton.',['M1'])
        calls=[]
        def review(data):
            calls.append(data)
            return draft if len(calls)==1 else fixture.finish('Payton discussed a movie, Dad dinner, and the two Friends chats games.',
                                                             ['M1','M2','M3','M4'])
        client=agent.client(self.rest,[draft],date_plan=DATE_PLAN,evidence_strategy='daily_overview',review_result=review)
        response=agent.post(client,'What is a summary of messages yesterday?')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(len(calls),2)
        self.assertEqual(response.json['sampling_coverage'][0]['summarized_conversations'],4)
        self.assertEqual(len(response.json['sources']),4)

    def test_streamed_daily_summary_finishes_with_the_same_coverage_and_signed_state(self):
        agent=fixture.MessageAgentTests()
        client=agent.client(self.rest,[fixture.finish('Payton discussed a movie, Dad dinner, and the Friends chats games.',
                                                    ['M1','M2','M3','M4'])],date_plan=DATE_PLAN,evidence_strategy='daily_overview')
        from unittest.mock import patch
        with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}):
            response=client.post('/api/assistant/answer',json=dict(question='What is a summary of messages yesterday?',
                consent=True,timezone=str(TZ)),headers={'Accept':'text/event-stream'})
            body=response.get_data(as_text=True)
        self.assertIn('event: paragraph',body)
        self.assertIn('event: complete',body)
        self.assertNotIn('event: error',body)
        self.assertIn('"summarized_conversations": 4',body)
        self.assertIn('request_state',body)
        response.close()

    def test_remaining_day_excludes_only_verified_chat_keys_and_aggregate_cannot_bypass(self):
        tools=self.tools()
        tools.daily_exclusions={conversation_key(self.rows[0])}
        sample=sample_day(tools)[0]
        self.assertEqual(sample['population_fact']['total_count'],9)
        self.assertEqual({r['chat_guid'] for r in tools.evidence.values()},{'dad-chat','group-0','group-1'})
        self.assertEqual(tools._remember([self.rows[0]]),[])
        from server.retrieval.search_evidence import SearchScopeError
        with self.assertRaises(SearchScopeError):
            tools.execute('count_messages',dict(**fixture.FILTER,query=''))

    def test_truncated_bodies_do_not_become_complete_content_coverage(self):
        self.rows=[fixture.row('long',timestamp='2026-12-28T20:00:00Z',body='x'*1200)]
        sample=sample_day(self.tools())[0]
        self.assertTrue(sample['coverage']['scan_complete'])
        self.assertFalse(sample['coverage']['complete'])
        self.assertEqual(sample['coverage']['truncated_messages'],1)

    def test_new_unrelated_question_clears_day_and_prior_summary_exclusions(self):
        from server.planning.research_planner import plan_research
        previous=RequestPlan(DAY,evidence_strategy='daily_overview',daily_covered=(conversation_key(self.rows[0]),))
        def send(url,method,payload,headers):
            schema=payload['response_format']['json_schema']['name']
            values={'request_dates':dict(message_dates=None,event_dates=None,clarification=''),
                    'research_references':dict(names=[]),'research_population':dict(population='all',subject_ids=[]),
                    'research_global_scope':dict(direction='either'),'research_evidence_strategy':dict(mode='investigate')}
            return {'choices':[{'message':{'content':json.dumps(values[schema])}}]}
        tools=self.tools()
        plan,resolved=plan_research('What have we said about moving?',
            ['Summarize messages yesterday'],'2026-12-29',TZ,send,'synthetic','secret',tools,previous)
        self.assertTrue(resolved)
        self.assertEqual(plan.dates,RequestDates())
        self.assertFalse(plan.daily_covered)
        self.assertFalse(tools.daily_exclusions)

    def test_actual_answer_route_gets_all_threads_before_ai_can_pick_payton_only(self):
        agent=fixture.MessageAgentTests()
        # M1..M4 are one source from each of the four distinct threads.
        result=fixture.finish('You discussed a movie with Payton, dinner with Dad, and board games in two Friends chats.',
                              ['M1','M2','M3','M4'])
        client=agent.client(self.rest,[result],date_plan=DATE_PLAN,evidence_strategy='daily_overview')
        response=agent.post(client,'What is a summary of messages yesterday?')
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(len(self.queries),5)
        self.assertEqual({s['chat_guid'] for s in response.json['sources']},{'payton-chat','dad-chat','group-0','group-1'})
        data=json.loads(agent.payloads[0]['messages'][1]['content'])
        self.assertEqual(len(data['history_overview_samples'][0]['conversations']),4)
        codec=RequestStateCodec('synthetic')
        state=codec.load(response.json['request_state'],'What is a summary of messages yesterday?',TZ)
        self.assertEqual(len(state.daily_covered),4)

    def test_other_people_keeps_signed_day_even_if_date_model_returns_null(self):
        question='What is a summary of messages yesterday?'
        codec=RequestStateCodec('synthetic')
        plan=RequestPlan(DAY,evidence_strategy='daily_overview',daily_covered=(conversation_key(self.rows[0]),))
        history=[dict(question=question,answer='An untrusted answer claiming the date changed.',source_guids=[],
                      request_state=codec.dump(plan,question,TZ))]
        agent=fixture.MessageAgentTests()
        client=agent.client(self.rest,[fixture.finish('Dad discussed dinner and the Friends chats discussed games.',['M1','M2','M3'])],
                            evidence_strategy='daily_remaining')
        response=agent.post(client,'what about messages with other people',history=history)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['request_dates'],DAY.as_dict())
        self.assertNotIn('payton-chat',{r['chat_guid'] for r in response.json['sources']})
        self.assertEqual(len(self.queries),5)
        self.assertEqual(len(codec.load(response.json['request_state'],'what about messages with other people',TZ).daily_covered),4)

    def test_legacy_signed_day_can_recheck_citation_metadata_without_trusting_answer_names(self):
        question='What is a summary of messages yesterday?'
        codec=RequestStateCodec('synthetic')
        history=[dict(question=question,answer='Dad only (untrusted)',source_guids=['payton-0'],
                      request_state=codec.dump(RequestPlan(DAY),question,TZ))]
        agent=fixture.MessageAgentTests()
        client=agent.client(self.rest,[fixture.finish('Dad discussed dinner and the Friends chats discussed games.',['M1','M2','M3'])],
                            evidence_strategy='daily_remaining')
        response=agent.post(client,'What about anyone else?',history=history)
        self.assertEqual(response.status_code,200,response.json)
        self.assertNotIn('payton-chat',{r['chat_guid'] for r in response.json['sources']})
        self.assertIn('dad-chat',{r['chat_guid'] for r in response.json['sources']})

    def test_legacy_metadata_hints_cannot_exclude_an_unknown_or_out_of_day_thread(self):
        from server.retrieval.daily_conversations import prior_cited_conversations
        tools=self.tools()
        history=[dict(source_guids=['old'])]
        tools.rest=lambda *args:[dict(guid='old',timestamp='2026-12-27T20:00:00Z',chat_guid='dad-chat')]
        self.assertEqual(prior_cited_conversations(tools,history),())
        tools.rest=lambda *args:[dict(guid='not-requested',timestamp='2026-12-28T20:00:00Z',chat_guid='dad-chat')]
        with self.assertRaises(ValueError):prior_cited_conversations(tools,history)

    def test_new_explicit_day_replaces_previous_day_and_drops_its_exclusions(self):
        question='What is a summary of messages yesterday?'
        codec=RequestStateCodec('synthetic')
        history=[dict(question=question,answer='',source_guids=[],request_state=codec.dump(
            RequestPlan(DAY,evidence_strategy='daily_overview',daily_covered=(conversation_key(self.rows[0]),)),question,TZ))]
        self.rows=[fixture.row('today',timestamp='2026-12-29T20:00:00Z',chat_guid='payton-chat',conversation='Payton')]
        agent=fixture.MessageAgentTests()
        client=agent.client(self.rest,[fixture.finish('Today you discussed moving.',['M1'])],
            evidence_strategy='daily_remaining',date_plan=dict(message_dates=dict(start_date='2026-12-29',end_date='2026-12-29',phrase='December 29, 2026'),event_dates=None,clarification=''))
        response=agent.post(client,'Summarize December 29, 2026 instead',history=history)
        self.assertEqual(response.status_code,200,response.json)
        self.assertEqual(response.json['request_dates']['message_dates']['start_date'],'2026-12-29')
        self.assertEqual(response.json['sources'][0]['chat_guid'],'payton-chat')
