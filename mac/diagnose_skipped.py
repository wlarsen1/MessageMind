"""Read-only skip diagnostics for MessageMind. No uploads or text output."""
import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--limit",type=int,default=50)
    p.add_argument("--state",type=Path,default=Path.home()/".messagemind-sync-state.json")
    p.add_argument("--db",type=Path,default=Path.home()/"Library/Messages/chat.db")
    a=p.parse_args()
    if not 1<=a.limit<=10000: p.error("--limit must be between 1 and 10000")
    cursor=0
    if a.state.exists():
        cursor=int(json.loads(a.state.read_text()).get("last_id",0))
    with sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True) as con:
        con.row_factory=sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        cols={row[1] for row in con.execute("PRAGMA table_info(message)")}
        attr="attributedBody" if "attributedBody" in cols else "NULL"
        tapback="associated_message_type" if "associated_message_type" in cols else "NULL"
        rows=con.execute(f"""SELECT ROWID AS id,guid,date,text,
                     {attr} AS attributed_body,
                     {tapback} AS tapback
                     FROM message WHERE ROWID>? ORDER BY ROWID LIMIT ?""",
                     (cursor,a.limit)).fetchall()
        counts=Counter()
        for r in rows:
            if not r["guid"]: reason="missing_guid"
            elif r["tapback"] not in (None,0): reason="reaction_or_associated"
            elif not r["date"]: reason="missing_timestamp"
            elif r["text"] and r["text"].strip().replace("\ufffc",""): 
                reason="over_20000_chars" if len(r["text"])>20000 else "eligible_plain_text"
            elif r["attributed_body"]:
                try:
                    from imessage_chatdb import extract_text
                    extracted=extract_text(r["attributed_body"]) or ""
                    reason=("eligible_attributed_body" if extracted.strip().replace("\ufffc","") else "unreadable_attributed_body")
                    if len(extracted)>20000:reason="over_20000_chars"
                except Exception:
                    reason="unreadable_attributed_body"
            else: reason="no_readable_text_or_attachment_only"
            counts[reason]+=1
    print("READ-ONLY DIAGNOSTICS | no upload | checkpoint unchanged")
    print(f"Checkpoint: {cursor} | records examined: {len(rows)}")
    for k in sorted(counts): print(f"{k}: {counts[k]}")
    print("Finished. No message content, contact names, or API keys displayed.")

if __name__=="__main__":
    main()
