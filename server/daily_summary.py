"""Select incoming messages for an explicit local-day recap."""

import re
from urllib.parse import urlencode

from server.activity_router import bounds

_DAILY_SUMMARY = re.compile(
    r"(?:summari[sz]e|(?:give|show) me (?:a )?(?:summary|recap) of) "
    r"(?:the |my )?(?:incoming (?:messages|texts)|"
    r"(?:messages|texts) (?:sent to me|i received)) (today|yesterday)",
    re.IGNORECASE,
)


def daily_summary_day(question):
    match = _DAILY_SUMMARY.fullmatch(" ".join(question.split()).rstrip(".?!"))
    return match[1].lower() if match else None


def select_incoming_messages(rest, day, tz):
    start, end, label = bounds(day, tz)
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
