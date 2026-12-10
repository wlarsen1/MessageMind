> Historical paths and test commands below describe earlier layouts. For current commands, see [tests](../tests/README.md) and [backend layout](../server/README.md).

# MessageMind — private cloud prototype

> These historical instructions use the original paths. Current Mac scripts are in `mac/`. Run the scripts from that directory when following historical commands, and use the [current setup guide](mac-sync.md) for new installations.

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

Supabase: create database with `../sql/migrations/schema.sql`, create a user, disable public signups, and record the Auth user's UID.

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

## Automatic synchronization on macOS (opt in)

Only do this after verifying the initial MessageMind upload and accepting ongoing
cloud copies of your private conversations. **This is a Mac-side scheduled job**, not
a server-side job: your Mac must be logged in, awake, online, and receiving iMessages.
Existing records in Supabase can still be searched while your Mac is offline.

Download these **two files** from the current GitHub main branch into your **existing**
`~/Downloads/MessageMind-main` folder (beside the locally customized
`sync_mac.py` and `sync_runner.py`):
- `auto_sync.py`
- `setup_auto_sync.py`

**Do not download/replace the repository's `sync_mac.py`**: your installed copy
contains the separate contact-vCard upgrade.

In Terminal:
```bash
cd ~/Downloads/MessageMind-main
python3 setup_auto_sync.py install
```

Follow the confirmation prompt and enter your **upload-only**
`MESSAGEMIND_SYNC_KEY` when requested. Do **not** use your deletion key,
Supabase secret key, or login password. The key is stored in macOS Keychain,
not in the launchd plist or source file. macOS may prompt to approve Keychain
access when the job starts. The job uses your existing
`~/Documents/MessageMind-contacts.vcf` file to match contact names.
It runs every 300 seconds while the Mac is logged in and awake, reads records
after the saved checkpoint, and uploads up to 500 records per run in groups of
50. Each successful sync batch advances the checkpoint. A lock prevents
overlapping scheduled instances.

Check setup:
```bash
python3 setup_auto_sync.py status
tail -n 25 ~/Library/Logs/MessageMind/sync.log
tail -n 25 ~/Library/Logs/MessageMind/errors.log
```

To pause and remove the scheduled task:
```bash
python3 setup_auto_sync.py remove
```
This keeps the Keychain credential; the removal command prints an optional
command to delete the saved credential.

**Limitations:** Message edits, deletion or reactions on already-processed
ROWIDs are not reconciled; attachments without readable text are skipped;
Contacts are based on your exported vCard, not a live contacts feed.
A macOS wake/sleep cycle can delay sync; launchd runs jobs while the user
session is active, not necessarily on every five-minute wall-clock boundary.
The scheduled job may hit permissions or Keychain issues; check the error log.
Do not disable RLS or expose Supabase credentials to fix those errors.

## Semantic search pilot (not enabled by deployment alone)

**IMPORTANT PRIVACY NOTICE:** Indexing sends the text of selected iMessages to the OpenAI
Embeddings API and stores 512-dimensional representations in Supabase. Semantic
search sends your search question to OpenAI. Neither action runs automatically
when this code is deployed. These services have their own data-handling terms;
consider whether everyone involved in a conversation would be comfortable with
its content being processed. API charges are separate from ChatGPT plans.

1. **Supabase SQL Editor:** Copy and execute `../sql/migrations/semantic_schema.sql` once.
   It adds an RLS-protected `message_embeddings` table and three service-only
   functions. Executing the SQL does not contact OpenAI, modify the macOS
   Messages database or index existing messages.
2. **OpenAI API:** Create an API key in the OpenAI platform, ideally set a
   billing budget/usage alert and save the key privately. Never send it in
   chat, or put it in a repo, browser code, or Supabase SQL.
3. **Render Environment:** Add `OPENAI_API_KEY` as a secret environment
   variable on the **server**, then redeploy the latest GitHub commit.
   Existing Supabase keys, authentication, Mac auto-sync and normal keyword
   search continue working.
4. **MessageMind website:** Sign in, open *Semantic search — pilot*, and
   click **Check indexing status**. Initially you should see 0 indexed
   messages.
5. Review the consent text, check the box only if you agree to transmit
   message content, and click **Index next 10 messages**. This retrieves
   up to 10 *newest unindexed* message texts from the database, truncates
   each input to 4,000 characters, sends them to OpenAI and stores only
   the vector+message GUID in Supabase. Phone numbers, contact names and
   the full contacts file are not included in the embedding request.
   The pilot has a default ceiling of 100 indexed messages, adjustable by
   `MESSAGEMIND_SEMANTIC_MAX_INDEXED` in Render after review.
6. Check the second consent box and test a meaning-based question. Results
   include the original stored message text, contact/conversation label,
   timestamp and GUID. These are search results, **not AI-generated answers**.

**Limitations:** The semantic index currently covers only messages you
manually opt in to index. New iMessages keep syncing normally, but are
not automatically indexed. A message altered after embedding would need
its embedding regenerated; this pilot does not detect edited message bodies.
Short isolated texts may produce poor semantic matches, and no conversation
surrounding context is retrieved yet. We will evaluate quality before
bulk-indexing. The vector table is tied to the message table by a cascading
foreign key, so deleting a message row deletes its vector row, but provider
backups may retain copies according to their policies.

Storage estimate for planning only: 512 float32 dimensions require about
2 KiB per vector before row/index overhead, so tens of thousands of embeddings
can occupy tens or hundreds of MiB. Check your Supabase database usage first.

## Batch semantic indexing — guarded browser pilot

A new section under **Semantic search — pilot** permits an explicitly confirmed
50- or 100-message indexing run, submitting 10 messages per request. The default
server limit is still **100 total indexed messages** (including the original 10).
This is intentional. Each run stops if the cap is reached, if an unrecoverable
error occurs, or if the user presses Pause. The client will retry temporary 429
errors three times with delays, but actual quota errors require billing fixes.

The page must remain open for this browser-driven runner. If closed, any already
completed database batches are preserved (one vector per GUID), and restarting
skips indexed messages. Do not launch simultaneous runs in multiple tabs;
there is no distributed queue or exclusive server-side indexing lock yet.

Indexing sends user message text (up to 4,000 characters per message) to OpenAI
and stores the returned embedding in Supabase. To continue beyond the pilot,
review budget, data privacy, rate limits and storage; then explicitly raise
`MESSAGEMIND_SEMANTIC_MAX_INDEXED` in Render and expand the web UI. A full
history indexing job is not enabled by this change.

## Larger semantic batches (up to 1,000 per browser session)

The page now offers 50, 100, 250, 500, and 1,000 message batch targets, still
using 10 texts per OpenAI request. **Deploying this code does NOT increase the
server limit.** Default `MESSAGEMIND_SEMANTIC_MAX_INDEXED` remains 100 total.

After checking Supabase database/storage use, API billing and privacy, set
`MESSAGEMIND_SEMANTIC_MAX_INDEXED=1100` in the Render service's environment,
then Save, rebuild and deploy. This permits 1,000 additional messages from the
current 60 (with room to spare); it does not index anything on its own.
Confirm the consent checkbox and browser confirmation to start.

Check indexing status before starting. The website checks the live cap so a
target larger than remaining allowance is refused before sending any data.
Keep the page open and the device awake during the session; Pause stops *after*
the current request. Completed 10-message batches stay stored in Supabase,
and a later run skips already indexed GUIDs. The server guards each request
individually, but it does not yet use a global lock: **never start indexing
from multiple tabs/devices at once**. For durable unattended processing across
browser restarts, a database-backed worker/queue is still required and has
not been implemented.

Estimate vector storage: each 512-dimensional float32 embedding is ~2 KiB
before table overhead (1,000 embeddings ~2 MiB of raw vector components).
Check your actual Supabase usage and API usage rather than relying on this estimate.

## Background semantic indexing (macOS launchd; opt-in; browser can close)

This release adds a **Mac-side indexing scheduler**, not a Render background
worker. The Render web instance is on a free service and may sleep; the Mac
agent invokes the existing web backend to index small batches. Messages never
pass through the Mac worker: the backend reads them directly from Supabase,
sends up to 10 message texts per embedding request to OpenAI, and saves the
resulting vectors in Supabase. The Mac only holds a dedicated job key.
The Mac must be awake, connected, and logged in. Closing the browser is fine.

**First run:** review OpenAI balance, Supabase storage/privacy, and the volume
of conversation texts you consent to send to OpenAI. The scheduler only operates
after both server and local setup are explicitly enabled. Never paste its key
into GitHub, chat, screenshots, or script arguments.

1. Download **only** `background_index.py` and
   `setup_background_index.py` from the current GitHub branch into your
   existing `~/Downloads/MessageMind-main` folder. Do not overwrite your
   customized Mac contact-sync scripts.
2. In Terminal run:
   ```bash
   cd ~/Downloads/MessageMind-main
   python3 setup_background_index.py prepare
   ```
   This creates a separate random 64+ character indexing key in the macOS
   Keychain and copies it to your clipboard **without printing it**.
   Other apps may access your clipboard; don't share or screenshot it.
3. In **Render > MessageMind > Environment**, add:
   - `MESSAGEMIND_BACKGROUND_INDEX_KEY`: paste the clipboard contents.
   - `MESSAGEMIND_BACKGROUND_INDEX_ENABLED`: `true`.
   - `MESSAGEMIND_SEMANTIC_MAX_INDEXED`: `2060` for 1,000 more than
     the last verified 1,060 indexed messages. If your current number differs,
     set the cap to **current total + number you explicitly approve**.
   Save, rebuild, and deploy. Do not set the safety cap to all 45k messages
   simply to test the worker.
