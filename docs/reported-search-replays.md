# Reported search failures: traced replay

December 1, 2026. GPT-4.1 remains the production model.
[Recorded attempts](../tests/evaluation/baselines/2026-12-01-reported-search-replays.json).

Three question styles from earlier reports now have explicit evaluation cases:

- “What are the vibes with my conversation with Kate?” must use Kate’s verified
  direct thread, exclude Katie’s citations, and produce supported observations.
  A tone question does not have to name an unrelated venue to pass.
- “What messages did I get on August 15, 2025?” must use the local calendar day
  and received direction, including both midnight boundary cases.
- “Do I have any plans today?” is replayed at November 21, 2026. It must interpret
  an event date, reach the earlier same-thread Saturday agreement, venue/time and
  booking confirmation, and exclude the same-named decoy from the answer.

The actual AI attempts did **not** establish a pass or search failure. All three
were rejected with HTTP 429 on the first date-planning request. Their traces
showed no completed planning and no message searches. A single diagnostic request
also returned 429. Its then-current allowlist did not retain a specific code, so
neither exhausted credits nor a particular rate/spend limit is verified. This
result concerns the local evaluation key; production may have separate settings.

No billable usage was returned. The known cost subtotal is $0 with incomplete
coverage, not a claim of a reconciled zero charge. No further paid requests were
made, and no billing/limit/key/model settings were changed.

## Changes prompted by the trace

Previously the primary answer boundary reduced provider failures to a generic
investigation error. A typed, sanitized upstream error now preserves HTTP status
and only allowlisted provider codes. JSON and SSE distinguish account/credit
limits, explicit throttling, access failures, and an unclassified 429. Unknown
429s stay unknown. The UI never displays a provider’s free-form error message or
claims messages are missing because the provider rejected a request. The private
trace identifies the service, status, safe code when available, and failure stage.

The replay runner stops the remaining scenarios after a provider HTTP rejection.
The results stay failures rather than being silently retried into passes. Report
summaries omit names, message text, query text, raw provider data and credentials;
retained IDs belong only to the fictional fixture. Primary search prompts and
retrieval algorithms were not changed without evidence of a retrieval defect.

Error classification follows OpenAI’s
[error-code documentation](https://developers.openai.com/api/docs/guides/error-codes).
A 429 can represent rate, credit, spend or usage limits; blindly repeating billing
or quota failures does not restore access. No automatic retry is added here.

## Offline verification and reproducing

`python3 -m tests.evaluation.run --check-fixtures` now checks the reported event
boundaries against production SQL: discovery includes lead-up messages, and an
older thread page supplies the day/venue/booking chain without switching threads.
Global candidate searches can legitimately include other conversations; those are
distinct from same-thread context or final supporting citations. The date lookup
also checks the entire received-message fixture population for the requested day.
Contact isolation remains checked against the verified Kate/Katie identities.
These checks run without an API key in GitHub CI.

Offline regressions also cover request-local trace classification, sanitized
provider codes, JSON/SSE error contracts, unknown usage, literal browser messages,
stop-on-rejection behavior, and the historical clock restoring both server modules.
The clock override is evaluation-only and opt-in per case. Production uses real time.

Once API access is available, set `MESSAGEMIND_EVAL_DATABASE_URL` to the dedicated
fictional fixture database and run a bounded selection:

```sh
python3 -m tests.evaluation.replay_failures --env-file .env \
  --case reported_today_plans --output /tmp/messagemind-replay.json
```

Omitting `--case` selects all three cases, once each, with verified paragraph
delivery. Every returned API usage record emits a numeric cost update. Reports
save incrementally and preserve actual planned dates, scope, thread references,
search counts and failure classifications. Semantic candidates and embeddings are
stubbed; this does not measure production search quality or Supabase latency.

Follow-up: API access was restored and these replays exposed an event-context gap.
The [event-context fix and retained before/after results](event-plan-context.md)
document the correction, stronger sufficiency acceptance, final three passing
controlled cases, all failed attempts, and their usage costs. The rejected attempts
above remain historical failures with unknown usage coverage.
