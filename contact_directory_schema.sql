-- MessageMind contact directory for resolving aliases in ANY answer mode.
-- Run in Supabase SQL Editor once. Service role only, no message bodies.
-- Only Mac-verified one-to-one conversations are considered.
-- Never combine two different verified addresses merely because names match.
-- Conversation labels with multiple received senders, or no verifiable received sender, are excluded.
CREATE OR REPLACE FUNCTION public.mm_contact_directory()
RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=public
AS $function$
WITH base AS MATERIALIZED (
  SELECT m.conversation, m.contact_name, m.sender, m.direction,
         m."timestamp",
         lower(btrim(m.conversation)) AS thread_key,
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
             ELSE null
           END
         ELSE null END AS sender_key
  FROM public.messages m
  WHERE m.chat_kind='direct'
    AND m.direction IN ('Sent','Received')
    AND nullif(btrim(m.conversation),'') IS NOT NULL
),
threads AS (
  SELECT thread_key,
         count(DISTINCT sender_key) AS distinct_senders,
         min(sender_key) AS address_key,
         max("timestamp") AS last_at,
         array_remove(array_agg(DISTINCT
           CASE WHEN nullif(btrim(contact_name),'') IS NOT NULL
                THEN btrim(contact_name) END),null) AS names,
         array_remove(array_agg(DISTINCT
           CASE WHEN nullif(btrim(conversation),'') IS NOT NULL
                THEN btrim(conversation) END),null) AS labels
  FROM base
  GROUP BY thread_key
),
verified AS (
  SELECT coalesce(address_key,'thread:'||thread_key) AS identity_key,
         address_key, last_at, names, labels
  FROM threads
  WHERE distinct_senders=1
),
identities AS (
  SELECT identity_key,
         max(address_key) AS address_key,
         max(last_at) AS last_at,
         jsonb_agg(to_jsonb(names)) AS name_arrays,
         jsonb_agg(to_jsonb(labels)) AS label_arrays
  FROM verified
  GROUP BY identity_key
)
SELECT jsonb_build_object(
  'contacts', coalesce((
    SELECT jsonb_agg(
      jsonb_build_object(
        'key',identity_key,'address',address_key,
        'names',name_arrays,'labels',label_arrays,
        'latest',last_at
      ) ORDER BY last_at DESC, identity_key
    )
    FROM identities
  ),'[]'::jsonb),
  'identity_count',(SELECT count(*) FROM identities),
  'ambiguous_threads',(SELECT count(*) FROM threads WHERE distinct_senders>1)
);
$function$;

REVOKE ALL ON FUNCTION public.mm_contact_directory() FROM public,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_contact_directory() TO service_role;

-- Metadata-only check, no names or numbers displayed:
-- SELECT (public.mm_contact_directory()->>'identity_count')::integer;
