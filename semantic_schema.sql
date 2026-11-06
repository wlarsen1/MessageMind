-- MessageMind semantic search v1. Run once in Supabase SQL Editor.
-- This adds an OPT-IN index. Nothing is sent to OpenAI by executing this SQL.
-- Back up your database and review privacy/storage settings first.
create schema if not exists extensions;
create extension if not exists vector with schema extensions;

create table if not exists public.message_embeddings (
    guid text primary key references public.messages(guid) on delete cascade,
    embedding extensions.vector(512) not null,
    created_at timestamptz not null default now()
);
alter table public.message_embeddings enable row level security;
revoke all on public.message_embeddings from anon, authenticated;
-- Privileged server uses Supabase secret key; never send to browser.

create or replace function public.mm_next_unindexed(p_limit integer default 10)
returns table(guid text, body text)
language sql stable security invoker
set search_path = public, extensions
as $$
 select m.guid, m.body
 from public.messages as m
 left join public.message_embeddings as e on e.guid=m.guid
 where e.guid is null and length(btrim(m.body)) > 0
 order by m.timestamp desc, m.apple_id desc nulls last
 limit least(greatest(coalesce(p_limit,10),1),20)
$$;

create or replace function public.mm_semantic_search(
    query_embedding extensions.vector(512),
    match_count integer default 20
)
returns table (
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
        (1 - (e.embedding <=> query_embedding))::double precision as similarity
 from public.message_embeddings as e
 join public.messages as m on m.guid=e.guid
 order by e.embedding <=> query_embedding
 limit least(greatest(coalesce(match_count,20),1),30)
$$;

create or replace function public.mm_semantic_status()
returns jsonb
language sql stable security invoker
set search_path = public
as $$
 select jsonb_build_object(
   'indexed', (select count(*) from public.message_embeddings),
   'total_messages', (select count(*) from public.messages)
 );
$$;

revoke all on function public.mm_next_unindexed(integer) from public, anon, authenticated;
revoke all on function public.mm_semantic_search(extensions.vector(512),integer) from public, anon, authenticated;
revoke all on function public.mm_semantic_status() from public, anon, authenticated;
grant execute on function public.mm_next_unindexed(integer) to service_role;
grant execute on function public.mm_semantic_search(extensions.vector(512),integer) to service_role;
grant execute on function public.mm_semantic_status() to service_role;
