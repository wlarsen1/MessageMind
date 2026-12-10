# Deploy MessageMind

1. Create the Supabase database and apply the [SQL setup scripts](../sql/README.md).
2. Create the owner in Supabase Auth, disable public signup, and record the owner's UID.
3. Configure the Render service with the [repository blueprint](../render.yaml). It installs `requirements.txt` and starts `cloud_server:app`.
4. In Render, set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `MESSAGEMIND_USER_ID`, and `MESSAGEMIND_SYNC_KEY`. Set `OPENAI_API_KEY` to enable the AI features.
5. Confirm owner login works, unauthenticated requests to `/api/messages` return 401, and a synthetic message can be synced and found.

Run the Mac uploader separately. See [Mac sync](mac-sync.md).

## Ask AI message tools

Apply [stable_chat_context.sql](../sql/migrations/stable_chat_context.sql), then
[message_tools.sql](../sql/migrations/message_tools.sql) before deploying the
tool workflow. Both migrations are additive and restrict execution to the backend
service role.

The primary Ask AI research path uses the read-only tools in
`server/ai/message_tool_schema.py`, the request-local identity and evidence registry
in `server/ai/message_tools.py`, and the bounded model conversation in
`server/ai/message_agent.py`. Existing exact statistics and ranking selection paths
continue to use their verified calculators.

The research planner in `server/planning/research_planner.py` separates dates, literal references, metadata resolution, population and scope before reading message bodies. The default research model is `gpt-4.1`; `MM_RESEARCH_MODEL` is an optional override. Resolved-subject requests make five planning calls before investigation and review; global questions use four, so API cost and latency are higher than the former combined mini-model planner. No additional required Render setting, database migration or Mac sync change is needed for this refactor.

Each request can perform up to 12 calls over six retrieval rounds, with at most
36 cited message records and a 100-second upstream deadline. The Gunicorn config
allows 120 seconds and the browser allows 150 seconds. No new Python package is
required. `MM_AI_TOOL_WORKFLOW=0` selects the previous research dispatcher during
a rollback.

Contact and group handles are reverified per request. Stable chat IDs constrain
context expansion. Legacy group labels are explicitly qualified, and duplicate
stable group names require clarification. Prior browser answers are not evidence.
Tool definitions expose no SQL, database credentials, URLs, or write operations.

## Owner-confirmed contact aliases

Set `MM_CONTACT_ALIASES_JSON` privately on the single-owner Render service to a JSON object mapping an alternate name to an exact saved contact name. The default is `{}`. Save only mappings the owner has confirmed; keep personal mappings out of the repository. No database migration or Mac sync change is required.

The shared resolver binds each alias to current verified directory identities on every request. It does not follow alias chains, fuzzy-match targets, rewrite message names, or combine identities. Missing targets remain unresolved. Duplicate target names or a collision with another contact's exact name require contact selection. An alias applies only to its complete normalized spelling, so it does not introduce new nickname or prefix guesses. A malformed configuration fails closed. Saved-name changes may require updating the mapping. This configuration is service-wide because MessageMind currently serves one owner; a multi-owner version needs owner-scoped persistence.

## History-wide conversation samples

Broad conversation analyses use server-owned chronological sampling before answer generation. A dedicated strategy-planning call follows scope verification, so sampling strategy cannot rewrite the verified population. This adds one model call for resolved subject requests; no additional API credential, SQL migration, or Mac sync change is needed. Existing read-only message functions supply up to 24 sampled records across verified subjects, within the requested dates/direction. The browser displays actual sampling coverage; refresh the app after deployment to load the updated coverage display. See [sampling behavior and limits](troubleshooting.md#broad-conversation-analysis-covers-only-recent-messages).
