# Open-ended date planning

A new question, “What are my future plans?”, failed at date interpretation before
message retrieval. The streaming boundary displayed a generic scope-change error,
although the user had not changed an earlier request.

The date planner distinguishes supplied search constraints from dates the owner
wants to discover. “When is Secret Santa?” searches the event topic without
requiring a year or date range. Missing dates leave both windows null; they do
not imply an arbitrary recent-message cutoff. The investigator opens same-thread
context to establish dates, changes and cancellations from cited messages. Several
plausible events should be distinguished using the evidence before asking which
one is meant. A date absent from the evidence must remain unverified.

Open-ended activities can also be researched without requiring an end date.
Clarification may distinguish genuinely ambiguous goals from activities, but does
not require the owner to provide a date range. A supplied bounded activity period
still constrains event dates, leaving earlier message arrangements available.
Undated goals remain a topic.

Date outputs still require finite, ordered ISO dates and grounded phrases.
One malformed interpretation gets at most one repair. If both fail validation,
the research planner asks for dates before metadata or body retrieval. Invalid
windows never become an unbounded search. This differs from a valid plan with no
user-supplied date constraint; bounded tools and retrieval budgets still apply.
Upstream HTTP/transport failures
propagate without this retry. Successful date plans do not add a repair call.
The generic request-plan error refers to a request, not “that change.”

Offline regressions cover malformed/infinite boundaries, repair exhaustion,
no database reads before clarification, provider failure propagation, earlier
arrangements, undated goals, and SSE completion with clarification. Three real
GPT-4.1 synthetic planner probes on December 11, 2026 produced the expected outcomes
at an estimated $0.005502. These test date interpretation, not end-to-end retrieval.
An additional prompt instruction prevents clarification from implying calendar
access. Rates are estimates from the existing metrics code, not invoices.

The subsequent event-discovery change passed 365 offline Python tests and 36
frontend tests. Four GPT-4.1 date-planner probes checked undated Secret Santa,
reunion and general plans questions, plus an explicit seven-day event constraint
($0.008060 estimated). Two complete investigations against synthetic messages
found a date in same-thread context and kept work/friends events separate with
their own citations ($0.035110 estimated). These used no private message bodies
and do not establish coverage of a particular user's synchronized history.
