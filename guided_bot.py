"""Button-first private Telegram UI; deterministic language, not AI classification."""
import os,re,time
from decimal import Decimal
from datetime import timedelta
import ledger as L
import loans_bot as LB
import guided_store as G
import guided_management as M
import guided_planning as P
import guided_schedules as SC
import guided_receipts as RC
import receipts as R
import natural_loans as NL
import natural_entries as NE
import ui_locale as UI

KINDS=("income","expense","transfer","lend","collect","borrow","repay")
CATEGORIES={"income":["Salary","Freelance","Family","Business","Gift","Other"],
 "expense":["Food","Transport","Education","Shopping","Bills","Health","Housing","Entertainment","Subscriptions","Other"]}
LABEL={k:k.title() for k in KINDS}
def button(label,code):return {"text":label[:60],"callback_data":code}
def markup(rows):return {"inline_keyboard":rows}
def menu_button():return button("⌂ Main menu","m:home")
def site_url():return os.getenv("PUBLIC_ORIGIN","https://pocketledger.zerostudio.tech").rstrip("/")
def web_button(label="🌐 Open PocketLedger App"):return {"text":label,"web_app":{"url":site_url()+"/"}}
def website_button():return {"text":"↗ Open website","url":site_url()+"/"}
def menu():
    return "PocketLedger · your private BDT ledger\nChoose what to do. No bank or MFS transfers occur.",markup([
      [web_button()],
      [button("＋ Income","m:income"),button("− Expense","m:expense")],
      [button("⇄ Transfer","m:transfer"),button("Loans & dues","m:loans")],
      [button("Wallets","m:wallets"),button("History","m:history")],
      [button("Reports","m:reports"),button("Budgets","m:budgets")],
      [button("Goals","m:goals"),button("Recurring","m:recurring")],
      [button("Due","m:due"),button("Settings","m:settings")],
      [website_button()]])
def section(rows=None):return markup((rows or [])+[[web_button("🌐 Open App"),menu_button()]])
def with_menu(mark=None):
    """Every linked-user reply keeps a Main menu button, whatever screen it is."""
    if not mark or not mark.get("inline_keyboard"):return section()
    rows=[list(r) for r in mark["inline_keyboard"]]
    if any(b.get("callback_data")=="m:home" for r in rows for b in r):return markup(rows)
    return markup(rows+[[menu_button()]])
def fb(r,label,action,value=None):
    code=f"f:{r['token']}:{r['version']}:{action}"+(":"+str(value) if value is not None else "")
    if len(code.encode())>64:raise L.Invalid("Invalid button.")
    return button(label,code)
def chunks(items,n=2):return [items[i:i+n] for i in range(0,len(items),n)]
def amount_text(v):return str(Decimal(v)/100)

def next_stage(c,u,d):
    k=d["kind"]
    if "amount" not in d:return "amount",d
    if k in CATEGORIES and "category" not in d:return "category",d
    if k in L.LOAN_KINDS and "person" not in d:return "person",d
    if "wallet_id" not in d:return "wallet",d
    if k=="transfer" and "to_wallet" not in d:return "destination",d
    if k in {"lend","borrow"} and "loan_due" not in d:return "due",d
    if k=="income" and "person" not in d:return "source",d
    if "note" not in d:return "note",d
    d.setdefault("category","Transfer" if k=="transfer" else "Loans" if k in L.LOAN_KINDS else "Other")
    d.setdefault("person","")
    values=L.entry_values(c,u,d)
    if k in {"collect","repay"} and values["amount"]>L.outstanding(c,u,values["person"],k):
        raise L.Invalid("Amount exceeds the outstanding loan. Cancel or start a corrected record.")
    return "confirm",{**d,"operation":"entry","entry":values}

