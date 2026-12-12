# Open-ended date planning

A new question, “What are my future plans?”, failed at date interpretation before
message retrieval. The streaming boundary displayed a generic scope-change error,
although the user had not changed an earlier request.

The date planner now distinguishes upcoming activities from longer-term goals.
It asks for clarification when the meaning or horizon is unresolved, without
inventing a finite end date. A bounded activity period constrains event dates,
leaving earlier message arrangements available. Undated goals remain a topic.

Date outputs still require finite, ordered ISO dates and grounded phrases.
One malformed interpretation gets at most one repair. If both fail validation,
the research planner asks for dates before metadata or body retrieval. Invalid
windows never become an unbounded search. Upstream HTTP/transport failures
propagate without this retry. Successful date plans do not add a repair call.
The generic request-plan error refers to a request, not “that change.”

Offline regressions cover malformed/infinite boundaries, repair exhaustion,
no database reads before clarification, provider failure propagation, earlier
arrangements, undated goals, and SSE completion with clarification. Three real
GPT-4.1 synthetic planner probes on December 11, 2026 produced the expected outcomes
at an estimated $0.005502. These test date interpretation, not end-to-end retrieval.
An additional prompt instruction prevents clarification from implying calendar
access. Rates are estimates from the existing metrics code, not invoices.
