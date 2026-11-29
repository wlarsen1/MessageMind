"""Request scope is immutable and grounded in the question, not search results."""
import json
import unittest
from zoneinfo import ZoneInfo

from server.request_plan import parse_plan, plan_request, SubjectPlan, InvalidRequestPlan, validation_feedback
from server.message_tools import MessageTools
from server.search_evidence import SearchScopeError
from tests.test_message_agent import row, population


def plan(subjects,action='replace',change='Mom'):
    return json.dumps(dict(message_dates=None,event_dates=None,clarification='',subjects=subjects,
                           subject_action=action,subject_change=change,scope_updates=[]))


class RequestPlanTests(unittest.TestCase):
    def test_invalid_model_plan_is_corrected_once_before_any_retrieval(self):
        calls=[]
        valid=plan([dict(scope='author',phrase='Mom',direction='Received')])
        def request(*args):
            calls.append(args[2])
            content='{}' if len(calls)==1 else valid
            return {'choices':[{'message':{'content':content}}]}
        result=plan_request('What did Mom say?',[],'2026-11-28',ZoneInfo('UTC'),request,'synthetic','secret')
        self.assertEqual(result.subjects[0].scope,'author')
        self.assertEqual(len(calls),2)
        self.assertNotIn('tools',calls[-1])
        self.assertEqual(json.loads(calls[-1]['messages'][-1]['content'])['validation_error'],'plan_fields')
        calls=[]
        def invalid(*args):
            calls.append(args[2])
            return {'choices':[{'message':{'content':'{}'}}]}
        with self.assertRaises(InvalidRequestPlan):
            plan_request('What did Mom say?',[],'2026-11-28',ZoneInfo('UTC'),invalid,'synthetic','secret')
        self.assertEqual(len(calls),2)

    def test_unknown_validation_error_cannot_leak_request_data(self):
        code,hint=validation_feedback(ValueError('Invalid date: PRIVATE_REQUEST_DATA'))
        self.assertEqual(code,'invalid_contract')
        self.assertNotIn('PRIVATE_REQUEST_DATA',hint)
        code,hint=validation_feedback(ValueError('Subject must be grounded in the request'))
        self.assertEqual(code,'subject_reference')
        self.assertIn('literally',hint)
        self.assertIn('CURRENT question',hint)
        self.assertIn('subject_action=rescope',hint)

    def test_inherited_reference_and_invalid_subjects(self):
        value=dict(scope='author',phrase='Mom',direction='Received')
        parsed=parse_plan(plan([value],change='places'),'Which places?', ['What did Mom mention?'])
        self.assertEqual(parsed.subjects,(SubjectPlan('author','Mom','Received'),))
        for subject in ({**value,'phrase':'Someone Else'},{**value,'direction':'Sent'}):
            with self.assertRaises(ValueError):parse_plan(plan([subject]),'What did Mom say?')
        with self.assertRaises(ValueError):parse_plan(plan([value,value]),'What did Mom say?')

    def test_name_substrings_are_not_grounded_references(self):
        with self.assertRaises(ValueError):
            parse_plan(plan([dict(scope='direct',phrase='Ann',direction='either')]),
                       'Summarize my texts with Joanne.')

    def tools(self):
        from tests.test_message_agent import MessageAgentTests
        return MessageTools(lambda *args:MessageAgentTests().directory('Mom'),None,ZoneInfo('UTC'))

    def test_author_plan_rejects_foreign_target(self):
        tools=self.tools()
        self.assertTrue(tools.bind_subjects([SubjectPlan('author','Mom','Received')]))
        tools.rest=lambda *args:self.fail('Unscoped history or foreign contact reached database')
        with self.assertRaises(SearchScopeError):
            tools.execute('read_messages',dict(scope='direct',target='C2',start_date=None,end_date=None,
                direction='either',query='',order='newest',limit=12,offset=0))
        with self.assertRaises(SearchScopeError):
            tools._filters('direct','C1',None,None,'either')

    def test_prior_hints_are_reverified_under_author_scope_with_context_separate(self):
        tools=self.tools()
        tools.bind_subjects([SubjectPlan('author','Mom','Received')])
        requests=[]
        def rest(path, method='GET', params=None):
            requests.append((path,params))
            if path.startswith('messages?'):
                return [dict(guid='moving',timestamp='2026-11-03T22:20:00Z'),
                        dict(guid='foreign',timestamp='2026-11-04T22:20:00Z')]
            if path.endswith('mm_tool_messages'):
                self.assertEqual(params['p_scope'],'author')
                self.assertEqual(params['p_identity'],'phone:18015550001')
                self.assertEqual(params['p_direction'],'Received')
                return population([row('moving')]) if '11-03' in params['p_start'] else population([])
            self.assertEqual(path,'rpc/mm_thread_context')
            self.assertEqual(params['p_anchor_guid'],'moving')
            return dict(available=True,messages=[row('moving'),row('preview',sender='+18015550002',
                contact_name='Dad',body='',link_preview_title='Compare Saratoga And SLO')])
        tools.rest=rest
        sources=tools.restore_history_sources([dict(source_guids=['moving','foreign'])])
        self.assertEqual([r['ref'] for r in sources],['M1','M2'])
        self.assertFalse(sources[0]['context_only'])
        self.assertTrue(sources[1]['context_only'])
        self.assertEqual(sources[1]['speaker'],'Dad')
        self.assertNotIn('foreign',tools.by_guid)

    def test_date_override_excludes_old_citations_before_reading_contents(self):
        from server.request_dates import RequestDates,DateWindow
        from datetime import date
        tools=self.tools()
        tools.request_dates=RequestDates(messages=DateWindow(date(2026,11,18),date(2026,11,18)))
        tools.bind_subjects([SubjectPlan('author','Mom','Received')])
        def rest(path, method='GET', params=None):
            self.assertTrue(path.startswith('messages?'))
            return [dict(guid='old',timestamp='2026-11-03T22:20:00Z')]
        tools.rest=rest
        self.assertEqual(tools.restore_history_sources([dict(source_guids=['old'])]),[])
        self.assertFalse(tools.evidence)

    def test_same_named_group_hint_cannot_supply_a_foreign_stable_thread(self):
        tools=MessageTools(lambda *args:dict(groups=[dict(name='Bird Mansion',chat_guid='bird-one',
            first_at='2026-01-01',last_at='2026-11-01',message_count=1)]),None,ZoneInfo('UTC'))
        tools.bind_subjects([SubjectPlan('group','Bird Mansion','either')])
        def rest(path, method='GET', params=None):
            if path.startswith('messages?'):
                return [dict(guid='other-bird',timestamp='2026-11-03T22:20:00Z')]
            self.assertEqual(params['p_chat_guid'],'bird-one')
            return population([])
        tools.rest=rest
        self.assertEqual(tools.restore_history_sources([dict(source_guids=['other-bird'])]),[])

    def test_direct_plan_keeps_both_directions_and_skips_semantic_global_scope(self):
        tools=self.tools()
        tools.bind_subjects([SubjectPlan('direct','Mom','either')])
        calls=[]
        def rest(path,method,params):
            calls.append(params)
            return population([row(chat_kind='direct',verified_identity='phone:18015550001')])
        tools.rest=rest
        tools.execute('read_messages',dict(scope='author',target='C1',start_date=None,end_date=None,
            direction='Received',query='',order='newest',limit=12,offset=0))
        self.assertEqual(calls[0]['p_scope'],'direct')
        self.assertEqual(calls[0]['p_direction'],'either')

    def test_group_plan_enforces_stable_thread_even_for_global_tool_arguments(self):
        calls=[]
        def rest(path,method,params):
            calls.append((path,params))
            if path.endswith('mm_tool_groups'):
                return dict(groups=[dict(name='Bird Mansion',chat_guid='bird-one',first_at='2026-01-01',
                                         last_at='2026-11-01',message_count=1)])
            self.assertEqual(params['p_scope'],'group')
            self.assertEqual(params['p_chat_guid'],'bird-one')
            return population([row(chat_guid='bird-one')])
        tools=MessageTools(rest,None,ZoneInfo('UTC'))
        self.assertTrue(tools.bind_subjects([SubjectPlan('group','Bird Mansion','either')]))
        tools.execute('read_messages',dict(scope='all',target='',start_date=None,end_date=None,
            direction='Received',query='',order='oldest',limit=1,offset=0))
        before=len(calls)
        with self.assertRaises(SearchScopeError):tools.find_group('Different Group')
        self.assertEqual(len(calls),before)

    def test_multiple_planned_subjects_require_an_explicit_allowed_target(self):
        from tests.test_message_agent import MessageAgentTests
        directory=MessageAgentTests().directory('Mom')
        directory['contacts'].append(dict(key='phone:18015550002',address='phone:18015550002',
            names=['Dad'],labels=['Dad'],latest='2026-11-01'))
        directory['identity_count']=2
        tools=MessageTools(lambda *args:directory,None,ZoneInfo('UTC'))
        self.assertTrue(tools.bind_subjects([SubjectPlan('author','Mom','Received'),
                                           SubjectPlan('author','Dad','Received')]))
        with self.assertRaises(SearchScopeError):
            tools.execute('count_messages',dict(scope='all',target='',start_date=None,end_date=None,
                                               direction='either',query=''))
        args=tools._planned_arguments('count_messages',dict(scope='direct',target='C2',direction='Sent'))
        self.assertEqual(args,dict(scope='author',target='C2',direction='Received'))


if __name__=='__main__':unittest.main()
