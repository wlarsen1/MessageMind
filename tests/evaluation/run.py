"""Evaluate real AI decisions against synthetic SQL evidence; never a production DB."""
import argparse
from contextlib import nullcontext
from server.ai.answer_events import delivering
from datetime import datetime, time
import json
import os
import re
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo
from unittest.mock import patch

from server.contacts.contact_aliases import ENVIRONMENT_KEY

from server.ai.message_agent import answer_with_tools
from server.ai.message_tools import MessageTools
from server.planning.request_dates import parse_dates, RequestDates, DateWindow
from server.planning.request_plan import SubjectPlan
from server.planning.research_planner import plan_research
from datetime import date
from server.api.cloud_server import request_json
from server.ai.ai_answers import RESEARCH_MODEL as CHAT_MODEL
from server.api.semantic_search import DIMENSIONS
from tests.evaluation.backend import FixtureBackend

CORPUS = Path(__file__).with_name('cases.json')


def fixture_clock(day, tz):
    """Opt-in historical replay clock; production continues to use real time."""
    if day is None:
        return nullcontext()
    fixed=datetime.combine(date.fromisoformat(day),time(12),tzinfo=tz)
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, target_tz=None):
            return fixed.astimezone(target_tz) if target_tz is not None else fixed.replace(tzinfo=None)
    from contextlib import ExitStack
    stack=ExitStack()
    stack.enter_context(patch('server.ai.message_agent.datetime',FrozenDateTime))
    stack.enter_context(patch('server.ai.message_tools.datetime',FrozenDateTime))
    return stack


def grade(result, expected):
    """Assert observable grounding and scope, not a model's preferred prose style."""
    failures = []
    dates = result.get('request_dates', {})
    for field in ('message_dates', 'event_dates'):
        if field in expected and dates.get(field) != expected[field]:
            failures.append(field + ' differs from the expected window')
    if 'subject_scopes' in expected and [s['scope'] for s in result.get('planned_subjects',[])] != expected['subject_scopes']:
        failures.append('Incorrect planned conversation scope')
    if 'subject_directions' in expected and [s['direction'] for s in result.get('planned_subjects',[])] != expected['subject_directions']:
        failures.append('Incorrect planned message direction')
    if len(result.get('insights',[]))<expected.get('min_insights',0):
        failures.append('Missing requested separate observations')
    sources = result.get('sources', [])
    if len(sources)<expected.get('min_sources',0):
        failures.append('Missing supporting message sources')
    guids = {row['guid'] for row in sources}
    for guid in expected.get('required_sources', []):
        if guid not in guids:
            failures.append('Missing supporting citation: ' + guid)
    for guid in expected.get('forbidden_sources', []):
        if guid in guids:
            failures.append('Unrelated citation: ' + guid)
    if 'allowed_threads' in expected and any(row.get('chat_guid') not in expected['allowed_threads'] for row in sources):
        failures.append('Citation from a different conversation thread')
    for year in expected.get('required_source_years',[]):
        if not any(row['timestamp'].startswith(year+'-') for row in sources):
            failures.append('Missing cited historical period: '+year)
    if 'history_sampling' in expected:
        samples=result.get('sampling_coverage',[])
        if len(samples)!=len(expected['history_sampling']):
            failures.append('Incorrect history-sampling strategy')
        for sample,gold in zip(samples,expected['history_sampling']):
            for field,value in gold.items():
                if field=='min_periods':
                    if sum(period['sampled_count']>0 for period in sample['periods'])<value:
                        failures.append('Insufficient historical sample periods')
                elif sample.get(field)!=value:
                    failures.append('Incorrect sampling coverage: '+field)
    if expected.get('no_sources') and (sources or result.get('context_count',0)):
        failures.append('Retrieved citations before resolving ambiguity')
    if 'insufficient' in expected and result.get('insufficient_evidence') != expected['insufficient']:
        failures.append('Incorrect evidence sufficiency')
    if expected.get('contact_choices') and len(result.get('contact_choices', [])) < 2:
        failures.append('Missing contact selection')
    if expected.get('request_state') and not isinstance(result.get('request_state'),str):
        failures.append('Missing signed conversation intent')
    if 'retrieval_mode' in expected and result.get('retrieval_mode') != expected['retrieval_mode']:
        failures.append('Incorrect answer workflow')
    answer = result.get('answer', '').casefold()
    for text in expected.get('contains', []):
        if text.casefold() not in answer:
            failures.append('Missing supported answer detail: ' + text)
    for text in expected.get('excludes', []):
        if text.casefold() in answer:
            failures.append('Unsupported answer detail: ' + text)
    for insight in result.get('insights', []):
        if any(ref not in {row['ref'] for row in sources} for ref in insight['source_ids']):
            failures.append('Answer cites an unavailable source reference')
    window = expected.get('message_dates')
    if window:
        tz = ZoneInfo('America/Denver')
        for row in sources:
            day = datetime.fromisoformat(row['timestamp'].replace('Z', '+00:00')).astimezone(tz).date().isoformat()
            if not window['start_date'] <= day <= window['end_date']:
                failures.append('Citation outside requested dates: ' + row['guid'])
    return failures


