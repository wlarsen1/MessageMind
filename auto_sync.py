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
        if not CONTACTS.is_file():
            raise RuntimeError("Contacts export missing; no upload attempted")
        env = os.environ.copy()
        env["MESSAGEMIND_SYNC_KEY"] = key.stdout.strip()
        env["MESSAGEMIND_CLOUD_URL"] = "https://messagemind.onrender.com"
        cmd = [sys.executable, str(ROOT / "sync_runner.py"),
               "--max-records", "500", "--batch-size", "50",
               "--contacts-file", str(CONTACTS), "--upload",
               "--acknowledge-cloud-storage"]
        result = subprocess.run(cmd, cwd=ROOT, env=env, check=False)
        if result.returncode:
            raise RuntimeError("Synchronization failed; existing checkpoint retained")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("MessageMind auto-sync error:", e, file=sys.stderr)
        sys.exit(1)
