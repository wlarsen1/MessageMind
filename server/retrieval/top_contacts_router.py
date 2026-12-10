"""Exact one-to-one message rankings and explanations. No OpenAI calls.

Words like "talk" mean texting activity ONLY, not calls or in-person talks.
A result is ranked by all synchronized messages for verified direct contacts,
never by a short set of AI-retrieved excerpts. Background date filters are
never inherited for a new question; explanation re-queries prior question.
"""
import re
from server.retrieval.statistics_router import statistics_dates

EXPLAIN = re.compile(
    r"^(?:how\s+(?:did\s+(?:i|you)\s+get|were|was|did\s+you\s+calculate)"
    r"\s+(?:these|those|the|my|your|this)?\s*(?:results?|rankings?|numbers?|counts?|answer)"
    r"|how\s+(?:did\s+you|were\s+these)\s+(?:work\s+out|calculate|rank)\s+"
    r"(?:these|those|the|my|your|this)?\s*(?:results?|rankings?|numbers?|counts?|answer)"
    r"|why\s+(?:are|were)\s+(?:these|those|the)\s+(?:results?|rankings?)"
    r"|how\s+was\s+(?:that|it)\s+calculated"
    r"|how\s+did\s+you\s+calculate\s+(?:that|it|this)"
    r"|where\s+did\s+(?:these|those|the)\s+(?:numbers?|results?)\s+come\s+from)"
    r"\s*[?!.]*$",re.I
)
TOP = re.compile(
    r"\b(?:"
    r"who\s+(?:do|did|have)\s+i\s+(?:(?:ever|usually)\s+)?"
    r"(?:talk\s+to|text|texted|message|messaged|chat\s+with|"
    r"communicate\s+with|exchange\s+(?:texts?|messages?)\s+with)"
    r"|who\s+(?:texts?|messages?)\s+me"
    r"|(?:which|what)\s+(?:contacts?|people|persons|friends)\s+"
    r"(?:do|did|have)\s+i\s+(?:text|texted|message|messaged)"
    r"|(?:top|most\s+texted)\s+(?:\d+\s+)?(?:contacts?|people|friends)"
    r"|who\s+have\s+i\s+(?:sent|received)\s+(?:the\s+)?most\s+(?:texts?|messages?)\s+(?:to|from)?"
    r")\b",re.I
)
SUPERLATIVE = re.compile(
    r"\b(?:the\s+most|most\s+(?:often|frequently|messages|texts)|"
    r"highest\s+(?:number|count)|most\s+texted|top\s+\d+|top\s+contacts?|most(?=[?!.\s]*$))\b",re.I
)
SENT = re.compile(
    r"\b(?:i\s+(?:send|sent|text|texted|message|messaged)\s+(?:to)?|"
    r"(?:do|did|have)\s+i\s+(?:send|sent|text|texted|message|messaged)|"
    r"i\s+(?:have\s+)?sent)\b",re.I
)
RECEIVED = re.compile(
    r"\b(?:receive|received|from|who\s+(?:texts?|messages?)\s+me|"
    r"(?:sends?|sent)\s+me)\b",re.I
)
DATES = re.compile(
    r"\b(?:today|yesterday|this\s+(?:week|month|year)|last\s+(?:week|month|year)|"
    r"(?:in|during|for)\s+(?:20\d{2}|"
    r"january|february|march|april|may|june|july|august|september|"
    r"october|november|december))\b",re.I
)
EXCLUDE_SCOPES = re.compile(r"\b(?:group\s+chats?|calls?|in\s+person|face\s+to\s+face)\b",re.I)

def route_top_contacts(question):
    """A deliberately narrow superlative: no content/sentiment questions."""
    q=str(question or "").strip()
    if not TOP.search(q) or not SUPERLATIVE.search(q):
        return None
    if EXCLUDE_SCOPES.search(q):
        return None
    if re.search(r"\b(?:what\s+did|what\s+was\s+said|about|discuss|why\s+did)\b",q,re.I):
        return None
    received=bool(RECEIVED.search(q))
    sent=bool(SENT.search(q))
    if re.search(r"\b(?:back\s+and\s+forth|exchang(?:e|ed)|both\s+(?:ways|directions))\b",q,re.I):
        direction="total"
    elif received and not sent:
        direction="received"
    elif sent and not received:
        direction="sent"
    else:
        direction="total"
    return {"direction":direction}

