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

## Retry-and-progress runner (local Mac)

Download `sync_runner.py` into the existing local `MessageMind-main` directory, next to your locally upgraded `sync_mac.py`. Do **not** overwrite the contact-enabled `sync_mac.py`.

**Preview one batch** (read-only; no contacts or messages are uploaded):
```bash
cd ~/Downloads/MessageMind-main
python3 sync_runner.py --max-records 50 --batch-size 50 --contacts-file ~/Documents/MessageMind-contacts.vcf
```

**Upload one small batch** only after explicitly agreeing to third-party cloud storage and confirming the environment variables are set:
```bash
export MESSAGEMIND_CLOUD_URL="https://messagemind.onrender.com"
read -s "MESSAGEMIND_SYNC_KEY?Paste your sync key: "; export MESSAGEMIND_SYNC_KEY; echo
python3 sync_runner.py --max-records 50 --batch-size 50 --contacts-file ~/Documents/MessageMind-contacts.vcf --upload --acknowledge-cloud-storage
```

The runner reports progress after each acknowledged batch, reads the existing checkpoint, and retries failures. A preview intentionally checks only the next batch, because the checkpoint must not advance on previews. Never use a full-history run until privacy, deletion, and cost expectations have been reviewed. No automatic background scheduling is enabled.

## Cloud message deletion (opt-in, destructive)

The server offers a maintenance-only endpoint to count and delete ALL rows in `public.messages`. It does not delete your original macOS Messages database or your Supabase user. Do not use this endpoint to delete individual conversations. A distinct `MESSAGEMIND_DELETE_KEY` is required in Render (minimum 40 characters, different from your sync key).

Generate a secure key on your Mac with `python3 -c 'import secrets; print(secrets.token_urlsafe(48))'` and save it in a password manager. Add it to Render as `MESSAGEMIND_DELETE_KEY`; save and redeploy. Never commit the key to GitHub.

Download `cloud_delete.py` into the Mac's existing MessageMind-main directory. After setting `MESSAGEMIND_CLOUD_URL`, a dry run shows only a count:
```bash
python3 cloud_delete.py
```
The command securely prompts for the separate deletion key if not configured. It will not delete data without `--delete`, `--confirm "DELETE CLOUD MESSAGES"` and a second typed confirmation.

**Do not run a destructive command while testing.** Deleting cloud data does not reset `~/.messagemind-sync-state.json`; incremental sync continues beyond the saved checkpoint. However, re-running `--recent --upload` or resetting the checkpoint can upload old messages again. Backups, logs and retention controlled by Supabase may preserve copies for some period. Deletion of individual messages is not implemented.

To delete ALL cloud messages after you explicitly decide to:
```bash
python3 cloud_delete.py --delete --confirm "DELETE CLOUD MESSAGES"
```
