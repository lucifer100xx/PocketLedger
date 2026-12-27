"""Private normalized receipt images; no public URLs, OCR, or original metadata."""
import base64,binascii,hashlib,io
from PIL import Image, ImageOps, UnidentifiedImageError
import ledger as L
import store as S
MAX_BYTES=1_000_000
MAX_TOTAL=3_000_000
MAX_COUNT=20
def ready(c,u):
    if not isinstance(c,S.SupabaseStore):return True
    rows=c.select("users",[("id","eq",u)],limit=1)
    return bool(rows and "receipt_version" in rows[0])
def require_ready(c,u):
    if not ready(c,u):raise L.Invalid("Receipt storage requires migration 008.")
def entry(c,u,eid):
    require_ready(c,u)
    try:eid=int(eid)
    except (ValueError,TypeError):raise L.Invalid("Invalid entry.")
    r=c.select("entries",[("user_id","eq",u),("id","eq",eid),("deleted","eq",0)],limit=1)
    if not r:raise L.Invalid("Your entry is unavailable.")
    return r[0]
def normalize(raw,mime):
    if mime not in {"image/jpeg","image/png"} or not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:raise L.Invalid("Choose a JPEG or PNG image up to 1 MB.")
    try:
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG"]) as im:
            if im.format!=("JPEG" if mime=="image/jpeg" else "PNG") or getattr(im,"n_frames",1)!=1 or im.width<1 or im.height<1 or im.width*im.height>12_000_000 or max(im.size)>6000:raise L.Invalid("Invalid or oversized image.")
            im.load()
            # Strip EXIF/GPS, comments, embedded profiles and original filenames.
            im=ImageOps.exif_transpose(im);im.thumbnail((1800,1800))
            clean=Image.new("RGB",im.size,"white")
            if "A" in im.getbands():clean.paste(im.convert("RGB"),mask=im.getchannel("A"))
            else:clean.paste(im.convert("RGB"))
            out=io.BytesIO();clean.save(out,format="JPEG",quality=85,optimize=True)
            data=out.getvalue()
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombError) as e:raise L.Invalid("Invalid receipt image.") from None
    if not 0<len(data)<=MAX_BYTES:raise L.Invalid("Normalized image too large. Choose a smaller photo.")
    return {"mime":"image/jpeg","bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),"data":base64.b64encode(data).decode("ascii"),"created":L.now().isoformat()}
def from_web(d):
    raw=d.get("data")
    if not isinstance(raw,str) or len(raw)>1_334_000:raise L.Invalid("Invalid or oversized receipt.")
    try:data=base64.b64decode(raw,validate=True)
    except (binascii.Error,ValueError):raise L.Invalid("Invalid receipt encoding.") from None
    return normalize(data,d.get("mime"))
def rows(c,u,include_data=False):
    require_ready(c,u)
    return c.select("receipts",[("user_id","eq",u)],order=[("entry_id",False)],limit=MAX_COUNT+1,columns=None if include_data else ("entry_id","bytes","sha256","created"))
def has(c,u,eid):
    if not ready(c,u):return False
    return bool(c.select("receipts",[("user_id","eq",u),("entry_id","eq",eid)],limit=1,columns=("entry_id",)))
def ids(c,u):
    return [r["entry_id"] for r in rows(c,u)] if ready(c,u) else []
def fetch(c,u,eid):
    e=entry(c,u,eid)
    r=c.select("receipts",[("user_id","eq",u),("entry_id","eq",e["id"])],limit=1)
    if not r:raise L.Invalid("Your receipt is unavailable.")
    data=base64.b64decode(r[0]["data"],validate=True)
    if len(data)!=r[0]["bytes"] or hashlib.sha256(data).hexdigest()!=r[0]["sha256"]:raise L.Invalid("Receipt unavailable.")
    return data
def save(c,u,eid,image,*,telegram=None):
    e=entry(c,u,eid);eid=e["id"]
    if isinstance(c,S.SupabaseStore):
        r=c.rpc("receipt_save",{"p_user":u,"p_entry":eid,"p_image":image,"p_telegram":telegram or None})
        if r!="saved":raise L.Invalid({"exists":"Receipt already exists; remove it first.","quota":"Receipt storage quota reached.","stale":"Receipt confirmation expired or unavailable."}.get(r,"Receipt unavailable."))
        return
    if telegram:
        import guided_store as G
        r=G.current(c,u,telegram["id"],telegram["date"],True)
        if not r or r["token"]!=telegram["token"] or r["version"]!=telegram["version"] or r["stage"]!="confirm" or r["data"].get("operation")!="receipt_attach" or r["data"].get("entry_id")!=eid or L.notified(c,u,telegram["ref"]):raise L.Invalid("Receipt confirmation expired or unavailable.")
    current=rows(c,u)
    if any(r["entry_id"]==eid for r in current):raise L.Invalid("Receipt already exists; remove it first.")
    if len(current)>=MAX_COUNT or sum(r["bytes"] for r in current)+image["bytes"]>MAX_TOTAL:raise L.Invalid("Receipt storage quota reached.")
    c.insert("receipts",{"user_id":u,"entry_id":eid,**image})
    if telegram:
        L.mark_notified(c,u,telegram["ref"])
        c.update("telegram_ui",[("user_id","eq",u)],{"stage":"done","state":"{}","version":telegram["version"]+1})
def remove(c,u,eid):
    e=entry(c,u,eid)
    c.delete("receipts",[("user_id","eq",u),("entry_id","eq",e["id"])])
