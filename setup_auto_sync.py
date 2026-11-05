"""Install, inspect or remove a 5-minute per-user macOS MessageMind sync job.

Run locally. Installation is opt-in and stores sync key in macOS Keychain.
"""
import argparse
import getpass
import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "com.messagemind.auto-sync"
HOME = Path.home()
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
LOGDIR = HOME / "Library/Logs/MessageMind"
ROOT = Path(__file__).resolve().parent
PYTHON = Path(sys.executable).resolve()

def launchctl(*arguments):
    return subprocess.run(["/bin/launchctl", *arguments], capture_output=True, text=True)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "status", "remove"))
    args = parser.parse_args()
    target = f"gui/{os.getuid()}"
    if args.action == "status":
        print("Installed:", PLIST.is_file())
        result = launchctl("print", target + "/" + LABEL)
        print("Loaded:", result.returncode == 0)
        print("Logs:", LOGDIR)
        return
    if args.action == "remove":
        launchctl("bootout", target, str(PLIST))
        PLIST.unlink(missing_ok=True)
        print("Automatic synchronization disabled; Keychain password retained.")
        print("To remove credential too: security delete-generic-password -s", LABEL, "-a", getpass.getuser())
        return

    for file in ("auto_sync.py", "sync_runner.py", "sync_mac.py"):
        if not (ROOT / file).is_file():
            parser.error(f"Missing {file}; put the three scripts together in MessageMind-main")
    if not (HOME / "Documents/MessageMind-contacts.vcf").is_file():
        parser.error("Contacts export missing in ~/Documents/MessageMind-contacts.vcf")
    print("This will upload new iMessages to Supabase every 5 minutes while Mac is awake.")
    print("Messages are not end-to-end encrypted in cloud; edits/deletions are not mirrored.")
    if input("Type ENABLE AUTOMATIC SYNC to consent: ").strip() != "ENABLE AUTOMATIC SYNC":
        print("Cancelled; nothing installed.")
        return
    key = getpass.getpass("Paste MESSAGEMIND_SYNC_KEY (hidden): ").strip()
    if len(key) < 32:
        parser.error("Invalid sync key length")
    result = subprocess.run(
        ["/usr/bin/security", "add-generic-password", "-U",
         "-s", LABEL, "-a", getpass.getuser(), "-w", key],
        capture_output=True, text=True)
    del key
    if result.returncode:
        raise RuntimeError("Could not save key in Keychain. " + result.stderr.strip())
    LOGDIR.mkdir(parents=True, exist_ok=True)
    os.chmod(LOGDIR, 0o700)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    spec = {
        "Label": LABEL,
        "ProgramArguments": [str(PYTHON), str(ROOT / "auto_sync.py")],
        "StartInterval": 300,
        "RunAtLoad": True,
        "StandardOutPath": str(LOGDIR / "sync.log"),
        "StandardErrorPath": str(LOGDIR / "errors.log"),
        "WorkingDirectory": str(ROOT),
        "ProcessType": "Background"
    }
    PLIST.write_bytes(plistlib.dumps(spec))
    os.chmod(PLIST, 0o600)
    launchctl("bootout", target, str(PLIST))
    result = launchctl("bootstrap", target, str(PLIST))
    if result.returncode:
        raise RuntimeError("launchd could not load job: " + result.stderr.strip())
    print("Automatic sync installed. Runs every 5 minutes when logged in and Mac is awake.")
    print("Check: python3 setup_auto_sync.py status")
    print("Logs:", LOGDIR)
    print("Pause: python3 setup_auto_sync.py remove")

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as e:
        print("Error:", e, file=sys.stderr)
        sys.exit(1)
