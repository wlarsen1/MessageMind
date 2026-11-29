# Retrieval evaluations

This is a versioned synthetic question-and-answer corpus for MessageMind's existing research workflow. It covers eight request-plan interpretations and seventeen answer turns: inherited/replaced dates, paraphrases, an explicit historical day, duplicate group names, Kate versus Katie, ambiguous Jordyn contacts, a multi-day booking, and unverified locations.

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

Configure `OPENAI_API_KEY` privately in your environment. Do not commit or paste it into a report. Request-plan evaluations (the `dates` suite, which now checks dates and subject scope) need no database:

```sh
python3 -m tests.evaluation.run --suite dates --case inherit --output /tmp/mm-eval-inherit.json
python3 -m tests.evaluation.run --suite dates --output /tmp/mm-eval-dates.json
python3 -m tests.evaluation.run --suite answers --case moving_followups --output /tmp/mm-eval-followups.json
python3 -m tests.evaluation.run --suite all --output /tmp/mm-eval-all.json
```

The default model matches the production research model. `--model` allows an explicit comparison. Each invocation runs cases once, reports requests/tokens, and exits nonzero on failure. Repeat manually to assess consistency; a single pass is not a reliability percentage. Answer cases call `answer_with_tools`, including its actual date/subject planner, scoped retrieval and independent final-claim review, against the real PostgreSQL retrieval functions. No canned model responses are supplied. Follow-ups carry reverified source GUIDs through the same history shape used by the app; a failed turn stops later dependent turns.

Grading checks required and forbidden citations, requested windows, allowed stable thread IDs, supported answer details, ambiguity selection and evidence sufficiency. Expected words are grounded details, not exact prose snapshots. Failing results should be inspected rather than loosening the gold expectations to make a model pass. Reports include synthetic answer text and source GUIDs, never the API key or real message data.

## Coverage limits

The fixture backend supplies a synthetic contact directory and reverified prior messages. It uses real lexical and chronological SQL, but deliberately returns no semantic/embedding candidates. It therefore does not validate embedding recall, production imports, browser authentication or UI rendering. Live account acceptance checks remain separate. Date-only cases use the corpus's fixed local clock; answer cases use explicit historical dates and the production clock. Neither CI fixture validation nor scripted unit tests should be presented as a real-model evaluation run.

## Scope and claim verification

The planner binds verified target handles, author/direct/group scope and direction before retrieval. Author research includes that person's received group messages, rather than only one-to-one chats. Tool arguments cannot narrow an author plan into a direct search or widen a planned target into global retrieval. Context from the same stable thread is marked separately from primary author evidence. Scoped follow-ups replan from user questions. Historical citation IDs are hints only: metadata locates each hint, then the existing scoped SQL reader revalidates it under the new identity/thread and date plan. Only revalidated anchors can open same-thread context. This preserves references such as “those places” without carrying an old date range or an unrelated contact into a new answer.

Narrative answers get an independent verification pass that sees the request plan, search coverage, sources and exact facts. It classifies claims by meaning rather than trusting the draft's labels. Claims classified as absence must pass server proof rules for the complete planned population and dates. This adds a bounded model request and some latency; it does not make semantic verification infallible. Fixture/contract tests exercise enforcement deterministically, while actual-model runs and live acceptance checks assess interpretation and review quality.

Answer evaluations carry the server-signed request plan between turns using the same `request_state` field as the browser. Unit regressions separately verify signed-state tampering/expiry, inherited author scope despite a proposed direct scope, explicit scope/global changes, and date override through the authenticated route. The standalone request-plan/date suite has no signed previous turn and still tests reconstruction from prior question text.

Scope-only transitions now use `rescope` updates by prior subject index, so pronouns cannot become replacement contact names. Additional model cases cover generic group inclusion, a direct-only scope switch, and both identity correction and a global historical-day question after an unresolved contact. A signed unresolved intent permits those follow-ups, while database identity verification remains mandatory. Fixture checks validate source expectations; the actual-model runner must still be invoked separately.
