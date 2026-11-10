-- MessageMind exact position of named contacts in an earlier message ranking.
-- Install once in Supabase SQL Editor AFTER top_contacts_schema.sql.
-- Private service-role-only metadata RPC. No message text or embeddings.
-- Uses the SAME direct-chat verification, grouping, direction, and period
-- rules as mm_top_direct_contacts so ranks match the original chart.
-- A tied score receives the same competition rank (e.g. 1, 2, 2, 4).
CREATE OR REPLACE FUNCTION public.mm_rank_direct_contacts(
    p_identity_keys text[],
    p_direction text DEFAULT 'total',
    p_start timestamptz DEFAULT NULL,
    p_end timestamptz DEFAULT NULL
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = public
AS $fn$
DECLARE
    response jsonb;
BEGIN
    IF p_identity_keys IS NULL
       OR coalesce(array_length(p_identity_keys,1),0) NOT BETWEEN 1 AND 3
       OR EXISTS (
           SELECT 1 FROM unnest(p_identity_keys) AS x(identity_key)
           WHERE x.identity_key IS NULL
              OR length(x.identity_key)>250
              OR x.identity_key !~ 
                 '^(phone:[0-9]{10,15}|email:[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+)$'
       )
    THEN
        RAISE EXCEPTION 'Expected 1-3 verified contact identities';
    END IF;
    IF p_direction IS NULL OR p_direction NOT IN ('total','sent','received') THEN
        RAISE EXCEPTION 'Invalid message direction';
    END IF;
    IF p_start IS NOT NULL AND p_end IS NOT NULL AND p_start >= p_end THEN
        RAISE EXCEPTION 'Invalid date range';
    END IF;
    WITH base AS MATERIALIZED (
        SELECT
            lower(btrim(m.conversation)) AS thread_key,
            btrim(m.conversation) AS conversation_label,
            nullif(btrim(m.contact_name),'') AS saved_name,
            m.direction, m."timestamp", m.guid,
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
                ELSE NULL
            END AS address_key
        FROM public.messages m
        WHERE m.chat_kind='direct'
          AND m.direction IN ('Sent','Received')
          AND nullif(btrim(m.conversation),'') IS NOT NULL
    ),
    thread_check AS (
        SELECT thread_key,
               count(DISTINCT address_key) AS sender_count,
               min(address_key) AS person_key
        FROM base GROUP BY thread_key
    ),
    eligible AS (
        SELECT b.*, t.person_key
        FROM base b JOIN thread_check t USING (thread_key)
        WHERE t.sender_count=1
          AND (p_start IS NULL OR b."timestamp" >= p_start)
          AND (p_end IS NULL OR b."timestamp" < p_end)
    ),
    by_person AS (
        SELECT person_key,
               count(*)::bigint AS total,
               count(*) FILTER (WHERE direction='Sent')::bigint AS sent,
               count(*) FILTER (WHERE direction='Received')::bigint AS received,
               max("timestamp") AS last_at,
               coalesce(
                   (array_agg(saved_name ORDER BY "timestamp" DESC,guid DESC)
                      FILTER (WHERE saved_name IS NOT NULL
                              AND saved_name !~ '^[+]?[0-9 ()+.-]+$'))[1],
                   (array_agg(conversation_label ORDER BY "timestamp" DESC,guid DESC)
                      FILTER (WHERE conversation_label !~ '^[+]?[0-9 ()+.-]+$'))[1],
                   (array_agg(conversation_label ORDER BY "timestamp" DESC,guid DESC))[1]
               ) AS label
        FROM eligible GROUP BY person_key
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
    ranked AS (
        SELECT *,
               rank() OVER (ORDER BY measure DESC) AS rank_position,
               count(*) OVER (PARTITION BY measure) AS tie_count
        FROM qualifying
    )
    SELECT jsonb_build_object(
        'direction', p_direction,
        'total_qualifying_contacts', (SELECT count(*)::bigint FROM qualifying),
        'matches', coalesce((
            SELECT jsonb_agg(jsonb_build_object(
                'identity_key', r.person_key,
                'label', r.label,
                'rank', r.rank_position,
                'tie_count', r.tie_count,
                'matching_messages',r.measure,
                'total',r.total,'sent',r.sent,'received',r.received,
                'last_at',r.last_at
            ) ORDER BY r.rank_position, r.person_key)
            FROM ranked r
            WHERE r.person_key=ANY(p_identity_keys)
        ),'[]'::jsonb)
    ) INTO response;
    RETURN response;
END;
$fn$;

REVOKE ALL ON FUNCTION public.mm_rank_direct_contacts(text[],text,timestamptz,timestamptz)
    FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_rank_direct_contacts(text[],text,timestamptz,timestamptz)
    TO service_role;

-- Safe diagnostic, does not display any names or numbers:
-- SELECT (public.mm_rank_direct_contacts(ARRAY['phone:10000000000'],'total')
--         ->>'total_qualifying_contacts')::bigint;
