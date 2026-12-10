"""Select synced messages for local-day recaps and random lookups."""

import re
from random import choice
from urllib.parse import urlencode

from server.retrieval.activity_router import bounds, fetch_message_metadata, fetch_message_sources

_DAILY_SUMMARY = re.compile(
    r"(?:summari[sz]e|(?:give|show) me (?:a )?(?:summary|recap) of) "
    r"(?:the |my )?(?P<scope>incoming (?:messages|texts)|"
    r"(?:messages|texts)(?: sent to me| i received)?) "
    r"(?:(?:from )?(?P<relative>today|yesterday)|"
    r"(?:on|from) (?P<date>20\d{2}-\d{2}-\d{2}|"
    r"[a-z]+ \d{1,2}(?:,? 20\d{2})?))",
    re.IGNORECASE,
)


def parse_daily_summary(question):
    match = _DAILY_SUMMARY.fullmatch(" ".join(question.split()).rstrip(".?!"))
    if not match:
        return None
    incoming_only = match["scope"].lower() not in {"messages", "texts"}
    day = match["relative"] or f'on {match["date"]}'
    return day.lower(), incoming_only


class InvalidSummaryDate(ValueError):
    """The requested calendar day does not exist."""


def select_daily_messages(rest, day, tz, *, incoming_only):
    try:
        start, end, label = bounds(day, tz)
    except ValueError as exc:
        raise InvalidSummaryDate("Please use a valid calendar date.") from exc
    filters = {
        "select": "guid,timestamp,direction,sender,contact_name,conversation,body",
        "and": f"(timestamp.gte.{start},timestamp.lt.{end})",
        "order": "timestamp.desc,guid.desc",
        "limit": 7,
    }
    if incoming_only:
        filters["direction"] = "eq.Received"
    rows = rest("messages?" + urlencode(filters))
    if not isinstance(rows, list):
        raise ValueError("Unexpected daily summary lookup response")
    return rows, label


_RANDOM_MESSAGE = re.compile(
    r"(?:(?:please )?(?:send|show|give|find|get) me |(?:pick|show|find|give|get) )?"
    r"(?:a |one )?random (?:message|text|imessage) "
    r"(?:(?:from )?(?P<relative>today|yesterday)|"
    r"(?:on|from) (?P<date>20\d{2}-\d{2}-\d{2}|[a-z]+ \d{1,2}(?:,? 20\d{2})?))",
    re.IGNORECASE,
)


def parse_random_message(question):
    match = _RANDOM_MESSAGE.fullmatch(" ".join(question.split()).rstrip(".?!"))
    if match:
        return (match["relative"] or f'on {match["date"]}').lower()
    return None


def random_message_answer(rest, day, tz):
    try:
        start, end, label = bounds(day, tz)
    except ValueError as exc:
        raise InvalidSummaryDate("Please use a valid calendar date.") from exc
    rows = fetch_message_metadata(rest, start, end)
    if not rows:
        return {"answer": f"No messages were found in your synced data for {label}.",
                "sources": [], "insufficient_evidence": True, "retrieval_mode": "random_message"}

    sources = fetch_message_sources(rest, [choice(rows)], tz)
    if not sources:
        raise ValueError("The selected message is no longer available")
    return {"answer": f"Here’s a random message from {label}.",
            "sources": sources, "insufficient_evidence": False, "retrieval_mode": "random_message"}
