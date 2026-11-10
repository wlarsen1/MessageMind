-- MessageMind exact most-texted-contact ranking.
-- One-time Supabase SQL Editor migration. Metadata-only: never reads/returns bodies.
-- Group chats/unclassified chats/sent-only unverifiable labels are excluded.
-- Only server-side service_role is authorized to call the RPC.
-- A display label with >1 distinct received address is excluded to avoid
-- mixing unrelated people. Multiple verified labels for the SAME address
-- are combined. Counts reflect synchronized messages, not calls/in-person talk.

CREATE OR REPLACE FUNCTION public.mm_top_direct_contacts(
  p_direction text DEFAULT 'total',
  p_start timestamptz DEFAULT NULL,
  p_end timestamptz DEFAULT NULL,
  p_limit integer DEFAULT 10
)
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=public
AS $fn$
DECLARE
  response jsonb;
BEGIN
  IF p_direction IS NULL OR p_direction NOT IN ('total','sent','received') THEN
    RAISE EXCEPTION 'Invalid direction';
  END IF;
  IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 20 THEN
    RAISE EXCEPTION 'Invalid ranking limit';
  END IF;
  IF p_start IS NOT NULL AND p_end IS NOT NULL AND p_start>=p_end THEN
    RAISE EXCEPTION 'Invalid ranking date range';
  END IF;

  WITH base AS MATERIALIZED (
    SELECT
      lower(btrim(m.conversation)) AS thread_key,
      btrim(m.conversation) AS conversation_label,
      nullif(btrim(m.contact_name),'') AS saved_name,
      m.direction,m."timestamp",m.guid,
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
  thread_check AS (
    SELECT thread_key,
           count(DISTINCT address_key) AS sender_count,
           min(address_key) AS person_key
    FROM base
    GROUP BY thread_key
  ),
  eligible AS (
    SELECT b.*,t.person_key
    FROM base b
    JOIN thread_check t USING (thread_key)
    WHERE t.sender_count=1
      AND (p_start IS NULL OR b."timestamp">=p_start)
      AND (p_end IS NULL OR b."timestamp"<p_end)
  ),
  by_person AS (
    SELECT
      person_key,
      count(*)::bigint AS total,
      count(*) FILTER (WHERE direction='Sent')::bigint AS sent,
      count(*) FILTER (WHERE direction='Received')::bigint AS received,
      count(DISTINCT thread_key)::bigint AS thread_count,
      max("timestamp") AS last_at,
      -- Prefer a nonnumeric saved display name from the newest known message.
      COALESCE(
        (array_agg(saved_name ORDER BY "timestamp" DESC,guid DESC)
          FILTER (WHERE saved_name IS NOT NULL
                  AND saved_name !~ '^[+]?[0-9 ()+.-]+$'))[1],
        (array_agg(conversation_label ORDER BY "timestamp" DESC,guid DESC)
          FILTER (WHERE conversation_label !~ '^[+]?[0-9 ()+.-]+$'))[1],
        (array_agg(conversation_label ORDER BY "timestamp" DESC,guid DESC))[1]
      ) AS label
    FROM eligible
    GROUP BY person_key
  ),
  scored AS (
    SELECT *,
      CASE p_direction
        WHEN 'sent' THEN sent
        WHEN 'received' THEN received
        ELSE total
      END AS measure
    FROM by_person
  ),
  qualifying AS (
    SELECT * FROM scored WHERE measure>0
  ),
  sorted AS (
    SELECT * FROM qualifying
    ORDER BY measure DESC,total DESC,last_at DESC,person_key
    LIMIT p_limit
  )
  SELECT jsonb_build_object(
    'direction',p_direction,
    'total_qualifying_contacts',
      (SELECT count(*)::bigint FROM qualifying),
    'total_qualifying_messages',
      COALESCE((SELECT sum(measure) FROM qualifying),0)::bigint,
    'excluded_ambiguous_labels',
      (SELECT count(*)::bigint FROM thread_check WHERE sender_count>1),
    'excluded_unverified_labels',
      (SELECT count(*)::bigint FROM thread_check WHERE sender_count=0),
    'excluded_unclassified_messages',
      (SELECT count(*)::bigint FROM public.messages m
       WHERE m.chat_kind IS DISTINCT FROM 'direct'
         AND m.chat_kind IS DISTINCT FROM 'group'),
    'top_tie_count',
      (SELECT count(*)::bigint FROM qualifying
       WHERE measure=(SELECT max(measure) FROM qualifying)),
    'ranked_contacts',COALESCE((
      SELECT jsonb_agg(jsonb_build_object(
        'identity_key',person_key,
        'label',label,
        'total',total,'sent',sent,'received',received,
        'thread_count',thread_count,
        'matching_messages',measure,
        'last_at',last_at
      ) ORDER BY measure DESC,total DESC,last_at DESC,person_key)
      FROM sorted
    ),'[]'::jsonb)
  ) INTO response;

  RETURN response;
END;
$fn$;

REVOKE ALL ON FUNCTION public.mm_top_direct_contacts(
  text,timestamptz,timestamptz,integer
) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_top_direct_contacts(
  text,timestamptz,timestamptz,integer
) TO service_role;

-- Optional safe smoke test (shows aggregate totals only, no names/addresses):
-- SELECT jsonb_build_object(
--   'contacts', (public.mm_top_direct_contacts('total',NULL,NULL,5)
--     ->>'total_qualifying_contacts')::bigint,
--   'excluded_ambiguous',(public.mm_top_direct_contacts('total',NULL,NULL,5)
--     ->>'excluded_ambiguous_labels')::bigint
-- );
