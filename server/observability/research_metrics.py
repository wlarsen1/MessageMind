"""Content-free, request-local research timing and reported-token accounting.

Never retain arbitrary request/response fields, exception text, URLs or identifiers.
Rates are versioned estimates, not invoices; unknown usage is never called free.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
from time import monotonic

RATE_DATE = '2026-11-30'
# USD per million tokens: input, cached input, output. Standard API rates.
# https://developers.openai.com/api/docs/models/gpt-4.1
# https://developers.openai.com/api/docs/models/gpt-4.1-mini
# https://developers.openai.com/api/docs/models/text-embedding-3-small
RATES = {'gpt-4.1': (2.0,.5,8.0), 'gpt-4.1-2025-04-14': (2.0,.5,8.0),
         'gpt-4.1-mini': (.4,.1,1.6), 'gpt-4.1-mini-2025-04-14': (.4,.1,1.6),
         'text-embedding-3-small': (.02,.02,0.0)}
LOGGER = logging.getLogger(__name__)
if not LOGGER.handlers:
    LOGGER.addHandler(logging.StreamHandler())
LOGGER.setLevel(logging.INFO)
LOGGER.propagate = False

_current = ContextVar('research_metrics', default=None)
PHASES = frozenset({'setup','planning','searching','verifying'})


def integer(value):
    return value if type(value) is int and 0 <= value <= 100000000 else None


class ResearchMetrics:
    def __init__(self, clock=monotonic):
        self.clock=clock
        self.started=self.changed=clock()
        self.phase='setup'
        self.phases={phase:0.0 for phase in sorted(PHASES)}
        self.calls=[]
        self.first_paragraph=None
        self.paragraphs=0
        self.finished=None
        self.overflow_calls=0

    def stage(self, phase):
        if phase not in PHASES:
            return
        now=self.clock()
        self.phases[self.phase]+=max(0,now-self.changed)
        self.changed=now
        self.phase=phase

    def paragraph(self):
        if self.first_paragraph is None:
            self.first_paragraph=max(0,self.clock()-self.started)
        self.paragraphs+=1

    def _record(self, kind, start, result=None, model=None, embedding=False):
        usage=result.get('usage') if isinstance(result,dict) else None
        usage=usage if isinstance(usage,dict) else {}
        inp=integer(usage.get('total_tokens' if embedding else 'prompt_tokens'))
        out=0 if embedding else integer(usage.get('completion_tokens'))
        details=usage.get('prompt_tokens_details')
        cached=0 if embedding else integer(details.get('cached_tokens')) if isinstance(details,dict) else None
        valid=inp is not None and out is not None and (cached is None or cached<=inp)
        rate=RATES.get(model) if isinstance(model,str) else None
        cost=None
        tier=result.get('service_tier','default') if isinstance(result,dict) else 'default'
        if valid and rate and isinstance(tier,str) and tier in {'default','auto'}:
            cache=cached or 0
            cost=round(((inp-cache)*rate[0]+cache*rate[1]+out*rate[2])/1000000,9)
        if len(self.calls)<64:
            self.calls.append(dict(kind=kind,phase=self.phase,
                elapsed_ms=round(max(0,self.clock()-start)*1000,3),
                model=model if rate else 'unpriced',usage_known=valid,
                input_tokens=inp if valid else None,output_tokens=out if valid else None,
                cached_input_tokens=cached if valid else None,
                cache_assumed_uncached=valid and cached is None,
                estimated_usd=cost))
        else:
            self.overflow_calls+=1

    def model_request(self, send):
        def wrapped(url, method='GET', data=None, headers=None):
            from server.observability.search_trace import operation
            start=self.clock()
            kind='model'
            if self.phase=='verifying':
                payload=data if isinstance(data,dict) else {}
                format_=payload.get('response_format') or {}
                format_=format_ if isinstance(format_,dict) else {}
                schema=format_.get('json_schema') or {}
                schema=schema.get('name') if isinstance(schema,dict) else None
                kind='paragraph_review' if schema=='message_paragraph' else 'whole_review'
            result=None
            try:
                payload=data if isinstance(data,dict) else {}
                format_=payload.get('response_format')
                schema=format_.get('json_schema') if isinstance(format_,dict) else None
                name=schema.get('name') if isinstance(schema,dict) else None
                operation_name=('paragraph_review' if name=='message_paragraph' else 'answer_review') if self.phase=='verifying' else name or 'investigation'
                with operation(operation_name):
                    result=send(url,method,data,headers)
                return result
            finally:
                model=result.get('model') if isinstance(result,dict) else None
                if model is None and isinstance(data,dict):model=data.get('model')
                self._record(kind,start,result,model)
        return wrapped

    def database(self, rest):
        def wrapped(*args,**kwargs):
            from server.observability.search_trace import operation
            start=self.clock()
            try:
                with operation('database'):
                    return rest(*args,**kwargs)
            finally:
                if len(self.calls)<64:
                    self.calls.append(dict(kind='database',phase=self.phase,
                        elapsed_ms=round(max(0,self.clock()-start)*1000,3)))
                else:self.overflow_calls+=1
        return wrapped

    def embedding(self, embed, model):
        def wrapped(*args,**kwargs):
            start=self.clock()
            tokens=None
            try:
                result=embed(*args,**kwargs)
                tokens=result[1]
                return result
            finally:
                self._record('embedding',start,{'usage':{'total_tokens':tokens}},model,embedding=True)
        return wrapped

    def finish(self, outcome):
        if self.finished is None:
            self.stage(self.phase)
            self.finished=self.clock()
        ai=[call for call in self.calls if call['kind']!='database']
        known=[call for call in ai if call['estimated_usd'] is not None]
        return dict(version=1,outcome=outcome if outcome in {'complete','cancelled','failed'} else 'failed',
            total_ms=round(max(0,self.finished-self.started)*1000,3),
            first_verified_paragraph_ready_ms=round(self.first_paragraph*1000,3) if self.first_paragraph is not None else None,
            published_paragraphs=self.paragraphs,
            phases_ms={key:round(value*1000,3) for key,value in self.phases.items()},
            ai_calls=len(ai),database_calls=len(self.calls)-len(ai),
            input_tokens=sum(c['input_tokens'] or 0 for c in ai),
            output_tokens=sum(c['output_tokens'] or 0 for c in ai),
            cached_input_tokens=sum(c['cached_input_tokens'] or 0 for c in ai),
            unpriced_or_unknown_calls=len(ai)-len(known),
            estimated_usd=round(sum(c['estimated_usd'] for c in known),9),
            estimate_complete=len(ai)==len(known) and not self.overflow_calls,
            overflow_calls=self.overflow_calls,rate_date=RATE_DATE,calls=list(self.calls))


@contextmanager
def measuring(metrics):
    token=_current.set(metrics)
    try:yield metrics
    finally:_current.reset(token)


def note_stage(stage):
    current=_current.get()
    if current:current.stage(stage)


def note_paragraph():
    current=_current.get()
    if current:current.paragraph()


def log_metrics(metrics):
    # Gunicorn/Render capture this existing application log; no analytics service.
    LOGGER.info('research_performance %s',json.dumps(metrics,separators=(',',':')))
