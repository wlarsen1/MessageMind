"""Small, untrusted browser-session follow-up context for Ask MessageMind.

No conversation state is persisted server-side. Source IDs sent by the browser
are treated as hints only and must be re-read from Supabase before use.
"""
import re
from server.retrieval.date_retrieval import resolve_dates, mentions_supported_date

MAX_TURNS = 3
MAX_REUSED_SOURCES = 4
GUID = re.compile(r"^[^\x00-\x1f\x7f]{1,250}$")

def validated_history(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_TURNS:
        raise ValueError("At most three previous turns are allowed")
    turns = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Invalid follow-up history")
        question, answer, refs = item.get("question"), item.get("answer"), item.get("source_guids")
        if not isinstance(question, str) or not 3 <= len(question.strip()) <= 500:
            raise ValueError("Invalid previous question")
        if not isinstance(answer, str) or len(answer) > 2600:
            raise ValueError("Invalid previous answer")
        if not isinstance(refs, list) or len(refs) > 6 or not all(
            isinstance(g, str) and GUID.fullmatch(g) for g in refs
        ):
            raise ValueError("Invalid previous source references")
        turns.append({"question": question.strip(), "answer": answer,
                      "source_guids": list(dict.fromkeys(refs))})
        state=item.get('request_state')
        if state is not None:
            if not isinstance(state,str) or not 1<=len(state)<=4096:
                raise ValueError('Invalid conversation context')
            turns[-1]['request_state']=state
    return turns

def resolve_followup_date(question, history, tz):
    """Explicit current date always wins. Ambiguous temporal requests fail closed."""
    scope = resolve_dates(question, tz)
    if scope is not None:
        return scope, False
    if mentions_supported_date(question):
        raise ValueError("This question contains an ambiguous or unsupported date. Ask about one period at a time.")
    for turn in reversed(history):
        previous = turn["question"]
        if mentions_supported_date(previous):
            earlier_scope = resolve_dates(previous, tz)
            if earlier_scope is not None:
                return earlier_scope, True
            break
    return None, False

def reused_guids(history):
    """Prefer the most recent actual cited source IDs, never client-supplied text."""
    output = []
    for turn in reversed(history):
        for guid in turn["source_guids"]:
            if guid not in output:
                output.append(guid)
            if len(output) == MAX_REUSED_SOURCES:
                return output
    return output

def contextual_query(question, history):
    if not history:
        return question
    # Embedding input remains short, and previous model answers are NEVER
    # included in retrieval queries (they might have hallucinated facts).
    return "Prior question: " + history[-1]["question"] + "\nFollow-up question: " + question
