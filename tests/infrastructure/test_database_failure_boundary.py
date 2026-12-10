"""A real database failure must never become an empty-evidence AI answer."""
import json
import unittest
from unittest.mock import patch
from flask import Flask

from server.api import cloud_server
from server.ai.ai_answers import register_answer
from server.ai.message_agent import answer_with_tools
from server.infrastructure.upstream_errors import UpstreamError, public_failure
from tests.ai import test_message_agent as agent_fixture
from tests.ai.test_message_agent import call, finish, READ


class DatabaseFailureBoundaryTests(unittest.TestCase):
    def test_primary_read_failure_stops_the_model_loop_and_returns_database_error(self):
        helper=agent_fixture.MessageAgentTests()
        def rest(path,*args):
            if path=='rpc/mm_contact_directory':return helper.directory('Avery')
            raise UpstreamError(500,service='database',database_code='57014')
        client=helper.client(rest,[call('find_contact',name='Avery'),
            call('read_messages',**{**READ,'scope':'direct','target':'C1','order':'oldest','limit':1}),
            finish('This must never be used.',[])])
        with patch('server.observability.research_metrics.log_metrics') as logs:
            response=helper.post(client,'What is my first message with Avery?')
        self.assertEqual(response.status_code,503)
        self.assertEqual(response.json['code'],'database_cancelled')
        self.assertNotIn('answer',response.json)
        self.assertEqual(len(helper.payloads),2)
        trace=response.json['search_trace']
        self.assertEqual(trace['status'],'failed')
        self.assertEqual(trace['upstream_failure']['database_code'],'57014')
        self.assertEqual(logs.call_args.args[0]['outcome'],'failed')

    def test_rest_labels_only_safe_database_metadata_and_logs_no_private_error_details(self):
        failure=UpstreamError(500,database_code='57014')
        with patch.object(cloud_server,'URL','https://fictional.invalid'), \
             patch.object(cloud_server,'SECRET','PRIVATE_KEY'), \
             patch.object(cloud_server,'request_json',side_effect=failure), \
             self.assertLogs(cloud_server.app.logger,level='WARNING') as logs:
            with self.assertRaises(UpstreamError) as raised:
                cloud_server.rest('rpc/mm_tool_messages','POST',{'p_identity':'PRIVATE_ADDRESS'})
        self.assertEqual(raised.exception.service,'database')
        self.assertNotIn('PRIVATE',''.join(logs.output))
        self.assertEqual(public_failure(raised.exception)['code'],'database_cancelled')
        self.assertIsNone(UpstreamError(500,service='database',database_code='PRIVATE_BODY').database_code)

    def test_stream_database_failure_preserves_trace_and_never_publishes_completion(self):
        from server.ai.answer_events import progress
        def reject(*args,**kwargs):
            progress('searching')
            error=UpstreamError(500,service='database',database_code='57014')
            error.search_trace=dict(version=1,status='failed',failure_stage='searching')
            raise error
        app=Flask(__name__)
        register_answer(app,lambda:True,None,None,None,None,tool_answer=reject)
        with patch.dict('os.environ',{'OPENAI_API_KEY':'fictional-key'}):
            response=app.test_client().post('/api/assistant/answer',headers={'Accept':'text/event-stream'},
                json=dict(question='What is my first message with Avery?',consent=True))
            self.assertIn('database_cancelled',response.text)
            self.assertIn('search_trace',response.text)
            self.assertNotIn('event: complete',response.text)
            self.assertNotIn('fictional-key',response.text)

    def test_upgrade_and_fresh_install_use_the_same_rpc_body(self):
        from pathlib import Path
        root=Path(__file__).resolve().parents[2]/'sql/migrations'
        def body(name):
            sql=(root/name).read_text()
            return sql.split('create or replace function public.mm_tool_messages(',1)[1].split('$$;',1)[0]
        self.assertEqual(body('message_tools.sql'),body('chronological_query_speed.sql'))
