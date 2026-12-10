"""Small synthetic comparison. Responses compatibility is evaluation-only."""
import argparse
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
import re
import urllib.request
import urllib.error
import json
import os
from pathlib import Path
from time import monotonic

from server.api.cloud_server import request_json
from tests.evaluation.backend import FixtureBackend
from tests.evaluation.run import CORPUS, check_fixtures, evaluate
from server.infrastructure.upstream_errors import provider_error

SOL='gpt-6.2-sol'
MODELS=('gpt-4.1',SOL)
DEFAULT_CASES=('tone_paragraph_followup','multi_day_booking')
HARD_CASES=('ambiguous_jordyn','duplicate_group_name','missing_location_evidence',
            'scope_only_transition','contact_correction_after_clarification')
CASES=DEFAULT_CASES+HARD_CASES


def cost(usage, model):
    """Standard short-context cost; reasoning is already included in output."""
    if not isinstance(usage,dict) or model not in MODELS:return None
    inp=usage.get('input_tokens' if model==SOL else 'prompt_tokens')
    out=usage.get('output_tokens' if model==SOL else 'completion_tokens')
    details=usage.get('input_tokens_details' if model==SOL else 'prompt_tokens_details') or {}
    if not isinstance(details,dict):return None
    cached=details.get('cached_tokens')
    values=[inp,out,cached]
    if model==SOL:
        writes=details.get('cache_write_tokens')
        lifetimes=details.get('cache_write_tokens_details') or {}
        if not isinstance(lifetimes,dict):return None
        short=lifetimes.get('ttl_30m_tokens')
        long=lifetimes.get('ttl_12h_tokens')
        # The requested cache TTL is 30m. Missing lifetime detail is acceptable
        # only when the provider explicitly reports no cache writes.
        if writes==0:short=long=0
        values.extend([writes,short,long])
    else:writes=short=long=0
    if any(type(v) is not int or v<0 for v in values):return None
    if cached+writes>inp or short+long!=writes:return None
    if model==SOL:
        multiplier=2 if inp>272000 else 1
        return round(((inp-cached-writes)*2*multiplier+cached*.1*multiplier+
                      short*2.5*multiplier+long*5*multiplier+out*10*(1.5 if multiplier==2 else 1))/1000000,9)
    return round(((inp-cached)*2+cached*.5+out*8)/1000000,9)


def diagnostic_send(url,method='GET',data=None,headers=None):
    """Evaluation transport: record safe error classification, never raw errors."""
    from server.infrastructure.upstream_budget import upstream_timeout
    req=urllib.request.Request(url,method=method,headers=headers or {},
        data=json.dumps(data).encode() if data is not None else None)
    try:
        with urllib.request.urlopen(req,timeout=upstream_timeout()) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        fields={}
        try:
            fields=json.loads(error.read(16000)).get('error',{})
        except (ValueError,TypeError,AttributeError):pass
        if not isinstance(fields,dict):fields={}
        text=str(fields.get('message',''))
        scopes=sorted(set(re.findall(r'\bapi\.[a-z_.]+',text)))
        failure=provider_error(error.code,url,{'error':fields})
        print('API_REJECTION',json.dumps(dict(http_status=error.code,
            scopes=[scope.rstrip('.') for scope in scopes],provider_code=failure.provider_code)),flush=True)
        raise failure from None
    except (TimeoutError,urllib.error.URLError):
        raise ValueError('Upstream connection or request timed out') from None


