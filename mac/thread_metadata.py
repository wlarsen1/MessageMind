"""Resume metadata-only historical thread backfill independently of message sync."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import urllib.request

if __package__:
    from .sync_mac import normalize, classify_chat
    from .backfill_contact_names import keychain_key
    from .contact_cache import read_contacts
else:
    from sync_mac import normalize, classify_chat
    from backfill_contact_names import keychain_key
    from contact_cache import read_contacts

DB = Path.home() / "Library/Messages/chat.db"
STATE = Path.home() / "Library/Application Support/MessageMind/thread-metadata.json"


def save_state(state, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent == STATE.parent:
        os.chmod(path.parent, 0o700)
    fd, temporary = tempfile.mkstemp(prefix=".thread-metadata-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(state, stream)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def send(url, key, items):
    request = urllib.request.Request(url.rstrip("/") + "/api/sync/thread-metadata",
        method="POST", data=json.dumps(items).encode(),
        headers={"Content-Type":"application/json", "X-Sync-Key":key})
    with urllib.request.urlopen(request, timeout=90) as response:
        result = json.load(response)
    if result.get("accepted") != len(items):
        raise RuntimeError("Thread metadata batch was not acknowledged")


def refresh(limit=500, upload=False, contacts=None, db=DB, state_path=STATE):
    state = json.loads(state_path.read_text()) if state_path.is_file() else {"before_id": 0, "complete": False}
    before = state.get("before_id")
    if type(before) is not int or before < 0 or type(state.get("complete")) is not bool:
        raise ValueError("Invalid thread metadata checkpoint")
    if state["complete"]:
        print("Historical thread metadata backfill is complete.")
        return {"complete": True, "examined": 0}
    connection = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("""
            select m.ROWID as apple_id, m.guid, c.guid as chat_guid, c.style,
                   c.ROWID as chat_id,
                   (select count(*) from chat_message_join j where j.message_id=m.ROWID) as memberships
            from message m left join chat c on c.ROWID=(
                select j.chat_id from chat_message_join j where j.message_id=m.ROWID
                order by j.chat_id limit 1)
            where (?=0 or m.ROWID<?)
            order by m.ROWID desc limit ?
        """, (before, before, limit+1)).fetchall()
        selected = rows[:limit]
        url = os.environ.get("MESSAGEMIND_CLOUD_URL", "https://messagemind.onrender.com")
        key = (os.environ.get("MESSAGEMIND_SYNC_KEY") or keychain_key()) if upload else ""
        if upload and (not url.startswith("https://") or len(key)<32):
            raise RuntimeError("Existing cloud sync credentials unavailable")
        for offset in range(0, len(selected), 100):
            page = selected[offset:offset+100]
            items = []
            for row in page:
                if row["memberships"] != 1 or not row["guid"] or not row["chat_guid"]:
                    continue
                members = [value[0] for value in connection.execute("""
                    select h.id from chat_handle_join j join handle h on h.ROWID=j.handle_id
                    where j.chat_id=? order by h.id
                """, (row["chat_id"],)) if value[0]]
                kind = classify_chat(row["style"], members, row["memberships"])
                item = dict(guid=row["guid"], chat_guid=row["chat_guid"], chat_kind=kind)
                if kind=="direct" and members and contacts:
                    name = contacts.get(normalize(members[0]))
                    if name:
                        item["contact_name"] = name
                items.append(item)
            if upload:
                if items:
                    send(url, key, items)
                save_state({"before_id": page[-1]["apple_id"], "complete": False}, state_path)
        complete = len(rows)<=limit
        if upload and complete:
            save_state({"before_id": selected[-1]["apple_id"] if selected else before,
                        "complete": True}, state_path)
        print(f"Thread metadata: examined {len(selected)}; " +
              ("uploaded; " if upload else "preview only; ") +
              ("complete." if complete else "more queued."))
        return {"complete": complete, "examined": len(selected)}
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--contacts-cache", type=Path)
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--acknowledge-cloud-storage", action="store_true")
    args = parser.parse_args()
    if not 1<=args.limit<=5000:
        parser.error("Limit must be 1–5000")
    if args.upload and not args.acknowledge_cloud_storage:
        parser.error("Upload requires --acknowledge-cloud-storage")
    contacts = read_contacts(args.contacts_cache) if args.contacts_cache else None
    refresh(args.limit, args.upload, contacts)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        raise SystemExit("Thread metadata backfill stopped: " + str(error))
