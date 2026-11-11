# Deploy MessageMind

1. Create the Supabase database and apply the [SQL setup scripts](../sql/README.md).
2. Create the owner in Supabase Auth, disable public signup, and record the owner's UID.
3. Configure the Render service with the [repository blueprint](../render.yaml). It installs `requirements.txt` and starts `cloud_server:app`.
4. In Render, set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `MESSAGEMIND_USER_ID`, and `MESSAGEMIND_SYNC_KEY`. Set `OPENAI_API_KEY` to enable the AI features.
5. Confirm owner login works, unauthenticated requests to `/api/messages` return 401, and a synthetic message can be synced and found.

Run the Mac uploader separately. See [Mac sync](mac-sync.md).
