# Mac sync

The Mac scripts read the Messages database. Start from the repository root with a preview.

```bash
python3 -m pip install --user imessage-chatdb==0.2.0
python3 mac/sync_mac.py --recent --limit 20
```

macOS may require Full Disk Access for the terminal running the preview. The preview prints counts. To upload a small batch, set `MESSAGEMIND_CLOUD_URL` and `MESSAGEMIND_SYNC_KEY` locally, then run:

```bash
python3 mac/sync_mac.py --recent --limit 10 --upload --acknowledge-cloud-storage
```

Use [sync_runner.py](../mac/sync_runner.py) for bounded incremental uploads, retries, and checkpoint tracking. Keep `sync_runner.py` and `sync_mac.py` together. An existing scheduled sync uses the paths recorded in its macOS LaunchAgent.

See the [original sync and scheduling instructions](project-history.md#automatic-synchronization-on-macos-opt-in) for Keychain and LaunchAgent setup.

For a new scheduled installation, run `python3 mac/setup_auto_sync.py` and follow its prompts. Existing installations can keep running from their current folder. To switch to a new checkout, reinstall the LaunchAgent from that checkout so its stored paths point to `mac/`.

### Sync conversation context for older messages

Apply the [stable chat context migration](../sql/migrations/stable_chat_context.sql) and deploy the server before switching the Mac sync to this checkout. Keep `link_preview.py` alongside `sync_mac.py`.

For records already uploaded, replay the history in batches using a separate checkpoint and the same Contacts configuration as your normal sync. This leaves the scheduled sync checkpoint available for its next run. A replay upserts messages by their existing message GUID and can import link preview-only records whose titles are available locally.

```bash
python3 mac/sync_mac.py --all --batch-size 50 --state /path/to/replay-checkpoint.json \
  --upload --acknowledge-cloud-storage
```

Add the same `--contacts-file` or `--contacts` option you normally use. Messages linked to multiple local chats are excluded from verified context. Link titles depend on the archive format and the data available on that Mac.

### Background contact names and historical thread IDs

Build the dedicated local Contacts app with `python3 -m mac.contacts_agent` from the repository root (also built by the scheduled-sync installer). Open `~/Library/Application Support/MessageMind/MessageMind Contacts.app` once and allow Contacts access. macOS grants access separately from Terminal. Future scheduled runs read through that app and keep a private, atomic local snapshot. If access fails, sync logs explicitly report use of the previous snapshot, falling back to the old VCF only when no snapshot exists.

After installing [thread_context.sql](../sql/migrations/thread_context.sql) and deploying the server, update the Mac scripts together. The five-minute job refreshes changed contact labels and backfills up to 500 historical messages' stable chat IDs per run, newest first. This maintenance runs even when no new texts arrived. Its separate resumable checkpoint advances only after the server acknowledges each batch. Historical backfill uploads message GUIDs, chat GUIDs, classification and optional matched direct-contact names; it never uploads message bodies or the entire contact book. It updates existing synced records and does not import missing texts or preview titles.

`python3 -m mac.thread_metadata --limit 500` previews a pass. Add `--upload --acknowledge-cloud-storage` to apply metadata using the existing sync credential. Allow the scheduled job to finish before running manual maintenance. Completion is recorded in `~/Library/Application Support/MessageMind/thread-metadata.json`; normal incremental message sync uses its own existing checkpoint.

AI thread expansion uses chronological pages within a verified chat GUID, even when messages are hours or days apart. A same-named group chat is a separate thread. If a source lacks a stable chat ID, the tool reports that limitation rather than joining conversations by their display names. Answers still depend on synced evidence and must cite the actual messages supporting a location or agreement.
