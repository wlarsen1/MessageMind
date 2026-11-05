"""MessageMind cloud message deletion utility (dry-run by default).

Deletes ONLY public.messages rows, never the source Apple Messages database.
Requires the existing Mac sync key. Run with --delete only after confirmation.
"""
import argparse
import getpass
import json
import os
from pathlib import Path
import urllib.request
import urllib.error

STATE = Path.home() / ".messagemind-sync-state.json"

def call(base, key, method, route, body=None):
    req = urllib.request.Request(
        base.rstrip("/") + route, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"X-Sync-Key": key, "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=90) as result:
        return json.load(result)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--delete", action="store_true", help="Actually delete cloud records")
    p.add_argument("--confirm", default="", help="Must equal DELETE CLOUD MESSAGES")
    args = p.parse_args()

    base = os.getenv("MESSAGEMIND_CLOUD_URL", "https://messagemind.onrender.com")
    if not base.startswith("https://"):
        p.error("Only HTTPS is supported")
    key = os.getenv("MESSAGEMIND_SYNC_KEY") or getpass.getpass("MessageMind sync key: ")
    if len(key) < 32:
        p.error("Sync key missing or too short")

    info = call(base, key, "GET", "/api/cloud-maintenance")
    count = info.get("message_count")
    print("Cloud messages currently stored:", count)
    print("Apple Messages on your Mac will NOT be modified.")
    print("The current sync checkpoint will NOT be modified.")
    print("Previously uploaded messages can reappear if you manually re-upload them.")
    if not args.delete:
        print("DRY RUN ONLY. No messages deleted.")
        return
    if args.confirm != "DELETE CLOUD MESSAGES":
        p.error('Destructive operation requires --confirm "DELETE CLOUD MESSAGES"')
    typed = input('Type DELETE CLOUD MESSAGES to permanently delete all cloud message rows: ').strip()
    if typed != "DELETE CLOUD MESSAGES":
        p.error("Confirmation did not match. Nothing deleted.")
    result = call(base, key, "POST", "/api/cloud-maintenance",
                  {"action": "delete_all_messages", "confirm": typed})
    print("Deletion result:", result.get("status", "unknown"))
    print("Rows remaining:", result.get("remaining", "unknown"))
    print("Note: Supabase backups and logs may retain data per provider retention policy.")

if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print("Cloud request failed: HTTP", e.code)
        raise SystemExit(1)
    except (OSError, ValueError) as e:
        print("Stopped:", e)
        raise SystemExit(1)
