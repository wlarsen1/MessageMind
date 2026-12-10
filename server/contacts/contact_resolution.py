"""Shared, conservative person-name resolver for every MessageMind answer mode.

Names are matched against independently verified one-to-one contact identities.
No message bodies are read; no AI or local contacts book is sent to OpenAI.
Exact full names/phone/email outrank first names and nicknames. Ambiguous
matches require the user to select a verified identity; never guess.
"""
import re
import unicodedata

from server.contacts.contact_aliases import bind_aliases

# Curated, high-confidence English nickname families. Not exhaustive.
NICKNAME_FAMILIES=(
    ("robert","rob","robbie","bob","bobby"),
    ("william","will","bill","billy","liam"),
    ("richard","rick","ricky","rich","dick"),
    ("james","jim","jimmy","jamie"),
    ("john","johnny","jack"),
    ("jonathan","jon","john","johnny"),
    ("michael","mike","mikey"),
    ("thomas","tom","tommy"),
    ("theodore","ted","teddy","theo"),
    ("joseph","joe","joey"),
    ("christopher","chris","kit"),
    ("nicholas","nick","nicky"),
    ("daniel","dan","danny"),
    ("benjamin","ben","benny"),
    ("alexander","alex","xander"),
    ("andrew","andy","drew"),
    ("anthony","tony"),
    ("matthew","matt","matty"),
    ("stephen","steve","stevie"),
    ("steven","steve","stevie"),
    ("timothy","tim","timmy"),
    ("edward","ed","eddie","ted"),
    ("charles","charlie","chuck"),
    ("elizabeth","liz","lizzie","beth","betty","ellie"),
    ("katherine","kate","katie","kat","kathy","cathy"),
    ("catherine","kate","katie","kat","kathy","cathy"),
    ("margaret","meg","maggie","peggy"),
    ("rebecca","becca","becky"),
    ("samantha","sam","sammy"),
    ("alexandra","alex","lexi"),
    ("jennifer","jen","jenny"),
    ("patricia","pat","patty","trish"),
    ("victoria","vicky","tori"),
    ("gabrielle","gabby","gabi"),
    ("gabriel","gabe"),
    ("joshua","josh"),
    ("jacob","jake"),
    ("nathaniel","nate","nat"),
    ("nathan","nate"),
    ("zachary","zach","zack"),
    ("tyler","ty"),
)
NICKNAMES={}
for family in NICKNAME_FAMILIES:
    for member in family:
        NICKNAMES.setdefault(member,set()).update(family)

FAMILY_LABELS = frozenset({
    "mom", "mum", "mother", "dad", "father", "stepmom", "stepdad",
    "grandma", "grandmother", "grandpa", "grandfather",
    "sister", "brother", "aunt", "uncle", "cousin",
    "wife", "husband", "partner", "son", "daughter",
})
RELATION_ALIASES=(frozenset({'mom','mum','mother'}),frozenset({'dad','father'}),
                  frozenset({'grandma','grandmother'}),frozenset({'grandpa','grandfather'}))

STOP={"me","myself","you","us","her","him","them","this","that","someone",
      "everybody","anyone","people","friends","contacts","all","the","a",
      "last","latest","recent","today","yesterday","dinner","lunch","week",
      "meet","go","eat","get","work","study","leave","talk","send","visit","play"}
CONTACT_IN_QUESTION = re.compile(
    r"\b(?:from|with|to)\s+([A-Za-z][\w.'() -]{0,90}?)"
    r"(?=\s*(?:[?!.]|$|\byesterday\b|\btoday\b|\bon\b|\bthis\b|\blast\b"
    r"|\bin\b|\bduring\b|\babout\b))",re.I)
PERSON_SAID = re.compile(
    r"\b(?:what|when|why|where)\s+did\s+([A-Za-z][\w.'() -]{0,80}?)\s+"
    r"(?:say|send|text|message|write|tell)\b",re.I)
NUMBER_QUESTION=re.compile(
    r"\b(?:who\s+(?:does|owns|has|is\s+using)|whose|identify)\b.*"
    r"\b(?:number|phone)\b",re.I)

def clean_name(value):
    s=unicodedata.normalize("NFKC",str(value or "")).casefold().strip()
    s=re.sub(r"[\u2018\u2019]","'",s)
    s=re.sub(r"[^\w\s'-]"," ",s)
    return " ".join(s.split())

def phone_digits(value):
    value=str(value or "").strip()
    if not re.fullmatch(r"\+?[\d\s().-]+",value):return None
    d=re.sub(r"\D","",value)
    if len(d)==10:return "1"+d
    if len(d)==11 and d.startswith("1"):return d
    if 10<=len(d)<=15:return d
    return None

def email(value):
    text=str(value or "").strip().casefold()
    return text if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",text) else None

def as_target(address):
    """Existing Supabase RPCs expect an original phone/email, not identity_key."""
    if address.startswith("phone:"):return "+"+address[6:]
    if address.startswith("email:"):return address[6:]
    return None

