# Event plans: automatic thread context and calendar grounding

December 1, 2026. [Recorded before/after results](../tests/evaluation/baselines/2026-12-01-event-context-fix.json).
GPT-4.1 remains the production model.

After API access was restored, the Kate/Katie and calendar-day replays passed.
The generic “Do I have any plans today?” replay failed: its plan correctly used
November 21 as the event date, but the topic search missed and the six-message
lead-up page did not include Kate’s earlier venue or Saturday agreement. The
booking confirmation was present. The investigator opened an unrelated newer
project thread instead, and verification did not recover the omitted booking.

## Change

Event retrieval now automatically expands selected anchors from up to four stable
threads, with a four-message page size per side of each anchor. The existing
read-thread validation, message-date constraints, 36-source/32,000-character evidence bounds
and partial-coverage notices remain authoritative. Threads are hydrated once per
request. Other topic lookups keep their existing two-thread, three-message context
budget. This does not search every conversation or establish complete coverage.

Sources carry their calculated local sent weekday. Review receives a bounded
calendar table: for each source, the next occurrence on/after its local sent date
and the following occurrence for the relevant weekdays. These are calendar facts,
not extracted or verified events. The model still has to ground the weekday in the
message and its same-thread agreement. The reviewer can distinguish an earlier
Friday discussion from a Saturday booking and need not demand a literal calendar
date when a weekday reference and timestamp establish it.

Verified event claims also retain their already-loaded same-thread context citations.
This preserves date/venue/acceptance evidence split across messages when the model
omits a supporting reference. It adds no new unreviewed text, crosses no thread
boundary, and does not make unsupported claims valid. Invalid original citations
remain rejected; non-event citation behavior is unchanged. Context citations may
include neighboring material; they are not all independent event assertions.

No new phrase-routing patterns, contact aliases, model change, paid tool or extra
model verification call was added. The bounded context adds database reads, and
calendar/context data can increase model input tokens. The replay command has an
explicit `--include-fixture-answer` option for local diagnosis of fictional output;
this text is excluded from the committed result artifact.

## Validation and limits

The final acceptance requires both grounded supporting citations and sufficient
evidence for the booking, rather than merely finding related messages. Initial
failures, uncertainty and the missing date citation remain in the artifact. One
earlier apparent pass is explicitly regraded under this stronger acceptance.

Final controlled results on the same code:

| Case | Result | Estimated API usage |
| --- | --- | --- |
| Kate/Katie vibe question | Passed | $0.016640 |
| Received messages on August 15, 2025 | Passed | $0.018872 |
| Today’s previously arranged booking | Passed | $0.023256 |

Total final-case usage was $0.058768. All restoration/debug/final test attempts in
this experiment together cost an estimated **$0.226314**, including failed answers.
Every completed call reported priceable usage. Credit purchases are not usage costs
and are not included here; earlier rejected calls without usage remain unknown.

Offline regressions cover a booking in the third candidate thread, bounded context
expansion, preserved scopes, local calendar rollover, review inputs, and retention
of same-thread date/venue/confirmation citations without adding another thread.
The real PostgreSQL fixture check requires automatic date/venue context before
any model asks for another thread page. The final offline suite passed 352 Python
and 31 Node tests, plus syntax/security/SQL checks.

This is a small fictional-data replay with stubbed semantic candidates/embeddings;
it does not measure real-user accuracy or Supabase network latency. The latest
three cases were run once each after the last production change. Previous
variability remains a limitation, not a reason to discard failed attempts.

Next: verify the deployed behavior on consented real-data questions and keep adding
observed failures to the regression set before considering broader retrieval work.