def form(c,u,r):
    if not r or r["stage"] in {"done","cancelled"}:return menu()
    d=r["data"];
    if d.get("operation") in M.OPERATIONS:return management_form(c,u,r)
    if d.get("operation") in P.OPERATIONS:return P.form(c,u,r)
    if d.get("operation")=="schedule_pref":return SC.form(c,u,r)
    if d.get("operation")=="receipt_attach":return RC.form(c,u,r)
    if d.get("operation")=="ledger_reset":
        n=d.get("counts") or {}
        msg=("Reset your ledger and start fresh?\n"
             f"This permanently deletes {n.get('entries',0)} entries, {n.get('receipts',0)} receipts, {n.get('budgets',0)} budgets, {n.get('goals',0)} goals and {n.get('recurring',0)} recurring items. Wallet opening balances return to ৳0.00.\n"
             "Your account, Telegram link, wallets and language stay. This cannot be undone.\n"
             "Download a backup first if you may need these records.")
        return msg,markup([[fb(r,"✓ Confirm reset","confirm"),fb(r,"✕ Cancel","cancel")]])
    k=d.get("kind");stage=r["stage"];prefix=LABEL.get(k,"Entry")+" · "+stage.title()+"\n"
    b=lambda label,action,value=None:fb(r,label,action,value)
    rows=[]
    if stage=="amount":msg="Enter BDT amount (e.g. 120.50 or ১২০.৫০)."
    elif stage=="category":
        msg="Choose a category, or type your own. Unclear categories are not guessed."
        rows=chunks([b(cat,"category",i) for i,cat in enumerate(CATEGORIES[k])])
    elif stage=="person":msg="Enter the person's name (exact case/spacing-insensitive matching)."
    elif stage in {"wallet","destination"}:
        msg="Choose a wallet or type its exact name." if stage=="wallet" else "Choose a different destination wallet."
        ws=c.select("wallets",[("user_id","eq",u)],order=[("id",False)])
        if stage=="destination":ws=[w for w in ws if w["id"]!=d["wallet_id"]]
        rows=chunks([b(w["name"],stage,w["id"]) for w in ws[:20]])
    elif stage=="due":
        msg="Enter due date YYYY-MM-DD, or skip.";rows=[[b("Skip due date","skip")]]
    elif stage=="source":
        msg="Who paid you? Type the source, or skip.";rows=[[b("Skip source","skip")]]
    elif stage=="note":
        msg="Optional note or receipt reference. Never enter bank credentials, PINs or OTPs.";rows=[[b("Skip note","skip")]]
    elif stage=="search":msg="Type a word, person, category or wallet to search your ledger."
    elif stage=="confirm":
        e=d["entry"];ws={w["id"]:w["name"] for w in c.select("wallets",[("user_id","eq",u)])}
        msg=(f"{LABEL[e['kind']]}: {L.money(e['amount'])}\nWallet: {ws.get(e['wallet_id'],'Unavailable')}"+
          (f" → {ws.get(e['to_wallet'],'Unavailable')}" if e.get("to_wallet") else "")+
          f"\nCategory: {e['category']}"+(f"\nPerson: {e['person']}" if e["person"] else "")+
          (f"\nDue: {e['loan_due']}" if e.get("loan_due") else "")+
          (f"\nNote: {e['note']}" if e["note"] else "")+"\nNo balance changed yet. Confirm this ledger entry.")
        rows=[[b("✓ Confirm","confirm"),b("✕ Cancel","cancel")]]
    else:return menu()
    if stage!="confirm":rows.append([b("✕ Cancel","cancel")])
    return prefix+msg,markup(rows)

def put(c,u,tid,date,update,old,stage,d):
    result=G.put(c,u,tid,date,update,old,stage,d)
    if result["status"] in {"ok","duplicate","stale"}:return form(c,u,result.get("row"))
    return "Form unavailable. Open a new menu.",section()
def start(c,u,tid,date,update,k,initial=None):
    if k not in KINDS:raise L.Invalid("Invalid transaction type.")
    stage,d=next_stage(c,u,{"kind":k,**(initial or {})})
    return put(c,u,tid,date,update,None,stage,d)
def wallet_from_text(c,u,text):
    ws=c.select("wallets",[("user_id","eq",u)]);key=L.person_key(text)
    rows=[w for w in ws if L.person_key(w["name"])==key]
    if not rows:rows=[w for w in ws if key in [L.person_key(a) for a in NL.WALLET_NAMES.get(L.person_key(w["name"]),[])]]
    if len(rows)!=1:raise L.Invalid("Choose one wallet by its exact name or button.")
    return rows[0]["id"]
def entry_summary(c,u,e):
    wallets={w["id"]:w["name"] for w in c.select("wallets",[("user_id","eq",u)])}
    return (f"#{e['id']} · {e['kind'].title()} {L.money(e['amount'])}\nDate: {e['day']}\nWallet: {wallets.get(e['wallet_id'],'Unavailable')}"+
        (f" → {wallets.get(e['to_wallet'],'Unavailable')}" if e.get("to_wallet") else "")+
        f"\nCategory: {e['category']}"+(f"\nPerson: {e['person']}" if e.get("person") else "")+
        (f"\nDue: {e['loan_due']}" if e.get("loan_due") else "")+(f"\nNote: {e['note']}" if e.get("note") else ""))

