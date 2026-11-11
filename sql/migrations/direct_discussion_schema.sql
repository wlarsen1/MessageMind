-- MessageMind strict direct-conversation topic search.
-- Run once in Supabase SQL Editor, then deploy Render.
-- No application question can search other people's messages via name mentions.
-- A verified identity is derived from the RECEIVED sender address in each
-- direct label. Sent messages are included only when that label has exactly
-- one verified sender; ambiguous or sent-only unverified labels are excluded.
--
-- Embedding and lexical evidence are limited to eligible one-to-one threads
-- BEFORE scoring. No group messages can appear in results.

CREATE OR REPLACE FUNCTION public.mm_direct_discussion_search(
    p_identity text,
    p_embedding extensions.vector(512),
    p_search_text text,
    p_match_count integer DEFAULT 24,
    p_sent_after timestamptz DEFAULT NULL,
    p_sent_before timestamptz DEFAULT NULL
)
RETURNS TABLE (
    guid text,
    "timestamp" timestamptz,
    direction text,
    sender text,
    contact_name text,
    conversation text,
    body text,
    chat_kind text,
    verified_identity text,
    similarity double precision,
    hybrid_score double precision,
    semantic_rank integer,
    keyword_rank integer
)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, extensions
AS $func$
WITH labels AS MATERIALIZED (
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
allowed AS MATERIALIZED (
    SELECT m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
           m.conversation,m.body,m.chat_kind,l.identity_key
    FROM public.messages m
    JOIN labels l ON lower(btrim(m.conversation))=l.label_key
    WHERE m.chat_kind='direct'
      AND m.direction IN ('Sent','Received')
      AND l.sender_count=1
      AND l.identity_key=p_identity
      AND (p_sent_after IS NULL OR m."timestamp">=p_sent_after)
      AND (p_sent_before IS NULL OR m."timestamp"<p_sent_before)
),
semantic_top AS MATERIALIZED (
    SELECT a.guid,(e.embedding <=> p_embedding)::double precision AS distance
    FROM allowed a
    JOIN public.message_embeddings e ON e.guid=a.guid
    ORDER BY e.embedding <=> p_embedding,a.guid
    LIMIT 60
),
semantic_ranked AS (
    SELECT guid,
           row_number() OVER (ORDER BY distance,guid)::integer AS srank,
           (1.0-distance)::double precision AS sim
    FROM semantic_top
),
params AS (
    SELECT websearch_to_tsquery('english',left(coalesce(p_search_text,''),300)) AS tsq
),
lexical_top AS MATERIALIZED (
    SELECT a.guid,
           ts_rank_cd(to_tsvector('english',coalesce(a.body,'')),p.tsq) AS text_rank
    FROM allowed a CROSS JOIN params p
    WHERE p.tsq<>''::tsquery
      AND to_tsvector('english',coalesce(a.body,'')) @@ p.tsq
    ORDER BY text_rank DESC,a."timestamp" DESC,a.guid
    LIMIT 60
),
lexical_ranked AS (
    SELECT guid,row_number() OVER (ORDER BY text_rank DESC,guid)::integer AS lrank
    FROM lexical_top
),
fused AS (
    SELECT coalesce(s.guid,l.guid) AS guid,
           s.srank,l.lrank,s.sim,
           ((CASE WHEN s.srank IS NOT NULL THEN 1.0/(40+s.srank) ELSE 0 END)+
            (CASE WHEN l.lrank IS NOT NULL THEN 1.15/(40+l.lrank) ELSE 0 END)
           )::double precision AS rrf
    FROM semantic_ranked s FULL OUTER JOIN lexical_ranked l ON l.guid=s.guid
)
SELECT a.guid,a."timestamp",a.direction,a.sender,a.contact_name,
       a.conversation,a.body,a.chat_kind,
       a.identity_key AS verified_identity,
       f.sim AS similarity,f.rrf AS hybrid_score,
       f.srank AS semantic_rank,f.lrank AS keyword_rank
FROM fused f JOIN allowed a USING (guid)
WHERE p_identity ~ '^(phone:[0-9]{10,15}|email:[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+)$'
ORDER BY f.rrf DESC,a."timestamp" DESC,a.guid
LIMIT least(greatest(coalesce(p_match_count,24),1),24)
$func$;

REVOKE ALL ON FUNCTION public.mm_direct_discussion_search(
  text,extensions.vector(512),text,integer,timestamptz,timestamptz
) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_direct_discussion_search(
  text,extensions.vector(512),text,integer,timestamptz,timestamptz
) TO service_role;
