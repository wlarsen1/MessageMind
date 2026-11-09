-- Install in Supabase SQL Editor after contact_names_schema.sql.
-- Replaces the existing service-role-only metadata repair function, adding
-- SAFE RENAMES for Mac-verified one-to-one message GUIDs. It never updates
-- bodies, timestamps, sender, direction, group chats or unclassified chats.
-- Each GUID/name is obtained locally through the Mac Contacts framework and
-- independently verified direct-chat membership.
create or replace function public.mm_backfill_contact_names(p_items jsonb)
returns integer
language plpgsql security invoker
set search_path=public
as $$
declare modified integer;
begin
  if jsonb_typeof(p_items) is distinct from 'array'
     or jsonb_array_length(p_items) not between 1 and 100 then
    raise exception 'Expected 1-100 metadata records';
  end if;
  if exists (
    select 1 from jsonb_array_elements(p_items) x
    where jsonb_typeof(x) is distinct from 'object'
      or jsonb_typeof(x->'guid') is distinct from 'string'
      or length(x->>'guid') not between 1 and 250
      or jsonb_typeof(x->'contact_name') is distinct from 'string'
      or length(btrim(x->>'contact_name')) not between 1 and 160
      or (x->>'contact_name') ~ '[[:cntrl:]]'
  ) then
    raise exception 'Invalid contact name metadata';
  end if;

  with updates as (
    select distinct on (guid) guid,btrim(contact_name) as contact_name
    from jsonb_to_recordset(p_items) as x(guid text,contact_name text)
    order by guid
  )
  update public.messages m
  set contact_name=u.contact_name,
      conversation=case
        -- A direct chat's label either reflects the prior saved name, an
        -- address, or a separate human-edited label. Retain custom labels.
        when nullif(btrim(m.conversation),'') is null
          or btrim(m.conversation) ~ '^[+]?[0-9 ()+.-]+$'
          or lower(btrim(m.conversation))=lower(btrim(coalesce(m.sender,'')))
          or lower(btrim(m.conversation))=lower(btrim(coalesce(m.contact_name,'')))
        then u.contact_name
        else m.conversation
      end
  from updates u
  where m.guid=u.guid and m.chat_kind='direct'
    and (
      m.contact_name is distinct from u.contact_name
      or (
        (nullif(btrim(m.conversation),'') is null
         or btrim(m.conversation) ~ '^[+]?[0-9 ()+.-]+$'
         or lower(btrim(m.conversation))=lower(btrim(coalesce(m.sender,''))))
        and m.conversation is distinct from u.contact_name
      )
    );
  get diagnostics modified=row_count;
  return modified;
end
$$;

revoke all on function public.mm_backfill_contact_names(jsonb)
  from public,anon,authenticated;
grant execute on function public.mm_backfill_contact_names(jsonb) to service_role;
