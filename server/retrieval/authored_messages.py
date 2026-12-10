"""Retrieve topic evidence by verified message author across conversation types."""
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from server.retrieval.activity_router import fetch_message_metadata
from server.retrieval.chronological_router import canonical_sender
from server.retrieval.hybrid_retrieval import diverse_anchors

_WORD = re.compile(r"[^\W\d_]+")
_STOP = {"about", "and", "for", "from", "has", "have", "its", "lately",
         "recently", "that", "the", "this", "was", "were", "with", "you", "your"}


def _terms(text):
    terms = set()
    for word in _WORD.findall(text.casefold()):
        if len(word) < 3 or word in _STOP:
            continue
        # Match common inflections such as "moving", "moved", and "move".
        stem = re.sub(r"(?:ing|ed|s)$", "", word) if len(word) > 4 else word
        terms.add(stem.removesuffix("e") if len(stem) > 3 else stem)
    return terms


def authored_message_hits(rest, address, topic, scope):
    if not address or not address.startswith(("phone:", "email:")):
        raise ValueError("Cannot verify the message author's address")

    start = scope["query_from"] if scope else "1900-01-01T00:00:00+00:00"
    end = scope["query_to"] if scope else datetime.now(timezone.utc).isoformat()
    if start >= end:
        return [], 0

    def by_author(row):
        return (row.get("direction") == "Received"
                and canonical_sender(row.get("sender")) == address)

    guids = list(dict.fromkeys(row["guid"] for row in fetch_message_metadata(rest, start, end)
                              if by_author(row) and row.get("guid")))
    rows = []
    for offset in range(0, len(guids), 50):
        batch = guids[offset:offset + 50]
        quoted = ['"' + guid.replace("\\", "\\\\").replace('"', '\\"') + '"' for guid in batch]
        filters = {
            "select": "guid,timestamp,direction,sender,contact_name,conversation,body",
            "guid": "in.(" + ",".join(quoted) + ")",
            "and": f"(timestamp.gte.{start},timestamp.lt.{end})",
            "direction": "eq.Received",
            "limit": len(batch),
        }
        matches = rest("messages?" + urlencode(filters))
        if not isinstance(matches, list):
            raise TypeError("Unexpected authored message search response")
        rows.extend(row for row in matches
                    if row.get("guid") in batch and by_author(row) and row.get("body"))

    keywords = _terms(topic)
    rows.sort(key=lambda row: (
        len(keywords & _terms(row["body"])),
        datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")),
    ), reverse=True)
    return diverse_anchors(rows), len(rows)
