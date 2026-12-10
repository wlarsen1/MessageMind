"""Bounded calendar arithmetic for source-relative weekday reasoning, not event proof."""
from datetime import date, datetime, timedelta

WEEKDAYS=('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')


def source_calendars(evidence,windows,tz):
    requested=set()
    for window in windows[:12]:
        start=date.fromisoformat(window['start_date']);end=date.fromisoformat(window['end_date'])
        requested.update((start+timedelta(days=i)).weekday() for i in range(min((end-start).days+1,7)))
    if not requested:return []
    output=[]
    for source in list(evidence.values())[:36]:
        try:
            stamp=datetime.fromisoformat(str(source.get('timestamp')).replace('Z','+00:00'))
            if stamp.tzinfo is None:continue
            sent=stamp.astimezone(tz).date()
        except (ValueError,TypeError,OverflowError):continue
        weekdays={}
        for weekday in sorted(requested | {sent.weekday()}):
            upcoming=sent+timedelta(days=(weekday-sent.weekday())%7)
            weekdays[WEEKDAYS[weekday]]=[upcoming.isoformat(),(upcoming+timedelta(days=7)).isoformat()]
        output.append(dict(source_ref=source['ref'],sent_local_date=sent.isoformat(),
            sent_weekday=WEEKDAYS[sent.weekday()],weekday_dates=weekdays))
    return output
