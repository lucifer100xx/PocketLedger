"""Private planning and wallet metadata forms. Wallet deletion/reconciliation is web-only."""
from decimal import Decimal
import ledger as L
import store as S
import guided_store as G
import ui_locale as UI

OPERATIONS={"plan_create","plan_update","plan_delete"}
KEYS={"wallets":("name","kind","opening"),"budgets":("category","period","limit_amount"),"goals":("name","target","saved","due"),"recurring":("name","kind","amount","wallet_id","category","due","interval","active")}
EDIT={"wallets":("name","kind"),"budgets":("limit_amount",),"goals":KEYS["goals"],"recurring":KEYS["recurring"][:-1]}
CHOICES={"kind":["cash","bank","mfs","other"],"period":["daily","monthly"],"interval":["weekly","monthly","yearly"]}
LABEL={"wallets":"Wallet","budgets":"Budget","goals":"Goal","limit_amount":"Limit", "opening":"Opening balance","target":"Target","saved":"Saved amount","due":"Due date","name":"Name","kind":"Type","period":"Period","category":"Category","recurring":"Recurring template","amount":"Amount","wallet_id":"Wallet","interval":"Interval","active":"Active"}
def ready(c,u):
    if not isinstance(c,S.SupabaseStore):return True
    rows=c.select("users",[("id","eq",u)],limit=1)
    return bool(rows and "telegram_planning_version" in rows[0])
def require_ready(c,u,table=None):
    if table=="recurring" and isinstance(c,S.SupabaseStore):
        rows=c.select("users",[("id","eq",u)],limit=1)
        if not rows or "telegram_schedule" not in rows[0]:raise L.Invalid("Recurring templates require migration 007.")
    if not ready(c,u):raise L.Invalid("Planning requires PocketLedger migration 006. Existing records are unchanged.")
def get(c,u,table,eid):
    if table not in KEYS:raise L.Invalid("Invalid record type.")
    try:eid=int(eid)
    except (TypeError,ValueError):raise L.Invalid("Invalid record.")
    rows=c.select(table,[("user_id","eq",u),("id","eq",eid)],limit=1)
    if not rows:raise L.Invalid("Your record is unavailable.")
    return rows[0]
def snap(table,r):return {k:r.get(k) for k in ("id",*KEYS[table])}
def validate(c,u,table,data,target=None):
    if table=="wallets":
        if any(w["name"].casefold()==data["name"].casefold() and (not target or w["id"]!=target["id"]) for w in c.select("wallets",[("user_id","eq",u)])):raise L.Invalid("Wallet name already exists.")
    elif table=="recurring":
        L.require_wallet(c,u,data["wallet_id"])
        L.valid_date(data["due"])
    elif table=="budgets":
        if any(b["category"]==data["category"] and b["period"]==data["period"] and (not target or b["id"]!=target["id"]) for b in c.select("budgets",[("user_id","eq",u)])):raise L.Invalid("Budget already exists. Edit its limit instead.")
def commit_local(c,u,r,ref):
    d=r["data"];table=d.get("table");op=d.get("operation");target=d.get("target");data=d.get("values",{})
    require_ready(c,u,table)
    if table not in KEYS or op not in OPERATIONS or (table=="wallets" and op=="plan_delete"):return {"status":"invalid"}
    def end(status):
        L.mark_notified(c,u,ref);c.update("telegram_ui",[("user_id","eq",u)],{"stage":"done" if status=="saved" else "cancelled","version":r["version"]+1})
        return {"status":status}
    if op!="plan_create":
        try:old=get(c,u,table,target["id"])
        except L.Invalid:return end("changed")
        if snap(table,old)!=target:return end("changed")
    if op=="plan_delete":
        L.delete_record(c,u,table,target["id"]);return end("saved")
    try:validate(c,u,table,data,target)
    except L.Invalid:return end("conflict")
    p={k:(str(Decimal(v)/100) if k in {"opening","limit_amount","target","saved","amount"} else v) for k,v in data.items()}
    if table=="wallets":
        if op=="plan_create":L.add_wallet(c,u,p)
        else:L.update_wallet(c,u,target["id"],p)
    elif table=="budgets":L.save_budget(c,u,p)
    elif table=="goals":L.save_goal(c,u,p,target["id"] if target else None)
    else:
        L.require_wallet(c,u,data["wallet_id"])
        if op=="plan_create":L.save_recurring(c,u,p)
        else:
            c.update("recurring",[("user_id","eq",u),("id","eq",target["id"])],data)
    return end("saved")
