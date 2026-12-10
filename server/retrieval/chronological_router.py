"""Deterministic routing for exact chronological "last received message" questions.

The model must never infer a superlative (last/newest) from a relevance sample.
Unclear people are not guessed from previous AI text: only DB-verified sources.
"""
import re
from datetime import datetime, timezone

_LAST=re.compile(r"\b(last|latest|most\s+recent|newest)\b",re.I)
_MSG=re.compile(r"\b(messages?|texts?|imessages?)\b",re.I)
_DIRECT=re.compile(r"\b(personal|private|one[ -]?on[ -]?one|direct)\b",re.I)
_TALKED=re.compile(r"\b(?:last|latest|most\s+recent)\s+time\s+(?:i|we)\s+(?:talked|texted|communicated|chatted)\s+(?:to|with)\b",re.I)
_TALKED_TO=re.compile(r"\b(?:talked|texted|communicated|chatted)\s+(?:to|with)\s+([A-Za-z][A-Za-z0-9 ._'\-]{0,79})\s*[?.!]*$",re.I)
_OUTBOUND=re.compile(r"\b(i\s+(?:(?:have|had)\s+)?(?:sent|texted|wrote)|i(?:['’]ve)\s+(?:sent|texted|written)|sent\s+by\s+me|my\s+(?:(?:last|latest|most recent)\s+)?(?:sent|outgoing)|messages?\s+i\s+sent)\b",re.I)
_RECIPIENT=re.compile(r"\bto\s+([A-Za-z][A-Za-z0-9 ._'/-]{0,79})\s*[?.!]*$",re.I)
_WITH=re.compile(r"\bwith\s+([A-Za-z][A-Za-z0-9 ._'/-]{0,79})\s*[?.!]*$",re.I)
_SENT_TO=re.compile(r"\bi\s+(?:sent|texted|wrote)\s+(?:to\s+)?([A-Za-z][A-Za-z0-9 ._'/-]{0,79})\s*[?.!]*$",re.I)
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
    """Route timestamp-superlative questions to whole-database lookups.

    Named received lookups retain their existing verified-sender flow.
    Global questions never implicitly inherit a person from chat history.
    """
    if _TALKED.search(question):
        return "latest_direct_activity"
    if not _LAST.search(question) or not _MSG.search(question):
        return None
    named=explicit_name(question) or explicit_recipient(question)
    direct=bool(_DIRECT.search(question))
    outgoing=bool(_OUTBOUND.search(question) or _RECIPIENT.search(question))
    incoming=bool(_RECEIVED.search(question))
    if outgoing:
        return "latest_direct_sent" if direct else "latest_sent"
    if incoming:
        if named or re.search(r"\b(?:from|sent\s+me)\s+(?:her|him|them|that\s+person)\b", question, re.I):
            return "latest_direct_received" if direct else "latest_received"
        return "latest_global_direct_received" if direct else "latest_global_received"
    if direct or named:
        return "latest_direct_any"
    return "latest_any"


def explicit_recipient(question):
    """Parse named recipients without interpreting pronouns as contact names."""
    question=question.strip().strip('"').strip("'").strip("“”‘’").strip()
    matched=_RECIPIENT.search(question) or _WITH.search(question) or _SENT_TO.search(question)
    if not matched:
        return None
    candidate=matched.group(1).strip(" .?!")
    if candidate.casefold() in _PRONOUNS or len(candidate)>100:
        return None
    return candidate or None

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
    """Accept only membership-verified direct messages from the new SQL RPC.

    A human-written label such as "Spotify 🎧" is NOT evidence of a DM.
    Refuse results from the old label-guessing SQL function (no marker).
    """
    if not isinstance(row,dict):
        return False
    if not str(row.get("identity_key") or "").startswith("verified-direct:"):
        return False
    conversation=str(row.get("conversation") or "").strip()
    if not conversation or "," in conversation:
        return False
    return not bool(re.match(r"^group(?:\s|:)",conversation,re.I))

def canonical_sender(sender):
    """A verified address key, never just a potentially duplicated display name.

    Number formatting can differ between iMessage conversations. Normalize
    US local/1-prefixed numbers and case-insensitive email addresses, but
    do not merge people solely because their contact names match.
    """
    if not isinstance(sender,str):
        return None
    value=sender.strip()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",value):
        return "email:"+value.casefold()
    # Only punctuation normally used for phone formatting may be removed.
    if re.fullmatch(r"\+?[\d\s().-]+",value):
        digits=re.sub(r"\D","",value)
        if len(digits)==10:
            digits="1"+digits
        if 10<=len(digits)<=15:
            return "phone:"+digits
    return None


