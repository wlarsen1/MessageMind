-- Disposable fixture only: transaction rollback leaves no synthetic scale data.
\set ON_ERROR_STOP on
begin;
do $$ begin
  if (select count(*) from public.mm_evaluation_fixture where version='synthetic-v1')<>1 then
    raise exception 'Use the dedicated evaluation fixture';
  end if;
end $$;
insert into public.messages(guid,timestamp,direction,sender,contact_name,conversation,body,chat_guid,chat_kind)
select 'scale-'||g,'2020-01-01'::timestamptz+g*interval '1 minute',
 case when g%2=1 then 'Received' else 'Sent' end,
 case when g%2=1 then '+1999'||lpad((((g-1)/50)+1)::text,7,'0') end,
 'Synthetic contact '||((g-1)/50+1),'Synthetic contact '||((g-1)/50+1),
 'Synthetic benchmark message','scale-thread-'||((g-1)/50+1),'direct'
from generate_series(1,50000) g;
update public.messages set sender='(999) 000-0001' where guid='scale-1';
update public.messages set conversation='Same display name' where chat_guid in ('scale-thread-1','scale-thread-2');
insert into public.messages(guid,timestamp,direction,sender,conversation,body,chat_guid,chat_kind) values
 ('scale-mixed-target','2019-01-01','Received','+19990000001','Mixed','target','scale-mixed','direct'),
 ('scale-mixed-other','2026-01-01','Received','+19990009999','Mixed','other','scale-mixed','direct'),
 ('scale-mixed-sent','2019-01-01','Sent',null,'Mixed','ambiguous sent','scale-mixed','direct'),
 ('scale-sent-only','2018-01-01','Sent',null,'Same display name','sent only','scale-unverified','direct'),
 ('scale-legacy-target','2019-01-01','Received','+19990000001','Legacy collision','target',null,'direct'),
 ('scale-legacy-other','2026-01-01','Received','+19990009999','Legacy collision','other',null,'direct');
-- A heavily used contact must also avoid row-by-row membership scans.
insert into public.messages(guid,timestamp,direction,sender,conversation,body,chat_guid,chat_kind)
select 'busy-'||g,'2022-01-01'::timestamptz+g*interval '1 minute',
 case when g%2=1 then 'Received' else 'Sent' end,
 case when g%2=1 then '+18880000001' end,
 'Busy fictional contact','Synthetic busy-thread message','busy-thread','direct'
from generate_series(1,7000) g;
analyze public.messages;
set local statement_timeout='6s';
do $$
declare r jsonb;
begin
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_order=>'oldest',p_limit=>1);
 assert r->'messages'->0->>'guid'='scale-1','first message stays in verified stable thread';
 assert (r->>'total_count')::int=50,'exclude same-name, mixed-identity and sent-only threads';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_order=>'oldest',p_direction=>'Sent',p_limit=>1);
 assert r->'messages'->0->>'guid'='scale-2','first sent message';
 assert (r->>'total_count')::int=25,'sent population';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_order=>'newest',p_direction=>'Received',p_limit=>1);
 assert r->'messages'->0->>'guid'='scale-49','last received message';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_end=>'2021-01-01',p_order=>'oldest',p_limit=>1);
 assert r->'messages'->0->>'guid'='scale-1','verify full sender history before applying date bounds';
 assert (r->>'total_count')::int=50,'later conflicting sender still invalidates earlier thread';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_limit=>0);
 assert r->'messages'='[]'::jsonb and (r->>'sent')::int=25 and (r->>'received')::int=25,'counts remain exact';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990001111',p_limit=>1);
 assert (r->>'total_count')::int=0 and r->'messages'='[]'::jsonb,'unknown identity remains empty';
 assert not has_function_privilege('anon','public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)','EXECUTE'),'anon denied';
 assert not has_function_privilege('authenticated','public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)','EXECUTE'),'browser role denied';
 assert has_function_privilege('service_role','public.mm_tool_messages(text,text,text,text,text,timestamptz,timestamptz,text,text,integer,integer)','EXECUTE'),'backend allowed';
end $$;
-- PL/pgSQL can reuse a generic plan after several calls. Verify that path too.
set local plan_cache_mode=force_generic_plan;
do $$ declare r jsonb; begin
 r:=public.mm_tool_messages('direct',p_identity=>'phone:18880000001',p_order=>'oldest',p_limit=>1);
 assert r->'messages'->0->>'guid'='busy-1' and (r->>'total_count')::int=7000,'busy thread generic plan';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:18880000001',p_order=>'oldest',p_direction=>'Sent',p_limit=>1);
 assert r->'messages'->0->>'guid'='busy-2' and (r->>'total_count')::int=3500,'busy thread sent population';
 r:=public.mm_tool_messages('direct',p_identity=>'phone:19990000001',p_order=>'oldest',p_limit=>1);
 assert r->'messages'->0->>'guid'='scale-1' and (r->>'total_count')::int=50,'generic cached plan';
end $$;
rollback;