def describe(table,v):
    return "\n".join(f"{LABEL[k]}: "+(L.money(v[k]) if k in {"opening","limit_amount","target","saved","amount"} else ("Yes" if v[k] else "No") if k=="active" else str(v[k] or "Not set")) for k in KEYS[table])
def form(c,u,r):
    import guided_bot as B
    d=r["data"];t=d["table"];field=d.get("field");op=d["operation"];stage=r["stage"]
    b=lambda label,action,value=None:B.fb(r,label,action,value)
    rows=[]
    if stage=="confirm":
        if op=="plan_delete":msg="Remove "+LABEL[t]+"?\n"+describe(t,d["target"])
        else:msg=(("Create " if op=="plan_create" else "Update ")+LABEL[t]+"\n"+describe(t,d["values"]))
        msg+="\nNo actual bank/MFS transaction. Confirm this change."
        rows=[[b("✓ Confirm","confirm"),b("✕ Cancel","cancel")]]
    else:
        msg=LABEL[t]+" · "+LABEL[field]+"\n"
        if t=="recurring" and field=="kind":msg+="Choose Income or Expense.";rows=B.chunks([b(x.title(),"choice",i) for i,x in enumerate(["income","expense"])])
        elif field=="wallet_id":
            msg+="Choose your wallet.";rows=B.chunks([b(w["name"],"wallet",w["id"]) for w in L.wallets(c,u)[:20]])
        elif field in CHOICES:
            msg+="Choose an option.";rows=B.chunks([b(v.title(),"choice",i) for i,v in enumerate(CHOICES[field])])
        elif field in {"opening","limit_amount","target","saved","amount"}:msg+="Enter BDT amount (০ is allowed for opening/saved)."
        elif field=="due":
            msg+="Enter YYYY-MM-DD." if t=="recurring" else "Enter YYYY-MM-DD or skip."
            if t!="recurring":rows=[[b("No due date","skip")]]
        elif field=="category":
            msg+="Choose or type a category.";rows=B.chunks([b(x,"category",i) for i,x in enumerate(B.CATEGORIES[d["values"]["kind"]] if t=="recurring" else ["All"]+B.CATEGORIES["expense"])])
        else:msg+="Type the name."
        rows.append([b("✕ Cancel","cancel")])
    return msg,B.markup(rows)
def advance(c,u,tid,date,update,r,action,value):
    import guided_bot as B
    d=r["data"].copy();table=d["table"];op=d["operation"]
    if action=="confirm":
        status=G.confirm(c,u,tid,date,update,r["token"],r["version"])["status"]
        msg={"saved":LABEL[table]+" saved. Your web dashboard is updated.","already":"Already recorded. No duplicate.","changed":"Record changed since preview. Start again.","conflict":"A matching record exists. Start again.","busy":"Record is busy. Start again."}.get(status,"Confirmation unavailable. No change recorded.")
        return msg,B.section([[B.button("Back to "+table.title(),"m:"+table)]])
    field=d["field"];values=d["values"].copy()
    if table=="recurring" and field=="kind" and action=="choice":
        try:v=["income","expense"][int(value)]
        except (IndexError,ValueError,TypeError):raise L.Invalid("Choose a valid option.")
    elif field=="wallet_id" and action in {"wallet","text"}:v=L.require_wallet(c,u,value) if action=="wallet" else B.wallet_from_text(c,u,value)
    elif field in CHOICES and action=="choice":
        try:v=CHOICES[field][int(value)]
        except (IndexError,ValueError,TypeError):raise L.Invalid("Choose a valid option.")
    elif field=="category" and action=="category":
        try:v=(B.CATEGORIES[values["kind"]] if table=="recurring" else ["All"]+B.CATEGORIES["expense"])[int(value)]
        except (IndexError,ValueError,TypeError):raise L.Invalid("Choose a valid category.")
    elif field=="due" and action=="skip" and table!="recurring":v=None
    elif action=="text":
        if field in {"opening","limit_amount","target","saved","amount"}:v=L.amount(value,field in {"opening","saved"})
        elif field=="due":v=L.valid_date(str(value).translate(L.DIGITS))
        elif field=="category":v=L.category(UI.canonical_category(value))
        elif field=="name":v=L.clean(value,60,True)
        else:raise L.Invalid("Choose an option.")
    else:raise L.Invalid("Use current form buttons.")
    values[field]=v;d["values"]=values
    if table=="recurring":values.setdefault("active",1)
    missing=[k for k in KEYS[table] if k not in values]
    if missing:d["field"]=missing[0];return B.put(c,u,tid,date,update,r,"plan_value",d)
    validate(c,u,table,values,d.get("target"))
    return B.put(c,u,tid,date,update,r,"confirm",d)
