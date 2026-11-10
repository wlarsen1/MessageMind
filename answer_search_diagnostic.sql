-- MessageMind private, read-only AI retrieval diagnostic v2.
-- Run all of this file in Supabase SQL Editor.
-- No conversation bodies, names, numbers, GUIDs, vectors or credentials
-- are returned. The result includes only per-case status, row count,
-- SQLSTATE and a general error category. Does NOT alter search functions,
-- embeddings, messages, contacts or sync checkpoints.
--
-- SQL Editor runs with its own database role; a passing test here does
-- NOT verify Render's service-role/PostgREST access or schema cache.
-- Cases:
--   1) mm_answer_search baseline (one row)
--   2) mm_answer_search with app match_count=6, no contact
--   3) mm_answer_search with app match_count=6, real stored contact
--   4) mm_answer_search_dated with 30-day window and match_count=6
--   5) mm_hybrid_answer_search app-shaped args, 24 candidates, no contact
--   6) mm_hybrid_answer_search app-shaped args, contact filter
-- A nonempty contact is selected locally from a *previously indexed*
-- message. Its name is never printed. Without such a name, cases 3 and 6
-- are skipped (rather than pretending an unmatched string tests filtering).
-- Hybrid uses a harmless synthetic question instead of your actual text.

CREATE OR REPLACE FUNCTION public.mm_answer_search_healthcheck()
RETURNS jsonb
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path = public, extensions, pg_catalog
AS $function$
DECLARE
  test_embedding extensions.vector(512);
  test_contact text;
  indexed_count bigint;
  test_cases jsonb := '[]'::jsonb;
  case_key text;
  found_count bigint;
  code text;
  details text;
  case_status text;
  case_category text;
  filter_available boolean;
  legacy_exists boolean;
  dated_exists boolean;
  hybrid_exists boolean;
BEGIN
  SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.proname = 'mm_answer_search'
      AND pg_catalog.pg_get_function_identity_arguments(p.oid)
        LIKE 'query_embedding extensions.vector(512)%'
  ) INTO legacy_exists;

  SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND p.proname = 'mm_answer_search_dated'
  ) INTO dated_exists;
  SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND p.proname = 'mm_hybrid_answer_search'
  ) INTO hybrid_exists;

  SELECT count(*) INTO indexed_count FROM public.message_embeddings;

  -- Use an embedding known to have been stored with the same 512 dimensions.
  SELECT e.embedding, nullif(btrim(m.contact_name),'')
  INTO test_embedding, test_contact
  FROM public.message_embeddings e
  JOIN public.messages m ON m.guid = e.guid
  WHERE nullif(btrim(m.contact_name),'') IS NOT NULL
  LIMIT 1;

  IF test_embedding IS NULL THEN
    SELECT e.embedding INTO test_embedding
    FROM public.message_embeddings e LIMIT 1;
  END IF;

  filter_available := test_contact IS NOT NULL;

  IF test_embedding IS NULL THEN
    RETURN jsonb_build_object(
      'diagnostic_version',2,
      'test_status','no_embeddings',
      'indexed_messages',indexed_count,
      'legacy_exists',legacy_exists,'dated_exists',dated_exists,
      'hybrid_exists',hybrid_exists,'cases','[]'::jsonb
    );
  END IF;

  FOR case_key IN
    SELECT unnest(ARRAY[
      'legacy_1_unfiltered',
      'legacy_6_unfiltered',
      'legacy_6_filtered',
      'dated_6_unfiltered',
      'hybrid_24_unfiltered',
      'hybrid_24_filtered'
    ])
  LOOP
    found_count := NULL;
    code := NULL;
    case_status := 'passed';
    case_category := NULL;

    IF case_key IN ('legacy_1_unfiltered','legacy_6_unfiltered',
                    'legacy_6_filtered') AND NOT legacy_exists
       OR case_key = 'dated_6_unfiltered' AND NOT dated_exists
       OR case_key IN ('hybrid_24_unfiltered','hybrid_24_filtered')
          AND NOT hybrid_exists
    THEN
      case_status := 'missing_function';
    ELSIF case_key IN ('legacy_6_filtered','hybrid_24_filtered')
           AND NOT filter_available
    THEN
      case_status := 'skipped_no_saved_contact';
    ELSE
      BEGIN
        IF case_key='legacy_1_unfiltered' THEN
          SELECT count(*) INTO found_count FROM (
            SELECT 1 FROM public.mm_answer_search(test_embedding,1,NULL)
            LIMIT 1
          ) q;
        ELSIF case_key='legacy_6_unfiltered' THEN
          SELECT count(*) INTO found_count FROM
            public.mm_answer_search(test_embedding,6,NULL);
        ELSIF case_key='legacy_6_filtered' THEN
          SELECT count(*) INTO found_count FROM
            public.mm_answer_search(test_embedding,6,test_contact);
        ELSIF case_key='dated_6_unfiltered' THEN
          SELECT count(*) INTO found_count FROM
            public.mm_answer_search_dated(
              test_embedding,6,NULL,now()-interval '30 days',now());
        ELSIF case_key='hybrid_24_unfiltered' THEN
          SELECT count(*) INTO found_count FROM
            public.mm_hybrid_answer_search(
              test_embedding,'dinner plans',24,NULL,NULL,NULL);
        ELSIF case_key='hybrid_24_filtered' THEN
          SELECT count(*) INTO found_count FROM
            public.mm_hybrid_answer_search(
              test_embedding,'dinner plans',24,test_contact,NULL,NULL);
        END IF;
      EXCEPTION
        WHEN OTHERS THEN
          code := SQLSTATE;
          case_status := 'failed';
          case_category := CASE
            WHEN code LIKE '42%' THEN 'schema_or_permission'
            WHEN code LIKE '22%' THEN 'invalid_data_or_type'
            WHEN code LIKE '53%' THEN 'resource_limit'
            WHEN code LIKE '57%' THEN 'timeout_or_admin_cancellation'
            WHEN code LIKE '08%' THEN 'connection_problem'
            ELSE 'database_execution'
          END;
      END;
    END IF;

    test_cases := test_cases || jsonb_build_array(
      jsonb_strip_nulls(jsonb_build_object(
        'case',case_key,
        'status',case_status,
        'rows',found_count,
        'sqlstate',code,
        'error_class',case_category
      ))
    );
  END LOOP;

  RETURN jsonb_build_object(
    'diagnostic_version',2,
    'indexed_messages',indexed_count,
    'function_exists',legacy_exists,
    'dated_exists',dated_exists,
    'hybrid_exists',hybrid_exists,
    'contact_filter_tested',filter_available,
    'test_status',CASE WHEN EXISTS(
      SELECT 1 FROM jsonb_array_elements(test_cases) x
      WHERE x->>'status' = 'failed'
    ) THEN 'failed' ELSE 'completed' END,
    'cases',test_cases,
    'editor_role_note','Passing SQL Editor tests do not verify Render/PostgREST permissions'
  );
END;
$function$;

REVOKE ALL ON FUNCTION public.mm_answer_search_healthcheck()
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_answer_search_healthcheck()
  TO service_role;

SELECT public.mm_answer_search_healthcheck() AS safe_diagnostic;
