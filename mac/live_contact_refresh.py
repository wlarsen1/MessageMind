"""Automatically refresh already-synced direct-message labels when Mac Contacts change.

Uses the local Contacts framework (not the exported VCF). It uploads only
message GUIDs and resolved names, never whole contact lists or message bodies.
Only chats with one verified Mac participant are eligible. Changes are
detected by privacy-reduced local fingerprints and resumed if interrupted.

The regular ~/.messagemind-sync-state.json checkpoint is NEVER touched.
"""
import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

if __package__:
    from .sync_mac import load_contacts, normalize
else:
    from sync_mac import load_contacts, normalize
if __package__:
    from .backfill_contact_names import send, keychain_key
else:
    from backfill_contact_names import send, keychain_key

HOME=Path.home()
DB=HOME/"Library/Messages/chat.db"
VCF=HOME/"Documents/MessageMind-contacts.vcf"
STATE=HOME/"Library/Application Support/MessageMind/live-contact-refresh.json"
URL="https://messagemind.onrender.com"

def fingerprint(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()

def snapshot(contacts):
    return {fingerprint(address):fingerprint(name) for address,name in contacts.items()}

def save_state(value):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    os.chmod(STATE.parent,0o700)
    fd,temp=tempfile.mkstemp(prefix=".contact-refresh-",dir=STATE.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            json.dump(value,out)
        os.replace(temp,STATE)
    finally:
        if os.path.exists(temp):os.unlink(temp)

def read_state():
    if not STATE.is_file():
        return None
    state=json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(state,dict):
        raise ValueError("Invalid local contact-refresh state")
    return state

def baseline_from_vcf():
    # The previous export is used ONLY once as a comparison to avoid uploading
    # metadata for tens of thousands of already-named older messages.
    if not VCF.is_file():return {}
    if __package__:
        from .vcf_contacts import load_vcf
    else:
        from vcf_contacts import load_vcf
    old=load_vcf(VCF)
    return snapshot(old)

def matching_direct_chat_ids(conn, address_names):
    """Return chat_id->contact name for unambiguous single-recipient chats."""
    chat_members={}
    for chat_id,style,address in conn.execute("""
        SELECT c.ROWID, c.style, h.id
        FROM chat c
        LEFT JOIN chat_handle_join j ON j.chat_id=c.ROWID
        LEFT JOIN handle h ON h.ROWID=j.handle_id
    """):
        entry=chat_members.setdefault(chat_id,{"style":style,"members":set()})
        if address:entry["members"].add(normalize(address))
    matched={}
    for chat_id,data in chat_members.items():
        members=data["members"]
        if data["style"]==43 or len(members)!=1:continue
        addr=next(iter(members))
        if addr in address_names:
            matched[chat_id]=address_names[addr]
    return matched

def changed_contact_map(current,prior):
    return {address:name for address,name in current.items()
            if prior.get(fingerprint(address)) != fingerprint(name)}

def refresh(max_messages=500, upload=False, contacts=None):
    contacts=load_contacts() if contacts is None else contacts # raises if macOS Contacts permission is missing
    if not contacts:
        raise RuntimeError("Mac Contacts returned no addresses; not modifying stored names")
    current=snapshot(contacts)
    prior=read_state()
    if prior is None:
        prior={"completed":baseline_from_vcf(),"pending":None}
    completed=prior.get("completed")
    if not isinstance(completed,dict):raise ValueError("Invalid contact refresh baseline")
    pending=prior.get("pending")
    stamp=fingerprint(json.dumps(current,sort_keys=True))
    if not isinstance(pending,dict) or pending.get("stamp")!=stamp:
        changed=changed_contact_map(contacts,completed)
        pending={"stamp":stamp,"before_id":0}
    else:
        changed=changed_contact_map(contacts,completed)
    if not changed:
        print("Live contacts checked: no new or renamed addresses.")
        if upload and (pending or prior.get("completed")!=current):
            save_state({"completed":current,"pending":None})
        return {"changes":0,"scanned":0,"submitted":0,"updated":0,"complete":True}
    if not DB.is_file():
        raise RuntimeError("Mac Messages database not found")
    conn=sqlite3.connect(DB.resolve().as_uri()+"?mode=ro",uri=True)
    conn.execute("PRAGMA query_only=ON")
    try:
        chats=matching_direct_chat_ids(conn,changed)
        if not chats:
            if upload:save_state({"completed":current,"pending":None})
            print("Live contacts updated; no matching verified one-to-one chats.")
            return {"changes":len(changed),"scanned":0,"submitted":0,"updated":0,"complete":True}
        # Chunk small local-page queries to avoid an unbounded cloud request.
        # SQLite variable limit is safely below 900 with ≤ 800 eligible chats.
        if len(chats)>800:
            raise ValueError("Too many changed chat memberships in one pass; use a smaller contact scope")
        placeholder=",".join("?" for _ in chats)
        cursor=int(pending.get("before_id",0))
        if cursor<0:raise ValueError("Invalid pending contact cursor")
        query=f"""
          SELECT m.ROWID, m.guid, j.chat_id
          FROM chat_message_join j JOIN message m ON m.ROWID=j.message_id
          WHERE j.chat_id IN ({placeholder}) AND (?=0 OR m.ROWID<?)
            AND (SELECT count(*) FROM chat_message_join x
                 WHERE x.message_id=m.ROWID)=1
          ORDER BY m.ROWID DESC LIMIT ?
        """
        rows=conn.execute(query,(*chats.keys(),cursor,cursor,max_messages+1)).fetchall()
        has_more=len(rows)>max_messages
        chosen=rows[:max_messages]
        count=0
        updated=0
        if upload:
            url=os.environ.get("MESSAGEMIND_CLOUD_URL",URL)
            key=os.environ.get("MESSAGEMIND_SYNC_KEY","") or keychain_key()
            if not url.startswith("https://") or len(key)<32:
                raise RuntimeError("Cloud URL or existing Mac sync key unavailable")
            for i in range(0,len(chosen),100):
                batch=[
                    {"guid":guid,"contact_name":chats[chat_id]}
                    for _,guid,chat_id in chosen[i:i+100]
                    if isinstance(guid,str) and 0<len(guid)<=250
                ]
                if batch:
                    updated+=send(url,key,batch)
                    count+=len(batch)
                # Persist progress ONLY after server acknowledgment. Another
                # retry is idempotent; never skip unacknowledged updates.
                cursor=chosen[min(i+99,len(chosen)-1)][0]
                save_state({"completed":completed,
                            "pending":{"stamp":stamp,"before_id":cursor}})
            if not has_more:
                save_state({"completed":current,"pending":None})
        else:
            count=sum(1 for _,guid,_ in chosen if isinstance(guid,str) and bool(guid))
        print(f"Live contact changes: {len(changed)}; verified messages in this pass: {count}; "
              f"updated: {updated if upload else 'preview only'}; "
              f"{'more queued' if has_more else 'pass complete'}.")
        return {"changes":len(changed),"scanned":len(chosen),"submitted":count,
                "updated":updated,"complete":not has_more}
    finally:
        conn.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--contacts-cache", type=Path)
    p.add_argument("--limit",type=int,default=500,
                   help="Maximum verified messages per run (default 500)")
    p.add_argument("--upload",action="store_true",
                   help="Apply contact metadata to existing cloud messages")
    p.add_argument("--acknowledge-cloud-storage",action="store_true")
    args=p.parse_args()
    if not 1<=args.limit<=5000:p.error("--limit must be 1–5000")
    if args.upload and not args.acknowledge_cloud_storage:
        p.error("Upload requires --acknowledge-cloud-storage")
    contacts = None
    if args.contacts_cache:
        if __package__:
            from .contact_cache import read_contacts
        else:
            from contact_cache import read_contacts
        contacts = read_contacts(args.contacts_cache)
    refresh(args.limit,args.upload,contacts)

if __name__=="__main__":
    try:main()
    except (OSError,ValueError,RuntimeError,sqlite3.Error) as exc:
        raise SystemExit("Live contact refresh stopped: "+str(exc))
