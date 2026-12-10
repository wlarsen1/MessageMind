"""API rejections remain distinct from missing evidence, with no raw error text."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from flask import Flask

from server.api.cloud_server import request_json
from server.infrastructure.upstream_errors import UpstreamError, public_failure, provider_error, PROVIDER_CODES
from server.observability.search_trace import SearchTrace, tracing
from server.observability.research_metrics import ResearchMetrics
from server.ai.ai_answers import register_answer


class ProviderFailureTests(unittest.TestCase):
    def test_allowlisted_provider_codes_survive_without_messages_headers_or_credentials(self):
        for code in PROVIDER_CODES:
            error=HTTPError('https://api.openai.com/v1/chat/completions',429,'PRIVATE_PROVIDER_TEXT',{},
                io.BytesIO(json.dumps({'error':{'code':code,'message':'PRIVATE_BODY','type':'PRIVATE_TYPE'}}).encode()))
            with patch('urllib.request.urlopen',side_effect=error),self.assertRaises(UpstreamError) as raised:
                request_json('https://api.openai.com/v1/chat/completions',headers={'Authorization':'PRIVATE_KEY'})
            failure=raised.exception
            self.assertEqual(failure.http_status,429)
            self.assertEqual(failure.provider_code,code)
            self.assertNotIn('PRIVATE',str(failure))
            self.assertNotIn('PRIVATE',json.dumps(public_failure(failure)))
        unknown=provider_error(429,'https://api.openai.com',{'error':{'code':'PRIVATE_CODE'}})
        self.assertIsNone(unknown.provider_code)
        self.assertEqual(public_failure(unknown)['code'],'openai_limit')
        self.assertIn('did not identify',public_failure(unknown)['message'])

    def test_credit_and_rate_limits_are_distinct_and_non_openai_failures_are_not_mislabelled(self):
        credit=UpstreamError(429,service='openai',provider_code='credit_balance_exhausted')
        rate=UpstreamError(429,service='openai',provider_code='rate_limit_exceeded')
        self.assertEqual(public_failure(credit)['code'],'openai_account_limit')
        self.assertEqual(public_failure(rate)['code'],'openai_rate_limit')
        self.assertEqual(public_failure(provider_error(429,'https://api.openai.com.evil.invalid',{})),{})
        self.assertEqual(public_failure(ValueError('Upstream request failed: 429 PRIVATE')), {})
        self.assertNotIn('PRIVATE',str(UpstreamError(429,database_code='PRIVATE_BODY')))

    def test_private_trace_identifies_service_rejection_without_marking_unknown_usage_free(self):
        trace=SearchTrace();metrics=ResearchMetrics()
        error=UpstreamError(429,service='openai',provider_code='project_spend_limit_exceeded')
        def reject(*args):raise error
        with tracing(trace),self.assertRaises(UpstreamError):
            metrics.model_request(reject)('ignored',data={'model':'gpt-4.1'})
        self.assertEqual(trace.snapshot()['upstream_failure'],dict(service='openai',http_status=429,provider_code='project_spend_limit_exceeded'))
        self.assertFalse(metrics.finish('failed')['estimate_complete'])

    def test_json_and_stream_routes_report_provider_failure_without_a_false_answer(self):
        def reject(*args,**kwargs):
            error=UpstreamError(429,service='openai',provider_code='credit_balance_exhausted')
            error.search_trace=dict(version=1,status='failed',failure_stage='planning')
            raise error
        app=Flask(__name__)
        register_answer(app,lambda:True,None,None,None,None,tool_answer=reject)
        with patch.dict('os.environ',{'OPENAI_API_KEY':'fictional-test-key'}):
            for accept in ('application/json','text/event-stream'):
                response=app.test_client().post('/api/assistant/answer',headers={'Accept':accept},
                    json=dict(question='What did Alex say about dinner?',consent=True))
                self.assertIn('openai_account_limit',response.text)
                self.assertIn('search_trace',response.text)
                self.assertNotIn('fictional-test-key',response.text)
                self.assertNotIn('event: complete',response.text)
                if accept=='application/json':
                    self.assertEqual(response.status_code,503)
                    self.assertNotIn('answer',response.json)
                else:self.assertEqual(response.mimetype,'text/event-stream')
