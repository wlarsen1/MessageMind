"""Signed, bounded conversation plans; never store message text or credentials."""
from datetime import date
from hashlib import sha256
import hmac
import re

from itsdangerous import URLSafeTimedSerializer, BadData

from server.planning.request_dates import DateWindow, RequestDates
from server.planning.request_plan import RequestPlan, SubjectPlan


class InvalidRequestState(ValueError):
    pass


class RequestStateCodec:
    def __init__(self, secret):
        # Domain separation keeps the API credential itself out of the signer
        # and every token. Rotating that credential expires old conversations.
        key=hmac.new(secret.encode(),b'MessageMind request state v1',sha256).digest()
        self.serializer=URLSafeTimedSerializer(key,salt='conversation-plan',
                                             signer_kwargs={'digest_method':sha256})

    def dump(self, plan, question, tz):
        return self.serializer.dumps(dict(version=1,question=sha256(question.encode()).hexdigest(),
                                          timezone=str(tz),plan=plan.as_dict()))

    def load(self, token, question, tz):
        try:
            data=self.serializer.loads(token,max_age=86400)
            if (data['version']!=1 or data['timezone']!=str(tz)
                    or data['question']!=sha256(question.encode()).hexdigest()):
                raise ValueError('Conversation state does not match this turn')
            value=data['plan']
            def window(item):
                return DateWindow(date.fromisoformat(item['start_date']),date.fromisoformat(item['end_date'])) if item else None
            covered=value.get('daily_covered',[])
            if (not isinstance(covered,list) or len(covered)>64 or any(
                    not isinstance(key,str) or not re.fullmatch(r'[a-f0-9]{32}',key) for key in covered)):
                raise ValueError('Invalid daily coverage')
            return RequestPlan(RequestDates(window(value['message_dates']),window(value['event_dates'])),
                               tuple(SubjectPlan(**subject) for subject in value['subjects']),value.get('global_direction','either'),value.get('evidence_strategy','investigate'),tuple(covered))
        except (BadData,ValueError,KeyError,TypeError) as error:
            raise InvalidRequestState('Conversation context expired or changed. Start a new conversation.') from error
