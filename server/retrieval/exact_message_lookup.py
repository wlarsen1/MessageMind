"""Exact dated listings and named-group endpoints, shared by routing and AI plans."""
import re
from urllib.parse import urlencode

from server.retrieval.activity_router import bounds, fetch_message_metadata, fetch_message_sources
from server.planning.retrieval_planner import RetrievalPlan

DAY = r"(?:today|yesterday|on (?:20\d{2}-\d{2}-\d{2}|[a-z]+ \d{1,2}(?:,? 20\d{2})?))"
DATED = re.compile(
    rf"(?:what (?:messages|texts) (?:did i (?:get|receive)|were sent to me)|"
    rf"(?:show|list|give)(?: me)? (?:the |my )?(?:messages|texts)(?: i received| sent to me)?) "
    rf"(?P<day>{DAY})", re.I,
)
GROUP = re.compile(
    r"(?:what (?:is|was)|show me|find|show) (?:the )?"
    r"(?P<mode>first|earliest|oldest|last|latest|newest|most recent) (?:message|text) "
    r"(?:from|in|of) (?:the )?group (?:chat|conversation)(?: named| called)? "
    r"(?P<name>.+)", re.I,
)
EXACT_SCOPES = {"day_received", "day_all", "group_first", "group_last"}


def parse_exact_lookup(question):
    text = " ".join(question.split()).rstrip(".?!")
    match = DATED.fullmatch(text)
    if match:
        received = bool(re.search(r"\b(?:get|receive|received|sent to me)\b", text, re.I))
        return RetrievalPlan("day_received" if received else "day_all", "", match["day"])
    match = GROUP.fullmatch(text)
    if match:
        name = match["name"].strip().strip("\"'")
        if 1 <= len(name) <= 100:
            first = match["mode"].casefold() in {"first", "earliest", "oldest"}
            return RetrievalPlan("group_first" if first else "group_last", name)
    return None


def _result(answer, sources=(), incomplete=False, **metadata):
    return dict(answer=answer, sources=list(sources), insufficient_evidence=incomplete,
                retrieval_mode="exact_messages", context_count=len(sources),
                insights=[dict(text=re.sub(r"\s*\[M\d+\]", "", answer),
                               source_ids=[source["ref"] for source in sources])],
                **metadata)


def _literal_pattern(value):
    # PostgREST's ilike treats both SQL wildcards and * as pattern syntax.
    return re.sub(r"([\\%_*])", r"\\\1", value)


def dated_messages_answer(rest, plan, tz):
    start, end, label = bounds(plan.topic, tz)
    rows = fetch_message_metadata(rest, start, end)
    if plan.scope == "day_received":
        rows = [row for row in rows if row.get("direction") == "Received"]
    description = "received messages" if plan.scope == "day_received" else "messages"
    if not rows:
        return _result(f"No {description} were found in your synced data for {label}.",
                       incomplete=True, matched_count=0)
    sources = fetch_message_sources(rest, rows, tz)
    if not sources:
        raise ValueError("Dated messages could not be loaded for citation")
    answer = f"Your synced data contains {len(rows):,} {description} for {label}."
    answer += f" Showing the first {len(sources)} in chronological order."
    result = _result(answer, sources, matched_count=len(rows), displayed_count=len(sources))
    result["insights"] = [dict(text=answer, source_ids=[])]
    for source in sources:
        result["insights"].append(dict(
            text=f"{source['local_time']} · {source.get('conversation') or 'Unnamed conversation'}: “{source['body']}”",
            source_ids=[source["ref"]],
        ))
    return result


def group_endpoint_answer(rest, plan, tz):
    # Read identity metadata for the complete exact-label population before
    # choosing a thread. A relevance sample cannot establish uniqueness.
    matches = []
    for offset in range(0, 50000, 500):
        params = dict(select="guid,chat_guid,conversation", chat_kind="eq.group",
                      conversation="ilike." + _literal_pattern(plan.person),
                      order="guid.asc", limit=500, offset=offset)
        page = rest("messages?" + urlencode(params))
        if not isinstance(page, list):
            raise TypeError("Unexpected group identity response")
        matches.extend(page)
        if len(page) < 500:
            break
    else:
        raise ValueError("Too many matching group messages. Narrow the group selection.")
    if not matches:
        return _result(f"I couldn't find a synced group chat named {plan.person}.", incomplete=True)
    identities = {row["chat_guid"] for row in matches if row.get("chat_guid")}
    if len(identities) > 1:
        return _result(f"Several different group chats are named {plan.person}. "
                       "Please give this thread a unique name and sync it before asking again.",
                       incomplete=True, matching_threads=len(identities))
    order = "asc" if plan.scope == "group_first" else "desc"
    params = dict(select="guid,timestamp,direction,sender,contact_name,conversation,body",
                  chat_kind="eq.group", order=f"timestamp.{order},guid.{order}", limit=1)
    legacy = any(not row.get("chat_guid") for row in matches)
    if identities and not legacy:
        params["chat_guid"] = "eq." + next(iter(identities))
    else:
        params["conversation"] = "ilike." + _literal_pattern(plan.person)
    rows = rest("messages?" + urlencode(params))
    if not isinstance(rows, list) or len(rows) != 1:
        raise ValueError("The selected group message is no longer available")
    from server.ai.ai_answers import label_evidence
    row = dict(rows[0], body=str(rows[0].get("body") or "")[:700])
    sources = label_evidence([row], tz)
    endpoint = "earliest" if order == "asc" else "latest"
    answer = (f"The {endpoint} synced message for {plan.person} was "
              f"{sources[0]['local_time']}: “{row['body']}” [M1].")
    if legacy:
        answer += (" Some matching records lack stable chat IDs. This result is for the stored "
                   "group name. Separate older threads with that name cannot yet be distinguished.")
    return _result(answer, sources, incomplete=legacy)


def exact_message_answer(rest, plan, tz):
    if plan.scope.startswith("day_"):
        return dated_messages_answer(rest, plan, tz)
    return group_endpoint_answer(rest, plan, tz)
