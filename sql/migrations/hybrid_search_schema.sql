-- MessageMind hybrid retrieval v1 (read-only). Run in Supabase SQL Editor.
-- Combines semantic vector search with indexed full-text search using
-- reciprocal rank fusion (RRF). Does not reindex messages or call OpenAI.
-- Keyword matching can retrieve messages WITHOUT embeddings; the explicit
-- per-question AI consent still governs any message excerpts sent to OpenAI.
-- Existing semantic and dated search RPCs remain unchanged for fallback.

create index if not exists mm_messages_body_fts_idx
on public.messages using gin (to_tsvector('english', coalesce(body, '')));

create or replace function public.mm_hybrid_answer_search(
    query_embedding extensions.vector(512),
    search_text text,
    match_count integer default 24,
    contact_filter text default null,
    sent_after timestamptz default null,
    sent_before timestamptz default null
)
returns table (
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text,
    similarity double precision,
    hybrid_score double precision,
    semantic_rank integer,
    keyword_rank integer
)
language sql stable security invoker
set search_path = public, extensions
as $$
  with params as (
      select websearch_to_tsquery('english', left(coalesce(search_text,''),500)) as tsq
  ),
  semantic_top as materialized (
      select m.guid, (e.embedding <=> query_embedding)::double precision as distance
      from public.message_embeddings e
      join public.messages m on m.guid = e.guid
      where (sent_after is null or m.timestamp >= sent_after)
        and (sent_before is null or m.timestamp < sent_before)
        and (nullif(btrim(contact_filter),'') is null
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.contact_name,''))) > 0
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.sender,''))) > 0
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.conversation,''))) > 0)
      order by e.embedding <=> query_embedding
      limit 60
  ),
  semantic_ranked as (
      select guid, (row_number() over(order by distance, guid))::integer as srank,
             (1.0-distance)::double precision as sim
      from semantic_top
  ),
  lexical_top as materialized (
      select m.guid, ts_rank_cd(to_tsvector('english',coalesce(m.body,'')),p.tsq) as text_rank
      from public.messages m
      cross join params p
      where p.tsq <> ''::tsquery
        and to_tsvector('english',coalesce(m.body,'')) @@ p.tsq
        and (sent_after is null or m.timestamp >= sent_after)
        and (sent_before is null or m.timestamp < sent_before)
        and (nullif(btrim(contact_filter),'') is null
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.contact_name,''))) > 0
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.sender,''))) > 0
          or position(lower(btrim(contact_filter)) in lower(coalesce(m.conversation,''))) > 0)
      order by text_rank desc, m.timestamp desc, m.guid
      limit 60
  ),
  lexical_ranked as (
      select guid, (row_number() over(order by text_rank desc, guid))::integer as lrank
      from lexical_top
  ),
  fused as (
      select coalesce(s.guid,l.guid) as guid, s.srank, l.lrank, s.sim,
             ((case when s.srank is not null then 1.0/(40+s.srank) else 0 end)
             +(case when l.lrank is not null then 1.15/(40+l.lrank) else 0 end))::double precision as rrf
      from semantic_ranked s
      full outer join lexical_ranked l on l.guid=s.guid
  )
  select m.guid,m.timestamp,m.direction,m.sender,m.contact_name,
         m.conversation,m.body, f.sim as similarity,
         f.rrf as hybrid_score,f.srank as semantic_rank,f.lrank as keyword_rank
  from fused f
  join public.messages m on m.guid=f.guid
  order by f.rrf desc,m.timestamp desc,m.guid
  limit least(greatest(coalesce(match_count,24),1),30)
$$;

revoke all on function public.mm_hybrid_answer_search(
    extensions.vector(512),text,integer,text,timestamptz,timestamptz
) from public, anon, authenticated;
grant execute on function public.mm_hybrid_answer_search(
    extensions.vector(512),text,integer,text,timestamptz,timestamptz
) to service_role;

-- Safe smoke test after installation. Returns only a count, not message contents.
-- SELECT COUNT(*) FROM public.mm_hybrid_answer_search(
--   (SELECT embedding FROM public.message_embeddings LIMIT 1),
--   'dinner plans', 24, NULL, NULL, NULL
-- );
