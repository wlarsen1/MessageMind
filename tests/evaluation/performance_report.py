"""Small-sample descriptive summaries, never inferred message or contact data."""
from statistics import median


def summarize(rows):
    groups={}
    kinds={}
    phases={}
    for row in rows:
        metrics=row.get('performance')
        if not metrics:continue
        group=groups.setdefault((row['case'],row.get('turn',1)),[])
        group.append((metrics,not row.get('failures')))
        for phase,elapsed in metrics.get('phases_ms',{}).items():
            phases.setdefault(phase,dict(elapsed_ms=0,ai_calls=0,estimated_usd=0))['elapsed_ms']+=elapsed
        for call in metrics.get('calls',[]):
            kind=kinds.setdefault(call['kind'],dict(calls=0,elapsed_ms=0,estimated_usd=0))
            kind['calls']+=1
            kind['elapsed_ms']+=call['elapsed_ms']
            kind['estimated_usd']+=call.get('estimated_usd') or 0
            if call['kind']!='database':
                phase=phases.setdefault(call['phase'],dict(elapsed_ms=0,ai_calls=0,estimated_usd=0))
                phase['ai_calls']+=1
                phase['estimated_usd']+=call.get('estimated_usd') or 0
    results=[]
    for (case,turn),entries in groups.items():
        all_metrics=[metric for metric,_ in entries]
        timings=[metric['total_ms'] for metric in all_metrics]
        first=[metric['first_verified_paragraph_ready_ms'] for metric in all_metrics
               if metric['first_verified_paragraph_ready_ms'] is not None]
        results.append(dict(case=case,turn=turn,runs=len(entries),passed=sum(ok for _,ok in entries),
            median_total_ms=round(median(timings),3),min_total_ms=min(timings),max_total_ms=max(timings),
            median_first_ready_ms=round(median(first),3) if first else None,
            median_phases_ms={phase:round(median(metric['phases_ms'][phase] for metric in all_metrics),3) for phase in all_metrics[0]['phases_ms']},
            median_ai_calls=median(metric['ai_calls'] for metric in all_metrics),
            median_estimated_usd=round(median(metric['estimated_usd'] for metric in all_metrics),9),
            estimate_complete=all(metric['estimate_complete'] for metric in all_metrics)))
    return dict(cases=results,by_phase={phase:{key:round(value,9) for key,value in stats.items()} for phase,stats in phases.items()},by_call_kind={key:{field:round(value,9) for field,value in stats.items()}
        for key,stats in kinds.items()},
        sample_note='Descriptive only. Small repeated synthetic fixture sample; no production SLA or percentile claim.')
