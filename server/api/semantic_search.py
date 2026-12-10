"""Opt-in semantic search. No message text sent to OpenAI unless owner indexes it."""
import math
import os
import hmac
from flask import jsonify, request

EMBED_MODEL = "text-embedding-3-small"
DIMENSIONS = 512

def vec_literal(values):
    if not isinstance(values, list) or len(values) != DIMENSIONS:
        raise ValueError("Unexpected embedding dimensions")
    if not all(isinstance(v, (int,float)) and math.isfinite(v) for v in values):
        raise ValueError("Invalid embedding")
    return "[" + ",".join(format(v, ".9g") for v in values) + "]"

def safe_error(stage, error):
    """Return useful details without revealing credentials, responses, or message text."""
    import re
    from flask import current_app
    match = re.search(r"Upstream request failed: (\d{3})", str(error))
    code = int(match.group(1)) if match else None
    # Only forward a standard SQLSTATE or PostgREST machine code.
    # Never forward the database's raw message/detail/hint fields.
    safe_match = re.search(r"\[code:([A-Z0-9]{5}|PGRST[A-Z0-9]{3,6})\]", str(error))
    upstream_code = safe_match.group(1) if safe_match else None
    if stage == "openai":
        if code == 401:
            advice = "OpenAI rejected the API key. Check OPENAI_API_KEY in Render."
        elif code == 403:
            advice = "OpenAI denied permission. Set Embeddings to Request on your API key."
        elif code == 429:
            advice = "OpenAI rate limit or insufficient quota. Check API billing, credits, and limits."
        elif code in (400, 404, 422):
            advice = "OpenAI rejected the embedding request. Check model access and API key settings."
        else:
            advice = "OpenAI embedding request failed. Check Render logs and API status."
    elif stage == "supabase_person_mentions":
        advice = ("Literal person-mention search failed. Run "
                  "person_mention_schema.sql in Supabase and deploy "
                  "MessageMind. No fallback to searching conversation "
                  "labels was attempted.")
    elif stage == "supabase_direct_discussion":
        advice = ("Verified one-to-one discussion search failed. Run "
                  "direct_discussion_schema.sql in Supabase and deploy the "
                  "latest MessageMind version. This query never falls back "
                  "to searching third-party conversations by name.")
    elif stage == "supabase_rank_followup":
        advice = ("The full-ranking position lookup failed in Supabase. "
                  "Run rank_followup_schema.sql in Supabase SQL Editor, "
                  "then deploy the latest MessageMind version. "
                  "This lookup does not require AI search.")
    elif stage == "supabase_top_contacts":
        advice = ("Exact most-texted ranking failed inside Supabase. "
                  "Run top_contacts_schema.sql in the Supabase SQL Editor "
                  "and deploy the latest MessageMind version. "
                  "This ranking does not need embeddings or OpenAI.")
    elif stage == "supabase_chat_overview":
        advice = ("Exact personal-chat lookup failed in Supabase. "
                  "Run direct_chat_overview_schema.sql in the Supabase SQL Editor "
                  "and deploy the latest MessageMind version. "
                  "This lookup does not need OpenAI or embeddings.")
    elif stage == "supabase_word_mentions":
        advice = "The exact conversation-mention lookup failed. Run word_mentions_schema.sql in Supabase, then check Render and Supabase service logs. No new message indexing is required."
    elif stage == "supabase_contact_directory":
        advice = "Contact resolution needs the new database migration. Run contact_directory_schema.sql in the Supabase SQL Editor and deploy the latest Render commit."
    elif stage == "supabase_activity":
        advice = "Exact dated activity query failed. Check Supabase messages table permissions and Render logs; this feature does not need AI indexing."
    elif stage == "supabase_latest":
        advice = "Newest-message lookup failed. For a named recipient, run latest_direct_message_schema.sql in Supabase and verify chat-kind backfill; for an overall lookup, check the messages table and Render logs."
    elif stage == "supabase_chronological":
        advice = "Chronological message lookup is unavailable. Run chronological_lookup_schema.sql in Supabase SQL Editor, then verify the database function works."
    elif stage == "supabase_direct":
        advice = "One-to-one message lookup is unavailable. Run direct_message_lookup_schema.sql in Supabase SQL Editor, then verify the function works."
    elif stage == "supabase_dated_search":
        advice = "Date-aware message retrieval is not ready. Run date_aware_schema.sql in Supabase SQL Editor, then verify the function works."
    elif stage == "supabase_answer_search":
        advice = "AI answer search failed inside Supabase. The SQL can install successfully but fail when called. Run the safe mm_answer_search diagnostic query in Supabase."
    else:
        advice = "Supabase request failed. Confirm database migrations and service key permissions are correct."
    # Log only stage and HTTP status, never exception content (which could contain data).
    current_app.logger.warning("semantic stage=%s upstream_http=%s upstream_code=%s",
                               stage, code or "unknown", upstream_code or "unknown")
    return jsonify(error=advice, stage=stage, upstream_status=code,
                   upstream_code=upstream_code), 503

