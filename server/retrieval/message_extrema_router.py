"""Exact longest/shortest messages from verified direct chats, never a semantic sample."""
import re
from server.retrieval.statistics_router import statistics_dates

EXTREME=re.compile(r"\b(longest|shortest)\b",re.I)
TEXT=re.compile(r"\b(message|messages|text|texts|imessage|imessages)\b",re.I)
NAME=re.compile(r"\b(?:from|to|with)\s+([a-z][a-z0-9 ._'/-]{0,90}?)(?=\s*(?:[?!.,]|$|\bin\b|\bduring\b|\blast\b|\bthis\b))",re.I)

def route_extrema(q):
    if not EXTREME.search(q) or not TEXT.search(q):
        return None
    mode=EXTREME.search(q).group(1).lower()
    direction=("Received" if re.search(r"\b(received|got|sent me|from)\b",q,re.I)
               else "Sent" if re.search(r"\b(i(?:'ve| have)? sent|i sent|sent to|i wrote|written by me)\b",q,re.I)
               else "Either")
    metric="words" if re.search(r"\b(words|word count)\b",q,re.I) else "characters"
    match=NAME.search(q)
    contact=match.group(1).strip(" .!?") if match else None
    if contact and contact.casefold() in ("me","you","everyone","anyone"):
        contact=None
    return dict(mode=mode,direction=direction,metric=metric,contact=contact)

def extrema_answer(rest,q,contact,tz,intent):
    target=contact or intent["contact"]
    if not target:
        return _empty("Please tell me which contact you mean, for example: 'What's the longest message I've received from Camden?'")
    start,end,period=statistics_dates(q,tz)
    data=rest("rpc/mm_message_extrema","POST",{
        "p_contact":target,"p_direction":intent["direction"],"p_mode":intent["mode"],
        "p_metric":intent["metric"],"p_start":start,"p_end":end
    })
    if not isinstance(data,dict) or not isinstance(data.get("candidates"),list):
        raise TypeError("Unexpected extrema response")
    rows=data["candidates"]
    ambiguous=int(data.get("ambiguous_threads") or 0)
    unknown=int(data.get("unclassified_matching") or 0)
    if not rows:
        return _empty(f"I couldn't verify any one-to-one messages matching {target} for {period}. Unclassified messages are excluded, so this doesn't prove no message exists.")
    if int(data.get("candidate_count") or len(rows)) != 1:
        names=", ".join(str(r.get("display_name") or r.get("conversation") or "Unknown contact") for r in rows[:12])
        return _empty("Several separately identified contacts match "+target+": "+names+". Please use a full name or verified phone number; I won't combine them or choose one.")
    row=rows[0]
    from server.ai.ai_answers import label_evidence
    source=label_evidence([{
        "guid":row["guid"],"timestamp":row.get("timestamp"),
        "direction":row.get("direction"),"sender":row.get("sender") or "",
        "contact_name":row.get("contact_name") or "",
        "conversation":row.get("conversation") or "",
        "body":str(row.get("body") or "")[:700]
    }],tz)
    text=str(row.get("body") or "")
    excerpt=text[:700]+("…" if len(text)>700 else "")
    count=int(row.get(intent["metric"]) or 0)
    label=row.get("display_name") or target
    direction=("you received" if row.get("direction")=="Received" else "you sent")
    answer=(f"The {intent['mode']} stored one-to-one message {direction} with {label} ({period}) "
            f"was on {source[0]['local_time']} ({count:,} {intent['metric']}): "
            f"“{excerpt}” [M1]")
    if ambiguous or unknown:
        answer+=" This is the longest/shortest among verified direct messages only."
        if ambiguous:answer+=f" {ambiguous} ambiguous chat(s) were excluded."
        if unknown:answer+=f" {unknown} unclassified message(s) were excluded."
    return {"answer":answer,"sources":source,"insufficient_evidence":bool(ambiguous or unknown),
            "retrieval_mode":"extrema","context_count":1}

def _empty(answer):
    return {"answer":answer,"sources":[],"insufficient_evidence":True,
            "retrieval_mode":"extrema","context_count":0}
