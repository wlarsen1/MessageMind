"""launchd entry point for MessageMind: Keychain secret, exclusive lock, bounded upload."""
import fcntl
import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
SERVICE = "com.messagemind.auto-sync"
CONTACTS = HOME / "Documents/MessageMind-contacts.vcf"
LOCK = HOME / "Library/Application Support/MessageMind/sync.lock"

def main():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(LOCK.parent, 0o700)
    with LOCK.open("a+") as lock:
        os.chmod(LOCK, 0o600)
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A sync is already running; skipped.", flush=True)
            return
        key = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", SERVICE,
             "-a", getpass.getuser(), "-w"],
            capture_output=True, text=True, timeout=20)
        if key.returncode != 0 or len(key.stdout.strip()) < 32:
            raise RuntimeError("Sync key unavailable from macOS Keychain; re-run installer")
        if __package__:
            from .sync_mac import load_contacts
            from .contact_cache import CACHE, read_contacts, save_contacts
            from .vcf_contacts import load_vcf
        else:
            from sync_mac import load_contacts
            from contact_cache import CACHE, read_contacts, save_contacts
            from vcf_contacts import load_vcf
        contacts_live = False
        try:
            contacts = load_contacts()
            save_contacts(contacts)
            contacts_live = True
            print("Contact names refreshed from macOS Contacts.", flush=True)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            if CACHE.is_file():
                contacts = read_contacts(CACHE)
            elif CONTACTS.is_file():
                contacts = load_vcf(CONTACTS)
                save_contacts(contacts)
            else:
                raise RuntimeError("Contacts unavailable and no usable local snapshot")
            print("Contacts access unavailable; using the last local snapshot. "
                  "Open MessageMind Contacts to authorize background updates.", flush=True)

        env = os.environ.copy()
        env["MESSAGEMIND_SYNC_KEY"] = key.stdout.strip()
        env["MESSAGEMIND_CLOUD_URL"] = "https://messagemind.onrender.com"
        flags = ["--upload", "--acknowledge-cloud-storage"]
        cmd = [sys.executable, str(ROOT / "sync_runner.py"),
               "--max-records", "500", "--batch-size", "50",
               "--contacts-cache", str(CACHE)]
        result = subprocess.run(cmd + flags, cwd=ROOT, env=env, check=False)
        if result.returncode:
            raise RuntimeError("Synchronization failed; existing checkpoint retained")
        # Maintenance runs even when no new messages arrived. Each task owns
        # its checkpoint and advances only after the server acknowledges a batch.
        for script in ("live_contact_refresh.py", "thread_metadata.py"):
            # A stale fallback must never overwrite names repaired by a newer
            # authorized Contacts read. Thread IDs can still be backfilled.
            if script == "live_contact_refresh.py" and not contacts_live:
                continue
            contact_flags = ["--contacts-cache", str(CACHE)] if contacts_live else []
            result = subprocess.run(
                [sys.executable, str(ROOT / script), "--limit", "500"] + contact_flags + flags,
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=240,
            )
            if result.returncode:
                print(script + " deferred; inspect its manual preview.", file=sys.stderr)
            elif result.stdout.strip():
                print(result.stdout.strip(), flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("MessageMind auto-sync error:", e, file=sys.stderr)
        sys.exit(1)
