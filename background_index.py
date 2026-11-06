"""MessageMind background semantic index: no browser, message text or API key on Mac.
Requires separately enabled/limited Render endpoint. Invoked periodically by launchd.
"""
import fcntl
import getpass
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
ROOT = Path(__file__).resolve().parent
SERVICE = "com.messagemind.background-index"
STATE = HOME / "Library/Application Support/MessageMind"
LOCK = STATE / "index.lock"
PAUSED = STATE / "indexing.paused"
ENDPOINT = "https://messagemind.onrender.com/api/semantic/background-step"
MAX_BATCHES = 10  # 10 x up to 50 messages per scheduled run

def get_key():
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password",
         "-s", SERVICE, "-a", getpass.getuser(), "-w"],
        capture_output=True, text=True, timeout=20
    )
    if result.returncode != 0 or len(result.stdout.strip()) < 40:
        raise RuntimeError("Dedicated background indexing key missing from Keychain")
    return result.stdout.strip()

def process_step(secret):
    req = urllib.request.Request(
        ENDPOINT, data=json.dumps({"acknowledge_cloud_processing": True}).encode(),
        headers={"Content-Type": "application/json",
                 "X-Background-Index-Key": secret}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Never print response bodies, messages or credentials.
        raise RuntimeError(f"Index endpoint returned HTTP {error.code}; check Render logs and limits") from None
    except urllib.error.URLError:
        raise RuntimeError("Could not connect to MessageMind; will retry at the next scheduled run") from None

def main():
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    if PAUSED.exists():
        print("Indexing paused.", flush=True)
        return
    with LOCK.open("a+") as handle:
        os.chmod(LOCK, 0o600)
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another index run is active; skipped.", flush=True)
            return
        secret = get_key()
        done = 0
        for _ in range(MAX_BATCHES):
            if PAUSED.exists():
                print("Paused after a completed request.", flush=True)
                break
            data = process_step(secret)
            count = int(data.get("indexed_now", 0))
            if count < 0 or count > 50:
                raise RuntimeError("Unexpected index count returned")
            done += count
            if data.get("complete") or count == 0:
                print("Indexing stopped: " + str(data.get("reason") or "no new records"), flush=True)
                break
            time.sleep(0.5)
        print("Index run finished; indexed_new=" + str(done), flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Index worker stopped safely: " + str(error), file=sys.stderr)
        sys.exit(1)
