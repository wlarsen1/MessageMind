"""Private, atomic name snapshots shared by the uploader and metadata refresh."""
import json
import os
from pathlib import Path
import tempfile

CACHE = Path.home() / "Library/Application Support/MessageMind/contacts.json"


def read_contacts(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise ValueError("Contact snapshot is empty or invalid")
    if any(not isinstance(key, str) or not 1 <= len(key) <= 320
           or not isinstance(name, str) or not 1 <= len(name) <= 160
           or any(ord(char) < 32 for char in name) for key, name in data.items()):
        raise ValueError("Invalid contact snapshot entry")
    return data


def save_contacts(contacts, path=CACHE):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent == CACHE.parent:
        os.chmod(path.parent, 0o700)
    fd, temporary = tempfile.mkstemp(prefix=".contacts-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(contacts, stream)
        # Validate before replacing a previous usable snapshot.
        read_contacts(temporary)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
