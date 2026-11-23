"""MessageMind sync runner: bounded batches, retry, and live progress.

Does not replace sync_mac.py or modify the macOS Messages database.
Preview-only by default; uploading requires two explicit flags.
"""
import argparse
import json
import os
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = Path.home() / "Library/Messages/chat.db"
DEFAULT_STATE = Path.home() / ".messagemind-sync-state.json"

def checkpoint(path):
    if not path.exists():
        return 0
    data = json.loads(path.read_text())
    n = data.get("last_id", 0)
    if not isinstance(n, int) or n < 0:
        raise ValueError("Invalid checkpoint; refusing to run")
    return n

def counts(db, cursor):
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as con:
        con.execute("PRAGMA query_only=ON")
        total, done, remaining = con.execute(
            "SELECT COUNT(*), SUM(CASE WHEN ROWID<=? THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN ROWID>? THEN 1 ELSE 0 END) FROM message",
            (cursor, cursor)).fetchone()
    return total or 0, done or 0, remaining or 0

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--max-records", type=int, default=500, help="Maximum records to examine this run")
    p.add_argument("--batch-size", type=int, default=50, help="Records per sync invocation, 1-100")
    p.add_argument("--contacts-cache", type=Path, default=None)
    p.add_argument("--contacts-file", type=Path, default=None)
    p.add_argument("--contacts-live", action="store_true", help="Read live Mac Contacts (no exported VCF)")
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--state", type=Path, default=DEFAULT_STATE)
    p.add_argument("--upload", action="store_true")
    p.add_argument("--acknowledge-cloud-storage", action="store_true")
    p.add_argument("--max-retries", type=int, default=3)
    args = p.parse_args()
    if not 1 <= args.max_records <= 100000 or not 1 <= args.batch_size <= 100:
        p.error("max-records must be 1-100000; batch-size must be 1-100")
    if not 0 <= args.max_retries <= 5:
        p.error("max-retries must be 0-5")
    if args.upload and not args.acknowledge_cloud_storage:
        p.error("Uploading requires --acknowledge-cloud-storage")
    if args.upload and (not os.getenv("MESSAGEMIND_CLOUD_URL", "").startswith("https://")
                       or len(os.getenv("MESSAGEMIND_SYNC_KEY", "")) < 32):
        p.error("Set MESSAGEMIND_CLOUD_URL and MESSAGEMIND_SYNC_KEY")
    if not args.db.is_file():
        p.error("Messages database was not found")
    if sum(bool(option) for option in (args.contacts_live, args.contacts_file, args.contacts_cache))>1:
        p.error("Choose one contact source")
    if args.contacts_file and not args.contacts_file.expanduser().is_file():
        p.error("Contacts export file not found")
    if not (ROOT / "sync_mac.py").is_file():
        p.error("Run from your MessageMind folder alongside sync_mac.py")

    starting = checkpoint(args.state.expanduser())
    total, done, remaining = counts(args.db.expanduser(), starting)
    target = min(args.max_records, remaining)
    mode = "UPLOAD" if args.upload else "PREVIEW — NO UPLOAD"
    print(f"MessageMind batch runner | {mode}", flush=True)
    print(f"Checkpoint {starting:,} | history {done:,}/{total:,} ({(done/total*100 if total else 100):.1f}%)", flush=True)
    print(f"This run: up to {target:,} records, in {args.batch_size}-record batches", flush=True)
    if target == 0:
        return
    processed = 0
    completed_batches = 0
    while processed < target:
        limit = min(args.batch_size, target - processed)
        before = checkpoint(args.state.expanduser())
        cmd = [sys.executable, str(ROOT / "sync_mac.py"), "--incremental",
               "--limit", str(limit), "--batch-size", str(limit),
               "--db", str(args.db.expanduser().absolute()),
               "--state", str(args.state.expanduser().absolute())]
        if args.contacts_cache:
            cmd += ["--contacts-cache", str(args.contacts_cache.expanduser().absolute())]
        elif args.contacts_live:
            cmd += ["--contacts"]
        elif args.contacts_file:
            cmd += ["--contacts-file", str(args.contacts_file.expanduser())]
        if args.upload:
            cmd += ["--upload", "--acknowledge-cloud-storage"]
        # A preview does NOT advance the checkpoint: only run one preview batch,
        # avoiding misleading repeated results that appear to be full coverage.
        if not args.upload and completed_batches:
            break
        for attempt in range(args.max_retries + 1):
            output = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            if output.returncode == 0:
                break
            if attempt == args.max_retries:
                print(f"Batch failed after {attempt+1} attempt(s). Checkpoint preserved.", file=sys.stderr)
                print((output.stderr or output.stdout)[-1200:], file=sys.stderr)
                raise SystemExit(1)
            delay = min(30, 2 ** attempt + random.uniform(0, 0.5))
            print(f"Batch failed; retrying attempt {attempt+2}/{args.max_retries+1} after {delay:.1f}s", flush=True)
            time.sleep(delay)
        if not args.upload:
            print(output.stdout.strip(), flush=True)
            print("Preview checks one batch only; no checkpoint changes, no uploads.", flush=True)
            return
        after = checkpoint(args.state.expanduser())
        if after <= before:
            raise RuntimeError("Sync returned success but checkpoint did not advance; stopped")
        new_total, new_done, new_remaining = counts(args.db.expanduser(), after)
        advanced = new_done - done
        if advanced <= 0:
            raise RuntimeError("No new records at checkpoint; stopped")
        done = new_done
        processed += advanced
        completed_batches += 1
        print(f"Batch {completed_batches}: examined ~{advanced} | checkpoint {after} | "
              f"history {new_done:,}/{new_total:,} ({new_done/new_total*100:.1f}%) | "
              f"remaining {new_remaining:,}", flush=True)
        if new_remaining == 0:
            break
    print(f"Completed {processed:,} records in {completed_batches} batch(es).", flush=True)

if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        print("Stopped: " + str(exc), file=sys.stderr)
        sys.exit(1)
