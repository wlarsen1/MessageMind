"""Grounded follow-ups about named people's positions in an earlier ranking.

Previous browser text is not evidence. Only the previous ranking QUESTION
determines scope; counts and positions are recomputed in Supabase. Explicit
names/aliases are re-resolved against verified direct-chat identities. No
semantic search, embeddings, or new message content is sent to OpenAI.
"""
import re

from server.retrieval.statistics_router import statistics_dates
from server.retrieval.top_contacts_router import route_top_contacts, is_calculation_followup
from server.contacts.contact_resolution import resolve

FOLLOWUP_PATTERNS = (
    re.compile(r"^where\s+do(?:es)?\s+(.+?)\s+(?:land|rank|place)"
               r"(?:\s+(?:on|in)\s+(?:the|that|this)\s+(?:list|ranking))?$",re.I),
    re.compile(r"^what\s+(?:rank|position|place)\s+(?:is|are)\s+(.+?)"
               r"(?:\s+(?:on|in)\s+(?:the|that|this)\s+(?:list|ranking))?$",re.I),
    re.compile(r"^where\s+(?:is|are)\s+(.+?)\s+(?:on|in)\s+(?:the|that|this)\s+"
               r"(?:list|ranking)$",re.I),
    re.compile(r"^what\s+about\s+(.+?)$",re.I),
    re.compile(r"^how\s+(?:high|low)\s+(?:do|does)\s+(.+?)\s+rank$",re.I),
)
NAME = re.compile(r"^[A-Za-z][A-Za-z ._'()-]{1,79}$")
PHONE = re.compile(r"^\+?[0-9][0-9 ().+-]{8,21}$")
STOP = {"them","they","everyone","anyone","all","people","friends",
        "myself","me","you","this","that","those","the others"}

def target_names(question):
    """Return 1-3 explicit names, or [] for a non-ranking follow-up."""
    q=str(question or "").strip().rstrip("?! .")
    for pattern in FOLLOWUP_PATTERNS:
        m=pattern.fullmatch(q)
        if not m:continue
        fragment=m.group(1).strip()
        pieces=re.split(r"\s+(?:and|&)\s+|,\s*(?:and\s+)?",fragment,flags=re.I)
        if not 1<=len(pieces)<=3:return []
        names=[]
        for piece in pieces:
            name=piece.strip()
            if (not (NAME.fullmatch(name) or PHONE.fullmatch(name))
                or name.casefold() in STOP or name in names):
                return []
            names.append(name)
        return names
    return []

def prior_ranking_question(history):
    """Preserve a ranking through explanation/other ranking follow-ups ONLY.

    Never attach a ranking to a different topic. The browser retains the first
    turn plus its latest two turns, so an initial ranking can still be found.
    """
    for turn in reversed(history):
        question=turn["question"]
        if route_top_contacts(question):
            return question
        if is_calculation_followup(question) or target_names(question):
            continue
        return None
    return None

def route_rank_followup(question,history):
    names=target_names(question)
    if not names:return None
    prior=prior_ranking_question(history)
    if not prior:return None
    return {"names":names,"original_question":prior,
            "direction":route_top_contacts(prior)["direction"]}

def validate_selected(value,names):
    if value is None:return {}
    if not isinstance(value,dict) or len(value)>3:
        raise ValueError("Invalid ranked-contact selection")
    for name,key in value.items():
        if (not isinstance(name,str) or name not in names or
            not isinstance(key,str) or len(key)>250 or
            not key.startswith(("phone:","email:"))):
            raise ValueError("Invalid ranked-contact selection")
    return value

def _count(value):
    if isinstance(value,bool):raise ValueError("Invalid ranking count")
    v=int(value)
    if v<0 or v>1000000000:raise ValueError("Invalid ranking count")
    return v