def register_semantic(app, allowed, rest, request_json):
    def configured():
        return bool(os.getenv("OPENAI_API_KEY", ""))

    def embedding_request(items):
        key = os.getenv("OPENAI_API_KEY", "")
        if not key:
            raise ValueError("OpenAI API key is not configured")
        answer = request_json(
            "https://api.openai.com/v1/embeddings", "POST",
            {"model": EMBED_MODEL, "dimensions": DIMENSIONS,
             "input": items, "encoding_format": "float"},
            {"Content-Type": "application/json", "Authorization": "Bearer " + key}
        )
        vectors = sorted(answer["data"], key=lambda x: x["index"])
        if len(vectors) != len(items):
            raise ValueError("Embedding count mismatch")
        return [vec_literal(v["embedding"]) for v in vectors], answer.get("usage", {}).get("total_tokens", 0)

    @app.get("/api/semantic/status")
    def semantic_status():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        try:
            data = rest("rpc/mm_semantic_status", "POST", {})
            return jsonify(configured=configured(), indexed=data["indexed"],
                           total_messages=data["total_messages"],
                           indexing_cap=max(0,min(100000,int(os.getenv("MESSAGEMIND_SEMANTIC_MAX_INDEXED","100")))),
                           background_enabled=os.getenv("MESSAGEMIND_BACKGROUND_INDEX_ENABLED", "").lower() == "true")
        except (ValueError, TypeError, KeyError):
            return jsonify(error="Semantic database migration not yet installed"), 503

    def background_enabled():
        return os.getenv("MESSAGEMIND_BACKGROUND_INDEX_ENABLED", "").lower() == "true"

    def index_batch(count, is_background=False):
        """Each call processes at most 50 unindexed messages; database is the resume ledger."""
        if not configured():
            return jsonify(error="OpenAI API key is not configured"), 503
        try:
            cap = max(0, min(100000, int(os.getenv("MESSAGEMIND_SEMANTIC_MAX_INDEXED", "100"))))
        except ValueError:
            return jsonify(error="Invalid MESSAGEMIND_SEMANTIC_MAX_INDEXED setting in Render"), 503
        try:
            stats = rest("rpc/mm_semantic_status", "POST", {})
            remaining_cap = cap - int(stats["indexed"])
            if remaining_cap <= 0:
                if is_background:
                    return jsonify(indexed_now=0, complete=True, reason="cap_reached"), 200
                return jsonify(error="Indexing safety cap reached. Raise it only after reviewing costs and privacy."), 409
            records = rest("rpc/mm_next_unindexed", "POST",
                           {"p_limit": min(count, remaining_cap)}) or []
        except (ValueError, TypeError, KeyError) as e:
            return safe_error("supabase_fetch", e)
        if not records:
            return jsonify(indexed_now=0, complete=True, reason="no_unindexed_messages"), 200
        try:
            texts = [r["body"][:4000] for r in records]
            vectors, tokens = embedding_request(texts)
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return safe_error("openai", e)
        try:
            rows = [{"guid": r["guid"], "embedding": vec}
                    for r, vec in zip(records, vectors)]
            rest("message_embeddings?on_conflict=guid", "POST", rows,
                 {"Prefer": "resolution=merge-duplicates,return=minimal"})
        except (ValueError, KeyError, TypeError) as e:
            return safe_error("supabase_store", e)
        return jsonify(indexed_now=len(rows), tokens_used=tokens, complete=False), 200

    @app.post("/api/semantic/index")
    def semantic_index():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        if background_enabled():
            return jsonify(error="Background indexing is enabled. Pause it before running browser indexing."), 409
        d = request.get_json(silent=True)
        if not isinstance(d, dict) or d.get("consent") is not True:
            return jsonify(error="Explicit consent is required before sending messages to OpenAI"), 400
        count = d.get("limit", 10)
        if type(count) is not int or not 1 <= count <= 50:
            return jsonify(error="Limit must be 1 to 50"), 400
        return index_batch(count)

    @app.post("/api/semantic/background-step")
    def background_index_step():
        # This endpoint cannot read/search messages, only index the next bounded batch.
        key = os.getenv("MESSAGEMIND_BACKGROUND_INDEX_KEY", "")
        supplied = request.headers.get("X-Background-Index-Key", "")
        if not background_enabled() or len(key) < 40:
            return jsonify(error="Background indexing is disabled"), 403
        if not hmac.compare_digest(key, supplied):
            return jsonify(error="Unauthorized"), 401
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or data.get("acknowledge_cloud_processing") is not True:
            return jsonify(error="Explicit processing acknowledgement required"), 400
        return index_batch(50, is_background=True)

    @app.post("/api/semantic/search")
    def semantic_search():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        d = request.get_json(silent=True)
        if not isinstance(d, dict) or d.get("consent") is not True:
            return jsonify(error="Confirm that you agree to send your question to OpenAI"), 400
        q = str(d.get("question","")).strip()
        if not 2 <= len(q) <= 400:
            return jsonify(error="Question must be 2 to 400 characters"), 400
        if not configured():
            return jsonify(error="OpenAI API key is not configured"), 503
        try:
            stats = rest("rpc/mm_semantic_status", "POST", {})
            if int(stats["indexed"]) == 0:
                return jsonify(error="No messages indexed yet. Index 10 messages first, then try a relevant question."), 409
        except (ValueError, KeyError, TypeError) as e:
            return safe_error("supabase_status", e)
        try:
            vectors, tokens = embedding_request([q])
        except (ValueError, KeyError, TypeError, IndexError) as e:
            return safe_error("openai", e)
        try:
            rows = rest("rpc/mm_semantic_search", "POST",
                        {"query_embedding": vectors[0], "match_count": 15}) or []
        except (ValueError, KeyError, TypeError) as e:
            return safe_error("supabase_search", e)
        return jsonify(matches=rows, method="semantic_embedding",
                       indexed_only=True, query_tokens=tokens,
                       notice="Results are only from messages explicitly indexed so far.")

    from server.ai.ai_answers import register_answer
    from server.ai.message_agent import answer_with_tools
    register_answer(app, allowed, rest, request_json, embedding_request, safe_error,
                    tool_answer=answer_with_tools)
