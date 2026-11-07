-- MessageMind Insights · Stage 2 (read-only).
-- Install in Supabase SQL Editor after Stage 1 insights_schema.sql.
-- No raw messages or GUIDs are returned; no OpenAI calls.
--
-- Estimates, not verified conversational turns:
--   "You replied" = Sent immediately after Received in same stored chat
--   "They replied" = Received immediately after Sent in same stored chat
--   Both require gap > 0 and <= 6 hours.
--   "Conversation started" = first message after >12h of inactivity,
--   where a preceding message exists INSIDE the selected date range.
--   The first row in each chat/range is unknown and NOT counted.
-- Group chats, duplicated chat labels, unsynced texts and other devices
-- can distort these values. Do NOT interpret as definitive reply intent.
create or replace function public.mm_insights_advanced(
    p_start timestamptz default null,
    p_end timestamptz default null,
    p_contact text default null,
    p_timezone text default 'UTC',
    p_compare_a text default null,
    p_compare_b text default null
)
returns jsonb
language sql stable security invoker
set search_path=public
as $function$
with base as materialized (
  select m.guid, m."timestamp",m.direction,m.sender,m.contact_name,
         m.conversation,
         coalesce(nullif(btrim(m.conversation),''),
                  nullif(btrim(m.contact_name),''),
                  nullif(btrim(m.sender),''),'Unknown chat') as chat_label
  from public.messages m
  where m."timestamp" is not null
    and (p_start is null or m."timestamp" >= p_start)
    and (p_end is null or m."timestamp" < p_end)
),
scoped as materialized (
  select * from base b
  where nullif(btrim(p_contact),'') is null
    or position(lower(btrim(p_contact)) in lower(coalesce(b.conversation,''))) > 0
    or position(lower(btrim(p_contact)) in lower(coalesce(b.contact_name,''))) > 0
    or position(lower(btrim(p_contact)) in lower(coalesce(b.sender,''))) > 0
),
ordered as (
  select b.*,
         lag(b."timestamp") over
           (partition by b.chat_label order by b."timestamp",b.guid) as previous_at,
         lag(b.direction) over
           (partition by b.chat_label order by b."timestamp",b.guid) as previous_direction
  from scoped b
),
annotated as materialized (
  select o.*,
         extract(epoch from (o."timestamp"-o.previous_at))/60.0 as gap_minutes
  from ordered o
),
responses as (
  select a.direction,a.gap_minutes
  from annotated a
  where a.previous_at is not null
    and a.gap_minutes > 0 and a.gap_minutes <= 360
    and a.direction in ('Sent','Received')
    and a.previous_direction in ('Sent','Received')
    and a.direction <> a.previous_direction
),
reply_totals as (
  select
    count(*) filter(where direction='Sent')::bigint my_samples,
    count(*) filter(where direction='Received')::bigint their_samples,
    round(avg(gap_minutes) filter(where direction='Sent')::numeric,1) my_avg_minutes,
    round(avg(gap_minutes) filter(where direction='Received')::numeric,1) their_avg_minutes,
    round(percentile_cont(0.5) within group(order by gap_minutes)
          filter(where direction='Sent')::numeric,1) my_median_minutes,
    round(percentile_cont(0.5) within group(order by gap_minutes)
          filter(where direction='Received')::numeric,1) their_median_minutes
  from responses
),
starts as (
  select chat_label,direction
  from annotated
  where previous_at is not null and gap_minutes > 720
    and direction in ('Sent','Received')
),
start_totals as (
  select count(*) filter(where direction='Sent')::bigint by_me,
         count(*) filter(where direction='Received')::bigint by_others
  from starts
),
start_chat as (
  select chat_label label,
         count(*) filter(where direction='Sent')::bigint by_me,
         count(*) filter(where direction='Received')::bigint by_others,
         count(*)::bigint total
  from starts group by chat_label
),
hourly as (
  select extract(hour from ("timestamp" at time zone p_timezone))::int as hour_of_day,
         count(*)::bigint total
  from scoped group by 1
),
weekdays as (
  select extract(isodow from ("timestamp" at time zone p_timezone))::int as day_of_week,
         count(*)::bigint total
  from scoped group by 1
),
compare_keys as (
  select 'A'::text as slot, nullif(btrim(p_compare_a),'') as label
  union all
  select 'B'::text, nullif(btrim(p_compare_b),'')
),
compare_rows as materialized (
  select c.slot,c.label,b.*
  from compare_keys c join base b on c.label is not null
   and (
     position(lower(c.label) in lower(coalesce(b.conversation,''))) > 0
     or position(lower(c.label) in lower(coalesce(b.contact_name,''))) > 0
     or position(lower(c.label) in lower(coalesce(b.sender,''))) > 0
   )
),
compare_ordered as (
  select c.*,
         lag(c."timestamp") over (
           partition by c.slot,c.chat_label order by c."timestamp",c.guid
         ) as previous_at,
         lag(c.direction) over (
           partition by c.slot,c.chat_label order by c."timestamp",c.guid
         ) as previous_direction
  from compare_rows c
),
compare_replies as (
  select slot,
         extract(epoch from ("timestamp"-previous_at))/60.0 as minutes
  from compare_ordered
  where direction='Sent' and previous_direction='Received'
    and previous_at is not null
    and "timestamp">previous_at
    and "timestamp"-previous_at <= interval '6 hours'
),
compare_response as (
  select slot,
         count(*)::bigint samples,
         round(avg(minutes)::numeric,1) avg_minutes,
         round(percentile_cont(0.5) within group (order by minutes)::numeric,1) median_minutes
  from compare_replies group by slot
),
compare_counts as (
  select slot,count(*)::bigint total,
         count(*) filter(where direction='Sent')::bigint sent,
         count(*) filter(where direction='Received')::bigint received
  from compare_rows group by slot
)
select jsonb_build_object(
  'method','direction_switch_estimates_v1',
  'reply_window_hours',6,
  'conversation_gap_hours',12,
  'hourly',coalesce((
    select jsonb_agg(jsonb_build_object('hour',h.hour_of_day,'total',coalesce(v.total,0))
                     order by h.hour_of_day)
    from generate_series(0,23) as h(hour_of_day)
    left join hourly v on v.hour_of_day=h.hour_of_day
  ),'[]'::jsonb),
  'weekdays',coalesce((
    select jsonb_agg(jsonb_build_object('day',d.day_of_week,'total',coalesce(v.total,0))
                     order by d.day_of_week)
    from generate_series(1,7) as d(day_of_week)
    left join weekdays v on v.day_of_week=d.day_of_week
  ),'[]'::jsonb),
  'response_times',(select to_jsonb(r) from reply_totals r),
  'conversation_starts',(select to_jsonb(t) from start_totals t),
  'top_initiated_chats',coalesce((
    select jsonb_agg(jsonb_build_object(
      'label',r.label,'by_me',r.by_me,'by_others',r.by_others,'total',r.total
    ) order by r.total desc,r.label)
    from (
      select label,by_me,by_others,total from start_chat
      order by total desc,label limit 10
    ) r
  ),'[]'::jsonb),
  'comparisons',coalesce((
    select jsonb_agg(jsonb_build_object(
      'slot',k.slot,'label',k.label,
      'total',coalesce(c.total,0),'sent',coalesce(c.sent,0),
      'received',coalesce(c.received,0),
      'my_avg_minutes',r.avg_minutes,'my_median_minutes',r.median_minutes,
      'my_samples',coalesce(r.samples,0)
    ) order by k.slot)
    from compare_keys k
    left join compare_counts c on c.slot=k.slot
    left join compare_response r on r.slot=k.slot
    where k.label is not null
  ),'[]'::jsonb)
);
$function$;

revoke all on function public.mm_insights_advanced(
  timestamptz,timestamptz,text,text,text,text
) from public,anon,authenticated;
grant execute on function public.mm_insights_advanced(
  timestamptz,timestamptz,text,text,text,text
) to service_role;

-- Count-only smoke test:
-- select jsonb_array_length(
--   public.mm_insights_advanced(null,null,null,'America/Denver',null,null)->'hourly'
-- ); -- 24
