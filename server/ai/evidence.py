"""Bounded evidence formatting and citation validation, independent of HTTP."""
import json
import re
from datetime import datetime

MAX_EVIDENCE = 24
MAX_EXCERPT = 700
MAX_PROMPT_CHARS = 16500
CITE = re.compile(r"\[(M\d+)\]")

def local_stamp(value, timezone):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return str(value)
        return dt.astimezone(timezone).strftime("%b %d, %Y %I:%M %p %Z")
    except (ValueError, TypeError, OverflowError):
        return str(value)[:60]

def build_evidence(hits, expanded, timezone):
    """Limit and deduplicate evidence, prioritizing highest-ranked anchors."""
    by_anchor = {}
    for row in expanded:
        if isinstance(row, dict):
            by_anchor.setdefault(str(row.get("anchor_guid", "")), []).append(row)
    selected = []
    seen = set()
    total_chars = 0
    for hit in hits[:6]:
        if not isinstance(hit, dict) or not hit.get("guid"):
            continue
        anchor = str(hit["guid"])
        rows = by_anchor.get(anchor) or [hit]
        # Group related records chronologically. Ensure each retrieved anchor is present.
        if not any(r.get("guid") == anchor for r in rows):
            rows.append(hit)
        rows.sort(key=lambda r: (str(r.get("timestamp") or ""), str(r.get("guid") or "")))
        for row in rows:
            guid = str(row.get("guid") or "")
            if not guid or guid in seen or not isinstance(row.get("body"), str):
                continue
            excerpt = row["body"][:MAX_EXCERPT]
            preview = str(row.get("link_preview_title") or "")[:500]
            if not excerpt.strip() and not preview:
                continue
            record = {
                "guid": guid,
                "timestamp": row.get("timestamp"),
                "direction": str(row.get("direction") or "")[:20],
                "contact_name": str(row.get("contact_name") or "")[:100],
                "sender": str(row.get("sender") or "")[:100],
                "conversation": str(row.get("conversation") or "")[:180],
                "body": excerpt,
                "is_anchor": guid == anchor,
            }
            if preview:
                record["link_preview_title"] = preview
            prospective = json.dumps(record, ensure_ascii=False)
            if total_chars + len(prospective) > MAX_PROMPT_CHARS or len(selected) >= MAX_EVIDENCE:
                return label_evidence(selected, timezone)
            seen.add(guid)
            selected.append(record)
            total_chars += len(prospective)
    return label_evidence(selected, timezone)

def label_evidence(rows, timezone):
    out = []
    for index, row in enumerate(rows, 1):
        item = dict(row)
        item["ref"] = "M" + str(index)
        item["local_time"] = local_stamp(item["timestamp"], timezone)
        out.append(item)
    return out

def validate_answer(obj, evidence):
    """Only allow references to actual retrieved message IDs."""
    if not isinstance(obj, dict):
        raise ValueError("Unexpected answer structure")
    answer = str(obj.get("answer") or "").strip()[:2600]
    valid = {x["ref"] for x in evidence}
    in_answer = {m.group(1) for m in CITE.finditer(answer)}
    explicit = obj.get("cited_ids")
    if not isinstance(explicit, list):
        explicit = []
    cited = {s for s in explicit if isinstance(s, str) and s in valid} | (in_answer & valid)
    answer = CITE.sub(lambda m: m.group(0) if m.group(1) in valid else "", answer)
    insufficient = obj.get("insufficient_evidence") is True
    if not answer or (not cited and not insufficient):
        return ("I couldn't find enough evidence in the indexed messages to answer reliably.",
                [], True)
    if cited and not CITE.search(answer):
        answer = answer.rstrip() + " " + " ".join("[" + x + "]" for x in
                                                   sorted(cited, key=lambda r:int(r[1:])))
    cited_list = [row for row in evidence if row["ref"] in cited]
    return answer, cited_list, insufficient

def validate_insights(output, evidence, tz):
    if not isinstance(output, dict) or not isinstance(output.get("insights"), list):
        raise ValueError("Unexpected insights response")
    by_ref = {row["ref"]: row for row in evidence}
    insights = []
    cited = set()
    for item in output["insights"][:5]:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str):
            continue
        claim = item["text"].strip()[:500]
        refs = item.get("source_ids")
        if not claim or not isinstance(refs, list):
            continue
        refs = list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in by_ref))
        if refs:
            insights.append({"text": claim, "source_ids": refs})
            cited.update(refs)

    dates = []
    for row in evidence:
        try:
            stamp = datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
            if stamp.tzinfo is not None:
                dates.append(stamp.astimezone(tz).date().isoformat())
        except (ValueError, OverflowError):
            continue
    coverage = {"message_count": len(evidence)}
    if dates:
        coverage.update(first_date=min(dates), last_date=max(dates))

    sources = [row for row in evidence if row["ref"] in cited]
    return insights, sources, coverage

