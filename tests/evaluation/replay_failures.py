"""Bounded GPT-4.1 replays of reported question styles against fictional SQL data."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from tests.evaluation.backend import FixtureBackend
from tests.evaluation.model_pilot import PilotTransport, diagnostic_send
from tests.evaluation.run import CORPUS, check_fixtures, evaluate

CASES=('reported_kate_vibes','reported_calendar_day','reported_today_plans')


def trace_summary(trace):
    """Fixture-only identifiers and structured decisions; no names or text."""
    if not isinstance(trace,dict):return None
    return {key:trace.get(key) for key in ('status','stage','date_status','dates',
        'identity_resolved','strategy','global_direction','last_problem','failure_stage','upstream_failure','truncated')} | dict(
        subjects=[{key:subject.get(key) for key in ('scope','direction','target','chat_id')}
                  for subject in trace.get('subjects',[])],
        evidence=[{key:row.get(key) for key in ('message_id','chat_id','cited','context_only')}
                  for row in trace.get('evidence',[])],
        searches=trace.get('searches',[]),events=trace.get('events',[]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--case',choices=CASES,action='append')
    parser.add_argument('--include-fixture-answer',action='store_true',help='Include fictional answer text in the local report for diagnosis; never use for production data')
    args=parser.parse_args()
    database=os.getenv('MESSAGEMIND_EVAL_DATABASE_URL')
    if not database:parser.error('Set the disposable fixture database URL')
    backend=FixtureBackend(database)
    corpus=json.loads(CORPUS.read_text());check_fixtures(corpus,backend)
    for line in args.env_file.read_text().splitlines():
        name,sep,value=line.strip().partition('=')
        if name=='OPENAI_API_KEY' and sep:os.environ.setdefault(name,value.strip().strip('\"\''))
    key=os.getenv('OPENAI_API_KEY')
    if not key:parser.error('A private API key is required')
    transport=PilotTransport('gpt-4.1',diagnostic_send)
    report=dict(date=datetime.now(ZoneInfo('America/Denver')).date().isoformat(),model='gpt-4.1',
        environment='fictional_SQL_data_semantic_candidates_and_embeddings_stubbed',
        selected_cases=args.case or list(CASES),results=[])
    offset=0
    def progress(row):
        nonlocal offset
        batch=transport.calls[offset:];offset=len(transport.calls)
        result=dict(case=row['case'],turn=row.get('turn'),passed=not row['failures'],failures=row['failures'],
            seconds=row['seconds'],diagnostics=trace_summary(row.get('search_trace')),
            calls=batch,estimated_usd=round(sum(call['estimated_usd'] or 0 for call in batch),9),
            estimate_complete=all(call['usage_known'] for call in batch))
        result.update({key:row[key] for key in ('upstream_status','provider_code') if key in row})
        if args.include_fixture_answer and 'answer' in row:result['fixture_answer']=row['answer']
        report['results'].append(result)
        args.output.write_text(json.dumps(report,indent=2)+'\n')
        print('REPLAY_RESULT',json.dumps({key:result[key] for key in ('case','turn','passed','failures','seconds','estimated_usd','estimate_complete')}),flush=True)
    for case in report['selected_cases']:
        if report['results'] and report['results'][-1].get('upstream_status'):
            break  # A provider rejection is not a search failure; do not repeat it.
        evaluate(corpus,backend,transport,'gpt-4.1',key,'answers',case,progress,verified_stream=True)
    print('REPLAY_COMPLETE',flush=True)
    raise SystemExit(1 if any(not row['passed'] for row in report['results']) else 0)


if __name__=='__main__':main()
