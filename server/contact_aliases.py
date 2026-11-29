"""Owner-confirmed alias configuration, bound only to verified directory entries.

Targets are exact saved names, never fuzzy matches or alias chains. Rebinding on
all requests makes stale names fail closed and duplicate targets require selection.
"""
import json
import os

ENVIRONMENT_KEY = 'MM_CONTACT_ALIASES_JSON'


class InvalidContactAliases(ValueError):
    pass


def configured_aliases(normalize):
    raw = os.getenv(ENVIRONMENT_KEY, '{}')
    if len(raw) > 16000:
        raise InvalidContactAliases('Contact alias configuration is too large')

    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate alias')
            result[key] = value
        return result

    try:
        value = json.loads(raw, object_pairs_hook=unique_pairs)
        if not isinstance(value, dict) or len(value) > 100:
            raise ValueError('Invalid aliases')
        aliases = {}
        for alias, target in value.items():
            if not all(isinstance(name, str) and 1 <= len(name.strip()) <= 100
                       for name in (alias, target)):
                raise ValueError('Invalid alias entry')
            alias, target = normalize(alias), normalize(target)
            if not alias or not target or alias in aliases:
                raise ValueError('Duplicate or empty normalized alias')
            aliases[alias] = target
        return aliases
    except (ValueError, TypeError):
        # Never put configuration values or contact names in error messages.
        raise InvalidContactAliases('Invalid confirmed contact alias configuration') from None


def bind_aliases(contacts, normalize):
    aliases = configured_aliases(normalize)
    by_saved_name = {}
    for contact in contacts:
        for name in contact['names']:
            by_saved_name.setdefault(normalize(name), set()).add(contact['key'])
    by_key = {contact['key']: set() for contact in contacts}
    for alias, target in aliases.items():
        for key in by_saved_name.get(target, ()):
            by_key[key].add(alias)
    return [{**contact, 'confirmed_aliases': by_key[contact['key']]} for contact in contacts]
