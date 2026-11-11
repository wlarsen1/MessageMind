-- MessageMind verified chat membership, required for personal/direct lookups.
-- Apply once in Supabase SQL Editor BEFORE deploying the corresponding app.
-- Existing messages remain unclassified until metadata-only backfill from Mac.
alter table public.messages
  add column if not exists chat_kind text;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conname='mm_messages_chat_kind_check'
      and conrelid='public.messages'::regclass
  ) then
    alter table public.messages add constraint mm_messages_chat_kind_check
      check (chat_kind is null or chat_kind in ('direct','group','unknown'));
  end if;
end $$;

-- A bounded, metadata-only update; service role and sync-key-gated server.
-- No message bodies or contact details are transmitted by the backfill tool.
create or replace function public.mm_backfill_chat_kinds(p_items jsonb)
returns integer
language plpgsql security invoker
set search_path=public
as $$
declare modified integer;
begin
  if jsonb_typeof(p_items) is distinct from 'array' then
    raise exception 'Expected a metadata array';
  end if;
  if jsonb_array_length(p_items) not between 1 and 100 then
    raise exception 'Expected 1-100 metadata records';
  end if;
  if exists(
    select 1 from jsonb_array_elements(p_items) x
    where jsonb_typeof(x) is distinct from 'object'
       or jsonb_typeof(x->'guid') is distinct from 'string'
       or length(x->>'guid') not between 1 and 250
       or coalesce(x->>'chat_kind','') not in ('direct','group','unknown')
  ) then
    raise exception 'Invalid metadata record';
  end if;
  with items as (
    select distinct on (guid) guid, chat_kind
    from jsonb_to_recordset(p_items) as r(guid text, chat_kind text)
    order by guid
  )
  update public.messages m set chat_kind=i.chat_kind
  from items i where m.guid=i.guid
    and m.chat_kind is distinct from i.chat_kind;
  get diagnostics modified=row_count;
  return modified;
end
$$;

revoke all on function public.mm_backfill_chat_kinds(jsonb)
  from public,anon,authenticated;
grant execute on function public.mm_backfill_chat_kinds(jsonb)
  to service_role;

-- Replace the old label-guessing direct lookup with verified membership.
-- The user-facing intent selects the direction: received or either.
create or replace function public.mm_last_direct_candidates(
  p_contact text default null,
  p_reference_guid text default null,
  p_mode text default 'received'
)
returns table(
  guid text, "timestamp" timestamptz, direction text, sender text,
  contact_name text, conversation text, body text, identity_key text
)
language sql stable security invoker
set search_path=public
as $$
with reference as (
 select r.sender as ref_sender, r.contact_name as ref_contact,
        r.conversation as ref_conversation
 from public.messages r
 where r.guid=p_reference_guid
   and r.direction='Received'
   and r.chat_kind='direct'
 limit 1
),
eligible as (
 select m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
        m.conversation,m.body,
        'verified-direct:' || lower(btrim(m.conversation)) as identity_key
 from public.messages m
 left join reference r on true
 where m."timestamp" is not null
   and m.chat_kind='direct'
   and m.direction in ('Sent','Received')
   and p_mode in ('received','either')
   and (p_mode='either' or m.direction='Received')
   and nullif(btrim(m.conversation),'') is not null
   and (
     (
       nullif(btrim(p_contact),'') is not null
       and nullif(btrim(p_reference_guid),'') is null
       and (
         lower(btrim(m.conversation))=lower(btrim(p_contact))
         or lower(split_part(btrim(m.conversation),' ',1))=lower(btrim(p_contact))
         or lower(btrim(m.contact_name))=lower(btrim(p_contact))
         or lower(split_part(btrim(m.contact_name),' ',1))=lower(btrim(p_contact))
         or (m.direction='Received' and lower(btrim(m.sender))=lower(btrim(p_contact)))
       )
     )
     or (
       nullif(btrim(p_contact),'') is null
       and nullif(btrim(p_reference_guid),'') is not null
       and r.ref_conversation is not null
       and (
         lower(btrim(m.conversation))=lower(btrim(r.ref_conversation))
         or (nullif(btrim(r.ref_sender),'') is not null
             and m.direction='Received'
             and lower(btrim(m.sender))=lower(btrim(r.ref_sender)))
         or (nullif(btrim(r.ref_contact),'') is not null
             and lower(btrim(m.contact_name))=lower(btrim(r.ref_contact)))
       )
     )
   )
),
ranked as (
 select e.*,row_number() over (
     partition by e.identity_key
     order by e."timestamp" desc,e.guid desc
 ) as rn
 from eligible e
)
select r.guid,r."timestamp",r.direction,r.sender,r.contact_name,
       r.conversation,r.body,r.identity_key
from ranked r where r.rn=1
order by r."timestamp" desc,r.guid desc
limit 20
$$;

revoke all on function public.mm_last_direct_candidates(text,text,text)
  from public,anon,authenticated;
grant execute on function public.mm_last_direct_candidates(text,text,text)
  to service_role;

-- Count only, no message contents:
-- select chat_kind,count(*) from public.messages group by chat_kind;
