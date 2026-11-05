# MessageMind Cloud — private prototype

Cloud-accessible iMessage search with Supabase and Render. **Do not sync real conversations before access and privacy testing.** This system stores unencrypted message bodies with a third-party provider and is not end-to-end encrypted.

## Deploy
1. Supabase: create a project; run schema.sql; enable email/password Auth, create exactly your account, disable signups, and record its Auth user UUID.
2. In Render, create a Web Service for the private GitHub repository. Set runtime Python, build `pip install -r requirements.txt`, start `gunicorn --bind 0.0.0.0:$PORT --workers 2 cloud_server:app`.
3. Add env vars in Render: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` (sb_publishable...), `SUPABASE_SECRET_KEY` (sb_secret...), `MESSAGEMIND_USER_ID` (your Auth UUID), `MESSAGEMIND_SYNC_KEY` (unique generated random 40+ characters), optional `OPENAI_API_KEY`. Never paste secret keys into GitHub or chat.
4. Before syncing anything private, test `/health`, login, empty search, and verify unauthorized `/api/messages` returns 401. Test with synthetic data first.
5. To sync from Mac (requires Terminal Full Disk Access) use `MESSAGEMIND_CLOUD_URL` and `MESSAGEMIND_SYNC_KEY` environment variables, then `python3 sync_mac.py`. This uploads actual messages to Supabase. Review first.

## Known limitations
- Only plain-text Messages records; no attachments, attributedBody or contact-name mapping.
- Manual Mac sync; messages already uploaded remain searchable when the Mac is off.
- No automatic cloud deletion when an iMessage is deleted.
- Search is keyword-based; AI answers require OpenAI API key and keyword.
- Private beta: MFA, rate limiting, monitoring, token refresh and security audit recommended before long-term use.
- Render free service can sleep.

Do not upload `.env` files or exported messages to GitHub. This project is for personal use.
