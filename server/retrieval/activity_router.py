"""Database-backed dated message activity questions, without AI sampling.

Reads *all* stored message metadata in the local calendar window through paged
Supabase queries. Groups never count as one-to-one contacts. A small number of
selected messages are fetched separately only to provide source cards.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlencode

TIME_WORDS = re.compile(
    r"\b(yesterday|today|this week|last week|this month|last month|"
    r"this year|last year|on (?:20\d{2}-\d\d-\d\d|"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2}(?:,?\s+20\d{2})?))\b", re.I
)
MONTHS = {
    "jan":1,"feb":2,"mar":3,"apr":4,"may":5,"jun":6,
    "jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12,
}
ACTIVITY_VERBS = r"(?:text(?:ed|ing)?|messag(?:e|ed|ing)|talk(?:ed|ing)?|chat(?:ted|ting)?|communicat(?:e|ed|ing))"
COUNT_PEOPLE = re.compile(r"\b(?:how many|number of)\s+(?:different\s+|distinct\s+)?(?:people|persons|contacts|friends)\b", re.I)
ASSERT_PEOPLE = re.compile(r"\b(?:only|just)\s+(?:talk(?:ed)?\s+to|texted|messaged|chatted\s+with)\s+(?:\w+\s+){0,2}(?:people|persons|contacts|friends)\b", re.I)
LIST_PEOPLE = re.compile(r"\b(?:who|which\s+(?:people|contacts|friends))\b", re.I)
GROUPS = re.compile(r"\bgroup\s+chats?\b", re.I)
NEGATIVE_ACT = re.compile(r"\b(?:did|have|was|were)\s+(?:i\s+)?(?:not|never)\b",re.I)
NAME_AFTER = re.compile(
    r"\b(?:to|with|from)\s+([A-Za-z][A-Za-z0-9 ._'/-]{0,79}?)"
    r"(?=\s*(?:\?|!|\.|$|\byesterday\b|\btoday\b|\bon\b|\bthis\b|\blast\b))",re.I
)
DID_SELF = re.compile(
    rf"\bdid\s+i\s+(?:not\s+|never\s+)?(?:text|message|chat(?:\s+with)?|talk\s+to)\s+"
    rf"([A-Za-z][A-Za-z0-9 ._'/-]{{0,79}}?)"
    rf"(?=\s*(?:\?|!|\.|$|\byesterday\b|\btoday\b|\bon\b|\bthis\b|\blast\b))",re.I
)
DID_PERSON = re.compile(
    rf"\bdid\s+([A-Za-z][A-Za-z0-9 ._'/-]{{0,79}}?)\s+"
    rf"(?:text|message|call|talk\s+to)\s+(?:me|us)\b",re.I
)
NUMBER = re.compile(r"\b(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s+"
                    r"(?:different\s+)?(?:people|persons|contacts|friends)\b",re.I)
VALUES={"one":1,"two":2,"three":3,"four":4,"five":5,
        "six":6,"seven":7,"eight":8,"nine":9,"ten":10}
STOP_NAMES={"me","myself","him","her","them","you","us","everyone","someone",
            "anyone","people","friends","contacts","the most"}

def route_activity(question):
    """Restrict interception to unambiguous date-scoped activity inquiries."""
    if not TIME_WORDS.search(question):
        return None
    if re.search(r"\b(what did .* (say|mean|discuss)|what were we talking about)\b",question,re.I):
        return None
    if GROUPS.search(question) and re.search(r"\b(how many|which|what|did|was|were)\b",question,re.I):
        return {"kind":"groups"}
    if COUNT_PEOPLE.search(question) or ASSERT_PEOPLE.search(question):
        m=NUMBER.search(question)
        expected=VALUES.get(m.group(1).casefold(),int(m.group(1))) if m and m.group(1).isdigit() else (VALUES.get(m.group(1).casefold()) if m else None)
        return {"kind":"count_people","expected":expected}
    if LIST_PEOPLE.search(question) and re.search(ACTIVITY_VERBS,question,re.I):
        return {"kind":"list_people"}
    if not re.search(ACTIVITY_VERBS,question,re.I):
        return None
    # Directional message totals for a specific contact.
    if re.search(r"\bhow many\s+(?:texts?|messages?)\b",question,re.I):
        m=re.search(
            r"\bdid\s+([A-Za-z][A-Za-z0-9 ._'/-]{0,79}?)\s+send(?:\s+me)?"
            r"(?=\s*(?:\?|!|\.|$|\byesterday\b|\btoday\b|\bon\b|\bthis\b|\blast\b))",
            question,re.I)
        if m and m.group(1).strip().casefold()!="i":
            return {"kind":"message_count","contact":m.group(1).strip(),
                    "direction":"received"}
        m=NAME_AFTER.search(question)
        if m and m.group(1).strip().casefold() not in STOP_NAMES:
            direction=("sent" if re.search(r"\b(?:i\s+(?:send|sent)|did\s+i\s+send)\b",question,re.I)
                       else "received" if re.search(r"\b(?:received|from)\b",question,re.I)
                       else "total")
            return {"kind":"message_count","contact":m.group(1).strip(),
                    "direction":direction}
    # Why/what-about questions need message content, not a presence check.
    if re.search(r"\b(?:why|what|when|where)\s+did\b",question,re.I):
        return None
    # "Did I not talk to Peter yesterday?" and "Did Peter text me yesterday?"
    self_match=DID_SELF.search(question)
    incoming_match=DID_PERSON.search(question)
    m=self_match or incoming_match
    if m:
        name=m.group(1).strip(" .!?")
        if name.casefold() not in STOP_NAMES:
            if incoming_match and not self_match:
                direction="received"
            elif self_match and re.search(r"\b(?:text|message)\b",self_match.group(0),re.I):
                direction="sent"
            else:
                direction="total"
            return {"kind":"presence","contact":name,"direction":direction}
    m=NAME_AFTER.search(question)
    if m:
        name=m.group(1).strip(" .!?")
        if name.casefold() not in STOP_NAMES:
            if re.search(r"\bhow many\s+(?:texts?|messages?)\b",question,re.I):
                return {"kind":"message_count","contact":name}
            if re.search(r"\b(did|have|was|were|do)\b",question,re.I):
                return {"kind":"presence","contact":name}
    return None

def bounds(question,tz,now=None):
    """Inclusive local-day start, exclusive local-day end, both expressed in UTC."""
    now=(now or datetime.now(timezone.utc)).astimezone(tz)
    today=now.date()
    lower=question.casefold()
    match=re.search(r"\bon\s+(20\d{2}-\d{2}-\d{2})\b",lower)
    if match:
        start=date.fromisoformat(match.group(1));end=start+timedelta(days=1)
    else:
        match=re.search(r"\bon\s+([a-z]+)\s+(\d{1,2})(?:,?\s+(20\d{2}))?\b",lower)
        if match:
            mon=MONTHS.get(match.group(1)[:3])
            if not mon:raise ValueError("Unrecognized month.")
            start=date(int(match.group(3) or today.year),mon,int(match.group(2)))
            end=start+timedelta(days=1)
        elif "yesterday" in lower:
            start=today-timedelta(days=1);end=today
        elif re.search(r"\btoday\b",lower):
            start=today;end=today+timedelta(days=1)
        elif "week" in lower:
            start=today-timedelta(days=today.weekday())
            if "last week" in lower:start-=timedelta(days=7)
            end=start+timedelta(days=7)
        elif "month" in lower:
            year,month=today.year,today.month
            if "last month" in lower:
                year,month=(year-1,12) if month==1 else (year,month-1)
            start=date(year,month,1)
            end=date(year+1,1,1) if month==12 else date(year,month+1,1)
        elif "year" in lower:
            year=today.year-(1 if "last year" in lower else 0)
            start,end=date(year,1,1),date(year+1,1,1)
        else:
            raise ValueError("Please specify yesterday, today, a calendar day, week, month, or year.")
    a=datetime.combine(start,time.min,tzinfo=tz).astimezone(timezone.utc).isoformat()
    b=datetime.combine(end,time.min,tzinfo=tz).astimezone(timezone.utc).isoformat()
    label=(start.strftime("%B %-d, %Y") if (end-start).days==1 else
           start.isoformat()+" to "+(end-timedelta(days=1)).isoformat())
    return a,b,label

def _normal_sender(sender):
    value=str(sender or "").strip().casefold()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",value):
        return "email:"+value
    if re.fullmatch(r"\+?[\d\s().-]+",value):
        digits=re.sub(r"\D","",value)
        if len(digits)==10:digits="1"+digits
        if 10<=len(digits)<=15:return "phone:"+digits
    return None

def _display(record):
    name=str(record.get("contact_name") or "").strip()
    label=str(record.get("conversation") or "").strip()
    if name and (not label or re.fullmatch(r"[\d+ ().-]+",label)):
        return name
    return label or name or str(record.get("sender") or "Unknown contact")

def _name_matches(record,name):
    target=name.strip().casefold()
    names=[str(record.get("contact_name") or "").strip().casefold(),
           str(record.get("conversation") or "").strip().casefold()]
    sender=str(record.get("sender") or "").strip().casefold()
    names.append(sender)
    if target in names:return True
    if " " not in target and any(n.split(" ",1)[0]==target for n in names if n):
        return True
    if re.fullmatch(r"\+?[\d\s().-]+",target):
        digits=re.sub(r"\D","",target)
        return len(digits)>=10 and any(re.sub(r"\D","",n).endswith(digits[-10:]) for n in names)
    return False

def fetch_message_metadata(rest,start,end):
    """Paginate until all data is read. Never mistake a page for the full day."""
    results=[]
    page_size=500
    limit_rows=50000
    offset=0
    while True:
        params=[
            ("select","guid,timestamp,direction,sender,contact_name,conversation,chat_kind"),
            ("timestamp","gte."+start),("timestamp","lt."+end),
            ("order","timestamp.asc,guid.asc"),("limit",str(page_size)),
            ("offset",str(offset))
        ]
        batch=rest("messages?"+urlencode(params)) or []
        if not isinstance(batch,list):raise TypeError("Unexpected activity query response")
        results.extend(batch)
        if len(batch)<page_size:
            return results
        offset+=len(batch)
        if offset>=limit_rows:
            raise ValueError("This date window has too many messages to verify in one request. Narrow the date range.")

def _direct_identity_groups(rows):
    """A thread with two verified inbound senders is ambiguous, never merged."""
    threads={}
    for row in rows:
        if row.get("chat_kind")!="direct" or row.get("direction") not in ("Sent","Received"):
            continue
        name=str(row.get("conversation") or "").strip().casefold()
        if not name:continue
        t=threads.setdefault(name,{"rows":[],"senders":set()})
        t["rows"].append(row)
        if row.get("direction")=="Received":
            address=_normal_sender(row.get("sender"))
            if address:t["senders"].add(address)
    contacts={}
    ambiguous=0
    for label,t in threads.items():
        if len(t["senders"])>1:
            ambiguous+=1
            continue
        person_key=next(iter(t["senders"])) if t["senders"] else "thread:"+label
        group=contacts.setdefault(person_key,{"rows":[],"labels":set()})
        group["rows"].extend(t["rows"])
        group["labels"].add(label)
    people=[]
    for key,group in contacts.items():
        items=group["rows"]
        items.sort(key=lambda r:(str(r.get("timestamp") or ""),str(r.get("guid") or "")),reverse=True)
        names=[_display(r) for r in items]
        # Prefer human labels, not phone numbers, when the same address was
        # saved both before and after the contact-name repair.
        names.sort(key=lambda n:(bool(re.fullmatch(r"[\d+ ().-]+",n)),len(n)))
        person=dict(key=key,label=names[0],total=len(items),
                    sent=sum(r.get("direction")=="Sent" for r in items),
                    received=sum(r.get("direction")=="Received" for r in items),
                    latest=items[0],rows=items)
        people.append(person)
    people.sort(key=lambda p:(-p["total"],p["label"].casefold()))
    return people,ambiguous

def fetch_message_sources(rest,rows,tz):
    from server.ai.ai_answers import label_evidence
    selected=[]
    seen=set()
    for row in rows[:5]:
        guid=str(row.get("guid") or "")
        if not guid or guid in seen:continue
        seen.add(guid)
        raw=rest("messages?"+urlencode({"select":"guid,timestamp,direction,sender,contact_name,conversation,body",
                                         "guid":"eq."+guid,"limit":"1"})) or []
        if not isinstance(raw,list) or not raw or raw[0].get("guid")!=guid:
            continue
        example=dict(raw[0])
        example["body"]=str(example.get("body") or "")[:700]
        selected.append(example)
    return label_evidence(selected,tz)

def activity_answer(rest,question,contact,tz,intent,now=None,alternates=(),date_range=None):
    a,b,label=date_range or bounds(question,tz,now)
    rows=fetch_message_metadata(rest,a,b)
    people,ambiguous=_direct_identity_groups(rows)
    groups={}
    unclassified=0
    for row in rows:
        if row.get("chat_kind")=="group":
            key=str(row.get("conversation") or "Unnamed group").strip()
            group=groups.setdefault(key,{"label":key,"total":0,"latest":row})
            group["total"]+=1
            if str(row.get("timestamp") or "")>str(group["latest"].get("timestamp") or ""):
                group["latest"]=row
        elif row.get("chat_kind") not in ("direct","group"):
            unclassified+=1

    kind=intent["kind"]
    matched=None
    named=contact or intent.get("contact")
    if kind in ("presence","message_count"):
        if not named:return _empty("Please include the contact's name.")
        matched=[p for p in people if any(_name_matches(r,target) for r in p["rows"] for target in (named,*alternates) if target)]
        if len(matched)>1:
            labels=", ".join(p["label"] for p in matched[:10])
            return _empty("Multiple distinct one-to-one identities match "+named+
                          ": "+labels+". Please specify the full name or verified phone number.")
        if matched:
            p=matched[0]
            if kind=="message_count":
                direction=intent.get("direction","total")
                part=p[direction] if direction in ("sent","received") else p["total"]
                answer=(f"Your verified one-to-one messages with {p['label']} on {label}: "
                        f"{part} {direction if direction!='total' else 'total'} message(s) "
                        f"({p['sent']} sent and {p['received']} received).")
            else:
                direction=intent.get("direction","total")
                number=p[direction] if direction in ("sent","received") else p["total"]
                if number:
                    verb=("sent to" if direction=="sent" else
                          "received from" if direction=="received" else "exchanged with")
                    answer=(f"Yes. You have {number} verified one-to-one message(s) {verb} "
                            f"{p['label']} on {label}: {p['sent']} sent and {p['received']} received.")
                else:
                    answer=(f"I found no {direction} one-to-one messages with {p['label']} on {label} "
                            f"in the synchronized records, although the conversation contains "
                            f"{p['sent']} sent and {p['received']} received messages. "
                            "This is not proof that no unsynced messages exist.")
            evidence=[r for r in p["rows"] if (
                intent.get("direction","total")=="total" or
                r.get("direction")==("Sent" if intent.get("direction")=="sent" else "Received"))][:1]
        else:
            answer=(f"I couldn't find a verified one-to-one message with {named} on {label} "
                    "in your synchronized records. That does not establish that you didn't talk in person, "
                    "or that no unsynced or unclassified texts exist.")
            evidence=[]
    elif kind=="groups":
        listing=", ".join(f"{g['label']} ({g['total']} messages)" for g in list(groups.values())[:15])
        answer=f"You had messages in {len(groups)} distinct labeled group chats on {label}."
        if listing:answer+=" Groups: "+listing+"."
        if len(groups)>15:answer+=" Showing the first 15 group labels."
        evidence=[g["latest"] for g in list(groups.values())[:3]]
    else:
        n=len(people)
        listing=", ".join(f"{p['label']} ({p['total']} messages)" for p in people[:20])
        if kind=="count_people":
            expected=intent.get("expected")
            if expected is None:
                answer=f"You exchanged stored one-to-one texts with {n} distinct verified chat identities on {label}."
            else:
                answer=(f"No. You had {n}, not {expected}, distinct one-to-one chat identities on {label}."
                        if n!=expected else
                        f"Yes. You had {n} distinct one-to-one chat identities on {label}.")
        else:
            answer=f"These {n} verified one-to-one chat identities exchanged messages with you on {label}:"
        if listing:answer+=" "+listing+"."
        if n>20:answer+=" Showing the first 20; the count includes all identities."
        answer+=f" Separately, {len(groups)} group chat(s) had activity and were not counted as individuals."
        evidence=[p["latest"] for p in people[:3]]

    if ambiguous or unclassified:
        answer+=(f" Note: {ambiguous} direct thread label(s) with conflicting sender identities"
                 f" and {unclassified} unclassified message(s) were excluded from one-to-one counts.")
    answer+=" Results cover messages currently synchronized to MessageMind, not calls or in-person conversations."
    source=fetch_message_sources(rest,evidence,tz) if evidence else []
    return {"answer":answer,"sources":source,
            "insufficient_evidence":bool(not matched and kind in ("presence","message_count")),
            "retrieval_mode":"activity","context_count":len(source),
            "activity":{"period":label,"direct_identities":len(people),
                        "groups":len(groups),"unclassified":unclassified,
                        "ambiguous_threads":ambiguous,"messages_scanned":len(rows)}}

def _empty(answer):
    return {"answer":answer,"sources":[],"insufficient_evidence":True,
            "retrieval_mode":"activity","context_count":0}
