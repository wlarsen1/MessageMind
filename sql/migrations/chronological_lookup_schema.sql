-- MessageMind chronological answer tools, v1.
-- Run in Supabase SQL Editor. Read-only, owner server/service-role only.
-- Purpose: answer "What was the last message I received from Adrian?"
-- without claiming a semantic top hit is the newest message.
-- A reference GUID must identify an actual previously RECEIVED source.
--
-- For explicit names, exact name and full first-name matches are allowed.
-- The function returns ONE newest received message PER distinct sender.
-- The application MUST reject multiple distinct senders as ambiguous.
-- For source references, sender OR exact contact-name matches are considered.
-- Different sender identities are returned separately, and the application
-- MUST require clarification rather than silently choosing one.

create index if not exists mm_received_sender_latest_idx
  on public.messages(sender, "timestamp" desc, guid desc)
  where direction = 'Received';

create index if not exists mm_received_contact_latest_idx
  on public.messages(lower(btrim(contact_name)), "timestamp" desc, guid desc)
  where direction = 'Received';

create or replace function public.mm_last_received_candidates(
    p_contact text default null,
    p_reference_guid text default null
)
returns table(
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text,
    identity_key text
)
language sql stable security invoker
set search_path=public
as $$
with reference as (
  select m.sender as ref_sender, m.contact_name as ref_contact
  from public.messages m
  where m.guid=p_reference_guid and m.direction='Received'
  limit 1
),
eligible as (
  select m.guid,m.timestamp,m.direction,m.sender,m.contact_name,
         m.conversation,m.body,
         coalesce(nullif(lower(btrim(m.sender)), ''),
                  nullif(lower(btrim(m.contact_name)), '')) as identity_key
  from public.messages m
  left join reference r on true
  where m.direction='Received'
    and m.timestamp is not null
    and (
      (
        nullif(btrim(p_contact),'') is not null
        and nullif(btrim(p_reference_guid),'') is null
        and (
          lower(btrim(m.sender))=lower(btrim(p_contact))
          or lower(btrim(m.contact_name))=lower(btrim(p_contact))
          or lower(split_part(btrim(m.contact_name),' ',1))=lower(btrim(p_contact))
        )
      )
      or (
        nullif(btrim(p_contact),'') is null
        and nullif(btrim(p_reference_guid),'') is not null
        and (
          (nullif(btrim(r.ref_sender),'') is not null
            and lower(btrim(m.sender))=lower(btrim(r.ref_sender)))
          or
          (nullif(btrim(r.ref_contact),'') is not null
            and lower(btrim(m.contact_name))=lower(btrim(r.ref_contact)))
        )
      )
    )
),
ranked as (
  select e.*,row_number() over (
    partition by e.identity_key
    order by e.timestamp desc,e.guid desc
  ) as rn
  from eligible e
  where e.identity_key is not null
)
select r.guid,r.timestamp,r.direction,r.sender,r.contact_name,
       r.conversation,r.body,r.identity_key
from ranked r
where r.rn=1
order by r.timestamp desc,r.guid desc
limit 20
$$;

revoke all on function public.mm_last_received_candidates(text,text)
    from public, anon, authenticated;
grant execute on function public.mm_last_received_candidates(text,text)
    to service_role;

-- Safe count-only smoke test (fill an actual contact name):
-- select count(*) from public.mm_last_received_candidates('Adrian',null);
