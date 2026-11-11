-- MessageMind speed upgrade: execute once in Supabase SQL Editor BEFORE deploying faster server.
-- Increase RPC batch ceiling from 20 to 50. No messages sent to OpenAI here.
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
 limit least(greatest(coalesce(p_limit,10),1),50)
$$;
revoke all on function public.mm_next_unindexed(integer) from public, anon, authenticated;
grant execute on function public.mm_next_unindexed(integer) to service_role;
