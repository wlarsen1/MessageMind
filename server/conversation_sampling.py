"""Bounded chronological sampling across the verified requested population.

Equal time strata give older and middle periods a chance to appear even when the
latest day is busy. This is a transparent sample, not a representative survey or
complete history. Existing scoped SQL enforces identities and message dates.
"""
from datetime import datetime, timedelta, timezone

MAX_SAMPLE_MESSAGES = 24
MAX_PERIODS = 4


def instant(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)


def sample_conversations(tools):
    if not tools.population_bound or not tools.bound_subjects:
        raise ValueError('Conversation sampling requires verified subjects')
    budget = MAX_SAMPLE_MESSAGES // len(tools.bound_subjects)
    results = []
    for binding in tools.bound_subjects:
        results.append(sample_population(tools, binding, budget))
    return results


def sample_population(tools, binding, budget):
    scope, target = binding['scope'], binding['target']
    base = tools._filters(scope, target, None, None, binding['direction'])

    def read(order='oldest', limit=1, offset=0, bounds=None):
        return tools._query({**base, **(bounds or {}), 'p_query':'',
                             'p_order':order, 'p_limit':limit, 'p_offset':offset})

    first = read()
    total = first['total_count']
    if (type(first.get('sent')) is not int or type(first.get('received')) is not int
            or first['sent'] + first['received'] != total):
        raise ValueError('Inconsistent overview population counts')
    start_date, end_date = tools._effective_dates(base)
    fact = {**tools._fact_scope(scope,target,''), **binding,
            'start_date':start_date,'end_date':end_date,'query':'',
            'total_count':total,'sent':first['sent'],'received':first['received'],
            'fact_id':'F'+str(len(tools.facts)+1)}
    tools.facts.append(fact)
    periods = []
    if total <= budget:
        rows = []
        for offset in range(0,total,12):
            rows.extend(read(limit=min(12,total-offset),offset=offset)['messages'])
        periods.append((None,None,total,rows))
    else:
        last = read('newest')
        if not first['messages'] or not last['messages']:
            raise ValueError('Overview population changed during lookup')
        lower = instant(first['messages'][0]['timestamp'])
        upper = instant(last['messages'][0]['timestamp']) + timedelta(microseconds=1)
        width = upper - lower
        count = min(MAX_PERIODS,max(1,budget//2),max(1,width//timedelta(microseconds=1)))
        bounds = [lower + width*index/count for index in range(count+1)]
        for index,(left,right) in enumerate(zip(bounds,bounds[1:])):
            limit = budget//count + (index < budget%count)
            rows = []
            period_total = 0
            for offset in range(0,limit,12):
                page = read('newest' if index==count-1 else 'oldest',
                            limit=min(12,limit-offset),offset=offset,
                            bounds={'p_start':left.isoformat(),'p_end':right.isoformat()})
                period_total = page['total_count']
                rows.extend(page['messages'])
            periods.append((left,right,period_total,rows))
    # Register one record per period before adding depth, so the evidence byte
    # limit cannot consume every slot on the earliest window alone.
    interleaved = [rows[index] for index in range(max((len(rows) for _,_,_,rows in periods),default=0))
                   for _,_,_,rows in periods if index < len(rows)]
    tools._remember(interleaved)
    messages = []
    windows = []
    for left,right,count,rows in periods:
        records = tools._remember(rows)
        messages.extend(records)
        days = sorted(instant(row['timestamp']).astimezone(tools.tz).date().isoformat() for row in rows)
        windows.append(dict(start_date=left.astimezone(tools.tz).date().isoformat() if left else (days[0] if days else None),
                            end_date=(right-timedelta(microseconds=1)).astimezone(tools.tz).date().isoformat() if right else (days[-1] if days else None),
                            population_count=count,sampled_count=len(records)))
    messages = list({row['ref']:row for row in messages}.values())
    days = sorted(instant(row['timestamp']).astimezone(tools.tz).date().isoformat() for row in messages)
    summary = dict(scope=scope,name=tools.planned_subjects()[tools.bound_subjects.index(binding)]['name'],
                   population_count=total,sampled_count=len(messages),complete=len(messages)==total,
                   method='chronological_time_strata',periods=windows,
                   first_date=days[0] if days else None,last_date=days[-1] if days else None)
    tools.overview_samples.append(summary)
    tools.coverage.record('overview',scope,target,start_date,end_date,base['p_direction'],'',total,len(messages))
    return dict(coverage=summary,messages=messages,population_fact=fact,
                notice='Selected chronological windows, not every message or a statistically representative sample. '
                       'Describe changes only when supported by cited messages from the relevant periods.')