EDIT_FIELDS={"amount":"Amount","category":"Category","note":"Note","person":"Person/source","wallet_id":"Wallet","to_wallet":"Destination","day":"Transaction date","loan_due":"Loan due date"}
def management_form(c,u,r):
    d=r["data"];op=d["operation"];cancel=fb(r,"✕ Cancel","cancel")
    if op=="csv_export":
        return ("Export "+d["period"]+" ledger CSV?\nThis financial file will remain in your private Telegram chat; Telegram bot chats are not end-to-end encrypted. Confirm only if you want the attachment.",
                markup([[fb(r,"✓ Confirm export","confirm"),cancel]]))
    target=d["target"]
    if r["stage"]=="edit_value":
        field=d["field"];msg=f"Edit {EDIT_FIELDS[field]} for #{target['id']}.";rows=[]
        if field in {"wallet_id","to_wallet"}:
            msg+=" Choose a wallet or type its exact name."
            ws=c.select("wallets",[("user_id","eq",u)],order=[("id",False)])
            rows=chunks([fb(r,w["name"],"editwallet",w["id"]) for w in ws[:20]])
        elif field in {"day","loan_due"}:
            msg+=" Enter YYYY-MM-DD."
            if field=="loan_due":rows=[[fb(r,"Clear due date","skip")]]
        elif field=="note":msg+=" Type the new note or clear it.";rows=[[fb(r,"Clear note","skip")]]
        elif field=="person":msg+=" Type the person/source or clear it if not a loan.";rows=[[fb(r,"Clear person/source","skip")]] if target["kind"] not in L.LOAN_KINDS else []
        else:msg+=" Type the new value."
        return msg,markup(rows+[[cancel]])
    if op=="entry_edit":msg="Confirm edit (old → new):\n"+entry_summary(c,u,target)+"\n\nNew:\n"+entry_summary(c,u,{**target,**d["entry"]})
    elif op=="entry_undo":msg="Undo last Telegram entry?\n"+entry_summary(c,u,target)
    else:msg="Delete this entry from your ledger?\n"+entry_summary(c,u,target)
    return msg+"\nNo changes until confirmed.",markup([[fb(r,"✓ Confirm","confirm"),cancel]])

def management_advance(c,u,tid,date,update,r,action,value):
    d=r["data"].copy();op=d["operation"];target=d.get("target")
    if action=="confirm":
        # Generate CSV before consuming the confirmation, but only deliver after the
        # atomic claim succeeds. This preserves retry safety on generation errors.
        doc=M.csv_document(c,u,d["period"]) if op=="csv_export" else None
        result=G.confirm(c,u,tid,date,update,r["token"],r["version"]);status=result["status"]
        if status=="saved":
            if op=="csv_export":return "Your private CSV export is ready.",section(),doc
            return {"entry_edit":"Entry updated.","entry_delete":"Entry deleted.","entry_undo":"Last Telegram entry undone."}[op]+" Your web ledger is updated.",section([[button("History","m:history")]])
        return {"already":"Already handled. No duplicate.","changed":"Entry changed since preview. Open history and review it again.",
                "loan_blocked":"Cannot change this loan because it would leave excess settlement. Review related loans first.",
                "busy":"Ledger is busy. Open the menu and try again."}.get(status,"Expired or invalid confirmation. No change recorded."),section()
    if r["stage"]!="edit_value" or op!="entry_edit":raise L.Invalid("Use the current confirmation buttons.")
    field=d["field"];p={**target,"amount":amount_text(target["amount"])}
    if field in {"wallet_id","to_wallet"}:
        p[field]=L.require_wallet(c,u,value) if action=="editwallet" else wallet_from_text(c,u,value) if action=="text" else None
    elif action=="skip" and field in {"note","person","loan_due"}:p[field]=None if field=="loan_due" else ""
    elif action=="text":
        if field=="amount":p[field]=amount_text(L.amount(value))
        elif field=="category":p[field]=L.category(UI.canonical_category(value))
        elif field=="note":p[field]=L.clean(value,300)
        elif field=="person":p[field]=L.clean(value,100)
        elif field in {"day","loan_due"}:
            value=str(value).translate(L.DIGITS)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):raise L.Invalid("Use YYYY-MM-DD.")
            p[field]=L.valid_date(value)
        else:raise L.Invalid("Invalid edit field.")
    else:raise L.Invalid("Use current form buttons.")
    d["entry"]=L.entry_values(c,u,p)
    if not M.safe_loan_change(c,u,target,d["entry"]):raise L.Invalid("This edit would leave excess loan settlement.")
    return put(c,u,tid,date,update,r,"confirm",d)

