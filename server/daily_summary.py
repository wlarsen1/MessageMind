"""Select incoming messages for an explicit local-day recap."""

import re
from urllib.parse import urlencode

from server.activity_router import bounds

_DAILY_SUMMARY = re.compile(
    r"(?:summari[sz]e|(?:give|show) me (?:a )?(?:summary|recap) of) "
    r"(?:the |my )?(?:incoming (?:messages|texts)|"
    r"(?:messages|texts) (?:sent to me|i received)) "
    r"(today|yesterday|on (?:20\d{2}-\d{2}-\d{2}|"
    r"[a-z]+ \d{1,2}(?:,? 20\d{2})?))",
    re.IGNORECASE,
)


def daily_summary_day(question):
    match = _DAILY_SUMMARY.fullmatch(" ".join(question.split()).rstrip(".?!"))
    return match[1].lower() if match else None


class InvalidSummaryDate(ValueError):
    """The requested calendar day does not exist."""


def select_incoming_messages(rest, day, tz):
    try:
        start, end, label = bounds(day, tz)
    except ValueError as exc:
        raise InvalidSummaryDate("Please use a valid calendar date.") from exc
    query = urlencode({
        "select": "guid,timestamp,direction,sender,contact_name,conversation,body",
        "direction": "eq.Received",
        "and": f"(timestamp.gte.{start},timestamp.lt.{end})",
        "order": "timestamp.desc,guid.desc",
        "limit": 7,
    })
    rows = rest("messages?" + query)
    if not isinstance(rows, list):
        raise ValueError("Unexpected daily summary lookup response")
    return rows, label
