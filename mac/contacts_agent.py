"""Build and call the permission-bearing local Contacts helper app."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
SUPPORT = Path.home() / "Library/Application Support/MessageMind"
APP = SUPPORT / "MessageMind Contacts.app"
IDENTIFIER = "com.messagemind.contacts"


def install(destination=APP):
    source = ROOT / "contacts_helper.swift"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    destination = Path(destination)
    marker = destination / "Contents/Resources/source.sha256"
    if marker.is_file() and marker.read_text() == digest:
        print("Contacts helper is already current.")
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.parent == SUPPORT:
        os.chmod(destination.parent, 0o700)
    with tempfile.TemporaryDirectory(prefix=".contacts-build-", dir=destination.parent) as temporary:
        bundle = Path(temporary) / destination.name
        executable = bundle / "Contents/MacOS/MessageMindContacts"
        executable.parent.mkdir(parents=True)
        (bundle / "Contents/Resources").mkdir()
        info = {
            "CFBundleIdentifier": IDENTIFIER, "CFBundleName": "MessageMind Contacts",
            "CFBundleExecutable": executable.name, "CFBundlePackageType": "APPL",
            "CFBundleVersion": "1", "LSUIElement": True,
            "NSContactsUsageDescription":
                "MessageMind uses contact names, phone numbers and email addresses locally "
                "to label your synced conversations. Only matched message IDs and names are uploaded.",
        }
        (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(["/usr/bin/swiftc", str(source), "-O", "-framework", "Contacts",
                        "-module-cache-path", str(Path(temporary) / "module-cache"),
                        "-o", str(executable)], check=True, timeout=180)
        (bundle / "Contents/Resources/source.sha256").write_text(digest)
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--identifier",
                        IDENTIFIER, str(bundle)], check=True, capture_output=True, timeout=30)
        backup = destination.with_suffix(".previous.app")
        if backup.exists():
            shutil.rmtree(backup)
        if destination.exists():
            destination.rename(backup)
        try:
            bundle.rename(destination)
        except OSError:
            if backup.exists():
                backup.rename(destination)
            raise
    print("Installed Contacts helper:", destination)
    print("Open this app once and approve Contacts access, then run the scheduled sync.")
    return destination


def read_live_contacts(bundle=APP):
    bundle = Path(bundle)
    if not bundle.is_dir():
        raise RuntimeError("Install the MessageMind Contacts helper app first")
    SUPPORT.mkdir(parents=True, exist_ok=True)
    os.chmod(SUPPORT, 0o700)
    with tempfile.TemporaryDirectory(prefix=".contacts-read-", dir=SUPPORT) as temporary:
        output = Path(temporary) / "contacts.json"
        result = subprocess.run(
            ["/usr/bin/open", "-W", "-n", str(bundle), "--args", "--snapshot", str(output)],
            capture_output=True, text=True, timeout=90,
        )
        if result.returncode or not output.is_file():
            raise RuntimeError("Background Contacts access is unavailable. Open MessageMind Contacts to authorize it.")
        data = json.loads(output.read_text(encoding="utf-8"))
        if not isinstance(data, list) or not data:
            raise ValueError("Contacts helper returned no usable records")
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=APP)
    args = parser.parse_args()
    install(args.destination)


if __name__ == "__main__":
    main()
