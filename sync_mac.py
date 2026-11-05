"""Mac-only read-only iMessage uploader. Run only after reviewing privacy implications."""
import os, sqlite3, json, urllib.request
from pathlib import Path
from datetime import datetime, timedelta, timezone

DB = Path.home() / "Library" / "Messages" / "chat.db"
STATE = Path.home() / ".messagemind-sync-state.json"
BASE = os.environ["MESSAGEMIND_CLOUD_URL"].rstrip("/")
KEY = os.environ["MESSAGEMIND_SYNC_KEY"]
EPOCH = datetime(2001,1,1,tzinfo=timezone.utc)

def convert(n):
    if n is None: return None
    unit = 1_000_000_000 if n > 10**15 else (1_000_000 if n > 10**12 else 1)
    return (EPOCH+timedelta(seconds=n/unit)).isoformat()

def upload(batch):
    req = urllib.request.Request(BASE+"/api/sync", method="POST",
       data=json.dumps(batch).encode(), headers={"Content-Type":"application/json","X-Sync-Key":KEY})
    with urllib.request.urlopen(req,timeout=90) as r:
        return json.loads(r.read())

def main():
    watermark = json.loads(STATE.read_text()).get("last_id",0) if STATE.exists() else 0
    with sqlite3.connect(DB.as_uri()+"?mode=ro",uri=True) as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.execute("""
          SELECT m.ROWID AS id,m.guid,m.date,m.is_from_me,m.text,h.id AS sender,
             (SELECT c.chat_identifier FROM chat_message_join cmj
              JOIN chat c ON cmj.chat_id=c.ROWID
              WHERE cmj.message_id=m.ROWID LIMIT 1) AS conversation
          FROM message m LEFT JOIN handle h ON h.ROWID=m.handle_id
          WHERE m.ROWID > ? AND m.guid IS NOT NULL AND m.text IS NOT NULL
          ORDER BY m.ROWID
        """,(max(0,watermark-1000),))
        batch = []
        total = 0
        for row in cursor:
            if not row["text"] or not row["text"].strip(): continue
            batch.append({"guid":row["guid"],"apple_id":row["id"],
                "timestamp":convert(row["date"]),"direction":"Sent" if row["is_from_me"] else "Received",
                "sender":row["sender"],"contact_name":None,"conversation":row["conversation"],
                "body":row["text"][:20000]})
            if len(batch) >= 100:
                upload(batch)
                watermark=max(watermark,max(x["apple_id"] for x in batch))
                STATE.write_text(json.dumps({"last_id":watermark}))
                total += len(batch)
                batch=[]
        if batch:
            upload(batch)
            watermark=max(watermark,max(x["apple_id"] for x in batch))
            STATE.write_text(json.dumps({"last_id":watermark}))
            total += len(batch)
        print(f"Uploaded/updated {total} text messages. Re-run when Mac is online to sync again.")

if __name__=="__main__":
    main()
