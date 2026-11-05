"""Read-only MessageMind history progress and approximate storage report.

Reads only counts and byte sizes; never accesses or prints message contents.
Does not upload or change the sync checkpoint.
"""
import argparse
import json
import sqlite3
from pathlib import Path

def size_text(num):
    n = float(num)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:,.1f} {unit}"
        n /= 1024

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path.home() / "Library/Messages/chat.db")
    parser.add_argument("--state", type=Path, default=Path.home() / ".messagemind-sync-state.json")
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()
    if args.batch_size <= 0:
        parser.error("batch-size must be positive")
    db = args.db.expanduser()
    if not db.is_file():
        parser.error("Messages database not found")
    state = args.state.expanduser()
    cursor = 0
    if state.exists():
        parsed = json.loads(state.read_text())
        cursor = int(parsed.get("last_id", 0))
        if cursor < 0:
            parser.error("Invalid checkpoint")
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as con:
        con.execute("PRAGMA query_only=ON")
        cols = {r[1] for r in con.execute("PRAGMA table_info(message)")}
        text_size = "COALESCE(LENGTH(CAST(text AS BLOB)),0)" if "text" in cols else "0"
        attr_size = "COALESCE(LENGTH(attributedBody),0)" if "attributedBody" in cols else "0"
        all_count, already, remaining, text_bytes, attr_bytes, sample_count, sample_bytes = con.execute(
            f"""SELECT COUNT(*),
                SUM(CASE WHEN ROWID<=? THEN 1 ELSE 0 END),
                SUM(CASE WHEN ROWID>? THEN 1 ELSE 0 END),
                SUM({text_size}), SUM({attr_size}),
                SUM(CASE WHEN ROWID>? THEN 1 ELSE 0 END),
                SUM(CASE WHEN ROWID>? THEN {text_size}+{attr_size} ELSE 0 END)
                FROM message""", (cursor, cursor, cursor, cursor)).fetchone()
        all_count = all_count or 0
        already = already or 0
        remaining = remaining or 0
        raw_bytes = (text_bytes or 0) + (attr_bytes or 0)
        pct = 100 * already / all_count if all_count else 100
        print("MessageMind local history report — READ ONLY")
        print(f"Records in Mac database: {all_count:,}")
        print(f"Last uploaded checkpoint ROWID: {cursor:,}")
        print(f"Records at/before checkpoint: {already:,} ({pct:.1f}%)")
        print(f"Records after checkpoint: {remaining:,}")
        print(f"Remaining batches at {args.batch_size} records: {(remaining + args.batch_size - 1) // args.batch_size:,}")
        print(f"Total text + attributedBody bytes in Mac database: {size_text(raw_bytes)}")
        print(f"Unprocessed records raw-body bytes: {size_text(sample_bytes or 0)}")
        print("Storage warning: this is source-data size, NOT Supabase billable storage.")
        print("It includes skipped and undecoded bodies; cloud rows and indexes add overhead.")
        print("Checkpoint progress counts examined records, not the number actually uploaded.")
        print("No messages or contacts were uploaded or modified.")

if __name__ == "__main__":
    main()
