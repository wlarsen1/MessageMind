"""Opt-in semantic search. No message text sent to OpenAI unless owner indexes it."""
import math
import os
from flask import jsonify, request

EMBED_MODEL = "text-embedding-3-small"
DIMENSIONS = 512

def vec_literal(values):
    if not isinstance(values, list) or len(values) != DIMENSIONS:
        raise ValueError("Unexpected embedding dimensions")
    if not all(isinstance(v, (int,float)) and math.isfinite(v) for v in values):
        raise ValueError("Invalid embedding")
    return "[" + ",".join(format(v, ".9g") for v in values) + "]"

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
                           total_messages=data["total_messages"])
        except (ValueError, TypeError, KeyError):
            return jsonify(error="Semantic database migration not yet installed"), 503

    @app.post("/api/semantic/index")
    def semantic_index():
        if not allowed():
            return jsonify(error="Unauthorized"), 401
        d = request.get_json(silent=True)
        if not isinstance(d, dict) or d.get("consent") is not True:
            return jsonify(error="Explicit consent is required before sending messages to OpenAI"), 400
        if not configured():
            return jsonify(error="OpenAI API key is not configured"), 503
        count = d.get("limit", 10)
        if type(count) is not int or not 1 <= count <= 10:
            return jsonify(error="Limit must be 1 to 10"), 400
        try:
            # Default pilot ceiling: 100 records; can be raised explicitly later.
            cap = max(0, min(100000, int(os.getenv("MESSAGEMIND_SEMANTIC_MAX_INDEXED", "100"))))
            stats = rest("rpc/mm_semantic_status", "POST", {})
            remaining_cap = cap - int(stats["indexed"])
            if remaining_cap <= 0:
                return jsonify(error="Pilot indexing cap reached. Review privacy and costs before increasing it."), 429
            count = min(count, remaining_cap)
            records = rest("rpc/mm_next_unindexed", "POST", {"p_limit": count}) or []
            if not records:
                return jsonify(indexed_now=0, tokens_used=0, complete=True)
            # Only send textual content, not phone numbers/contact names, to provider.
            texts = [r["body"][:4000] for r in records]
            vectors, tokens = embedding_request(texts)
            rows = [{"guid": r["guid"], "embedding": vec}
                    for r, vec in zip(records, vectors)]
            rest("message_embeddings?on_conflict=guid", "POST", rows,
                 {"Prefer":"resolution=merge-duplicates,return=minimal"})
            return jsonify(indexed_now=len(rows), tokens_used=tokens, complete=False)
        except (ValueError, KeyError, TypeError, IndexError):
            return jsonify(error="Indexing failed. Check Supabase migration and API billing in server settings."), 503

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
            vectors, tokens = embedding_request([q])
            rows = rest("rpc/mm_semantic_search", "POST",
                        {"query_embedding": vectors[0], "match_count": 15}) or []
            return jsonify(matches=rows, method="semantic_embedding",
                           indexed_only=True, query_tokens=tokens,
                           notice="Results are only from messages explicitly indexed so far.")
        except (ValueError, KeyError, TypeError, IndexError):
            return jsonify(error="Semantic search unavailable; check configuration and migrations"), 503
