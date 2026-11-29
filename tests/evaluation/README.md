# Retrieval evaluations

This is a versioned synthetic question-and-answer corpus for MessageMind's existing research workflow. It covers eight date interpretations and twenty-six answer turns: inherited/replaced dates, paraphrases, an explicit historical day, duplicate group names, Kate versus Katie, ambiguous Jordyn contacts, a multi-day booking, unverified locations, scope/global transitions, and Preston/Presty name extraction.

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

Configure `OPENAI_API_KEY` privately in your environment or in an ignored local `.env` file. Do not commit it or paste it into a report. Add `--env-file .env` to read only that key. All suites, including `dates`, require the disposable synthetic database because the production planner resolves metadata before selecting scope:

```sh
python3 -m tests.evaluation.run --suite dates --case inherit --output /tmp/mm-eval-inherit.json
python3 -m tests.evaluation.run --suite dates --output /tmp/mm-eval-dates.json
python3 -m tests.evaluation.run --suite answers --case moving_followups --output /tmp/mm-eval-followups.json
python3 -m tests.evaluation.run --suite all --output /tmp/mm-eval-all.json
```

The default model matches production research (`gpt-4.1`, optionally configured through `MM_RESEARCH_MODEL`). Five planning requests for a resolved subject (four for a global question) normally precede investigation and review, increasing cost and latency compared with the former combined mini-model planner. `--model` allows an explicit comparison. Each invocation runs cases once, reports requests/tokens, and exits nonzero on failure. Repeat manually to assess consistency; a single pass is not a reliability percentage. Answer cases call `answer_with_tools`, including its actual date/subject planner, scoped retrieval and independent final-claim review, against the real PostgreSQL retrieval functions. No canned model responses are supplied. Follow-ups carry reverified source GUIDs through the same history shape used by the app; a failed turn stops later dependent turns.

Grading checks required and forbidden citations, requested windows, allowed stable thread IDs, supported answer details, ambiguity selection and evidence sufficiency. Expected words are grounded details, not exact prose snapshots. Failing results should be inspected rather than loosening the gold expectations to make a model pass. Reports include synthetic answer text and source GUIDs, never the API key or real message data.

## Coverage limits

The fixture backend supplies a synthetic contact directory and reverified prior messages. It uses real lexical and chronological SQL, but deliberately returns no semantic/embedding candidates. It therefore does not validate embedding recall, production imports, browser authentication or UI rendering. Live account acceptance checks remain separate. Date cases use the corpus's fixed local clock; answer cases use explicit historical dates and the production clock. Neither CI fixture validation nor scripted unit tests should be presented as a real-model evaluation run.

## Scope and claim verification

The planner binds verified target handles, author/direct/group scope and direction before retrieval. Author research includes that person's received group messages, rather than only one-to-one chats. Tool arguments cannot narrow an author plan into a direct search or widen a planned target into global retrieval. Context from the same stable thread is marked separately from primary author evidence. Scoped follow-ups replan from user questions. Historical citation IDs are hints only: metadata locates each hint, then the existing scoped SQL reader revalidates it under the new identity/thread and date plan. Only revalidated anchors can open same-thread context. This preserves references such as “those places” without carrying an old date range or an unrelated contact into a new answer.

Narrative answers get an independent verification pass that sees the request plan, search coverage, sources and exact facts. It classifies claims by meaning rather than trusting the draft's labels. Claims classified as absence must pass server proof rules for the complete planned population and dates. This adds a bounded model request and some latency; it does not make semantic verification infallible. Fixture/contract tests exercise enforcement deterministically, while actual-model runs and live acceptance checks assess interpretation and review quality.

Answer evaluations carry the server-signed request plan between turns using the same `request_state` field as the browser. Date cases build previous plans using the actual planner against synthetic metadata, then evaluate the follow-up date window. No stage receives a canned model decision.

The planner extracts literal references, resolves metadata, selects only verified handles, then compiles scope/direction without a free-form identity field. A missing/overlong reference can receive one metadata-only repair when population selection requests clarification; ambiguous verified identities still require selection. Cases cover generic group inclusion, a direct-only scope switch, known-contact replacement, and both identity correction and global historical-day requests after clarification. The known-contact date case explicitly asks for messages exchanged in a period, avoiding ambiguity between when arrangements were sent and when plans occur. The alias case saves only Presty and supplies the fixture’s owner-confirmed Preston alias through the production configuration path; the screenshot questions, including the “conversaion” typo, must resolve that identity, cite its thread, and select the overview sampling strategy. Correct identity matching alone is not sufficient for these broad-analysis cases.

The synthetic directory adapter aggregates names from verified direct senders. It is not a full reproduction of production contact-directory SQL. Semantic RPCs deliberately return no candidates. Passing this suite therefore establishes the recorded synthetic acceptance results, not production recall or universal reliability. Fixture checks and mocked unit tests must never be reported as actual-model passes.

## History-sampling acceptance

`history_wide_conversation_analysis` adds a 48-message direct conversation spanning four years, plus an excluded group-chat decoy. The production planner must select broad sampling, the server must include early/middle/recent periods, and the final answer must cite both early and recent evidence. Follow-ups restrict the review to messages exchanged in 2024 (all 12 eligible messages), then switch to a specific sent-date/meeting-time question with no automatic history sample. Coverage assertions distinguish full synced population counts from actual model evidence and cited sources. CI fixture checks exercise the sampler against real PostgreSQL even without an API key.
