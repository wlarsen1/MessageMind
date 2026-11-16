"""Explicit *with-person* conversational scope.

A person in "what did I discuss WITH Trey about basketball?" is a chat
PARTICIPANT. This must never retrieve messages from Kevin mentioning Trey.
Only explicit participant phrasing is routed here. Vague/unsupported
utterances remain eligible for the normal search instead of being mis-scoped.
"""
import re

_NAME = r"(?P<name>[A-Za-z][A-Za-z .'()-]{0,80}?)"
_TOPIC = r"(?P<topic>.{2,120})"
_P = (
    # Questions where a person and the user are explicit participants.
    rf"^what\s+(?:have|did)\s+{_NAME}\s+and\s+i\s+"
    rf"(?:discuss(?:ed)?|talk(?:ed)?(?:\s+about)?|say|said|text(?:ed)?)"
    rf"\s+(?:about\s+)?{_TOPIC}$",
    rf"^what\s+(?:have|did)\s+i\s+and\s+{_NAME}\s+"
    rf"(?:discuss(?:ed)?|talk(?:ed)?(?:\s+about)?|say|said|text(?:ed)?)"
    rf"\s+(?:about\s+)?{_TOPIC}$",
    # Your discussion with somebody about a subject.
    rf"^what\s+(?:have|did)\s+i\s+(?:talk(?:ed)?|discuss(?:ed)?|"
    rf"text(?:ed)?|chat(?:ted)?|say|said)\s+(?:about\s+)?"
    rf"(?:with|to)\s+{_NAME}\s+(?:about|regarding|on)\s+{_TOPIC}$",
    rf"^what\s+(?:have|did)\s+i\s+(?:talk(?:ed)?|discuss(?:ed)?)"
    rf"\s+(?:about\s+)?with\s+{_NAME}$",
    rf"^what\s+(?:have|did)\s+i\s+and\s+{_NAME}\s+"
    rf"(?:discuss(?:ed)?|talk(?:ed)?(?:\s+about)?)$",
    # Requests to analyze a relationship from the pair's messages.
    rf"^(?:analy[sz]e|assess)\s+my\s+relationship\s+with\s+{_NAME}"
    rf"\s+(?:based\s+on|from)\s+(?:my|our|the)\s+"
    rf"(?:messages|texts|chats?|conversations?)$",
    # Tone questions grounded in messages exchanged with a named participant.
    rf"^what(?:\s+is|['’]s)\s+the\s+(?:vibe|tone)\s+(?:in|of)\s+"
    rf"(?:my|our|the)\s+(?:messages|texts|chats?|conversations?)\s+with\s+{_NAME}$",
    rf"^what(?:\s+is|['’]s)\s+the\s+(?:vibe|tone)\s+between\s+me\s+and\s+"
    rf"{_NAME}['’]s\s+(?:messages|texts|chats?|conversations?)$",
    # Insights drawn from messages exchanged with a named participant.
    rf"^(?:(?:what\s+are|give\s+me|show\s+me)\s+(?:some\s+)?insights|"
    rf"what\s+insights\s+can\s+you\s+(?:draw|get)|what\s+can\s+you\s+tell\s+me)\s+"
    rf"from\s+(?:my|our|the)\s+(?:messages|texts|chats?|conversations?)\s+"
    rf"(?:with|between\s+me\s+and)\s+{_NAME}$",
    # Explicit retrieval / summaries limited to a participant.
    rf"^(?:show(?:\s+me)?|find|search(?:\s+for)?|pull\s+up|list)\s+"
    rf"(?:(?:all|my|our|the)\s+)*(?:messages?|texts?|chats?|conversations?)"
    rf"\s+(?:with|between\s+me\s+and)\s+{_NAME}"
    rf"(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
    rf"^(?:summarize|recap)\s+(?:(?:my|our|the)\s+)?"
    rf"(?:messages|texts|chats?|conversations?)\s+"
    rf"(?:with|between\s+me\s+and)\s+{_NAME}"
    rf"(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
    rf"^(?:have|did)\s+i\s+(?:talk(?:ed)?|text(?:ed)?|message(?:d)?|"
    rf"chat(?:ted)?)\s+(?:with|to)\s+{_NAME}"
    rf"(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
    # "What conversations have I had with Trey about basketball?"
    rf"^what\s+(?:conversations?|chats?|messages?|texts?)\s+"
    rf"(?:have|did)\s+i\s+(?:had|have|exchanged|sent)\s+"
    rf"(?:with|to)\s+{_NAME}(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
    # "What did Trey and I talk about?" (no explicit topic).
    rf"^what\s+(?:did|have)\s+{_NAME}\s+and\s+i\s+"
    rf"(?:discuss(?:ed)?|talk(?:ed)?\s+about)$",
    # "Find messages between Trey and me about basketball".
    rf"^(?:show(?:\s+me)?|find|search(?:\s+for)?|pull\s+up|list)\s+"
    rf"(?:(?:all|my|our|the)\s+)*(?:messages?|texts?|chats?|conversations?)"
    rf"\s+between\s+{_NAME}\s+and\s+me"
    rf"(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
    # "What did we discuss with Trey about basketball?"
    rf"^what\s+(?:have|did)\s+we\s+(?:discuss(?:ed)?|talk(?:ed)?)"
    rf"\s+(?:about\s+)?with\s+{_NAME}"
    rf"(?:\s+(?:about|regarding|on)\s+{_TOPIC})?$",
)
_AUTHORED = re.compile(
    rf"^what\s+(?:did|has)\s+{_NAME}\s+(?:say|said|text|texted|"
    rf"message|messaged|tell\s+me|told\s+me)\s+"
    rf"(?:to\s+me\s+)?(?:about|regarding|on)\s+{_TOPIC}$", re.I,
)
_PATTERNS=tuple(re.compile(p,re.I) for p in _P)
_STOP={"me","someone","anyone","everyone","we","they","you","myself",
       "people","others","him","her","them","my friends","friends"}

def route_direct_discussion(question):
    q=str(question or "").strip().rstrip(" ?!.")
    # The date filter is enforced separately by resolve_followup_date().
    # Do not accidentally absorb "yesterday" into a participant's name.
    q=re.sub(r"\s+(?:today|yesterday|(?:last|this)\s+"
             r"(?:week|month|year)|in\s+20\d{2})$","",q,flags=re.I)
    authored = _AUTHORED.fullmatch(q)
    if authored:
        name = " ".join(authored["name"].split()).strip(" .")
        if len(name) >= 2 and name.casefold() not in _STOP:
            return {"contact": name, "topic": authored["topic"], "authored": True}
    if re.search(r"\b(?:group\s+chats?|group\s+texts?)\b",q,re.I):
        return None  # This route only covers one-to-one chats.
    for pattern in _PATTERNS:
        match=pattern.fullmatch(q)
        if not match:
            continue
        name=" ".join(match.group("name").split()).strip(" .")
        topic=" ".join((match.groupdict().get("topic") or "").split())
        topic=re.sub(r"^about\s+","",topic,flags=re.I).strip(" ?!.")
        if name.casefold() in _STOP or len(name)<2:
            return None
        if topic and len(topic)>120:
            return None
        return {"contact":name,"topic":topic}
    return None

def verified_direct_discussion_hits(rest,embedding,intent,resolved,scope=None):
    """Fail closed if the database leaks a different conversation's messages."""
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
