begin;

alter table public.messages
  add column if not exists chat_guid text,
  add column if not exists link_preview_title text;

create index if not exists mm_messages_chat_guid_time_idx
  on public.messages (chat_guid, timestamp, guid) where chat_guid is not null;

create or replace function public.mm_verified_chat_context(p_anchor_guids text[])
returns table(anchor_guid text, guid text, "timestamp" timestamptz,
              direction text, sender text, contact_name text, conversation text,
              body text, link_preview_title text)
language sql stable security invoker set search_path = public
as $$
  select a.guid, n.guid, n.timestamp, n.direction, n.sender,
         n.contact_name, n.conversation, n.body, n.link_preview_title
  from public.messages a
  cross join lateral (
    select m.*
    from public.messages m
    where m.chat_guid = a.chat_guid
      and m.timestamp between a.timestamp - interval '30 minutes'
                          and a.timestamp + interval '30 minutes'
    order by (m.guid = a.guid) desc,
             abs(extract(epoch from (m.timestamp - a.timestamp))), m.guid
    limit 5
  ) n
  where a.guid in (select unnest(p_anchor_guids[1:6]))
    and nullif(btrim(a.chat_guid), '') is not null;
$$;

revoke all on function public.mm_verified_chat_context(text[]) from public, anon, authenticated;
grant execute on function public.mm_verified_chat_context(text[]) to service_role;

-- Prefer the stable ID when opening a source from an enriched chat.
-- Old rows retain label-based browsing until their metadata is synced.
create or replace function public.mm_conversation_page(
    p_anchor_guid text,
    p_mode text default 'around',
    p_cursor_guid text default null,
    p_page_size integer default 15
)
returns table (
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text,
    is_anchor boolean
)
language sql stable security invoker
set search_path = public
as $$
 with anchor as (
     select m.guid, m.timestamp, m.conversation, m.chat_guid
       from public.messages m
      where m.guid = p_anchor_guid
      limit 1
 ),
 pivot as (
     select c.guid, c.timestamp
       from public.messages c
       join anchor a on
            c.guid = coalesce(nullif(p_cursor_guid, ''), a.guid)
        and (c.chat_guid = a.chat_guid or
             (a.chat_guid is null and c.conversation is not distinct from a.conversation))
      limit 1
 ),
 selected as (
     -- Initial view: up to N earlier messages, the anchor, N later messages.
     (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
             m.conversation, m.body, false as is_anchor
        from public.messages m
        join anchor a on (m.chat_guid = a.chat_guid or
             (a.chat_guid is null and m.conversation = a.conversation))
        join pivot p on true
       where p_mode in ('around', 'older')
         and (a.chat_guid is not null or nullif(btrim(a.conversation), '') is not null)
         and (m.timestamp, m.guid) < (p.timestamp, p.guid)
       order by m.timestamp desc, m.guid desc
       limit least(greatest(coalesce(p_page_size,15),1),25))
     union all
     (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
             m.conversation, m.body, true as is_anchor
        from public.messages m
       where m.guid = p_anchor_guid and p_mode = 'around'
       limit 1)
     union all
     (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
             m.conversation, m.body, false as is_anchor
        from public.messages m
        join anchor a on (m.chat_guid = a.chat_guid or
             (a.chat_guid is null and m.conversation = a.conversation))
        join pivot p on true
       where p_mode in ('around', 'newer')
         and (a.chat_guid is not null or nullif(btrim(a.conversation), '') is not null)
         and (m.timestamp, m.guid) > (p.timestamp, p.guid)
       order by m.timestamp asc, m.guid asc
       limit least(greatest(coalesce(p_page_size,15),1),25))
 )
 select * from selected
 order by "timestamp" asc, guid asc
$$;

revoke all on function public.mm_conversation_page(text,text,text,integer)
    from public, anon, authenticated;
grant execute on function public.mm_conversation_page(text,text,text,integer)
    to service_role;

commit;
