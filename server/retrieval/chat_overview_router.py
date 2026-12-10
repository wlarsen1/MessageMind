"""Exact personal-chat existence, counts, and lists without AI/semantic search.

Only independently verified one-to-one identities count as people. The
database reads synchronized message metadata (never message body).
"""
import re
from datetime import datetime

_DATE_FILTER = re.compile(
    r"\b(today|yesterday|tomorrow|this\s+(?:week|month|year)|"
    r"last\s+(?:week|month|year|night)|(?:in|on|during|since|before|after)\s+"
    r"(?:20\d{2}|\w+\s+\d{1,2}))\b",re.I
)
_GROUP = re.compile(r"\bgroup\s+chats?\b",re.I)
_PERSONAL = re.compile(r"\b(personal|private|direct|one[ -]?on[ -]?one)\b",re.I)
_NAME = r"([A-Za-z][A-Za-z0-9 ._'()/-]{0,90}|\+?[0-9][0-9 ()+.-]{8,22})"

def _target(value):
    """Extract a contact name/number without swallowing question modifiers."""
    value=re.sub(r"\s+(?:ever|before|at all|recently)\s*$","",value,flags=re.I)
    value=value.strip(" \t\n.?!")
    if not 1<=len(value)<=100 or value.casefold() in {
        "me","you","him","her","them","us","someone","anyone","everyone",
        "the most","anybody","yesterday","today","myself"
    }:
        return None
    return value

def route_chat_overview(question):
    """Narrow routing. Dated, superlative, and message-content queries remain elsewhere."""
    q=str(question or "").strip().rstrip("?!.").strip()
    if _DATE_FILTER.search(q):
        return None
    if re.search(r"\b(?:most|longest|shortest|latest|last\s+(?:text|message)|"
                 r"said|say|about|discuss(?:ed)?|why)\b",q,re.I):
        return None

    # Global listing/counting. A group chat is never counted as a person.
    if re.fullmatch(
        r"(?:who\s+(?:have|did|do)\s+i\s+"
        r"(?:ever\s+)?(?:text(?:ed)?|message(?:d)?|chat(?:ted)?|"
        r"exchange(?:d)?\s+(?:texts?|messages?)\s+with|talk(?:ed)?\s+to)"
        r"(?:\s+with)?|(?:list|show)\s+(?:all\s+)?(?:the\s+)?"
        r"(?:people|contacts)\s+(?:i\s+have\s+)?(?:texted|messaged|chatted\s+with))",
        q,re.I
    ):
        direction="sent" if re.search(r"\b(?:text|texted|message|messaged)\b",q,re.I) and not re.search(r"\bexchang(?:e|ed)\b",q,re.I) else "total"
        return {"kind":"list_people","direction":direction}
    m=re.fullmatch(
        r"how\s+many\s+(?:(personal|private|direct|one[ -]?on[ -]?one|group)\s+)?"
        r"(chats?|conversations?|threads?)\s+"
        r"(?:do\s+i\s+have|have\s+i\s+had|are\s+(?:there|in\s+my\s+messages))",
        q,re.I
    )
    if m:
        qualifier=(m.group(1) or "").casefold()
        return {"kind":"count_chats","scope":(
            "group" if qualifier=="group" else "personal" if qualifier else "all")}
    if re.fullmatch(
        r"how\s+many\s+(?:different\s+|distinct\s+)?"
        r"(?:people|contacts)\s+(?:have|did|do)\s+i\s+"
        r"(?:ever\s+)?(?:text(?:ed)?|message(?:d)?|talk(?:ed)?\s+to)",
        q,re.I
    ):
        return {"kind":"count_people","direction":"sent" if re.search(r"\b(?:text|texted|message|messaged)\b",q,re.I) else "total"}

    # Personal-chat existence (explicit group-chat queries are not supported here).
    if _GROUP.search(q):
        return None
    templates=[
        rf"(?:do|did)\s+i\s+(?:already\s+)?have\s+(?:a\s+)?"
        rf"(?:(?:personal|private|direct|one[ -]?on[ -]?one)\s+)?"
        rf"(?:text\s+)?(?:chat|conversation|thread)\s+(?:with|to)\s+{_NAME}",
        rf"(?:is|was)\s+there\s+(?:a\s+)?"
        rf"(?:(?:personal|private|direct|one[ -]?on[ -]?one)\s+)?"
        rf"(?:chat|conversation|thread)\s+(?:with|to)\s+{_NAME}",
        rf"(?:have|did|do)\s+i\s+(?:ever\s+)?"
        rf"(?:text(?:ed)?|message(?:d)?|chat(?:ted)?\s+with|"
        rf"talk(?:ed)?\s+to)\s+{_NAME}",
        rf"have\s+i\s+(?:ever\s+)?(?:sent\s+(?:a\s+)?(?:text|message)\s+to|"
        rf"received\s+(?:a\s+)?(?:text|message)\s+from)\s+{_NAME}",
        rf"(?:has|did)\s+{_NAME}\s+(?:ever\s+)?"
        rf"(?:text(?:ed)?|message(?:d)?)\s+me",
    ]
    for index,template in enumerate(templates):
        m=re.fullmatch(template,q,re.I)
        if not m:continue
        value=_target(m.group(1))
        if not value:return None
        if index==2:
            direction=("sent" if re.search(r"\b(?:text|texted|message|messaged)\b",q,re.I)
                       else "total")
        elif index==3:
            direction="received" if re.search(r"\breceived\b",q,re.I) else "sent"
        elif index==4:
            direction="received"
        else:
            direction="total"
        return {"kind":"presence","contact":value,"direction":direction}
    return None