def listing(c,u,table):
    import guided_bot as B
    if table=="wallets":
        records=L.wallets(c,u);body="Wallet balances\n"+"\n".join(f"{x['name']}: {L.money(x['balance'])}" for x in records[:30])+f"\nTotal: {L.money(sum(x['balance'] for x in records))}"
    elif table=="budgets":
        records=L.budgets(c,u);body="Budgets\n"+"\n".join(f"{x['category']} · {x['period']}: {L.money(x['spent'])} / {L.money(x['limit_amount'])}" for x in records[:20])
    elif table=="recurring":
        records=c.select("recurring",[("user_id","eq",u)],order=[("due",False)]);body="Recurring bills & income\n"+"\n".join(f"{x['name']}: {L.money(x['amount'])} · {x['due']} · "+("active" if x["active"] else "paused") for x in records[:20])
    else:
        records=c.select("goals",[("user_id","eq",u)],order=[("id",False)]);body="Goals\n"+"\n".join(f"{x['name']}: {L.money(x['saved'])} / {L.money(x['target'])}" for x in records[:20])
    rows=[[B.button("Add "+LABEL[table],"m:planadd:"+table)]]
    if table=="wallets":rows.append([B.button("Transfer","m:transfer")])
    rows+=B.chunks([B.button((x["category"]+" · "+x["period"]) if table=="budgets" else x["name"],f"m:planview:{table}:{x['id']}") for x in records[:30]])
    return body,B.section(rows)
def action(c,u,tid,date,update,name):
    import guided_bot as B
    parts=name.split(":");act=parts[0];t=parts[1] if len(parts)>1 else ""
    if t not in KEYS:raise L.Invalid("Invalid record type.")
    if act=="planadd" and len(parts)==2:
        require_ready(c,u,t);return B.put(c,u,tid,date,update,None,"plan_value",{"operation":"plan_create","table":t,"field":KEYS[t][0],"values":{}})
    if len(parts)<3:raise L.Invalid("Invalid record.")
    target=snap(t,get(c,u,t,parts[2]))
    if act=="planview" and len(parts)==3:
        rows=B.chunks([B.button("Edit "+LABEL[f],f"m:planedit:{t}:{target['id']}:{f}") for f in EDIT[t]])
        if t=="recurring":rows.append([B.button("Pause" if target["active"] else "Resume",f"m:planpause:{t}:{target['id']}")])
        if t!="wallets":rows.append([B.button("Delete "+LABEL[t],f"m:plandelete:{t}:{target['id']}")])
        return describe(t,target),B.section(rows+[[B.button("Back","m:"+t)]])
    require_ready(c,u,t)
    if act=="planpause" and t=="recurring" and len(parts)==3:
        return B.put(c,u,tid,date,update,None,"confirm",{"operation":"plan_update","table":t,"target":target,"values":{**{k:target[k] for k in KEYS[t]},"active":1-int(target["active"])}})
    if act=="planedit" and len(parts)==4 and parts[3] in EDIT[t]:
        return B.put(c,u,tid,date,update,None,"plan_value",{"operation":"plan_update","table":t,"target":target,"field":parts[3],"values":{k:target[k] for k in KEYS[t]}})
    if act=="plandelete" and len(parts)==3 and t!="wallets":
        return B.put(c,u,tid,date,update,None,"confirm",{"operation":"plan_delete","table":t,"target":target})
    raise L.Invalid("Invalid action.")
