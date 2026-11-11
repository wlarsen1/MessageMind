-- MessageMind exact personal-chat existence and conversation overview.
-- Run in Supabase SQL Editor once. Message bodies are NEVER returned.
-- Access is limited to the backend's service role; not exposed to browsers.
--
-- chat_kind='direct' comes from the Mac membership classifier. Because
-- "conversation" is a display label, it is not a permanent Apple chat ID.
-- A label with different received sender addresses is excluded as ambiguous;
-- a sent-only label is excluded when no received address verifies its owner.
-- Distinct sender addresses are not silently merged because names match.

CREATE OR REPLACE FUNCTION public.mm_direct_chat_overview(
    p_identity text DEFAULT NULL,
    p_direction text DEFAULT 'total',
    p_limit integer DEFAULT 20
)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=public
AS $$
DECLARE
  result jsonb;
BEGIN
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 30 THEN
    RAISE EXCEPTION 'Invalid overview result limit';
  END IF;
  IF p_direction IS NULL OR p_direction NOT IN ('total','sent','received') THEN
    RAISE EXCEPTION 'Invalid message direction';
  END IF;
  IF p_identity IS NOT NULL AND (
       length(p_identity)>250
       OR p_identity !~ '^(phone:[0-9]{10,15}|email:[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+)$'
  ) THEN
    RAISE EXCEPTION 'Invalid verified contact identity';
  END IF;

  WITH base AS MATERIALIZED (
    SELECT
      lower(btrim(m.conversation)) AS thread_key,
      btrim(m.conversation) AS label,
      m.contact_name, m.direction, m."timestamp", m.guid,
      CASE WHEN m.direction='Received' THEN
        CASE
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
          ELSE NULL
        END
      ELSE NULL END AS address_key
    FROM public.messages m
    WHERE m.chat_kind='direct'
      AND m.direction IN ('Sent','Received')
      AND nullif(btrim(m.conversation),'') IS NOT NULL
  ),
  thread_verification AS (
    SELECT thread_key,
           count(DISTINCT address_key) AS sender_count,
           min(address_key) AS identity_key
    FROM base
    GROUP BY thread_key
  ),
  verified_messages AS (
    SELECT b.*,t.identity_key
    FROM base b
    JOIN thread_verification t USING (thread_key)
    WHERE t.sender_count=1
  ),
  identities AS (
    SELECT
      b.identity_key,
      coalesce(
        (array_agg(nullif(btrim(b.contact_name),'')
          ORDER BY b."timestamp" DESC,b.guid DESC)
          FILTER (WHERE nullif(btrim(b.contact_name),'') IS NOT NULL))[1],
        (array_agg(b.label ORDER BY b."timestamp" DESC,b.guid DESC))[1]
      ) AS display_name,
      count(DISTINCT b.thread_key)::bigint AS thread_count,
      count(*)::bigint AS total,
      count(*) FILTER (WHERE b.direction='Sent')::bigint AS sent,
      count(*) FILTER (WHERE b.direction='Received')::bigint AS received,
      min(b."timestamp") AS first_at,
      max(b."timestamp") AS last_at,
      max(b."timestamp") FILTER (WHERE b.direction='Sent') AS last_sent_at,
      max(b."timestamp") FILTER (WHERE b.direction='Received') AS last_received_at
    FROM verified_messages b
    GROUP BY b.identity_key
  ),
  ranked AS (
    SELECT *
    FROM identities
    WHERE (p_identity IS NULL OR identity_key=p_identity)
      AND (p_direction='total'
           OR (p_direction='sent' AND sent>0)
           OR (p_direction='received' AND received>0))
    ORDER BY last_at DESC NULLS LAST,identity_key
    LIMIT p_limit
  )
  SELECT jsonb_build_object(
    'identity_count', (SELECT count(*)::bigint FROM identities),
    'sent_identity_count',
      (SELECT count(*)::bigint FROM identities WHERE sent>0),
    'received_identity_count',
      (SELECT count(*)::bigint FROM identities WHERE received>0),
    'direct_conversation_count',
      (SELECT count(DISTINCT thread_key)::bigint FROM verified_messages),
    'group_conversation_count', (
      SELECT count(DISTINCT lower(btrim(m.conversation)))::bigint
      FROM public.messages m
      WHERE m.chat_kind='group'
        AND nullif(btrim(m.conversation),'') IS NOT NULL
    ),
    'ambiguous_direct_labels',
      (SELECT count(*)::bigint FROM thread_verification WHERE sender_count>1),
    'unverified_direct_labels',
      (SELECT count(*)::bigint FROM thread_verification WHERE sender_count=0),
    'unclassified_message_count', (
      SELECT count(*)::bigint FROM public.messages m
      WHERE m.chat_kind IS DISTINCT FROM 'direct'
        AND m.chat_kind IS DISTINCT FROM 'group'
    ),
    'contacts', coalesce((
      SELECT jsonb_agg(jsonb_build_object(
        'identity_key',r.identity_key,
        'label',r.display_name,
        'thread_count',r.thread_count,
        'total',r.total,
        'sent',r.sent,
        'received',r.received,
        'first_at',r.first_at,
        'last_at',r.last_at,
        'last_sent_at',r.last_sent_at,
        'last_received_at',r.last_received_at
      ) ORDER BY r.last_at DESC NULLS LAST,r.identity_key)
      FROM ranked r
    ),'[]'::jsonb)
  ) INTO result;

  RETURN result;
END;
$$;

REVOKE ALL ON FUNCTION public.mm_direct_chat_overview(text,text,integer)
FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_direct_chat_overview(text,text,integer)
TO service_role;

-- Optional safe smoke test: returns totals only, never message text/names:
-- SELECT jsonb_build_object(
--   'direct',(public.mm_direct_chat_overview(NULL,'total',1)->>'direct_conversation_count')::bigint,
--   'group',(public.mm_direct_chat_overview(NULL,'total',1)->>'group_conversation_count')::bigint
-- );
