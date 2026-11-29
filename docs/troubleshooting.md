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

General message research now interprets named subjects alongside dates before reading message evidence. The server resolves those references to verified contact or stable group handles, then binds author/direct/group scope and direction. Asking what a person said searches their received messages in both direct and group chats. Asking about exchanges with someone uses one-to-one scope. A retrieval call cannot replace a planned subject or silently narrow an author search into a direct search. Multiple subjects require an explicit planned target per call. Ambiguous identities stop before reading messages.

Scoped follow-ups inherit intent from prior user questions, resolve identities again and fetch fresh scoped evidence; earlier citation IDs are treated only as hints. Their timestamps are looked up without fetching message text, then the existing scoped SQL reader revalidates their identity/thread and dates before supplying fresh contents and stable-thread context. Old citations outside the new boundary are excluded. Same-thread neighbors are marked as context. Before a narrative is displayed, an independent model pass checks the actual claims, speakers, requested scope and coverage. The server then verifies proof for absence/count claims; zero evidence from a narrower date slice cannot establish absence for the whole requested period. The response includes `planned_subjects` and `retrieval_coverage` for evaluation. This is model-assisted verification, not a guarantee that every interpretation or semantic judgment is correct.

### Follow-up scope continuity

Tool answers return a signed `request_state` containing the bounded subject/date plan, timezone and a hash of the preceding question, never message bodies, addresses or credentials. The browser forwards it with that turn. A continuation uses the verified previous subjects rather than asking the model to reconstruct author/direct/group scope. Explicit subject/scope changes and unrelated global questions remain available through grounded planner transitions. Dates are planned independently, so a November 18 override does not change an inherited author scope.

The signature uses a purpose-derived key from the server-held OpenAI credential and expires after 24 hours. A changed token, mismatched question/timezone, expiry or credential rotation requires a new conversation. Older clients without state still use the previous planning path; refresh the web app and start a new conversation to use scope continuity. Identities and cited messages are still revalidated from Supabase on every turn. The owner-facing scope notice shows the enforced scope and how many prior citations were reverified.

### Scope changes and clarification recovery

The planner distinguishes retaining subjects, changing their scope/direction, replacing a named identity, and starting a global question. Scope updates address an existing subject by index and retain its literal contact reference, instead of resolving pronouns such as “she” as a new contact. A contact-resolution question now returns signed intent state too; a subsequent correction or topic change continues from that intent, but still resolves every identity before reading messages. An unknown contact is described with the requested name and a request for the saved name or number, rather than internal model instructions.

A malformed or ungrounded model plan gets one bounded correction attempt, before any database retrieval. If it remains invalid, the route returns a distinct 422 scope-interpretation error and logs only the fixed stage and correction count. Upstream/service errors remain separate. This repair may add one model request and some latency; it never widens retrieval or guesses a contact. No SQL migration or Mac sync update is required.
