"""Progressive delivery never publishes a draft or partial signed context."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from flask import Flask
from server.ai.answer_events import delivering, checkpoint, AnswerCancelled
from server.ai.paragraph_delivery import verified_paragraphs
from server.ai.message_agent import _finish
from server.ai.answer_stream import stream_answer
from server.ai.ai_answers import register_answer
from server.infrastructure.upstream_budget import upstream_timeout


def message(items, **extra):
    return {'content': json.dumps(dict(insights=items, insufficient_evidence=False, **extra))}


def claim(text, refs=('M1',), **extra):
    return dict(text=text, source_ids=list(refs), fact_ids=[], claim_type='message', **extra)


class ParagraphTests(unittest.TestCase):
    def setUp(self):
        self.tools = SimpleNamespace(facts=[], evidence={
            'M1':dict(ref='M1',guid='one'), 'M2':dict(ref='M2',guid='two')},
            request_dates=SimpleNamespace(as_dict=lambda:{}), bound_subjects=[],
            clarification_prompt='',tz=None,notices=[],overview_samples=[],
            coverage=SimpleNamespace(searches=[]),planned_subjects=lambda:[])
        self.finish=lambda msg:_finish(msg,self.tools,2,3)

    def test_each_verified_block_is_published_before_the_next_review_and_numbers_stay_stable(self):
        events=[]
        def review(msg, approved):
            self.assertEqual(len(events),len(approved))
            return msg
        with delivering(lambda event,data:events.append((event,data)),lambda:False):
            result=verified_paragraphs(message([claim('First',('M2',)),claim('Second')]),review,self.finish)
        self.assertEqual([s['ref'] for s in result['sources']],['M2','M1'])
        self.assertEqual([e[1]['insight']['text'] for e in events],['First','Second'])
        self.assertNotIn('request_state',events[0][1])

    def test_rejected_claim_and_invented_citation_never_leave_server(self):
        events=[]
        def review(msg,approved):
            item=json.loads(msg['content'])['insights'][0]
            return message([]) if item['text']=='REJECTED_SENTINEL' else msg
        with delivering(lambda event,data:events.append(data),lambda:False):
            result=verified_paragraphs(message([claim('REJECTED_SENTINEL'),claim('FORGED',('M99',)),claim('Verified')]),review,self.finish)
        self.assertEqual([i['text'] for i in result['insights']],['Verified'])
        self.assertTrue(result['insufficient_evidence'])
        self.assertNotIn('SENTINEL',json.dumps(events))
        self.assertNotIn('FORGED',json.dumps(events))

    def test_verifier_cannot_release_two_claims_as_one_paragraph(self):
        events=[]
        with delivering(lambda *event:events.append(event),lambda:False):
            result=verified_paragraphs(message([claim('Draft')]),lambda *_:message([claim('One'),claim('Two')]),self.finish)
        self.assertEqual(events,[])
        self.assertEqual(result['insights'],[])

    def test_cancellation_stops_future_reviews_and_upstream_calls(self):
        events=[]
        with delivering(lambda *event:events.append(event),lambda:bool(events)):
            with self.assertRaises(AnswerCancelled):
                verified_paragraphs(message([claim('First'),claim('Second')]),lambda msg,_:msg,self.finish)
            with self.assertRaises(AnswerCancelled):upstream_timeout()
        checkpoint()  # Context reset after cancellation.

    def test_reviewer_failure_after_first_block_never_publishes_a_final_answer(self):
        events=[]
        def review(msg,approved):
            if approved:raise RuntimeError('private provider details')
            return msg
        with delivering(lambda *event:events.append(event),lambda:False):
            with self.assertRaises(RuntimeError):verified_paragraphs(message([claim('First'),claim('Second')]),review,self.finish)
        self.assertEqual(len(events),1)


class StreamBoundaryTests(unittest.TestCase):
    def test_error_frames_keep_private_trace_but_never_exception_details(self):
        app=Flask(__name__)
        trace=dict(version=1,status='failed',failure_stage='verifying',evidence=[])
        @app.get('/')
        def route():
            def fail():
                error=ValueError('PRIVATE_PROVIDER_RESPONSE')
                error.search_trace=trace
                raise error
            return stream_answer(fail,Mock())
        response=app.test_client().get('/')
        self.assertIn('"search_trace"',response.text)
        self.assertIn('"verifying"',response.text)
        self.assertNotIn('PRIVATE_PROVIDER',response.text)
        self.assertNotIn('event: complete',response.text)

    def test_errors_are_sanitized_and_completion_is_terminal(self):
        app=Flask(__name__)
        @app.get('/error')
        def error():
            def fail():raise ValueError('SECRET_SENTINEL')
            return stream_answer(fail,Mock())
        @app.get('/complete')
        def complete():return stream_answer(lambda:dict(answer='Checked',sources=[],request_state='signed'),Mock())
        client=app.test_client()
        result=client.get('/error')
        self.assertEqual(result.mimetype,'text/event-stream')
        self.assertNotIn('SECRET_SENTINEL',result.text)
        self.assertIn('event: error',result.text)
        self.assertNotIn('event: complete',result.text)
        result=client.get('/complete')
        self.assertIn('event: complete',result.text)
        self.assertEqual(result.headers['Cache-Control'],'no-store')

    def test_auth_consent_and_question_validation_precede_stream(self):
        answer=Mock()
        app=Flask(__name__)
        register_answer(app,lambda:False,None,None,None,None,tool_answer=answer)
        result=app.test_client().post('/api/assistant/answer',headers={'Accept':'text/event-stream'},json={'consent':True,'question':'Hello'})
        self.assertEqual(result.status_code,401);answer.assert_not_called()
        self.assertNotIn('search_trace',result.json)
        app=Flask(__name__)
        register_answer(app,lambda:True,None,None,None,None,tool_answer=answer)
        for payload in ({'question':'Hello'}, {'consent':True,'question':'x'}):
            result=app.test_client().post('/api/assistant/answer',headers={'Accept':'text/event-stream'},json=payload)
            self.assertEqual(result.status_code,400)
        answer.assert_not_called()

    def test_disconnect_cancels_work_before_another_upstream_request(self):
        from threading import Event
        from server.ai.answer_events import progress
        gate,finished=Event(),Event()
        subsequent=[]
        def investigate():
            progress('planning')
            gate.wait(2)
            try:
                upstream_timeout()
                subsequent.append('unexpected network call')
            finally:finished.set()
            return dict(answer='Late',sources=[])
        app=Flask(__name__)
        @app.get('/')
        def route():return stream_answer(investigate,Mock())
        result=app.test_client().get('/',buffered=False)
        self.assertIn(b'planning',next(iter(result.response)))
        result.close();gate.set()
        self.assertTrue(finished.wait(2))
        self.assertEqual(subsequent,[])

    def test_route_negotiates_stream_after_validation_and_keeps_json_compatible(self):
        from server.ai.answer_events import progress, publish
        answer=dict(answer='A checked paragraph',sources=[dict(ref='M1',guid='one')],
                    insights=[dict(text='A checked paragraph',source_ids=['M1'])],request_state='signed',
                    search_trace=dict(version=1,status='complete',dates={},evidence=[]))
        def investigate(*args,**kwargs):
            progress('planning')
            publish('paragraph',dict(id=1,insight=answer['insights'][0],sources=answer['sources']))
            return answer
        app=Flask(__name__)
        register_answer(app,lambda:True,None,None,None,None,tool_answer=investigate)
        payload=dict(question='What did Alex say about dinner?',consent=True)
        from unittest.mock import patch
        with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic-only'}):
            result=app.test_client().post('/api/assistant/answer',json=payload,headers={'Accept':'text/event-stream'})
            frames=result.text
            self.assertEqual(result.mimetype,'text/event-stream')
            self.assertLess(frames.index('event: paragraph'),frames.index('event: complete'))
            self.assertNotIn('signed',frames[:frames.index('event: complete')])
            self.assertNotIn('search_trace',frames[:frames.index('event: complete')])
            self.assertIn('search_trace',frames[frames.index('event: complete'):])
            result=app.test_client().post('/api/assistant/answer',json=payload)
            self.assertEqual(result.json,answer)


class ParagraphContractTests(unittest.TestCase):
    def test_provider_contract_matches_the_one_paragraph_delivery_boundary(self):
        from server.ai.message_agent import _review_answer
        from server.ai.message_tool_schema import ANSWER_FORMAT
        from unittest.mock import patch
        tools=SimpleNamespace(event_windows=[],evidence={'M1':{'ref':'M1'}},
            coverage=SimpleNamespace(searches=[]),overview_samples=[],
            request_dates=SimpleNamespace(as_dict=lambda:{}),facts=[],planned_subjects=lambda:[],tz=None)
        send=Mock(return_value={'choices':[{'message':message([claim('Verified')])}]})
        _review_answer(message([claim('Draft')]),tools,send,'model','synthetic-key','Question',approved=[])
        schema=send.call_args.args[2]['response_format']['json_schema']['schema']
        self.assertEqual(schema['properties']['insights']['maxItems'],1)
        self.assertEqual(ANSWER_FORMAT['json_schema']['schema']['properties']['insights']['maxItems'],5)
