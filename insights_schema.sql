-- MessageMind Insights · Stage 1 (read-only aggregate statistics).
-- Run ONCE in Supabase SQL Editor, then deploy the newest GitHub commit.
-- No raw message bodies, GUIDs, or OpenAI API calls are returned.
-- Conversation labels can themselves contain phone numbers/handles; the
-- owner-only endpoint intentionally displays these labels to the owner.
-- The underlying Supabase messages table is NEVER modified by this function.
--
-- The function uses exact local-date boundaries provided by the authenticated
-- server, and the validated IANA timezone for monthly groupings.
-- Contact filtering matches the visible contact/conversation/sender labels.
-- 'Top chats' reflects the sync's conversation labels, which may include
-- group chats and are not stable unique contact identifiers.
-- Most-used words count SENT message text, with apostrophes omitted.
-- Words/emoji outside alphabetical tokens are not included.
create or replace function public.mm_insights_dashboard(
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
  select m."timestamp",m.direction,m.body,
         coalesce(nullif(btrim(m.conversation),''),
                  nullif(btrim(m.contact_name),''),
                  nullif(btrim(m.sender),''),'Unknown chat') as chat_label
  from public.messages m
  where (p_start is null or m."timestamp" >= p_start)
    and (p_end is null or m."timestamp" < p_end)
    and (
      nullif(btrim(p_contact),'') is null
      or position(lower(btrim(p_contact)) in lower(coalesce(m.conversation,''))) > 0
      or position(lower(btrim(p_contact)) in lower(coalesce(m.contact_name,''))) > 0
      or position(lower(btrim(p_contact)) in lower(coalesce(m.sender,''))) > 0
    )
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
words as materialized (
  select w.word
  from scoped s
  cross join lateral regexp_split_to_table(
    translate(lower(coalesce(s.body,'')), chr(39), ''),
    '[^[:alpha:]]+'
  ) as w(word)
  where s.direction='Sent' and length(w.word) between 1 and 32
),
word_counts as (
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

revoke all on function public.mm_insights_dashboard(
  timestamptz,timestamptz,text,text
) from public,anon,authenticated;
grant execute on function public.mm_insights_dashboard(
  timestamptz,timestamptz,text,text
) to service_role;

-- Optional count-only smoke test after installation:
-- SELECT (public.mm_insights_dashboard(null,null,null,'America/Denver')->>'total')::bigint;
