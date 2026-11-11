"""Upgrade the EXISTING Mac's MessageMind scripts without replacing local edits.

Copy contacts_helper.swift, live_contact_refresh.py, and this patcher beside
sync_mac.py, sync_runner.py, auto_sync.py and backfill_contact_names.py.
Creates timestamped backups and checks syntax before changing any script.
Does not access Contacts, Supabase, messages, or the sync checkpoint.
"""
import ast
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def once(text,old,new,what):
    if old not in text:
        if new in text:
            return text  # already patched
        raise RuntimeError("Unexpected local "+what+" version; no changes made")
    if text.count(old)!=1:
        raise RuntimeError("Ambiguous "+what+" source; no changes made")
    return text.replace(old,new)

def upgrade():
    required=("sync_mac.py","sync_runner.py","auto_sync.py",
              "vcf_contacts.py","contacts_helper.swift",
              "live_contact_refresh.py","backfill_contact_names.py")
    for name in required:
        if not (ROOT/name).is_file():
            raise RuntimeError("Missing "+name+" in "+str(ROOT))
    files={n:(ROOT/n).read_text() for n in
           ("sync_mac.py","sync_runner.py","auto_sync.py")}
    mac=files["sync_mac.py"]
    mac=once(mac,
        'subprocess.run(["swift", str(helper)], capture_output=True,',
        'subprocess.run(["swift", str(helper), "--json"], capture_output=True,',
        "sync_mac.py Contacts helper")
    mac=once(mac,
        '                if key:\n                    result.setdefault(key, name)\n    return result',
        '                if key:\n'
        '                    if key in result and result[key] != name:\n'
        '                        result[key] = None\n'
        '                    elif key not in result:\n'
        '                        result[key] = name\n'
        '    return {key: name for key, name in result.items() if name is not None}',
        "sync_mac.py contact identity handling")
    mac=mac.replace('("on" if args.contacts else "off")',
                    '("on" if (args.contacts or args.contacts_file) else "off")')
    files["sync_mac.py"]=mac

    runner=files["sync_runner.py"]
    runner=once(runner,
        '    p.add_argument("--contacts-file", type=Path, default=None)',
        '    p.add_argument("--contacts-file", type=Path, default=None)\n'
        '    p.add_argument("--contacts-live", action="store_true", help="Read live Mac Contacts")',
        "sync_runner.py argument parser")
    runner=once(runner,
        '    if args.contacts_file and not args.contacts_file.expanduser().is_file():',
        '    if args.contacts_live and args.contacts_file:\n'
        '        p.error("Choose --contacts-live OR --contacts-file")\n'
        '    if args.contacts_file and not args.contacts_file.expanduser().is_file():',
        "sync_runner.py argument validation")
    runner=once(runner,
        '        if args.contacts_file:\n'
        '            cmd += ["--contacts-file", str(args.contacts_file.expanduser())]',
        '        if args.contacts_live:\n'
        '            cmd += ["--contacts"]\n'
        '        elif args.contacts_file:\n'
        '            cmd += ["--contacts-file", str(args.contacts_file.expanduser())]',
        "sync_runner.py command flags")
    files["sync_runner.py"]=runner

    auto=files["auto_sync.py"]
    auto=once(auto,
        '        if not CONTACTS.is_file():\n'
        '            raise RuntimeError("Contacts export missing; no upload attempted")',
        '''        helper=ROOT/"contacts_helper.swift"
        live=False
        if helper.is_file():
            try:
                probe=subprocess.run(["/usr/bin/swift",str(helper),"--check"],
                    cwd=ROOT,capture_output=True,text=True,timeout=45)
                live=probe.returncode==0
            except (OSError,subprocess.TimeoutExpired):
                live=False
        if not live and not CONTACTS.is_file():
            raise RuntimeError("Contacts access unavailable and no VCF fallback")
''', "auto_sync.py permission check")
    auto=once(auto,
        '''        cmd = [sys.executable, str(ROOT / "sync_runner.py"),
               "--max-records", "500", "--batch-size", "50",
               "--contacts-file", str(CONTACTS), "--upload",
               "--acknowledge-cloud-storage"]
        result = subprocess.run(cmd, cwd=ROOT, env=env, check=False)
        if result.returncode:
            raise RuntimeError("Synchronization failed; existing checkpoint retained")''',
        '''        cmd=[sys.executable,str(ROOT/"sync_runner.py"),
             "--max-records","500","--batch-size","50"]
        mode=["--contacts-live"] if live else ["--contacts-file",str(CONTACTS)]
        flags=["--upload","--acknowledge-cloud-storage"]
        result=subprocess.run(cmd+mode+flags,cwd=ROOT,env=env,check=False)
        if result.returncode and live and CONTACTS.is_file():
            print("Live Contacts unavailable during sync; using previous VCF export.",file=sys.stderr)
            live=False
            result=subprocess.run(cmd+["--contacts-file",str(CONTACTS)]+flags,
                                  cwd=ROOT,env=env,check=False)
        if result.returncode:
            raise RuntimeError("Synchronization failed; existing checkpoint retained")
        if live:
            refresh=subprocess.run(
                [sys.executable,str(ROOT/"live_contact_refresh.py"),
                 "--limit","500","--upload","--acknowledge-cloud-storage"],
                cwd=ROOT,env=env,capture_output=True,text=True,timeout=240)
            if refresh.returncode:
                print("Live contact-name refresh deferred; inspect Contacts permission.",file=sys.stderr)
            elif refresh.stdout.strip():
                print(refresh.stdout.strip(),flush=True)''',
        "auto_sync.py command invocation")
    files["auto_sync.py"]=auto

    for name,code in files.items():
        ast.parse(code,filename=name)
    stamp=datetime.now().strftime("%Y%m%d-%H%M%S")
    originals={}
    for name in files:
        target=ROOT/name
        backup=ROOT/(name+".before-live-contacts-"+stamp+".bak")
        shutil.copy2(target,backup)
        originals[name]=backup
    updated=[]
    try:
        for name,code in files.items():
            (ROOT/name).write_text(code)
            updated.append(name)
    except Exception:
        for name in updated:
            shutil.copy2(originals[name],ROOT/name)
        raise
    print("Installed live-contact support in 3 existing scripts with backups.")
    print("Your message sync checkpoint was not changed.")
    print("Next: authorize Contacts in Terminal, then preview the live refresh.")

if __name__=="__main__":
    try:
        upgrade()
    except (OSError,RuntimeError,SyntaxError,ValueError) as exc:
        sys.exit("Live Contacts patch stopped: "+str(exc))
