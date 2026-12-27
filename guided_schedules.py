"""Opt-in reminder settings and at-most-once private summary dispatch."""
import json
from datetime import timedelta
import ledger as L
import store as S
import guided_store as G
DEFAULT={"due":False,"budget":False,"daily":False,"weekly":False,"hour":21}
FLAGS=("due","budget","daily","weekly")
LABEL={"due":"Due reminders","budget":"Budget alerts","daily":"Daily summary","weekly":"Weekly summary"}
def read(c,u):
    rows=c.select("users",[("id","eq",u)],limit=1)
    if not rows or "telegram_schedule" not in rows[0]:raise L.Invalid("Reminder settings require migration 007.")
    raw=rows[0]["telegram_schedule"]
    try:v=json.loads(raw)
    except (TypeError,ValueError):v={}
    return raw,{**DEFAULT,**{k:v[k] for k in FLAGS if isinstance(v,dict) and type(v.get(k)) is bool},**({"hour":v["hour"]} if isinstance(v,dict) and type(v.get("hour")) is int and 8<=v["hour"]<=21 else {})}
def menu(c,u):
    import guided_bot as B
    raw,v=read(c,u)
    rows=[[B.button(f"{LABEL[k]}: "+("ON" if v[k] else "OFF"),"m:schedule:"+k)] for k in FLAGS]
    rows.append([B.button(f"Send hour: {v['hour']:02d}:00","m:schedule:hour")])
    return "Private scheduled reminders (opt-in).\nLoan counts require /loanreminders on as well. Asia/Dhaka time; quiet hours 22:00–07:59. Weekly summary on Sunday. No automatic payment. Telegram messages are not end-to-end encrypted.",B.section(rows)
def action(c,u,tid,date,update,name):
    import guided_bot as B
    raw,v=read(c,u)
    if name=="schedule":return menu(c,u)
    field=name.split(":")[1]
    if field not in (*FLAGS,"hour"):raise L.Invalid("Invalid reminder setting.")
    d={"operation":"schedule_pref","old":raw,"values":v,"field":field}
    if field in FLAGS:
        v[field]=not v[field];return B.put(c,u,tid,date,update,None,"confirm",d)
    return B.put(c,u,tid,date,update,None,"schedule_hour",d)
def form(c,u,r):
    import guided_bot as B
    d=r["data"];v=d["values"];f=d["field"];b=lambda x,a:B.fb(r,x,a)
    if r["stage"]=="schedule_hour":return "Enter sending hour 8–21 (Asia/Dhaka).",B.markup([[b("✕ Cancel","cancel")]])
    return (f"Set {LABEL[f]} to "+("ON" if v[f] else "OFF") if f!="hour" else f"Send each enabled reminder at {v['hour']:02d}:00 Asia/Dhaka.")+"\nConfirm your own settings.",B.markup([[b("✓ Confirm","confirm"),b("✕ Cancel","cancel")]])
def advance(c,u,tid,date,update,r,act,value):
    import guided_bot as B
    d=r["data"].copy()
    if act=="confirm":
        status=G.confirm(c,u,tid,date,update,r["token"],r["version"])["status"]
        return {"saved":"Reminder preference saved.","already":"Already recorded.","changed":"Preference changed. Start again."}.get(status,"Confirmation unavailable."),B.section([[B.button("Reminders","m:schedule")]])
    if r["stage"]!="schedule_hour" or act!="text" or not str(value).isdigit() or not 8<=int(value)<=21:raise L.Invalid("Enter hour 8–21.")
    d["values"]["hour"]=int(value)
    return B.put(c,u,tid,date,update,r,"confirm",d)
def commit_local(c,u,r,ref):
    raw,_=read(c,u);d=r["data"];status="changed" if raw!=d["old"] else "saved"
    if status=="saved":c.update("users",[("id","eq",u)],{"telegram_schedule":json.dumps(d["values"],sort_keys=True)})
    L.mark_notified(c,u,ref);c.update("telegram_ui",[("user_id","eq",u)],{"stage":"done" if status=="saved" else "cancelled","version":r["version"]+1})
    return {"status":status}
