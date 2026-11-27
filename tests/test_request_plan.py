"""Request scope is immutable and grounded in the question, not search results."""
import json
import unittest
from zoneinfo import ZoneInfo

from server.request_plan import parse_plan, SubjectPlan
from server.message_tools import MessageTools
from server.search_evidence import SearchScopeError
from tests.test_message_agent import row, population


def plan(subjects):
    return json.dumps(dict(message_dates=None,event_dates=None,clarification='',subjects=subjects))


class RequestPlanTests(unittest.TestCase):
    def test_inherited_reference_and_invalid_subjects(self):
        value=dict(scope='author',phrase='Mom',direction='Received')
        parsed=parse_plan(plan([value]),'Which places?', ['What did Mom mention?'])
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

    def test_author_plan_rejects_foreign_target_and_does_not_reuse_old_sources(self):
        tools=self.tools()
        self.assertTrue(tools.bind_subjects([SubjectPlan('author','Mom','Received')]))
        tools.rest=lambda *args:self.fail('Unscoped history or foreign contact reached database')
        self.assertEqual(tools.restore_history_sources([dict(source_guids=['foreign'])]),[])
        with self.assertRaises(SearchScopeError):
            tools.execute('read_messages',dict(scope='direct',target='C2',start_date=None,end_date=None,
                direction='either',query='',order='newest',limit=12,offset=0))
        with self.assertRaises(SearchScopeError):
            tools._filters('direct','C1',None,None,'either')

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
