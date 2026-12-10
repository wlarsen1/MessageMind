"""The evaluator must detect incorrect grounding, not merely produce green reports."""
import json
from pathlib import Path
import unittest

from tests.evaluation.run import grade
from tests.evaluation.backend import literal
from tests.evaluation.backend import FixtureBackend


class EvaluationContractTests(unittest.TestCase):
    def test_declared_empty_semantic_adapter_accepts_direct_search_path(self):
        backend=object.__new__(FixtureBackend)
        self.assertEqual(backend.rest('rpc/mm_direct_discussion_search','POST',{}),[])
    def test_corpus_covers_regression_categories_and_followup_transition(self):
        corpus=json.loads((Path(__file__).parent/'cases.json').read_text())
        self.assertTrue({'dates','contacts','groups','plans','missing_evidence','paraphrases','followups'} <=
                        {case['category'] for case in corpus['answer_cases']})
        turns=next(c['turns'] for c in corpus['answer_cases'] if c['id']=='moving_followups')
        self.assertEqual(turns[0]['expect']['message_dates'],turns[1]['expect']['message_dates'])
        self.assertNotEqual(turns[1]['expect']['message_dates'],turns[2]['expect']['message_dates'])

    def test_grader_rejects_wrong_window_thread_and_unsupported_location(self):
        result=dict(answer='Seattle',sources=[dict(guid='wrong',ref='M1',chat_guid='family-two',
                    timestamp='2026-11-18T20:00:00Z')],request_dates={},insufficient_evidence=False)
        failures=grade(result,dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10'),
                     required_sources=['link'],allowed_threads=['family-one'],excludes=['Seattle'],insufficient=True))
        self.assertEqual(len(failures),6)

    def test_grader_rejects_invalid_refs_and_premature_contact_retrieval(self):
        result=dict(answer='Hello',sources=[dict(guid='x',ref='M1')],
                    insights=[dict(source_ids=['M99'])])
        failures=grade(result,dict(no_sources=True,contact_choices=True))
        self.assertEqual(len(failures),3)

    def test_sql_arguments_remain_literals(self):
        self.assertEqual(literal("don't"),"E'don''t'")
        self.assertEqual(literal(['m1','m2']),"array[E'm1',E'm2']::text[]")
        with self.assertRaises(ValueError):literal({'query':'untrusted'})


if __name__=='__main__':unittest.main()

class ReportedFailureReplayTests(unittest.TestCase):
    def test_replay_clock_controls_both_planner_and_event_search_then_resets(self):
        from tests.evaluation.run import fixture_clock
        from server.ai import message_agent
        from server.ai import message_tools
        from datetime import timezone
        from zoneinfo import ZoneInfo
        original_agent,original_tools=message_agent.datetime,message_tools.datetime
        with fixture_clock('2026-11-21',ZoneInfo('America/Denver')):
            self.assertEqual(message_agent.datetime.now(timezone.utc).date().isoformat(),'2026-11-21')
            self.assertEqual(message_tools.datetime.now(timezone.utc).date().isoformat(),'2026-11-21')
        self.assertIs(message_agent.datetime,original_agent)
        self.assertIs(message_tools.datetime,original_tools)

    def test_trace_summary_retains_structured_decisions_but_excludes_names_and_message_text(self):
        from tests.evaluation.replay_failures import trace_summary
        summary=trace_summary(dict(dates={'event_dates':{'start_date':'2026-11-21','end_date':'2026-11-21'}},
            subjects=[dict(scope='direct',name='PRIVATE_NAME',address='PRIVATE_ADDRESS')],
            evidence=[dict(message_id='fictional-1',chat_id='thread-1',body='PRIVATE_BODY')],
            resolutions=[dict(reference='PRIVATE_REFERENCE')]))
        self.assertNotIn('PRIVATE',json.dumps(summary))
        self.assertEqual(summary['evidence'][0]['message_id'],'fictional-1')
        self.assertEqual(summary['dates']['event_dates']['start_date'],'2026-11-21')
        self.assertIn('Missing supporting message sources',grade(dict(sources=[]),dict(min_sources=1)))

    def test_replay_stops_after_provider_rejection_instead_of_repeating_paid_failures(self):
        from tests.evaluation import replay_failures
        from tempfile import TemporaryDirectory
        from unittest.mock import patch, Mock
        with TemporaryDirectory() as temporary:
            env=Path(temporary)/'private.env';env.write_text('OPENAI_API_KEY=fictional-test-key\n')
            output=Path(temporary)/'report.json'
            transport=Mock(calls=[dict(estimated_usd=None,usage_known=False)])
            def evaluate(*args,**kwargs):
                args[7](dict(case=args[6],turn=1,failures=['Answer evaluation could not complete'],
                    seconds=0,upstream_status=429,search_trace=None))
            with patch('sys.argv',['replay','--env-file',str(env),'--output',str(output)]), \
                 patch.dict('os.environ',{'MESSAGEMIND_EVAL_DATABASE_URL':'fictional'}), \
                 patch.object(replay_failures,'FixtureBackend'),patch.object(replay_failures,'check_fixtures'), \
                 patch.object(replay_failures,'PilotTransport',return_value=transport), \
                 patch.object(replay_failures,'evaluate',side_effect=evaluate) as evaluated, \
                 self.assertRaises(SystemExit) as stopped:
                replay_failures.main()
            self.assertEqual(stopped.exception.code,1)
            self.assertEqual(evaluated.call_count,1)
            self.assertFalse(json.loads(output.read_text())['results'][0]['estimate_complete'])
