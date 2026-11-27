# Troubleshooting

- **Search returns Supabase HTTP 500 or `57014`.** Check Render's runtime logs for `supabase_rpc_failure`. The log records the failing database function and SQLSTATE. For `57014`, check the API role's statement timeout and whether the [cosine vector index](../sql/migrations/message_embeddings_vector_index.sql) is valid and used by a vector search.
- **SQL Editor works while the app fails.** Check which role the app uses, whether it has execute permission, and whether PostgREST knows the current function signature. The [answer search diagnostic](../sql/diagnostics/answer_search_diagnostic.sql) returns counts and SQLSTATEs. It installs a service-role diagnostic function and runs it from the editor.
- **Mac sync skips messages or stops advancing.** Preview a small batch and review the counts and checkpoint. See [skipped-message diagnostics](project-history.md#skipped-message-diagnostics-local-patch) for the older local patch workflow.


### AI answers use the wrong message dates

The main Ask AI workflow interprets dates once before reading message evidence. The server then enforces that immutable plan across exact reads, counts, topic search, semantic candidates, prior sources and chronological thread expansion. Per-tool date arguments may narrow the message window but cannot widen it. The answer reports the interpreted local date range. If the date planner fails validation, retrieval stops instead of silently searching all dates.

Message dates and event dates are separate: “what did Mom say in early November” restricts when texts were sent; “what plans did we confirm for Saturday” allows earlier arrangement messages while checking the event date. Early/mid/late month mean days 1–10, 11–20 and 21–month end; “recently”/“lately” mean the last 30 calendar days including today. Ambiguous dates can produce a clarification. The date interpretation remains model-assisted, so inspect the displayed range when diagnosing a misunderstanding. The planner receives the question, previous questions and current local date, not message contents or prior generated answers.


### Repeatable retrieval checks

The [synthetic evaluation corpus](../tests/evaluation/README.md) covers date follow-ups, paraphrases, contact ambiguity, duplicate groups, booking context and missing evidence. CI verifies the real SQL fixtures and grading expectations without API costs. An opt-in runner exercises the actual AI model and records answer/citation failures plus token usage. These are separate checks: passing fixture validation alone does not establish model answer quality.
