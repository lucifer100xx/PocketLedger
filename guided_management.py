"""Scoped transaction management and private, formula-safe CSV export."""
import csv,io
from decimal import Decimal
import ledger as L
import store as S

OPERATIONS={"entry_edit","entry_delete","entry_undo","csv_export"}
FIELDS=("id","kind","amount","wallet_id","to_wallet","category","note","person","day","loan_due","source","created","deleted","ref")

def ready(c,u):
    if not isinstance(c,S.SupabaseStore):return True
    rows=c.select("users",[("id","eq",u)],limit=1)
    return bool(rows and "telegram_management_version" in rows[0])

def require_ready(c,u):
    if not ready(c,u):raise L.Invalid("Telegram management requires PocketLedger migration 005. Your existing ledger is unchanged.")

def get_entry(c,u,eid):
    try:eid=int(eid)
    except (TypeError,ValueError):raise L.Invalid("Invalid entry.")
    rows=c.select("entries",[("id","eq",eid),("user_id","eq",u),("deleted","eq",0)],limit=1)
    if not rows:raise L.Invalid("Your entry is unavailable.")
    return rows[0]

def snapshot(e):return {k:e.get(k) for k in FIELDS}

def contribution(e):
    if not e or e["kind"] not in L.LOAN_KINDS:return None
    k=e["kind"];direction="receivable" if k in {"lend","collect"} else "payable"
    return (L.person_key(e["person"]),direction),e["amount"]*(1 if k in {"lend","borrow"} else -1)

def safe_loan_change(c,u,old,new):
    relevant={}
    for e,sign in ((old,-1),(new,1)):
        change=contribution(e)
        if change:
            key,amount=change
            relevant[key]=relevant.get(key,0)+sign*amount
    if not relevant:return True
    totals={}
    for e in L.loan_entries(c,u):
        change=contribution(e)
        if change:
            key,amount=change;totals[key]=totals.get(key,0)+amount
    return all(totals.get(k,0)+delta>=min(0,totals.get(k,0)) for k,delta in relevant.items())

def commit_local(c,u,row,ref):
    require_ready(c,u)
    d=row["data"];op=d.get("operation");ver=row["version"]
    if op not in OPERATIONS:return {"status":"invalid"}
    def finish(status,stage="done"):
        L.mark_notified(c,u,ref)
        c.update("telegram_ui",[("user_id","eq",u)],{"stage":stage,"version":ver+1})
        return {"status":status}
    if op=="csv_export":return finish("saved")
    try:e=get_entry(c,u,d["target"]["id"])
    except L.Invalid:return finish("changed","cancelled")
    if snapshot(e)!=d["target"]:return finish("changed","cancelled")
    if op=="entry_undo":
        last=L.last_telegram_entry(c,u)
        if not last or last["id"]!=e["id"]:return finish("changed","cancelled")
    new=d.get("entry") if op=="entry_edit" else None
    if op=="entry_edit" and (not new or new.get("kind")!=e["kind"]):return finish("invalid","cancelled")
    if not safe_loan_change(c,u,e,new):return finish("loan_blocked","cancelled")
    if op=="entry_edit":
        L.edit_entry(c,u,e["id"],{**new,"amount":str(Decimal(new["amount"])/100)})
    else:L.delete_entry(c,u,e["id"])
    return finish("saved")

def sanitize_cell(v):
    # Spreadsheet applications can interpret untrusted textual cells as formulas.
    if isinstance(v,str) and (v[:1] in {"\t","\r","\n"} or v.lstrip()[:1] in {"=","+","-","@"}):
        return "'"+v
    return v

def csv_document(c,u,period="month"):
    if period=="month":st,en=L.month_range()
    elif period=="all":st,en="0001-01-01","9999-12-31"
    else:raise L.Invalid("Invalid export period.")
    es=L.list_entries(c,u,st,en)
    if len(es)>10000:raise L.Invalid("This export is too large for Telegram. Use the authenticated website export.")
    f=io.StringIO(newline="");w=csv.writer(f)
    w.writerow(["Date","Type","Wallet","Destination","Category","Description","Person","Amount BDT","Source","Loan due date"])
    for e in es:
        values=[e["day"],e["kind"],e["wallet"],e.get("destination") or "",e["category"],e["note"],e["person"],
                f"{Decimal(e['amount'])/100:.2f}",e["source"],e.get("loan_due") or ""]
        w.writerow([sanitize_cell(v) for v in values])
    data=f.getvalue().encode("utf-8-sig")
    if len(data)>2_000_000:raise L.Invalid("This export is too large for Telegram. Use the authenticated website export.")
    return {"filename":"pocketledger-"+period+".csv","data":data}
