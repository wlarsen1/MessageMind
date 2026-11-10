-- MessageMind subject-in-BODY retrieval.
-- Run once in Supabase SQL Editor after hybrid_search_schema.sql.
-- Unlike contact_name / conversation label filters, this SQL returns
-- messages explicitly mentioning a name in their BODY, across any chat.
-- It never equates a matching thread label with a mention of its owner.
-- A literal "Trey" may refer to several people; the model must not claim
-- a verified identity without additional context.
--
-- A separate simple-language GIN index handles proper names and nicknames
-- without English stemming. Existing messages / embeddings are not changed.
CREATE INDEX IF NOT EXISTS mm_message_body_person_mentions_idx
ON public.messages USING gin (to_tsvector('simple',coalesce(body,'')));

CREATE OR REPLACE FUNCTION public.mm_person_mention_search(
    p_mention text,
    p_embedding extensions.vector(512),
    p_search_text text DEFAULT '',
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
    mention_scope text,
    similarity double precision,
    hybrid_score double precision,
    semantic_rank integer,
    keyword_rank integer
)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, extensions
AS $fn$
WITH params AS (
    SELECT plainto_tsquery('simple', left(btrim(coalesce(p_mention,'')),80)) AS name_query,
           websearch_to_tsquery('english',left(coalesce(p_search_text,''),120)) AS topic_query
),
mention_matches AS MATERIALIZED (
    SELECT m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
           m.conversation,m.body
    FROM public.messages m CROSS JOIN params p
    WHERE p.name_query <> ''::tsquery
      AND length(btrim(coalesce(p_mention,''))) BETWEEN 2 AND 80
      AND to_tsvector('simple',coalesce(m.body,'')) @@ p.name_query
      AND (p_sent_after IS NULL OR m."timestamp">=p_sent_after)
      AND (p_sent_before IS NULL OR m."timestamp"<p_sent_before)
),
semantic_top AS MATERIALIZED (
    SELECT m.guid, (e.embedding <=> p_embedding)::double precision AS distance
    FROM mention_matches m
    JOIN public.message_embeddings e ON e.guid=m.guid
    ORDER BY e.embedding <=> p_embedding, m.guid
    LIMIT 60
),
semantic_ranked AS (
    SELECT guid,row_number() OVER (ORDER BY distance,guid)::integer AS srank,
           (1.0-distance)::double precision AS sim
    FROM semantic_top
),
lexical_top AS MATERIALIZED (
    SELECT m.guid,
           ts_rank_cd(to_tsvector('english',coalesce(m.body,'')),p.topic_query)
             AS text_rank
    FROM mention_matches m CROSS JOIN params p
    WHERE p.topic_query <> ''::tsquery
      AND to_tsvector('english',coalesce(m.body,'')) @@ p.topic_query
    ORDER BY text_rank DESC, m."timestamp" DESC, m.guid
    LIMIT 60
),
lexical_ranked AS (
    SELECT guid,row_number() OVER (ORDER BY text_rank DESC,guid)::integer AS lrank
    FROM lexical_top
),
fused AS (
    SELECT coalesce(s.guid,l.guid) AS guid,s.srank,l.lrank,s.sim,
           ((CASE WHEN s.srank IS NOT NULL THEN 1.0/(40+s.srank) ELSE 0 END)+
            (CASE WHEN l.lrank IS NOT NULL THEN 1.15/(40+l.lrank) ELSE 0 END)
           )::double precision AS rrf
    FROM semantic_ranked s FULL OUTER JOIN lexical_ranked l ON l.guid=s.guid
)
SELECT m.guid,m."timestamp",m.direction,m.sender,m.contact_name,
       m.conversation,m.body,'body_mention'::text AS mention_scope,
       f.sim AS similarity,f.rrf AS hybrid_score,
       f.srank AS semantic_rank,f.lrank AS keyword_rank
FROM fused f JOIN mention_matches m USING (guid)
ORDER BY f.rrf DESC,m."timestamp" DESC,m.guid
LIMIT least(greatest(coalesce(p_match_count,24),1),24)
$fn$;

REVOKE ALL ON FUNCTION public.mm_person_mention_search(
    text,extensions.vector(512),text,integer,timestamptz,timestamptz
) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_person_mention_search(
    text,extensions.vector(512),text,integer,timestamptz,timestamptz
) TO service_role;
