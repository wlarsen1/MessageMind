"""Explicit *about-person* search scope, separate from *with-person* chats.

"Messages about Trey" means message BODY mentions Trey, potentially across
different conversations. It must not silently be answered from the Treyden
Hall thread, nor can merely naming a contact in the thread label count.
A short name is a literal term, not a verified contact identity.
"""
import re

_PERSON = r"(?P<person>[A-Za-z][A-Za-z .'()-]{0,80}?)"
_TOPIC = r"(?P<topic>.{2,120})"

_PATTERNS=tuple(re.compile(pattern,re.I) for pattern in (
    rf"^what\s+(?:have|did|has|do)\s+(?:i|we|people|other\s+people|others|"
    rf"friends|my\s+friends|anyone|someone|everybody)\s+"
    rf"(?:say|said|text|texted|write|written|mention|mentioned|"
    rf"hear|heard|discuss|discussed)\s+(?:to\s+me\s+)?"
    rf"about\s+{_PERSON}(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^what\s+(?:are|were|have)\s+(?:people|other\s+people|others|friends)"
    rf"\s+(?:saying|said|talking|talked|texting|texted)\s+"
    rf"about\s+{_PERSON}(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^what\s+(?:is|was)\s+being\s+said\s+about\s+{_PERSON}"
    rf"(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^what\s+(?:have|did)\s+(?:people|others|my\s+friends|friends)"
    rf"\s+(?:told\s+me|shared)\s+about\s+{_PERSON}$",
    rf"^what\s+(?:was|has\s+been|is)\s+said\s+about\s+{_PERSON}"
    rf"(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^(?:which|what)\s+(?:messages|texts|chats|conversations)\s+"
    rf"(?:mention|mentioned|refer\s+to|discuss|discussed|are\s+about|"
    rf"were\s+about)\s+{_PERSON}(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^(?:show(?:\s+me)?|find|search(?:\s+for)?|pull\s+up|list)\s+"
    rf"(?:(?:all|my|the|our)\s+)*(?:messages|texts|chats|conversations)"
    rf"\s+(?:(?:that|which)\s+)?(?:mention|mentioned|mentioning|about|"
    rf"discussing|regarding)\s+{_PERSON}"
    rf"(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^(?:summarize|recap)\s+(?:(?:my|the|our)\s+)?"
    rf"(?:messages|texts|chats?|conversations?|discussions?)\s+"
    rf"(?:about|mentioning)\s+{_PERSON}"
    rf"(?:\s+(?:and|regarding|on)\s+{_TOPIC})?$",
    rf"^what\s+(?:do|did)\s+(?:my|our|the)\s+(?:messages|texts|"
    rf"conversations)\s+say\s+about\s+{_PERSON}$",
    # "Find messages where Trey was mentioned."
    rf"^(?:show(?:\s+me)?|find|search(?:\s+for)?|pull\s+up|list)\s+"
    rf"(?:(?:all|my|the|our)\s+)*(?:messages?|texts?|chats?|conversations?)"
    rf"\s+where\s+{_PERSON}\s+(?:is|was|has\s+been)\s+mentioned$",
    # "Have people been talking about Trey?"
    rf"^(?:have|has)\s+(?:people|friends|others|other\s+people)"
    rf"\s+(?:been\s+)?(?:talking|talked|texting|texted)\s+"
    rf"about\s+{_PERSON}$",
    rf"^(?:where|when)\s+(?:was|is|has)\s+{_PERSON}\s+"
    rf"(?:been\s+)?mentioned(?:\s+in\s+(?:my|our|the)\s+"
    rf"(?:messages|texts|conversations))?$",
))
_PRONOUNS={"him","her","them","he","she","they"}
_BAD={"me","you","myself","someone","anyone","people","a person","everyone",
      "nobody","anything","someone else","anyone else"}
_WORD=re.compile(r"[^\W_]+", re.UNICODE)

def route_about_person(question,history=None):
    """A literal mention query. Optionally inherit a singular pronoun safely.

    Only the immediately preceding *question* can supply an antecedent,
    never an AI answer. Other questions break anaphora.
    """
    question=str(question or "").strip().rstrip(" ?!.")
    # Classification strips temporal suffixes only; the original question
    # is still used for the actual database date filter.
    question=re.sub(r"\s+(?:today|yesterday|(?:last|this)\s+"
                    r"(?:week|month|year)|in\s+20\d{2})$","",question,flags=re.I)
    for pattern in _PATTERNS:
        match=pattern.fullmatch(question)
        if not match:
            continue
        person=" ".join(match.group("person").split()).strip(" .")
        topic=" ".join((match.groupdict().get("topic") or "").split()).strip(" ?!.")
        if person.casefold() in _PRONOUNS:
            if not history:
                return None
            previous=history[-1]["question"]
            # Avoid allowing a second named participant / noun to become an
            # unverified referent. Inherit only simple explicit scope.
            from server.retrieval.direct_discussion_router import route_direct_discussion
            earlier=route_direct_discussion(previous)
            # A second title-cased person-like topic ("Kevin") makes
            # "him" ambiguous; do not inherit that antecedent.
            if earlier and (not earlier["topic"] or
                            not re.fullmatch(
                                r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?",
                                earlier["topic"])):
                person=earlier["contact"]
            else:
                earlier=route_about_person(previous)
                if not earlier:
                    return None
                person=earlier["person"]
        # The phrase "Trey from Kevin" describes TWO roles, not a
        # literal contact name. Do not silently search for that whole phrase.
        if (person.casefold() in _BAD or
            re.search(r"\b(?:from|with|to)\b",person,re.I) or
            not _WORD.search(person) or
            len(person)>80):
            return None
        return {"person":person,"topic":topic}
    return None

def _body_has_tokens(body,person):
    name_tokens=_WORD.findall(str(person).casefold())
    body_tokens=set(_WORD.findall(str(body or "").casefold()))
    return bool(name_tokens) and all(token in body_tokens for token in name_tokens)

def verified_person_mention_hits(rest,embedding,intent,scope=None):
    """Return only message text with an explicit mention; fail closed."""
    data={
        "p_mention":intent["person"],"p_embedding":embedding,
        "p_search_text":intent["topic"],
        "p_match_count":24,
        "p_sent_after":scope["query_from"] if scope else None,
        "p_sent_before":scope["query_to"] if scope else None,
    }
    rows=rest("rpc/mm_person_mention_search","POST",data)
    if not isinstance(rows,list) or len(rows)>24:
        raise TypeError("Unexpected person mention search response")
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("Invalid person mention evidence")
        if row.get("mention_scope")!="body_mention":
            raise ValueError("Person mention search returned non-mention evidence")
        if not _body_has_tokens(row.get("body"),intent["person"]):
            raise ValueError("Person mention evidence does not mention requested person")
        if not isinstance(row.get("guid"),str) or not row["guid"]:
            raise ValueError("Person mention evidence has no stable source")
    return rows,len(rows)
