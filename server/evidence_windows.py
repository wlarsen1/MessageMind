"""Bounded same-thread context for topic anchors, separate from primary hits."""


def attach_context(tools,result):
    context=[]
    for source in result.get('messages',[]):
        record=tools.evidence.get(source.get('ref'),{})
        thread=record.get('chat_guid')
        if not thread or thread in tools.hydrated_threads or len(tools.hydrated_threads)>=2:
            continue
        tools.hydrated_threads.add(thread)
        try:
            page=tools.read_thread(source['ref'],'around',None,3)
            context.extend(page['messages'])
        except (ValueError,TypeError,KeyError):
            continue
    return {**result,'context_messages':list({row['ref']:row for row in context}.values()),
            'context_notice':'Neighbors are context only. Preserve speaker attribution and the requested date bounds.'}
