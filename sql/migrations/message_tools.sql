-- Requires stable_chat_context.sql and the existing messages table.
begin;

create index if not exists mm_messages_tool_fts_idx on public.messages using gin
  (to_tsvector('english', coalesce(body,'')||' '||coalesce(link_preview_title,'')));

create or replace function public.mm_tool_address(p_sender text)
returns text language sql immutable security invoker set search_path=public
as $$
  select case
    when btrim(p_sender) ~* '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
      then 'email:' || lower(btrim(p_sender))
    when btrim(p_sender) ~ '^[+]?[0-9[:space:]().-]+$'
      and length(regexp_replace(p_sender,'[^0-9]','','g')) between 10 and 15
      then 'phone:' || case
        when length(regexp_replace(p_sender,'[^0-9]','','g'))=10
        then '1' || regexp_replace(p_sender,'[^0-9]','','g')
        else regexp_replace(p_sender,'[^0-9]','','g') end
    end;
$$;

-- Resolve candidate direct threads by identity, then verify every sender in
-- those threads. Indexes use the same stable-ID/legacy-label key as retrieval.
create index if not exists mm_tool_direct_sender_thread_idx on public.messages
  (public.mm_tool_address(sender), (case when chat_guid is not null then 'id:'||chat_guid
    else 'label:'||lower(btrim(conversation)) end))
  where chat_kind='direct' and direction='Received';
create index if not exists mm_tool_direct_thread_idx on public.messages
  ((case when chat_guid is not null then 'id:'||chat_guid
    else 'label:'||lower(btrim(conversation)) end))
  where chat_kind='direct' and direction='Received';

create or replace function public.mm_tool_groups(p_name text)
returns jsonb language sql stable security invoker set search_path=public
as $$
  with groups as (
    select m.chat_guid, min(m.conversation) as name, count(*) as message_count,
           min(m.timestamp) as first_at, max(m.timestamp) as last_at
    from public.messages m
    where m.chat_kind='group'
      and nullif(btrim(p_name),'') is not null
      and position(lower(btrim(p_name)) in lower(coalesce(m.conversation,'')))>0
    group by m.chat_guid,
             case when m.chat_guid is null then lower(btrim(m.conversation)) end
  ), ranked as (
    select *, row_number() over (
      order by (lower(name)=lower(btrim(p_name))) desc, last_at desc, chat_guid
    ) as rank from groups
  )
  select jsonb_build_object(
    'groups', coalesce((select jsonb_agg(to_jsonb(r)-'rank' order by rank)
                        from ranked r where rank<=20), '[]'::jsonb),
    'truncated', (select count(*)>20 from ranked));
$$;

