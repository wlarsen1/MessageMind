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
\ir ../../sql/migrations/thread_context.sql
insert into public.messages(guid,timestamp,direction,conversation,body,chat_guid,chat_kind) values
('kate-day','2026-11-16T20:00:00Z','Received','Kate','Saturday works!','kate-thread','direct'),
('kate-venue','2026-11-17T20:24:00Z','Sent','Kate','7:45 at Escapes in Time in Orem','kate-thread','direct'),
('kate-yes','2026-11-17T22:20:00Z','Received','Kate','Yup!','kate-thread','direct'),
('kate-booked','2026-11-18T00:37:00Z','Sent','Kate','We got it booked and are all set','kate-thread','direct'),
('kate-decoy','2026-11-17T21:00:00Z','Received','Kate','different person','different-kate-thread','direct');
do $$
declare result jsonb; anchor_row public.messages; changed integer;
begin
result:=public.mm_thread_context('kate-venue','around',null,2);
assert jsonb_array_length(result->'messages')=4, 'booking assembled across multiple days';
assert exists(select from jsonb_array_elements(result->'messages') r where r->>'guid'='kate-booked'), 'booking confirmation included';
assert not exists(select from jsonb_array_elements(result->'messages') r where r->>'guid'='kate-decoy'), 'same-label thread excluded';
result:=public.mm_thread_context('mom-move','around',null,6);
assert exists(select from jsonb_array_elements(result->'messages') r where r->>'guid'='link'), 'moving preview available';
assert not exists(select from jsonb_array_elements(result->'messages') r where r->>'guid'='decoy'), 'duplicate named group isolated';
result:=public.mm_thread_context('kate-venue','around',null,1);
assert (result->>'has_newer')::boolean, 'more context signaled';
result:=public.mm_thread_context('kate-venue','newer','kate-yes',1);
assert result->'messages'->0->>'guid'='kate-booked', 'newer cursor page';
result:=public.mm_thread_context('kate-venue','older','kate-venue',1);
assert result->'messages'->0->>'guid'='kate-day', 'older cursor spans days';
result:=public.mm_thread_context('kate-venue','around','kate-decoy',6);
assert not (result->>'available')::boolean and jsonb_array_length(result->'messages')=0, 'foreign thread cursor rejected';
result:=public.mm_thread_context('day-first');
assert not (result->>'available')::boolean, 'missing thread ID explicit';
select * into anchor_row from public.messages where guid='day-first';
changed:=public.mm_backfill_thread_metadata('[{"guid":"day-first","chat_guid":"old-mom","chat_kind":"direct","contact_name":"Mom Renamed","body":"forged"},{"guid":"not-synced","chat_guid":"old-mom","chat_kind":"direct"}]');
assert changed=1, 'metadata only updates existing records';
assert (select body=anchor_row.body and timestamp=anchor_row.timestamp and direction=anchor_row.direction and chat_guid='old-mom' from public.messages where guid='day-first'), 'body direction timestamp preserved';
assert not has_function_privilege('anon','public.mm_thread_context(text,text,text,integer)','EXECUTE'), 'thread tool private';
assert not has_function_privilege('authenticated','public.mm_backfill_thread_metadata(jsonb)','EXECUTE'), 'metadata service role only';
end $$;
