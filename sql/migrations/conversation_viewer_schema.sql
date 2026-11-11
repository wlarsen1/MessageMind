-- MessageMind cited-message conversation viewer (read-only).
-- Run once in Supabase SQL Editor, then deploy the updated Render service.
-- No message, embedding, or sync data is changed by this migration.
--
-- A page is anchored to a real message GUID. Adjacent messages must share its
-- exact nonempty conversation label. Labels are not immutable chat IDs; do
-- not infer unique conversation identity from a reused/ambiguous label.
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
     select m.guid, m.timestamp, m.conversation
       from public.messages m
      where m.guid = p_anchor_guid
      limit 1
 ),
 pivot as (
     select c.guid, c.timestamp
       from public.messages c
       join anchor a on
            c.guid = coalesce(nullif(p_cursor_guid, ''), a.guid)
        and c.conversation is not distinct from a.conversation
      limit 1
 ),
 selected as (
     -- Initial view: up to N earlier messages, the anchor, N later messages.
     (select m.guid, m.timestamp, m.direction, m.sender, m.contact_name,
             m.conversation, m.body, false as is_anchor
        from public.messages m
        join anchor a on m.conversation = a.conversation
        join pivot p on true
       where p_mode in ('around', 'older')
         and nullif(btrim(a.conversation), '') is not null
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
        join anchor a on m.conversation = a.conversation
        join pivot p on true
       where p_mode in ('around', 'newer')
         and nullif(btrim(a.conversation), '') is not null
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