create or replace function public.mm_tool_messages(
    p_scope text, p_identity text default null, p_chat_guid text default null,
    p_group_label text default null, p_query text default '',
    p_start timestamptz default null, p_end timestamptz default null,
    p_direction text default 'either', p_order text default 'newest',
    p_limit integer default 12, p_offset integer default 0
)
returns jsonb language plpgsql stable security invoker set search_path=public
as $$
declare result jsonb;
begin
  if p_scope is null or p_scope not in ('all','direct','author','group')
    or p_direction is null or p_direction not in ('either','Sent','Received')
    or p_order is null or p_order not in ('oldest','newest','relevance','random')
    or p_limit is null or p_limit not between 0 and 12
    or p_offset is null or p_offset not between 0 and 1000
    or length(coalesce(p_query,''))>300
    or (p_start is not null and p_end is not null and p_start>=p_end)
    or (p_scope in ('direct','author') and
        (p_identity is null or p_identity !~ '^(phone:[0-9]{10,15}|email:[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+)$'))
    or (p_scope='group' and nullif(btrim(coalesce(p_chat_guid,p_group_label)),'') is null)
  then raise exception 'Invalid message tool arguments'; end if;

  with candidate_threads as materialized (
    select distinct case when chat_guid is not null then 'id:'||chat_guid
                else 'label:'||lower(btrim(conversation)) end as thread
    from public.messages
    where p_scope='direct' and chat_kind='direct' and direction='Received'
      and public.mm_tool_address(sender)=p_identity
  ), direct_identities as materialized (
    select case when chat_guid is not null then 'id:'||chat_guid
                else 'label:'||lower(btrim(conversation)) end as thread,
           min(public.mm_tool_address(sender)) as identity,
           count(distinct public.mm_tool_address(sender)) as identities
    from public.messages m
    join candidate_threads c on c.thread=case when m.chat_guid is not null then 'id:'||m.chat_guid
                else 'label:'||lower(btrim(m.conversation)) end
    where p_scope='direct' and m.chat_kind='direct' and m.direction='Received'
    group by 1
    having count(distinct public.mm_tool_address(sender))=1
       and min(public.mm_tool_address(sender))=p_identity
  ), scoped as (
    -- A join exposes thread membership to the planner instead of executing a
    -- correlated CTE scan for every message under a multi-scope OR predicate.
    select m.guid,m.timestamp,m.direction,m.body,m.link_preview_title
    from direct_identities d join public.messages m
      on d.thread=case when m.chat_guid is not null then 'id:'||m.chat_guid
                      else 'label:'||lower(btrim(m.conversation)) end
    where p_scope='direct' and m.chat_kind='direct'
    union all
    select m.guid,m.timestamp,m.direction,m.body,m.link_preview_title
    from public.messages m
    where p_scope<>'direct' and (
      p_scope='all'
      or (p_scope='author' and m.direction='Received'
          and public.mm_tool_address(m.sender)=p_identity)
      or (p_scope='group' and m.chat_kind='group'
          and case when p_chat_guid is not null then m.chat_guid=p_chat_guid
                   else lower(btrim(m.conversation))=lower(btrim(p_group_label)) end)
    )
  ), query as (
    select websearch_to_tsquery('english',coalesce(nullif(btrim(p_query),''),'placeholder')) as terms
  ), filtered as materialized (
    select m.guid,m.timestamp,m.direction,
           case when p_order='relevance' and nullif(btrim(p_query),'') is not null
             then ts_rank_cd(to_tsvector('english',coalesce(m.body,'')||' '||coalesce(m.link_preview_title,'')),q.terms)
             else 0 end as relevance
    from scoped m cross join query q
    where (p_start is null or m.timestamp>=p_start)
      and (p_end is null or m.timestamp<p_end)
      and (p_direction='either' or m.direction=p_direction)
      and (nullif(btrim(p_query),'') is null
           or to_tsvector('english',coalesce(m.body,'')||' '||coalesce(m.link_preview_title,'')) @@ q.terms
           or (numnode(q.terms)=0 and position(lower(p_query) in
               lower(coalesce(m.body,'')||' '||coalesce(m.link_preview_title,'')))>0))
  ), selected as (
    select m.guid, m.timestamp, m.direction, m.sender, m.contact_name, m.conversation,
           left(m.body,900) as body, m.chat_guid, m.chat_kind,
           case when p_scope='direct' then p_identity end as verified_identity,
           left(m.link_preview_title,500) as link_preview_title
    from filtered f join public.messages m using(guid)
    order by
      case when p_order='relevance' then relevance end desc,
      case when p_order='random' then random() end,
      case when p_order='oldest' then m.timestamp end asc,
      case when p_order<>'oldest' then m.timestamp end desc,
      m.guid
    limit p_limit offset p_offset
  )
  select jsonb_build_object(
    'total_count', (select count(*) from filtered),
    'sent', (select count(*) from filtered where direction='Sent'),
    'received', (select count(*) from filtered where direction='Received'),
    'messages', coalesce((select jsonb_agg(to_jsonb(s)) from selected s),'[]'::jsonb)
  ) into result;
  return result;
end;
$$;

revoke all on function public.mm_tool_address(text) from public,anon,authenticated;
revoke all on function public.mm_tool_groups(text) from public,anon,authenticated;
revoke all on function public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)
  from public,anon,authenticated;
grant execute on function public.mm_tool_address(text) to service_role;
grant execute on function public.mm_tool_groups(text) to service_role;
grant execute on function public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)
  to service_role;
commit;
