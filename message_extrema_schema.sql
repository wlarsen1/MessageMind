-- Exact longest/shortest message lookup for MessageMind.
-- Read-only. Install after chat_kind_schema.sql and the metadata backfill.
-- Does not rely on semantic embeddings, AI, or the small retrieval sample.
-- Only Mac-verified direct/one-to-one messages are eligible.
-- Messages without verified membership and group chats are excluded.
--
-- Sent messages inherit the verified counterparty from the thread's
-- received-message identity; "Me" is never used as a contact identity.
-- If a thread has multiple different received addresses, exclude it.
-- Multiple threads with the same independently verified phone/email
-- are joined; identical contact display names alone are not.
-- Existing conversation labels are imperfect, and missing/unsynced
-- messages cannot be searched.

create or replace function public.mm_message_extrema(
    p_contact text default null,
    p_direction text default 'Received',
    p_mode text default 'longest',
    p_metric text default 'characters',
    p_start timestamptz default null,
    p_end timestamptz default null
)
returns jsonb
language sql stable security invoker
set search_path=public
as $function$
with params as (
  select nullif(lower(btrim(p_contact)),'') as contact,
         regexp_replace(coalesce(p_contact,''),'[^0-9]','','g') as digits
),
base as materialized (
  select m.guid, m."timestamp", m.direction, m.sender, m.contact_name,
         m.conversation, m.body, lower(btrim(m.conversation)) as thread_key,
         case when m.direction='Received' then
           case
             when btrim(coalesce(m.sender,'')) ~*
                  '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
                  then 'email:' || lower(btrim(m.sender))
             when btrim(coalesce(m.sender,'')) ~ '^[+]?[0-9[:space:]().-]+$'
                  and length(regexp_replace(m.sender,'[^0-9]','','g')) between 10 and 15
                  then 'phone:' ||
                       case when length(regexp_replace(m.sender,'[^0-9]','','g'))=10
                            then '1'||regexp_replace(m.sender,'[^0-9]','','g')
                            else regexp_replace(m.sender,'[^0-9]','','g') end
             else null
           end
         else null end as sender_key
  from public.messages m
  where m.chat_kind='direct'
    and m.direction in ('Sent','Received')
    and nullif(btrim(m.conversation),'') is not null
),
threads as (
  select b.thread_key,
         count(distinct b.sender_key) as addresses,
         min(b.sender_key) as address_key,
         coalesce(
           max(nullif(btrim(b.contact_name),'')) filter (where b.direction='Received'),
           max(btrim(b.conversation))) as display_name,
         bool_or(
           p.contact is null
           or lower(btrim(b.conversation))=p.contact
           or (position(' ' in coalesce(p.contact,''))=0
               and lower(split_part(btrim(b.conversation),' ',1))=p.contact)
           or lower(btrim(coalesce(b.contact_name,'')))=p.contact
           or (position(' ' in coalesce(p.contact,''))=0
               and lower(split_part(btrim(coalesce(b.contact_name,'')),' ',1))=p.contact)
           or (b.direction='Received' and lower(btrim(coalesce(b.sender,'')))=p.contact)
           or (b.direction='Received' and length(p.digits)>=10
               and regexp_replace(coalesce(b.sender,''),'[^0-9]','','g')=p.digits)
         ) as matches_contact
  from base b cross join params p
  group by b.thread_key
),
eligible as (
  select b.*, t.display_name,
         coalesce(t.address_key,'thread:'||b.thread_key) as identity_key,
         char_length(b.body) as characters,
         cardinality(regexp_split_to_array(btrim(b.body),'[[:space:]]+')) as words
  from base b
  join threads t on b.thread_key=t.thread_key
  where t.addresses<=1
    and t.matches_contact
    and nullif(btrim(b.body),'') is not null
    and (p_direction='Either' or b.direction=p_direction)
    and (p_start is null or b."timestamp">=p_start)
    and (p_end is null or b."timestamp"<p_end)
    and p_mode in ('longest','shortest')
    and p_metric in ('characters','words')
    and p_direction in ('Either','Sent','Received')
),
measured as (
  select e.*,
    case when p_metric='words' then e.words else e.characters end as length_value
  from eligible e
),
ranked as (
  select m.*, row_number() over (
    partition by identity_key
    order by
      case when p_mode='longest' then m.length_value end desc nulls last,
      case when p_mode='shortest' then m.length_value end asc nulls last,
      m."timestamp" desc, m.guid desc
  ) as rank_within_person
  from measured m
),
winners as (
  select * from ranked where rank_within_person=1
),
candidates as (
  select * from winners
  order by
    case when p_mode='longest' then length_value end desc nulls last,
    case when p_mode='shortest' then length_value end asc nulls last,
    "timestamp" desc, guid desc
  limit 20
)
select jsonb_build_object(
  'candidates',coalesce((
    select jsonb_agg(jsonb_build_object(
      'guid',c.guid, 'timestamp',c."timestamp",
      'direction',c.direction,'sender',c.sender,
      'contact_name',c.contact_name,'conversation',c.conversation,
      'display_name',c.display_name,'body',c.body,
      'characters',c.characters,'words',c.words
    ) order by
      case when p_mode='longest' then c.length_value end desc nulls last,
      case when p_mode='shortest' then c.length_value end asc nulls last,
      c."timestamp" desc,c.guid desc)
    from candidates c
  ),'[]'::jsonb),
  'candidate_count',(select count(*)::bigint from winners),
  'ambiguous_threads',(select count(*)::bigint from threads t
      where t.addresses>1 and t.matches_contact),
  'unclassified_matching',(select count(*)::bigint
    from public.messages m cross join params p
    where m.chat_kind is distinct from 'direct'
      and m.chat_kind is distinct from 'group'
      and m.direction in ('Sent','Received')
      and nullif(btrim(m.body),'') is not null
      and (p_direction='Either' or m.direction=p_direction)
      and (p_start is null or m."timestamp">=p_start)
      and (p_end is null or m."timestamp"<p_end)
      and (
        p.contact is null
        or lower(btrim(coalesce(m.conversation,'')))=p.contact
        or (position(' ' in coalesce(p.contact,''))=0
          and lower(split_part(btrim(coalesce(m.conversation,'')),' ',1))=p.contact)
        or lower(btrim(coalesce(m.contact_name,'')))=p.contact
        or (position(' ' in coalesce(p.contact,''))=0
          and lower(split_part(btrim(coalesce(m.contact_name,'')),' ',1))=p.contact)
      )
  )
)
$function$;

revoke all on function public.mm_message_extrema(
    text,text,text,text,timestamptz,timestamptz
) from public,anon,authenticated;
grant execute on function public.mm_message_extrema(
    text,text,text,text,timestamptz,timestamptz
) to service_role;

-- Safe smoke test: return counts only (NOT message contents).
-- select jsonb_build_object(
--   'candidates',result->'candidate_count',
--   'unclassified',result->'unclassified_matching'
-- )
-- from (select public.mm_message_extrema(
--   'Camden','Received','longest','characters',null,null
-- ) result) s;
