"""Local-only vCard address-to-name matching; never uploads the contact book."""
import quopri
import re
from pathlib import Path

def normalize_address(value):
    if not value: return ""
    value=value.strip()
    if value.lower().startswith("mailto:"):value=value[7:]
    if value.lower().startswith("tel:"):value=value[4:]
    value=value.strip()
    if "@" in value:return "email:"+value.casefold()
    digits=re.sub(r"\D","",value)
    if len(digits)==11 and digits.startswith("1"):digits=digits[1:]
    if len(digits)==10:return "us:"+digits
    if 7<=len(digits)<=15:return "phone:"+digits
    return ""

def _unescape(value):
    return re.sub(r"\\([nN,;\\])",lambda m:"\n" if m.group(1).lower()=="n" else m.group(1),value)

def load_vcf(path):
    """Conservative matching: conflicting names for an address are excluded."""
    path=Path(path).expanduser()
    if not path.is_file():raise FileNotFoundError("Contacts vCard export is missing")
    raw=path.read_text(encoding="utf-8-sig",errors="replace")
    # vCard folded lines begin with whitespace.
    lines=[]
    for line in raw.splitlines():
        if line.startswith((" ","\t")) and lines:
            lines[-1]+=line[1:]
        else:
            lines.append(line)
    contacts={}
    names={}
    card=[]
    def consume(card):
        name=""
        addresses=[]
        for line in card:
            if ":" not in line:continue
            meta,value=line.split(":",1)
            field=meta.split(";",1)[0].split(".")[-1].upper()
            if "ENCODING=QUOTED-PRINTABLE" in meta.upper():
                value=quopri.decodestring(value).decode("utf-8","replace")
            if field=="FN":name=_unescape(value).strip()
            elif field in ("TEL","EMAIL"):addresses.append(_unescape(value).strip())
        if not name or len(name)>160:return
        for address in addresses:
            key=normalize_address(address)
            if not key:continue
            if key in contacts and contacts[key]!=name:
                contacts[key]=None  # fail closed on shared/ambiguous addresses
            elif key not in contacts:
                contacts[key]=name
    for line in lines:
        if line.strip().upper()=="BEGIN:VCARD":card=[]
        elif line.strip().upper()=="END:VCARD":
            consume(card);card=[]
        else:card.append(line)
    return {k:v for k,v in contacts.items() if v is not None}
