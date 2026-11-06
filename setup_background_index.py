"""Manage opted-in MessageMind background indexing on macOS.
prepare: create a dedicated key in Keychain and COPY it (not print it) for Render.
install: enable a 5-minute launchd agent after explicit local consent.
pause / resume / status / remove: manage job without destroying indexed data.
"""
import getpass
import os
import plistlib
import secrets
import subprocess
import sys
from pathlib import Path

LABEL = "com.messagemind.background-index"
HOME = Path.home()
ROOT = Path(__file__).resolve().parent
STATE = HOME / "Library/Application Support/MessageMind"
PAUSED = STATE / "indexing.paused"
PLIST = HOME / "Library/LaunchAgents" / (LABEL + ".plist")
LOGDIR = HOME / "Library/Logs/MessageMind"

def run(cmd, **kwargs):
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)

def launchctl(*args):
    return run(["/bin/launchctl", *args])

def key_lookup():
    return run(["/usr/bin/security", "find-generic-password",
                "-s", LABEL, "-a", getpass.getuser(), "-w"])

def ensure_mac():
    if sys.platform != "darwin":
        raise RuntimeError("This installer is for macOS only.")

def prepare():
    if key_lookup().returncode == 0:
        print("Existing indexing key found in Keychain; copying it to clipboard.")
        key = key_lookup().stdout.strip()
    else:
        key = secrets.token_urlsafe(48)
        result = run(["/usr/bin/security", "add-generic-password", "-U",
                      "-s", LABEL, "-a", getpass.getuser(), "-w", key])
        if result.returncode:
            raise RuntimeError("Could not store the indexing key in Keychain.")
    if len(key) < 40:
        raise RuntimeError("Invalid stored indexing key")
    clipboard = subprocess.run(["/usr/bin/pbcopy"], input=key, text=True,
                               capture_output=True)
    if clipboard.returncode:
        raise RuntimeError("Could not copy the key to clipboard")
    print("Dedicated indexing key copied to clipboard; never paste it into chat or GitHub.")
    print("In Render > MessageMind > Environment add:")
    print("  MESSAGEMIND_BACKGROUND_INDEX_KEY = paste clipboard")
    print("  MESSAGEMIND_BACKGROUND_INDEX_ENABLED = true")
    print("  MESSAGEMIND_SEMANTIC_MAX_INDEXED = 2060  (for up to 1,000 more from 1,060)")
    print("Save, rebuild and deploy. THEN run: python3 setup_background_index.py install")

def install():
    if not (ROOT / "background_index.py").is_file():
        raise RuntimeError("Download background_index.py into this same folder first")
    if key_lookup().returncode != 0:
        raise RuntimeError("No dedicated indexing key. Run prepare first")
    print("Runs independently of the browser while Mac is awake/logged in.")
    print("Each scheduled run can send up to 500 NEW private message texts to OpenAI.")
    print("It stops when the hard Render index cap is reached. Cloud processing is not E2E encrypted.")
    if input("Type ENABLE BACKGROUND INDEXING to proceed: ").strip() != "ENABLE BACKGROUND INDEXING":
        print("Cancelled. No schedule installed.")
        return
    PAUSED.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(PAUSED.parent, 0o700)
    LOGDIR.mkdir(parents=True, exist_ok=True)
    os.chmod(LOGDIR, 0o700)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PAUSED.unlink(missing_ok=True)
    agent = {
        "Label": LABEL,
        "ProgramArguments": [str(Path(sys.executable).resolve()), str(ROOT / "background_index.py")],
        "StartInterval": 60,
        "RunAtLoad": True,
        "StandardOutPath": str(LOGDIR / "index.log"),
        "StandardErrorPath": str(LOGDIR / "index-errors.log"),
        "WorkingDirectory": str(ROOT),
        "ProcessType": "Background"
    }
    PLIST.write_bytes(plistlib.dumps(agent))
    os.chmod(PLIST, 0o600)
    domain = "gui/" + str(os.getuid())
    launchctl("bootout", domain, str(PLIST))
    result = launchctl("bootstrap", domain, str(PLIST))
    if result.returncode:
        raise RuntimeError("Could not register indexing agent; inspect launchctl and file path.")
    print("Background indexing installed. Checks every 60 seconds while awake; max 500 texts per run.")
    print("Check: python3 setup_background_index.py status")
    print("Pause any time: python3 setup_background_index.py pause")

def pause():
    STATE.mkdir(parents=True, exist_ok=True)
    PAUSED.touch(exist_ok=True)
    os.chmod(PAUSED, 0o600)
    print("Pause requested. Any in-flight indexing request may finish first.")

def resume():
    if not PLIST.exists():
        raise RuntimeError("Not installed; run install first")
    PAUSED.unlink(missing_ok=True)
    result = launchctl("kickstart", "-k", "gui/" + str(os.getuid()) + "/" + LABEL)
    if result.returncode:
        raise RuntimeError("Could not start the agent; check status and macOS login.")
    print("Background indexing resumed.")

def status():
    result = launchctl("print", "gui/" + str(os.getuid()) + "/" + LABEL)
    print("Installed:", PLIST.exists())
    print("Loaded:", result.returncode == 0)
    print("Paused:", PAUSED.exists())
    print("Dedicated Keychain key present:", key_lookup().returncode == 0)
    print("Progress is visible in MessageMind > Check indexing status.")
    print("Logs:", LOGDIR / "index.log")
    print("Errors:", LOGDIR / "index-errors.log")

def remove():
    pause()
    launchctl("bootout", "gui/" + str(os.getuid()), str(PLIST))
    PLIST.unlink(missing_ok=True)
    print("Background indexing removed; existing vectors and Keychain key remain.")
    print("To revoke remote access remove MESSAGEMIND_BACKGROUND_INDEX_KEY")
    print("and set MESSAGEMIND_BACKGROUND_INDEX_ENABLED=false in Render.")

def main():
    ensure_mac()
    actions = {"prepare": prepare, "install": install, "pause": pause,
               "resume": resume, "status": status, "remove": remove}
    if len(sys.argv) != 2 or sys.argv[1] not in actions:
        print("Usage: python3 setup_background_index.py " + "|".join(actions))
        sys.exit(2)
    actions[sys.argv[1]]()

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        print("Setup error:", error, file=sys.stderr)
        sys.exit(1)
