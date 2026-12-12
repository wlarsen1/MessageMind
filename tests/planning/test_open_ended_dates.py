"""Open-ended dates clarify without inventing ranges or searching private data."""
from datetime import date
import json
import unittest
from zoneinfo import ZoneInfo

from server.planning.request_dates import DateWindow, RequestDates, plan_dates, InvalidDatePlan
from server.planning.research_planner import plan_research
from server.ai.message_tools import MessageTools
from server.infrastructure.upstream_errors import UpstreamError
from server.observability.search_trace import SearchTrace, tracing
from tests.ai import test_message_agent as agent_fixture

TZ=ZoneInfo('America/Denver')
QUESTION='What are my future plans?'
CLARIFY='Do you mean upcoming scheduled activities or longer-term goals? For activities, what date range should I check?'

def reply(value):
    return {'choices':[{'message':{'content':json.dumps(value)}}]}

def window(start,end,phrase):
    return dict(start_date=start,end_date=end,phrase=phrase)

def plan(**changes):
    return dict(message_dates=None,event_dates=None,clarification='',**changes)

class OpenEndedDateTests(unittest.TestCase):
    def test_open_future_range_repairs_to_a_useful_clarification(self):
        calls=[]
        responses=iter([reply(dict(message_dates=None,event_dates=window('2026-12-11',None,'future'),clarification='')),
                        reply(dict(message_dates=None,event_dates=None,clarification=CLARIFY))])
        def send(*args):calls.append(args);return next(responses)
        trace=SearchTrace()
        with tracing(trace):
            result=plan_dates(QUESTION,[],'2026-12-11',TZ,send,'synthetic','secret')
        self.assertEqual(result,RequestDates(clarification=CLARIFY))
        self.assertEqual(len(calls),2)
        self.assertTrue(any(e['status']=='invalid_result' for e in trace.events))
        self.assertNotIn('secret',json.dumps(trace.snapshot()))

    def test_repeated_invalid_boundaries_stop_before_any_database_or_other_planning(self):
        calls=[]
        def send(url,method,payload,headers):
            calls.append(payload['response_format']['json_schema']['name'])
            return reply(dict(message_dates=None,event_dates=window('2026-12-11','9999-12-31','future'),clarification=''))
        tools=MessageTools(lambda *args:self.fail('Unresolved dates reached database'),None,TZ)
        result,resolved=plan_research(QUESTION,[],'2026-12-11',TZ,send,'synthetic','secret',tools)
        self.assertFalse(resolved)
        self.assertIsNone(result.dates.messages)
        self.assertIsNone(result.dates.events)
        self.assertIn('What time period',result.dates.clarification)
        self.assertEqual(calls,['request_dates','request_dates'])

    def test_malformed_json_is_repaired_but_provider_failures_are_not_retried(self):
        responses=iter([{'choices':[{'message':{'content':'broken'}}]},reply(plan())])
        result=plan_dates('What long-term goals have I discussed?',[],'2026-12-11',TZ,lambda *a:next(responses),'synthetic','secret')
        self.assertEqual(result,RequestDates())
        calls=[]
        def unavailable(*args):calls.append(1);raise UpstreamError(429)
        with self.assertRaises(UpstreamError):
            plan_dates(QUESTION,[],'2026-12-11',TZ,unavailable,'synthetic','secret')
        self.assertEqual(len(calls),1)

    def test_bounded_upcoming_followup_retains_earlier_message_arrangements(self):
        result=plan_dates('Upcoming activities in the next seven days.',[QUESTION],'2026-12-11',TZ,
            lambda *a:reply(dict(message_dates=None,event_dates=window('2026-12-11','2026-12-17','next seven days'),clarification='')),
            'synthetic','secret')
        self.assertIsNone(result.messages)
        self.assertEqual(result.events,DateWindow(date(2026,12,11),date(2026,12,17)))
        self.assertTrue(result.contains_message('2026-12-08T18:00:00Z',TZ))

    def test_long_term_goals_can_be_an_undated_topic(self):
        result=plan_dates('What longer-term goals have I discussed?',[QUESTION],'2026-12-11',TZ,
            lambda *a:reply(plan()),'synthetic','secret')
        self.assertEqual(result,RequestDates())

    def test_stream_completes_with_clarification_instead_of_plan_error(self):
        from unittest.mock import patch
        fixture=agent_fixture.MessageAgentTests()
        client=fixture.client(lambda *a:self.fail('Clarification reached database'),[],
            date_plan=dict(message_dates=None,event_dates=window('2026-12-11','','future'),clarification=''))
        with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}):
            response=client.post('/api/assistant/answer',json=dict(question=QUESTION,consent=True,timezone=str(TZ)),
                                 headers={'Accept':'text/event-stream'})
            body=response.get_data(as_text=True)
        self.assertEqual(response.status_code,200)
        self.assertIn('event: complete',body)
        self.assertIn('date_clarification',body)
        self.assertNotIn('event: error',body)
        self.assertFalse(fixture.payloads)
        response.close()
