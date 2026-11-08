-- MessageMind exact one-to-one message lookup (November 2026).
-- Run in Supabase SQL Editor AFTER chronological_lookup_schema.sql.
-- Read-only and callable only by the server service_role.
--
-- "personal message" means a message in a DIRECT / one-to-one thread,
-- NOT content classified as intimate, emotional, important, etc.
-- Conservatively EXCLUDES:
--   • thread labels beginning "Group:" (case insensitive)
--   • multi-participant labels containing a comma
--   • threads without a usable conversation identifier
-- Other unmarked group chats cannot be proven direct from the available
-- public.messages columns; do not claim perfect participant detection.
--
-- mode=received: newest received direct message per conversation.
-- mode=either: newest sent or received direct message per conversation.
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
   and nullif(btrim(r.conversation),'') is not null
   and btrim(r.conversation) !~* '^group([[:space:]]|:)'
   and position(',' in r.conversation)=0
 limit 1
),
eligible as (
 select m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
        m.conversation,m.body,
        lower(btrim(m.conversation)) as identity_key
 from public.messages m
 left join reference r on true
 where m."timestamp" is not null
   and m.direction in ('Sent','Received')
   and p_mode in ('received','either')
   and (p_mode='either' or m.direction='Received')
   -- Restrict to stored single-person-like conversations.
   and nullif(btrim(m.conversation),'') is not null
   and btrim(m.conversation) !~* '^group([[:space:]]|:)'
   and position(',' in m.conversation)=0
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
 select e.*,
        row_number() over (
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

-- Optional count-only smoke test after installation:
-- select count(*) from public.mm_last_direct_candidates('Analee',null,'received');
-- select count(*) from public.mm_last_direct_candidates('Analee',null,'either');
