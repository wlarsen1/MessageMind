-- MessageMind contact choices for ambiguous latest-message searches.
-- Additive migration: run once in Supabase SQL Editor.
-- Resolves the exact sender identity of one candidate message, without
-- conflating contacts that share a display name or an alias.
create or replace function public.mm_last_received_by_candidate(
    p_candidate_guid text
)
returns table (
    guid text, "timestamp" timestamptz, direction text, sender text,
    contact_name text, conversation text, body text, identity_key text
)
language sql stable security invoker
set search_path=public
as $$
with chosen as (
 select coalesce(nullif(lower(btrim(sender)),''),
                 nullif(lower(btrim(contact_name)),'')) as identity
 from public.messages
 where guid=p_candidate_guid and direction='Received'
 limit 1
)
select m.guid,m.timestamp,m.direction,m.sender,m.contact_name,
       m.conversation,m.body,
       coalesce(nullif(lower(btrim(m.sender)),''),
                nullif(lower(btrim(m.contact_name)),'')) as identity_key
from public.messages m cross join chosen c
where m.direction='Received' and m.timestamp is not null
  and c.identity is not null
  and coalesce(nullif(lower(btrim(m.sender)),''),
               nullif(lower(btrim(m.contact_name)),'')) = c.identity
order by m.timestamp desc, m.guid desc
limit 1
$$;
revoke all on function public.mm_last_received_by_candidate(text)
  from public, anon, authenticated;
grant execute on function public.mm_last_received_by_candidate(text)
  to service_role;
