# MessageMind — private cloud prototype

This application stores copies of selected iMessage texts in Supabase and serves a phone-friendly search interface through Render. **Messages uploaded here are not end-to-end encrypted**. Do not bulk-sync sensitive conversations before reviewing who may access the cloud and ensuring backup/deletion processes.

## Improved Mac sync (v2)

The Mac sync reader now supports:
- Read-only SQLite access to `~/Library/Messages/chat.db`.
- Default **preview-only** mode, with no message content printed and no upload.
- `attributedBody` fallback via `imessage-chatdb==0.2.0`.
- Conversation labels and group participant lookup (when present in Messages).
- Uploads in batches, deduplicated by `guid` server-side.
- Resume cursor, saved only after each acknowledged batch.
- A maximum message count for incremental tests.

The optional `--contacts` switch requires a separate local `contacts_helper.swift` tool that **is not included or tested** in this repository; leave it off for now. Some messages and attachments will still be skipped. This does not synchronize message deletions, edited text or retracted messages.

### On your Mac (one-time setup)

Use Terminal on your Mac. This is not a Render command. The file needs to be on your Mac via the GitHub repo clone or download.

```bash
cd ~/Downloads/MessageMind
python3 -m pip install --user imessage-chatdb==0.2.0
python3 sync_mac.py --recent --limit 20
```

The final command is a **read-only preview**. It prints counts only. It does not upload anything.

To test a small upload only after reviewing the cloud-storage privacy implications:

```bash
export MESSAGEMIND_CLOUD_URL="https://messagemind.onrender.com"
read -s "MESSAGEMIND_SYNC_KEY?Paste MessageMind sync key: "; export MESSAGEMIND_SYNC_KEY; echo
python3 sync_mac.py --recent --limit 10 --upload --acknowledge-cloud-storage
```

To advance through older messages **in controlled batches** (only after a successful preview and cloud security review):

```bash
python3 sync_mac.py --incremental --limit 50
python3 sync_mac.py --incremental --limit 50 --upload --acknowledge-cloud-storage
```

Incremental uploads are older-to-newer from the saved ROWID cursor at `~/.messagemind-sync-state.json`. Starting incremental mode with no state begins at the oldest messages, not the newest. Do not delete/reset this cursor without knowing the consequences. Failed batches are not marked complete, so retrying may upsert them again safely by GUID.

### Known limitations / safety

- This version has not been run against your actual macOS Messages database.
- Contact matching requires a separate helper and is **not ready**.
- Group chat labels are best effort.
- The cursor skips changes to already-seen messages and doesn't delete removed messages in the cloud.
- Cloud access is backed by a privileged Supabase key; keep it strictly in Render. Do not publish it.
- The desktop `MESSAGEMIND_SYNC_KEY` is a powerful upload credential: never put it in GitHub.
- You must separately delete real cloud copies from Supabase if you decide to stop using the service.
- Search currently uses keywords, not semantic embeddings.
- Do not enable unattended syncing until you have reviewed logs, privacy, data retention, and monitoring.

## Deploy / configure cloud

Supabase: create database with `schema.sql`, create a user, disable public signups, and record the Auth user's UID.

Render: deploy `cloud_server:app` from the private GitHub repo, build `pip install -r requirements.txt`, and set private environment variables `SUPABASE_URL` (base URL), `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `MESSAGEMIND_USER_ID`, `MESSAGEMIND_SYNC_KEY`, optionally `OPENAI_API_KEY`.

Before syncing real data, test an empty search and a synthetic message, confirm unauthenticated `/api/messages` requests return 401, and test that your owner login works.

## Skipped-message diagnostics (local patch)

Download the latest private repository ZIP, then copy **only** `apply_skip_diagnostics.py` into your existing `~/Downloads/MessageMind-main` folder (which already contains the contact-file upgrade). **Do not overwrite** your locally modified `sync_mac.py` with the GitHub version.

Run:

```bash
cd ~/Downloads/MessageMind-main
python3 apply_skip_diagnostics.py
python3 sync_mac.py --incremental --limit 50 --contacts-file ~/Documents/MessageMind-contacts.vcf
```

The patch checks expected source patterns, makes a backup, and validates Python syntax before applying. Output reports aggregated skip reasons only; no message text is printed, no sync is uploaded, and the checkpoint is unchanged. It also caps the `--all` mode to the configured `--limit` to avoid unbounded runs. This is a **locally applied** patch because the GitHub copy does not include your prior contact-file changes.