def details(c,u,e):
    eid=e["id"];rows=[[button("Edit amount",f"m:edit:{eid}:amount"),button("Edit note",f"m:edit:{eid}:note")],
        [button("Edit wallet",f"m:edit:{eid}:wallet_id"),button("Edit category",f"m:edit:{eid}:category")],
        [button("Edit person",f"m:edit:{eid}:person"),button("Edit date",f"m:edit:{eid}:day")]]
    if e["kind"]=="transfer":rows.append([button("Edit destination",f"m:edit:{eid}:to_wallet")])
    if e["kind"] in {"lend","borrow"}:rows.append([button("Edit due date",f"m:edit:{eid}:loan_due")])
    if R.ready(c,u):
        rows.append([button("Receipt attached · view on website","m:settings") if R.has(c,u,eid) else button("Attach receipt",f"m:receipt:{eid}")])
    rows.append([button("Delete entry",f"m:delete:{eid}"),button("History","m:history")])
    return entry_summary(c,u,e),section(rows)

def history_result(es,label="Recent entries"):
    rows=chunks([button(f"#{e['id']} · {e['kind'].title()}",f"m:entry:{e['id']}") for e in es[:10]])
    rows += [[button("Search","m:search"),button("Undo last Telegram","m:undo")],[button("Export CSV","m:export")]]
    return history_text(es,label),section(rows)
def advance(c,u,tid,date,update,r,action,value=None):
    if L.notified(c,u,f"ui:{update}"):return form(c,u,G.current(c,u,tid,date,True))
    stage=r["stage"];d=r["data"].copy();k=d.get("kind")
    if action=="cancel":
        result=G.put(c,u,tid,date,update,r,"cancelled",{})
        return ("Cancelled. No balance changed.",section()) if result["status"]=="ok" else form(c,u,result.get("row"))
    if d.get("operation") in M.OPERATIONS:return management_advance(c,u,tid,date,update,r,action,value)
    if d.get("operation") in P.OPERATIONS:return P.advance(c,u,tid,date,update,r,action,value)
    if d.get("operation")=="schedule_pref":return SC.advance(c,u,tid,date,update,r,action,value)
    if d.get("operation")=="receipt_attach":return RC.advance(c,u,tid,date,update,r,action,value)
    if d.get("operation")=="ledger_reset":
        if action!="confirm":raise L.Invalid("Use the current confirmation buttons.")
        try:
            L.reset_ledger(c,u,d.get("counts"))
        except L.Invalid as e:
            L.mark_notified(c,u,f"ui:{update}")
            c.update("telegram_ui",[("user_id","eq",u)],{"stage":"cancelled","version":r["version"]+1})
            return str(e),section([[button("↺ Reset ledger","m:reset")]])
        L.mark_notified(c,u,f"ui:{update}")
        c.update("telegram_ui",[("user_id","eq",u)],{"stage":"done","version":r["version"]+1})
        return "Ledger reset complete. Your wallets are back to ৳0.00 and Bangla Pocketbook is your default theme.",section([[button("Wallets","m:wallets"),button("History","m:history")]])
    if action=="confirm":
        result=G.confirm(c,u,tid,date,update,r["token"],r["version"])
        if result["status"]=="saved":return f"Saved {LABEL[k]}: {L.money(d['entry']['amount'])}. Your web ledger is updated.",section([[button("Wallets","m:wallets"),button("History","m:history")]])
        if result["status"]=="already":return "Already recorded. No duplicate.",section()
        if result["status"]=="overpayment":return "Outstanding changed: "+L.money(result["outstanding"])+". Request cancelled; start again.",section()
        return "Confirmation is stale or unavailable. No entry recorded.",section()
    if stage=="search":
        if action!="text":raise L.Invalid("Type a search term.")
        term=L.clean(str(value),100,True).lower()
        es=[e for e in L.list_entries(c,u) if term in " ".join([e["note"],e["person"],e["category"],e["wallet"],e["kind"]]).lower()]
        G.put(c,u,tid,date,update,r,"done",{})
        return history_result(es,"Search results")
    if stage=="amount" and action=="text":d["amount"]=amount_text(L.amount(value))
    elif stage=="category":
        if action=="category":
            i=int(value)
            if not 0<=i<len(CATEGORIES[k]):raise L.Invalid("Choose a category.")
            d["category"]=CATEGORIES[k][i]
        elif action=="text":d["category"]=L.category(UI.canonical_category(value))
        else:raise L.Invalid("Choose a category.")
    elif stage=="person" and action=="text":d["person"]=L.clean(value,100,True)
    elif stage in {"wallet","destination"}:
        w=L.require_wallet(c,u,value) if action==stage else wallet_from_text(c,u,value) if action=="text" else None
        if w is None or (stage=="destination" and w==d["wallet_id"]):raise L.Invalid("Choose a different valid wallet.")
        d["wallet_id" if stage=="wallet" else "to_wallet"]=w
    elif stage=="due":
        if action=="skip":d["loan_due"]=None
        elif action=="text":
            value=str(value).translate(L.DIGITS)
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value):raise L.Invalid("Use YYYY-MM-DD.")
            d["loan_due"]=L.valid_date(value)
            if d["loan_due"]<L.today():raise L.Invalid("Due date cannot be before today's ledger entry.")
        else:raise L.Invalid("Enter due date or skip.")
    elif stage=="source":
        if action not in {"text","skip"}:raise L.Invalid("Use current form buttons.")
        d["person"]=L.clean(value,100) if action=="text" else ""
    elif stage=="note":
        if action not in {"text","skip"}:raise L.Invalid("Use current form buttons.")
        d["note"]=L.clean(value,300) if action=="text" else ""
    else:raise L.Invalid("Use current form buttons.")
    stage,d=next_stage(c,u,d)
    return put(c,u,tid,date,update,r,stage,d)