def check_fixtures(corpus, backend):
    rows = {row['guid']: row for row in backend.messages()}
    for case in corpus['answer_cases']:
        for turn in case['turns']:
            expected = turn['expect']
            required, forbidden = set(expected.get('required_sources', [])), set(expected.get('forbidden_sources', []))
            if required & forbidden or not (required | forbidden) <= rows.keys():
                raise ValueError('Invalid source expectations in ' + case['id'])
            for guid in required:
                failure = grade(dict(answer='', sources=[rows[guid]], request_dates={
                    'message_dates':expected.get('message_dates')}),
                    {key:expected[key] for key in ('message_dates','allowed_threads') if key in expected})
                if failure:
                    raise ValueError('Gold citation outside expected dates: ' + guid)
    for case in corpus['date_cases']:
        data = {kind: ({**window, 'phrase': 'fixture'} if window else None)
                for kind, window in case['expect'].items() if kind in {'message_dates','event_dates'}}
        parse_dates(json.dumps({**data, 'clarification':''}), 'fixture')
    # Verify the adapter's RPC contracts through the production tools, not just
    # the presence of fixture rows. No model response is supplied in this mode.
    tools = MessageTools(backend.rest, None, ZoneInfo(corpus['timezone']))
    kate = tools.find_contact('Kate')
    page = tools.read_messages('direct',kate['target'],None,None,'either','', 'newest',12,0)
    if not page['messages'] or any(r['guid']=='kate-decoy' for r in tools.evidence.values()):
        raise ValueError('Synthetic contact isolation failed')
    if not tools.find_group('Bird Mansion')['ambiguous']:
        raise ValueError('Duplicate group ambiguity was not preserved')
    context = backend.rest('rpc/mm_thread_context','POST',dict(p_anchor_guid='mom-move'))
    ids = {row['guid'] for row in context['messages']}
    if 'link' not in ids or 'decoy' in ids:
        raise ValueError('Synthetic same-thread context failed')
    restored = backend.rest('rpc/mm_answer_context','POST',dict(p_guids=['mom-late'],p_radius=0))
    if [row['guid'] for row in restored] != ['mom-late']:
        raise ValueError('Synthetic history revalidation failed')
    tools = MessageTools(backend.rest,None,ZoneInfo(corpus['timezone']),request_dates=RequestDates(
        messages=DateWindow(date(2026,11,18),date(2026,11,18))))
    mom = tools.find_contact('Mom')
    miss = tools.search_topic('author',mom['target'],None,None,'either','Mom casita')
    if miss['messages']:
        raise ValueError('Over-restricted query should miss this synthetic body')
    recovered = tools.recover_empty_search()
    ids = {tools.evidence[row['ref']]['guid'] for row in recovered['population_context']['messages']}
    if ids != {'mom-late'} or tools.recover_empty_search() is not None:
        raise ValueError('Bounded same-author/day recovery failed')
    tools = MessageTools(backend.rest,None,ZoneInfo(corpus['timezone']),request_dates=RequestDates(
        messages=DateWindow(date(2026,11,1),date(2026,11,10))))
    if not tools.bind_subjects([SubjectPlan('author','Mom','Received')]):
        raise ValueError('Synthetic author subject did not resolve')
    result=tools.execute('search_topic',dict(scope='direct',target='C1',start_date=None,
        end_date=None,direction='either',query='moving'))
    if {tools.evidence[r['ref']]['guid'] for r in result['messages']} != {'mom-move'}:
        raise ValueError('Author plan was narrowed to direct messages')
    restored=tools.restore_history_sources([dict(source_guids=['mom-move','decoy','mom-late'])])
    ids={tools.evidence[r['ref']]['guid'] for r in restored}
    if not {'mom-move','link'} <= ids or ids & {'decoy','mom-late'}:
        raise ValueError('Scoped follow-up citations lost context or crossed identity/date boundaries')
    if tools.coverage.searches[-1]['scope']!='author':
        raise ValueError('Plan scope was not enforced')
    from server.retrieval.conversation_sampling import sample_conversations
    tools=MessageTools(backend.rest,None,ZoneInfo(corpus['timezone']))
    if not tools.bind_subjects([SubjectPlan('direct','Rowan','either')]):
        raise ValueError('Synthetic overview identity failed')
    sample=sample_conversations(tools)[0]
    if (sample['coverage']['population_count']!=48 or sample['coverage']['sampled_count']!=24
            or {row['timestamp'][:4] for row in sample['messages']}!={'2023','2024','2025','2026'}):
        raise ValueError('Synthetic chronological overview coverage failed')
    if any(row['chat_guid']!='rowan-history' for row in tools.evidence.values()):
        raise ValueError('Overview crossed the verified conversation boundary')
    # Reproduce the reported question boundaries against production SQL without
    # claiming that an offline fixture check verifies the model's interpretation.
    from server.observability.search_trace import SearchTrace, tracing
    trace=SearchTrace()
    tz=ZoneInfo(corpus['timezone'])
    with tracing(trace),fixture_clock('2026-11-21',tz):
        tools=MessageTools(backend.rest,lambda _:([[0.0]*DIMENSIONS],0),tz)
        tools.set_request_dates(RequestDates(events=DateWindow(date(2026,11,21),date(2026,11,21))))
        tools.bind_prepared_subjects([],[])
        event_result=tools.search_event_plans('all','','2026-11-21','2026-11-21','')
        booked=tools.by_guid.get('kate-booked')
        if booked is None:
            raise ValueError('Global event lead-up did not reach the booking thread')
        automatic={tools.evidence[r['ref']]['guid'] for r in event_result['context_messages']}
        if not {'kate-day','kate-venue'}<=automatic or event_result['event_start_weekday']!='Saturday':
            raise ValueError('Event retrieval did not automatically provide the older day/venue context')
        context=tools.read_thread(booked,'older',None,12)
        snapshot=trace.snapshot()
        retained={r['message_id'] for r in snapshot['evidence']}
        context_threads={tools.evidence[r['ref']]['chat_guid'] for r in context['messages']}
        if not {'kate-day','kate-venue','kate-booked'}<=retained or context_threads!={'kate-thread'}:
            raise ValueError('Event replay lost date/venue/booking context or mixed threads')
        if snapshot['dates']['message_dates'] is not None or snapshot['dates']['event_dates']['start_date']!='2026-11-21':
            raise ValueError('Event replay restricted messages to the event day')
    tools=MessageTools(backend.rest,None,tz)
    page=tools.read_messages('all','','2025-08-15','2025-08-15','Received','','oldest',12,0)
    if {tools.evidence[r['ref']]['guid'] for r in page['messages']}!={'day-first','day-last'}:
        raise ValueError('Reported calendar-day replay crossed date/direction boundaries')
    return len(corpus['date_cases']), sum(len(case['turns']) for case in corpus['answer_cases'])


