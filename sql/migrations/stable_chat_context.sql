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

commit;