def history_text(es,label="Recent entries"):
    if not es:return label+"\nNo entries."
    return label+"\n"+"\n".join(f"#{e['id']} · {e['day']} · {e['kind'].title()} {L.money(e['amount'])} · {e['wallet']} · {(e['person'] or e['note'] or e['category'])[:80]}" for e in es[:10])
def report(c,u,period):
    if period=="today":st=en=L.today()
    elif period=="week":en=L.today();st=(L.now().date()-timedelta(days=6)).isoformat()
    else:st,en=L.month_range()
    s=L.summary(c,u,st,en)
    return f"{period.title()} · {st} to {en}\nIncome: {L.money(s['income'])}\nExpenses: {L.money(s['expenses'])}\nNet: {L.money(s['savings'])}"
def menu_action(c,u,tid,date,update,name):
    if name in KINDS:return start(c,u,tid,date,update,name)
    if name=="home":
        r=G.current(c,u,tid,date)
        if r:G.put(c,u,tid,date,update,r,"cancelled",{})
        return menu()
    if name=="loans":return LB.loans_report(c,u),section([[button("Lend","m:lend"),button("Collect","m:collect")],[button("Borrow","m:borrow"),button("Repay","m:repay")],[button("Due loans","m:due")]])
    if name in P.KEYS:return P.listing(c,u,name)
    if name.startswith(("planadd:","planview:","planedit:","plandelete:","planpause:")):return P.action(c,u,tid,date,update,name)
    if name=="history":return history_result(L.list_entries(c,u))
    if name.startswith("receipt:"):return RC.start(c,u,tid,date,update,name.split(":")[1])
    if name.startswith("entry:"):return details(c,u,M.get_entry(c,u,name.split(":")[1]))
    if name.startswith("edit:"):
        M.require_ready(c,u);bits=name.split(":")
        if len(bits)!=3 or bits[2] not in EDIT_FIELDS:raise L.Invalid("Invalid edit action.")
        e=M.get_entry(c,u,bits[1]);field=bits[2]
        if (field=="to_wallet" and e["kind"]!="transfer") or (field=="loan_due" and e["kind"] not in {"lend","borrow"}):raise L.Invalid("Field unavailable.")
        return put(c,u,tid,date,update,None,"edit_value",{"operation":"entry_edit","target":M.snapshot(e),"field":field})
    if name.startswith("delete:") or name=="undo":
        M.require_ready(c,u);e=L.last_telegram_entry(c,u) if name=="undo" else M.get_entry(c,u,name.split(":")[1])
        if not e:return "No Telegram entry to undo.",section()
        if not M.safe_loan_change(c,u,e,None):raise L.Invalid("Cannot remove a principal with dependent settlements.")
        return put(c,u,tid,date,update,None,"confirm",{"operation":"entry_undo" if name=="undo" else "entry_delete","target":M.snapshot(e)})
    if name=="export":return "Export your own ledger as CSV. Confirm the period.",section([[button("This month","m:csv:month"),button("All records","m:csv:all")]])
    if name in {"csv:month","csv:all"}:
        M.require_ready(c,u);return put(c,u,tid,date,update,None,"confirm",{"operation":"csv_export","period":name.split(":")[1]})
    if name=="search":return put(c,u,tid,date,update,None,"search",{})
    if name=="reports":return "Reports · loans/transfers are not ordinary income or expenses.",section([[button("Today","m:today"),button("7 days","m:week"),button("Month","m:month")],[button("Export CSV","m:export")]])
    if name in {"today","week","month"}:return report(c,u,name),section([[button("Reports","m:reports")]])
    if name=="due":return LB.due_report(c,u),section()
    if name=="schedule" or name.startswith("schedule:"):return SC.action(c,u,tid,date,update,name)
    if name=="language":return "Choose language / ভাষা বেছে নিন",section([[button("বাংলা","m:lang:bn"),button("English","m:lang:en")]])
    if name in {"lang:bn","lang:en"}:return UI.set_locale(c,u,tid,date,name.split(":")[1]),menu()[1]
    if name=="app":return "Open your full PocketLedger dashboard inside Telegram, or in your browser:\n"+site_url(),markup([[web_button()],[website_button()],[menu_button()]])
    if name=="reset":return put(c,u,tid,date,update,None,"confirm",{"operation":"ledger_reset","counts":L.reset_counts(c,u)})
    if name=="help":return LB.HELP+"\n/menu opens the button-first guided menu.\n/app opens the full PocketLedger dashboard inside Telegram.\n/reset starts fresh after confirmation (account and Telegram link stay).",section([[button("Settings","m:settings")]])
    if name=="settings":return "Settings · choose an option below.\nAccount link/unlink, export and delete are on your signed-in website:\n"+site_url(),section([[web_button()],[website_button()],[button("Reminder preferences","m:schedule"),button("Language / ভাষা","m:language")],[button("Help","m:help"),button("↺ Reset ledger","m:reset")]])
    return menu()
