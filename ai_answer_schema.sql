-- MessageMind AI answer retrieval. Run once in Supabase SQL Editor.
-- This does not index, delete, or send any message to an AI provider.
-- RPC functions are callable only using the server-side service role.
--
-- Search top embedding matches, optionally filtering by a contact/participant label.
create or replace function public.mm_answer_search(
    query_embedding extensions.vector(512),
    match_count integer default 6,
    contact_filter text default null
)
returns table(
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text,
    similarity double precision
)
language sql stable security invoker
set search_path = public, extensions
as $$
 select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
        m.conversation, m.body,
        (1 - (e.embedding <=> query_embedding))::double precision
 from public.message_embeddings e
 join public.messages m on m.guid = e.guid
 where nullif(btrim(contact_filter), '') is null
    or position(lower(btrim(contact_filter)) in lower(coalesce(m.contact_name,''))) > 0
    or position(lower(btrim(contact_filter)) in lower(coalesce(m.sender,''))) > 0
    or position(lower(btrim(contact_filter)) in lower(coalesce(m.conversation,''))) > 0
 order by e.embedding <=> query_embedding
 limit least(greatest(coalesce(match_count, 6), 1), 8)
$$;

-- Fetch a small chronological window before/after each retrieved message.
-- Only expand in the *same* nonempty conversation label, up to 4 hours away.
-- A missing conversation label means we include only the anchor itself.
create or replace function public.mm_answer_context(
    p_guids text[],
    p_radius integer default 2
)
returns table(
    anchor_guid text,
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text
)
language sql stable security invoker
set search_path = public
as $$
 with anchors as (
    select a.guid as anchor_guid, a.conversation as chat_label,
           a.timestamp as anchor_time, x.ordinality as ord
    from unnest(p_guids[1:6]) with ordinality as x(guid, ordinality)
    join public.messages a on a.guid = x.guid
 )
 select a.anchor_guid, n.guid, n.timestamp, n.direction, n.sender,
        n.contact_name, n.conversation, n.body
 from anchors a
 cross join lateral (
    (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
            m.conversation, m.body
     from public.messages m
     where m.guid = a.anchor_guid
        or (nullif(btrim(a.chat_label), '') is not null
            and m.conversation = a.chat_label
            and m.timestamp >= a.anchor_time - interval '4 hours'
            and (m.timestamp, m.guid) <= (a.anchor_time, a.anchor_guid))
     order by m.timestamp desc, m.guid desc
     limit least(greatest(coalesce(p_radius, 2), 0), 3) + 1)
    union all
    (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
            m.conversation, m.body
     from public.messages m
     where nullif(btrim(a.chat_label), '') is not null
       and m.conversation = a.chat_label
       and (m.timestamp, m.guid) > (a.anchor_time, a.anchor_guid)
       and m.timestamp <= a.anchor_time + interval '4 hours'
     order by m.timestamp asc, m.guid asc
     limit least(greatest(coalesce(p_radius, 2), 0), 3))
 ) n
 order by a.ord, n.timestamp, n.guid
$$;

revoke all on function public.mm_answer_search(extensions.vector(512),integer,text)
    from public, anon, authenticated;
revoke all on function public.mm_answer_context(text[],integer)
    from public, anon, authenticated;
grant execute on function public.mm_answer_search(extensions.vector(512),integer,text)
    to service_role;
grant execute on function public.mm_answer_context(text[],integer)
    to service_role;

-- Helpful for looking up nearby messages within large histories.
create index if not exists mm_messages_conversation_time_idx
    on public.messages(conversation, timestamp, guid);
