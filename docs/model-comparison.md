# GPT-4.1 versus GPT-6.2 Sol: small MessageMind pilot

Measured December 1, 2026. The production model remains GPT-4.1.
[Content-free numeric results](../tests/evaluation/baselines/2026-12-01-model-pilot.json).

| Completed-question comparison | GPT-4.1 | GPT-6.2 Sol |
| --- | --- | --- |
| Passed existing evidence checks | 3/3 | 3/3 |
| Mean server answer time | 11.47 seconds | 23.36 seconds |
| Estimated standard API cost for three completed answers | $0.09207 | $0.08851 |
| Model requests for those answers | 29 | 28 |

The questions were the same short conversation summary, a three-observation tone
follow-up, and a plan lookup whose evidence spans several days. Both models used
the same fictional SQL fixture, server-enforced identities/dates/scopes, read-only
tools, whole-answer review, paragraph reviews and deterministic citation gates.
This pilot found no difference in pass rate. It does not establish equal general
intelligence, prove that either model never invents claims, or estimate a production
accuracy rate. No model switch is justified by three easy-to-moderate cases alone.

Sol was about twice as slow and approximately 4% cheaper in this completed-answer
sample. These are observational results, not guarantees: each turn ran once, cache
states varied, the GPT-4.1 booking result was reused from the earlier pilot, and the
models require different API transports. An earlier GPT-4.1 follow-up could not
complete and was retried with its setup summary; the failed attempt remains in
cost accounting but is not silently counted as a completed accurate answer.

## Compatibility and cost accounting

GPT-4.1 used the existing Chat Completions requests and original output budgets.
Sol used an isolated evaluation-only Responses adapter, low reasoning effort,
a 4096-token output budget including reasoning, a 30-minute implicit prompt cache,
standard service tier, and `store: false`. Stable system instructions become a
leading developer message. Function schemas, choices, arguments and tool outputs
are preserved. Encrypted reasoning items are replayed in order during tool loops.
Incomplete responses never execute partially generated tool arguments. Production
API handling, research prompts, search logic and model configuration are unchanged.

The adapter prices reported input, cached input, cache writes by lifetime and total
output tokens. Reasoning is included in total output and is never charged a second
time. Missing or inconsistent billing fields produce an unknown estimate rather
than a free request. This pilot did not reliably distinguish an absent reasoning
breakdown from a zero breakdown, so it makes no separate reasoning-token claim.
Rates were verified against the official
[GPT-4.1 model page](https://developers.openai.com/api/docs/models/gpt-4.1),
[GPT-6.2 Sol model page](https://developers.openai.com/api/docs/models/gpt-6.2-sol),
and [prompt-cache accounting guide](https://developers.openai.com/api/docs/guides/prompt-caching).
The [migration guide](https://developers.openai.com/api/docs/guides/latest-model)
explains why Sol tool calling uses Responses.

Reported estimated API spend was $0.15331 for the final successful test session and
$0.21455 across all comparison attempts, including earlier controls and a partial
Sol run. Failed requests without usage are unknown and excluded from these known
subtotals; these are not reconciled invoices. Earlier Responses requests were
rejected for missing `api.responses.write` before the user-approved key permission
change propagated. No further key permissions or production models were changed.

## Reproduce a bounded comparison

Use the dedicated disposable fixture database described in
[the performance guide](performance.md), and a private ignored `.env` file.
With `MESSAGEMIND_EVAL_DATABASE_URL` set:

```sh
python3 -m tests.evaluation.model_pilot --env-file .env \
  --output /tmp/messagemind-model-pilot.json
```

By default this runs three answer turns per model. `--model gpt-4.1` or
`--model gpt-6.2-sol` limits it to one model. `--case tone_paragraph_followup` runs
only the two-turn summary/follow-up, and `--case multi_day_booking` runs only the
plan question. Every invocation emits a numeric `API_COST` record and every
completed or failed answer emits a `TURN_RESULT` record. The report excludes
message bodies, prompts, model text, API keys and encrypted reasoning material.
It saves incrementally so failures do not erase already incurred reported costs.

Do not rerun the whole pilot to diagnose an authorization issue. Check the safe
HTTP status/scope diagnostics first. No paid test runs in CI. `python3 -m unittest
tests.evaluation.test_model_pilot` verifies price calculations, malformed usage handling,
Responses tool/schema conversion, encrypted replay and incomplete-call rejection
without an API key.

## Harder comparison: December 1, 2026

[Content-free results, including every call's usage and cost](../tests/evaluation/baselines/2026-12-01-harder-model-comparison.json).
Five scenarios covered ambiguous contacts, duplicate group names, unnamed locations,
an author-to-direct-chat scope change, and correcting a contact after clarification.
Seven turns were intended for each model. No failed question was retried.

| Result | GPT-4.1 | GPT-6.2 Sol |
| --- | --- | --- |
| Passed / attempted | 7 / 7 | 4 / 6 |
| Skipped dependent follow-ups | 0 | 1 |
| Mean time for the six turns both attempted | 7.57 seconds | 11.59 seconds |
| Estimated cost for those six turns | $0.08496 | $0.08075 |
| Estimated cost for all attempted turns | $0.10665 | $0.08075 |

Both models passed contact and group ambiguity checks and the contact-correction
sequence. Sol failed `message_dates` expectations on `missing_location_evidence`
and the first `scope_only_transition` turn. The dependent scope-change follow-up
was therefore skipped, rather than marked as a pass or run with invalid history.
Other assertions on those two turns passed; the failures do not establish that
Sol invented locations or mixed threads. The numeric baseline preserves the grader's
failure classifications, not generated prose or actual planned date windows, so
it cannot explain exactly which date boundary Sol chose. There were no reported
transport exceptions in this run.

Known estimated API spend for this additional experiment was **$0.1874008**.
Every completed call supplied priceable usage. This is an estimate, not invoice
reconciliation, and includes failed-answer costs. It is separate from the earlier
pilot's $0.21455 known subtotal. No other paid tests were run during this experiment.

The recommendation remains **keep GPT-4.1**. Sol showed no accuracy advantage in
this sample and took longer on the six matched turns. These are single observations
using fictional SQL data, stubbed semantic retrieval/embeddings, uncontrolled cache
states and the different API transports described above. They do not establish
general model quality or a production failure rate.

To select the harder cases explicitly, add these flags to the command above:

```sh
--case ambiguous_jordyn --case duplicate_group_name \
--case missing_location_evidence --case scope_only_transition \
--case contact_correction_after_clarification
```

The original three-turn pilot remains the default; adding selectable cases does
not automatically expand paid runs. New reports record intended turn counts so
skipped follow-ups remain visible. CI runs only offline and fixture checks.

Next, improve failure diagnostics to retain safe structured planned-date fields
before investigating Sol's date interpretation. Any later model-switch decision
should use a deliberate repeated, interleaved comparison with failures and all costs
retained. No production model, search logic or key permissions changed here.
