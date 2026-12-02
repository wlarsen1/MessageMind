"""Bounded same-thread context for topic anchors, separate from primary hits."""


def attach_context(tools,result,*,max_threads=2,page_size=3,event=False):
    context=[]
    for source in result.get('messages',[]):
        record=tools.evidence.get(source.get('ref'),{})
        thread=record.get('chat_guid')
        if not thread or thread in tools.hydrated_threads or len(tools.hydrated_threads)>=max_threads:
            continue
        tools.hydrated_threads.add(thread)
        try:
            page=tools.read_thread(source['ref'],'around',None,page_size)
            context.extend(page['messages'])
            if event:
                tools.event_context_refs.setdefault(thread,set()).update(row['ref'] for row in page['messages'])
        except (ValueError,TypeError,KeyError):
            continue
    return {**result,'context_messages':list({row['ref']:row for row in context}.values()),
            'context_notice':'Neighbors are context only. Preserve speaker attribution and the requested date bounds.'}
