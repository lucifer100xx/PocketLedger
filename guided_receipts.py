"""Explicit private Telegram photo upload to an existing own ledger entry."""
import os,re,time,urllib.request
import ledger as L
import receipts as R
import guided_store as G
def start(c,u,tid,date,update,eid):
    import guided_bot as B
    e=R.entry(c,u,eid)
    if R.has(c,u,e["id"]):raise L.Invalid("Receipt already exists. Download or remove it on your private website.")
    return B.put(c,u,tid,date,update,None,"receipt_photo",{"operation":"receipt_attach","entry_id":e["id"]})
def form(c,u,r):
    import guided_bot as B
    b=lambda label,act:B.fb(r,label,act)
    d=r["data"]
    if r["stage"]=="receipt_photo":
        return f"Attach receipt to entry #{d['entry_id']}. Send one JPEG photo in this private chat (up to 1 MB). Telegram is not end-to-end encrypted. Do not send IDs, passwords, bank details, PINs or OTPs. The image is not downloaded until you confirm.",B.markup([[b("✕ Cancel","cancel")]])
    return f"Store the receipt photo for entry #{d['entry_id']}? Normalized image is retained until you remove it or delete the entry/account. No balance changes.",B.markup([[b("✓ Confirm receipt","confirm"),b("✕ Cancel","cancel")]])
def photo(c,u,tid,date,update,photos):
    import guided_bot as B
    r=G.current(c,u,tid,date)
    if not r or r["data"].get("operation")!="receipt_attach" or r["stage"]!="receipt_photo":
        return "Open an entry in History and choose Attach receipt first.",B.section()
    if date<int(time.time())-G.TTL:raise L.Invalid("Photo is too old. Open the receipt form again.")
    candidates=[p for p in photos if isinstance(p,dict) and type(p.get("file_size")) is int and 0<p["file_size"]<=R.MAX_BYTES and isinstance(p.get("file_id"),str) and re.fullmatch(r"[A-Za-z0-9_-]{1,512}",p["file_id"])]
    if not candidates:raise L.Invalid("Send a photo up to 1 MB.")
    p=max(candidates,key=lambda x:x["file_size"]);d={**r["data"],"file_id":p["file_id"]}
    return B.put(c,u,tid,date,update,r,"confirm",d)
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def download(file_id):
    import bot
    token=os.getenv("TELEGRAM_BOT_TOKEN","")
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{1,512}",file_id):raise L.Invalid("Receipt download unavailable.")
    try:
        f=bot.api(token,"getFile",{"file_id":file_id});path=f.get("file_path","")
        if not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/?[A-Za-z0-9_-]+\.(?:jpg|jpeg|png)",path,re.I) or (f.get("file_size") is not None and (type(f["file_size"]) is not int or not 0<f["file_size"]<=R.MAX_BYTES)):raise L.Invalid("Invalid or oversized receipt.")
        with urllib.request.build_opener(NoRedirect()).open("https://api.telegram.org/file/bot"+token+"/"+path,timeout=10) as response:
            raw=response.read(R.MAX_BYTES+1)
        return R.normalize(raw,"image/png" if path.lower().endswith(".png") else "image/jpeg")
    except (OSError,RuntimeError,ValueError,TypeError,AttributeError):raise L.Invalid("Receipt download failed. Try a new private receipt upload.") from None
def advance(c,u,tid,date,update,r,action,value):
    import guided_bot as B
    if action!="confirm" or r["stage"]!="confirm":raise L.Invalid("Send a photo or use the current receipt buttons.")
    d=r["data"];R.entry(c,u,d["entry_id"])
    if R.has(c,u,d["entry_id"]):raise L.Invalid("Receipt already exists.")
    image=download(d["file_id"])
    R.save(c,u,d["entry_id"],image,telegram={"id":tid,"date":date,"token":r["token"],"version":r["version"],"ref":f"ui:{update}"})
    return "Receipt saved privately. View, download or remove it from your signed-in website. No balance changed.",B.section([[B.button("History","m:history")]])
