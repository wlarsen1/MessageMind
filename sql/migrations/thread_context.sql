-- Install after stable_chat_context.sql. Metadata updates never alter message text.
begin;

create or replace function public.mm_backfill_thread_metadata(p_items jsonb)
returns integer language plpgsql security invoker set search_path=public
as $$
declare modified integer;
begin
  if jsonb_typeof(p_items) is distinct from 'array'
     or jsonb_array_length(p_items) not between 1 and 100 then
    raise exception 'Expected bounded metadata batch';
  end if;
  if exists(select from jsonb_array_elements(p_items) x where
      jsonb_typeof(x->'guid') is distinct from 'string'
      or length(x->>'guid') not between 1 and 250
      or jsonb_typeof(x->'chat_guid') is distinct from 'string'
      or length(btrim(x->>'chat_guid')) not between 1 and 500
      or coalesce(x->>'chat_kind','') not in ('direct','group','unknown')
      or (x ? 'contact_name' and (jsonb_typeof(x->'contact_name') is distinct from 'string'
          or length(btrim(x->>'contact_name')) not between 1 and 160))) then
    raise exception 'Invalid thread metadata';
  end if;
  with updates as (
    select distinct on (guid) guid,chat_guid,chat_kind,contact_name
    from jsonb_to_recordset(p_items) as x(guid text,chat_guid text,chat_kind text,contact_name text)
    order by guid
  )
  update public.messages m set
    chat_guid=u.chat_guid,chat_kind=u.chat_kind,
    contact_name=case when u.chat_kind='direct' then coalesce(u.contact_name,m.contact_name)
                      else m.contact_name end,
    conversation=case when u.chat_kind='direct' and u.contact_name is not null
                       and (nullif(btrim(m.conversation),'') is null
                            or m.conversation=m.contact_name
                            or m.conversation ~ '^[+]?[0-9 ()+.-]+$')
                      then u.contact_name else m.conversation end
  from updates u where m.guid=u.guid;
  get diagnostics modified=row_count;
  return modified;
end $$;

create or replace function public.mm_thread_context(
  p_anchor_guid text, p_mode text default 'around',
  p_cursor_guid text default null, p_page_size integer default 6
)
returns jsonb language plpgsql stable security invoker set search_path=public
as $$
declare result jsonb;
begin
  if p_mode is null or p_mode not in ('around','older','newer')
     or p_page_size is null or p_page_size not between 1 and 12 then
    raise exception 'Invalid thread page';
  end if;
  if not exists(select from public.messages where guid=p_anchor_guid
                 and nullif(btrim(chat_guid),'') is not null) then
    return jsonb_build_object('available',false,'reason','missing_chat_id','messages','[]'::jsonb);
  end if;
  with anchor as (
    select * from public.messages where guid=p_anchor_guid
  ), pivot as (
    select m.guid,m.timestamp from public.messages m join anchor a
      on m.chat_guid=a.chat_guid and m.guid=coalesce(p_cursor_guid,a.guid)
  ), before_page as (
    select m.* from public.messages m join anchor a on m.chat_guid=a.chat_guid
    join pivot p on true
    where p_mode in ('around','older') and (m.timestamp,m.guid)<(p.timestamp,p.guid)
    order by m.timestamp desc,m.guid desc limit p_page_size
  ), after_page as (
    select m.* from public.messages m join anchor a on m.chat_guid=a.chat_guid
    join pivot p on true
    where p_mode in ('around','newer') and (m.timestamp,m.guid)>(p.timestamp,p.guid)
    order by m.timestamp,m.guid limit p_page_size
  ), selected as (
    select * from before_page union all
    select a.* from anchor a where p_mode='around' and exists(select from pivot)
    union all select * from after_page
  ), records as (
    select m.guid,m.timestamp,m.direction,m.sender,m.contact_name,m.conversation,
           m.chat_guid,m.chat_kind,left(m.body,900) as body,
           left(m.link_preview_title,500) as link_preview_title
    from selected m
  )
  select jsonb_build_object(
    'available',exists(select from pivot),
    'messages',coalesce((select jsonb_agg(to_jsonb(r) order by timestamp,guid) from records r),'[]'::jsonb),
    'has_older',exists(select from public.messages m join anchor a on m.chat_guid=a.chat_guid
       where (m.timestamp,m.guid)<(select timestamp,guid from records order by timestamp,guid limit 1)),
    'has_newer',exists(select from public.messages m join anchor a on m.chat_guid=a.chat_guid
       where (m.timestamp,m.guid)>(select timestamp,guid from records order by timestamp desc,guid desc limit 1))
  ) into result;
  return result;
end $$;

revoke all on function public.mm_backfill_thread_metadata(jsonb) from public,anon,authenticated;
revoke all on function public.mm_thread_context(text,text,text,integer) from public,anon,authenticated;
grant execute on function public.mm_backfill_thread_metadata(jsonb) to service_role;
grant execute on function public.mm_thread_context(text,text,text,integer) to service_role;
commit;