def evaluate(corpus, backend, send, model, key, suite, case_id=None, progress=None, verified_stream=False):
    report = []
    tz = ZoneInfo(corpus['timezone'])
    if suite in {'all','dates'}:
        for case in corpus['date_cases']:
            if case_id and case_id != case['id']:
                continue
            start = monotonic()
            try:
                previous_plan=None
                for previous in case.get('previous_questions',[]):
                    previous_plan,_=plan_research(previous,[],corpus['today'],tz,send,model,key,
                        MessageTools(backend.rest,None,tz),previous_plan)
                result,_=plan_research(case['question'],case.get('previous_questions',[]),corpus['today'],tz,
                    send,model,key,MessageTools(backend.rest,None,tz),previous_plan)
                failures = grade({'request_dates': result.dates.as_dict()},
                                 {k:v for k,v in case['expect'].items() if k in {'message_dates','event_dates'}})
                if result.dates.clarification:
                    failures.append('Unexpected clarification')
            except (ValueError, KeyError, TypeError, RuntimeError):
                failures = ['Date evaluation could not complete']
            report.append(dict(case=case['id'],suite='dates',failures=failures,seconds=round(monotonic()-start,2)))
            if progress:progress(report[-1])
    if suite in {'all','answers'}:
        for case in corpus['answer_cases']:
            if case_id and case_id != case['id']:
                continue
            history = []
            for index, turn in enumerate(case['turns']):
                start = monotonic()
                try:
                    # Only owner configuration is supplied by the fixture. Model
                    # interpretation and SQL retrieval still run without mocks.
                    events=[]
                    delivery=delivering(lambda event,data:events.append((event,data)),lambda:False) if verified_stream else nullcontext()
                    with delivery, fixture_clock(case.get('today'),tz), patch.dict(os.environ,{ENVIRONMENT_KEY:json.dumps(case.get('confirmed_aliases',{}))}):
                        result = answer_with_tools(turn['question'],history,tz,backend.rest,send,
                            lambda _: ([[0.0]*DIMENSIONS],0),key,model)
                    failures = grade(result,turn['expect'])
                    blocks=[data['insight'] for event,data in events if event=='paragraph']
                    if verified_stream and blocks!=result.get('insights',[]):
                        failures.append('Published paragraphs differ from final verified answer')
                    if any('request_state' in data for _,data in events):
                        failures.append('Signed context escaped before completion')
                    history.append(dict(question=turn['question'],source_guids=[r['guid'] for r in result['sources']][:6],
                                        request_state=result.get('request_state')))
                    detail = dict(performance=result.get('performance'),published_paragraphs=len(blocks),answer=result['answer'],source_guids=history[-1]['source_guids'],
                                  request_dates=result.get('request_dates'),
                                  retrieval_coverage=result.get('retrieval_coverage'),
                                  planned_subjects=result.get('planned_subjects'),sampling_coverage=result.get('sampling_coverage'))
                    detail['search_trace']=result.get('search_trace')
                except (ValueError, KeyError, TypeError, RuntimeError) as error:
                    failures,detail = ['Answer evaluation could not complete'],dict(exception_type=type(error).__name__)
                    detail['search_trace']=getattr(error,'search_trace',None)
                    status=re.search(r'Upstream request failed: (\d{3})',str(error))
                    if status:detail['upstream_status']=int(status.group(1))
                    from server.infrastructure.upstream_errors import PROVIDER_CODES
                    if getattr(error,'provider_code',None) in PROVIDER_CODES:
                        detail['provider_code']=error.provider_code
                    if hasattr(error,'code'):detail['validation_stage']=error.code
                report.append(dict(case=case['id'],turn=index+1,suite='answers',failures=failures,
                                   seconds=round(monotonic()-start,2),**detail))
                if progress:progress(report[-1])
                if failures:
                    break  # Later follow-ups depend on a successful preceding turn.
    if not report:
        raise ValueError('No evaluation cases selected')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-fixtures', action='store_true',help='Validate gold data without calling OpenAI')
    parser.add_argument('--suite',choices=['dates','answers','all'],default='all')
    parser.add_argument('--verified-paragraphs',action='store_true',help='Evaluate the independent paragraph verification path')
    parser.add_argument('--baseline',action='store_true',help='Run fixed summary, follow-up, plan and history-analysis cases')
    parser.add_argument('--repeats',type=int,choices=[1,2,3],default=1,help='Repeat the selected evaluation to expose run-to-run variation')
    parser.add_argument('--metrics-only',action='store_true',help='Save only numeric performance and pass/fail data; omit answers and model traces')
    parser.add_argument('--case',help='Run one case ID to bound API cost')
    parser.add_argument('--model',default=CHAT_MODEL)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--env-file',type=Path,help='Read only OPENAI_API_KEY from a private ignored local file')
    args = parser.parse_args()
    corpus = json.loads(CORPUS.read_text())
    database = os.getenv('MESSAGEMIND_EVAL_DATABASE_URL')
    backend = FixtureBackend(database) if database else None
    if args.check_fixtures or args.suite in {'dates','answers','all'}:
        if backend is None:
            parser.error('Set MESSAGEMIND_EVAL_DATABASE_URL to a disposable synthetic fixture database')
        date_count,answer_count = check_fixtures(corpus,backend)
        if args.check_fixtures:
            print(f'Validated {date_count} date cases and {answer_count} answer turns. No model requests made.')
            return
    if args.env_file:
        for line in args.env_file.read_text().splitlines():
            name,separator,value=line.strip().partition('=')
            if separator and name=='OPENAI_API_KEY':
                os.environ.setdefault(name,value.strip().strip('\"\''))
    key = os.getenv('OPENAI_API_KEY')
    if not key:
        parser.error('Set OPENAI_API_KEY locally to run the actual model; CI does not need this key')
    usage = {'requests':0,'tokens':0}
    planning_trace=[]
    def send(*params):
        usage['requests'] += 1
        result = request_json(*params)
        usage['tokens'] += result.get('usage',{}).get('total_tokens',0)
        name=params[2].get('response_format',{}).get('json_schema',{}).get('name')
        if not args.metrics_only and name in {'request_dates','research_references','research_population','research_subject_scopes','research_global_scope','research_evidence_strategy'}:
            planning_trace.append(dict(stage=name,output=result['choices'][0]['message'].get('content')))
        return result
    if args.baseline and (args.case or args.suite=='dates'):
        parser.error('--baseline uses its own fixed answer cases; omit --case and --suite dates')
    selected=['moving_followups','history_wide_conversation_analysis','multi_day_booking','tone_paragraph_followup'] if args.baseline else [args.case]
    report=[]
    for repeat in range(args.repeats):
        for case in selected:
            rows=evaluate(corpus,backend,send,args.model,key,'answers' if args.baseline else args.suite,case,
                lambda row:print(('FAIL' if row['failures'] else 'PASS'),row['case'],row.get('turn',''),'; '.join(row['failures']),flush=True),
                verified_stream=args.verified_paragraphs or args.baseline)
            report.extend({**row,'repeat':repeat+1} for row in rows)
    from tests.evaluation.performance_report import summarize
    summary=summarize(report)
    if args.metrics_only:
        report=[{key:row[key] for key in ('case','turn','repeat','suite','seconds','published_paragraphs','performance') if key in row}
                | {'passed':not row['failures']} for row in report]
    output = dict(model=args.model,usage=usage,results=report,
                  environment='synthetic_sql_stubbed_semantic_candidates_and_embeddings',
                  delivery_mode='verified_paragraphs' if args.verified_paragraphs or args.baseline else 'json',summary=summary,
                  **({} if args.metrics_only else {'planning_trace':planning_trace}))
    if args.output:
        args.output.write_text(json.dumps(output,indent=2)+'\n')
    print(f"Model requests: {usage['requests']}; total tokens: {usage['tokens']}")
    raise SystemExit(1 if any(not row.get('passed',not row.get('failures')) for row in report) else 0)


if __name__ == '__main__':
    main()
