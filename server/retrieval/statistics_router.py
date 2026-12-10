"""Deterministic routing for whole-history MessageMind statistics.

Never let the language model extrapolate an exact count from retrieved snippets.
No raw message text or new OpenAI request is needed.
"""
import re
from datetime import datetime, timezone
from server.retrieval.date_retrieval import resolve_dates

COUNT = re.compile(r"\b(how many|number of|count|total(?: number)?|most texted|text(?:ed|ing)? the most|who (?:do|did|have) i text(?:ed)? the most)\b", re.I)
MESSAGE = re.compile(r"\b(message(?:s)?|text(?:s|ed|ing)?|imessages?|sent|received|exchanged|back and forth|conversations?)\b",re.I)
LIST_TOP = re.compile(r"\b(who|which|top|most texted|text(?:ed|ing)? the most)\b",re.I)
SENT = re.compile(r"\b(?:have i|did i|i have|i)\s+(?:send|sent|text|texted)\b|\bmessages?\s+i\s+sent\b",re.I)
RECEIVED = re.compile(r"\b(?:have i|did i|i have|i)\s+(?:receive|received|got)\b|\bmessages?\s+(?:from|received)\b",re.I)
WITH = re.compile(r"\b(?:with|to|from)\s+([a-z][a-z0-9 _.'-]{0,95}?)\s*(?:\?|!|\.|$|\b(?:in|during|last|this|on|between|before|after|since)\b)", re.I)
COMMON = {"my friends","everyone","people","anyone","everybody","each person","all contacts","all my contacts","me"}
YEAR = re.compile(r"\b(?:in|during|for)\s+(20\d{2})\b",re.I)
MONTH = re.compile(r"\b(?:in|during|for)\s+(january|february|march|april|may|june|july|august|september|october|november|december)\s*(20\d{2})?\b", re.I)
MONTHS = {name:i for i,name in enumerate(("january","february","march","april","may","june","july","august","september","october","november","december"),1)}

def route_statistics(question):
    if not COUNT.search(question) or not MESSAGE.search(question):
        return None
    kind="ranking" if LIST_TOP.search(question) and re.search(r"\b(most|top|who)\b",question,re.I) else "count"
    if re.search(r"\b(sent and received|back and forth|exchanged|total|altogether|between us)\b",question,re.I):
        direction="total"
    elif SENT.search(question) and not RECEIVED.search(question):
        direction="sent"
    elif RECEIVED.search(question) and not SENT.search(question):
        direction="received"
    else:
        direction="total"
    name=None
    match=WITH.search(question)
    if match:
        name=match.group(1).strip(" .!?")
        if name.casefold() in COMMON:
            name=None
    # "Who have I texted the most?" is a ranking, not a contact named "the most".
    if kind=="ranking":
        name=None
    return {"kind":kind,"direction":direction,"contact":name}

def statistics_dates(question,tz):
    # These are actual MESSAGE timestamps, not event-planning dates.
    now=datetime.now(timezone.utc).astimezone(tz)
    match=MONTH.search(question)
    if match:
        y=int(match.group(2)) if match.group(2) else now.year
        m=MONTHS[match.group(1).casefold()]
        start=datetime(y,m,1,tzinfo=tz)
        end=datetime(y+1,1,1,tzinfo=tz) if m==12 else datetime(y,m+1,1,tzinfo=tz)
        return start.astimezone(timezone.utc).isoformat(),end.astimezone(timezone.utc).isoformat(),f"{match.group(1).title()} {y}"
    match=YEAR.search(question)
    if match:
        y=int(match.group(1))
        return datetime(y,1,1,tzinfo=tz).astimezone(timezone.utc).isoformat(),datetime(y+1,1,1,tzinfo=tz).astimezone(timezone.utc).isoformat(),str(y)
    if re.search(r"\b(today|yesterday|this week|last week|this month|last month|this year|last year)\b",question,re.I):
        from datetime import timedelta
        d=now.date()
        lower=question.casefold()
        if "yesterday" in lower:
            a,b=d-timedelta(days=1),d
        elif "today" in lower:
            a,b=d,d+timedelta(days=1)
        elif "week" in lower:
            a=d-timedelta(days=d.weekday())
            if "last" in lower:a-=timedelta(days=7)
            b=a+timedelta(days=7)
        elif "month" in lower:
            y,m=d.year,d.month
            if "last" in lower:
                y,m=(y-1,12) if m==1 else (y,m-1)
            a=d.replace(year=y,month=m,day=1)
            b=d.replace(year=y+1,month=1,day=1) if m==12 else d.replace(year=y,month=m+1,day=1)
        else:
            y=d.year-(1 if "last" in lower else 0)
            a,b=d.replace(year=y,month=1,day=1),d.replace(year=y+1,month=1,day=1)
        from datetime import time
        start=datetime.combine(a,time.min,tzinfo=tz).astimezone(timezone.utc).isoformat()
        end=datetime.combine(b,time.min,tzinfo=tz).astimezone(timezone.utc).isoformat()
        return start,end,question.strip()
    # Do not silently ignore custom date ranges.
    if re.search(r"\b(before|after|since|between|on)\s+\d|\b(?:in|during)\s+\d{4}-\d\d-\d\d",question,re.I):
        raise ValueError("This exact date-range format isn't supported yet. Try a month (October 2026) or year (2026).")
    return None,None,"all time"

