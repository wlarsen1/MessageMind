"""Metrics retain only whitelisted numbers and fixed labels, on every exit path."""
import json
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from server.observability.research_metrics import ResearchMetrics, measuring, note_stage, note_paragraph, log_metrics
from server.ai.answer_events import delivering, publish, progress, AnswerCancelled


class MetricsTests(unittest.TestCase):
    def test_cached_tokens_are_not_double_charged_and_phases_are_elapsed_not_cpu_time(self):
        now=[0.0];m=ResearchMetrics(lambda:now[0])
        with measuring(m):
            now[0]=1;progress('planning')
            def send(*args):
                now[0]=3
                return {'model':'gpt-4.1-2025-04-14','usage':{'prompt_tokens':1000,'completion_tokens':100,'prompt_tokens_details':{'cached_tokens':400}}}
            m.model_request(send)('private-url',data={'model':'gpt-4.1','messages':['SECRET_SENTINEL']})
            now[0]=4;progress('verifying')
            now[0]=5;note_paragraph()
            now[0]=6;result=m.finish('complete')
        self.assertEqual(result['first_verified_paragraph_ready_ms'],5000)
        self.assertEqual(result['phases_ms'],dict(setup=1000,planning=3000,searching=0,verifying=2000))
        self.assertEqual(result['estimated_usd'],.0022)
        self.assertEqual(result['ai_calls'],1)
        self.assertNotIn('SECRET_SENTINEL',json.dumps(result));self.assertNotIn('private-url',json.dumps(result))
        self.assertEqual(m.finish('complete'),result)

    def test_failure_unknown_model_or_bad_usage_is_not_reported_as_free(self):
        for response in ({'model':'SECRET_MODEL','usage':{'prompt_tokens':10,'completion_tokens':4}},
                         {'model':'gpt-4.1','usage':{'prompt_tokens':True,'completion_tokens':-4}},
                         {'model':'gpt-4.1','usage':{'prompt_tokens':10,'completion_tokens':4,'prompt_tokens_details':{'cached_tokens':11}}},
                         {'model':'gpt-4.1','service_tier':'priority','usage':{'prompt_tokens':10,'completion_tokens':4}}):
            m=ResearchMetrics();m.model_request(lambda *args:response)('secret')
            result=m.finish('complete')
            self.assertFalse(result['estimate_complete'])
            self.assertEqual(result['unpriced_or_unknown_calls'],1)
            self.assertNotIn('SECRET_MODEL',json.dumps(result))
        m=ResearchMetrics()
        def fail(*args):raise ValueError('PRIVATE_EXCEPTION')
        with self.assertRaises(ValueError):m.model_request(fail)('PRIVATE_URL')
        result=m.finish('failed');self.assertEqual(result['ai_calls'],1)
        self.assertFalse(result['estimate_complete'])
        self.assertNotIn('PRIVATE',json.dumps(result))

    def test_database_and_embedding_are_counted_once_without_retaining_arguments(self):
        m=ResearchMetrics()
        self.assertEqual(m.database(lambda *args:{'body':'PRIVATE'} )('PRIVATE_PATH'),{'body':'PRIVATE'})
        m.embedding(lambda *args:([[0]],100),'text-embedding-3-small')(['PRIVATE_INPUT'])
        result=m.finish('complete')
        self.assertEqual(result['database_calls'],1);self.assertEqual(result['ai_calls'],1)
        self.assertEqual(result['estimated_usd'],.000002)
        self.assertNotIn('PRIVATE',json.dumps(result))

    def test_cancelled_publication_is_not_counted_and_contexts_do_not_leak(self):
        m=ResearchMetrics()
        with measuring(m),delivering(lambda *args:None,lambda:True):
            with self.assertRaises(AnswerCancelled):publish('paragraph',{})
        note_paragraph()
        self.assertEqual(m.finish('cancelled')['published_paragraphs'],0)
        def run(stage):
            own=ResearchMetrics()
            with measuring(own):note_stage(stage);note_paragraph()
            return own.finish('complete')
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(run,['planning','searching']))
        self.assertTrue(all(r['published_paragraphs']==1 for r in results))
        self.assertEqual(m.paragraphs,0)

    def test_missing_cache_details_are_explicit_and_log_contains_only_safe_snapshot(self):
        m=ResearchMetrics();m.model_request(lambda *args:{'usage':{'prompt_tokens':1000,'completion_tokens':100}})(
            'PRIVATE',data={'model':'gpt-4.1','private':'SECRET'})
        result=m.finish('complete')
        self.assertTrue(result['calls'][0]['cache_assumed_uncached'])
        with self.assertLogs('server.observability.research_metrics',level='INFO') as logs:log_metrics(result)
        self.assertIn('research_performance',logs.output[0])
        self.assertNotIn('PRIVATE',logs.output[0]);self.assertNotIn('SECRET',logs.output[0])

    def test_metric_collection_is_bounded_and_marks_overflow_incomplete(self):
        m=ResearchMetrics()
        for _ in range(70):m.database(lambda *args:None)('PRIVATE')
        result=m.finish('complete')
        self.assertEqual(len(result['calls']),64);self.assertEqual(result['overflow_calls'],6)
        self.assertFalse(result['estimate_complete'])

    def test_malformed_provider_metadata_does_not_break_the_business_response(self):
        response={'model':['private'],'service_tier':{},'usage':['private']}
        m=ResearchMetrics()
        self.assertIs(m.model_request(lambda *args:response)('ignored',data={'response_format':None}),response)
        self.assertFalse(m.finish('complete')['estimate_complete'])

    def test_cancelled_and_failed_agent_requests_log_safe_metrics_once(self):
        from server.ai.message_agent import answer_with_tools
        from zoneinfo import ZoneInfo
        for exception,status in ((AnswerCancelled(),'cancelled'),(RuntimeError('PRIVATE_ERROR'),'failed')):
            with patch('server.ai.message_agent._investigate',side_effect=exception),patch('server.observability.research_metrics.log_metrics') as logged:
                with self.assertRaises(type(exception)):
                    answer_with_tools('PRIVATE_QUESTION',[],ZoneInfo('UTC'),None,None,None,'PRIVATE_KEY','gpt-4.1')
                logged.assert_called_once()
                snapshot=logged.call_args.args[0]
                self.assertEqual(snapshot['outcome'],status)
                self.assertNotIn('PRIVATE',json.dumps(snapshot))

    def test_baseline_report_keeps_failures_separate_and_does_not_claim_percentiles(self):
        from tests.evaluation.performance_report import summarize
        a=ResearchMetrics(lambda:0).finish('complete')
        report=summarize([dict(case='example',turn=1,performance=a,failures=[]),
                          dict(case='example',turn=1,performance=a,failures=['failed'])])
        self.assertEqual(report['cases'][0]['runs'],2)
        self.assertEqual(report['cases'][0]['passed'],1)
        self.assertIn('no production SLA',report['sample_note'])
