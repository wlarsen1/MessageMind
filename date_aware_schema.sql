-- MessageMind date-aware AI answers. Apply ONCE in Supabase SQL Editor.
-- Read-only function. Existing tables/functions/sync and embeddings are unchanged.
-- The date range filters WHEN a message was sent, not when an event will occur.
create or replace function public.mm_answer_search_dated(
    query_embedding extensions.vector(512),
    match_count integer default 6,
    contact_filter text default null,
    sent_after timestamptz default null,
    sent_before timestamptz default null
)
returns table(
    guid text, "timestamp" timestamptz, direction text, sender text,
    contact_name text, conversation text, body text, similarity double precision
)
language sql stable security invoker
set search_path = public, extensions
as $$
 select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
        m.conversation, m.body,
        (1 - (e.embedding <=> query_embedding))::double precision as similarity
 from public.message_embeddings e
 join public.messages m on m.guid=e.guid
 where (sent_after is null or m.timestamp >= sent_after)
   and (sent_before is null or m.timestamp < sent_before)
   and (nullif(btrim(contact_filter), '') is null
        or position(lower(btrim(contact_filter)) in lower(coalesce(m.contact_name, ''))) > 0
        or position(lower(btrim(contact_filter)) in lower(coalesce(m.sender, ''))) > 0
        or position(lower(btrim(contact_filter)) in lower(coalesce(m.conversation, ''))) > 0)
 order by e.embedding <=> query_embedding
 limit least(greatest(coalesce(match_count,6),1),8)
$$;

revoke all on function public.mm_answer_search_dated(
    extensions.vector(512), integer, text, timestamptz, timestamptz
) from public, anon, authenticated;
grant execute on function public.mm_answer_search_dated(
    extensions.vector(512), integer, text, timestamptz, timestamptz
) to service_role;

-- Optional safe smoke test after creation: returns only a count, never message text.
-- select count(*) from public.mm_answer_search_dated(
--     (select embedding from public.message_embeddings limit 1),
--     6, null, now() - interval '30 days', now()
-- );
