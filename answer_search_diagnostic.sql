-- Safe diagnostic for MessageMind's older semantic mm_answer_search HTTP 500.
-- Read-only; returns ONLY statuses, counts, SQLSTATE (no message text,
-- names, GUIDs, embeddings, contact details or API credentials).
-- Does not drop/replace the existing answer-search RPC.
--
-- Run this whole file in Supabase SQL Editor. The last SELECT displays
-- a single JSON value to share for troubleshooting.

CREATE OR REPLACE FUNCTION public.mm_answer_search_healthcheck()
RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=public,extensions
AS $function$
DECLARE
  vector_value extensions.vector(512);
  ecount bigint;
  function_found boolean;
  result jsonb;
  sql_error text;
BEGIN
  SELECT EXISTS(
    SELECT 1 FROM pg_catalog.pg_proc p
    JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='public' AND p.proname='mm_answer_search'
      AND p.pronargs=3
  ) INTO function_found;

  IF NOT function_found THEN
    RETURN jsonb_build_object(
      'function_exists',false,'test_status','not_installed',
      'suggestion','Run ai_answer_schema.sql in Supabase SQL Editor'
    );
  END IF;

  SELECT count(*) INTO ecount FROM public.message_embeddings;
  IF ecount=0 THEN
    RETURN jsonb_build_object(
      'function_exists',true,'indexed_messages',0,
      'test_status','no_embeddings',
      'suggestion','Index a limited number of messages first'
    );
  END IF;

  SELECT e.embedding INTO vector_value
  FROM public.message_embeddings e LIMIT 1;

  BEGIN
    -- ONLY invoke the existing function with a known valid embedding.
    -- The one returned row (if any) is discarded immediately.
    PERFORM 1 FROM public.mm_answer_search(vector_value,1,NULL) LIMIT 1;
    RETURN jsonb_build_object(
      'function_exists',true,'indexed_messages',ecount,
      'test_status','passed','contact_filter',false
    );
  EXCEPTION
    WHEN query_canceled THEN
      RETURN jsonb_build_object(
        'function_exists',true,'indexed_messages',ecount,
        'test_status','failed','sqlstate',SQLSTATE,
        'error_class','query_canceled_or_timeout'
      );
    WHEN OTHERS THEN
      sql_error=SQLSTATE;
      RETURN jsonb_build_object(
        'function_exists',true,'indexed_messages',ecount,
        'test_status','failed','sqlstate',sql_error,
        'error_class',CASE
          WHEN sql_error LIKE '42%' THEN 'schema_or_permission'
          WHEN sql_error LIKE '22%' THEN 'invalid_data'
          WHEN sql_error LIKE '53%' THEN 'resource_limit'
          WHEN sql_error LIKE '57%' THEN 'server_or_timeout'
          ELSE 'database_execution'
        END
      );
  END;
END;
$function$;

REVOKE ALL ON FUNCTION public.mm_answer_search_healthcheck()
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.mm_answer_search_healthcheck()
  TO service_role;

SELECT public.mm_answer_search_healthcheck() AS safe_diagnostic;
