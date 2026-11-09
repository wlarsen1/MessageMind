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
        helper=ROOT/"contacts_helper.swift"
        # Check background TCC access without printing any private contact
        # information. If macOS denies background access, keep message sync
        # working with the last exported VCF rather than stalling it.
        live=False
        if helper.is_file():
            try:
                probe=subprocess.run(["/usr/bin/swift",str(helper),"--check"],
                    cwd=ROOT,capture_output=True,text=True,timeout=45)
                live=probe.returncode==0
            except (OSError,subprocess.TimeoutExpired):
                live=False
        if not live and not CONTACTS.is_file():
            raise RuntimeError("Contacts permission unavailable and no VCF fallback; configure Contacts access")

        env = os.environ.copy()
        env["MESSAGEMIND_SYNC_KEY"] = key.stdout.strip()
        env["MESSAGEMIND_CLOUD_URL"] = "https://messagemind.onrender.com"
        cmd = [sys.executable, str(ROOT / "sync_runner.py"),
               "--max-records", "500", "--batch-size", "50"]
        mode=["--contacts-live"] if live else ["--contacts-file",str(CONTACTS)]
        flags=["--upload","--acknowledge-cloud-storage"]
        result=subprocess.run(cmd+mode+flags,cwd=ROOT,env=env,check=False)
        if result.returncode and live and CONTACTS.is_file():
            # The launch agent may have different Contacts permissions than
            # Terminal. Fall back to VCF for delivery, not for name refreshing.
            print("Live Contacts access failed during sync; retrying with previous VCF snapshot.",file=sys.stderr)
            live=False
            result=subprocess.run(cmd+["--contacts-file",str(CONTACTS)]+flags,
                                  cwd=ROOT,env=env,check=False)
        if result.returncode:
            raise RuntimeError("Synchronization failed; existing checkpoint retained")
        if live:
            # This sends only GUID + matched name; never contact-book JSON
            # or message bodies. Errors won't stop the next message sync.
            refresh=subprocess.run([sys.executable,str(ROOT/"live_contact_refresh.py"),
                                    "--limit","500","--upload",
                                    "--acknowledge-cloud-storage"],
                                    cwd=ROOT,env=env,capture_output=True,text=True,timeout=240)
            if refresh.returncode:
                print("Live Contacts metadata refresh deferred; see manual --preview checks.",file=sys.stderr)
            elif refresh.stdout.strip():
                print(refresh.stdout.strip(),flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("MessageMind auto-sync error:", e, file=sys.stderr)
        sys.exit(1)
