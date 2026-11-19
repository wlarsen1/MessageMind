-- Synthetic acceptance fixture. Run only in a dedicated test database.
\set ON_ERROR_STOP on
do $$ begin
  if not exists(select from pg_roles where rolname='anon') then create role anon; end if;
  if not exists(select from pg_roles where rolname='authenticated') then create role authenticated; end if;
  if not exists(select from pg_roles where rolname='service_role') then create role service_role; end if;
end $$;
create table public.messages (
 guid text primary key, timestamp timestamptz not null, direction text not null,
 sender text, contact_name text, conversation text, body text,
 chat_guid text, chat_kind text, link_preview_title text
);
grant select on public.messages to service_role;
insert into public.messages values
('mom-move','2026-11-03T22:20:00Z','Received','+18015550001','Mom','Family','Would you want to move to either of these places?','family-one','group',null),
('link','2026-11-03T22:19:00Z','Received','+18015550001','Mom','Family','','family-one','group','Compare Saratoga And SLO'),
('dad','2026-11-03T22:21:00Z','Received','+18015550002','Dad','Family','We need a decision by tonight','family-one','group',null),
('decoy','2026-11-03T22:20:00Z','Received','+18015550003','Other','Family','Seattle is our moving destination','family-two','group',null),
('bird-new','2026-04-01T10:00:00Z','Received','+18015550004','Friend','Bird Mansion','later','bird-one','group',null),
('bird-first','2026-03-10T16:50:00Z','Received','+18015550004','Friend','Bird Mansion','original message','bird-one','group',null),
('bird-duplicate','2026-01-01T10:00:00Z','Received','+18015550005','Other','Bird Mansion','different thread','bird-two','group',null),
('jordyn','2025-10-31T20:00:00Z','Received','+18015550006','Jordyn','Jordyn','yeah and yea','jordyn-one','direct',null),
('jordyn-sent','2025-10-31T20:01:00Z','Sent',null,null,'Jordyn','How did it turn out?','jordyn-one','direct',null),
('other-jordyn','2025-10-31T20:02:00Z','Received','+18015550007','Jordyn','Jordyn','different contact','jordyn-two','direct',null),
('day-before','2025-08-15T05:59:59Z','Received','+18015550001','Mom','Mom','before',null,'direct',null),
('day-first','2025-08-15T06:00:00Z','Received','+18015550001','Mom','Mom','within',null,'direct',null),
('day-sent','2025-08-15T06:00:00Z','Sent',null,null,'Mom','sent',null,'direct',null),
('day-last','2025-08-16T05:59:59Z','Received','+18015550001','Mom','Mom','within',null,'direct',null),
('day-after','2025-08-16T06:00:00Z','Received','+18015550001','Mom','Mom','after',null,'direct',null);
\ir ../../sql/migrations/message_tools.sql
\ir ../../sql/migrations/stable_chat_context.sql
do $$
declare result jsonb;
begin
result := public.mm_tool_messages('all',p_start=>'2025-08-15T06:00:00Z',p_end=>'2025-08-16T06:00:00Z',p_direction=>'Received');
assert (result->>'total_count')::int=2, 'date/direction boundaries';
result := public.mm_tool_messages('group',p_chat_guid=>'bird-one',p_order=>'oldest',p_limit=>1);
assert result->'messages'->0->>'guid'='bird-first', 'stable group oldest';
assert (result->>'total_count')::int=2, 'stable group population';
result := public.mm_tool_groups('Bird Mansion');
assert jsonb_array_length(result->'groups')=2, 'duplicate group names';
result := public.mm_tool_messages('direct',p_identity=>'phone:18015550006');
assert (result->>'total_count')::int=2, 'stable direct identity across duplicate labels';
assert not exists(select 1 from jsonb_array_elements(result->'messages') r where r->>'guid'='other-jordyn'), 'exclude other sender';
result := public.mm_tool_messages('author',p_identity=>'phone:18015550001',p_query=>'moving',p_start=>'2026-11-01');
assert (result->>'total_count')::int=1, 'author moving search';
result := public.mm_tool_messages('group',p_chat_guid=>'family-one',p_query=>'Saratoga');
assert result->'messages'->0->>'guid'='link', 'search synced preview title';
result := public.mm_tool_messages('all',p_start=>'2025-08-15T06:00:00Z',p_end=>'2025-08-16T06:00:00Z',p_limit=>0);
assert (result->>'sent')::int=1 and (result->>'received')::int=2, 'exact aggregate';
assert jsonb_array_length(result->'messages')=0, 'count does not return body';
assert not has_function_privilege('anon','public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)','EXECUTE'), 'anon denied';
assert has_function_privilege('service_role','public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)','EXECUTE'), 'service role allowed';
end $$;
do $$
declare result jsonb;
begin
select jsonb_agg(to_jsonb(c)) into result from public.mm_verified_chat_context(array['mom-move']) c;
assert exists(select from jsonb_array_elements(result) r where r->>'guid'='link'), 'preview is nearby';
assert not exists(select from jsonb_array_elements(result) r where r->>'guid'='decoy'), 'same-name decoy excluded';
end $$;