def callback(c,u,tid,date,update,data):
    if data.startswith("m:"):return menu_action(c,u,tid,date,update,data[2:])
    if re.fullmatch(r"l[cy]:[A-F0-9]{8}",data):
        return LB.command(c,u,tid,date,update,"/confirmloan" if data[:2]=="lc" else "/cancelloan",data[3:]),section()
    m=re.fullmatch(r"f:([A-F0-9]{12}):(\d{1,10}):([a-z]+)(?::(\d{1,20}))?",data)
    if not m:return "Unknown or expired button. Open the menu.",section()
    token,version,action,value=m.groups();r=G.current(c,u,tid,date,True)
    if not r or token!=r["token"]:return "This form is no longer active.",section()
    if r["stage"]=="done" and action=="confirm":return "Already recorded. No duplicate.",section()
    if int(version)!=r["version"]:return form(c,u,r)
    return advance(c,u,tid,date,update,r,action,value)

def text_input(c,u,tid,date,update,text,aliases):
    low=text.lower().strip()
    if low in {"/history","/export","/undo_confirm"}:return menu_action(c,u,tid,date,update,{"/history":"history","/export":"export","/undo_confirm":"undo"}[low])
    if low=="/menu":return menu_action(c,u,tid,date,update,"home")
    if low=="/reset":return menu_action(c,u,tid,date,update,"reset")
    if low=="/cancel":
        r=G.current(c,u,tid,date)
        return advance(c,u,tid,date,update,r,"cancel") if r else ("No active form.",section())
    r=G.current(c,u,tid,date)
    if r and not text.startswith("/"):
        if L.notified(c,u,f"ui:{update}"):return form(c,u,r)
        if date<int(time.time())-G.TTL:return "This message is too old. Use the current form.",section()
        if r["stage"]=="confirm":return form(c,u,r)
        return advance(c,u,tid,date,update,r,"text",text)
    if low in {"income","expense","loan","transfer","আয়","আয়","খরচ"}:
        return menu_action(c,u,tid,date,update,{"আয়":"income","আয়":"income","খরচ":"expense","loan":"loans"}.get(low,low))
    natural=NL.parse(text,c.select("wallets",[("user_id","eq",u)]))
    if natural:
        kind,initial=natural
        # Settlement without a name ('Loan mitiye dici 200'): fill the person
        # only when exactly one outstanding loan in that direction can match
        # (and covers the amount); otherwise the form asks for the name.
        # The confirm screen always shows the filled name before saving.
        if kind in {"collect","repay"} and "person" not in initial:
            direction="receivable" if kind=="collect" else "payable"
            amount=L.amount(initial["amount"]) if "amount" in initial else None
            candidates=[name for name,d in L.debts(c,u).items() if d[direction]>0 and (amount is None or amount<=d[direction])]
            if len(candidates)==1:initial["person"]=candidates[0]
        return start(c,u,tid,date,update,kind,initial)
    m=re.fullmatch(r"(income|received|expense|spent|khoroch|খরচ|আয়|আয়|জমা)\s+([\d,.]+)(?:\s+(.*))?",text,re.I)
    if m:
        verb,a,desc=m.groups();k="expense" if verb.lower() in {"expense","spent","khoroch","খরচ"} else "income"
        d={"amount":amount_text(L.amount(a))};desc=(desc or "").strip()
        ws=c.select("wallets",[("user_id","eq",u)]);matches=[w for w in ws if L.person_key(desc).endswith(" "+L.person_key(w["name"])) or L.person_key(desc)==L.person_key(w["name"])]
        if matches:
            matches.sort(key=lambda w:len(L.person_key(w["name"])),reverse=True);longest=[w for w in matches if len(L.person_key(w["name"]))==len(L.person_key(matches[0]["name"]))]
            if len(longest)!=1:raise L.Invalid("Wallet name ambiguous; use the guided wallet buttons.")
            w=longest[0];d["wallet_id"]=w["id"];desc=" ".join(desc.split()[:-len(w["name"].split())])
        if "wallet_id" not in d and not NL.wallet_mentioned(desc,ws):
            cash=NL.cash_wallet_id(ws)
            if cash is not None:d["wallet_id"]=cash
        if desc:
            found={aliases[t] for t in re.findall(r"\S+",desc.lower()) if t in aliases and aliases[t] in CATEGORIES[k]}
            if len(found)==1:d["category"]=found.pop()
            d["note"]=desc
        return start(c,u,tid,date,update,k,d)
    natural_transfer=NE.parse_transfer(text,c.select("wallets",[("user_id","eq",u)]))
    if natural_transfer:
        kind,initial=natural_transfer
        return start(c,u,tid,date,update,kind,initial)
    natural_entry=NE.parse(text,c.select("wallets",[("user_id","eq",u)]),aliases)
    if natural_entry:
        kind,initial=natural_entry
        return start(c,u,tid,date,update,kind,initial)
    if re.fullmatch(r"[\d,.]+",text):return "Do you want to record income or expense? Choose a type first.",section([[button("Income","m:income"),button("Expense","m:expense")]])
    return None

def normalize_loan_shortcut(text):
    # Explicit directional words only; no ambiguous "loan 500" guess.
    for alias,k in (("dhar dilam","lend"),("dhar nilam","borrow"),("ferot pelam","collect"),("ferot dilam","repay"),
                    ("ধার দিলাম","lend"),("ধার নিলাম","borrow"),("ফেরত পেলাম","collect"),("ফেরত দিলাম","repay")):
        if text.casefold().startswith(alias+" "):text=k+text[len(alias):];break
    m=re.fullmatch(r"(lend|collect|borrow|repay)\s+([\d,.]+)\s+(.+)",text,re.I)
    if m and not re.match(r"^(to|from|কে|থেকে)\s+",m[3],re.I):
        return f"{m[1]} {m[2]} {'to' if m[1].lower() in {'lend','repay'} else 'from'} {m[3]}"
    return text

def loan_buttons(text):
    m=re.search(r"/confirmloan ([A-F0-9]{8})",text)
    return markup([[button("✓ Confirm","lc:"+m[1]),button("✕ Cancel","ly:"+m[1])],[menu_button()]]) if m else None
