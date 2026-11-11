# Mac sync

The Mac scripts read the Messages database. Start from the repository root with a preview.

```bash
python3 -m pip install --user imessage-chatdb==0.2.0
python3 sync_mac.py --recent --limit 20
```

macOS may require Full Disk Access for the terminal running the preview. The preview prints counts. To upload a small batch, set `MESSAGEMIND_CLOUD_URL` and `MESSAGEMIND_SYNC_KEY` locally, then run:

```bash
python3 sync_mac.py --recent --limit 10 --upload --acknowledge-cloud-storage
```

Use [sync_runner.py](../sync_runner.py) for bounded incremental uploads, retries, and checkpoint tracking. Keep `sync_runner.py` and `sync_mac.py` together. An existing scheduled sync uses the paths recorded in its macOS LaunchAgent.

See the [original sync and scheduling instructions](project-history.md#automatic-synchronization-on-macos-opt-in) for Keychain and LaunchAgent setup.
