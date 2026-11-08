"""Deterministic routing for exact chronological "last received message" questions.

The model must never infer a superlative (last/newest) from a relevance sample.
Unclear people are not guessed from previous AI text: only DB-verified sources.
"""
import re
from datetime import datetime

_LAST=re.compile(r"\b(last|latest|most\s+recent|newest)\b",re.I)
_MSG=re.compile(r"\b(messages?|texts?|imessages?)\b",re.I)
_DIRECT=re.compile(r"\b(personal|private|one[ -]?on[ -]?one|direct)\b",re.I)
_TALKED=re.compile(r"\b(?:last|latest|most\s+recent)\s+time\s+(?:i|we)\s+(?:talked|texted|communicated|chatted)\s+(?:to|with)\b",re.I)
_TALKED_TO=re.compile(r"\b(?:talked|texted|communicated|chatted)\s+(?:to|with)\s+([A-Za-z][A-Za-z0-9 ._'\-]{0,79})\s*[?.!]*$",re.I)
_OUTBOUND=re.compile(r"\b(i\s+(?:sent|texted)|my\s+last\s+sent|i\s+wrote)\b",re.I)
_RECEIVED=re.compile(r"\b(received?|got|from|sent\s+me|she\s+sent|he\s+sent|they\s+sent)\b",re.I)
_FROM=re.compile(r"\bfrom\s+([A-Za-z][A-Za-z0-9 ._'\-]{0,79})\s*[?.!]*$",re.I)
_SENT_ME=re.compile(r"\b([A-Za-z][A-Za-z0-9 ._'\-]{0,65}?)\s+sent\s+me\b",re.I)
_PRONOUNS={"her","him","them","she","he","they","me","us","you","someone","that person"}
_TIME_QUALIFIERS=re.compile(r"\b(yesterday|today|tomorrow|"
    r"(?:last|this|next)\s+(?:week|weekend|month|year|monday|tuesday|"
    r"wednesday|thursday|friday|saturday|sunday|\d+\s+days?)|"
    r"(?:in|on|before|after|during)\s+(?:\d{4}|\d{1,2}[/-]\d{1,2}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"\d{4}-\d{2}-\d{2})\b",re.I)

def route(question):
    """Route exact superlatives away from relevance-ranked semantic search."""
    if _TALKED.search(question):
        return "latest_direct_activity"
    if not _LAST.search(question) or not _MSG.search(question):
        return None
    if _OUTBOUND.search(question):
        return "unsupported_latest"
    if _RECEIVED.search(question):
        return "latest_direct_received" if _DIRECT.search(question) else "latest_received"
    return "unsupported_latest"

def explicit_name(question):
    """Extract an explicit name, including from a quoted natural-language question.

    Browsers and speech-to-text may wrap the whole query in straight or
    typographic quotation marks. Strip ONLY those outer wrappers, never
    internal punctuation that might belong to a contact's actual name.
    """
    question = question.strip().strip("\"'“”‘’").strip()
    matched=_FROM.search(question) or _TALKED_TO.search(question)
    if matched:
        text=matched.group(1).strip(" .?!")
        if text.casefold() not in _PRONOUNS and len(text)<=100:
            return text
    # "What is the last message Adrian sent me?"
    matched=_SENT_ME.search(question)
    if matched:
        candidate=matched.group(1).strip()
        # Strip leading question words rather than treating them as a name.
        candidate=re.sub(
            r"^(?:(?:what(?:'s| is| was)?\s+)?(?:the\s+)?"
            r"(?:last|latest|most recent)\s+(?:message|text)\s+)",
            "",candidate,flags=re.I
        )
        if candidate and candidate.casefold() not in _PRONOUNS and len(candidate)<=100:
            return candidate
    return None

def needs_unsupported_time_filter(question):
    return bool(_TIME_QUALIFIERS.search(question))

def last_verified_sender_source(history, rest):
    """Select a single DB-verified sender from most recent answer citations.

    Never inspect/rely on prior AI answers or ask OpenAI to infer the person.
    Multiple distinct received senders are ambiguous.
    """
    for turn in reversed(history):
        guids=turn.get("source_guids") or []
        if not guids:
            continue
        rows=rest("rpc/mm_answer_context","POST",{
            "p_guids":guids[:6], "p_radius":0
        }) or []
        identities=set()
        matches={}
        for row in rows:
            if row.get("direction")!="Received":
                continue
            ident=str(row.get("sender") or row.get("contact_name") or "").strip().casefold()
            if ident:
                identities.add(ident)
                matches.setdefault(ident,row.get("guid"))
        if len(identities)==1:
            return matches[next(iter(identities))],None
        if len(identities)>1:
            return None,"The previous sources include messages from different senders. Please mention the person's name in your question."
        # Do not scan earlier turns when the newest cited turn refers to no sender.
        return None,"I couldn't identify a sender from the last cited messages. Ask again with the person's name."
    return None,"I couldn't determine who you mean. Ask again with the person's name (for example, 'What was the last message from Adrian?')."

def is_direct_row(row):
    """Fail closed for marked group chats, even if an RPC misbehaves."""
    conversation=str(row.get("conversation") or "").strip()
    if not conversation or "," in conversation:
        return False
    return not bool(re.match(r"^group(?:\\s|:)",conversation,re.I))