def rank_followup_answer(rest,question,tz,intent,selections=None):
    names=intent["names"]
    selected=validate_selected(selections,names)
    verified={}
    missing=[]
    # Identity choices may be ambiguous. Verify all previous choices again,
    # and handle one unresolved person at a time without guessing.
    for name in names:
        identity,choices=resolve(rest,name,selected.get(name))
        if choices:
            return {
                "answer":f"Several verified contacts match {name}. Which one did you mean?",
                "sources":[],"retrieval_mode":"rank_contact_choice",
                "contact_choices":choices,
                "rank_selection_target":name,
                "rank_selected":{n:i["key"] for n,i in verified.items()},
                "insufficient_evidence":True,"context_count":0,
                "ranking":{"metric":intent["direction"],"period":"previous ranking"}
            }
        if identity:
            if not identity["address"].startswith(("phone:","email:")):
                missing.append(name)
            else:
                verified[name]=identity
        else:
            missing.append(name)
    # Inherit the original ranking's exact date range and metric. The follow-up
    # has no independent meaning as an all-time metric.
    start,end,period=statistics_dates(intent["original_question"],tz)
    direction=intent["direction"]
    if direction not in ("total","sent","received"):
        raise ValueError("Invalid inherited ranking metric")
    if not verified:
        return {
            "answer":"I couldn't match "+", ".join(missing)+
                     " to verified one-to-one contacts in MessageMind. "
                     "This doesn't prove no messages exist. No rank was guessed.",
            "sources":[],"retrieval_mode":"rank_followup",
            "insufficient_evidence":True,"context_count":0,
            "ranking":{"metric":direction,"period":period,"requested":names,
                       "found":[]}
        }

    keys=list(dict.fromkeys(item["address"] for item in verified.values()))
    if not 1<=len(keys)<=3:raise ValueError("Invalid verified ranking identities")
    result=rest("rpc/mm_rank_direct_contacts","POST",{
        "p_identity_keys":keys,
        "p_direction":direction,
        "p_start":start,
        "p_end":end
    })
    if (not isinstance(result,dict) or
        result.get("direction")!=direction or
        not isinstance(result.get("matches"),list) or
        "total_qualifying_contacts" not in result):
        raise TypeError("Incomplete rank lookup response")
    population=_count(result["total_qualifying_contacts"])
    hits={}
    for row in result["matches"]:
        if not isinstance(row,dict):raise TypeError("Invalid rank record")
        key=row.get("identity_key")
        if key not in keys or key in hits:
            raise ValueError("Unexpected or repeated ranked identity")
        rank=_count(row["rank"])
        ties=_count(row["tie_count"])
        total=_count(row["total"]);sent=_count(row["sent"])
        received=_count(row["received"])
        measure=_count(row["matching_messages"])
        if (not 1<=rank<=population or ties<1 or rank+ties-1>population
            or total!=sent+received
            or measure != (total if direction=="total"
                           else sent if direction=="sent" else received)
            or measure==0):
            raise ValueError("Inconsistent ranked-contact counts")
        hits[key]={"rank":rank,"tie_count":ties,"total":total,
                   "sent":sent,"received":received,"count":measure}
    parts=[]
    summary=[]
    for name in names:
        if name not in verified:
            parts.append(f"{name}: no verified contact match; rank unavailable")
            continue
        person=verified[name]
        data=hits.get(person["address"])
        if data is None:
            parts.append(f"{person['name']} ({name}): not ranked among the {population:,} "
                         f"qualifying verified contacts for {period}; no matching "
                         "messages in this scope can be confirmed")
            continue
        tie=f" (tied with {data['tie_count']-1} other contact(s))" if data["tie_count"]>1 else ""
        parts.append(
            f"{person['name']} ({name}): #{data['rank']:,} of {population:,}{tie}, "
            f"{data['count']:,} counted messages "
            f"({data['sent']:,} sent, {data['received']:,} received)"
        )
        summary.append({"requested_name":name,"contact_name":person["name"],**data})
    metric=("sent" if direction=="sent" else
            "received" if direction=="received" else
            "sent + received")
    answer=(f"Using the earlier {period} ranking (metric: {metric} messages): "+
            "; ".join(parts)+". "
            "These are exact positions among verified one-to-one message identities, "
            "not just the top 10 shown earlier. Group and unclassified chats "
            "are excluded; people with multiple unlinked numbers may appear separately.")
    return {
        "answer":answer,"sources":[],"retrieval_mode":"rank_followup",
        "insufficient_evidence":bool(missing) or len(summary)<len(verified),
        "context_count":0,
        "ranking":{"metric":direction,"period":period,"requested":names,
                   "population":population,"found":summary},
    }
