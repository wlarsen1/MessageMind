"""Read-only model tool contracts and runtime argument validation."""
from copy import deepcopy

FILTERS = {
    "scope": {"type": "string", "enum": ["all", "direct", "author", "group"]},
    "target": {"type": "string", "maxLength": 20,
               "description": "C handle for direct/author, G handle for group, empty for all."},
    "start_date": {"type": ["string", "null"], "maxLength": 10,
                   "description": "Inclusive local YYYY-MM-DD, or null for no lower bound."},
    "end_date": {"type": ["string", "null"], "maxLength": 10,
                 "description": "Inclusive local YYYY-MM-DD, or null for no upper bound."},
    "direction": {"type": "string", "enum": ["either", "Sent", "Received"]},
}
QUERY = {"type": "string", "maxLength": 300,
         "description": "Topic words only. Empty for a whole-day list or relationship/tone analysis."}


def function_tool(name, description, properties):
    return {"type": "function", "function": {
        "name": name, "description": description, "strict": True,
        "parameters": {"type": "object", "properties": properties,
                       "required": list(properties), "additionalProperties": False},
    }}


TOOLS = [
    function_tool("find_contact", "Resolve a saved contact or family label such as my mom. "
                  "Required before direct or author retrieval. Ambiguity requires the owner's selection.",
                  {"name": {"type": "string", "minLength": 2, "maxLength": 100}}),
    function_tool("find_group", "Find named group threads and their date ranges. "
                  "Stable chat IDs distinguish duplicate names. Never guess among same-named groups.",
                  {"name": {"type": "string", "minLength": 1, "maxLength": 100}}),
    function_tool("read_messages", "Read an exact filtered message population. Returns total count, "
                  "page and citations. Use oldest with limit 1 for first/earliest, newest for last, "
                  "random for a random text. Use multiple pages or date ranges for broader analysis.",
                  {**FILTERS, "query": QUERY,
                   "order": {"type": "string", "enum": ["oldest", "newest", "relevance", "random"]},
                   "limit": {"type": "integer", "minimum": 1, "maximum": 12},
                   "offset": {"type": "integer", "minimum": 0, "maximum": 1000}}),
    function_tool("search_topic", "Search a topic within the specified scope. Results are relevance "
                  "samples, not complete counts or earliest/latest proof. Try alternate topic words "
                  "or read_messages when evidence is missing. Author scope includes that contact's group messages.",
                  {**FILTERS, "query": {"type": "string", "minLength": 1, "maxLength": 300}}),
    function_tool("search_event_plans", "Investigate arrangements for an EVENT date. "
                  "Searches messages from the preceding three weeks as well as the event day. "
                  "Use this for plans, appointments or commitments, including 'plans today'. "
                  "Message timestamps alone do not establish the event date.",
                  {"scope": FILTERS["scope"], "target": FILTERS["target"],
                   "event_start_date": {"type": "string", "minLength": 10, "maxLength": 10},
                   "event_end_date": {"type": "string", "minLength": 10, "maxLength": 10},
                   "query": QUERY}),
    function_tool("message_activity", "Verify who exchanged messages or which groups had activity "
                  "in a message-date window. This computes activity, not plans or event dates.",
                  {"kind": {"type": "string", "enum": ["list_people", "count_people", "groups", "presence", "message_count"]},
                   "target": FILTERS["target"],
                   "start_date": {"type": "string", "minLength": 10, "maxLength": 10},
                   "end_date": {"type": "string", "minLength": 10, "maxLength": 10},
                   "direction": {"type": "string", "enum": ["total", "sent", "received"]}}),
    function_tool("read_thread", "Read a verified thread chronologically across time gaps. "
                  "Use around for both sides of a source, then older/newer with a returned source "
                  "as cursor to gather the proposal, acceptance and booking confirmation.",
                  {"source_id": {"type":"string","maxLength":10},
                   "mode": {"type":"string","enum":["around","older","newer"]},
                   "cursor_source_id": {"type":["string","null"],"maxLength":10},
                   "page_size": {"type":"integer","minimum":1,"maximum":12}}),
    function_tool("open_context", "Read chronological context from the same stable thread across gaps of hours or days. "
                  "Only source IDs returned in this request are accepted. Identify speakers separately.",
                  {"source_ids": {"type": "array", "minItems": 1, "maxItems": 6,
                                  "items": {"type": "string", "maxLength": 10}}}),
    function_tool("count_messages", "Compute exact sent, received and total counts in the scope and "
                  "date range. A topic query counts literal/full-text matches, not every semantic mention.",
                  {**FILTERS, "query": QUERY}),
]
SCHEMAS = {tool["function"]["name"]: tool["function"]["parameters"] for tool in TOOLS}


def validate_arguments(name, arguments):
    schema = SCHEMAS.get(name)
    if schema is None or not isinstance(arguments, dict) or set(arguments) != set(schema["required"]):
        raise ValueError("Unknown tool or invalid argument fields")
    for key, value in arguments.items():
        rule = schema["properties"][key]
        types = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
        actual = ("null" if value is None else "string" if isinstance(value, str) else
                  "integer" if type(value) is int else "array" if isinstance(value, list) else "invalid")
        if actual not in types:
            raise ValueError("Invalid argument type")
        if value is None:
            continue
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError("Invalid argument option")
        if actual == "string" and not rule.get("minLength", 0) <= len(value) <= rule.get("maxLength", 500):
            raise ValueError("Invalid argument length")
        if actual == "integer" and not rule["minimum"] <= value <= rule["maximum"]:
            raise ValueError("Argument outside supported range")
        if actual == "array" and (not rule["minItems"] <= len(value) <= rule["maxItems"]
                                  or any(not isinstance(item, str) or len(item)>10 for item in value)):
            raise ValueError("Invalid source references")


ANSWER_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "message_answer",
        "strict": True,
        "schema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "insights": {"type": "array", "maxItems": 5, "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {
                        "claim_type": {"type":"string","enum":["message","calculation","absence"]},
                        "text": {"type": "string", "maxLength": 700},
                        "source_ids": {"type": "array", "items": {"type": "string"}},
                        "fact_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["claim_type", "text", "source_ids", "fact_ids"],
                }},
                "insufficient_evidence": {"type": "boolean", "description":
                    "True when requested facts cannot be verified, even if a supported caveat or related observation can be given."},
                "clarification": {"type": "string", "maxLength": 500},
            },
            "required": ["insights", "insufficient_evidence", "clarification"],
        },
    },
}


# Match the delivery boundary in the provider's structured output contract too.
# A paragraph reviewer must not split one candidate into multiple output blocks.
PARAGRAPH_FORMAT = deepcopy(ANSWER_FORMAT)
PARAGRAPH_FORMAT['json_schema']['name'] = 'message_paragraph'
PARAGRAPH_FORMAT['json_schema']['schema']['properties']['insights']['maxItems'] = 1
