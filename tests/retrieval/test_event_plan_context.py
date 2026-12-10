"""Event discovery includes bounded same-thread context before the model answers."""
import unittest
from datetime import date
from zoneinfo import ZoneInfo
from unittest.mock import patch

from server.ai.message_tools import MessageTools, sent_weekday
from server.planning.request_dates import RequestDates, DateWindow
from tests.ai.test_message_agent import row, population


class EventPlanContextTests(unittest.TestCase):
    def test_booking_in_third_thread_automatically_includes_older_day_and_venue(self):
        tz=ZoneInfo('America/Denver')
        recent=[row('project',chat_guid='project-thread',timestamp='2026-11-20T20:00:00Z',body='Friday?'),
                row('project-reply',chat_guid='project-thread',timestamp='2026-11-20T20:05:00Z',body='I will bring notes.'),
                row('unrelated',chat_guid='other-thread'),
                row('booked',chat_guid='kate-thread',direction='Sent',timestamp='2026-11-18T00:37:00Z',body='We got it booked.'),
                row('accepted',chat_guid='kate-thread'),row('decoy',chat_guid='another-kate-thread')]
        day=row('day',chat_guid='kate-thread',timestamp='2026-11-16T20:00:00Z',body='Saturday works!')
        venue=row('venue',chat_guid='kate-thread',direction='Sent',timestamp='2026-11-17T20:24:00Z',body='7:45 at Escapes in Time in Orem')
        expanded=[]
        def rest(path,method,data):
            if path=='rpc/mm_tool_messages':return population([] if data.get('p_query') else recent)
            if path in {'rpc/mm_hybrid_answer_search','rpc/mm_answer_search'}:return []
            self.assertEqual(path,'rpc/mm_thread_context')
            anchor=next(r for r in recent if r['guid']==data['p_anchor_guid'])
            expanded.append(anchor['chat_guid'])
            return dict(available=True,messages=[day,venue,anchor] if anchor['chat_guid']=='kate-thread' else [anchor])
        tools=MessageTools(rest,lambda _:([[0.0]],0),tz)
        tools.set_request_dates(RequestDates(events=DateWindow(date(2026,11,21),date(2026,11,21))))
        result=tools.search_event_plans('all','','2026-11-21','2026-11-21','')
        self.assertEqual(expanded,['project-thread','other-thread','kate-thread','another-kate-thread'])
        self.assertEqual(result['event_start_weekday'],'Saturday')
        self.assertEqual({r['ref'] for r in result['context_messages']} & {tools.by_guid['day'],tools.by_guid['venue']},
                         {tools.by_guid['day'],tools.by_guid['venue']})
        self.assertTrue(tools.evidence[tools.by_guid['day']]['context_only'])
        self.assertFalse(tools.evidence[tools.by_guid['booked']]['context_only'])
        self.assertEqual(tools.evidence[tools.by_guid['project']]['sent_weekday'],'Friday')
        self.assertFalse(result['complete'])

    def test_context_expansion_is_bounded_and_keeps_message_date_constraints(self):
        from server.retrieval.evidence_windows import attach_context
        tools=MessageTools(None,None,ZoneInfo('UTC'))
        tools.set_request_dates(RequestDates(messages=DateWindow(date(2026,11,3),date(2026,11,3))))
        anchors=tools._remember([row(str(i),chat_guid='thread-'+str(i)) for i in range(6)])
        with patch.object(tools,'read_thread',return_value=dict(messages=[])) as read:
            attach_context(tools,dict(messages=anchors),max_threads=4,page_size=4)
            self.assertEqual(read.call_count,4)
            self.assertTrue(all(c.args[3]==4 for c in read.call_args_list))
            attach_context(tools,dict(messages=anchors),max_threads=4,page_size=4)
            self.assertEqual(read.call_count,4)
        self.assertEqual(tools.request_dates.messages.start,date(2026,11,3))

    def test_calendar_metadata_never_guesses_from_invalid_or_unzoned_timestamps(self):
        self.assertIsNone(sent_weekday(None,ZoneInfo('UTC')))
        self.assertIsNone(sent_weekday('invalid',ZoneInfo('UTC')))
        self.assertIsNone(sent_weekday('2026-11-21T20:00:00',ZoneInfo('UTC')))
        self.assertEqual(sent_weekday('2026-11-21T00:30:00Z',ZoneInfo('America/Denver')),'Friday')

class EventCalendarTests(unittest.TestCase):
    def test_calendar_resolves_local_weekdays_without_selecting_an_event_or_mixing_sources(self):
        from server.retrieval.event_calendar import source_calendars
        evidence={'M1':dict(ref='M1',timestamp='2026-11-16T20:00:00Z',body='PRIVATE_BODY'),
                  'M2':dict(ref='M2',timestamp='2026-11-21T00:30:00Z'),
                  'M3':dict(ref='M3',timestamp='invalid')}
        calendar=source_calendars(evidence,[dict(start_date='2026-11-21',end_date='2026-11-21')],ZoneInfo('America/Denver'))
        self.assertEqual(calendar[0]['weekday_dates']['Saturday'],['2026-11-21','2026-11-28'])
        self.assertEqual(calendar[1]['sent_weekday'],'Friday')
        self.assertEqual(calendar[1]['weekday_dates']['Friday'],['2026-11-20','2026-11-27'])
        self.assertEqual([r['source_ref'] for r in calendar],['M1','M2'])
        self.assertNotIn('PRIVATE_BODY',str(calendar))
        self.assertEqual(source_calendars(evidence,[],ZoneInfo('UTC')),[])

    def test_answer_review_receives_calendar_arithmetic_with_existing_proof_sources(self):
        from server.ai.message_agent import _review_answer
        from tests.ai.test_message_agent import finish
        tools=MessageTools(None,None,ZoneInfo('America/Denver'))
        tools.event_windows=[dict(start_date='2026-11-21',end_date='2026-11-21')]
        tools._remember([row('day',timestamp='2026-11-16T20:00:00Z',body='Saturday works!')])
        payloads=[]
        def send(url,method,payload,headers):
            payloads.append(payload)
            return {'choices':[{'message':finish('Verified',['M1'])}]}
        _review_answer(finish('Draft',['M1']),tools,send,'gpt-4.1','fictional-key','What plans today?')
        import json
        data=json.loads(payloads[0]['messages'][1]['content'])
        self.assertEqual(data['source_calendars'][0]['source_ref'],'M1')
        self.assertEqual(data['target_event_windows'][0]['start_weekday'],'Saturday')
        self.assertEqual(data['verified_sources'][0]['body'],'Saturday works!')

class EventCitationTests(unittest.TestCase):
    def test_event_citations_keep_loaded_date_venue_confirmation_without_adding_another_thread(self):
        from server.ai.message_agent import _finish
        from tests.ai.test_message_agent import finish
        tools=MessageTools(None,None,ZoneInfo('America/Denver'))
        tools._remember([row('booked',chat_guid='kate-thread'),row('day',chat_guid='kate-thread'),
                         row('venue',chat_guid='kate-thread'),row('decoy',chat_guid='another-thread')])
        tools.event_context_refs={'kate-thread':{'M1','M2','M3'},'another-thread':{'M4'}}
        result=_finish(finish('The event was booked.',['M1','M3']),tools,1,1)
        self.assertEqual(result['insights'][0]['source_ids'],['M1','M3','M2'])
        self.assertEqual({s['guid'] for s in result['sources']},{'booked','day','venue'})
        tools.event_context_refs={}
        result=_finish(finish('Only this source was cited.',['M1']),tools,1,1)
        self.assertEqual(result['insights'][0]['source_ids'],['M1'])
