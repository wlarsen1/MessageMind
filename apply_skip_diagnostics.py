"""Apply safe, repeatable skipped-message diagnostics to local sync_mac.py.
Run from MessageMind-main. Preserves the locally installed --contacts-file upgrade.
"""
from pathlib import Path
import ast
import shutil

path = Path(__file__).with_name("sync_mac.py")
source = path.read_text()
if "# MM_SKIP_DIAGNOSTICS_V1" in source:
    print("Diagnostics already installed. No changes made.")
    raise SystemExit(0)

def replace_once(old, new):
    global source
    found = source.count(old)
    if found != 1:
        raise SystemExit(f"Update stopped safely: expected one matching section; found {found}. No files changed.")
    source = source.replace(old, new, 1)

replace_once('import argparse\n', 'import argparse\nfrom collections import Counter\n')
replace_once('def to_payload(row, contacts, participants):',
'''# MM_SKIP_DIAGNOSTICS_V1
def skip_reason(row):
    """Categorize without printing or storing private message contents."""
    if not row["guid"]:
        return "missing_guid"
    if row["tapback"] not in (None, 0):
        return "reaction_or_associated_message"
    if not row["date"]:
        return "missing_timestamp"
    try:
        body = message_text(row["text"], row["attributed_body"])
    except (RuntimeError, ValueError, TypeError):
        return "unsupported_text_encoding"
    if not body:
        if not row["text"] and not row["attributed_body"]:
            return "no_text_or_attachment_only"
        return "empty_or_unreadable_body"
    if len(body) > 20000:
        return "message_over_length_limit"
    if not timestamp(row["date"]):
        return "invalid_timestamp"
    return None


def to_payload(row, contacts, participants):''')
replace_once('    examined = skipped = sent = 0\n',
'''    examined = skipped = sent = 0
    skip_counts = Counter()
''')
replace_once('                else:\n                    skipped += 1\n',
'''                else:
                    skipped += 1
                    skip_counts[skip_reason(row) or "other"] += 1
''')
replace_once('        print(f"Examined {examined}; eligible: {examined-skipped}; skipped: {skipped}; uploaded: {sent}.")',
'''        print(f"Examined {examined}; eligible: {examined-skipped}; skipped: {skipped}; uploaded: {sent}.")
        if skip_counts:
            print("Skipped-message reasons (counts only):")
            for reason, count in sorted(skip_counts.items()):
                print(f"  {reason}: {count}")
''')
# --all previously ignored --limit: make it obey limit, with no accidental endless scans.
replace_once('        while args.all or examined < args.limit:',
             '        while examined < args.limit:')
replace_once('            remaining = args.limit - examined if not args.all else args.batch_size',
             '            remaining = args.limit - examined')
# Validate the complete output before touching disk.
ast.parse(source)
backup = path.with_name("sync_mac.pre-diagnostics.py")
if not backup.exists():
    shutil.copy2(path, backup)
path.write_text(source)
print("Installed skipped-message diagnostics. Original script backed up.")
print("Next: python3 sync_mac.py --incremental --limit 50 --contacts-file ~/Documents/MessageMind-contacts.vcf")
print("Preview only: no upload, no cursor changes.")
