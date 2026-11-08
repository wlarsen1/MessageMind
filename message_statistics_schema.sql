-- MessageMind precise direct-message statistics (read-only).
-- Install in Supabase SQL Editor after chat_kind_schema.sql and the Mac
-- chat-kind metadata backfill. No changes to stored messages or embeddings.
-- Service role only: never callable with a browser/anonymous key.
--
-- Only rows confirmed direct by the Mac membership classifier are counted.
-- Within a conversation label, multiple distinct RECEIVED sender addresses
-- make the whole thread ambiguous: do not silently combine people.
-- The same verified phone/email may appear in multiple labels: those labels
-- are combined. Identical display names alone are NEVER joined.
-- A conversation label is not an immutable chat ID. Existing limitations
-- of the synchronized data still apply.

create or replace function public.mm_direct_contact_statistics(
    p_contact text default null,
    p_start timestamptz default null,
    p_end timestamptz default null,
    p_limit integer default 20
)
returns jsonb
language sql stable security invoker
set search_path=public
as $function$
with params as (
  select nullif(lower(btrim(p_contact)),'') as search_name,
         regexp_replace(coalesce(p_contact,''),'[^0-9]','','g') as search_digits
),
base as materialized (
  select lower(btrim(m.conversation)) as thread_key,
         btrim(m.conversation) as label,
         m.contact_name, m.sender, m.direction, m."timestamp",
         case when m.direction = 'Received' then
           case when btrim(coalesce(m.sender,'')) ~* '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
                then 'email:' || lower(btrim(m.sender))
                when btrim(coalesce(m.sender,'')) ~ '^[+]?[0-9[:space:]().-]+$'
                     and length(regexp_replace(m.sender,'[^0-9]','','g')) between 10 and 15
                then 'phone:' ||
                     case when length(regexp_replace(m.sender,'[^0-9]','','g'))=10
                          then '1' || regexp_replace(m.sender,'[^0-9]','','g')
                          else regexp_replace(m.sender,'[^0-9]','','g') end
                else null end
         else null end as verified_sender
  from public.messages m
  where m.chat_kind = 'direct'
    and m.direction in ('Sent','Received')
    and nullif(btrim(m.conversation),'') is not null
),
threads as (
  select b.thread_key,
         max(b.label) as conversation_label,
         coalesce(
           max(nullif(btrim(b.contact_name),'')) filter (where b.direction='Received'),
           max(b.label)) as display_name,
         count(distinct b.verified_sender) as distinct_addresses,
         min(b.verified_sender) as address_key,
         bool_or(
           p.search_name is not null and (
             lower(b.label)=p.search_name
             or (position(' ' in p.search_name)=0 and lower(split_part(b.label,' ',1))=p.search_name)
             or lower(btrim(coalesce(b.contact_name,'')))=p.search_name
             or (position(' ' in p.search_name)=0 and lower(split_part(btrim(coalesce(b.contact_name,'')),' ',1))=p.search_name)
             or (b.direction='Received' and lower(btrim(coalesce(b.sender,'')))=p.search_name)
             or (b.direction='Received' and length(p.search_digits)>=10
                 and regexp_replace(coalesce(b.sender,''),'[^0-9]','','g')=p.search_digits)
           )
         ) as matches_name
  from base b cross join params p
  group by b.thread_key
),
eligible as (
  select b.*, t.display_name, t.address_key,
         coalesce(t.address_key, 'thread:' || b.thread_key) as person_key
  from base b join threads t on t.thread_key=b.thread_key
  where t.distinct_addresses<=1
    and (p_contact is null or t.matches_name)
    and (p_start is null or b."timestamp">=p_start)
    and (p_end is null or b."timestamp"<p_end)
),
aggregates as (
  select person_key,
         max(display_name) as display_name,
         count(distinct thread_key)::bigint as threads,
         count(*)::bigint as total,
         count(*) filter (where direction='Sent')::bigint as sent,
         count(*) filter (where direction='Received')::bigint as received,
         min("timestamp") as first_at,
         max("timestamp") as last_at,
         max("timestamp") filter (where direction='Sent') as last_sent_at,
         max("timestamp") filter (where direction='Received') as last_received_at
  from eligible group by person_key
),
ranked as (
  select * from aggregates
  order by total desc, last_at desc, person_key
  limit least(greatest(coalesce(p_limit,20),1),30)
)
select jsonb_build_object(
  'candidates',coalesce((
    select jsonb_agg(jsonb_build_object(
      'label',r.display_name,'threads',r.threads,
      'total',r.total,'sent',r.sent,'received',r.received,
      'first_at',r.first_at,'last_at',r.last_at,
      'last_sent_at',r.last_sent_at,'last_received_at',r.last_received_at
    ) order by r.total desc,r.last_at desc,r.person_key) from ranked r
  ),'[]'::jsonb),
  'candidate_count',(select count(*)::bigint from aggregates),
  'ambiguous_threads',(
    select count(*)::bigint from threads t
    where t.distinct_addresses>1 and (p_contact is null or t.matches_name)
  ),
  'unclassified_matching',(
    select count(*)::bigint from public.messages m cross join params p
    where m.chat_kind is distinct from 'direct'
      and m.chat_kind is distinct from 'group'
      and m.direction in ('Sent','Received')
      and (p_start is null or m."timestamp">=p_start)
      and (p_end is null or m."timestamp"<p_end)
      and (
        p.search_name is null
        or lower(btrim(coalesce(m.conversation,'')))=p.search_name
        or (position(' ' in p.search_name)=0
            and lower(split_part(btrim(coalesce(m.conversation,'')),' ',1))=p.search_name)
        or lower(btrim(coalesce(m.contact_name,'')))=p.search_name
        or (position(' ' in p.search_name)=0
            and lower(split_part(btrim(coalesce(m.contact_name,'')),' ',1))=p.search_name)
        or (m.direction='Received' and lower(btrim(coalesce(m.sender,'')))=p.search_name)
      )
  )
)
$function$;

revoke all on function public.mm_direct_contact_statistics(text,timestamptz,timestamptz,integer)
  from public,anon,authenticated;
grant execute on function public.mm_direct_contact_statistics(text,timestamptz,timestamptz,integer)
  to service_role;

-- Safe metadata-only smoke test (no bodies/IDs/names):
-- select jsonb_build_object('candidate_count', result->'candidate_count',
--    'unclassified_matching', result->'unclassified_matching')
-- from (select public.mm_direct_contact_statistics('Camden',null,null,20) result) s;
