"""Private diagnostics preserve identities/scopes but exclude message/provider data."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

from server.observability.search_trace import SearchTrace, tracing, current_trace, operation
from server.ai.message_tools import MessageTools
from server.ai.answer_events import progress, publish
from server.planning.request_dates import RequestDates, DateWindow
from datetime import date


class SearchTraceTests(unittest.TestCase):
    def test_trace_whitelists_evidence_and_scopes_and_keeps_cited_partial_messages(self):
        trace=SearchTrace()
        with tracing(trace):
            tools=MessageTools(None,None,ZoneInfo('America/Denver'))
            tools.set_request_dates(RequestDates(messages=DateWindow(date(2026,11,1),date(2026,11,10)),clarification='PRIVATE_PHRASE'))
            tools.contacts={'C1':dict(name='Mom',address='PRIVATE_ADDRESS')}
            tools.bound_subjects=[dict(target='C1',scope='author',direction='Received')]
            tools.evidence={'M1':dict(guid='primary',chat_guid='family-one',conversation='Family',timestamp='2026-11-03T22:00:00Z',
                direction='Received',body='PRIVATE_BODY',link_preview_title='PRIVATE_PREVIEW',sender='PRIVATE_ADDRESS')}
            tools.coverage.record('read','author','C1','2026-11-01','2026-11-10','Received','PRIVATE_QUERY',1,1)
            publish('paragraph',dict(sources=[dict(guid='primary')]))
            snapshot=trace.snapshot()
        self.assertTrue(snapshot['evidence'][0]['cited'])
        self.assertEqual(snapshot['evidence'][0]['chat_id'],'family-one')
        self.assertEqual(snapshot['subjects'][0]['scope'],'author')
        self.assertEqual(snapshot['dates']['message_dates']['end_date'],'2026-11-10')
        self.assertNotIn('PRIVATE',json.dumps(snapshot))
        self.assertIsNone(current_trace())

    def test_duplicate_groups_are_visible_as_distinct_stable_threads(self):
        trace=SearchTrace()
        with tracing(trace):
            tools=MessageTools(lambda *args:dict(groups=[dict(name='Bird Mansion',chat_guid=guid,first_at='2026-01-01',last_at='2026-11-01',message_count=1)
                for guid in ['bird-one','bird-two']]),None,ZoneInfo('UTC'))
            tools.find_group('Bird Mansion')
            snapshot=trace.snapshot()
        self.assertEqual(snapshot['resolutions'][0]['status'],'ambiguous')
        self.assertEqual({g['chat_id'] for g in snapshot['resolutions'][0]['candidates']},{'bird-one','bird-two'})
        self.assertEqual(snapshot['evidence'],[])

    def test_failures_capture_fixed_operation_and_stage_without_exception_text(self):
        trace=SearchTrace()
        with tracing(trace):
            progress('verifying')
            with self.assertRaises(ValueError),operation('paragraph_review'):
                raise ValueError('PRIVATE_PROVIDER_BODY')
        snapshot=trace.snapshot()
        self.assertEqual(snapshot['failure_stage'],'verifying')
        self.assertEqual(snapshot['events'][0]['operation'],'paragraph_review')
        self.assertNotIn('PRIVATE',json.dumps(snapshot))

    def test_large_group_directories_cannot_overflow_the_stream_frame(self):
        trace=SearchTrace()
        with tracing(trace):
            tools=MessageTools(lambda *args:dict(groups=[dict(name='B'*250,chat_guid=str(i)+'G'*250,
                first_at='2026-01-01',last_at='2026-11-01',message_count=1) for i in range(20)]),None,ZoneInfo('UTC'))
            for _ in range(16):tools.find_group('B'*250)
            snapshot=trace.snapshot()
        self.assertEqual(len(snapshot['resolutions'][0]['candidates']),8)
        self.assertTrue(snapshot['truncated'])
        self.assertLess(len(json.dumps(snapshot)),100000)

    def test_diagnostics_are_bounded_and_isolated_across_requests(self):
        def run(stage):
            trace=SearchTrace()
            with tracing(trace):
                progress(stage)
                for _ in range(70):trace.record('database','complete')
                trace.record('paragraph_review','failed')
                snapshot=trace.snapshot()
            return snapshot
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(run,['searching','verifying']))
        self.assertEqual([r['stage'] for r in results],['searching','verifying'])
        self.assertTrue(all(r['truncated'] and len(r['events'])==64 for r in results))
        self.assertTrue(all(r['last_problem']['operation']=='paragraph_review' for r in results))
        self.assertIsNone(current_trace())
