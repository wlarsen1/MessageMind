"""Plan dates and research subjects once, independently of retrieved evidence."""
from copy import deepcopy
from dataclasses import dataclass
import json
import re

from server.request_dates import FORMAT as DATE_FORMAT, INSTRUCTIONS as DATE_INSTRUCTIONS, RequestDates, parse_dates
from server.subject_transitions import transition_subjects


class InvalidRequestPlan(ValueError):
    """The model could not produce a valid plan after one bounded correction."""
    def __init__(self,code='invalid_contract'):
        self.code=code
        super().__init__('The requested scope could not be interpreted safely.')


def validation_feedback(error):
    # Only static validator messages are returned. Never log a raw model plan
    # or interpolate JSON/date parse exceptions containing request data.
    errors={
        'Invalid research plan fields':('plan_fields','Return every required field, with no additional fields.'),
        'No verified plan to inherit':('inheritance','Use replace/clear when previous_plan is null; inherit requires an existing plan, empty scope_updates and empty subject_change.'),
        'Subject change must be grounded in the current question':('change_reference','Copy subject_change literally from the current question, even for an initial replace/clear plan.'),
        'Subject transition conflicts with the requested subjects':('transition_shape','Use subjects only for replace. Use scope_updates only for rescope. Clear has neither.'),
        'Scope changes need an existing subject':('scope_reference','Rescope needs previous subjects and nonempty scope_updates. Without previous_plan, reconstruct the subject with replace.'),
        'Subject must be grounded in the request':('subject_reference',
            'For replace with previous_plan, a new identity phrase must appear literally in the CURRENT question or explicit contact filter. '
            'An old name from previous questions is not a replacement. For the same person with a different conversation scope, '
            'use subject_action=rescope, subjects=[], and scope_updates selecting the existing subject_index. '
            'For a continuation use inherit. Without previous_plan, copy the identity literally from the allowed request text.'),
        'A pronoun cannot replace a saved contact reference':('pronoun_reference','Use inherit/rescope with the prior contact; do not resolve a pronoun as a saved name.'),
        'Date phrase is not grounded in the question':('date_reference','Copy each date phrase literally from the current or inherited question, without paraphrasing.'),
        'Author research must use received messages':('author_direction','Use Received for author scope.'),
        'Unresolved requests cannot retrieve subjects':('clarification_conflict','For clarification, return empty subjects and null date windows.'),
    }
    code,hint=errors.get(str(error),('invalid_contract','Check the required fields, date windows, subject types and transition contract.'))
    return code,hint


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
SCHEMA['properties']['subject_action']={'type':'string','enum':['inherit','rescope','replace','clear']}
SCHEMA['properties']['subject_change']={'type':'string','maxLength':100}
SCHEMA['properties']['scope_updates']={'type':'array','maxItems':4,'items':{
    'type':'object','properties':{
        'subject_index':{'type':'integer','minimum':0,'maximum':3},
        'scope':{'type':'string','enum':['keep','author','direct']},
        'direction':{'type':'string','enum':['keep','either','Received','Sent']}},
    'required':['subject_index','scope','direction'],'additionalProperties':False}}
SCHEMA['required'].extend(['subject_action','subject_change','scope_updates'])
INSTRUCTIONS = DATE_INSTRUCTIONS + """
Also identify the requested research subjects BEFORE seeing messages.
Use author when the question asks what a person said, mentioned, asked or told
someone. This includes their received messages in BOTH direct and group chats.
Use direct for exchanges WITH a person or relationship/tone analysis. Do not
assume one-to-one scope merely because the question says 'conversation'.
Use group for an explicitly named group, preserving its name. Within a group,
attribute statements to the actual speakers. A group scope requires a specific
named thread. A generic request to include group chats is author research for
the person, never a group name. Prefer an explicitly NAMED group boundary when
the question names both that group and a person.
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
For an ordinary continuation, use subject_action=inherit, subjects=[], scope_updates=[]
and subject_change="". This preserves the actual earlier subject, scope and direction;
do not reconstruct them from previous question text. A date-only change also
inherits subjects. For a change of conversation scope or direction WITHOUT a new
person, use subject_action=rescope and subjects=[]; supply scope_updates for the
zero-based subject_index in previous_plan. The server retains the contact reference.
For example, restricting to one-to-one messages changes scope to direct. Use
direction=keep for a scope-only change; change direction only when requested.
Use scope=keep for a direction-only change, including in a named group.
Use either when explicitly asking for exchanges in both directions. Never
try to resolve 'she', 'her' or 'our' as new contact names. Use replace only for an
explicit new person or named group in the CURRENT question. Use clear for a
new global question. For rescope/replace/clear, copy the current wording that establishes
that change into subject_change (a literal substring, at most 100 characters).
Use scope_updates=[] unless rescoping. Without previous_plan, use replace/clear
and resolve intent from the questions. An unresolved contact still has a prior
intent plan: a correction can replace it, a continuation can inherit it, and an
unrelated topic can clear it. Every contact is re-resolved before any retrieval.
Even when replacing a subject scope, keep inherited dates unless the question
changes them. Never infer a scope change merely from a short referential follow-up.
"""


def parse_plan(content,question,previous_questions=(),contact_filter='',previous_plan=None):
    data=json.loads(content)
    if not isinstance(data,dict) or set(data)!={'message_dates','event_dates','clarification','subjects',
                                             'subject_action','subject_change','scope_updates'}:
        raise ValueError('Invalid research plan fields')
    subjects=data.pop('subjects')
    action,change=data.pop('subject_action'),data.pop('subject_change')
    updates=data.pop('scope_updates')
    subjects=transition_subjects(action,change,subjects,updates,previous_plan,question)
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
        references={'she','her','he','him','they','them','we','us','our','ours','you','your','me','my'}
        if isinstance(phrase,str) and phrase.strip().casefold() in references:
            raise ValueError('A pronoun cannot replace a saved contact reference')
        if action=='replace' and previous_plan is not None:
            texts=[question,contact_filter]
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
    messages=[{'role':'system','content':INSTRUCTIONS},
              {'role':'user','content':json.dumps(dict(question=question,
                  previous_questions=previous_questions,today=today,timezone=str(tz),
                  contact_filter=contact_filter,previous_plan=previous_plan.as_dict() if previous_plan else None),ensure_ascii=False)}]
    for attempt in range(2):
        result=request_json('https://api.openai.com/v1/chat/completions','POST',{
        'model':model,'temperature':0,'max_completion_tokens':750,'response_format':FORMAT,
        'messages':messages},
        {'Authorization':'Bearer '+api_key,'Content-Type':'application/json'})
        content=result['choices'][0]['message']['content']
        try:
            return parse_plan(content,question,previous_questions,contact_filter,previous_plan)
        except (ValueError,TypeError,KeyError) as error:
            code,hint=validation_feedback(error)
            if attempt:
                raise InvalidRequestPlan(code) from None
            messages=[*messages,{'role':'assistant','content':content},
                      {'role':'user','content':json.dumps(dict(validation_error=code,correction=hint,
                          instruction='Return a corrected plan under the original request boundaries. Do not retrieve messages.'))}]