def is_calculation_followup(question):
    return bool(EXPLAIN.fullmatch(str(question or "").strip()))

def _integer(value,description):
    if isinstance(value,bool):
        raise ValueError("Invalid "+description)
    out=int(value)
    if out<0 or out>1000000000:
        raise ValueError("Invalid "+description)
    return out

def top_contacts_answer(rest,question,tz,intent,explain=False):
    start,end,period=statistics_dates(question,tz)
    direction=intent["direction"]
    if direction not in ("total","sent","received"):
        raise ValueError("Invalid message ranking metric")
    result=rest("rpc/mm_top_direct_contacts","POST",{
        "p_direction":direction,"p_start":start,"p_end":end,"p_limit":10
    })
    required={
        "ranked_contacts","direction","total_qualifying_contacts",
        "total_qualifying_messages","excluded_ambiguous_labels",
        "excluded_unverified_labels","excluded_unclassified_messages",
        "top_tie_count"
    }
    if (not isinstance(result,dict) or not required.issubset(result)
        or result.get("direction")!=direction
        or not isinstance(result.get("ranked_contacts"),list)):
        raise TypeError("Incomplete exact ranking database response")
    rows=result["ranked_contacts"]
    if len(rows)>10:
        raise ValueError("Invalid ranking length")
    people=_integer(result["total_qualifying_contacts"],"contact count")
    total=_integer(result["total_qualifying_messages"],"message count")
    ambiguous=_integer(result["excluded_ambiguous_labels"],"ambiguous chats")
    unverified=_integer(result["excluded_unverified_labels"],"unverified chats")
    unclassified=_integer(result["excluded_unclassified_messages"],"unclassified chats")
    tied=_integer(result["top_tie_count"],"top tie count")
    if len(rows)>people or (people>0 and not rows) or (people==0 and rows):
        raise ValueError("Inconsistent ranking counts")
    verified=[]
    for item in rows:
        if not isinstance(item,dict):raise TypeError("Invalid contact summary")
        s=_integer(item.get("sent"),"sent count")
        r=_integer(item.get("received"),"received count")
        t=_integer(item.get("total"),"total count")
        if s+r!=t:
            raise ValueError("Inconsistent sent/received counts")
        metric=t if direction=="total" else s if direction=="sent" else r
        if metric<=0:
            raise ValueError("Ranking includes inactive contact")
        if metric!=_integer(item.get("matching_messages"),"metric count"):
            raise ValueError("Ranking metric mismatch")
        label=str(item.get("label") or "").strip()[:160] or "Unnamed contact"
        verified.append({"name":label,"total":t,"sent":s,"received":r,"count":metric})
    if any(verified[i]["count"]<verified[i+1]["count"] for i in range(len(verified)-1)):
        raise ValueError("Ranking is not sorted")
    count_noun=(
        "sent messages" if direction=="sent" else
        "received messages" if direction=="received" else
        "sent and received messages"
    )
    limits=(f"{people:,} verified one-to-one identities are included. "
            f"{ambiguous:,} ambiguous direct label(s), "
            f"{unverified:,} unverified direct label(s), and "
            f"{unclassified:,} unclassified message(s) were excluded. "
            "Group chats are excluded. Identical contact labels don't automatically "
            "merge different phone numbers, and independent addresses may belong "
            "to the same person. This includes only messages synchronized to "
            "MessageMind, not phone calls or in-person conversations.")
    if not verified:
        answer=("I couldn't identify any verified one-to-one conversations "
                f"to rank for {period}. This doesn't prove you haven't texted anyone. "
                +limits)
    else:
        leader=verified[0]
        opening=(f"Based on exact counts of stored one-to-one texts ({period}), "
                 f"{leader['name']} ranks first with {leader['count']:,} "
                 f"{count_noun}.")
        if tied>1:
            opening=(f"There is a tie for most {count_noun} ({period}) at "
                     f"{leader['count']:,} messages among {tied:,} contacts. "
                     "The list below shows the leading contacts; more may be tied.")
        list_text="; ".join(
            f"{i}. {r['name']}: {r['count']:,} "
            f"({r['sent']:,} sent, {r['received']:,} received)"
            for i,r in enumerate(verified[:10],1)
        )
        if explain:
            opening=("I recalculated the ranking from synchronized Supabase message "
                     "metadata rather than relying on the earlier AI-retrieved sample. "
                     f"The metric is {count_noun}, across {period}. "
                     "For each stored direct-chat label, MessageMind checks that "
                     "received messages identify exactly one sender address. "
                     "It groups verified chat labels by that address, counts sent "
                     "and received message records, then sorts contacts by the "
                     "selected count (highest first). "
                     +opening+" ")
        answer=opening+" Rankings: "+list_text+". "
        if people>len(verified):
            answer+=f"Showing the first {len(verified)} of {people:,} contacts. "
        answer+=limits
    return {
        "answer":answer,"sources":[],"insufficient_evidence":not bool(verified),
        "retrieval_mode":"top_contacts","context_count":0,
        "ranking":{
            "period":period,"metric":direction,
            "candidate_count":people,"counted_messages":total,
            "leaders":verified,
            "tied_for_first":tied,
            "excluded_ambiguous_labels":ambiguous,
            "excluded_unverified_labels":unverified,
            "excluded_unclassified_messages":unclassified,
            "recomputed_from_database":True,
        },
    }

