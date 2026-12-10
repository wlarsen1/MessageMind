"""Exact newest-message database lookup (no retrieval sample or OpenAI call).

Global requests use the timestamp index on public.messages directly.
Named outgoing / one-to-one requests require verified chat membership,
and reject ambiguous contact identities rather than guessing.
"""
import re
from urllib.parse import urlencode

NEW_INTENTS = frozenset({
    "latest_any", "latest_sent", "latest_global_received",
    "latest_direct_any", "latest_direct_sent", "latest_global_direct_received",
})

def _response(answer, sources=None, insufficient=True, choices=None):
    output={"answer":answer, "sources":sources or [],
            "insufficient_evidence":insufficient,
            "retrieval_mode":"chronological", "context_count":len(sources or [])}
    if choices:output["contact_choices"]=choices
    return output

def newest_answer(rest, question, name, tz, selected_guid, intent):
    if intent not in NEW_INTENTS:
        raise ValueError("Unknown newest-message intent")
    if not name and re.search(r"\b(?:to|with)\s+(?:her|him|them|someone|that\s+person)\b", question, re.I):
        return _response("Please name the person you mean so I don't return an unrelated latest message.")
    from server.ai.ai_answers import label_evidence
    from server.retrieval.chronological_router import canonical_sender, unique_contact_candidates, contact_choices

    direct=intent in {"latest_direct_any","latest_direct_sent","latest_global_direct_received"}
    direction=("Sent" if intent in {"latest_sent","latest_direct_sent"} else
               "Received" if intent in {"latest_global_received","latest_global_direct_received"} else
               "Either")
    if name:
        # Recipient lookup is only safe using actual verified 1:1 membership,
        # since outgoing sender="Me" does not identify the recipient.
        rows=rest("rpc/mm_latest_direct_candidates","POST",{
            "p_contact":name,"p_direction":direction
        }) or []
        # Fail closed if an older/stale SQL function returns group candidates.
        rows=[r for r in rows if isinstance(r,dict) and
              str(r.get("identity_key") or "").startswith("verified-direct:")]
        rows=unique_contact_candidates(rows,direct=True)
        if not rows:
            return _response(
                f"I couldn't verify a one-to-one message with {name} in the synchronized database. "
                "Group and unclassified chats are excluded; check your chat-kind backfill.")
        if selected_guid is not None:
            matches=[r for r in rows if r.get("guid")==selected_guid]
            if len(matches)!=1:
                return _response("That contact selection is no longer valid. Please choose from the displayed contacts.",
                                 choices=contact_choices(rows))
            row=matches[0]
        elif len(rows)>1:
            return _response("I found several matching contact identities. Choose the person you mean:",
                             choices=contact_choices(rows))
        else:
            row=rows[0]
        direct=True
    else:
        if selected_guid is not None:
            return _response("Contact selection requires a named person.")
        filters={
            "select":"guid,timestamp,direction,sender,contact_name,conversation,body,chat_kind",
            "order":"timestamp.desc,guid.desc","limit":"1"
        }
        if direction!="Either":filters["direction"]="eq."+direction
        if direct:filters["chat_kind"]="eq.direct"
        rows=rest("messages?"+urlencode(filters)) or []
        if not isinstance(rows,list):
            raise TypeError("Unexpected recent message response")
        if not rows:
            suffix=("verified one-to-one " if direct else "")
            return _response("No "+suffix+"messages matching that direction are stored in MessageMind. "
                             "If you expect messages, check syncing and chat-kind classification.")
        row=rows[0]
        if direct and row.get("chat_kind")!="direct":
            raise ValueError("Unverified message returned for direct lookup")

    source=label_evidence([{
        "guid":row["guid"],"timestamp":row.get("timestamp"),
        "direction":row.get("direction"),"sender":str(row.get("sender") or ""),
        "contact_name":str(row.get("contact_name") or ""),
        "conversation":str(row.get("conversation") or ""),
        "body":str(row.get("body") or "")[:700]
    }],tz)
    # Prefer resolved names to numeric identifiers, but preserve group titles.
    conversation=str(row.get("conversation") or "").strip()
    contact_name=str(row.get("contact_name") or "").strip()
    is_group=(row.get("chat_kind")=="group" or conversation.casefold().startswith("group:"))
    numeric_label=bool(re.fullmatch(r"[+\d\s().-]+", conversation))
    label=(conversation if is_group else
           contact_name if contact_name and (numeric_label or not conversation)
           else conversation or contact_name or row.get("sender") or name
           or "an unknown conversation")
    when=source[0]["local_time"]
    body=str(row.get("body") or "")
    preview=("“"+body[:700]+("…" if len(body)>700 else "")+"”"
             if body.strip() else "(No readable text was saved.)")
    sent=row.get("direction")=="Sent"
    who="you sent" if sent else "you received"
    if name:
        intro=f"The newest verified one-to-one message {who} with {label}"
    elif direct:
        intro=f"Your newest verified one-to-one message ({who}) in {label}"
    else:
        intro=f"Your newest stored message ({who}) in {label}"
    explanation=(" Group chats and unclassified conversations are excluded."
                 if direct else " This includes group chats when they are the newest.")
    answer=f"{intro} was on {when}: {preview} [M1]"+explanation
    return _response(answer,source,insufficient=False)
