"""Patch the existing LOCAL MessageMind sync scripts without replacing them.

Copies backups, checks expected source patterns, compiles both outputs,
and restores original files if either check fails. No network calls or upload.
Must sit beside vcf_contacts.py, sync_mac.py, sync_runner.py.
"""
import ast
import shutil
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def patch():
    for name in ("sync_mac.py","sync_runner.py","vcf_contacts.py"):
        if not (ROOT/name).is_file():
            raise RuntimeError(f"Missing {name} in {ROOT}")
    mpath=ROOT/"sync_mac.py"
    rpath=ROOT/"sync_runner.py"
    mac=mpath.read_text()
    runner=rpath.read_text()
    if "--contacts-file" not in mac:
        anchor='    parser.add_argument("--contacts", action="store_true", help="Match saved Contacts names")'
        replacement=anchor+'\n    parser.add_argument("--contacts-file", type=Path, default=None, help="Use exported vCard")'
        if mac.count(anchor)!=1:raise RuntimeError("Unexpected sync_mac.py version; no changes made")
        mac=mac.replace(anchor,replacement)
    if "from vcf_contacts import load_vcf" not in mac:
        anchor="    contacts = load_contacts() if args.contacts else {}"
        replacement='''    if args.contacts and args.contacts_file:
        parser.error("Choose --contacts-file or --contacts, not both")
    if args.contacts_file:
        from vcf_contacts import load_vcf
        contacts = load_vcf(args.contacts_file)
    else:
        contacts = load_contacts() if args.contacts else {}'''
        if mac.count(anchor)!=1:raise RuntimeError("Contact-loading anchor missing; no changes made")
        mac=mac.replace(anchor,replacement)
    if '("--on" if' in mac:
        pass
    # The original runner passed --contacts-file; earlier local workarounds
    # may have replaced it with --contacts or pass.
    old=["cmd += [\"--contacts-file\", str(args.contacts_file.expanduser())]",
         "cmd += [\"--contacts\"]",
         "pass  # Contact helper unavailable; sync messages without it"]
    target=old[0]
    found=[s for s in old if s in runner]
    if len(found)!=1:raise RuntimeError("Unexpected sync_runner.py contacts branch; no changes made")
    runner=runner.replace(found[0],target)
    for source,label in ((mac,"sync_mac.py"),(runner,"sync_runner.py")):
        ast.parse(source,filename=label)
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_m=mpath.with_name("sync_mac.py.before-vcf-"+stamp+".bak")
    backup_r=rpath.with_name("sync_runner.py.before-vcf-"+stamp+".bak")
    shutil.copy2(mpath,backup_m);shutil.copy2(rpath,backup_r)
    try:
        mpath.write_text(mac)
        rpath.write_text(runner)
    except Exception:
        shutil.copy2(backup_m,mpath)
        shutil.copy2(backup_r,rpath)
        raise
    print("Patched sync_mac.py and sync_runner.py; originals backed up.")
    print("VCF matching enabled when --contacts-file is supplied.")
    print("No messages or contacts uploaded; checkpoint unchanged.")

if __name__=="__main__":
    try:patch()
    except (OSError,ValueError,SyntaxError,RuntimeError) as exc:
        raise SystemExit("Patch stopped: "+str(exc))
