"""Rank and diversify hybrid search candidates before AI answer generation.

The SQL RPC fuses semantic and full-text candidate ranks; this layer avoids
using all six citations from one short burst of near-duplicate messages.
No message texts or search queries are logged.
"""
from datetime import datetime, timezone
from collections import defaultdict

MAX_ANCHORS = 6
CANDIDATE_POOL = 24

def _conversation_bucket(row):
    label = str(row.get("conversation") or "").strip().casefold()
    if not label:
        return ("single", str(row.get("guid") or ""))
    timestamp = row.get("timestamp")
    try:
        dt = datetime.fromisoformat(str(timestamp).replace("Z","+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        hour_bucket = int(dt.timestamp() // (6 * 3600))
        return ("conversation", label, hour_bucket)
    except (ValueError,TypeError,OverflowError):
        return ("conversation", label, "unknown")

def diverse_anchors(rows, limit=MAX_ANCHORS):
    """Keep input search ranking, at most two anchors per six-hour chat window."""
    chosen = []
    guid_seen = set()
    counts = defaultdict(int)
    for row in rows:
        if not isinstance(row,dict):
            continue
        guid = row.get("guid")
        if not isinstance(guid,str) or not guid or guid in guid_seen:
            continue
        bucket = _conversation_bucket(row)
        if counts[bucket] >= 2:
            continue
        chosen.append(row)
        guid_seen.add(guid)
        counts[bucket] += 1
        if len(chosen)>=limit:
            break
    return chosen

def query_candidates(rest, embedding, question, contact, scope):
    """Use hybrid RPC, then existing safe date/contact-aware semantic RPCs.

    Never relax a date range or contact filter on fallback. Semantic-only
    results are still useful if SQL migration is not installed.
    """
    params = {
        "query_embedding": embedding,
        "search_text": question,
        "match_count": CANDIDATE_POOL,
        "contact_filter": contact or None,
        "sent_after": scope["query_from"] if scope else None,
        "sent_before": scope["query_to"] if scope else None,
    }
    try:
        rows=rest("rpc/mm_hybrid_answer_search","POST",params) or []
        if not isinstance(rows,list):
            raise TypeError("Unexpected hybrid search results")
        return diverse_anchors(rows), "hybrid", len(rows)
    except (ValueError, TypeError, KeyError):
        # Safe legacy fallback: preserve the user's filters.
        if scope:
            rows=rest("rpc/mm_answer_search_dated","POST",{
                "query_embedding":embedding,
                "match_count":6,
                "contact_filter":contact or None,
                "sent_after":scope["query_from"],
                "sent_before":scope["query_to"]
            }) or []
            return diverse_anchors(rows), "semantic_fallback", len(rows)
        try:
            rows=rest("rpc/mm_answer_search","POST",{
                "query_embedding":embedding, "match_count":6,
                "contact_filter":contact or None
            }) or []
        except (ValueError,TypeError,KeyError):
            if contact:
                raise
            rows=rest("rpc/mm_semantic_search","POST",{
                "query_embedding":embedding, "match_count":6
            }) or []
        return diverse_anchors(rows), "semantic_fallback", len(rows)
