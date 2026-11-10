"""Explicit "what did NAME and I discuss about TOPIC?" intents.

This is a conversation-participant scope, NOT a search for messages mentioning
NAME. Never use the ordinary hybrid search as fallback for this intent.
"""
import re

_NAME=r"([A-Za-z][A-Za-z .'()-]{0,80})"
_TOPIC=r"(.{2,120})"
_PATTERNS=(
    re.compile(rf"^what\s+have\s+{_NAME}\s+and\s+i\s+"
               rf"(?:discussed|talked\s+about)\s+{_TOPIC}$",re.I),
    re.compile(rf"^what\s+(?:did|have)\s+{_NAME}\s+and\s+i\s+"
               rf"(?:discuss|talk\s+about)\s+{_TOPIC}$",re.I),
    re.compile(rf"^what\s+have\s+i\s+and\s+{_NAME}\s+"
               rf"(?:discussed|talked\s+about)\s+{_TOPIC}$",re.I),
    re.compile(rf"^what\s+did\s+i\s+(?:discuss|talk\s+about)\s+"
               rf"(?:with\s+){_NAME}\s+about\s+{_TOPIC}$",re.I),
)
_STOP={"me","someone","anyone","everyone","we","they","you","myself"}

def route_direct_discussion(question):
    q=str(question or "").strip().rstrip(" ?!.")
    for pattern in _PATTERNS:
        match=pattern.fullmatch(q)
        if match:
            name=" ".join(match.group(1).split())
            topic=re.sub(r"^about\s+","", " ".join(match.group(2).split()), flags=re.I).strip(" ?!.")
            if name.casefold() in _STOP or not topic:
                return None
            return {"contact":name,"topic":topic}
    return None

def verified_direct_discussion_hits(rest,embedding,intent,resolved,scope=None):
    if not resolved:
        return [],0
    address=resolved.get("address")
    if not isinstance(address,str) or not address.startswith(("phone:","email:")):
        raise ValueError("Cannot verify a direct conversation identity")
    data={
        "p_identity":address,
        "p_embedding":embedding,
        "p_search_text":intent["topic"],
        "p_match_count":24,
        "p_sent_after":scope["query_from"] if scope else None,
        "p_sent_before":scope["query_to"] if scope else None
    }
    rows=rest("rpc/mm_direct_discussion_search","POST",data)
    if not isinstance(rows,list) or len(rows)>24:
        raise TypeError("Unexpected verified discussion search response")
    hits=[]
    for row in rows:
        if not isinstance(row,dict) or row.get("chat_kind")!="direct":
            raise ValueError("Unsafe cross-conversation search result")
        if row.get("verified_identity")!=address:
            raise ValueError("Search returned evidence from another contact")
        if not isinstance(row.get("guid"),str) or not row["guid"]:
            raise ValueError("Search returned message without a stable ID")
        hits.append(row)
    return hits,len(hits)
