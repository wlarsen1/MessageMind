# Troubleshooting

- **Search returns Supabase HTTP 500 or `57014`.** Check Render's runtime logs for `supabase_rpc_failure`. The log records the failing database function and SQLSTATE. For `57014`, check the API role's statement timeout and whether the [cosine vector index](../sql/migrations/message_embeddings_vector_index.sql) is valid and used by a vector search.
- **SQL Editor works while the app fails.** Check which role the app uses, whether it has execute permission, and whether PostgREST knows the current function signature. The [answer search diagnostic](../sql/diagnostics/answer_search_diagnostic.sql) returns counts and SQLSTATEs. It installs a service-role diagnostic function and runs it from the editor.
- **Mac sync skips messages or stops advancing.** Preview a small batch and review the counts and checkpoint. See [skipped-message diagnostics](project-history.md#skipped-message-diagnostics-local-patch) for the older local patch workflow.


### AI answers use the wrong message dates

The main Ask AI workflow interprets dates once before reading message evidence. The server then enforces that immutable plan across exact reads, counts, topic search, semantic candidates, prior sources and chronological thread expansion. Per-tool date arguments may narrow the message window but cannot widen it. The answer reports the interpreted local date range. If the date planner fails validation, retrieval stops instead of silently searching all dates.

Message dates and event dates are separate: “what did Mom say in early November” restricts when texts were sent; “what plans did we confirm for Saturday” allows earlier arrangement messages while checking the event date. Early/mid/late month mean days 1–10, 11–20 and 21–month end; “recently”/“lately” mean the last 30 calendar days including today. Ambiguous dates can produce a clarification. The date interpretation remains model-assisted, so inspect the displayed range when diagnosing a misunderstanding. The planner receives the question, previous questions and current local date, not message contents or prior generated answers.


### Repeatable retrieval checks

The [synthetic evaluation corpus](../tests/evaluation/README.md) covers date follow-ups, paraphrases, contact ambiguity, duplicate groups, booking context and missing evidence. CI verifies the real SQL fixtures and grading expectations without API costs. An opt-in runner exercises the actual AI model and records answer/citation failures plus token usage. These are separate checks: passing fixture validation alone does not establish model answer quality.


### Empty query matches versus absent messages

The research tools distinguish full-text match counts from unfiltered population counts. A message observation needs source citations. Calculations are rendered from server-owned facts; a keyword-match count cannot be used as proof that nothing was said. An absence claim requires a zero count for the unfiltered synced population, and its scope is stated explicitly. Otherwise the assistant reports that it could not verify an answer.

When a named contact/group search within a bounded date window returns no matches, the server can make one recovery read without keywords, preserving identity, dates and direction and returning at most 12 context messages. Recovery does not mark those messages as matches for the original query. Existing evidence and time/call budgets still apply. The response's `retrieval_coverage` records query presence/length, scope, dates, returned counts and population totals without raw keyword text or contact addresses, so evaluation reports can distinguish a narrow miss from a broader empty population. These records describe retrieval, not a guarantee of semantic completeness.


The final research answer does not use free-form model clarification text as an answer fallback. Identity clarification is generated only when the server verifies a missing/ambiguous contact or group; otherwise unsupported output becomes the neutral verification failure. The public `/health` response includes only a valid deployed commit SHA when Render provides `RENDER_GIT_COMMIT`, allowing release verification without exposing configuration or credentials.


### Person and conversation scope

The research planner separates date interpretation, literal reference extraction, metadata resolution, population selection and scope selection. A question such as “Analyze my conversation with Preston” supplies the reference “Preston”; descriptive wording is not a saved contact name. Metadata resolves that reference before any message bodies are read. The population selector can choose only verified handles, ask for clarification, or select all conversations for a genuinely global question. The scope selector has no name field and cannot substitute a different person.

Asking what a person said uses their received messages across direct and group chats. Asking about exchanges or relationship tone uses one-to-one scope. Specifically named groups resolve to stable thread identities; duplicate names require clarification. Explicit contact filters remain authoritative. A failed identity match never falls back to searching unrelated messages.

Dates, direction and population are enforced in the retrieval tools, including global searches. Tool calls cannot switch a global request into a guessed contact, narrow an author plan into one-to-one scope, or widen the requested dates. The response includes `planned_subjects` and `retrieval_coverage` for diagnosis.

### Follow-up continuity and clarification recovery

Tool answers and unresolved identity requests return signed `request_state` containing the subject/date plan, timezone and preceding question hash. It contains no message bodies, addresses or credentials. The browser forwards it with the turn. The signature uses a purpose-derived key from the server-held OpenAI credential and expires after 24 hours. Tampering, expiry, a timezone/question mismatch or credential rotation requires a new conversation.

Each request resolves identities again. Ordinary continuations use verified existing handles; explicit new names are resolved separately. Scope-only changes retain the identity. Global topic changes discard subject bindings, including after an unresolved contact. Date continuity copies trusted boundaries instead of reconstructing them. Implicit inherited dates are cleared when the population changes; an explicit request for the same period can retain them. Old version-1 signed state remains compatible. Clients without state reconstruct intent from prior questions, so refresh the app and start a new conversation when diagnosing older sessions.

Earlier citation IDs are hints: metadata locates them, then scoped SQL revalidates identity, stable thread, dates and direction before fetching contents. Topic hits automatically bring bounded neighboring context from at most two verified stable threads. Context is separate from primary matches and never increases the primary match count. Other speakers' messages can explain references but cannot become the requested author's words. Missing stable IDs or unsynced link metadata limit what can be verified.

An independent answer review checks support, completeness, speakers and event-date anchors. The server also verifies proof for absence/count claims. This is model-assisted verification, not a guarantee that every interpretation or semantic judgment is correct.

### Model configuration and operational cost

The research workflow defaults to `gpt-4.1`. `MM_RESEARCH_MODEL` optionally overrides it; legacy keyword tools retain their existing model. The private server-side `OPENAI_API_KEY` is used for these requests. A resolved-subject request uses five planning calls (dates, references, population, scope and evidence strategy); a global request uses four, followed by bounded investigation and claim review. Metadata is cached within a request. These stages and the stronger default model increase latency and API cost compared with the former combined mini-model planner.

Reference/population/scope parsing gets one bounded correction attempt. If population selection still needs an identity and there is no ambiguous contact selection, one metadata-only reference repair can recover a missing or overlong name span; a changed reference must be verified again before retrieval. Invalid interpretation stops before message retrieval and returns a 422 error; logs contain only a fixed stage code. Upstream failures remain separate. The opt-in actual-model corpus measures interpretation and answer quality separately from free unit/SQL checks. See its [instructions and limits](../tests/evaluation/README.md). This refactor requires no SQL migration, Mac sync update or new required Render setting.

### Broad conversation analysis covers only recent messages

Broad summaries and communication/relationship analyses now select a `conversation_overview` evidence strategy in a dedicated strategy-planning call after scope verification. The server samples before the answer model can stop at a recent page. A focused topic, event, exact message, count or chronological lookup uses the investigation strategy instead. Explicit message-date limits remain authoritative for either strategy. Signed follow-ups preserve the plan, while each current question selects its own strategy.

The sampler uses the existing identity-verified message SQL. Populations of up to 24 messages can be read completely; larger populations use up to four equal time strata between the earliest and latest eligible synced messages. Small chronological blocks are drawn from each stratum, with the final stratum using recent messages. Multiple subjects share the 24-message budget. Empty periods are reported. This method favors temporal breadth; it is not a statistically representative sample, a complete history review, or evidence of overall behavioral frequencies.

`sampling_coverage` reports the synced population count, actual sample count, included dates, per-period coverage and whether that bounded population was fully returned. The UI displays this separately from cited sources and total reviewed evidence. Existing evidence limits still apply, and a truncated sample is not marked complete. Automatic sampling ordinarily adds up to six bounded SQL reads per subject, plus one strategy-planning model call, without a SQL migration.