4. In the original Terminal window, after Render is Live:
   ```bash
   python3 setup_background_index.py install
   ```
   Type `ENABLE BACKGROUND INDEXING` to confirm. The macOS launchd agent
   runs every 5 minutes while awake and logged in, at most 100 new
   messages per launch (10 OpenAI requests, each with 10 texts).
   It stops indexing when `MESSAGEMIND_SEMANTIC_MAX_INDEXED` is reached.
   This cap remains in force across restarts and cannot be raised by the
   Mac runner.
5. Check in MessageMind's **Check indexing status**. It shows the current
   indexed count and cap. The page need not stay open. On the Mac:
   ```bash
   python3 setup_background_index.py status
   tail -n 20 ~/Library/Logs/MessageMind/index.log
   tail -n 20 ~/Library/Logs/MessageMind/index-errors.log
   ```

**Pause / Resume / Remove**
```bash
python3 setup_background_index.py pause
python3 setup_background_index.py resume
python3 setup_background_index.py remove
```
Pause prevents further requests after a current in-flight request completes.
Remove unloads the scheduled task but does not delete stored embeddings or the
dedicated key. Revoke the key in Render and set the enabled flag to false
to disable the server endpoint independently.

**Security:** This indexing key is distinct from your existing upload-only
sync key and your cloud-deletion key. The indexing endpoint is disabled unless
both the enabled flag and a 40+-character key are present. The handler can
only cause the server to embed the next bounded 10-message batch; it does not
return message content to the caller. Never index from both a browser batch
and the background worker concurrently. Browser indexing is blocked while
the background mode is enabled. The Mac agent uses an exclusive local lock
to prevent overlapping scheduled runs. A database-wide distributed lock
is not yet implemented; do not configure multiple Mac agents using this key.

**Notes:** The worker is not an always-on cloud job. It does not run when
the Mac is asleep, off, or disconnected. Failed requests stop that run and
are retried on the next scheduled invocation; a failure after OpenAI
processing but before Supabase storage could incur repeat API usage.
Messages are not sent for indexing unless this explicit setup is completed.
The cloud's existing messages and sync checkpoint are not modified by the
indexing scheduler.

## Faster background indexing (opt-in upgrade, November 2026)

The faster worker uses 50 texts per embedding API request, 10 such requests
per run (up to 500 messages), and launches every 60 seconds if the Mac is
awake and logged in. This is a **maximum**, not a guaranteed rate. Supabase
performance, Render request timeouts, OpenAI rate limits and Mac sleep can
reduce throughput. Completed embeddings are preserved, so interrupted runs
resume by skipping already indexed GUIDs.

To upgrade an EXISTING background indexing install:

1. Run `../sql/migrations/semantic_speed_upgrade.sql` once in **Supabase SQL Editor** to raise
   the database function's per-request ceiling from 20 to 50.
   It does not contact OpenAI or delete existing embeddings.
2. Render: **deploy the latest GitHub commit**. Keep
   `MESSAGEMIND_BACKGROUND_INDEX_ENABLED=true` and the existing dedicated
   Keychain indexing key. **Do not change the
   `MESSAGEMIND_SEMANTIC_MAX_INDEXED` cap** simply to increase speed. With
   cap 2060, indexing stops at 2060, regardless of speed.
3. Download the updated **background_index.py** and
   **setup_background_index.py** from GitHub into your existing
   `~/Downloads/MessageMind-main` (replace only those two files).
   Do not overwrite `sync_mac.py`, `auto_sync.py` or the contacts code.
4. Run:
   ```bash
   cd ~/Downloads/MessageMind-main
   python3 setup_background_index.py pause
   python3 setup_background_index.py install
   ```
   Type `ENABLE BACKGROUND INDEXING` to confirm the new 60-second schedule.
   The install replaces the previous launchd job and unpauses it.
5. Verify:
   ```bash
   python3 setup_background_index.py status
   tail -n 20 ~/Library/Logs/MessageMind/index.log
   tail -n 20 ~/Library/Logs/MessageMind/index-errors.log
   ```
   Website > Check indexing status shows the durable total.

**Cautions:** This remains a single-Mac browser-independent runner, not a
durable cloud job. Background endpoint authentication and the server-side cap
are unchanged. Batches can still be repeated if OpenAI succeeds but a database
write fails, resulting in extra token charges. An HTTP 429 or 503 stops that
run and is retried on the next launch; do not continue increasing speed if
these recur. To stop at any time run
`python3 setup_background_index.py pause`.

## Ask MessageMind — grounded AI answers with conversation context

New feature: **Ask MessageMind** appears above semantic search after deployment.
It answers natural-language questions by (1) embedding the question,
(2) retrieving up to six related *indexed* messages, (3) retrieving up to two
messages before and two after each match from the **same** nonempty
conversation label, limited to a four-hour window, and (4) sending a
bounded evidence set to OpenAI's `gpt-4.1-mini` to generate an answer.
Inline sources such as [M1] link to expandable original message cards.
The server checks that cited source IDs belong to retrieved messages.

**One-time database migration:** In Supabase SQL Editor, run
`../sql/migrations/ai_answer_schema.sql`. It creates only two privileged, read-only RPC
functions and a conversation/time index. Running it does NOT send messages
to OpenAI, delete data, or change automatic sync/indexing limits.

**Deploy:** Render > MessageMind > Manual Deploy > Deploy latest commit.
Existing `OPENAI_API_KEY` needs Chat Completions Request and Embeddings
Request permissions. No new API key or environment variable is required.

**Test:** Ask a question about a conversation from your already-indexed
history, optionally set **Contact or conversation**, check the specific
AI processing consent box, and click **Ask MessageMind**.
Verify the answer against clickable citation cards. Try a question with
insufficient evidence: the assistant should say what it cannot confirm.

**Privacy:** This feature is **off per question** until consent is checked.
The user's question, up to 24 selected source excerpts (up to 700 characters
each), timestamps, senders, contact names, and conversation labels are sent
to OpenAI. They are not sent by simply opening the page. API usage is charged
separately. The UI uses plain text for model output (not unsanitized HTML).
The Supabase service key and OpenAI API key stay on Render.

