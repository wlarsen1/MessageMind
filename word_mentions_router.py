"""Exact ranked conversation mentions of a word; no AI embeddings or samples."""
import re

_CONVERSATION=re.compile(r"\b(?:conversations?|chats?|threads?)\b",re.I)
_RANK=re.compile(r"\b(?:most|top|frequently|often|highest)\b",re.I)
_TERM_PATTERNS=(
    re.compile(r"\b(?:name|word|term)\s+['\"]?([A-Za-z]{2,40})['\"]?\b",re.I),
    re.compile(r"\b(?:mention(?:s|ed|ing)?|include(?:s|d)?|contain(?:s|ed)?)\s+"
               r"(?:the\s+)?['\"]?([A-Za-z]{2,40})['\"]?\b",re.I),
    re.compile(r"\b([A-Za-z]{2,40})\s+(?:is|was|were)?\s*mention(?:ed|s)?\b",re.I),
)
_RESERVED={"the","name","word","most","which","what","how","often","many",
           "messages","people","conversation","chats","threads","term"}

def route_word_mentions(question):
    """Intentionally narrow: don't intercept normal questions about a person."""
    if not (_CONVERSATION.search(question) and _RANK.search(question)):
        return None
    if not re.search(r"\b(?:mention|mentioned|mentions|include|includes|"
                     r"included|contain|contains|contained|appear|appears|name|word)\b",question,re.I):
        return None
    for pattern in _TERM_PATTERNS:
        found=pattern.search(question)
        if found:
            word=found.group(1)
            if word.casefold() in _RESERVED:
                continue
            group_only=bool(re.search(r"\bgroup\s+chats?\b",question,re.I))
            direct_only=(not group_only and bool(re.search(
                r"\b(?:personal|private|direct|one[ -]?on[ -]?one)\b",question,re.I)))
            return {"word":word,"direct_only":direct_only,"group_only":group_only}
    return None

def word_mentions_answer(rest,intent):
    result=rest("rpc/mm_conversation_word_mentions","POST",{
        "p_word":intent["word"],
        "p_direct_only":intent["direct_only"],
        "p_group_only":intent.get("group_only",False),
        "p_limit":10
    })
    if not isinstance(result,dict) or not isinstance(result.get("ranked_conversations"),list):
        raise TypeError("Unexpected exact mention-count response")
    matches=result["ranked_conversations"]
    total=int(result.get("matching_messages") or 0)
    count=int(result.get("conversation_count") or 0)
    if total<0 or count<0 or len(matches)>10:
        raise ValueError("Invalid mention-count metadata")
    scope=("verified personal one-to-one conversations" if intent["direct_only"]
           else "stored group conversations" if intent.get("group_only")
           else "stored direct and group conversation labels")
    if not matches:
        answer=(f'I found no stored messages containing the word "{intent["word"]}" '
                f"in {scope}. This does not rule out unsynchronized messages.")
    else:
        ranking="; ".join(
            f'{idx}. {str(row.get("label") or "Unnamed conversation")[:150]} '
            f'({int(row.get("matching_messages") or 0):,} matching messages)'
            for idx,row in enumerate(matches,1)
        )
        answer=(f'The {scope} mentioning "{intent["word"]}" most are: {ranking}. '
                f'Across {count:,} matching stored conversation labels, '
                f'{total:,} messages contain the word.')
        if count>len(matches):
            answer+=f" Showing the top {len(matches)} labels."
    answer+=(" Counts are of messages containing the whole word, not how often it appears "
             "inside a message. Saved conversation labels can change or overlap; "
             "these results reflect synchronized messages only.")
    return {
        "answer":answer,"sources":[],"retrieval_mode":"word_mentions",
        "insufficient_evidence":False,"context_count":0,
        "mention_stats":{"word":intent["word"],
                         "matching_messages":total,
                         "conversation_count":count,
                         "direct_only":intent["direct_only"],
                         "group_only":intent.get("group_only",False)}
    }
