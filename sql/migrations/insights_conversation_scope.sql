-- Install after chat_kind_schema.sql. Legacy Insights RPCs remain available.
begin;

create or replace function public.mm_insights_direct_rows(
  p_start timestamptz, p_end timestamptz
)
returns table(guid text, "timestamp" timestamptz, direction text, body text,
              identity_key text, thread_key text, chat_label text)
language sql stable security invoker
set search_path=public
as $$
  with labels as (
    SELECT
      lower(btrim(m.conversation)) AS label_key,
      min(CASE
        WHEN btrim(coalesce(m.sender,'')) ~*
          '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
        THEN 'email:' || lower(btrim(m.sender))
        WHEN btrim(coalesce(m.sender,'')) ~ '^[+]?[0-9[:space:]().-]+$'
          AND length(regexp_replace(m.sender,'[^0-9]','','g')) BETWEEN 10 AND 15
        THEN 'phone:' || CASE
          WHEN length(regexp_replace(m.sender,'[^0-9]','','g'))=10
          THEN '1' || regexp_replace(m.sender,'[^0-9]','','g')
          ELSE regexp_replace(m.sender,'[^0-9]','','g')
        END
      END) AS identity_key,
      count(DISTINCT CASE
        WHEN btrim(coalesce(m.sender,'')) ~*
          '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$'
        THEN 'email:' || lower(btrim(m.sender))
        WHEN btrim(coalesce(m.sender,'')) ~ '^[+]?[0-9[:space:]().-]+$'
          AND length(regexp_replace(m.sender,'[^0-9]','','g')) BETWEEN 10 AND 15
        THEN 'phone:' || CASE
          WHEN length(regexp_replace(m.sender,'[^0-9]','','g'))=10
          THEN '1' || regexp_replace(m.sender,'[^0-9]','','g')
          ELSE regexp_replace(m.sender,'[^0-9]','','g')
        END
      END) AS sender_count
    FROM public.messages m
    WHERE m.chat_kind = 'direct' AND m.direction = 'Received'
      AND nullif(btrim(m.conversation),'') IS NOT NULL
    GROUP BY lower(btrim(m.conversation))
),
  verified_threads as (
    select label_key, identity_key from labels where sender_count = 1
  )
  select m.guid, m."timestamp", m.direction, m.body, t.identity_key, t.label_key,
         btrim(m.conversation)
  from public.messages m
  join verified_threads t
    on t.label_key = lower(btrim(m.conversation))
  where m.chat_kind = 'direct'
    and m.direction in ('Sent', 'Received')
    and (p_start is null or m."timestamp" >= p_start)
    and (p_end is null or m."timestamp" < p_end);
$$;

revoke all on function public.mm_insights_direct_rows(timestamptz,timestamptz)
  from public,anon,authenticated;
grant execute on function public.mm_insights_direct_rows(timestamptz,timestamptz)
  to service_role;

create or replace function public.mm_insights_direct_dashboard(
    p_start timestamptz default null,
    p_end timestamptz default null,
    p_contact text default null,
    p_timezone text default 'UTC'
)
returns jsonb
language sql stable security invoker
set search_path=public
as $function$
with scoped as materialized (
  select "timestamp", direction, body, chat_label
  from public.mm_insights_direct_rows(p_start,p_end)
  where p_contact is null or identity_key=p_contact
),
totals as (
  select count(*)::bigint total,
         count(*) filter (where direction='Sent')::bigint sent,
         count(*) filter (where direction='Received')::bigint received,
         min("timestamp") first_message,
         max("timestamp") last_message
  from scoped
),
monthly as (
  select to_char(date_trunc('month',"timestamp" at time zone p_timezone),
                 'YYYY-MM') as month,
         count(*)::bigint total,
         count(*) filter (where direction='Sent')::bigint sent,
         count(*) filter (where direction='Received')::bigint received
  from scoped where "timestamp" is not null
  group by 1
),
by_chat as (
  select chat_label label, count(*)::bigint total,
         count(*) filter (where direction='Sent')::bigint sent,
         count(*) filter (where direction='Received')::bigint received
  from scoped
  group by chat_label
),
words as (
  select w.word
  from scoped s
  cross join lateral regexp_split_to_table(
    translate(lower(coalesce(s.body,'')), chr(39), ''),
    '[^[:alpha:]]+'
  ) as w(word)
  where s.direction='Sent' and length(w.word) between 1 and 32
),
word_counts as materialized (
  select word, count(*)::bigint uses from words group by word
)
select jsonb_build_object(
  'total',t.total,
  'sent',t.sent,
  'received',t.received,
  'first_message',t.first_message,
  'last_message',t.last_message,
  'monthly',coalesce((
    select jsonb_agg(jsonb_build_object(
       'month',v.month,'total',v.total,'sent',v.sent,'received',v.received
    ) order by v.month)
    from monthly v
  ),'[]'::jsonb),
  'top_chats',coalesce((
    select jsonb_agg(jsonb_build_object(
        'label',c.label,'total',c.total,'sent',c.sent,'received',c.received
    ) order by c.total desc,c.label)
    from (
      select label,total,sent,received
      from by_chat order by total desc,label limit 12
    ) c
  ),'[]'::jsonb),
  'top_words_all',coalesce((
    select jsonb_agg(jsonb_build_object('word',w.word,'count',w.uses)
                     order by w.uses desc,w.word)
    from (
      select word,uses from word_counts
      order by uses desc,word limit 15
    ) w
  ),'[]'::jsonb),
  'top_words_meaningful',coalesce((
    select jsonb_agg(jsonb_build_object('word',w.word,'count',w.uses)
                     order by w.uses desc,w.word)
    from (
      select word,uses from word_counts
      where word not in (
        'a','an','and','are','as','at','be','been','but','by','can','did',
        'do','does','for','from','had','has','have','he','her','him','his',
        'i','if','im','in','is','it','its','just','me','my','not','of','on',
        'or','our','she','so','that','the','their','them','there','they',
        'this','to','up','us','was','we','were','what','when','where',
        'which','who','why','will','with','would','you','your'
      )
      order by uses desc,word limit 15
    ) w
  ),'[]'::jsonb)
)
from totals t;
$function$;

revoke all on function public.mm_insights_direct_dashboard(
  timestamptz,timestamptz,text,text
) from public,anon,authenticated;
grant execute on function public.mm_insights_direct_dashboard(
  timestamptz,timestamptz,text,text
) to service_role;

create or replace function public.mm_insights_direct_advanced(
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
  select guid, "timestamp", direction, identity_key, thread_key, chat_label
  from public.mm_insights_direct_rows(p_start,p_end)
  where "timestamp" is not null
),
scoped as materialized (
  select * from base where p_contact is null or identity_key=p_contact
),
ordered as (
  select b.*,
         lag(b."timestamp") over
           (partition by b.thread_key order by b."timestamp",b.guid) as previous_at,
         lag(b.direction) over
           (partition by b.thread_key order by b."timestamp",b.guid) as previous_direction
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
  from compare_keys c join base b on b.identity_key=c.label
),
compare_ordered as (
  select c.*,
         lag(c."timestamp") over (
           partition by c.slot,c.thread_key order by c."timestamp",c.guid
         ) as previous_at,
         lag(c.direction) over (
           partition by c.slot,c.thread_key order by c."timestamp",c.guid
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

revoke all on function public.mm_insights_direct_advanced(
  timestamptz,timestamptz,text,text,text,text
) from public,anon,authenticated;
grant execute on function public.mm_insights_direct_advanced(
  timestamptz,timestamptz,text,text,text,text
) to service_role;

commit;