def _newest_timestamp(row):
    try:
        value=datetime.fromisoformat(str(row.get("timestamp") or "").replace("Z","+00:00"))
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def unique_contact_candidates(matches, direct=False, received_identities=None):
    """Group equivalent verified sender addresses; keep the newest citation.

    Direct lookups are per THREAD in Supabase. In two saved threads a
    contact can share the exact same phone number, despite different
    identity_key values. For sent turns, "Me" isn't the contact's address;
    the optional received_identities mapping associates that thread with
    its independently observed received sender, without name-only guesses.
    """
    received_identities=received_identities or {}
    best={}
    for row in matches:
        if not isinstance(row,dict) or not row.get("guid"):
            continue
        source_id=(str(row.get("identity_key") or row.get("conversation") or row["guid"])
                   .strip().casefold())
        sender_key=None
        if row.get("direction")=="Received":
            sender_key=canonical_sender(row.get("sender"))
        elif direct:
            sender_key=received_identities.get(source_id)
        # An unverified address must NOT be conflated with a contact merely
        # sharing a display name. Use the old thread/identity key instead.
        group=("sender",sender_key) if sender_key else ("thread",source_id)
        if group not in best or _newest_timestamp(row)>_newest_timestamp(best[group]):
            best[group]=row
    return sorted(best.values(),key=lambda row:(_newest_timestamp(row),str(row["guid"])),reverse=True)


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
    from server.retrieval.recent_message_lookup import NEW_INTENTS, newest_answer
    if intent in NEW_INTENTS:
        # Do not silently answer an all-time query when a date was requested.
        if needs_unsupported_time_filter(question):
            return {
                "answer":"Date-filtered newest-message lookups aren't supported yet. Please ask for the newest stored message overall, or search a specific date.",
                "sources":[], "insufficient_evidence":True,
                "retrieval_mode":"chronological", "context_count":0
            }
        who=contact or explicit_name(question) or explicit_recipient(question)
        return newest_answer(rest,question,who,tz,selected_guid,intent)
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
    received_identities={}
    if direct and intent=="latest_direct_activity" and len(matches)>1:
        # A sent row uses our own sender, not the contact's number. Resolve
        # each thread against its received history before any deduplication.
        received=rest("rpc/mm_last_direct_candidates","POST",{
            "p_contact":who or None,"p_reference_guid":reference,
            "p_mode":"received"
        }) or []
        for row in received:
            if not isinstance(row,dict) or not is_direct_row(row):
                continue
            key=str(row.get("identity_key") or row.get("conversation") or "").strip().casefold()
            sender_key=canonical_sender(row.get("sender"))
            if key and sender_key:
                received_identities[key]=sender_key
    matches=unique_contact_candidates(matches,direct,received_identities)
    if not matches:
        missing=("I couldn't verify a direct one-to-one message for that person. "
                 "Group chats and unclassified conversations are excluded. "
                 "If you haven't yet run the chat_kind_schema.sql migration and "
                 "Mac metadata backfill, complete those steps first."
                 if direct else
                 "I couldn't find a received text for that name in the synchronized database. Check the spelling or include the full name in your question.")
        return {"answer":missing,
                "sources":[],"insufficient_evidence":True,
                "retrieval_mode":"chronological","context_count":0}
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
    elif len(matches)!=1:
        # Only distinct verified addresses or independently identifiable
        # threads remain; never show two choices for the same phone number.
        return {"answer":"I found several matching sender identities. Choose the person you mean:",
                "sources":[],"insufficient_evidence":True,
                "retrieval_mode":"chronological","context_count":0,
                "contact_choices":contact_choices(matches)}
    else:
        row=matches[0]  # SQL sorts per-sender newest message by timestamp DESC.
    from server.ai.ai_answers import label_evidence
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
        answer=(f"The latest received message in a membership-verified one-to-one thread with {contact_label} "
                f"was on {when}: {display} [M1] "
                "I interpreted 'personal' as an individual (non-group) thread, not a judgment "
                "about the message's subject. Conversations without verified chat metadata are excluded.")
    elif intent=="latest_direct_activity":
        direction="you sent" if row.get("direction")=="Sent" else "you received"
        answer=(f"The latest stored message exchanged in a membership-verified one-to-one thread with {contact_label} "
                f"was on {when} ({direction}): {display} [M1] "
                "Group chats and unverified threads were excluded; "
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
