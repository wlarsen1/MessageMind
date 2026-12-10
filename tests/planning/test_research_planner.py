"""Planner phases cannot turn descriptions into unverified identities."""
import json
import unittest
from zoneinfo import ZoneInfo

from server.ai.message_tools import MessageTools
from server.planning.research_planner import plan_research, compile_scopes
from server.planning.request_plan import InvalidRequestPlan
from server.retrieval.search_evidence import SearchScopeError
from tests.ai.test_message_agent import row, population


def _directory():
    from tests.ai.test_message_agent import MessageAgentTests
    return MessageAgentTests().directory()


class ResearchPlannerTests(unittest.TestCase):
    def run_plan(self,question,rest,names=(),selection='all',scope=None,contact_filter=''):
        self.calls=[]
        def send(url,method,payload,headers):
            name=payload['response_format']['json_schema']['name']
            self.calls.append((name,payload))
            values={'request_dates':dict(message_dates=None,event_dates=None,clarification=''),
                    'research_references':dict(names=list(names)),
                    'research_population':dict(population=selection,subject_ids=['I0'] if selection=='subjects' else []),
                    'research_global_scope':dict(direction='Received'),
                    'research_evidence_strategy':dict(mode='investigate'),
                    'research_subject_scopes':scope or {'S0':dict(scope='written_by_person_in_any_chat',direction='received_from_others')}}
            return {'choices':[{'message':{'content':json.dumps(values[name])}}]}
        tools=MessageTools(rest,None,ZoneInfo('UTC'),contact_filter=contact_filter)
        plan,resolved=plan_research(question,[],'2026-11-28',ZoneInfo('UTC'),send,'synthetic','secret',tools,
                                    contact_filter=contact_filter)
        return plan,resolved,tools

    def test_population_description_cannot_become_contact_and_global_scope_is_enforced(self):
        calls=[]
        def rest(path,method='GET',params=None):
            calls.append((path,params))
            if path.endswith('directory'):return dict(contacts=[],identity_count=0)
            if path.endswith('groups'):return dict(groups=[])
            self.assertEqual(params['p_scope'],'all')
            self.assertEqual(params['p_direction'],'Received')
            self.assertNotIn('p_identity',params)
            return population([row()])
        plan,resolved,tools=self.run_plan('Show received messages across all conversations.',rest,['all conversations'])
        self.assertTrue(resolved)
        self.assertFalse(plan.subjects)
        before=len(calls)
        with self.assertRaises(SearchScopeError):tools.find_contact('all conversations')
        self.assertEqual(len(calls),before)
        tools.execute('read_messages',dict(scope='direct',target='foreign',start_date=None,end_date=None,
            direction='Sent',query='',order='newest',limit=12,offset=0))
        self.assertEqual(tools.global_direction,'Received')

    def test_verified_alias_and_person_handle_survive_generic_group_wording(self):
        directory=_directory()
        directory['contacts'][0]['names']=['Mom','Mom Renamed']
        def rest(path,method='GET',params=None):
            return dict(groups=[]) if path.endswith('groups') else directory
        plan,resolved,tools=self.run_plan('What did Mom say, including group chats?',rest,['Mom'],'subjects')
        self.assertTrue(resolved)
        self.assertEqual(plan.subjects[0].phrase,'Mom')
        self.assertEqual(plan.subjects[0].scope,'author')
        payload=next(payload for name,payload in self.calls if name=='research_population')
        subject=json.loads(payload['messages'][1]['content'])['available_subjects'][0]
        self.assertEqual((subject['name'],subject['matched_reference']),('Mom Renamed','Mom'))
        self.assertEqual(tools.bound_subjects[0]['target'],'C1')

    def test_foreign_population_handle_is_rejected_without_message_reads(self):
        with self.assertRaises(InvalidRequestPlan):
            self.run_plan('What did Unknown say?',lambda path,*args:dict(groups=[]) if path.endswith('groups') else
                          dict(contacts=[],identity_count=0),['Unknown'],'subjects')

    def test_metadata_only_repair_recovers_missing_or_overlong_reference(self):
        for initial in ([],['my conversation with Preston']):
            with self.subTest(initial=initial):
                reference_calls=[]
                metadata_calls=[]
                def rest(path,*args):
                    metadata_calls.append(path)
                    if path.endswith('groups'):return dict(groups=[])
                    self.assertTrue(path.endswith('directory'))
                    directory=_directory()
                    directory['contacts'][0]['names']=['Preston','Presty']
                    directory['contacts'][0]['labels']=['Preston','Presty']
                    return directory
                def send(url,method,payload,headers):
                    name=payload['response_format']['json_schema']['name']
                    data=json.loads(payload['messages'][1]['content'])
                    if name=='request_dates':value=dict(message_dates=None,event_dates=None,clarification='')
                    elif name=='research_references':
                        reference_calls.append(data)
                        value=dict(names=initial if len(reference_calls)==1 else ['Preston'])
                    elif name=='research_population':
                        ids=[ref['id'] for ref in data['available_subjects']]
                        value=dict(population='subjects' if ids else 'clarify',subject_ids=ids)
                    elif name=='research_evidence_strategy':value=dict(mode='investigate')
                    else:value={'S0':dict(scope='one_to_one_exchange',direction='both_sides')}
                    return {'choices':[{'message':{'content':json.dumps(value)}}]}
                tools=MessageTools(rest,None,ZoneInfo('UTC'))
                plan,resolved=plan_research('Analyze my conversation with Preston',[],'2026-11-28',
                    ZoneInfo('UTC'),send,'synthetic','secret',tools)
                self.assertTrue(resolved)
                self.assertEqual(plan.subjects[0].phrase,'Preston')
                self.assertEqual(len(reference_calls),2)
                self.assertEqual(reference_calls[1]['unresolved_references'],initial)
                self.assertFalse(tools.evidence)
                self.assertTrue(all(path.endswith(('directory','groups')) for path in metadata_calls))

    def test_unknown_identity_clarifies_before_scope_or_message_lookup(self):
        plan,resolved,tools=self.run_plan('What did Unknown say?',lambda path,*args:dict(groups=[]) if path.endswith('groups') else
                          dict(contacts=[],identity_count=0),['Unknown'],'clarify')
        self.assertFalse(resolved)
        self.assertEqual(plan.subjects[0].phrase,'Unknown')
        self.assertNotIn('research_subject_scopes',[name for name,_ in self.calls])
        self.assertFalse(tools.evidence)

    def test_explicit_contact_filter_cannot_be_cleared_by_global_selection(self):
        def rest(path,*args):return _directory()
        plan,resolved,tools=self.run_plan('Summarize these messages.',rest,selection='all',contact_filter='Mom')
        self.assertTrue(resolved)
        self.assertEqual(plan.subjects[0].phrase,'Mom')
        self.assertNotIn('research_population',[name for name,_ in self.calls])

    def test_evidence_strategy_cannot_rewrite_verified_population(self):
        from server.planning.research_planner import plan_evidence_strategy
        from server.planning.request_plan import RequestPlan,SubjectPlan
        from server.planning.request_dates import RequestDates
        plan=RequestPlan(RequestDates(),(SubjectPlan('direct','Rowan','either'),))
        def send(url,method,payload,headers):
            schema=payload['response_format']['json_schema']['schema']
            self.assertEqual(set(schema['properties']),{'mode'})
            boundaries=json.loads(payload['messages'][1]['content'])['verified_boundaries']
            self.assertNotIn('evidence_strategy',boundaries)
            return {'choices':[{'message':{'content':json.dumps(dict(mode='conversation_overview',direction='Sent'))}}]}
        with self.assertRaises(InvalidRequestPlan):
            plan_evidence_strategy('Analyze this conversation',[],plan,send,'synthetic','secret')
        self.assertEqual(plan.subjects[0].direction,'either')

    def test_scope_compiler_rejects_foreign_handles_and_preserves_identity(self):
        refs=[dict(kind='person',phrase='Mom')]
        with self.assertRaises(ValueError):compile_scopes({'S1':dict(scope='one_to_one_exchange',direction='both_sides')},refs)
        with self.assertRaises(ValueError):compile_scopes({'S0':dict(scope='named_group',direction='both_sides')},refs)
        result=compile_scopes({'S0':dict(scope='one_to_one_exchange',direction='both_sides')},refs)
        self.assertEqual(result[0].phrase,'Mom')

    def test_topic_context_is_bounded_separate_and_date_constrained(self):
        from datetime import date
        from server.planning.request_dates import DateWindow,RequestDates
        calls=[]
        def rest(path,method='GET',params=None):
            calls.append(path)
            if path.endswith('mm_tool_messages'):return population([row('anchor')])
            return dict(available=True,messages=[row('anchor'),row('link',body='',link_preview_title='Compare Saratoga And SLO'),
                        row('outside',timestamp='2026-11-18T20:00:00Z')])
        tools=MessageTools(rest,None,ZoneInfo('UTC'),request_dates=RequestDates(messages=DateWindow(date(2026,11,1),date(2026,11,10))))
        args=dict(scope='all',target='',start_date=None,end_date=None,direction='either',query='moving',order='newest',limit=12,offset=0)
        result=tools.execute('read_messages',args)
        self.assertEqual(result['total_count'],1)
        self.assertEqual(len(result['messages']),1)
        self.assertIn('link',tools.by_guid)
        self.assertNotIn('outside',tools.by_guid)
        self.assertFalse(tools.evidence['M1']['context_only'])
        self.assertTrue(tools.evidence[tools.by_guid['link']]['context_only'])
        tools.execute('read_messages',args)
        tools.execute('read_messages',{**args,'query':'places'})
        self.assertEqual(calls.count('rpc/mm_thread_context'),1)
