"""Read the title from locally archived Apple link metadata."""
import plistlib


def link_preview_title(payload):
    if not isinstance(payload, bytes) or not 0 < len(payload) <= 2_000_000:
        return None
    try:
        archive = plistlib.loads(payload, fmt=plistlib.FMT_BINARY)
        objects = archive["$objects"]
        for obj in objects:
            if not isinstance(obj, dict) or "$class" not in obj:
                continue
            kind = objects[obj["$class"].data].get("$classname")
            if kind not in {"LPLinkMetadata", "LPLinkMetadataInternal"}:
                continue
            title = obj.get("title")
            if isinstance(title, plistlib.UID):
                title = objects[title.data]
            if isinstance(title, str):
                return " ".join(title.split())[:500] or None
    except (AttributeError, IndexError, KeyError, TypeError, ValueError,
            OverflowError, RecursionError, plistlib.InvalidFileException):
        pass
    return None
