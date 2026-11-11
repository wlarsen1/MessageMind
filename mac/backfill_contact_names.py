"""Backfill existing cloud message contact labels from a LOCAL VCF, metadata only.

Dry-run by default. Upload requires --upload --acknowledge-cloud-storage.
Does not read message bodies, reset/advance message-sync state, or send contacts
book to server. Transfers GUID + matched contact name ONLY.
"""
import argparse
import getpass
import json
import os
import sqlite3
import subprocess
import urllib.request
from pathlib import Path
if __package__:
    from .vcf_contacts import load_vcf, normalize_address
else:
    from vcf_contacts import load_vcf, normalize_address

DB=Path.home()/"Library/Messages/chat.db"
VCF=Path.home()/"Documents/MessageMind-contacts.vcf"
STATE=Path.home()/".messagemind-contact-backfill-state.json"
LABEL="com.messagemind.auto-sync"

def keychain_key():
    result=subprocess.run(["/usr/bin/security","find-generic-password",
        "-s",LABEL,"-a",getpass.getuser(),"-w"],
        capture_output=True,text=True)
    return result.stdout.strip() if result.returncode==0 else ""

def send(url,key,rows):
    req=urllib.request.Request(url.rstrip("/")+"/api/sync/contact-names",
        method="POST",data=json.dumps(rows).encode("utf-8"),
        headers={"Content-Type":"application/json","X-Sync-Key":key})
    with urllib.request.urlopen(req,timeout=90) as response:
        data=json.load(response)
    if data.get("submitted")!=len(rows):
        raise RuntimeError("Cloud did not acknowledge the entire metadata batch")
    return int(data.get("updated",0))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--contacts-file",type=Path,default=VCF)
    p.add_argument("--limit",type=int,default=100)
    p.add_argument("--upload",action="store_true")
    p.add_argument("--acknowledge-cloud-storage",action="store_true")
    a=p.parse_args()
    if not 1<=a.limit<=100000:p.error("Limit must be between 1 and 100000")
    if a.upload and not a.acknowledge_cloud_storage:
        p.error("Upload requires --acknowledge-cloud-storage")
    contacts=load_vcf(a.contacts_file)
    print("Loaded",len(contacts),"unambiguous local contact addresses (names not printed)")
    start=0
    if a.upload and STATE.exists():
        start=int(json.loads(STATE.read_text()).get("last_id",0))
    url=os.environ.get("MESSAGEMIND_CLOUD_URL","https://messagemind.onrender.com")
    key=os.environ.get("MESSAGEMIND_SYNC_KEY","") or (keychain_key() if a.upload else "")
    if a.upload and (not url.startswith("https://") or len(key)<32):
        raise RuntimeError("Missing HTTPS cloud URL or existing sync key in Keychain")
    if not DB.is_file():raise RuntimeError("Mac Messages database not found")
    con=sqlite3.connect(DB.resolve().as_uri()+"?mode=ro",uri=True)
    con.row_factory=sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    scanned=matched=updated=0
    try:
        while scanned<a.limit:
            page=con.execute("""
                select m.rowid as apple_id,m.guid,m.is_from_me,
                       h.id as sender,c.chat_identifier,
                       c.style as chat_style,
                       (select count(distinct ch.handle_id) from chat_message_join j
                        join chat_handle_join ch on ch.chat_id=j.chat_id
                        where j.message_id=m.rowid) as remote_count,
                       (select h2.id from chat_message_join j
                        join chat_handle_join hch on hch.chat_id=j.chat_id
                        join handle h2 on h2.rowid=hch.handle_id
                        where j.message_id=m.rowid
                        order by h2.rowid limit 1) as participant
                from message m
                left join handle h on h.rowid=m.handle_id
                left join chat c on c.rowid=(
                    select j.chat_id from chat_message_join j
                    where j.message_id=m.rowid order by j.chat_id limit 1)
                where m.rowid>?
                order by m.rowid asc limit ?
            """,(start,min(100,a.limit-scanned))).fetchall()
            if not page:break
            batch=[]
            for row in page:
                if row["chat_style"]==43 or row["remote_count"]!=1:
                    # Group or unknown membership: do not infer a recipient.
                    continue
                candidates=[row["sender"],row["participant"],row["chat_identifier"]]
                resolved={contacts.get(normalize_address(x)) for x in candidates if x}
                resolved.discard(None)
                # Do not assign a name to groups with multiple recipients.
                if len(resolved)==1 and row["guid"]:
                    batch.append({"guid":row["guid"],"contact_name":next(iter(resolved))})
            if a.upload and batch:updated+=send(url,key,batch)
            scanned+=len(page)
            matched+=len(batch)
            start=page[-1]["apple_id"]
            if a.upload:
                tmp=STATE.with_suffix(".tmp")
                tmp.write_text(json.dumps({"last_id":start}))
                os.chmod(tmp,0o600)
                os.replace(tmp,STATE)
        print("Scanned:",scanned,"matched:",matched,"updated:",updated if a.upload else "preview only")
        print("Message contents, VCF contents, and message-sync checkpoint untouched.")
    finally:
        con.close()

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
        raise SystemExit("Contact backfill stopped: "+str(exc))
