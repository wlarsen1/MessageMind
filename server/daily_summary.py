"""Select messages for an explicit local-day recap."""

import re
from urllib.parse import urlencode

from server.activity_router import bounds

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
