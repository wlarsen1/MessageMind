-- MessageMind newest sent/received/either message WITH a named contact.
-- Read-only service-role function. Install after chat_kind_schema.sql and
-- chat-kind metadata backfill. Global newest-message lookups work without this
-- migration; this function is only used to safely resolve named recipients.
--
-- Name matching uses metadata across the whole verified one-to-one thread, so
-- the sender of an outgoing message can be "Me" without losing its recipient.
-- Group and unknown-chat rows cannot be returned. A conversation label alone
-- does not prove a unique identity: when multiple received addresses share a
-- label the thread is rejected, and distinct identities remain separate.
-- This function never changes any row or contacts an AI service.

create or replace function public.mm_latest_direct_candidates(
  p_contact text,
  p_direction text default 'Either'
)
returns table(
  guid text, "timestamp" timestamptz, direction text,
  sender text, contact_name text, conversation text,
  body text, identity_key text
)
language sql stable security invoker
set search_path=public
as $function$
with params as (
  select nullif(lower(btrim(p_contact)),'') as search_name,
         regexp_replace(coalesce(p_contact,''),'[^0-9]','','g') as digits
),
base as materialized (
  select m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
         m.conversation,m.body,lower(btrim(m.conversation)) as thread_key,
         case when m.direction='Received' then
           case when btrim(coalesce(m.sender,'')) ~*
                   '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
                     then 'email:' || lower(btrim(m.sender))
                when btrim(coalesce(m.sender,'')) ~ '^[+]?[0-9[:space:]().-]+$'
                     and length(regexp_replace(m.sender,'[^0-9]','','g')) between 10 and 15
                     then 'phone:' || case
                       when length(regexp_replace(m.sender,'[^0-9]','','g'))=10
                         then '1'||regexp_replace(m.sender,'[^0-9]','','g')
                       else regexp_replace(m.sender,'[^0-9]','','g') end
                else null end
         else null end as sender_key
  from public.messages m
  where m.chat_kind='direct'
    and m.direction in ('Sent','Received')
    and nullif(btrim(m.conversation),'') is not null
),
threads as (
  select b.thread_key,
         count(distinct b.sender_key) as distinct_addresses,
         min(b.sender_key) as address_key,
         bool_or(
           p.search_name is not null and (
             lower(btrim(coalesce(b.conversation,'')))=p.search_name
             or (position(' ' in p.search_name)=0
                 and lower(split_part(btrim(coalesce(b.conversation,'')),' ',1))=p.search_name)
             or lower(btrim(coalesce(b.contact_name,'')))=p.search_name
             or (position(' ' in p.search_name)=0
                 and lower(split_part(btrim(coalesce(b.contact_name,'')),' ',1))=p.search_name)
             or (b.direction='Received' and lower(btrim(coalesce(b.sender,'')))=p.search_name)
             or (b.direction='Received' and length(p.digits)>=10
                 and regexp_replace(coalesce(b.sender,''),'[^0-9]','','g')=p.digits)
           )
         ) as matches_name
  from base b cross join params p
  group by b.thread_key
),
matching as (
  select b.*, 
         'verified-direct:' || coalesce(t.address_key,'thread:'||b.thread_key)
           as identity_key
  from base b join threads t on b.thread_key=t.thread_key
  where t.matches_name and t.distinct_addresses<=1
    and (p_direction='Either' or b.direction=p_direction)
    and p_direction in ('Sent','Received','Either')
),
ranked as (
  select m.*, row_number() over (
    partition by m.identity_key order by m."timestamp" desc,m.guid desc
  ) as rank_for_contact
  from matching m
)
select r.guid,r."timestamp",r.direction,r.sender,
       r.contact_name,r.conversation,r.body,r.identity_key
from ranked r
where rank_for_contact=1
order by r."timestamp" desc,r.guid desc
limit 20;
$function$;

revoke all on function public.mm_latest_direct_candidates(text,text)
  from public,anon,authenticated;
grant execute on function public.mm_latest_direct_candidates(text,text)
  to service_role;

-- Optional count-only smoke test:
-- select count(*) from public.mm_latest_direct_candidates('Camden','Sent');
