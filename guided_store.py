"""Durable Telegram UI state and atomic confirmation. No financial state in callbacks."""
import json, re, secrets, time
from decimal import Decimal
import ledger as L
import store as S

TTL=900

def ready(c,u):
    if not isinstance(c,S.SupabaseStore):return True
    rows=c.select("users",[("id","eq",u)],limit=1)
    return bool(rows and "telegram_ui_version" in rows[0])

def binding(c,u,tid,date):
    r=c.select("users",[("id","eq",u),("telegram_id","eq",tid)],limit=1)
    return r[0] if r and date>=r[0].get("telegram_linked_at",0) else None

def decode(row):
    if not row:return None
    return {**row,"data":json.loads(row["state"])}

def current(c,u,tid,date,include_finished=False):
    b=binding(c,u,tid,date)
    if not b or (isinstance(c,S.SupabaseStore) and "telegram_ui_version" not in b):return None
    rows=c.select("telegram_ui",[("user_id","eq",u),("telegram_id","eq",tid),("linked_at","eq",b.get("telegram_linked_at",0))],limit=1)
    r=decode(rows[0]) if rows else None
    if not r or r["expires"]<=int(time.time()) or (r["stage"] in {"done","cancelled"} and not include_finished):return None
    return r

def put(c,u,tid,date,update,old,stage,data):
    if not ready(c,u):raise L.Invalid("Guided menu needs the new PocketLedger V3 database migration. Legacy commands still work.")
    token=old["token"] if old else secrets.token_hex(6).upper()
    version=old["version"]+1 if old else 1
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":"))
    if len(raw)>5000:raise L.Invalid("Form is too large.")
    ref=f"ui:{update}";t=int(time.time())
    if isinstance(c,S.SupabaseStore):
        r=c.rpc("ui_put",{"p_user":u,"p_telegram":tid,"p_message_date":date,"p_ref":ref,
            "p_expect":old["token"] if old else None,"p_version":old["version"] if old else None,
            "p_token":token,"p_stage":stage,"p_state":raw,"p_now":t})
        if r.get("row"):r["row"]=decode(r["row"])
        return r
    b=binding(c,u,tid,date)
    if not b:return {"status":"unlinked"}
    existing=current(c,u,tid,date,True)
    if L.notified(c,u,ref):return {"status":"duplicate","row":existing}
    if old and (not existing or existing["token"]!=old["token"] or existing["version"]!=old["version"]):
        return {"status":"stale","row":existing}
    row={"user_id":u,"telegram_id":tid,"linked_at":b.get("telegram_linked_at",0),"token":token,
         "version":version,"stage":stage,"state":raw,"expires":t+TTL}
    L.mark_notified(c,u,ref)
    c.upsert("telegram_ui",row,["user_id"])
    return {"status":"ok","row":decode(row)}

def confirm(c,u,tid,date,update,token,version):
    if not ready(c,u):raise L.Invalid("Guided menu needs the new PocketLedger V3 database migration.")
    ref=f"ui:{update}";t=int(time.time())
    r=current(c,u,tid,date,True)
    if isinstance(c,S.SupabaseStore):
        import guided_management as M
        import guided_planning as P
        scheduled=bool(r and r["token"]==token and r["data"].get("operation")=="schedule_pref")
        planned=bool(r and r["token"]==token and r["data"].get("operation") in P.OPERATIONS)
        if planned:P.require_ready(c,u,r["data"].get("table"))
        managed=bool(r and r["token"]==token and r["data"].get("operation") in M.OPERATIONS)
        if managed:M.require_ready(c,u)
        return c.rpc("ui_recurring" if scheduled or (planned and r["data"].get("table")=="recurring") else "ui_plan" if planned else "ui_manage" if managed else "ui_commit",{"p_user":u,"p_telegram":tid,"p_message_date":date,"p_ref":ref,
             "p_token":token,"p_version":version,"p_now":t,"p_created":L.now().isoformat()})
    if L.notified(c,u,ref):return {"status":"already"}
    if not r or r["token"]!=token:return {"status":"stale"}
    if r["stage"]=="done":return {"status":"already"}
    if r["version"]!=version or r["stage"]!="confirm":return {"status":"stale"}
    d=r["data"]
    if d.get("operation")!="entry":
        import guided_management as M
        import guided_planning as P
        if d.get("operation")=="schedule_pref":
            import guided_schedules as SC
            return SC.commit_local(c,u,r,ref)
        if d.get("operation") in P.OPERATIONS:return P.commit_local(c,u,r,ref)
        return M.commit_local(c,u,r,ref)
    e=d["entry"]
    if e["kind"] in {"collect","repay"}:
        balance=L.outstanding(c,u,e["person"],e["kind"])
        if e["amount"]>balance:
            L.mark_notified(c,u,ref)
            c.update("telegram_ui",[("user_id","eq",u)],{"stage":"cancelled","version":version+1})
            return {"status":"overpayment","outstanding":balance}
    p={**e,"amount":str(Decimal(e["amount"])/100)}
    eid,fresh=L.add_entry(c,u,p,"telegram","tgflow:"+token)
    L.mark_notified(c,u,ref)
    c.update("telegram_ui",[("user_id","eq",u)],{"stage":"done","version":version+1})
    return {"status":"saved" if fresh else "already","entry_id":eid}
