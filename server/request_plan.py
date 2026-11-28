"""Plan dates and research subjects once, independently of retrieved evidence."""
from copy import deepcopy
from dataclasses import dataclass
import json
import re

from server.request_dates import FORMAT as DATE_FORMAT, INSTRUCTIONS as DATE_INSTRUCTIONS, RequestDates, parse_dates


@dataclass(frozen=True)
class SubjectPlan:
    scope: str
    phrase: str
    direction: str

    def as_dict(self):
        return dict(scope=self.scope,phrase=self.phrase,direction=self.direction)


@dataclass(frozen=True)
class RequestPlan:
    dates: RequestDates
    subjects: tuple = ()

    def as_dict(self):
        return {**self.dates.as_dict(),'subjects':[subject.as_dict() for subject in self.subjects]}


FORMAT = deepcopy(DATE_FORMAT)
FORMAT['json_schema']['name'] = 'message_request_plan'
SCHEMA = FORMAT['json_schema']['schema']
SCHEMA['properties']['subjects'] = {'type':'array','maxItems':4,'items':{
    'type':'object','properties':{
        'scope':{'type':'string','enum':['author','direct','group']},
        'phrase':{'type':'string','minLength':1,'maxLength':100},
        'direction':{'type':'string','enum':['either','Received','Sent']}},
    'required':['scope','phrase','direction'],'additionalProperties':False}}
SCHEMA['required'].append('subjects')
SCHEMA['properties']['subject_action']={'type':'string','enum':['inherit','replace','clear']}
SCHEMA['properties']['subject_change']={'type':'string','maxLength':100}
SCHEMA['required'].extend(['subject_action','subject_change'])
INSTRUCTIONS = DATE_INSTRUCTIONS + """
Also identify the requested research subjects BEFORE seeing messages.
Use author when the question asks what a person said, mentioned, asked or told
someone. This includes their received messages in BOTH direct and group chats.
Use direct for exchanges WITH a person or relationship/tone analysis. Do not
assume one-to-one scope merely because the question says 'conversation'.
Use group for an explicitly named group, preserving its name. Within a group,
attribute statements to the actual speakers. Prefer the explicit group boundary
over an additional contact boundary when both appear in the question.
Copy each subject's literal reference from the question (such as 'my mom').
Never use a pronoun as a saved contact name; inherit the earlier literal reference.
For a follow-up, inherit the subject and scope from previous questions unless
explicitly replaced. A new named subject replaces inherited subjects. An unrelated
global question has no subjects. Do not choose an identity based on data availability.
The optional explicit contact filter is also a permitted source of a contact phrase.
Use Received for author scope. For direct/group use either unless the question
explicitly asks for the owner's Sent messages or Received messages. Return up to
four separately requested subjects; use [] for global research. Do not invent names.
Ask a clarification if the requested subjects cannot be resolved from the wording.
When previous_plan is supplied, it is the server-verified plan of the last turn.
For an ordinary continuation, use subject_action=inherit, subjects=[] and
subject_change="". This preserves the actual earlier subject, scope and direction;
do not reconstruct them from previous question text. A date-only change also
inherits subjects. Use replace only for an explicit new person/group or explicit
change of conversation scope/direction in the CURRENT question. Use clear for a
new global question. For replace/clear, copy the current wording that establishes
that change into subject_change (a literal substring, at most 100 characters).
Without previous_plan, use replace/clear and resolve intent from the questions.
Even when replacing a subject scope, keep inherited dates unless the question
changes them. Never infer a scope change merely from a short referential follow-up.
"""


def parse_plan(content,question,previous_questions=(),contact_filter='',previous_plan=None):
    data=json.loads(content)
    if not isinstance(data,dict) or set(data)!={'message_dates','event_dates','clarification','subjects',
                                             'subject_action','subject_change'}:
        raise ValueError('Invalid research plan fields')
    subjects=data.pop('subjects')
    action,change=data.pop('subject_action'),data.pop('subject_change')
    if action not in {'inherit','replace','clear'} or not isinstance(change,str) or len(change)>100:
        raise ValueError('Invalid subject transition')
    if action=='inherit':
        if previous_plan is None or change:
            raise ValueError('No verified plan to inherit')
        subjects=[subject.as_dict() for subject in previous_plan.subjects]
    elif not change.strip() or change.casefold() not in question.casefold():
        raise ValueError('Subject change must be grounded in the current question')
    elif (action=='clear' and subjects) or (action=='replace' and not subjects):
        raise ValueError('Subject transition conflicts with the requested subjects')
    dates=parse_dates(json.dumps(data),question,previous_questions)
    if not isinstance(subjects,list) or len(subjects)>4:
        raise ValueError('Invalid research subjects')
    texts=[question,*previous_questions,contact_filter,
           *(subject.phrase for subject in previous_plan.subjects)] if previous_plan else [question,*previous_questions,contact_filter]
    planned=[]
    seen=set()
    for subject in subjects:
        if not isinstance(subject,dict) or set(subject)!={'scope','phrase','direction'}:
            raise ValueError('Invalid research subject')
        scope,phrase,direction=(subject[key] for key in ('scope','phrase','direction'))
        if scope not in {'author','direct','group'} or direction not in {'either','Sent','Received'}:
            raise ValueError('Invalid subject scope')
        if (not isinstance(phrase,str) or not 1<=len(phrase.strip())<=100
                or not any(re.search(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",text,re.I) for text in texts if text)):
            raise ValueError('Subject must be grounded in the request')
        if scope=='author' and direction!='Received':
            raise ValueError('Author research must use received messages')
        if phrase.casefold() in seen:
            raise ValueError('Repeated or conflicting subject')
        seen.add(phrase.casefold())
        planned.append(SubjectPlan(scope,phrase.strip(),direction))
    if dates.clarification and planned:
        raise ValueError('Unresolved requests cannot retrieve subjects')
    return RequestPlan(dates,tuple(planned))


def plan_request(question,previous_questions,today,tz,request_json,model,api_key,contact_filter='',previous_plan=None):
    result=request_json('https://api.openai.com/v1/chat/completions','POST',{
        'model':model,'temperature':0,'max_completion_tokens':750,'response_format':FORMAT,
        'messages':[{'role':'system','content':INSTRUCTIONS},
                    {'role':'user','content':json.dumps(dict(question=question,
                        previous_questions=previous_questions,today=today,timezone=str(tz),
                        contact_filter=contact_filter,previous_plan=previous_plan.as_dict() if previous_plan else None),ensure_ascii=False)}]},
        {'Authorization':'Bearer '+api_key,'Content-Type':'application/json'})
    return parse_plan(result['choices'][0]['message']['content'],question,previous_questions,contact_filter,previous_plan)