def claim(c,u,tid,epoch,raw,key):
    if isinstance(c,S.SupabaseStore):return c.rpc("schedule_claim",{"p_user":u,"p_telegram":tid,"p_epoch":epoch,"p_prefs":raw,"p_key":key})
    rows=c.select("users",[("id","eq",u),("telegram_id","eq",tid),("telegram_linked_at","eq",epoch),("telegram_schedule","eq",raw)],limit=1)
    return bool(rows and L.mark_notified(c,u,key))
def scheduled_message(c,u,v,now,loan_enabled):
    day=now.date().isoformat();lines=[]
    if v["daily"]:
        s=L.summary(c,u,day,day);lines.append(f"Daily so far: income {L.money(s['income'])}, expenses {L.money(s['expenses'])}.")
    if v["weekly"] and now.weekday()==6:
        s=L.summary(c,u,(now.date()-timedelta(days=6)).isoformat(),day);lines.append(f"Weekly through today: income {L.money(s['income'])}, expenses {L.money(s['expenses'])}.")
    if v["due"]:
        n=len(L.due_recurring(c,u));loans=len(L.due_loans(c,u)) if loan_enabled else 0
        if n or loans:lines.append(f"Due: {n} recurring items, {loans} loan records. Check /menu.")
    if v["budget"]:
        n=sum(1 for b in L.budgets(c,u) if b["limit_amount"]>0 and b["spent"]*100>=b["limit_amount"]*80)
        if n:lines.append(f"Budget alert: {n} limits are at least 80% used.")
    return "PocketLedger · private reminder\n"+"\n".join(lines) if lines else None
def run_batch(send,now=None,limit=20):
    """Bounded rotating scan, deduplicated pre-send claim, no personal names in messages."""
    fixed_now=now is not None
    now=now or L.now()
    if not 8<=now.hour<=21:return {"checked":0,"sent":0}
    limit=max(1,min(50,int(limit)))
    with L.connect(True) as c:
        cursor=int(L.bot_state_get(c,"schedule_cursor") or 0)
        filters=[("id","gt",cursor),("telegram_id","is",1),("telegram_schedule","neq","{}")]
        rows=c.select("users",filters,order=[("id",False)],limit=limit)
        if not rows:
            L.bot_state_set(c,"schedule_cursor",0);return {"checked":0,"sent":0}
        L.bot_state_set(c,"schedule_cursor",rows[-1]["id"] if len(rows)==limit else 0)
    sent=0
    for row in rows:
        u,tid,epoch=row["id"],row["telegram_id"],row["telegram_linked_at"]
        with L.connect(True) as c:
            try:raw,v=read(c,u)
            except L.Invalid:continue
            if now.hour!=v["hour"] or not any(v[k] for k in FLAGS):continue
            key=f"schedule:{epoch}:{now.date().isoformat()}"
            if L.notified(c,u,key):continue
            loan_enabled=L.loan_reminders(c,u,tid)
            msg=scheduled_message(c,u,v,now,loan_enabled)
            if not msg or not claim(c,u,tid,epoch,raw,key):continue
        # Recheck binding and settings immediately before dispatch. External
        # Telegram send is not transactional; never retry an ambiguous send.
        with L.connect() as c:
            valid=c.select("users",[("id","eq",u),("telegram_id","eq",tid),("telegram_linked_at","eq",epoch),("telegram_schedule","eq",raw)],limit=1)
        current=now if fixed_now else L.now()
        if valid and bool(valid[0].get("loan_reminders",0))==loan_enabled and current.date()==now.date() and current.hour==now.hour:
            try:
                import ui_locale as UI
                send(tid,UI.message(msg,"bn" if valid[0].get("telegram_locale")=="bn" else "en"));sent+=1
            except (OSError,RuntimeError,ValueError):pass
    return {"checked":len(rows),"sent":sent}
