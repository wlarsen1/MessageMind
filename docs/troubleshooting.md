# Troubleshooting

- **Search returns Supabase HTTP 500 or `57014`.** Check Render's runtime logs for `supabase_rpc_failure`. The log records the failing database function and SQLSTATE. For `57014`, check the API role's statement timeout and whether the [cosine vector index](../sql/migrations/message_embeddings_vector_index.sql) is valid and used by a vector search.
- **SQL Editor works while the app fails.** Check which role the app uses, whether it has execute permission, and whether PostgREST knows the current function signature. The [answer search diagnostic](../sql/diagnostics/answer_search_diagnostic.sql) returns counts and SQLSTATEs. It installs a service-role diagnostic function and runs it from the editor.
- **Mac sync skips messages or stops advancing.** Preview a small batch and review the counts and checkpoint. See [skipped-message diagnostics](project-history.md#skipped-message-diagnostics-local-patch) for the older local patch workflow.