def flatten(value):
    if isinstance(value,str):
        yield value
    elif isinstance(value,list):
        for item in value:
            yield from flatten(item)

def directory(rest):
    result=rest("rpc/mm_contact_directory","POST",{})
    if not isinstance(result,dict) or not isinstance(result.get("contacts"),list):
        raise TypeError("Contact directory function missing or returned invalid data")
    if result.get("identity_count")!=len(result["contacts"]):
        raise ValueError("Contact directory result is incomplete; refusing a guess")
    if len(result["contacts"])>10000:
        raise ValueError("Contact directory is unexpectedly large")
    mapped={}
    for row in result["contacts"]:
        if not isinstance(row,dict):continue
        key=str(row.get("key") or "")
        if not (key.startswith(("phone:","email:","thread:")) and len(key)<=250):
            continue
        names={str(s).strip() for s in flatten(row.get("names",[])) if isinstance(s,str) and s.strip()}
        labels={str(s).strip() for s in flatten(row.get("labels",[])) if isinstance(s,str) and s.strip()}
        all_names=names|labels
        address=str(row.get("address") or "")
        if address and not address.startswith(("phone:","email:")):address=""
        if not all_names and not address:continue
        human=sorted([n for n in names if not phone_digits(n) and not email(n)],
                     key=lambda n:(len(n.split()),len(n)),reverse=True)
        other=sorted([n for n in labels if not phone_digits(n) and not email(n)],
                     key=lambda n:(len(n.split()),len(n)),reverse=True)
        display=(human or other or [as_target(address) or "Unknown"])[0]
        mapped[key]={"key":key,"name":display,"names":all_names,
                     "address":address,"latest":row.get("latest")}
    return list(mapped.values())

def candidate_score(needle,candidate):
    target=str(needle or "").strip()
    digits=phone_digits(target)
    mail=email(target)
    address=candidate["address"]
    if digits and address=="phone:"+digits:return 120
    if mail and address=="email:"+mail:return 120
    normalized=clean_name(target)
    if not normalized or normalized in STOP:return 0
    names=[clean_name(n) for n in candidate["names"]]
    if normalized in names or normalized in candidate.get("confirmed_aliases",set()):return 110
    # Match possessive family references to exact synced labels only.
    if normalized.startswith("my "):
        label = normalized[3:]
        if label in FAMILY_LABELS:
            if label in names:return 100
            return 95 if any(label in family and family.intersection(names) for family in RELATION_ALIASES) else 0
    query_parts=normalized.split()
    if len(query_parts)>1:
        # A multi-word name must match a complete name; never silently guess
        # based on a fragment of a first + last name.
        return 0
    query=query_parts[0]
    if len(query)<3:return 0
    scores=[]
    for name in names:
        parts=name.split()
        if not parts:continue
        first=parts[0]
        if first==query or (len(parts)>1 and parts[-1]==query):
            scores.append(90)
        elif query in NICKNAMES.get(first,set()):
            scores.append(80)
        elif len(query)>=3 and len(first)>len(query) and first.startswith(query):
            # Trey -> Treyden, Chris -> Christopher. Ambiguities are surfaced.
            scores.append(70)
    return max(scores,default=0)

def resolve(rest,name,selected_key=None):
    """Returns (resolved, choices) or (None, []) for an unknown contact."""
    known=bind_aliases(directory(rest),clean_name)
    ranked=[(candidate_score(name,c),c) for c in known]
    ranked=[(score,c) for score,c in ranked if score>0]
    if not ranked:
        if selected_key is not None:raise ValueError("Invalid or stale contact selection")
        return None,[]
    score=max(s for s,_ in ranked)
    matches=[c for s,c in ranked if s==score]
    if selected_key is not None:
        selected=[c for c in matches if c["key"]==selected_key]
        if len(selected)!=1:
            raise ValueError("Invalid or stale contact selection")
        return selected[0],[]
    # A unique nickname candidate is still only a possible identity.
    # Confirm it before retrieving messages from that person's address.
    if len(matches)==1 and score!=80:return matches[0],[]
    # No source message GUID or message body is needed for a name choice.
    choices=[{"candidate_key":c["key"],"label":c["name"],
              "sender":as_target(c["address"]) or "",
              "latest_timestamp":c["latest"],
              "match_kind":"nickname" if score==80 else "name"}
             for c in matches[:20]]
    return None,choices

def choice_prompt(name, choices):
    if len(choices)==1 and choices[0].get("match_kind")=="nickname":
        return (f"I found {choices[0]['label']} as a possible nickname match for '{name}'. "
                "Please confirm the contact below before I search their messages.")
    return f"More than one contact matches '{name}'. Choose the correct person below."


def extract_contact(question):
    for pattern in (CONTACT_IN_QUESTION,PERSON_SAID):
        m=pattern.search(question)
        if m:
            found=m.group(1).strip(" .!?")
            if clean_name(found) not in STOP:return found
    return None

def lookup_intent(question):
    return bool(NUMBER_QUESTION.search(question) and
                re.search(r"\+?\d[\d\s().-]{7,}",question))
