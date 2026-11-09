-- MessageMind exact conversation word-mention rankings.
-- Run once in Supabase SQL Editor. Read-only to the service-role client.
-- Whole-word (not substring), case-insensitive single-token matching.
-- Counts matching MESSAGES, not speculative AI relevance or total occurrences.
-- Contact/conversation labels can drift across historic messages; ranking is
-- by stored label, and cannot prove two identical labels are one real thread.
-- Group chats are excluded for personal/direct questions.

CREATE OR REPLACE FUNCTION public.mm_conversation_word_mentions(
  p_word text,
  p_direct_only boolean DEFAULT true,
  p_group_only boolean DEFAULT false,
  p_limit integer DEFAULT 10
)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=public
AS $$
DECLARE
  found jsonb;
BEGIN
  IF p_word IS NULL OR p_word !~ '^[A-Za-z]{2,40}$' THEN
    RAISE EXCEPTION 'Search word must be 2-40 letters';
  END IF;
  IF p_direct_only IS NULL OR p_group_only IS NULL OR (p_direct_only AND p_group_only) THEN
    RAISE EXCEPTION 'Invalid chat scope';
  END IF;
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 20 THEN
    RAISE EXCEPTION 'Invalid result limit';
  END IF;

  -- A word cannot be injected into SQL or the full-text query language.
  -- 'simple' does not stem proper names, and its lexeme boundaries avoid
  -- false substring matches (e.g., Preston != Prestonsville).
  WITH matching AS MATERIALIZED (
    SELECT
      m.guid,
      m."timestamp",
      m.direction,
      m.chat_kind,
      btrim(m.conversation) AS label
    FROM public.messages m
    WHERE m.chat_kind IN ('direct','group')
      AND (NOT p_direct_only OR m.chat_kind='direct')
      AND (NOT p_group_only OR m.chat_kind='group')
      AND nullif(btrim(m.conversation),'') IS NOT NULL
      AND nullif(btrim(m.body),'') IS NOT NULL
      AND to_tsvector('simple'::regconfig,coalesce(m.body,''))
          @@ plainto_tsquery('simple'::regconfig,p_word)
  ),
  grouped AS (
    SELECT
      chat_kind,
      lower(label) AS label_key,
      min(label) AS label,
      count(*)::bigint AS matching_messages,
      max("timestamp") AS latest_at
    FROM matching
    GROUP BY chat_kind,lower(label)
  ),
  ranked AS (
    SELECT g.*,
      row_number() over (
        ORDER BY matching_messages DESC, latest_at DESC, label_key ASC
      ) AS rank
    FROM grouped g
  )
  SELECT jsonb_build_object(
    'matching_messages',(SELECT count(*) FROM matching),
    'conversation_count',(SELECT count(*) FROM grouped),
    'ranked_conversations',coalesce((
      SELECT jsonb_agg(jsonb_build_object(
        'label',r.label,'chat_kind',r.chat_kind,
        'matching_messages',r.matching_messages,
        'latest_at',r.latest_at
      ) ORDER BY r.rank)
      FROM ranked r WHERE r.rank<=p_limit
    ),'[]'::jsonb)
  ) INTO found;
  RETURN found;
END;
$$;

REVOKE ALL ON FUNCTION public.mm_conversation_word_mentions(text,boolean,boolean,integer)
  FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_conversation_word_mentions(text,boolean,boolean,integer)
  TO service_role;

-- Optional index for larger histories. Build outside a transaction if needed:
-- CREATE INDEX CONCURRENTLY IF NOT EXISTS mm_messages_fts_simple_idx
--   ON public.messages USING GIN (to_tsvector('simple'::regconfig,coalesce(body,'')));
--
-- Safe metadata-only diagnostic after installation:
-- SELECT (public.mm_conversation_word_mentions('Preston',true,false,10)->>'conversation_count')::integer;
