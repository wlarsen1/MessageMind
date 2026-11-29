"""Conversation plans stay authoritative across referential follow-ups."""
from datetime import date
import json
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from server.followup_context import validated_history
from server.request_dates import DateWindow, RequestDates
from server.request_plan import RequestPlan, SubjectPlan, parse_plan
from server.request_state import RequestStateCodec, InvalidRequestState


class RequestStateTests(unittest.TestCase):
    def setUp(self):
        self.plan=RequestPlan(RequestDates(messages=DateWindow(date(2026,11,1),date(2026,11,10))),
                              (SubjectPlan('author','my mom','Received'),))
        self.question='What did my mom say about moving in early November 2026?'
        self.tz=ZoneInfo('America/Denver')
        self.codec=RequestStateCodec('synthetic-private-key')

    def proposal(self,action='inherit',change='',subjects=None,updates=()):
        return json.dumps(dict(message_dates=dict(start_date='2026-11-01',end_date='2026-11-10',
            phrase='early November 2026'),event_dates=None,clarification='',subject_action=action,
            subject_change=change,subjects=subjects or [],scope_updates=list(updates)))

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

    def test_inherit_preserves_author_even_if_proposed_subject_silently_narrows(self):
        proposal=self.proposal(subjects=[dict(scope='direct',phrase='my mom',direction='either')])
        result=parse_plan(proposal,'Which places were those?',[self.question],previous_plan=self.plan)
        self.assertEqual(result,self.plan)

    def test_explicit_scope_change_and_unrelated_global_request_are_allowed(self):
        question='Now only the one-to-one texts with my mom.'
        content=self.proposal('replace','one-to-one',
            [dict(scope='direct',phrase='my mom',direction='either')])
        result=parse_plan(content,question,[self.question],previous_plan=self.plan)
        self.assertEqual(result.subjects,(SubjectPlan('direct','my mom','either'),))
        content=json.loads(self.proposal('clear','all conversations'))
        content['message_dates']=None
        result=parse_plan(json.dumps(content),'Summarize all conversations.',[self.question],previous_plan=self.plan)
        self.assertFalse(result.subjects)
        self.assertIsNone(result.dates.messages)

    def test_change_from_old_question_cannot_justify_replacement(self):
        content=self.proposal('replace','my mom',[dict(scope='direct',phrase='my mom',direction='either')])
        with self.assertRaises(ValueError):
            parse_plan(content,'Which places were those?',[self.question],previous_plan=self.plan)

    def test_date_override_keeps_subject_scope(self):
        content=json.loads(self.proposal())
        content['message_dates']=dict(start_date='2026-11-18',end_date='2026-11-18',phrase='November 18, 2026')
        result=parse_plan(json.dumps(content),'Now only look at November 18, 2026.',
                          [self.question],previous_plan=self.plan)
        self.assertEqual(result.subjects,self.plan.subjects)
        self.assertEqual(result.dates.messages,DateWindow(date(2026,11,18),date(2026,11,18)))

    def test_scope_only_transition_keeps_identity_without_re_resolving_pronoun(self):
        content=self.proposal('rescope','one-to-one',updates=[
            dict(subject_index=0,scope='direct',direction='keep')])
        result=parse_plan(content,'Only use our one-to-one messages for the same dates. What did she say?',
                          [self.question],previous_plan=self.plan)
        self.assertEqual(result.subjects,(SubjectPlan('direct','my mom','Received'),))
        self.assertEqual(result.dates,self.plan.dates)

    def test_rescope_rejects_unknown_indices_group_conversion_and_identity_replacement(self):
        for updates in ([dict(subject_index=1,scope='direct',direction='either')],
                        [dict(subject_index=0,scope='group',direction='either')],
                        [dict(subject_index=0,scope='direct',direction='Sent')]*2):
            with self.assertRaises(ValueError):
                parse_plan(self.proposal('rescope','one-to-one',updates=updates),
                           'Only one-to-one messages.',[self.question],previous_plan=self.plan)
        content=self.proposal('replace','one-to-one',
                             [dict(scope='direct',phrase='she',direction='either')])
        with self.assertRaises(ValueError):
            parse_plan(content,'Only one-to-one. What did she say?',[self.question],previous_plan=self.plan)

    def test_direction_only_change_keeps_named_group_identity(self):
        previous=RequestPlan(self.plan.dates,(SubjectPlan('group','Bird Mansion','either'),))
        result=parse_plan(self.proposal('rescope','I sent',updates=[
            dict(subject_index=0,scope='keep',direction='Sent')]),
            'Only messages I sent.',[self.question],previous_plan=previous)
        self.assertEqual(result.subjects,(SubjectPlan('group','Bird Mansion','Sent'),))
