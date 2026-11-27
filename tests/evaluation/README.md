# Retrieval evaluations

This is a versioned synthetic question-and-answer corpus for MessageMind's existing research workflow. It covers eight date interpretations and ten answer turns: inherited/replaced dates, paraphrases, an explicit historical day, duplicate group names, Kate versus Katie, ambiguous Jordyn contacts, a multi-day booking, and unverified locations.

## Free checks in CI

The SQL job creates a fresh database using `fixture.sql`, including the real message tools, stable-thread migrations and SQL acceptance assertions. It then runs:

```sh
python3 -m tests.evaluation.run --check-fixtures
```

This validates expected source IDs, local date windows and fixture integrity. Ordinary unit tests also verify that the grader rejects wrong dates, wrong threads, invented references, unsupported locations and premature retrieval before contact selection. SQL fixture validation also reproduces an over-restricted “Mom casita” miss and verifies that bounded same-author/day recovery retrieves the expected message once. These checks do **not** measure an AI model's interpretation or answer quality.

## Actual-model evaluations (opt-in, billed API requests)

Use an empty disposable local PostgreSQL database. Never use the production Supabase database. Setup intentionally fails if a messages table already exists; no production records are copied or deleted.

```sh
createdb messagemind_evaluation
psql -d messagemind_evaluation -f tests/evaluation/fixture.sql
export MESSAGEMIND_EVAL_DATABASE_URL='dbname=messagemind_evaluation'
python3 -m tests.evaluation.run --check-fixtures
```

Configure `OPENAI_API_KEY` privately in your environment. Do not commit or paste it into a report. Date-only evaluations need no database:

```sh
python3 -m tests.evaluation.run --suite dates --case inherit --output /tmp/mm-eval-inherit.json
python3 -m tests.evaluation.run --suite dates --output /tmp/mm-eval-dates.json
python3 -m tests.evaluation.run --suite answers --case moving_followups --output /tmp/mm-eval-followups.json
python3 -m tests.evaluation.run --suite all --output /tmp/mm-eval-all.json
```

The default model matches the production research model. `--model` allows an explicit comparison. Each invocation runs cases once, reports requests/tokens, and exits nonzero on failure. Repeat manually to assess consistency; a single pass is not a reliability percentage. Answer cases call `answer_with_tools`, including its actual date planner and final-answer validation, against the real PostgreSQL retrieval functions. No canned model responses are supplied. Follow-ups carry reverified source GUIDs through the same history shape used by the app; a failed turn stops later dependent turns.

Grading checks required and forbidden citations, requested windows, allowed stable thread IDs, supported answer details, ambiguity selection and evidence sufficiency. Expected words are grounded details, not exact prose snapshots. Failing results should be inspected rather than loosening the gold expectations to make a model pass. Reports include synthetic answer text and source GUIDs, never the API key or real message data.

## Coverage limits

The fixture backend supplies a synthetic contact directory and reverified prior messages. It uses real lexical and chronological SQL, but deliberately returns no semantic/embedding candidates. It therefore does not validate embedding recall, production imports, browser authentication or UI rendering. Live account acceptance checks remain separate. Date-only cases use the corpus's fixed local clock; answer cases use explicit historical dates and the production clock. Neither CI fixture validation nor scripted unit tests should be presented as a real-model evaluation run.