def statistics_answer(rest,question,contact,tz,intent):
    target=contact or intent["contact"]
    start,end,period=statistics_dates(question,tz)
    if intent["kind"]=="count" and not target:
        return _empty("Please include the person's name, such as 'How many texts have I exchanged with Camden?'")
    result=rest("rpc/mm_direct_contact_statistics","POST",{
        "p_contact":target or None,"p_start":start,"p_end":end,"p_limit":20
    })
    if not isinstance(result,dict) or not isinstance(result.get("candidates"),list):
        raise TypeError("Unexpected statistics response")
    candidates=result["candidates"]
    ambiguous=max(0,int(result.get("ambiguous_threads",0)))
    unclassified=max(0,int(result.get("unclassified_matching",0)))
    warnings=[]
    if ambiguous:
        warnings.append(f"{ambiguous} ambiguously identified conversation(s) were excluded")
    if unclassified:
        warnings.append(f"{unclassified} message(s) without verified direct-chat metadata were excluded")
    if intent["kind"]=="ranking":
        if not candidates:return _empty("No verified one-to-one conversations were available for this period.")
        measure=intent["direction"]
        ordered=sorted(candidates,key=lambda r:int(r.get(measure,0)),reverse=True)
        leaders=", ".join(f"{r.get('label') or 'Unknown'} ({int(r.get(measure,0)):,})" for r in ordered[:5])
        response=f"Your top one-to-one contacts by {measure} messages ({period}) are: {leaders}."
        if int(result.get("candidate_count",len(candidates)))>len(candidates):
            response+=" Showing the highest-volume candidates only."
    elif not candidates:
        response=f"I couldn't find any verified one-to-one messages matching {target} for {period}. This is not proof that no messages exist."
    elif len(candidates)>1:
        summary=", ".join(f"{c.get('label') or 'Unknown'} ({int(c.get('total',0)):,})" for c in candidates[:12])
        response=f"Several distinct one-to-one contact identities match {target}: {summary}. Please use a full name or verified phone/email address to narrow it down; I won't combine different people."
    else:
        r=candidates[0]
        sent,received=int(r.get("sent",0)),int(r.get("received",0))
        if intent["direction"]=="sent":
            response=f"You sent {sent:,} messages in your verified one-to-one conversation(s) with {r.get('label') or target} ({period})."
        elif intent["direction"]=="received":
            response=f"You received {received:,} messages in your verified one-to-one conversation(s) with {r.get('label') or target} ({period})."
        else:
            response=(f"You exchanged {sent+received:,} messages with {r.get('label') or target} ({period}): "
                      f"{sent:,} sent and {received:,} received.")
    response+=" This counts messages currently stored in MessageMind, not necessarily every iMessage ever exchanged."
    if warnings:
        response+=" Note: "+"; ".join(warnings)+"."
    return {"answer":response,"sources":[],"insufficient_evidence":bool(ambiguous or unclassified or len(candidates)!=1 and intent["kind"]=="count"),
            "retrieval_mode":"statistics","context_count":0,
            "statistics":{"period":period,"candidate_count":int(result.get("candidate_count",len(candidates))),
                          "ambiguous_threads":ambiguous,"unclassified_matching":unclassified}}
def _empty(message):
    return {"answer":message,"sources":[],"insufficient_evidence":True,
            "retrieval_mode":"statistics","context_count":0}
