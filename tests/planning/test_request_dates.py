"""Date plan boundaries must survive omitted filters and unrelated context."""
from datetime import date
import json
import unittest
from zoneinfo import ZoneInfo

from server.planning.request_dates import DateWindow, RequestDates, parse_dates, plan_dates, InvalidDatePlan, dates_for_population
from server.ai.message_tools import MessageTools
from tests.ai.test_message_agent import row, population, FILTER, READ

TZ = ZoneInfo('America/Denver')
EARLY = RequestDates(messages=DateWindow(date(2026,11,1), date(2026,11,10)))


class RequestDateTests(unittest.TestCase):
    def test_followup_copies_signed_dates_without_reinterpreting_the_range(self):
        def send(*args):
            return {'choices':[{'message':{'content':json.dumps(dict(message_dates='keep',event_dates='keep',clarification=''))}}]}
        result=plan_dates('Which places were those?',[],'2026-11-28',TZ,send,'synthetic','secret',EARLY)
        self.assertEqual(result,EARLY)
        with self.assertRaises(InvalidDatePlan):
            plan_dates('Which places were those?',[],'2026-11-28',TZ,send,'synthetic','secret')

    def test_saved_period_label_is_implicit_and_cannot_leak_into_new_population(self):
        def send(*args):
            return {'choices':[{'message':{'content':json.dumps(dict(
                message_dates={'keep':True,'phrase':'early November 2026'},event_dates=None,clarification=''))}}]}
        result=plan_dates('Only our one-to-one messages.',[],'2026-11-28',TZ,send,'synthetic','secret',EARLY)
        self.assertEqual(dates_for_population(result,True).messages,EARLY.messages)
        self.assertIsNone(dates_for_population(result,False).messages)
        explicit=plan_dates('Use early November 2026 for Kate too.',[],'2026-11-28',TZ,send,'synthetic','secret',EARLY)
        self.assertEqual(dates_for_population(explicit,False).messages,EARLY.messages)

    def tools(self, rest, dates=EARLY):
        return MessageTools(rest, lambda _: ([[0.0]],0), TZ, request_dates=dates)

    def test_query_and_count_apply_omitted_boundaries_and_report_effective_dates(self):
        calls = []
        def rest(path, method, params):
            calls.append(params)
            return population([row()]) if params.get('p_limit') else population([],0)
        tools = self.tools(rest)
        result = tools.read_messages(**READ)
        self.assertEqual(result['start_date'],'2026-11-01')
        self.assertEqual(result['end_date'],'2026-11-10')
        tools.count_messages(**FILTER, query='')
        # Daylight saving time ends Nov 1; each boundary uses its actual local offset.
        self.assertEqual(calls[0]['p_start'],'2026-11-01T06:00:00+00:00')
        self.assertEqual(calls[0]['p_end'],'2026-11-11T07:00:00+00:00')
        self.assertEqual(calls[1]['p_start'],calls[0]['p_start'])

    def test_widening_is_clamped_and_disjoint_range_is_rejected_before_database(self):
        tools = self.tools(lambda *args: self.fail('disjoint range reached database'))
        filters = tools._filters('all','', '2026-10-01','2026-12-01','either')
        self.assertEqual(filters['p_end'],'2026-11-11T07:00:00+00:00')
        with self.assertRaises(ValueError):
            tools.read_messages(**{**READ,'start_date':'2026-11-18','end_date':'2026-11-22'})

    def test_out_of_range_database_rows_are_rejected(self):
        tools = self.tools(lambda *args: population([row(timestamp='2026-11-18T20:00:00Z')]))
        with self.assertRaises(ValueError):
            tools.read_messages(**READ)
        self.assertFalse(tools.evidence)

    def test_semantic_results_cannot_escape_range(self):
        from unittest.mock import patch
        tools = self.tools(lambda *args: population([row()]))
        with patch('server.ai.message_tools.query_candidates',return_value=(
                [row('late',timestamp='2026-11-18T20:00:00Z')],None,None)):
            result=tools.search_topic(**FILTER,query='moving')
        self.assertEqual(len(result['messages']),1)
        self.assertNotIn('late',tools.by_guid)

    def test_thread_context_and_restored_history_exclude_late_messages(self):
        def rest(path, method, params):
            rows = [row('preview',body='',link_preview_title='Compare Saratoga and SLO'),
                    row('late',timestamp='2026-11-18T20:00:00Z',body='casita')]
            return dict(available=True,messages=rows) if path.endswith('mm_thread_context') else rows
        tools=self.tools(rest)
        tools._remember([row()])
        result=tools.read_thread('M1','around',None,6)
        self.assertEqual(len(result['messages']),1)
        tools.restore_history_sources([{'source_guids':['preview','late']}])
        self.assertNotIn('late',tools.by_guid)
        self.assertEqual({r['guid'] for r in tools.evidence.values()},{'message','preview'})

    def test_event_date_preserves_earlier_arrangements(self):
        from unittest.mock import patch
        dates=RequestDates(events=DateWindow(date(2026,11,21),date(2026,11,21)))
        tools=self.tools(lambda *args: population([row('booking',timestamp='2026-11-17T20:24:00Z')]), dates)
        with patch('server.ai.message_tools.query_candidates',return_value=([],None,None)):
            result=tools.search_event_plans('all','','2026-11-21','2026-11-21','escape room')
        self.assertEqual(result['message_start_date'],'2026-10-31')
        self.assertIn('booking',tools.by_guid)
        with self.assertRaises(ValueError):
            tools.search_event_plans('all','','2026-11-22','2026-11-22','escape room')

    def test_invalid_plans_fail_closed_and_clarification_has_no_constraints(self):
        valid=dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10',phrase='early November 2026'),event_dates=None,clarification='')
        self.assertEqual(parse_dates(json.dumps(valid),'What did Mom say in early November 2026?').messages, EARLY.messages)
        for change in ({'phrase':'invented date'}, {'end_date':'2026-10-01'}, {'start_date':'2026-02-30'}):
            with self.assertRaises(ValueError):
                parse_dates(json.dumps({**valid,'message_dates':{**valid['message_dates'],**change}}),'early November 2026')
        result=parse_dates(json.dumps(dict(message_dates=None,event_dates=None,clarification='Which year?')),'That November?')
        self.assertEqual(result.clarification,'Which year?')

    def test_recovery_is_bounded_named_and_runs_only_once(self):
        calls=[]
        def rest(path,method,params):
            calls.append(params)
            return population([])
        tools=self.tools(rest)
        tools.contacts['C1']=dict(name='Mom',address='phone:18015550001')
        tools.read_messages(**{**READ,'scope':'author','target':'C1','query':'Mom casita'})
        self.assertIsNotNone(tools.recover_empty_search())
        self.assertIsNone(tools.recover_empty_search())
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0]['p_identity'],calls[1]['p_identity'])
        self.assertEqual(calls[0]['p_start'],calls[1]['p_start'])
        self.assertEqual(calls[1]['p_limit'],12)
        other=self.tools(rest,RequestDates())
        other.read_messages(**{**READ,'query':'casita'})
        self.assertIsNone(other.recover_empty_search())

    def test_author_scope_rejects_sent_direction_before_reading_database(self):
        tools=self.tools(lambda *args:self.fail('Impossible author direction reached SQL'))
        tools.contacts['C1']=dict(name='Mom',address='phone:18015550001')
        with self.assertRaises(ValueError):
            tools.read_messages(**{**READ,'scope':'author','target':'C1','direction':'Sent'})

    def test_explicit_year_and_followup_phrase_are_preserved(self):
        data=dict(message_dates=dict(start_date='2025-08-15',end_date='2025-08-15',phrase='August 15, 2025'),event_dates=None,clarification='')
        parsed=parse_dates(json.dumps(data),'Who replied that day?', ['Show August 15, 2025'])
        self.assertEqual(parsed.messages.start,date(2025,8,15))


if __name__ == '__main__':
    unittest.main()
