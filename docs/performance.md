# Research performance baseline

The primary read-only AI research pipeline records timing and reported token usage
without recording questions, message text, names, contact IDs, source IDs, headers,
URLs, signed state, model output or exception text. No new analytics service or
message store is introduced. Existing authenticated answer responses include a
`performance` object, and Render's application logs receive one
`research_performance` JSON record on completion, failure or cancellation. Existing
Render log access/retention applies. Exact calculators and older search routes are
outside this measurement's scope. Authentication, server queueing and network
transfer are not included in the server timer.

`server/observability/research_metrics.py` is independent of HTTP, the database and AI prompts.
It wraps the existing request adapters, so it adds no AI calls and changes no
search or verification rules. Context-local phase accounting also works in the
stream worker and resets on every exit path. Calls are bounded; overflow marks
coverage incomplete. Unknown model strings and response fields never enter logs.

Measurements include:

- Server elapsed time in setup, planning, searching and verification.
- Time until the first accepted paragraph is ready on the server, which excludes
  browser/network delay. Null means no paragraph was released; it does not mean
  zero latency.
- Per-call elapsed time for model requests, whole-answer reviews, paragraph
  reviews, embeddings and database reads. These are components of phase elapsed
  time; do not add both breakdowns together.
- Reported input, cached-input and output tokens, including every planner retry
  and paragraph review. Failed or unreported usage is marked unknown, never free.
- A versioned standard-rate USD estimate and an explicit completeness flag. The
  numeric subtotal can be zero even when spend is unknown: always check
  `estimate_complete` and `unpriced_or_unknown_calls`. Missing cache detail uses
  uncached pricing and is labelled `cache_assumed_uncached`. Unknown models,
  unsupported service tiers, malformed usage and overflow invalidate a complete
  estimate. Costs exclude hosting, database charges, taxes, credits and discounts;
  usage never returned by an upstream failure cannot be reconstructed.

Rates were checked on 2026-11-30 against OpenAI's official model pages:
[GPT-4.1](https://developers.openai.com/api/docs/models/gpt-4.1),
[GPT-4.1 mini](https://developers.openai.com/api/docs/models/gpt-4.1-mini), and
[text-embedding-3-small](https://developers.openai.com/api/docs/models/text-embedding-3-small).
Estimates are not invoices. Update the versioned table when pricing changes; future
model names are deliberately unpriced until verified.

The browser controller also keeps `client_performance` on completed turns in this
tab's memory: request-start to first verified paragraph DOM insertion, and to
complete response receipt. DOM insertion is not a paint measurement. These numbers
are not logged, stored in browser storage or sent as follow-up history. Stopped,
failed and atomic JSON answers do not manufacture a first-paragraph value. Browser
figures and the synthetic server baseline are separate measurements.

## Repeating the baseline

Use a disposable database populated with `tests/evaluation/fixture.sql`; the fixture
marker prevents using an ordinary message database. Keep the API key in the ignored
local `.env` file. With `MESSAGEMIND_EVAL_DATABASE_URL` set to that disposable DB:

```sh
python3 -m tests.evaluation.run --baseline --repeats 2 --metrics-only \
  --env-file .env --output /tmp/messagemind-performance.json
```

This runs nine turns per pass: moving and scope-aware follow-ups, history-wide
conversation analysis, a booking arranged across days, and a short summary plus
three tone observations. The real AI and production retrieval SQL run against
fictional messages. Existing gold checks evaluate identity, date, thread,
completeness, concrete details and citations alongside timing. The baseline mode
uses verified paragraph delivery automatically. `--metrics-only` excludes answer
text and planning traces from its output. Each case/turn is reported separately,
with pass counts, medians and ranges. Failures remain in the sample rather than
being hidden from the quality result.

Semantic candidates and embedding vectors/usage are stubbed in this fixture runner.
Local PostgreSQL timing excludes production Supabase network latency. The sample
is small, repeated and potentially warm-cache; it is an exploratory baseline, not a
production benchmark, statistical percentile, SLA, or guaranteed cost per question.
Compare future candidates using the same questions, configuration and quality gates
before trading accuracy for speed or cost.

## Initial result: November 30, 2026

[Versioned numeric baseline](../tests/evaluation/baselines/2026-11-30.json)
records two sequential passes over nine turns (18 answers). All 18 passed the
existing evidence checks. GPT-4.1 made 176 actual model calls; two additional
embedding adapter invocations were synthetic stubs and had no measured API usage.

| Measurement | Observed result |
| --- | --- |
| Median server completion | 10.93 seconds |
| Completion range | 8.86–17.00 seconds |
| Median first verified paragraph ready | 9.84 seconds |
| Median estimated AI cost per answer | $0.0249 |
| Estimated AI cost range per answer | $0.0137–$0.0731 |
| Estimated AI cost for the entire 18-answer run | $0.5358 |

Every observed model call returned usable usage with known standard pricing.
Verification accounted for approximately 59% of estimated AI spend. Planning
accounted for approximately 41% of phase elapsed time, verification 34%, and
searching 25%. The local database portion was approximately 2% of aggregate elapsed
time; this is not evidence that production Supabase latency is negligible.

The next experiment should target the repeated planning round trips while keeping
identity/date/scope validation, followed by reducing repeated verification input.
Neither optimization is implemented by this measurement change. Any candidate
must pass the same evidence cases before comparing speed and estimated spend.