def explanation_for_previous_question(rest,history,tz):
    """Explain verified results by re-reading DB, never trusting browser text."""
    if not history:
        return {
            "answer":"There isn't an earlier answer in this chat to explain. "
                     "Ask a question first, then ask how the result was calculated.",
            "sources":[],"retrieval_mode":"explanation",
            "context_count":0,"insufficient_evidence":True
        }
    prior=history[-1]["question"]
    intent=route_top_contacts(prior)
    if intent:
        outcome=top_contacts_answer(rest,prior,tz,intent,explain=True)
        outcome["retrieval_mode"]="explanation"
        return outcome
    # For other deterministic question types, explain the current method
    # without trusting a client-supplied answer or inventing counts.
    from server.retrieval.statistics_router import route_statistics
    from server.retrieval.chat_overview_router import route_chat_overview
    from server.retrieval.word_mentions_router import route_word_mentions
    from server.retrieval.activity_router import route_activity
    from server.retrieval.chronological_router import route as route_chronological
    from server.retrieval.message_extrema_router import route_extrema
    method=None
    if route_statistics(prior):
        method=("Current message-count questions count the stored direct-message "
                "records. Sent and received are separated, and contact/date "
                "filters are applied. Group and unclassified chats aren't "
                "counted as verified one-to-one people.")
    elif route_chat_overview(prior):
        method=("Current personal-chat existence and totals are calculated "
                "from verified one-to-one sender identities in Supabase, not "
                "an AI similarity sample. Message counts and timestamps "
                "come from synchronized rows.")
    elif route_word_mentions(prior):
        method=("Current word-mention rankings count stored messages "
                "containing the whole word and group by conversation label. "
                "A match is one message, not the number of times the word "
                "appears inside that message.")
    elif route_activity(prior):
        method=("Current date-specific texting activity is computed from "
                "all stored messages in the requested local-calendar time "
                "window, retrieved in pages. Groups are separate from "
                "verified one-to-one identities.")
    elif route_extrema(prior):
        method=("Current longest/shortest-message lookups compare actual "
                "text lengths across stored eligible messages, not selected "
                "AI relevance excerpts.")
    elif route_chronological(prior):
        method=("Current newest/oldest-message lookups use chronological "
                "database ordering with direction and contact filters.")
    if method:
        return {
            "answer":method+" This describes the current calculation method; "
                     "an earlier answer from an older MessageMind version "
                     "may have used a different method. I can't verify its "
                     "specific number from browser history alone. Re-ask "
                     "the original question to verify the current result.",
            "sources":[],"retrieval_mode":"explanation",
            "context_count":0,"insufficient_evidence":True
        }
    return {
        "answer":("That earlier answer wasn't a verified exact contact ranking. "
                  "I can't reconstruct its calculation from the previous answer "
                  "text alone. AI search results can reflect only a limited "
                  "sample, so they shouldn't be treated as a complete count. "
                  "For a reproducible exact ranking, ask 'Who do I talk to "
                  "the most?' and then ask how the result was calculated."),
        "sources":[],"retrieval_mode":"explanation",
        "context_count":0,"insufficient_evidence":True,
    }