def _stamp(value,tz):
    if not value:return "date unavailable"
    try:
        dt=datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if dt.tzinfo is not None:dt=dt.astimezone(tz)
        return dt.strftime("%b %d, %Y, %I:%M %p %Z")
    except (ValueError,TypeError,OverflowError):
        return "date unavailable"

def _count(value):
    number=int(value or 0)
    if number<0:raise ValueError("Invalid conversation count")
    return number

def _answer(answer,result=None,missing=False):
    return {
        "answer":answer,
        "sources":[],
        "insufficient_evidence":missing,
        "retrieval_mode":"chat_overview",
        "context_count":0,
        "chat_overview":result or {}
    }

def chat_overview_answer(rest,intent,resolved,tz):
    kind=intent["kind"]
    # Only an independently verified address can be used as a person key.
    key=None
    if kind=="presence":
        if resolved is None or not str(resolved.get("address") or "").startswith(("phone:","email:")):
            name=intent["contact"]
            return _answer(
                f"I couldn't verify a personal one-to-one text conversation with {name} "
                "in the synchronized contact directory. This isn't proof none exists: "
                "unsynced, unclassified, group-only, or unrecognized contact names "
                "won't appear in these verified one-to-one results.",
                missing=True)
        key=resolved["address"]

    direction=(intent.get("direction","total") if kind in ("list_people","count_people")
               else "total")
    result=rest("rpc/mm_direct_chat_overview","POST",{
        "p_identity":key,
        "p_direction":direction,
        "p_limit":20 if kind=="list_people" else 1
    })
    required={"contacts","identity_count","sent_identity_count",
              "received_identity_count","direct_conversation_count",
              "group_conversation_count","ambiguous_direct_labels",
              "unverified_direct_labels","unclassified_message_count"}
    if (not isinstance(result,dict)
        or not isinstance(result.get("contacts"),list)
        or not required.issubset(result)):
        raise TypeError("Incomplete direct-chat lookup result")
    contacts=result["contacts"]
    if len(contacts)>(20 if kind=="list_people" else 1):
        raise ValueError("Unexpected conversation result count")
    ids=_count(result.get("identity_count"))
    sent_ids=_count(result.get("sent_identity_count"))
    received_ids=_count(result.get("received_identity_count"))
    selected_ids=sent_ids if direction=="sent" else received_ids if direction=="received" else ids
    direct=_count(result.get("direct_conversation_count"))
    groups=_count(result.get("group_conversation_count"))
    ambiguous=_count(result.get("ambiguous_direct_labels"))
    unverified=_count(result.get("unverified_direct_labels"))
    unclassified=_count(result.get("unclassified_message_count"))
    note=(" Counts reflect synchronized message records and distinct stored "
          "conversation labels, not necessarily unique Apple chat IDs.")
    if ambiguous or unverified or unclassified:
        note+=(f" Excluded: {ambiguous} ambiguous direct labels, "
               f"{unverified} direct labels without a verified received sender, "
               f"and {unclassified} unclassified messages.")

    if kind=="presence":
        selected=[r for r in contacts if r.get("identity_key")==key]
        if len(selected)>1:raise ValueError("Multiple records for one verified identity")
        label=str(resolved["name"])
        if not selected:
            return _answer(
                f"I couldn't confirm a stored personal chat with {label}. "
                "A matching saved contact is not itself proof of an eligible "
                "one-to-one conversation, and some records may be incomplete." +note,
                {"identity_count":ids,"ambiguous_direct_labels":ambiguous},
                missing=True)
        row=selected[0]
        sent=_count(row.get("sent"));received=_count(row.get("received"))
        total=_count(row.get("total"))
        if sent+received!=total:raise ValueError("Inconsistent direct message counts")
        direction=intent.get("direction","total")
        matched=sent if direction=="sent" else received if direction=="received" else total
        if matched:
            if direction=="sent":
                fact=f"Yes. You sent {sent:,} text message(s) to {label}"
                latest=row.get("last_sent_at")
            elif direction=="received":
                fact=f"Yes. You received {received:,} text message(s) from {label}"
                latest=row.get("last_received_at")
            else:
                fact=f"Yes. You have a verified personal one-to-one text conversation with {label}"
                latest=row.get("last_at")
            answer=(fact+f". There are {total:,} stored messages in that chat identity "
                    f"({sent:,} sent and {received:,} received), across "
                    f"{_count(row.get('thread_count'))} stored conversation label(s). "
                    f"Most recent relevant message: {_stamp(latest,tz)}."+note)
            return _answer(answer,{"total":total,"sent":sent,"received":received,
                "latest_timestamp":latest,"identity_count":ids})
        direction_label="sent" if direction=="sent" else "received"
        answer=(f"I found a verified one-to-one chat with {label}, including "
                f"{sent:,} sent and {received:,} received messages, but no "
                f"{direction_label} message in your synchronized records. "
                "That doesn't prove an unsynced message doesn't exist."+note)
        return _answer(answer,{"total":total,"sent":sent,"received":received},
                       missing=True)

    if kind=="list_people":
        shown=[]
        for row in contacts:
            label=str(row.get("label") or "Unnamed contact")[:150]
            shown.append(f"{label} ({_count(row.get('total')):,} messages)")
        if not contacts:
            answer=("I couldn't verify any one-to-one contacts you sent messages to."
                    if direction=="sent" else
                    "I couldn't verify any one-to-one chat identities in the stored records.")
        else:
            answer=(f"You have stored personal texts with {selected_ids:,} verified chat "
                    f"identit{'y' if selected_ids==1 else 'ies'}. "
                    +"Here are the most recently active contacts: "
                    +"; ".join(shown)+".")
            if selected_ids>len(contacts):
                answer+=f" Showing {len(contacts)} of {selected_ids:,}."
        answer+=f" Group chats ({groups:,} distinct labels) are not counted as people."+note
    elif kind=="count_people":
        descriptor=("you've sent messages to" if direction=="sent" else
                    "you've received messages from" if direction=="received" else
                    "you've exchanged messages with")
        label="identity" if selected_ids==1 else "identities"
        answer=(f"You have {selected_ids:,} verified one-to-one chat {label} "
                f"{descriptor} in your synchronized MessageMind records. "
                "This counts independently verified addresses, not necessarily "
                f"unique human beings. Group chats ({groups:,} distinct labels) "
                "are excluded."+note)
    else:
        scope=intent["scope"]
        if scope=="group":
            answer=f"You have {groups:,} stored group-chat label(s)."
        elif scope=="personal":
            answer=(f"You have {direct:,} verified personal-chat label(s) "
                    f"across {ids:,} verified one-to-one identities.")
        else:
            answer=(f"You have {direct+groups:,} verified/labeled conversations: "
                    f"{direct:,} personal-chat label(s) and {groups:,} group-chat label(s). "
                    "Unverified and unclassified chats are not included.")
        answer+=note
    return _answer(answer,{
        "identity_count":ids,"direct_conversation_count":direct,
        "group_conversation_count":groups,
        "ambiguous_direct_labels":ambiguous,
        "unverified_direct_labels":unverified,
        "unclassified_message_count":unclassified
    },missing=bool(ambiguous or unverified or unclassified))
