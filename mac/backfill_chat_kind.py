"""Restore verified group vs direct iMessage membership for existing MessageMind rows.

Read-only local Mac scan. Preview by default; --upload is explicit. Sends
only {guid, chat_kind} through the authenticated MessageMind API, NEVER
message text, contact names, participants, or message dates.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request

if __package__:
    from .sync_mac import classify_chat, save_cursor
else:
    from sync_mac import classify_chat, save_cursor

DEFAULT_DB=Path.home()/"Library/Messages/chat.db"
STATE=Path.home()/".messagemind-chat-kind-state.json"
URL="https://messagemind.onrender.com"
SERVICE="com.messagemind.auto-sync"


def get_sync_key():
    key=os.environ.get("MESSAGEMIND_SYNC_KEY","")
    if len(key)>=32:
        return key
    result=subprocess.run(
        ["/usr/bin/security","find-generic-password","-s",SERVICE,
         "-a",getpass.getuser(),"-w"],
        capture_output=True,text=True,timeout=20
    )
    key=result.stdout.strip()
    if result.returncode or len(key)<32:
        raise RuntimeError("Mac sync key unavailable; check the existing Keychain sync setup")
    return key


def read_page(conn,cursor,limit):
    """Only fetch the message GUID and Mac chat membership metadata."""
    return conn.execute("""
      SELECT m.ROWID AS apple_id,m.guid,c.style AS chat_style,
             (SELECT COUNT(*) FROM chat_message_join j
              WHERE j.message_id=m.ROWID) AS linked_chats,
             (SELECT COUNT(DISTINCT j.handle_id) FROM chat_handle_join j
              WHERE j.chat_id=c.ROWID) AS participant_count
      FROM message m
      LEFT JOIN chat c ON c.ROWID=(
        SELECT j.chat_id FROM chat_message_join j
        WHERE j.message_id=m.ROWID ORDER BY j.chat_id LIMIT 1
      )
      WHERE m.ROWID>?
      ORDER BY m.ROWID ASC
      LIMIT ?
    """,(cursor,limit)).fetchall()


def send_metadata(url,key,rows):
    body=[{"guid":r["guid"],"chat_kind":r["chat_kind"]} for r in rows]
    req=urllib.request.Request(
        url.rstrip("/")+"/api/sync/chat-kind",method="POST",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type":"application/json","X-Sync-Key":key}
    )
    try:
        with urllib.request.urlopen(req,timeout=45) as response:
            result=json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Metadata endpoint failed (HTTP "+str(exc.code)+
                           "); check Render deployment and chat_kind_schema.sql") from None
    if not isinstance(result,dict) or result.get("accepted")!=len(rows):
        raise RuntimeError("Metadata endpoint did not acknowledge entire batch")
    modified=result.get("updated")
    if type(modified) is not int or not 0<=modified<=len(rows):
        raise RuntimeError("Unexpected metadata update count")
    return modified


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=DEFAULT_DB)
    parser.add_argument("--state",type=Path,default=STATE)
    parser.add_argument("--limit",type=int,default=1000,
                        help="Message records to examine this run (default 1000)")
    parser.add_argument("--batch-size",type=int,default=100)
    parser.add_argument("--upload",action="store_true",
                        help="Send only GUID plus direct/group/unknown flag")
    parser.add_argument("--acknowledge-cloud-storage",action="store_true")
    args=parser.parse_args(argv)
    if not 1<=args.limit<=1000000 or not 1<=args.batch_size<=100:
        parser.error("limit must be 1-1000000 and batch-size 1-100")
    if args.upload and not args.acknowledge_cloud_storage:
        parser.error("Add --acknowledge-cloud-storage before uploading metadata")
    db=args.db.expanduser()
    state=args.state.expanduser()
    if not db.is_file():
        parser.error("Cannot find the Mac Messages database")
    last=0
    if state.exists():
        stored=json.loads(state.read_text())
        last=stored.get("last_id",0)
        if not isinstance(last,int) or last<0:
            raise RuntimeError("Invalid metadata backfill checkpoint")
    key=get_sync_key() if args.upload else None
    counts={"direct":0,"group":0,"unknown":0}
    seen=uploaded=updated=0
    with sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True) as conn:
        conn.row_factory=sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        while seen<args.limit:
            rows=read_page(conn,last,min(args.batch_size,args.limit-seen))
            if not rows:
                break
            batch=[]
            for row in rows:
                kind=classify_chat(
                    row["chat_style"],[None]*row["participant_count"],
                    row["linked_chats"]
                )
                counts[kind]+=1
                if row["guid"] and len(row["guid"])<=250:
                    batch.append({"guid":row["guid"],"chat_kind":kind})
            if args.upload and batch:
                updated+=send_metadata(URL,key,batch)
                uploaded+=len(batch)
            last=rows[-1]["apple_id"]
            seen+=len(rows)
            if args.upload:
                # Save AFTER server acknowledgement. Re-running a failed page
                # is safe because SQL updates are idempotent.
                save_cursor(state,last)
                if seen % 1000 == 0:
                    print("Metadata backfill: "+str(seen)+" scanned this run; "+
                          str(uploaded)+" metadata records submitted.",flush=True)
    print(("UPLOADED METADATA" if args.upload else "PREVIEW (nothing sent)")+
          " | examined="+str(seen)+" | submitted="+str(uploaded)+
          " | modified="+str(updated))
    print("Classifications examined: direct="+str(counts["direct"])+
          ", group="+str(counts["group"])+
          ", unknown="+str(counts["unknown"]))
    if args.upload:
        print("Re-run with the same flags to continue from the saved checkpoint.")
    else:
        print("No message bodies, names or dates were read or transmitted.")


if __name__=="__main__":
    try:
        main()
    except (OSError,ValueError,RuntimeError,sqlite3.Error,
            json.JSONDecodeError,subprocess.TimeoutExpired,
            urllib.error.URLError) as exc:
        print("Metadata backfill stopped safely: "+str(exc),file=sys.stderr)
        sys.exit(1)