class PilotTransport:
    """Translate the existing research contract without changing its tools/prompts."""
    def __init__(self, model, send=request_json):
        self.model,self.send=model,send
        self.replay={}
        self.calls=[]

    def _input(self,messages):
        items=[]
        for message in messages:
            if message['role']=='tool':
                items.append(dict(type='function_call_output',call_id=message['tool_call_id'],output=message['content']))
            elif message.get('tool_calls'):
                ids=[call['id'] for call in message['tool_calls']]
                if ids[0] not in self.replay:raise ValueError('Missing verified Responses replay items')
                items.extend(deepcopy(self.replay[ids[0]]))
            else:
                items.append(dict(role='developer' if message['role']=='system' else message['role'],content=message['content']))
        return items

    def __call__(self,url,method='GET',data=None,headers=None):
        started=monotonic()
        if self.model==SOL:
            payload=dict(model=SOL,input=self._input(data['messages']),store=False,service_tier='default',
                reasoning={'effort':'low'},max_output_tokens=4096,
                include=['reasoning.encrypted_content'],prompt_cache_options={'mode':'implicit','ttl':'30m'},
                text={'format':{'type':'json_schema',**data['response_format']['json_schema']}})
            if data.get('tools'):
                payload.update(tools=[{'type':'function',**tool['function']} for tool in data['tools']],
                    tool_choice=data.get('tool_choice','auto'),parallel_tool_calls=False)
            endpoint='https://api.openai.com/v1/responses'
        else:payload=data;endpoint=url
        try:
            raw=self.send(endpoint,method,payload,headers)
        except Exception:
            self.calls.append(dict(seconds=round(monotonic()-started,3),estimated_usd=None,usage_known=False))
            raise
        usage=raw.get('usage') or {}
        tier=raw.get('service_tier','default')
        dollars=cost(usage,self.model) if tier is None or isinstance(tier,str) and tier in {'default','auto'} else None
        details=usage.get('output_tokens_details' if self.model==SOL else 'completion_tokens_details') or {}
        self.calls.append(dict(seconds=round(monotonic()-started,3),estimated_usd=dollars,usage_known=dollars is not None,
            input_tokens=usage.get('input_tokens' if self.model==SOL else 'prompt_tokens'),
            output_tokens=usage.get('output_tokens' if self.model==SOL else 'completion_tokens'),
            reasoning_tokens=details.get('reasoning_tokens')))
        # Each billed invocation gets a content-free cost line, retained in the report.
        print('API_COST',json.dumps(dict(model=self.model,call=len(self.calls),estimated_usd=dollars,
            cumulative_estimated_usd=round(sum(c['estimated_usd'] or 0 for c in self.calls),9),
            estimate_complete=all(c['usage_known'] for c in self.calls))),flush=True)
        if self.model!=SOL:return raw
        content=[];calls=[]
        output=raw.get('output') or []
        if raw.get('status')=='completed':
            for item in output:
                if item.get('type')=='function_call':
                    calls.append(dict(id=item['call_id'],type='function',function=dict(name=item['name'],arguments=item['arguments'])))
                elif item.get('type')=='message':
                    content.extend(part['text'] for part in item.get('content',[]) if part.get('type')=='output_text')
        if calls:self.replay[calls[0]['id']]=deepcopy(output)
        norm_usage=dict(prompt_tokens=usage.get('input_tokens'),completion_tokens=usage.get('output_tokens'),
                        total_tokens=usage.get('total_tokens'),prompt_tokens_details=usage.get('input_tokens_details'))
        return dict(model=raw.get('model',SOL),service_tier=raw.get('service_tier'),usage=norm_usage,
            choices=[{'message':dict(role='assistant',content=''.join(content) or None,**({'tool_calls':calls} if calls else {}))}])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--model',choices=MODELS,action='append',help='Run only a selected model; default is both')
    parser.add_argument('--case',choices=CASES,action='append',help='Run a selected case; default is the original three-turn pilot')
    args=parser.parse_args()
    database=os.getenv('MESSAGEMIND_EVAL_DATABASE_URL')
    if not database:parser.error('Set the disposable evaluation database URL')
    backend=FixtureBackend(database);corpus=json.loads(CORPUS.read_text());check_fixtures(corpus,backend)
    for line in args.env_file.read_text().splitlines():
        name,sep,value=line.strip().partition('=')
        if name=='OPENAI_API_KEY' and sep:os.environ.setdefault(name,value.strip().strip('\"\''))
    key=os.getenv('OPENAI_API_KEY')
    if not key:parser.error('A private API key is required')
    selected_cases=args.case or DEFAULT_CASES
    report=dict(date=datetime.now(ZoneInfo('America/Denver')).date().isoformat(),configuration={'sol_reasoning':'low','sol_max_output_tokens':4096,
        'sol_transport':'Responses','gpt41_transport':'Chat Completions','streaming':'verified_paragraphs',
        'environment':'fictional_SQL_data_semantic_candidates_and_embeddings_stubbed','repeats':1,
        'selected_cases':list(selected_cases),
        'intended_turns_per_model':sum(len(case['turns']) for case in corpus['answer_cases'] if case['id'] in selected_cases)},results=[])
    for model in args.model or MODELS:
        transport=PilotTransport(model,diagnostic_send)
        for case in selected_cases:
            offset=len(transport.calls)
            def progress(row):
                nonlocal offset
                batch=transport.calls[offset:];offset=len(transport.calls)
                result=dict(model=model,case=row['case'],turn=row.get('turn'),passed=not row['failures'],
                    failures=row['failures'],seconds=row['seconds'],calls=batch,
                    **{key:row[key] for key in ('exception_type','upstream_status','validation_stage') if key in row},
                    first_paragraph_ready_ms=(row.get('performance') or {}).get('first_verified_paragraph_ready_ms'),
                    estimated_usd=round(sum(call['estimated_usd'] or 0 for call in batch),9),
                    estimate_complete=all(call['usage_known'] for call in batch))
                report['results'].append(result)
                args.output.write_text(json.dumps(report,indent=2)+'\n')
                print('TURN_RESULT',json.dumps({key:value for key,value in result.items() if key not in {'calls','failures'}}),flush=True)
            evaluate(corpus,backend,transport,model,key,'answers',case,progress,verified_stream=True)
    print('PILOT_COMPLETE',flush=True)


if __name__=='__main__':main()
