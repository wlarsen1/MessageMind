# Chronological lookup performance and database failures

A live first-message question resolved the contact correctly, but its
`mm_tool_messages` request was canceled after approximately 8.2 seconds with SQLSTATE
57014. The investigator treated the upstream error as a correctable tool-result
error and subsequently returned an empty-evidence answer. This did not establish
that the contact had no messages.

## Query change

The old direct-chat lookup materialized sender identities for every direct thread
and repeatedly checked that population while filtering message rows. The upgraded
query first finds threads containing the requested normalized sender, then verifies
**all received senders across each candidate thread’s complete history**. Date and
direction filters apply only after identity verification. Candidate identification
does not itself verify ownership. Two partial expression indexes support the sender
and stable-thread lookups. Exact counts, sorting, pagination and RPC arguments are
unchanged. Display labels remain a fallback only for legacy records without chat IDs.
The verified threads join directly to messages in a separate direct-scope branch.
Other scopes use a mutually exclusive UNION ALL branch. This removes the remaining
correlated membership check beneath the multi-scope OR predicate.
No message rows, grants, timeout settings, or identity-normalization rules change.

Fresh installs use `message_tools.sql`. Existing installations apply
`sql/migrations/chronological_query_speed.sql`; the compatible function replacement
keeps existing grants. The migration is idempotent. It creates indexes in a
transaction and can briefly block writes during index creation. Preserve the old
function definition before deployment; removing the new indexes is unnecessary
for a function-only rollback. No database credentials belong in the repository.

## Error boundary

Typed upstream database errors now escape the investigator loop and its empty-search
recovery path. They produce a JSON error or terminal SSE error, rather than an
insufficient-evidence answer. Local argument/scope validation remains correctable.
Private traces retain only the safe SQLSTATE, HTTP status and service classification;
raw response bodies, queries and credentials remain excluded. A canceled query
gets a retryable database-cancellation message; generic database errors remain
separate from OpenAI failures. Unknown or unreported AI usage remains unknown.

## Local measurement

Measured December 3, 2026 in an isolated PostgreSQL instance, with 50,000 generated
messages across 1,000 direct threads, plus the existing small acceptance fixture.
Each direction ran once, with the same target and an eight-second statement limit.
The timing includes local process/connection overhead. No private messages or
OpenAI requests were used. The local old query completed; the live eight-second
cancellation was not reproduced on this different hardware.

| Oldest lookup | Before | After |
| --- | --- | --- |
| Both directions | 0.8769 s | 0.1225 s |
| Sent only | 0.8643 s | 0.1269 s |
| Received only | 0.8693 s | 0.1604 s |

All returned identical message IDs and exact counts. This is approximately a 5–7×
improvement in a small local sample, including the new indexes; it is not a
production latency guarantee or a statistically controlled benchmark.

`tests/sql/chronological_scale.sql` adds 50,000 fictional rows inside a rolled-back
transaction. It checks earliest/latest/direction/count lookups, missing identities,
normalized phone variants, duplicate labels, sent-only threads, conflicting senders
outside the selected date window, a generic cached plan, and backend-only grants.
A six-second statement guard catches severe regressions without asserting a tiny
machine-specific duration. CI runs it through the existing fixture setup, including
two applications of the upgrade. Python tests compare fresh/upgrade RPC bodies and
verify database-error propagation; browser tests verify fixed, non-sensitive errors.

## Production follow-up

The first candidate-thread optimization still canceled after about 8.1 seconds in
production, despite the local improvement. Replacing the remaining correlated
membership check with a direct join completed the backend-role production query
in 713.62 ms under the unchanged eight-second limit. This was a direct SQL timing
check without an OpenAI request; it is one observation, not a latency guarantee.

The same local sample with the join took 0.1264 s (both directions), 0.0648 s
(sent), and 0.0498 s (received), with identical counts and message IDs. The SQL
regression now also covers a 7,000-message fictional contact under a generic plan.
