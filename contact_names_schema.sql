-- Apply once in Supabase SQL Editor for metadata-only contact-name repairs.
-- Does not touch message text, timestamps, direction, sender or GUID.
-- Only service_role may run it. Names replace missing/number-only metadata.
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
  if exists(select 1 from jsonb_array_elements(p_items) x
     where jsonb_typeof(x) is distinct from 'object'
       or jsonb_typeof(x->'guid') is distinct from 'string'
       or length(x->>'guid') not between 1 and 250
       or jsonb_typeof(x->'contact_name') is distinct from 'string'
       or length(btrim(x->>'contact_name')) not between 1 and 160) then
    raise exception 'Invalid contact metadata';
  end if;
  with updates as (
     select distinct on (guid) guid,btrim(contact_name) as contact_name
     from jsonb_to_recordset(p_items) as x(guid text,contact_name text)
     order by guid
  )
  update public.messages m
  set contact_name=u.contact_name,
      conversation=case
        when m.chat_kind='direct'
          and (nullif(btrim(m.conversation),'') is null
             or lower(btrim(m.conversation))=lower(btrim(coalesce(m.sender,'')))
             or btrim(m.conversation) ~ '^[+]?[0-9 ()+.-]+$')
        then u.contact_name
        else m.conversation end
  from updates u where m.guid=u.guid
    and (nullif(btrim(m.contact_name),'') is null
         or btrim(m.contact_name) ~ '^[+]?[0-9 ()+.-]+$');
  get diagnostics modified=row_count;
  return modified;
end
$$;
revoke all on function public.mm_backfill_contact_names(jsonb)
  from public,anon,authenticated;
grant execute on function public.mm_backfill_contact_names(jsonb) to service_role;
