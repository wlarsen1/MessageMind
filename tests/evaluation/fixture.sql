-- Run ONLY in a new disposable database; existing messages table makes setup fail.
\set ON_ERROR_STOP on
\ir ../sql/message_tools.sql
insert into public.messages values
('mom-late','2026-11-18T19:08:00Z','Received','+18015550001','Mom','Mom','The casita is available now.','mom-direct','direct',null),
('no-preview','2026-11-03T22:20:00Z','Received','+18015550010','Dana','No Preview','Would you move to either of these places?','no-preview-thread','group',null);
insert into public.messages values
('mom-checkin','2026-11-08T20:00:00Z','Received','+18015550001','Mom','Mom','How was your week?','mom-direct','direct',null);
update public.messages set sender='+18015550008',contact_name='Kate'
 where guid in ('kate-day','kate-yes');
update public.messages set sender='+18015550009',contact_name='Katie Larsen',conversation='Katie Larsen'
 where guid='kate-decoy';
-- Marker prevents the evaluation runner from querying an ordinary project database.
create table public.mm_evaluation_fixture (version text primary key);
insert into public.mm_evaluation_fixture values ('synthetic-v1');

-- One saved identity; the alternate name requires an explicit confirmed alias.
insert into public.messages values
('preston-plan','2026-11-20T20:00:00Z','Received','+18015550011','Presty','Presty','Want to work on the project together Friday?','preston-thread','direct',null),
('presty-reply','2026-11-20T20:05:00Z','Received','+18015550011','Presty','Presty','Thanks for helping. I will bring the notes.','preston-thread','direct',null);

-- Broad analysis must reach older/middle periods despite a busy recent window.
insert into public.messages
select 'rowan-overview-'||lpad(g::text,2,'0'),
       make_timestamptz(2023+g/12,1,1+g%12,18,0,0,'UTC'),
       case when g%2=0 then 'Sent' else 'Received' end,
       case when g%2=1 then '+18015550020' end,'Rowan','Rowan',
       case g/12
         when 0 then 'Thanks for studying together. I enjoy our friendly library sessions.'
         when 1 then 'I am overwhelmed with work and need to pause our weekly meetings.'
         when 2 then 'Glad we reconnected. Let us catch up over lunch next week.'
         else case when g=47 then 'Meet at 7:45 at the library.'
                   else 'Thanks for being flexible. Let us coordinate the project schedule.' end
       end,'rowan-history','direct',null
from generate_series(0,47) g;
insert into public.messages values
('rowan-group-decoy','2022-01-01T18:00:00Z','Received','+18015550020','Rowan','Rowan group','Unrelated group exchange','rowan-decoy','group',null);

-- A complete short exchange supports several separately delivered tone examples.
insert into public.messages values
('avery-tone-1','2026-11-28T18:00:00Z','Sent',null,'Avery','Avery','Could I come watch the game with you at seven?','avery-tone','direct',null),
('avery-tone-2','2026-11-28T18:01:00Z','Received','+18015550031','Avery','Avery','Absolutely! Looking forward to it.','avery-tone','direct',null),
('avery-tone-3','2026-11-28T18:02:00Z','Sent',null,'Avery','Avery','Sorry, I am running late while visiting family.','avery-tone','direct',null),
('avery-tone-4','2026-11-28T18:03:00Z','Received','+18015550031','Avery','Avery','No worries at all. Take your time.','avery-tone','direct',null),
('avery-tone-5','2026-11-28T18:04:00Z','Sent',null,'Avery','Avery','Thanks! I will join for the second half.','avery-tone','direct',null),
('avery-tone-6','2026-11-28T18:05:00Z','Received','+18015550031','Avery','Avery','Perfect, see you then!','avery-tone','direct',null);

-- Existing databases receive the same compatible upgrade; repeat is safe.
\ir ../../sql/migrations/chronological_query_speed.sql
\ir ../../sql/migrations/chronological_query_speed.sql
\ir ../sql/chronological_scale.sql
