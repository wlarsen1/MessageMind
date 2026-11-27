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
