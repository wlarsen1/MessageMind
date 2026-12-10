"""Bounded, request-local diagnostics returned only to the authenticated owner.

No message bodies, query text, addresses, credentials, provider output or error
text. Never log this snapshot or persist it. Performance logs remain content-free.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import monotonic

_current = ContextVar('private_search_trace', default=None)
STAGES = {'setup', 'planning', 'searching', 'verifying'}
OPERATIONS = {'request_dates', 'research_references', 'research_population',
              'research_global_scope', 'research_subject_scopes', 'research_evidence_strategy',
              'investigation', 'answer_review', 'paragraph_review', 'database',
              'find_contact', 'find_group', 'read_messages', 'count_messages',
              'search_topic', 'search_event_plans', 'message_activity',
              'open_context', 'read_thread', 'recovery', 'citation_check'}


def text(value, limit=250):
    return value[:limit] if isinstance(value, str) else None


class SearchTrace:
    def __init__(self):
        self.started=monotonic()
        self.stage='setup'
        self.tools=None
        self.plan=None
        self.resolved=None
        self.dates_ready=False
        self.events=[]
        self.resolutions=[]
        self.omitted=0
        self.published_guids=set()
        self.last_failure=None
        self.upstream_failure=None

    def record(self, operation, status, **counts):
        operation=operation if isinstance(operation,str) and operation in OPERATIONS else 'investigation'
        status=status if status in {'complete','failed','scope_rejected','invalid_result'} else 'failed'
        if status!='complete':self.last_failure=dict(stage=self.stage,operation=operation,status=status)
        if len(self.events)>=64:
            self.omitted+=1
            return
        safe={key:value for key,value in counts.items()
              if key in {'returned','total_count','new_evidence','accepted_claims','rejected_claims'} and type(value) is int and value>=0}
        self.events.append(dict(stage=self.stage, operation=operation,status=status,
            elapsed_ms=round((monotonic()-self.started)*1000), **safe))

    def snapshot(self, result=None, *, outcome='failed'):
        tools=self.tools
        dates=tools.request_dates.as_dict() if tools is not None else {}
        # Do not retain the original date phrase or free-form clarification.
        windows={key:({field:text(window.get(field),10) for field in ('start_date','end_date')}
                      if isinstance(window,dict) else None)
                 for key,window in dates.items() if key in {'message_dates','event_dates'}}
        subjects=[]
        if tools is not None:
            for binding in tools.bound_subjects[:4]:
                store=tools.groups if binding['scope']=='group' else tools.contacts
                subject=store[binding['target']]
                subjects.append(dict(target=text(binding['target']),name=text(subject.get('name')),
                    scope=binding['scope'],direction=binding['direction'],chat_id=text(subject.get('chat_guid'))))
        evidence=[]
        cited=self.published_guids | {row.get('guid') for row in (result or {}).get('sources',[])}
        if tools is not None:
            for ref,row in list(tools.evidence.items())[:36]:
                evidence.append(dict(ref=text(ref),message_id=text(row.get('guid')),chat_id=text(row.get('chat_guid')),
                    conversation=text(row.get('conversation')),timestamp=text(row.get('timestamp'),40),
                    direction=row.get('direction') if row.get('direction') in {'Sent','Received'} else None,
                    context_only=row.get('context_only') is True,cited=row.get('guid') in cited))
        searches=[]
        if tools is not None:
            for search in tools.coverage.searches[:48]:
                searches.append({key:value for key,value in search.items() if key in {
                    'kind','scope','target','start_date','end_date','direction','query_present',
                    'total_count','returned','offset'}})
        mode=(result or {}).get('retrieval_mode')
        status=('needs_clarification' if mode in {'contact_resolution','date_clarification'} else
                'insufficient_evidence' if (result or {}).get('insufficient_evidence') else outcome)
        return dict(version=1,status=status,stage=self.stage,timezone=text(str(tools.tz),64) if tools is not None else None,
            dates=windows,date_status=('needs_clarification' if tools is not None and tools.request_dates.clarification else
                                      'planned' if self.dates_ready else 'not_planned'),
            subjects=subjects,identity_resolved=self.resolved,
            strategy=self.plan.evidence_strategy if self.plan and self.resolved else None,
            global_direction=self.plan.global_direction if self.plan and self.resolved and not self.plan.subjects else None,
            evidence=evidence,searches=searches,events=list(self.events),
            resolutions=list(self.resolutions),
            last_problem=self.last_failure,
            upstream_failure=self.upstream_failure,
            truncated=bool(self.omitted or tools is not None and len(tools.coverage.searches)>48),
            failure_stage=self.stage if outcome=='failed' else None)


@contextmanager
def tracing(trace):
    token=_current.set(trace)
    try:yield trace
    finally:_current.reset(token)


def current_trace():
    return _current.get()


def trace_stage(stage):
    trace=current_trace()
    if trace and stage in STAGES:trace.stage=stage


@contextmanager
def operation(name):
    trace=current_trace()
    try:
        yield
    except Exception as error:
        if trace:
            from server.infrastructure.upstream_errors import UpstreamError
            if isinstance(error,UpstreamError):
                trace.upstream_failure=dict(service=error.service,http_status=error.http_status,
                    provider_code=error.provider_code,
                    **({'database_code':error.database_code} if error.database_code else {}))
            trace.record(name,'failed')
        raise
    else:
        if trace:trace.record(name,'complete')


def error_trace(error):
    value=getattr(error,'search_trace',None)
    return {'search_trace':value} if isinstance(value,dict) and value.get('version')==1 else {}


def identity_lookup(kind):
    """Capture metadata selection without contact addresses or selection keys."""
    def decorate(method):
        @wraps(method)
        def wrapped(tools,name):
            trace=current_trace()
            with operation('find_group' if kind=='group' else 'find_contact'):
                result=method(tools,name)
            if trace:
                if len(trace.resolutions)<16:
                    candidates=[]
                    matches=result.get('groups',[]) if kind=='group' else [result] if result.get('resolved') else []
                    if len(matches)>8:trace.omitted+=1
                    for match in matches[:8]:
                        saved=(tools.groups if kind=='group' else tools.contacts).get(match.get('target'),{})
                        candidates.append(dict(target=text(match.get('target')),name=text(match.get('name')),
                                               chat_id=text(saved.get('chat_guid'))))
                    trace.resolutions.append(dict(kind=kind,reference=text(name,100),candidates=candidates,
                        status='ambiguous' if result.get('ambiguous') or result.get('choices') else
                               'resolved' if candidates else 'unmatched'))
                else:trace.omitted+=1
            return result
        return wrapped
    return decorate
