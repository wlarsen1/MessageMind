"""Deterministic date interpretation for MessageMind's common relative-date queries.
Uses the server clock in the browser's requested IANA timezone, never the model's guess.
No dependency on AI or private message content.
"""
import re
from datetime import datetime, date, time, timedelta, timezone
from zoneinfo import ZoneInfo

DAY = timedelta(days=1)
WEEKDAY = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}
WEEK = re.compile(r"\b(this|next|last)\s+week(end)?\b", re.I)
REL = re.compile(r"\b(today|tomorrow|yesterday)\b", re.I)
WEEKEND = re.compile(r"\b(this|coming|next|last)\s+weekend\b", re.I)
WEEKDAY_QUERY = re.compile(
    r"\b(this|next|last)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I
)
ISO_DATE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
PLANS = re.compile(
    r"\b(plans?|planning|scheduled?|appointment|meet(?:ing)?|going|doing|"
    r"happening|dinner|lunch|hang\s*out|game|event|invite|trip|"
    r"party|concert|reservation)\b", re.I
)

def normalize_bounds(start_day, end_day, tz):
    """Return calendar-local inclusive start and exclusive end as UTC ISO strings."""
    return (datetime.combine(start_day, time.min, tzinfo=tz)
            .astimezone(timezone.utc).isoformat(),
            datetime.combine(end_day, time.min, tzinfo=tz)
            .astimezone(timezone.utc).isoformat())

def resolve_dates(question, tz, now_utc=None):
    """Resolve one clear date phrase, or return None for no/ambiguous date.
    The window bounds MESSAGE timestamps, not the date on which an event occurs.
    """
    now = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    today = now.date()
    q = question.lower()
    start = end = None
    label = None

    weekend = WEEKEND.search(q)
    relative = REL.search(q)
    day_phrase = WEEKDAY_QUERY.search(q)
    week = WEEK.search(q)
    iso = ISO_DATE.search(q)
    # Multiple date expressions may refer to separate dates. Avoid guessing.
    candidates = [x for x in (weekend, relative, day_phrase, week, iso) if x]
    if len([x for x in candidates if x is not week or "end" not in x.group(0)]) > 1:
        # Weekend also matches the generic WEEK regex. Treat it as one phrase.
        return None

    if weekend:
        modifier = weekend.group(1).lower()
        monday = today - timedelta(days=today.weekday())
        if modifier == "next":
            monday += timedelta(days=7)
        elif modifier == "last":
            monday -= timedelta(days=7)
        start = monday + timedelta(days=5)
        end = start + timedelta(days=2)
        label = modifier + " weekend"
    elif relative:
        word = relative.group(1).lower()
        start = today + timedelta(days={"yesterday": -1,"today": 0,"tomorrow": 1}[word])
        end = start + DAY
        label = word
    elif day_phrase:
        modifier, name = day_phrase.group(1).lower(), day_phrase.group(2).lower()
        monday = today - timedelta(days=today.weekday())
        if modifier == "next":
            monday += timedelta(days=7)
        elif modifier == "last":
            monday -= timedelta(days=7)
        start = monday + timedelta(days=WEEKDAY[name])
        end = start + DAY
        label = modifier + " " + name
    elif week:
        modifier = week.group(1).lower()
        monday = today - timedelta(days=today.weekday())
        if modifier == "next":
            monday += timedelta(days=7)
        elif modifier == "last":
            monday -= timedelta(days=7)
        start, end = monday, monday + timedelta(days=7)
        label = modifier + " week"
    elif iso:
        try:
            start = date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        except ValueError:
            return None
        end = start + DAY
        label = start.isoformat()
    else:
        return None

    planning = bool(PLANS.search(q))
    # Future arrangements are usually discussed in the recent past. Search that
    # lead-up period rather than messages sent on the event day alone.
    if planning:
        lookback = timedelta(days=21 if start >= today else 7)
        sent_from = start - lookback
    else:
        sent_from = start

    # Do not inspect a future message timestamp. Current server time is trusted.
    lower, upper = normalize_bounds(sent_from, end, tz)
    upper_dt = min(datetime.fromisoformat(upper), now.astimezone(timezone.utc) + timedelta(minutes=1))
    return {
        "label": label,
        "event_start": start.isoformat(),
        "event_end": (end - DAY).isoformat(),
        "query_from": lower,
        "query_to": upper_dt.isoformat(),
        "recent_window_start": sent_from.isoformat(),
        "today": today.isoformat(),
        "timezone": getattr(tz, "key", str(tz)),
        "planning_question": planning
    }
