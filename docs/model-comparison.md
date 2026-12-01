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
tests.test_model_pilot` verifies price calculations, malformed usage handling,
Responses tool/schema conversion, encrypted replay and incomplete-call rejection
without an API key.

## Next experiment

Keep GPT-4.1 as the current default. Before considering a switch, evaluate harder
ambiguous follow-ups, person/group scope changes, and missing-evidence cases. A
broader comparison should use multiple interleaved repetitions and report failures,
API transport, reasoning effort, cache conditions and every test's cost. These
experiments require deliberate scope rather than automatic repeated paid suites.
