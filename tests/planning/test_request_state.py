"""Conversation plans stay authoritative across referential follow-ups."""
from datetime import date
import json
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from server.planning.followup_context import validated_history
from server.planning.request_dates import DateWindow, RequestDates
from server.planning.request_plan import RequestPlan, SubjectPlan
from server.planning.research_planner import compile_scopes
from server.planning.request_state import RequestStateCodec, InvalidRequestState


class RequestStateTests(unittest.TestCase):
    def test_daily_coverage_is_bounded_and_signed_without_names_or_message_text(self):
        from hashlib import sha256
        from dataclasses import replace
        keys=tuple(sha256(str(i).encode()).hexdigest()[:32] for i in range(64))
        codec=RequestStateCodec('synthetic')
        plan=RequestPlan(RequestDates(),evidence_strategy='daily_overview',daily_covered=keys)
        token=codec.dump(plan,'A day summary',ZoneInfo('UTC'))
        self.assertLessEqual(len(token),4096)
        self.assertEqual(codec.load(token,'A day summary',ZoneInfo('UTC')).daily_covered,keys)
        invalid=codec.dump(replace(plan,daily_covered=('untrusted name',)),'A day summary',ZoneInfo('UTC'))
        with self.assertRaises(InvalidRequestState):codec.load(invalid,'A day summary',ZoneInfo('UTC'))

    def setUp(self):
        self.plan=RequestPlan(RequestDates(messages=DateWindow(date(2026,11,1),date(2026,11,10))),
                              (SubjectPlan('author','my mom','Received'),))
        self.question='What did my mom say about moving in early November 2026?'
        self.tz=ZoneInfo('America/Denver')
        self.codec=RequestStateCodec('synthetic-private-key')

    def test_overview_strategy_survives_signed_followup_state(self):
        from dataclasses import replace
        plan=replace(self.plan,evidence_strategy='conversation_overview')
        token=self.codec.dump(plan,'Analyze this conversation',self.tz)
        decoded=self.codec.load(token,'Analyze this conversation',self.tz)
        self.assertEqual(decoded.evidence_strategy,'conversation_overview')

    def test_signed_plan_roundtrip_and_bounded_browser_history(self):
        token=self.codec.dump(self.plan,self.question,self.tz)
        history=validated_history([dict(question=self.question,answer='',source_guids=[],request_state=token)])
        self.assertEqual(history[0]['request_state'],token)
        self.assertEqual(self.codec.load(token,self.question,self.tz),self.plan)
        self.assertNotIn('synthetic-private-key',token)
        with self.assertRaises(ValueError):
            validated_history([dict(question=self.question,answer='',source_guids=[],request_state='x'*4097)])

    def test_tampering_wrong_turn_timezone_key_and_expiration_rejected(self):
        token=self.codec.dump(self.plan,self.question,self.tz)
        for codec,value,question,tz in (
            (self.codec,token+'x',self.question,self.tz),
            (self.codec,token,'A different question?',self.tz),
            (self.codec,token,self.question,ZoneInfo('UTC')),
            (RequestStateCodec('rotated-key'),token,self.question,self.tz)):
            with self.assertRaises(InvalidRequestState):codec.load(value,question,tz)
        with patch('itsdangerous.timed.time.time',return_value=1):
            old=self.codec.dump(self.plan,self.question,self.tz)
        with self.assertRaises(InvalidRequestState):self.codec.load(old,self.question,self.tz)

    def test_scope_compiler_cannot_replace_identity_or_name_a_contact(self):
        refs=[dict(kind='person',phrase='my mom',previous=self.plan.subjects[0])]
        result=compile_scopes({'S0':dict(scope='one_to_one_exchange',direction='keep')},refs)
        self.assertEqual(result,(SubjectPlan('direct','my mom','Received'),))
        result=compile_scopes({'S0':dict(scope='keep',direction='keep')},refs)
        self.assertEqual(result,self.plan.subjects)
        with self.assertRaises(ValueError):
            compile_scopes({'S0':dict(scope='named_group',direction='both_sides')},refs)

    def test_group_direction_compiler_keeps_named_thread_reference(self):
        refs=[dict(kind='group',phrase='Bird Mansion',previous=SubjectPlan('group','Bird Mansion','either'))]
        result=compile_scopes({'S0':dict(scope='named_group',direction='sent_by_you')},refs)
        self.assertEqual(result,(SubjectPlan('group','Bird Mansion','Sent'),))
