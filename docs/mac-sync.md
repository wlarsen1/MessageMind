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