def contact_choices(matches):
    """Display-only alternatives. Never place raw message bodies in choices."""
    return [{
        "candidate_guid":row["guid"],
        "label":row.get("contact_name") or row.get("sender") or "Unknown contact",
        "sender":row.get("sender") or "",
        "latest_timestamp":row.get("timestamp"),
    } for row in matches[:20] if isinstance(row,dict) and row.get("guid")]

def chronological_answer(rest, question, contact, history, tz, selected_guid=None, intent="latest_received"):
    """Return the latest DB-verified message for the explicitly requested scope."""
    if needs_unsupported_time_filter(question):
        return {
            "answer":"Date-restricted 'last message' lookups aren't supported yet. Ask for the latest received message overall, or use regular search for a specific day.",
            "sources":[], "insufficient_evidence":True, "retrieval_mode":"chronological",
            "context_count":0,
        }
    who=contact or explicit_name(question)
    # The user's previous question (not an AI-generated answer) can
    # disambiguate "her" without treating a group-chat citation as a DM.
    if not who and history:
        who=explicit_name(history[-1].get("question",""))
    reference=None
    if not who:
        reference,reason=last_verified_sender_source(history,rest)
        if not reference:
            return {"answer":reason,"sources":[],"insufficient_evidence":True,
                    "retrieval_mode":"chronological","context_count":0}
    direct=intent in ("latest_direct_received","latest_direct_activity")
    args={"p_contact":who or None,"p_reference_guid":reference}
    if direct:
        args["p_mode"]="either" if intent=="latest_direct_activity" else "received"
    matches=rest(
        "rpc/mm_last_direct_candidates" if direct else "rpc/mm_last_received_candidates",
        "POST",args
    ) or []
    if direct:
        matches=[m for m in matches if isinstance(m,dict) and is_direct_row(m)]
    if not matches:
        missing=("I couldn't verify a one-to-one text with that person in the synchronized database. "
                 "Group chats were excluded; try the full contact name or check that the direct conversation was synced."
                 if direct else
                 "I couldn't find a received text for that name in the synchronized database. Check the spelling or include the full name in your question.")
        return {"answer":missing,
                "sources":[],"insufficient_evidence":True,
                "retrieval_mode":"chronological","context_count":0}
    keys={str(r.get("identity_key") or "").strip() for r in matches if isinstance(r,dict)}
    if selected_guid is not None:
        # A browser-supplied GUID is only accepted if it is one of the current
        # server-computed candidates, preventing arbitrary message access.
        choices={row["guid"] for row in matches if isinstance(row,dict)}
        if selected_guid not in choices:
            return {"answer":"That contact selection is no longer valid. Please choose from the displayed matches.",
                    "sources":[],"insufficient_evidence":True,
                    "retrieval_mode":"chronological","context_count":0,
                    "contact_choices":contact_choices(matches)}
        if direct:
            # A direct candidate already contains that conversation's newest
            # matching message, and is verified against freshly re-queried results.
            selected=[row for row in matches if row.get("guid")==selected_guid]
        else:
            selected=rest("rpc/mm_last_received_by_candidate","POST",{
                "p_candidate_guid":selected_guid
            }) or []
        if len(selected)!=1:
            return {"answer":"I couldn't verify the selected sender. Please try again.",
                    "sources":[],"insufficient_evidence":True,
                    "retrieval_mode":"chronological","context_count":0}
        row=selected[0]
    elif len(keys)!=1:
        # A known singular context can resolve identity only when the query
        # matches one exact sender. Otherwise offer verified alternatives.
        return {"answer":"I found several matching sender identities. Choose the person you mean:",
                "sources":[],"insufficient_evidence":True,
                "retrieval_mode":"chronological","context_count":0,
                "contact_choices":contact_choices(matches)}
    else:
        row=matches[0]  # SQL sorts per-sender newest message by timestamp DESC.
    from ai_answers import label_evidence
    source=label_evidence([{
        "guid":row["guid"], "timestamp":row.get("timestamp"),
        "direction":row.get("direction"),"sender":str(row.get("sender") or ""),
        "contact_name":str(row.get("contact_name") or ""),
        "conversation":str(row.get("conversation") or ""),
        "body":str(row.get("body") or "")[:700]
    }],tz)
    contact_label=((row.get("conversation") or row.get("contact_name") or who) if direct else (row.get("contact_name") or row.get("sender") or who or "that sender"))
    when=source[0]["local_time"]
    text=source[0]["body"].strip()
    if text:
        display="“"+text+("…" if len(str(row.get("body") or ""))>700 else "")+"”"
    else:
        display="(No text body was stored for this message.)"
    if intent=="latest_direct_received":
        answer=(f"The latest received message in a thread labeled as one-to-one with {contact_label} "
                f"was on {when}: {display} [M1] "
                "I interpreted 'personal' as an individual (non-group) thread, not a judgment "
                "about the message's subject. Unmarked group threads may still be misclassified.")
    elif intent=="latest_direct_activity":
        direction="you sent" if row.get("direction")=="Sent" else "you received"
        answer=(f"The latest stored message exchanged in a thread labeled as one-to-one with {contact_label} "
                f"was on {when} ({direction}): {display} [M1] "
                "Labeled group chats were excluded. An unmarked group may still appear; "
                "this does not establish when you last spoke in person or by phone.")
    else:
        answer=(f"The most recent received message from {contact_label} "
                f"in your synchronized database was on {when}: {display} [M1]")
    return {
        "answer":answer,
        "sources":source, "insufficient_evidence":False,
        "retrieval_mode":"chronological","context_count":1,
        "candidate_count":len(matches),
    }
