"""Bounded day-wide retrieval, balanced by stable thread rather than activity."""
from collections import OrderedDict
from hashlib import sha256
from urllib.parse import urlencode

PAGE_SIZE=12
MAX_SCAN=240
MAX_EVIDENCE=24
DAILY_STRATEGIES={'daily_overview','daily_remaining'}


def conversation_key(row):
    # Never collapse two threads merely because they share a display name.
    key=('chat:'+row['chat_guid']) if row.get('chat_guid') else 'message:'+str(row.get('guid'))
    return sha256(key.encode()).hexdigest()[:32]


def prior_cited_conversations(tools,history):
    """Compatibility for a signed day plan created before coverage was recorded.

    Citation hints are not proof: re-read only metadata under the retained day.
    No names or assistant prose can supply a thread identity.
    """
    guids=history[-1].get('source_guids',[])[:6] if history else []
    if not guids:return ()
    quoted=['"'+guid.replace('\\','\\\\').replace('"','\\"')+'"' for guid in guids]
    rows=tools.rest('messages?'+urlencode({'select':'guid,timestamp,chat_guid',
        'guid':'in.('+','.join(quoted)+')','limit':len(guids)}),'GET')
    if not isinstance(rows,list) or any(row.get('guid') not in guids for row in rows):
        raise ValueError('Invalid previous citation metadata')
    return tuple(dict.fromkeys(conversation_key(row) for row in rows if row.get('chat_guid')
        and tools.request_dates.contains_message(row.get('timestamp'),tools.tz)))


def sample_day(tools):
    dates=tools.request_dates.messages
    if (not tools.population_bound or tools.bound_subjects or not dates or dates.start!=dates.end):
        raise ValueError('Daily summary requires a verified global single-day scope')
    base=tools._filters('all','',None,None,tools.global_direction)
    def read(order,offset):
        return tools._query({**base,'p_query':'','p_order':order,'p_limit':PAGE_SIZE,'p_offset':offset})
    first=read('oldest',0)
    total=first['total_count']
    rows=list(first['messages'])
    consistent=True
    if total<=MAX_SCAN:
        pages=[('oldest',offset) for offset in range(PAGE_SIZE,total,PAGE_SIZE)]
    else:
        # Read both ends on very busy days; do not call this a complete day.
        pages=[('oldest',offset) for offset in range(PAGE_SIZE,MAX_SCAN//2,PAGE_SIZE)]
        pages += [('newest',offset) for offset in range(0,MAX_SCAN//2,PAGE_SIZE)]
    for order,offset in pages:
        page=read(order,offset)
        consistent &= page['total_count']==total
        rows.extend(page['messages'])
    unique={row['guid']:row for row in rows}
    scan_complete=consistent and len(unique)==total
    eligible=[row for row in unique.values() if conversation_key(row) not in tools.daily_exclusions]
    eligible.sort(key=lambda row:(row['timestamp'],row['guid']))
    threads=OrderedDict()
    for row in eligible:
        threads.setdefault(conversation_key(row),[]).append(row)
    queues=[]
    for messages in threads.values():
        # Include beginning/end context, then depth, without one busy thread
        # taking all evidence slots before another thread gets any.
        order=list(dict.fromkeys([0,len(messages)-1,len(messages)//2,*range(len(messages))]))
        queues.append([messages[index] for index in order])
    picked=[]
    for index in range(max(map(len,queues),default=0)):
        for queue in queues:
            if index<len(queue) and len(picked)<MAX_EVIDENCE:
                picked.append(queue[index])
        if len(picked)>=MAX_EVIDENCE:break
    messages=tools._remember(picked)
    included={conversation_key(row) for row in tools.evidence.values()}
    conversations=[]
    for key,thread in threads.items():
        refs=[tools.by_guid[row['guid']] for row in thread if row['guid'] in tools.by_guid]
        conversations.append(dict(name=thread[0].get('conversation') or thread[0].get('contact_name') or 'Unnamed conversation',
                                  source_ids=refs,message_count=len(thread),count_exact=scan_complete))
    for index,conversation in enumerate(conversations):
        conversation['conversation_id']='D'+str(index+1)
        if sum(item['name']==conversation['name'] for item in conversations)>1:
            conversation['display_hint']='One of several distinct threads with this saved name; do not combine their details.'
    truncated=sum(len(str(row.get('body') or ''))>900 or len(str(row.get('link_preview_title') or ''))>500
                  for row in picked if row['guid'] in tools.by_guid)
    coverage=dict(method='conversation_balanced_day',name="Day's conversations",first_date=dates.start.isoformat(),
                  last_date=dates.end.isoformat(),population_count=len(eligible),population_count_exact=scan_complete,
                  sampled_count=len(messages),scanned_count=len(unique),day_total=total,
                  conversation_count=len(threads),sampled_conversations=len(included),
                  scan_complete=scan_complete,complete=scan_complete and len(messages)==len(eligible) and not truncated,
                  truncated_messages=truncated,periods=[])
    tools.overview_samples.append(coverage)
    tools.daily_conversations=conversations
    tools.daily_required=included
    start,end=tools._effective_dates(base)
    tools.coverage.record('overview','all','',start,end,base['p_direction'],'',total,len(messages))
    fact=None
    if scan_complete:
        fact=dict(kind='population_count',scope='all',target='',direction=base['p_direction'],query='',
                  start_date=start,end_date=end,total_count=len(eligible),
                  sent=sum(row['direction']=='Sent' for row in eligible),
                  received=sum(row['direction']=='Received' for row in eligible),
                  subject=("across the day's conversations not summarized earlier" if tools.daily_exclusions else 'across all conversations'),
                  fact_id='F'+str(len(tools.facts)+1))
        tools.facts.append(fact)
    return [dict(coverage=coverage,messages=messages,conversations=conversations,population_fact=fact,
                 notice='Cover every listed conversation with sources; distinguish chats with the same name. '
                        'Use message content and context, not fragment lists. Counts are separate from content coverage. '
                        'If scan_complete is false, undiscovered conversations may remain; never claim everybody was covered.')]