**Accuracy limits:** Only indexed messages are eligible as semantic anchors,
although nearby *unindexed* messages from the same chat can be included
as context. The assistant can still be wrong; citations prove the messages
exist, not that the model's interpretation is correct. A conversation label
may be missing or reused; in those cases the context expansion is limited
and may be inaccurate. The optional contact filter is a literal substring
match, not automatic person recognition. Relative dates (such as "last
weekend") are not currently resolved into database date filters. Full-history
aggregates such as "my most common word" are **not** supported; those need
separate statistics queries.

Offline regression tests (with dummy messages only):
`python3 -m unittest test_ai_answers.py`.

## Date-aware Ask MessageMind (November 2026)

**Why:** A semantic search for "Do I have plans this weekend?" previously
found an unrelated January message about having no plans. That was not
evidence about the current weekend.

**Setup:** Apply `../sql/migrations/date_aware_schema.sql` ONCE in **Supabase SQL Editor**, then
deploy the latest commit from GitHub to Render. The SQL only adds a
service-role-only read function (`mm_answer_search_dated`); it does not
reindex, delete, or export messages. No Mac updates or new API keys needed.
Existing sync and indexing proceed independently.

Ask MessageMind now uses the **server's clock in the browser's IANA timezone**
to interpret today, tomorrow, yesterday, this/next/last weekend, this/next/last
week, this/next/last named weekday, an unqualified weekday (upcoming), and
literal `YYYY-MM-DD` dates. The answer visibly shows the resolved event
dates and the message-search lookback.

For *planned future events* (e.g. "Do I have plans this weekend?"), messages
may have been sent before the event. The search considers messages written
during the 21 days preceding today's date through the earlier of the
event's end or the current time. For *past plans*, it looks back seven days.
For non-planning date questions, it searches messages sent on the resolved
date(s). This restricts **message send timestamps**, not the event date
contained within the message text; the model is instructed to check the
actual event date relative to EACH message's timestamp before drawing
conclusions.

When a date is recognized, an error in the dated RPC produces a setup
message rather than falling back to unrestricted historical search.
Multiple date phrases that cannot unambiguously resolve one target are
rejected with a suggestion to ask about one period at a time.
Messages without an indexed embedding cannot be semantic anchors, though
nearby unindexed messages in the same chat may still be retrieved as context.

**Limitations:** A 21-day lookback may miss plans made earlier; semantic
retrieval and language-model reasoning may miss or misunderstand evidence.
No calendar data is read and "I found no plans" does **not** prove there are
none. Some date expressions ("the 7th", "mid-month", or relative references
with multiple periods) are not yet supported. An unqualified weekday is
interpreted as the next occurrence, including today. If no credible
evidence is available the answer must express uncertainty rather than
confidently assert no plans.

**Test:**
```bash
python3 -m unittest test_date_retrieval.py test_ai_answers.py
```
These offline tests use dummy messages and do not call OpenAI or Supabase.
Try "Do I have plans this weekend?" in the website after applying the SQL
and deploying; check that the displayed resolved dates are correct.

## Cited-message conversation viewer (November 2026)

The **Ask MessageMind** response citations [M1], [M2], etc., now open a
read-only chronological conversation viewer. The same viewer can be opened
using **View surrounding conversation** on each source card. It highlights
the cited message, shows full stored message text and local timestamps, and
has **Load earlier**, **Load later**, **Jump to cited message**, and **Close**
controls. It initially retrieves up to 15 messages on each side of the
citation and loads additional pages of at most 15 messages on demand.

**Required setup:** Run `../sql/migrations/conversation_viewer_schema.sql` once in Supabase
SQL Editor, then deploy the latest GitHub commit in Render. No new API key,
permission changes, Mac downloads, or indexing changes are required.

**Privacy:** The viewer calls a new **owner-authenticated**, read-only
`POST /api/conversation/page` endpoint. Only the server may call the
service-role-only database RPC. Clicking a citation fetches messages from
Supabase to the logged-in browser; **opening the viewer does not send
additional messages to OpenAI**. Browsers display text as text, never raw
HTML. The viewer clears its message state on close and sign-out.

**Grouping limitation:** The current sync stores a `conversation` label,
not a stable chat-thread ID. Messages with the same nonempty label are
grouped for paging. Two unrelated chats with the same label could be
intermixed. If the cited message has no conversation label, the viewer
safely shows only that cited message, rather than inferring other threads
by phone number or contact name. Check timestamps and participants before
assuming messages belong to a single conversation.

**Verification:** Run the offline checks:
`python3 -m unittest -q test_conversation_viewer.py test_ai_answers.py`
(with Flask installed). On the live website, generate a cited answer,
click [M#], verify the blue-highlighted message and surrounding context,
then page earlier/later. If the database migration has not been applied,
the viewer displays a dedicated setup error rather than altering data.

## Ask MessageMind follow-up conversations (November 2026)

**No new SQL migration, API key, Mac-side sync update, or environmental
configuration is required** for this feature. Deploy the latest GitHub
commit in Render, then reload the website.

After the first cited answer, the page displays a **Continue the
conversation** composer. The owner can ask "Where was that?", "Who else
was coming?" or "What time did we decide?" without repeating the
original question. The page keeps the recent conversation visible and
provides **New conversation** to start over. Clicking citations continues
to open the read-only conversation viewer (requires the separate
`../sql/migrations/conversation_viewer_schema.sql` migration from the previous feature).

For each follow-up, the browser sends up to three questions (the original and two recent follow-ups) and
previous AI responses as conversational *hints*, and up to six GUIDs from
each recent answer. The server only reuses up to four GUIDs; it
**re-reads actual message text from Supabase**, not from the browser.
It also searches for newly relevant messages and combines the verified
evidence before asking the AI for a fresh answer with validated [M#]
citations. An explicitly new date overrides previous date context and
does not reuse older source messages. Otherwise the most recently
resolved date can carry forward to a short follow-up.

**Privacy:** The owner must approve a separate consent checkbox for
each request. New questions, up to three previous questions/AI answers,
limited verified message excerpts, names, and timestamps may be sent to
OpenAI. Previous responses are *not evidence* and the model is told
not to rely on them for factual claims. The website holds history in
the current browser tab's JavaScript memory only. It does not persist
follow-up turns to Supabase, cookies, sessionStorage, or localStorage,
and clears them on refresh, sign-out or New conversation. Existing
login session tokens are unchanged. This feature incurs separate API
charges for each follow-up and does not index/upload messages.

**Limits:** This is a bounded contextual helper, not a persistent chat
database. Source reuse needs at least one cited source from a recent
answer; uncertain or uncited previous answers are not treated as
proof. Citation reference numbers restart for each answer. The browser
shows only the latest few turns and only sends the original question plus two recent follow-up turns to the
server. Very long conversations may lose older details; New
conversation helps avoid topic/date confusion.

Regression tests:
```bash
python3 -m unittest -v test_followup_context.py test_ai_answers.py
```
These offline tests use synthetic messages and mock API calls.

## Hybrid AI search v1 — stronger answer retrieval

**Setup:** In Supabase SQL Editor, run `../sql/migrations/hybrid_search_schema.sql` once.
Then deploy the latest GitHub commit through Render and refresh MessageMind.
The SQL adds a GIN full-text index on message bodies and a **read-only,
service-role-only** function `mm_hybrid_answer_search`. It does not change
automatic syncing, embeddings, existing SQL functions, keys, or stored
message text. It does not send messages to OpenAI by itself.

**What it does:** Each AI question generates a 512-dimensional embedding
as before. The hybrid function retrieves up to 60 semantic embedding matches
and up to 60 PostgreSQL English full-text matches, under the **same**
existing contact and sent-date constraints. It combines the two ranks
using reciprocal rank fusion (RRF). Up to 24 top candidate messages
are returned to the server. A deterministic diversity pass selects
at most six source anchors, with at most two from the same labeled
conversation in a six-hour period. The prior same-chat context
expansion and verifiable [M#] citations continue unchanged.

Keyword-only matches may be messages with no embedding, so AI answers
can sometimes use relevant *unindexed* messages even while indexing
continues. Explicit per-question consent still applies before those
excerpts are sent to OpenAI. The UI shows when these anchors were used.

**Safety / fallback:** If the hybrid RPC is unavailable (for example,
before running SQL), the server uses the previous semantic retrieval
with the *same* date and contact restrictions. It never quietly
falls back to the entire history when a dated query fails. The UI
indicates semantic fallback. We do not fall back to an unfiltered
search if a contact filter was specified.

**Limitations:** A GIN index increases database storage. The keyword
branch matches English stemming/terms, not paraphrases; vectors
handle paraphrases. Conversation labels are not stable thread IDs
and may occasionally group unrelated chats. Even well-ranked messages
are not proof of a planned event. Date-aware filtering uses message
send timestamps and the AI still has to infer event dates from content.
The agent can still fail to find information, especially if it was not
texted or if retrieval misses the relevant record. This first iteration
does not use an expensive model reranker.

**Verification:** The hybrid SQL file includes a commented count-only
smoke test. After deployment, ask a known specific fact, check that
MessageMind reports hybrid search and opens accurate citations, and
compare with a broader ambiguous question. Offline tests:
`python3 -m unittest -v test_hybrid_retrieval.py test_ai_answers.py`.

## Intelligent query routing v1: exact newest received message

**Why:** An AI answer incorrectly claimed that a May 31, 2025 message
was the *last* received message even though a June 19 message existed.
Semantic/hybrid retrieval returns relevant samples, not guaranteed
maximum timestamps. A 100% complete embedding index does not make
semantic retrieval equivalent to a chronological database sort.

**Setup:** Run `../sql/migrations/chronological_lookup_schema.sql` once in Supabase SQL
Editor, then deploy the latest GitHub commit on Render. The migration
creates a read-only, service-role-only `mm_last_received_candidates`
RPC and two supporting indexes. It does not send anything to OpenAI,
delete messages, change sync/indexing, or require new API keys.

**Supported v1 question intent:** "What was the last message I received
from Adrian?", "What's the most recent text from Adrian?" and
"What was the last message I received from her?" (when "her" can be
resolved via a source cited in a previous answer).
For direct questions you can use the optional **Contact or conversation**
field with the person's full name, or exact sender identifier (phone/
email). Direct chronological lookups bypass embeddings and OpenAI.
An existing per-question consent checkbox is still displayed.

**How it works:** The server identifies the chronological intent
deterministically. For explicit names, the RPC matches exact contact
names or a complete first name. It gets the newest received message
per distinct sender, ordered by timestamp descending. If more than one
sender matches, it refuses to guess and requests the full name or
phone/email instead. For follow-up pronouns ("her"/"him"), the
server re-fetches the previous answer's cited message(s) from Supabase,
uses its verified sender identifier and stored contact name to check
for matching messages. If these resolve to multiple sender identities
(e.g. two phone numbers or duplicate names), it asks for clarification
rather than declaring a potentially stale message the newest. The previous AI-written text is
never trusted to establish identity or recency. The returned message
is cited as [M1] and can be opened in the read-only conversation viewer.

**Limits:** This first router only guarantees the latest *received*
message overall. Latest *sent* messages, last contact in either
direction, all-history counts, and date-restricted latest queries
are intentionally not handled yet. Such last-message questions
fail closed rather than silently using a relevance-ranked sample.
The answer is only as complete as the **synchronized database**;
unsynced Macs/iMessages, missing attachments, incorrect sender
labels, or aliases can still affect the result. Exact phone/email
is the safest contact selector when names collide. Messages without
a text body are reported as such, not skipped.

**Offline regression tests:** `python3 -m unittest -v
test_chronological_router.py`. They verify that the June 19
message beats a May 31 message, that pronouns rely on DB-verified
sources, and that ambiguous names never produce fabricated facts.

## Ambiguous contact chooser (November 2026)

If an exact chronological question matches several sender identities,
MessageMind now returns a list of matching identities with contact label,
sender address and last-message date. The user can click the intended
identity to verify its latest incoming message in the DB. If only a
single verified sender identity matches (including a previous cited
source used for pronouns), it responds directly. Nothing is silently
selected from multiple matches.

**Setup:** Run `../sql/migrations/contact_choice_schema.sql` in Supabase SQL Editor, then
deploy the latest GitHub commit in Render. This adds an owner-server-only
read-only SQL function. No extra OpenAI key, Mac update, or reindex is
required. Choices don't send any new message text to OpenAI.

**Security:** Browser-supplied candidate GUIDs are treated as untrusted.
On selection, the server recomputes the matches for the original contact
query and only accepts a GUID from the current candidate list. The exact
sender-identity lookup rechecks the corresponding database message.
The list is intentionally limited to 20 sender identities; if more
match, specify a narrower name/number.

**Caveat:** Distinct sender identities can belong to the same person
(they may have changed numbers) and saved contact labels aren't stable
unique contact IDs. The chooser does not silently merge them.

## Stage 1: Message Insights dashboard (November 2026)

**What it provides:** Under **Message Insights** on the main page you can
view total / sent / received messages, the sent-message share, monthly
activity, top 12 conversation labels, and two rankings of your most-used
words in *sent* messages: all words and excluding common English words.
You can filter by an inclusive local start/end date, year, or matching
contact/conversation label. Click a monthly bar to filter the entire
dashboard to that month. Toggle All / Sent / Received to adjust the chart
without a new database request. The summary is based on the entire
synchronized database, not the subset with embeddings.

**Deployment:** Run `../sql/migrations/insights_schema.sql` in **Supabase SQL Editor**,
then deploy the newest GitHub commit through **Render → Manual Deploy →
Deploy latest commit**. Refresh MessageMind and click **Load statistics**
under **Message Insights**. You can leave both dates blank for all time
or choose a year. Existing automatic sync, API keys and embedding worker
are unchanged; no Mac-side setup is required.

**Privacy and accuracy:** The SQL `public.mm_insights_dashboard` returns
only aggregate numbers and bounded lists of conversation labels and
words; it never returns raw message bodies or message IDs. The server
restricts calls to the existing **single authenticated owner**, validates
date/contact/timezone inputs, and calls the SQL RPC using its secret
service-role credential. No statistics or message text are sent to
OpenAI; no extra AI usage cost. Browser responses use no-store caching
and are cleared from dashboard memory on sign-out or session expiration.
The SQL operation only reads messages; it does not change stored data.

**Definitions:** "Total" means all rows in Supabase `public.messages`
matching the chosen filters. "Sent" and "Received" use the stored
`direction` values. "Top conversations" groups by stored
`conversation` label (fallback contact name/sender), so group chats
can appear and two different chats with the same name may combine.
Words are counted by splitting sent-message bodies into alphabetic
tokens, ignoring case and removing apostrophes (e.g., `don't` becomes
`dont`). Numbers and emoji do not count as words. The common-word
toggle filters a fixed English stop-word list, not a language model.
A month is grouped in your browser's IANA timezone. Date filters are
inclusive *local calendar days* (end boundary is the next midnight).
Missing messages, attachments, or unsynchronized devices are not included.
Statistics are refreshed **only when requested** so the free database
is not scanned continuously.

**Performance note:** The word frequency calculation reads and
tokenizes sent message bodies on the server. Over very large histories
this can take longer than basic message counts. If the endpoint times
out, narrow the date/contact filter and retry; a future iteration can
cache or incrementally maintain these aggregate counts. The displayed
monthly graph includes months with stored messages; zero-activity
months may not appear in this first version.

**Offline tests:** `python -m unittest -v test_insights_api.py`.
This covers owner authorization, input validation, daylight-saving
boundary conversions, empty results, missing SQL migration and
defense against accidentally returning raw message text.

## Stage 2: Advanced Texting Insights (November 2026)

**Setup:** In Supabase SQL Editor, run `../sql/migrations/insights_advanced_schema.sql`.
The Stage 1 `../sql/migrations/insights_schema.sql` function should already be installed.
Then deploy the latest commit on Render and refresh MessageMind. No new
OpenAI API key, Mac sync changes, embeddings, or permissions are needed.
The migration is a read-only, service-role-only RPC, and neither SQL
nor the dashboard sends messages to OpenAI.

Under **Message Insights → Advanced Texting Insights**, select the main
dashboard's optional date range and contact filter and click **Load
advanced insights**. The advanced section loads *on demand*, separately
from the original dashboard, so the existing summary remains usable if
the advanced computation takes longer. Select two comparison names
(optional) to view side-by-side sent/received counts and estimated
response delays for each; comparison counts use the same date range,
but search all chats independently of the main contact filter.

**Definitions and limitations:**
- **Busiest hour/day:** Count all synced messages by local hour (0–23)
  and local weekday (Monday–Sunday), using the validated IANA timezone.
  These counts include sent and received messages.
- **Your estimated reply delay:** Time from a **Received** message to the
  next **Sent** message in the same stored conversation label, only if
  greater than zero and no more than **six hours** apart.
  **Others' estimated reply delay** is the reverse **Sent → Received**
  switch. We show mean and median, plus sample counts. No samples means
  *not enough data*, never zero minutes. Multiple consecutive messages
  in one direction are treated as one turn; messages in groups may come
  from different people and can distort results.
- **Who started texting:** A new candidate "session" begins after
  **more than twelve hours** without another message in the same
  stored conversation label; the first observed message is attributed
  to Sent or Received. The first row in each selected date range has
  no prior row and is deliberately excluded. This does **not** prove
  who initiated a real conversation or relationship.
- **Top session conversations:** Number of these >12-hour gaps grouped
  by the stored conversation label, which may be reused or represent a
  group chat, not a unique canonical person.
- **Contact comparison:** Two independent text matches against stored
  conversation, contact or sender labels. The same group chat can
  appear in both comparisons. Results are not guaranteed to identify
  unique people and should not be used to make personal judgments.

All calculations run on the synced database, never from a small AI
retrieval sample. The API returns only counts, bounded labels, and
aggregate timings, not message bodies, GUIDs, or message-by-message
reply pairs. Only the existing authenticated owner can call it. The
server validates parameters and strips unrecognized fields before
returning a response. No automatic background scanning is introduced.
Closing the browser clears the dashboard; sign-out actively clears
the in-tab state.

**Performance:** Two optional comparison labels increase database
work. On very large histories, use a shorter date range if the query
takes too long. Neither Stage 1 nor Stage 2 creates persistent
statistics tables or modifies message records.

**Tests:** `python -m unittest -v test_insights_api.py
test_insights_advanced.py`; the GitHub Actions workflow runs both.
The tests use only synthetic data and do not validate the SQL against
the real Supabase instance, so check the live dashboard after running
the migration.

## Simplified navigation: Ask AI / Texting Insights / Settings (November 2026)

The primary navigation now consists of **three tabs**:

1. **💬 Ask AI** (default) — The current MessageMind assistant, follow-up
   questions, verifiable citations and conversation viewer. An optional,
   collapsed **Advanced search · exact keywords** drawer contains the
   existing local keyword search for pinpointing literal message text.
2. **📊 Texting Insights** — All Stage 1 and Stage 2 statistics, charts,
   date/contact filters, response-delay estimates and comparisons.
3. **⚙️ Settings** — Mac-sync instructions, plus an expandable
   **Indexing status & semantic search tools** section containing the
   original manual/indexing status and diagnostics. The older Smart
   Search preview and Legacy Ask AI tools remain functional in a
   collapsed **Older tools (optional)** drawer, not in main navigation.

No underlying search APIs, automatic syncing, embeddings, citations,
statistics, existing message data, or Supabase SQL functions are deleted
or modified. Other than existing explicit OpenAI/indexing operations,
switching tabs or expanding a drawer does not send any data to OpenAI.

Tabs support keyboard left/right arrows plus Home/End, responsive/mobile
layout, and in-page draft/result preservation when switching. Only the
tab name is saved in sessionStorage; **old six-tab preferences** migrate
to the closest new tab and expand the relevant drawer automatically.
Sign-out and expired sessions clear private search results, chat history
and Insights data, reset input forms, and reset the selected tab.

**Deploy:** No SQL migration, new API key or Mac update. Use
Render → Manual Deploy → Deploy latest commit, and refresh MessageMind.
**Checks:** `python -m unittest -v test_feature_tabs.py`,
`node --check app.js`, `node --test test_feature_tabs.mjs`.
These are included in GitHub Actions. The previously documented
six-tab navigation has been superseded by this section.

## Streamlined AI search forms (November 2026)

The Ask AI, follow-up, Semantic Search, manual semantic indexing, and
Legacy Ask AI forms no longer require manually checking an "I agree"
box before every action. **Clicking the corresponding Ask, Search,
Index next 10, or Send follow-up button** now deliberately starts that
operation and submits the existing `consent: true` value to the
server. Backend consent validation is retained; no AI API requests are
made simply by opening a page or switching tabs. Keyword Search, Smart
Search, and Insights already ran without separate consent checkboxes.

Short, non-interactive notices alongside AI-related buttons explain
which data can be sent to OpenAI and that API charges may apply. For
batch indexing of 50–1,000 private messages, the existing explicit
confirmation dialog is kept to prevent accidental bulk transfers and
unexpected billing. Background indexing on a Mac is unchanged.

Removed the lengthy Ask MessageMind introductory explanation and the
extra contact/whole-history paragraph to keep the primary screen
compact. The AI retrieval algorithms, privacy of local-only search,
citations, indexing safety cap, server authentication, and all Supabase
database functions are unchanged.

**Deployment:** Frontend-only changes to `index.html` and `app.js`.
Render → Manual Deploy → Deploy latest commit. No SQL migration or Mac
reconfiguration required. `test_feature_tabs.py` checks the absence
of obsolete consent checkboxes and verifies that AI endpoints still
send an explicit consent field on button submission.

## Ask AI form simplification and button feedback (November 2026)

The main **Ask MessageMind** form now contains only a question field and
the primary submit button. The optional **Contact or conversation**
filter has been removed from this form so AI search can infer matching
contacts from the question and previous turns, and use the existing
selectable-contact disambiguation when multiple senders match. Its
request explicitly sends an empty contact filter; exact chronological
lookup and follow-up history remain intact. Other filters in Advanced
Keyword Search and Texting Insights have **not** been removed.

The AI data-transfer sentence that previously appeared directly under
the main button has moved to **Settings → Privacy & API use** so the
main experience is cleaner without hiding the disclosure entirely.

The Ask button now brightens and glows on hover, compresses while
pressed, shows a visible keyboard-focus outline, and changes its label
to **Thinking…** while a request is in flight; it restores the normal
label and becomes clickable again after completion or an error.
Reduced-motion settings suppress the transform animation.

**Deploy:** Latest GitHub commit → Render Manual Deploy, then refresh.
No SQL migration, indexing restart, or Mac-side changes are needed.
The updated `test_feature_tabs.py` checks missing field references,
the unfiltered request payload, notice location and hover/press states.

## Accurate latest direct-message answers and consistent CTA buttons (Nov 7, 2026)

**Why:** Exact latest-message answers had inconsistently used semantic hits
for "when was the last time I talked to [person]" and the old received
lookup could return a group chat for "last personal message". Neither is
proof of the last one-to-one interaction.

**Install:** Run `../sql/migrations/direct_message_lookup_schema.sql` in Supabase SQL
Editor. The new `public.mm_last_direct_candidates` function is
read-only and service-role-only. Deploy the newest GitHub commit via
Render, refresh MessageMind and test:

- `When was the last time I talked to Analee?` — deterministic
  latest **sent or received direct text**, excluding labeled group chats.
- `When was the last time I received a personal message from Analee?`
  — deterministic latest **received direct text**, excluding labeled
  group chats. It does **not** classify message content as personal
  or meaningful.
- Follow-ups like `When was the last time I received a personal message
  from her?` can reuse a name stated in the previous **user-written
  question**, not a potentially incorrect previous AI response.

The database function conservatively excludes conversations whose
labels start with `Group:` (or `Group `) or contain comma-separated
participant labels, and excludes unlabelled conversations. The
application also rejects these group rows even if a broken database
function returns them. **A group chat without a recognizable group
label could still be misclassified**; source citations let you inspect
the conversation. With incomplete or conflicting data, MessageMind
must ask for clarification or say it cannot verify a direct message.
It cannot determine the last time you talked in person or by voice;
this feature checks saved texts only. If multiple direct chats match,
it offers selectable contacts and verifies the selected candidate in
the current database result set. Non-personal "last received" questions
retain their previous scope (which may include groups).

**Frontend consistency:** **Send follow-up**, **Load statistics**, and
**Sign in** share the Ask MessageMind hover glow, pressed state,
keyboard focus and reduced-motion behavior. Their button labels change
to `Thinking…`, `Loading…`, or `Signing in…` during requests,
and restore on success/error. These changes require no additional SQL
beyond the direct-message lookup above.

**Verification:** `python -m unittest -v test_chronological_router.py
test_feature_tabs.py` plus `node --check app.js`. Because GitHub Actions
is manual/pull-request only to avoid repeated notifications, run these
tests manually before release. A live Supabase SQL smoke check is
`select count(*) from public.mm_last_direct_candidates('Analee',null,'received');`.

## Duplicate contact choices across saved iMessage threads (Nov 7, 2026)

**Fix:** When two or more matching chronological candidates have a
**verified identical sender address**, MessageMind consolidates them
before prompting the user. US phone numbers with and without the
leading country code, common phone-number punctuation, and email
address casing are normalized. For instance, direct Analee messages
from `+1 (208) 757-7337` in two distinct saved conversations are
**one selectable identity**, and the most recent eligible message wins
regardless of which thread it came from.

Distinct **phone numbers/emails are never merged just because the saved
display name is identical**. An unrecognized sender such as `Me`
cannot establish a verified contact on its own; for latest *sent or
received* direct activity across multiple threads, the backend also
checks the most recent received sender in each thread to establish the
corresponding address. A sent-only thread with no received sender
verification may still require manual disambiguation.

The chosen message's original GUID, thread and timestamp are retained
for source citations. Server-side validation of any clicked contact
choice uses the **current consolidated candidate list**, so a stale
choice cannot force an older duplicate message to be returned.
No messages are merged, deleted or changed in Supabase, and no new
message text is sent to OpenAI.

**Deployment:** Backend-only `chronological_router.py` change.
Deploy the latest GitHub commit in Render and refresh MessageMind.
**No new SQL migration or Mac-side changes are required**.
Offline tests in `test_chronological_router.py` cover duplicate
Analee numbers and out-of-order dates, separate people with the same
name, stale selections, and newest sent messages across threads.
CI remains manual/pull-request only to avoid extra failure emails.

**Limit:** The existing Supabase direct lookup returns one latest
message per stored conversation label and at most 20 candidates.
When conversation labels themselves are unreliable or multiple people
share one number, the system cannot perfectly reconstruct their
identities; verify the cited original thread if something looks wrong.

## Critical fix: named group chats must never count as personal (Nov 7, 2026)

The previous "personal"/"last talked to" search guessed that a
conversation was direct if its label didn't contain "Group" or commas.
This is incorrect for named groups such as **Spotify 🎧**. The Mac
Messages database contains authoritative chat membership signals
(`chat.style` and `chat_handle_join` participant count), but the old
sync discarded them.

### One-time installation (in this order)

1. Open **Supabase SQL Editor** and run **`../sql/migrations/chat_kind_schema.sql`**
   from GitHub. It adds an optional `chat_kind` column, an authenticated
   metadata backfill RPC, and updates the direct-message lookup to
   require **`chat_kind='direct'`**. It never deletes or alters message
   bodies. Existing rows stay NULL until classified.
2. On Render, **Manual Deploy → Deploy latest commit**. This supports
   `chat_kind` on new sync uploads and adds `/api/sync/chat-kind`,
   authenticated using the **existing Mac sync key**. No additional
   credential or OpenAI API call is needed.
3. **Update the files on your Mac** that run MessageMind syncing.
   Copy the newest `sync_mac.py` and `backfill_chat_kind.py` into your
   active MessageMind folder (download the latest repository ZIP, or
   pull the latest Git commit if your local folder is a clone).
   If you manually replace `sync_mac.py`, keep a backup of your copy.
4. **Preview locally** (Mac Terminal, inside that folder):
   `python3 backfill_chat_kind.py --limit 100`.
   This reads only GUIDs and chat membership from macOS Messages
   read-only, prints aggregate counts, and sends **nothing**.
5. To classify your entire synced history and update Supabase with
   *metadata only*, explicitly authorize the one-time transfer:
   `python3 backfill_chat_kind.py --limit 100000 --upload --acknowledge-cloud-storage`
   It uses the existing Mac Keychain sync key, works in bounded
   100-record batches, and checkpoints safely at
   `~/.messagemind-chat-kind-state.json`. If interrupted, run the
   same command again to continue. It sends only `guid` and
   `chat_kind` (direct/group/unknown), **not message contents,
   names, participants or timestamps**.
6. In Supabase SQL Editor, check metadata coverage **without reading
   messages**:
   `select coalesce(chat_kind,'unclassified') as kind, count(*)
   from public.messages group by 1 order by 1;`
   The count of unclassified rows should fall as backfill completes.
   Some records may remain unclassified if they are absent from the
   current Mac database. Backfill does **not** advance the normal
   message-sync checkpoint or create duplicate messages.

### Safety rules

- A chat is marked **group** if macOS reports group-style chat (43)
  or more than one remote participant.
- A chat is marked **direct** only if exactly **one** chat is linked
  to the message, exactly **one** remote participant exists, and
  the chat is not group-style.
- A record with missing/ambiguous membership is **unknown**.
  **Unknown and group messages are excluded** from personal/direct
  lookups, regardless of display name.
- The SQL RPC adds a `verified-direct:` marker to the returned
  identity key. The API rejects results lacking this marker, so an
  outdated label-based SQL function fails closed rather than returning
  a group message again. Normal keyword and general AI search still
  include groups where appropriate; only queries asking about
  **personal/direct** messages and the newest **direct** exchanged
  text use this classification.
- MessageMind cannot determine whether a direct message is emotionally
  personal or the date of the last phone/in-person conversation. The
  feature identifies one-to-one texts only, and citations link to
  the original stored message.

### Offline checks

`python -m unittest -v test_chat_kind.py test_chronological_router.py`
verifies a synthetic Spotify-named group, metadata-only backfill,
server validation and exact direct lookup. GitHub Actions remains
manual/pull-request only to avoid routine email notifications. These
offline tests do not validate the actual Mac chat.db or live Supabase
migration, so check the verified results on MessageMind after backfill.

## Consistent button feedback for common actions (November 7, 2026)

**Search** (exact keyword search), **New conversation**, **View surrounding
conversation**, **All time**, and **This year** now use the same hover
glow, pressed state, visible keyboard focus and reduced-motion support
as **Ask MessageMind**. Search shows `Searching…`; source conversation
buttons show `Opening…`; and the quick Insights date presets show
`Loading…` while their existing requests complete. Buttons guard
against accidental repeated submissions and restore their normal label
and enabled state after success or error. Switching to a new
conversation remains immediate, so it does not display a fake loading
state.

**Deployment:** Only `index.html`, `style.css`, `app.js` and
`test_feature_tabs.py` changed. Deploy latest GitHub commit to
Render and refresh. No Supabase SQL or Mac syncing changes required.
GitHub Actions remains manual/pull-request only.

## Compact AI sources and universal button feedback (November 7, 2026)

The **Ask AI** answer is now displayed as clean prose: generated
`[M1]`, `[M2]`, etc. evidence markers are stripped **in the display
only**, rather than turned into inline buttons. The full **Sources**
list appears immediately beneath the answer, with sequential human
labels (Source 1, Source 2, ...) and the original text, timestamp and
sender/conversation title. The raw GUID/Original message ID is not
printed; it remains attached internally to the source so
**View surrounding conversation** still loads the correct cited text.
Source records and server-side provenance are unchanged.

In the conversation viewer, remove the two repeated explanatory lines
about Supabase/OpenAI and grouping by conversation label. A short
warning still appears only if the conversation cannot be verified for
the cited message; do not silently show unrelated history.

All `button` elements now share hover glow/lift, pressed feedback and
visible keyboard focus, with a reduced-motion fallback. This includes
**Close**, all viewer controls, source conversation buttons, feature
tabs, search, indexing actions and Insights controls. Loading labels
and duplicate-click prevention remain on buttons that perform network
requests; instantaneous actions still execute immediately.

Only `index.html`, `app.js`, `style.css` and the offline frontend
tests need updating. Deploy the latest GitHub commit in Render and
refresh MessageMind. No Supabase SQL, Mac sync, or message reindexing
is necessary.

## Exact message counts in Ask MessageMind (November 2026)

Questions such as **"How many messages have I sent back and forth with
Camden?"**, **"How many messages did I send Camden?"** (use "to Camden"),
**"How many messages did I receive from Camden?"**, and
**"Who have I texted the most?"** now use direct database aggregation,
**not** the 15-message semantic relevance sample. Supports month and
year scopes such as "in October 2026", "last month", and "this year".
Other questions continue to use the existing AI retrieval and
chronological routes.

**Required one-time migration:**
1. Ensure `../sql/migrations/chat_kind_schema.sql` was installed and the local Mac
   `backfill_chat_kind.py` metadata classification has been run.
   Unclassified chat rows cannot be safely counted as direct texts.
2. Open the repository's `../sql/migrations/message_statistics_schema.sql`, copy its
   entire contents, and run it in **Supabase SQL Editor** once.
   This installs a read-only, service-role-only aggregation function.
   It does not upload, delete, reindex, or modify messages.
3. In **Render**, deploy the latest GitHub commit and refresh the site.
   No new API key or environment variable is necessary.
4. Try "How many messages have I sent back and forth with Camden?"
   and compare against Texting Insights. Different contact/group-chat
   scope may lead to different counts.

Privacy/accuracy: exact counts refer to verified direct-message records
**currently saved in Supabase**, not unsynced or deleted local messages.
A thread whose received sender addresses conflict is excluded; contacts
sharing a first name are not automatically merged, and displayed labels
do not establish unique identities. Counts may exclude direct messages
that lack verified chat-kind metadata or sender identity; when detected,
the answer explains the limitation. The new route sends no message text
to OpenAI and includes no source GUIDs. Direct numerical answers don't
show citation cards because aggregation produces no individual excerpts.
If the migration is missing, the app returns a migration error rather
than inventing a count from AI search results.

Offline routing tests: `python3 -m unittest -v test_statistics_router.py`.

## Exact longest/shortest message answers (November 2026)

"What's the longest message I've received from Camden?" now routes to
an exact Supabase query rather than using 18 relevant AI snippets.
It supports longest/shortest, sent/received, character length (default)
or word count, and month/year filters. It displays the stored message,
its timestamp and length, plus a source card with the surrounding
conversation button. This does not require semantic/hybrid indexing
or send text to OpenAI.

**Install:** In Supabase SQL Editor, run the new
`../sql/migrations/message_extrema_schema.sql` file. It creates a service-role-only,
read-only function and changes no messages. Install
`../sql/migrations/chat_kind_schema.sql` and run your Mac chat-kind backfill first;
only verified one-to-one chats are eligible. Then deploy the latest
GitHub commit in Render and refresh the page.

If several different contact identities match a first name, the
answer lists alternatives rather than combining them. Group chats,
unclassified chats and chats with conflicting received-sender
identities are excluded. The database result is exact **within the
eligible synced data**; this is not proof that every Mac message was
uploaded. Tests: `python3 -m unittest -v test_message_extrema.py`.

## Newest-message lookup now supports overall, sent, received, direct, and named (November 2026)

Ask MessageMind:
- **"What is my most recent message?"** — newest stored message,
  sent or received, including groups.
- **"What's the last message I sent?"** — newest outgoing message.
- **"What's the last message I received?"** — newest incoming message,
  including groups.
- **"What's my most recent personal message?"** — newest message
  from a Mac-verified direct chat only; excludes groups and unknowns.
- **"What's the last personal message I received?"** — newest incoming
  verified direct message.
- **"What's my most recent message to Camden?"** or
  **"What's the last text I sent Adrian?"** — newest outgoing message
  from a verified one-to-one conversation with that person.
- **"What's my last message with Camden?"** — newest sent or received
  verified one-to-one message with that person.

These questions run read-only database queries, not the AI's limited
semantic retrieval window. They display the actual text, timestamp,
direction, and a source card with **View surrounding conversation**.
AI embeddings and OpenAI calls are not used by the lookup.

**Deployment:** Deploy the latest commit in Render and refresh. Global
newest-message questions require **no new Supabase SQL**; they read the
existing `messages` table, ordered by `timestamp desc, guid desc`.
For **named outgoing / named one-to-one** questions only, also run
`../sql/migrations/latest_direct_message_schema.sql` once in Supabase SQL Editor. It
installs a service-role-only, read-only RPC (no message mutations).
Direct lookups require prior `../sql/migrations/chat_kind_schema.sql` migration and
Mac chat-kind metadata backfill to be complete.

Named matches remain distinct for different verified addresses; the
user must select between candidates when ambiguous. Group and unknown
chat-kind rows never appear in the direct-message lookup. A bare
"my most recent message" means **most recent overall**, including
received and group messages, not automatically most recent **sent**.
Explicit date-filtered last-message questions are not yet supported;
the server refuses them rather than silently returning an all-time
result. Existing contact-specific received queries and pronoun
follow-ups continue to use their previously installed RPCs.

All results are relative to the synced records stored in Supabase:
an older newest stored message can mean the Mac sync is behind.
Run synthetic tests with
`python3 -m unittest -v test_recent_message_lookup.py test_chronological_router.py`.
No destructive operation or AI reindexing is needed.

## Restore contact names from local VCF (Nov 2026)

Your 16 MB `~/Documents/MessageMind-contacts.vcf` export can resolve
phone numbers without the missing `contacts_helper.swift`. Contact book
contents stay on the Mac. Only the matched name on an individual message
is uploaded with the normal synchronization, as before.

### Safe local fix (preserves existing Mac customizations)

Download **`vcf_contacts.py`** and **`install_vcf_sync_patch.py`** from
this repository into your currently active
`~/Downloads/MessageMind-main` folder; don't replace the local
`sync_mac.py` or `sync_runner.py` with the repository copies.

```bash
cd ~/Downloads/MessageMind-main
python3 install_vcf_sync_patch.py
python3 -m py_compile sync_mac.py sync_runner.py vcf_contacts.py
python3 sync_mac.py --incremental --limit 10 --contacts-file ~/Documents/MessageMind-contacts.vcf
```

The final command is a **read-only preview**: no messages are uploaded
and the incremental sync checkpoint does not advance. The patcher also
creates timestamped backup copies of both scripts. Once preview is
successful, the already-installed 5-minute auto-sync will resume passing
`--contacts-file` and matching names. Check
`tail -n 25 ~/Library/Logs/MessageMind/sync.log` and
`tail -n 25 ~/Library/Logs/MessageMind/errors.log`.

### Repair already-synced messages without changing the sync checkpoint

Run **`../sql/migrations/contact_names_schema.sql`** in the Supabase SQL Editor, then
deploy the latest GitHub commit to Render to enable
`/api/sync/contact-names`. Copy **`backfill_contact_names.py`** beside
`vcf_contacts.py` in your local MessageMind folder. Preview:

```bash
python3 backfill_contact_names.py --limit 100
```

After confirming the preview, upload one small metadata-only batch:

```bash
python3 backfill_contact_names.py --limit 100 --upload --acknowledge-cloud-storage
```

You can then continue in bounded chunks with
`--limit 1000 --upload --acknowledge-cloud-storage`, repeating until
the Mac messages history is covered. The independent
`~/.messagemind-contact-backfill-state.json` resumes after each
acknowledged batch; it **does not reset or advance**
`~/.messagemind-sync-state.json`. Only verified one-to-one
conversation contact matches are included. Contact names already
present are not overwritten; only blank or number-like contact labels
are repaired. No message bodies or full contact export are transmitted
by this repair endpoint. This process updates cached cloud metadata
but does not rewrite embeddings. Do not manually remove the
backfill-state file or reset the sync checkpoint.

Synthetic offline checks:
`python3 -m unittest -v test_vcf_contacts.py`

## Exact dated conversation activity (November 9, 2026)

The **Ask MessageMind** AI route now recognizes questions like:

- "Did I not talk to Peter yesterday?"
- "Did I text Peter yesterday?"
- "How many people did I talk to yesterday?"
- "I only talked to two people yesterday?"
- "Who did I text yesterday?"
- "What group chats did I text in yesterday?"
- "How many messages did Peter send yesterday?"

These questions no longer pass a small relevance-ranked sample to the AI
and incorrectly infer "no messages". They request **every stored message
in the selected local date range**, paginated in 500-message batches, and
calculate counts deterministically. The date range uses the browser's
IANA timezone with midnight-inclusive/midnight-exclusive UTC bounds.
For example, a text at **11:56 PM MST on November 8** is correctly
included in **November 8**, even though the UTC timestamp is November 9.

A one-on-one conversation is counted only if `chat_kind='direct'`.
Group chats (`chat_kind='group'`) are reported separately; unknowns
are excluded from person counts. Received phone/email senders can
reconcile duplicate labels into an address identity, but a conversation
label containing multiple verified received addresses is excluded as
ambiguous. People with multiple independent addresses may appear as
multiple identities when no verified linkage exists. Thus counts are
of **verified one-to-one chat identities**, not proof of unique humans,
and only include stored/synced records. "Talk" in an answer means
messaging, not phone calls or in-person conversation.

**Deploy** the latest GitHub commit in Render and refresh. **No Supabase
SQL migration, Mac sync change, message reindex, or OpenAI call is
required** for these dated activity lookups. Sources below the answer
are representative examples, not the full database count. Unsupported
content questions ("why did Peter say that?") continue through
semantic AI retrieval.

**Synthetic offline regression checks:**
`python3 -m unittest -v test_activity_router.py`.
Tests include the Peter November 8 boundary, named group exclusion,
distinct contact counts, pagination past 500 records and a full Flask
route with embedding/API calls forbidden. These are not live Supabase
tests; verify against your own Messages after deployment.


## Live macOS Contacts sync (November 2026)

MessageMind can now automatically recognize new and renamed people after their
contacts have synced to the Mac. The same five-minute LaunchAgent that
synchronizes Messages queries Apple's authorized Contacts framework through
the local contacts_helper.swift script. No new daemon or scheduled job is
installed.

Privacy and safety:
- Contacts names, phone numbers and email addresses stay on the Mac. Only
  per-message GUID + matched name reaches the existing cloud endpoint.
- New messages still sync normally. A contact change triggers a targeted
  metadata-only refresh of existing verified one-on-one Mac chat messages.
- Group chats, unknown membership and shared/ambiguous address matches are
  excluded. Contact deletions are not automatically propagated to cloud
  history. The original Messages checkpoint is never changed by this repair.
- A local state file with hashes (not the whole address book) and a resume
  cursor is stored with user-only permissions in
  ~/Library/Application Support/MessageMind/live-contact-refresh.json.
- On the first run, the old VCF export is used only as a baseline for detecting
  addresses added or renamed since that export. Future runs use Mac Contacts.

One-time server deployment: in Supabase SQL Editor execute
../sql/migrations/live_contact_names_schema.sql, then in Render deploy the latest GitHub commit.
This upgrades the existing service-role-only contact metadata RPC to accept
renamed direct-message labels without modifying any message body.

One-time Mac preparation: Download the following three NEW files from
this repository into the CURRENT ~/Downloads/MessageMind-main folder:
contacts_helper.swift, live_contact_refresh.py,
install_live_contacts_patch.py. Keep the existing local sync_mac.py,
sync_runner.py and auto_sync.py files; the patcher makes dated backups of
all three and preserves local changes. The existing vcf_contacts.py
and backfill_contact_names.py must also be present.

Run these commands in Terminal, one at a time:

    cd ~/Downloads/MessageMind-main
    python3 install_live_contacts_patch.py
    swift contacts_helper.swift --authorize
    swift contacts_helper.swift --check
    python3 live_contact_refresh.py --limit 20

The first two Swift commands ask for and confirm macOS Contacts permission.
The preview command reads local metadata only; it does not upload or modify
the checkpoint. Contacts authorization requires an interactive Mac session.
In macOS System Settings > Privacy & Security > Contacts, check the
permission for Terminal/the Contacts helper. macOS can apply different
background LaunchAgent access restrictions.

After the preview, to refresh currently missing names immediately, run:

    python3 live_contact_refresh.py --limit 500 --upload --acknowledge-cloud-storage

The five-minute background job will also apply bounded metadata updates
automatically on contact changes, resuming any partially processed batch.
If background Contacts permission fails, the normal message upload
falls back to the existing exported VCF and logs a warning; newly added
names cannot update until full Mac Contacts access succeeds.

Verify with:

    python3 setup_auto_sync.py status
    tail -n 30 ~/Library/Logs/MessageMind/sync.log
    tail -n 20 ~/Library/Logs/MessageMind/errors.log

Do not publish VCF exports, contact lists, message contents, or sync keys.
Offline tests: python3 -m unittest -v test_live_contact_refresh.py.
Actual macOS Contacts permission and launchd access require local testing.


## Shared contact recognition (November 2026)

MessageMind now resolves contact aliases in one common place BEFORE
message statistics, longest/shortest, latest-message queries, dated
texting activity, and semantic/AI answers.

Deploy: run ../sql/migrations/contact_directory_schema.sql in Supabase SQL Editor (once),
then deploy the latest commit in Render. No Mac scripts or sync checkpoint
changes, and no message reindexing, are required for this server feature.
Newly added Mac contacts must finish syncing their names first.

Examples:
- Trey -> Treyden Hall by an unambiguous first-name prefix (3+ letters).
- Bob -> Robert Wilson through a built-in common nickname family.
- Ben (185th ward) -> full saved contact label.
- 7639990017 and +17639990017 -> same normalized US number.
- Alex matching multiple independently verified people -> choose a
  person using the new verified identity-choice buttons.
- Who does this phone number belong to: 17639990017? -> a database
  contact lookup, not a semantic sample and not an inherited date.

Only one-on-one chats with a verified received address enter the contact
directory; group chats, ambiguous labels, and unverified sent-only threads
are excluded. Identical first names or full contact display names on
different verified addresses never cause automatic identity merging.

Nickname coverage includes common English variants and safe first-name
prefixes. It cannot infer arbitrary private nicknames never reflected in
saved labels or the built-in nickname table.

The server reads names and addresses already attached to synchronized
one-on-one messages, not message bodies or the full Mac Contacts book.
No extra OpenAI request is made to resolve names. Content questions
continue to use the existing explicitly authorized AI retrieval flow.

Synthetic tests:
python3 -m unittest -v test_contact_resolution.py test_contact_resolution_integration.py

These regression tests were added but have not yet been executed
against the user's live Supabase account.


## Visible follow-up errors, retries, and exact word-in-conversation rankings

The Ask MessageMind follow-up form now displays request progress and error
details **directly below Send follow-up** instead of only above the answer
history. It keeps the unfinished question and existing answer on failures and
shows a Retry follow-up button. New questions receive the same behavior.
Browser requests have a 90-second limit and distinguish timeouts, network
failures, upstream HTTP errors, and invalid JSON/HTML error responses. The
backend converts outbound transport timeouts to redacted application errors.

### One-time SQL update for exact mention counts

In Supabase SQL Editor, run **../sql/migrations/word_mentions_schema.sql** once, then deploy
the latest GitHub commit to Render. Refresh MessageMind (hard refresh if its
browser script is cached). No Mac sync changes, message upload, or reindex are
required. The SQL function is restricted to the service role.

Examples:
- "What personal conversations include the name Preston the most?" counts
  messages with the whole word Preston in chats marked direct, and ranks
  the stored conversation labels.
- "Which chats mention Preston most?" includes stored direct + group labels.
- "Which group chats mention Preston the most?" uses only group chat labels.

Counts are of **messages containing the word**, not total word occurrences
in each message. The query uses the entire synchronized database, not a
small AI relevance sample, and does not send new message contents to OpenAI.
Unknown/unclassified chats are excluded; names can change and identical
stored labels may combine distinct historical conversations. Only single
English-alphabet word terms are currently recognized in this exact route.

The database's full-text index is optional. If searches are slow as the
message archive grows, the schema file includes an optional GIN-index
command. For diagnostics, the answer route returns the stage name without
returning message bodies, database details, or credentials.

Synthetic regression checks:
    python3 -m unittest -v test_word_mentions_router.py

UI timeout behavior should also be verified in the browser by checking that
a failed follow-up leaves its input intact and displays an inline error and
retry button; the client-specific tests have not been executed in-browser.


## Exact personal-chat existence and conversation counts (November 2026)

MessageMind can now respond to these questions without AI search:

- Do I have a personal chat with Preston?
- Have I ever texted Trey? (outgoing messages)
- Has Trey texted me? (incoming messages)
- Who have I exchanged messages with?
- How many personal chats, group chats, or conversations do I have?
- How many people have I texted?

These questions use verified Supabase message metadata, not semantic
embeddings or relevance-ranked AI samples. They return counts and latest
message timestamps in the browser's timezone without sending new message
contents to OpenAI.

### One-time activation

1. Run **../sql/migrations/direct_chat_overview_schema.sql** in Supabase SQL Editor.
   This adds a service-role-only read-only RPC. No message data or secrets
   should be copied into the SQL editor.
2. In Render, deploy the latest MessageMind commit.
3. Refresh MessageMind and ask "Do I have a personal chat with Preston?"

This avoids the older AI answer search path for those questions, but
it does not repair the underlying mm_answer_search HTTP 500 error that
can still affect other general AI-search requests.

### Identity and data-completeness rules

Saved full names, commonly recognized nicknames, shortened names and
normalized phone/email identifiers are resolved against the existing
verified contact directory. Ambiguous matches ask the user to choose.

Personal chats count only messages marked direct whose stored label has
one independently verified received sender. Group chats are never
counted as people. Conflicting sender labels, sent-only labels without a
verified identity, and unclassified records are excluded and reported.
A missing verified match means "couldn't verify", not proof no messages
exist. Identity totals count independent verified addresses; identical
real people using multiple numbers may be counted separately. Display
labels can change, so conversation counts are approximate distinct
stored labels, not immutable chat IDs.

### Synthetic tests

Run: python3 -m unittest -v test_chat_overview_router.py

The regression tests cover contact aliases, Preston presence, count and
latest timestamp, sent versus received, incomplete records, ambiguous
names, group chat exclusion and no OpenAI calls. The tests have been
committed, but live Supabase validation remains necessary after deployment.


## Exact "Who do I talk to the most?" rankings and calculation follow-ups

The Ask MessageMind route supports:
- "Who do I talk to the most?" -> exact all-time sent + received message count.
- "Who have I texted the most?" -> exact messages SENT by you.
- "Who have I received the most messages from?" -> received messages.
- "Who do I talk to the most in October 2026?" -> exact local-time month.
- "How did I get these results?" -> reruns the previous *supported ranking*
  and explains the calculation, instead of using semantic AI retrieval.

Answers show ranked contacts with exact counts, sent/received subtotals,
tie disclosure, and exclusions. Group chats never inflate one-on-one
counts. Identities are grouped by independently verified received phone
or email address, not just contact display names. If a stored direct
conversation label has multiple received addresses, it is excluded;
sent-only unverified labels and unknown chat types are excluded, too.
Phone calls and face-to-face conversations are not counted. A contact
using multiple addresses may appear as separate identities.

### Activate this exact ranking

1. In Supabase SQL Editor, run **../sql/migrations/top_contacts_schema.sql** once.
   It installs the server-role-only, metadata-only
   mm_top_direct_contacts function; it doesn't reupload messages.
2. Deploy the latest MessageMind commit to Render.
3. Refresh MessageMind, ask "Who do I talk to the most?", and follow
   with "How did I get these results?". Check that each answer reports
   direct exact counts and that the explanation describes how they were
   calculated.

No Mac sync changes, new embeddings or message reindexing are needed.
The previous AI sample answer may differ from the new complete count.

### Diagnose the older AI search HTTP 500 separately

**../sql/migrations/top_contacts_schema.sql bypasses mm_answer_search for rankings, but it
does not fix the general AI search function.** To investigate without
exposing private conversation content, run **../sql/diagnostics/answer_search_diagnostic.sql**
in the Supabase SQL Editor. The final SELECT returns only whether the
existing function executed, the indexed-message count and, if needed, a
SQLSTATE error code and category. No message content, phone numbers,
names, GUIDs, API keys or embedding vectors are returned.

Share only that safe JSON result to isolate the specific SQL failure
before changing or rebuilding the older semantic search. Do not paste
Supabase service-role keys, raw error traces containing messages, or
message excerpts into public issues.

Synthetic tests: python -m unittest -v test_top_contacts_router.py
The GitHub manual/PR verification workflow includes these tests; they
haven't been run against your live Supabase account.


## Context-aware contact ranking follow-ups (November 2026)

After asking "Who do I talk to the most?" and optionally "How did you get
these results?", you can ask:

- "Where do Trey and Payton land?"
- "Where does Trey rank on the list?"
- "What about Preston?"
- "What rank is Payton?"

MessageMind now **reuses the previous ranking question's date range and
metric**, re-resolves the explicitly named contacts, and runs
mm_rank_direct_contacts for their precise positions across the **entire
verified ranking**, even if they are outside the top 10. A repeated count
is not estimated from the previous answer or from AI search samples.
This feature uses stored metadata only and does not call OpenAI.

The database uses the same one-to-one sender verification, exclusions and
identity grouping as the existing mm_top_direct_contacts function. Tied
contacts have the same competition rank (1, 2, 2, 4) and ties are called
out. Unknown names yield an inconclusive result, never an invented rank;
ambiguous aliases ask you to choose the right contact, including when
two names in the same question both require disambiguation.

The browser provides the last three questions and retains the original
question of each conversation. Follow-ups are routed only when there is
a recent relevant ranking; an unrelated topic interrupts that context.

### Activate

1. In Supabase SQL Editor, run the **new**
   `../sql/migrations/rank_followup_schema.sql` once (after `../sql/migrations/top_contacts_schema.sql`).
2. In Render, deploy the latest GitHub commit.
3. Refresh MessageMind; ask the three-question chain above.

No Mac sync changes, reindexing or new message upload is needed. This
avoids the existing mm_answer_search HTTP 500 for the supported rank
follow-ups, but does **not** repair general semantic search.

Regression checks (synthetic data, no user messages or private keys):
`python -m unittest -v test_rank_followup_router.py`. The tests include
a prior ranking plus intervening explanation, ranks outside top 10,
unknown contacts, topic switches and sequential disambiguation.


## Diagnose PostgREST HTTP 500 after SQL Editor checks pass

When `../sql/diagnostics/answer_search_diagnostic.sql` reports all cases passed but a live
question still fails, the difference may be the API role, timeout,
input parameters or PostgREST routing. The private SQL Editor does NOT
validate how Render uses the Supabase Data API.

The server now preserves ONLY standardized SQLSTATE / PostgREST error
codes (e.g. `57014` = query canceled or statement timeout) from API
errors, never messages, hints, body snippets or embedding values. A
failed question shows `[database code: ...]` alongside its HTTP status.
Render logs record only `supabase_rpc_failure rpc=mm_* http=... code=...`,
so when the hybrid search fails and a fallback also fails, you can
identify each RPC independently.

After deploying:
1. Ask an open-ended question that previously failed.
2. Copy ONLY the HTTP status and five-character SQLSTATE or PGRST code
   from the inline error. Do not share private message bodies.
3. If no code is shown, check Render service Logs for
   `supabase_rpc_failure`, recording only the RPC function name/status/code.
4. Use Supabase Logs or query performance reports to investigate the
   failing RPC. If code is `57014`, check service-role/PostgREST statement
   timeouts and SQL query performance before raising timeouts.
5. Do not automatically reinstall SQL functions, raise privileges or
   send private search payloads into third-party logging tools.

This is safe diagnostics, not a claim that the underlying HTTP 500
problem is already repaired. Synthetic tests run in
`test_upstream_error_diagnostics.py`.


## Strict direct-conversation topic search

For questions such as **"What have Trey and I discussed about basketball?"**,
MessageMind now treats *Trey as a conversation participant*, **not** as
a keyword to find in other people's messages.

- Resolves Trey against the independently verified contact directory.
  If Treyden Hall and Treyton Brickey are both candidates, asks you to
  select one rather than guessing.
- Searches only direct-chat message records associated with that
  verified sender identity, with both lexical and embedding retrieval.
- Excludes group chats, unclassified messages, sent-only unverifiable
  labels, and ambiguous labels from that scoped search.
- Does **not** reuse earlier unrelated source messages or expand context
  using display labels that could cross conversation boundaries.
- If no verified identity exists or the search fails, **never** silently
  falls back to third-party conversations mentioning the person's name.
- Still relies on the available indexed/synchronized messages;
  an insufficient answer is not evidence that no discussion occurred.

### One-time activation

1. In Supabase SQL Editor, run **../sql/migrations/direct_discussion_schema.sql**. It adds
   the service-role-only `mm_direct_discussion_search` RPC. No existing
   messages, contacts or embeddings are modified.
2. Deploy the latest commit to Render and refresh MessageMind.
3. Re-ask **"What have Trey and I discussed about basketball?"**, select
   the correct Trey if prompted, and confirm the sources are all from
   that one-to-one chat.

The exact regression tests are in `test_direct_discussion_router.py`,
including rejecting a malicious/cross-conversation result and avoiding
the general hybrid fallback. The GitHub Actions suite passed. Broader
AI-search questions that don't specify a direct participant still use
general semantic/hybrid retrieval.


## Person as participant vs. person mentioned

MessageMind distinguishes **WITH Trey** from **ABOUT Trey** for common,
explicit phrasings. These are different search scopes:

- **"What have Trey and I discussed about basketball?"**, **"Find my
  texts with Trey about basketball"**, **"What did Trey say about
  basketball?"** → resolve Trey as a verified one-to-one participant
  and search only that verified direct conversation. Similar first names
  can prompt you to choose. Group chats and third-party mentions cannot
  satisfy this direct-chat search.
- **"What have others said about Trey?"**, **"Show messages about Trey"**,
  **"What conversations mention Trey and basketball?"** → search
  messages whose **body explicitly mentions "Trey"**, across chats.
  A contact or conversation label containing Trey is *not* evidence.
  These literal mentions do not prove which person named Trey was meant.
- **"What did Kevin and I discuss about Trey?"** → Kevin is the chat
  participant and Trey is the discussion topic. This is a WITH-Kevin
  search and cannot substitute unrelated messages about Trey.
- **"What have other people said about him?"** can inherit the subject
  only when the *immediately prior question* has one sufficiently clear
  person referent. Ambiguous pronouns don't trigger an identity guess.

### Activate new ABOUT-person mode

1. In **Supabase SQL Editor**, run **../sql/migrations/person_mention_schema.sql** once.
   The script installs mm_person_mention_search and its proper-name
   body index. It does not modify existing message text, contact records,
   embeddings, or synchronization checkpoints. The function is executable
   by the service role only.
2. Deploy the current main branch to **Render** and reload MessageMind
   on desktop or phone. This deployment also refreshes the frontend
   cache version so the scope note appears.
3. Test both scopes. For WITH, verify every source belongs to the chosen
   person’s one-to-one chat. For ABOUT, verify each source's message
   **body** actually mentions the person, even if it comes from a third
   party.

**Important:** The two scopes produce *relevant excerpts*, not an
exhaustive all-time semantic summary. Literal name matching can miss
nicknames, pronouns, misspellings, or implicit references and cannot
guarantee that two identical names refer to the same person. If no
eligible evidence is found, MessageMind reports uncertainty rather than
searching a different scope. Unsupported or unclear phrasings still
use existing general retrieval; no rule-based parser can recognize
every possible natural-language expression.

Tests: python -m unittest -v test_direct_discussion_router.py
test_person_scope_router.py. The tests use synthetic data and never
call the real OpenAI API or access private conversations.
