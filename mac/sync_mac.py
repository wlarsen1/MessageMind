"""Opt-in, read-only macOS Messages -> MessageMind uploader.

Preview is the default. No message text, contact details or passwords are logged.
Requires Python 3.12+ and imessage-chatdb for attributedBody decoding.
"""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__:
    from .link_preview import link_preview_title
else:
    from link_preview import link_preview_title

APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
STATE = Path.home() / ".messagemind-sync-state.json"
DEFAULT_DB = Path.home() / "Library/Messages/chat.db"


def normalize(address):
    if not address:
        return ""
    value = address.strip().lower()
    if "@" in value:
        return value
    digits = "".join(c for c in value if c.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        return "us:" + digits[-10:]
    if len(digits) == 10:
        return "us:" + digits
    return "+" + digits if digits else ""


def parse_contacts(raw):
    result = {}
    for c in raw:
        name = c.get("name", "").strip()
        if name:
            for address in c.get("addresses", []):
                key = normalize(address)
                if key:
                    if key in result and result[key] != name:
                        result[key] = None
                    elif key not in result:
                        result[key] = name
    return {key: name for key, name in result.items() if name is not None}


def load_contacts():
    if __package__:
        from .contacts_agent import APP, read_live_contacts
    else:
        from contacts_agent import APP, read_live_contacts
    if APP.is_dir():
        return parse_contacts(read_live_contacts())
    helper = Path(__file__).with_name("contacts_helper.swift")
    if not helper.is_file():
        raise RuntimeError("contacts_helper.swift is missing")
    try:
        result = subprocess.run(["swift", str(helper), "--json"], capture_output=True,
                                text=True, timeout=90, check=True)
        return parse_contacts(json.loads(result.stdout))
    except FileNotFoundError as exc:
        raise RuntimeError("Install Swift Command Line Tools using xcode-select --install") from exc
    except (subprocess.CalledProcessError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Could not access macOS Contacts; check Contacts permission for Terminal") from exc


def timestamp(raw):
    if not isinstance(raw, int) or raw <= 0:
        return None
    scale = 1_000_000_000 if raw > 10**15 else (1_000_000 if raw > 10**12 else 1)
    return (APPLE_EPOCH + timedelta(seconds=raw / scale)).isoformat()


def message_text(text, blob):
    if text and text.strip():
        return text.replace("\ufffc", "").strip()
    if not blob:
        return ""
    try:
        from imessage_chatdb import extract_text
    except ImportError as exc:
        raise RuntimeError("Install attributedBody reader: python3 -m pip install imessage-chatdb==0.2.0") from exc
    try:
        return (extract_text(blob) or "").replace("\ufffc", "").strip()
    except (ValueError, UnicodeError, TypeError):
        return ""


def fetch_page(conn, recent, limit, cursor):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(message)")}
    attr = "m.attributedBody" if "attributedBody" in cols else "NULL"
    tapback = "m.associated_message_type" if "associated_message_type" in cols else "NULL"
    payload = "m.payload_data" if "payload_data" in cols else "NULL"
    chat_guid = "c.guid" if any(r[1] == "guid" for r in conn.execute("PRAGMA table_info(chat)")) else "NULL"
    sql = f"""
        SELECT m.ROWID AS apple_id, m.guid, m.date, m.is_from_me, m.text,
               {attr} AS attributed_body, {tapback} AS tapback,
               {payload} AS link_payload, {chat_guid} AS chat_guid,
               h.id AS sender, c.ROWID AS chat_id, c.chat_identifier,
               c.display_name, c.style AS chat_style,
               (SELECT count(*) FROM chat_message_join cmj_count
                WHERE cmj_count.message_id=m.ROWID) AS linked_chat_count
        FROM message m LEFT JOIN handle h ON m.handle_id=h.ROWID
        LEFT JOIN chat c ON c.ROWID=(
            SELECT cmj.chat_id FROM chat_message_join cmj
            WHERE cmj.message_id=m.ROWID ORDER BY cmj.chat_id LIMIT 1)
        """
    if recent:
        return list(reversed(conn.execute(
            sql + " WHERE m.ROWID>0 ORDER BY m.ROWID DESC LIMIT ?", (limit,)
        ).fetchall()))
    return conn.execute(
        sql + " WHERE m.ROWID>? ORDER BY m.ROWID ASC LIMIT ?", (cursor, limit)
    ).fetchall()


def participants_for(conn, chat_id, cache):
    if chat_id is None:
        return []
    if chat_id not in cache:
        cache[chat_id] = sorted(set(row[0] for row in conn.execute("""
            SELECT h.id FROM chat_handle_join chj
            JOIN handle h ON chj.handle_id=h.ROWID
            WHERE chj.chat_id=? ORDER BY h.id
        """, (chat_id,)).fetchall() if row[0]))
    return cache[chat_id]


def classify_chat(chat_style, participants, linked_chat_count=1):
    """Use Mac chat membership, never a human-edited conversation title.

    Only exactly one linked chat with exactly one participant counts as
    direct. Unknown is deliberately excluded by personal-message searches.
    """
    if linked_chat_count != 1:
        return "unknown"
    if chat_style == 43 or len(participants) > 1:
        return "group"
    if len(participants) == 1:
        return "direct"
    return "unknown"


def to_payload(row, contacts, participants):
    if not row["guid"] or not row["date"] or row["tapback"] not in (None, 0):
        return None
    body = message_text(row["text"], row["attributed_body"])
    preview_title = link_preview_title(row["link_payload"]) if "link_payload" in row.keys() else None
    if (not body and not preview_title) or len(body) > 20000:
        return None
    when = timestamp(row["date"])
    if not when:
        return None
    sender = row["sender"]
    contact = contacts.get(normalize(sender)) if sender else None
    is_group = row["chat_style"] == 43 or len(participants) > 1
    if is_group:
        names = [contacts.get(normalize(p)) or p for p in participants]
        label = row["display_name"] or ("Group: " + ", ".join(names[:4])
                 + ("…" if len(names) > 4 else ""))
    else:
        person = participants[0] if participants else row["chat_identifier"]
        label = contacts.get(normalize(person)) or person
        if not contact and person:
            contact = contacts.get(normalize(person))
    item = {"guid": row["guid"], "apple_id": row["apple_id"],
            "timestamp": when, "direction": "Sent" if row["is_from_me"] else "Received",
            "sender": sender, "contact_name": contact, "conversation": label,
            "body": body,
            "chat_kind": classify_chat(row["chat_style"],participants,
                                       row["linked_chat_count"])}
    if "chat_guid" in row.keys() and row["linked_chat_count"] == 1:
        chat_guid = row["chat_guid"]
        if isinstance(chat_guid, str) and chat_guid.strip():
            item["chat_guid"] = chat_guid
    if preview_title:
        item["link_preview_title"] = preview_title
    return item


def send_batch(url, key, batch):
    req = urllib.request.Request(
        url.rstrip("/") + "/api/sync", method="POST",
        data=json.dumps(batch).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Sync-Key": key})
    with urllib.request.urlopen(req, timeout=90) as response:
        result = json.load(response)
    if result.get("upserted") != len(batch):
        raise RuntimeError("Cloud server did not confirm entire batch")


def save_cursor(path, rowid):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".mm-state-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump({"last_id": rowid}, stream)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Preview or explicitly sync Messages")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--recent", action="store_true", help="Newest messages (default; no cursor)")
    modes.add_argument("--incremental", action="store_true", help="Resume after saved cursor")
    modes.add_argument("--all", action="store_true", help="Scan entire history; use with care")
    parser.add_argument("--limit", type=int, default=20, help="Max rows to examine (default 20)")
    parser.add_argument("--batch-size", type=int, default=50, help="Upload 1-100 at a time")
    parser.add_argument("--contacts", action="store_true", help="Legacy macOS Contacts helper")
    parser.add_argument("--contacts-cache", type=Path, default=None, help="Private local contact snapshot")
    parser.add_argument("--contacts-file", type=Path, default=None, help="Local exported vCard file")
    parser.add_argument("--upload", action="store_true", help="Actually upload; otherwise preview only")
    parser.add_argument("--acknowledge-cloud-storage", action="store_true",
                        help="Confirm third-party cloud copy of private conversations")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help=argparse.SUPPRESS)
    parser.add_argument("--state", type=Path, default=STATE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 1000000 or not 1 <= args.batch_size <= 100:
        parser.error("Invalid limits or batch size (must be 1-100)")
    recent = not (args.incremental or args.all)
    if recent and args.limit > 100:
        parser.error("Recent mode supports at most 100 rows")
    if args.upload and not args.acknowledge_cloud_storage:
        parser.error("Add --acknowledge-cloud-storage before uploading private messages")
    url = os.getenv("MESSAGEMIND_CLOUD_URL", "")
    key = os.getenv("MESSAGEMIND_SYNC_KEY", "")
    if args.upload and (not url.startswith("https://") or len(key) < 32):
        parser.error("Configure MESSAGEMIND_CLOUD_URL (https) and MESSAGEMIND_SYNC_KEY first")
    if sum(bool(option) for option in (args.contacts, args.contacts_file, args.contacts_cache))>1:
        parser.error("Choose one contact source")
    if args.contacts_cache:
        if __package__:
            from .contact_cache import read_contacts
        else:
            from contact_cache import read_contacts
        contacts = read_contacts(args.contacts_cache)
    elif args.contacts_file:
        if __package__:
            from .vcf_contacts import load_vcf
        else:
            from vcf_contacts import load_vcf
        contacts = load_vcf(args.contacts_file)
    else:
        contacts = load_contacts() if args.contacts else {}
    state_path = args.state.expanduser()
    last = json.loads(state_path.read_text()).get("last_id", 0) if state_path.exists() else 0
    db = args.db.expanduser()
    if not db.is_file():
        parser.error("Messages database not found. Check the Messages app on this Mac")
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro",
                           uri=True, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    cache = {}
    cursor = 0 if args.all else (last if args.incremental else 0)
    examined = skipped = sent = 0
    try:
        highest = conn.execute("SELECT COALESCE(MAX(ROWID),0) FROM message").fetchone()[0]
        if args.incremental and highest < cursor:
            raise RuntimeError("Database changed and saved cursor is ahead; won't reset automatically")
        print(("UPLOAD" if args.upload else "PREVIEW ONLY")
              + " | " + ("recent" if recent else "incremental")
              + " | contact names " + ("on" if (args.contacts or args.contacts_file or args.contacts_cache) else "off"))
        while args.all or examined < args.limit:
            remaining = args.limit - examined if not args.all else args.batch_size
            count = remaining if recent else min(args.batch_size, remaining)
            rows = fetch_page(conn, recent, count, cursor)
            if not rows:
                break
            batch = []
            for row in rows:
                item = to_payload(row, contacts, participants_for(conn, row["chat_id"], cache))
                if item:
                    batch.append(item)
                else:
                    skipped += 1
            if args.upload and batch:
                send_batch(url, key, batch)
                sent += len(batch)
            examined += len(rows)
            cursor = rows[-1]["apple_id"]
            if args.upload and not recent:
                save_cursor(state_path, cursor)  # Only after successful page upload
            if recent or len(rows) < count:
                break
        print(f"Examined {examined}; eligible: {examined-skipped}; skipped: {skipped}; uploaded: {sent}.")
        if not args.upload:
            print("Preview complete: NO conversations were transmitted.")
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as exc:
        print("Sync failed: " + str(exc), file=sys.stderr)
        sys.exit(1)
