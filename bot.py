"""Telegram bot: long-polling worker locally, webhook in production (server.py). No messages processed until securely linked."""
import json, os, re, urllib.request, urllib.error, time
from decimal import Decimal
import ledger as L
import loans_bot as LB
import guided_bot as GB
import store as S
import ui_locale as UI
ALIASES={"food":"Food","lunch":"Food","dinner":"Food","breakfast":"Food","khawa":"Food","khabar":"Food","খাবার":"Food","খাওয়া":"Food","riksha":"Transport","rickshaw":"Transport","bus":"Transport","uber":"Transport","transport":"Transport","রিকশা":"Transport","ভাড়া":"Transport","study":"Education","education":"Education","book":"Education","university":"Education","shopping":"Shopping","bill":"Bills","internet":"Bills","subscription":"Subscriptions","medicine":"Health","health":"Health","rent":"Housing","salary":"Salary","freelance":"Freelance","business":"Business","baba":"Family","ma":"Family","maa":"Family","mother":"Family","father":"Family","বাবা":"Family","মা":"Family","gift":"Gift"}
def parse(c,u,text):
    text=text.translate(L.DIGITS).strip().replace("−","-")
    if LB.is_loan(text):return LB.parse(c,u,text)
    ws=L.wallets(c,u); byname={w["name"].casefold():w["id"] for w in ws}
    default=L.profile(c,u)["default_wallet"]
    names=sorted(byname,key=len,reverse=True)
    m=re.fullmatch(r"(?:transfer|ট্রান্সফার)\s+([\d,.]+)\s+(.+?)\s+(?:to|থেকে)\s+(.+)",text,re.I)
    if m:
        a,src,dst=m.groups();src=byname.get(src.casefold());dst=byname.get(dst.casefold())
        if not src or not dst:raise L.Invalid("Use transfer 500 cash to nagad, with your account names.")
        return {"kind":"transfer","amount":a,"wallet_id":src,"to_wallet":dst,"category":"Transfer","note":"Own wallet transfer"}
    m=re.fullmatch(r"([+-])\s*([\d,.]+)(?:\s+(.*))?",text)
    if not m:raise L.Invalid("Examples: +500 from baba | -100 food bkash | transfer 500 cash to nagad\n"+LB.EXAMPLES)
    sign,a,desc=m.groups();desc=(desc or "").strip();w=default
    for name in names:
        if desc.casefold().endswith(" "+name):
            w=byname[name];desc=desc[:-len(name)].strip();break
        if desc.casefold()==name:w=byname[name];desc="";break
    person=re.sub(r"^(from|থেকে)\s+","",desc,flags=re.I) if sign=="+" else ""
    cat=next((ALIASES[t] for t in re.findall(r"\S+",desc.casefold()) if t in ALIASES),"Other")
    return {"kind":"income" if sign=="+" else "expense","amount":a,"wallet_id":w,"category":cat,"note":desc,"person":person}
def report(c,u,period):
    if period=="today":s=L.summary(c,u,L.today(),L.today())
    else:s=L.summary(c,u,*L.month_range())
    return f"{period.title()}\nIncome: {L.money(s['income'])}\nExpense: {L.money(s['expenses'])}\nNet: {L.money(s['savings'])}"
def _private(chat,sender):
    return (isinstance(chat,dict) and isinstance(sender,dict) and chat.get("type")=="private" and type(sender.get("id")) is int
            and chat.get("id")==sender["id"] and sender["id"]>0)

def message_date(update):
    return ((update.get("callback_query") or {}).get("message") or update.get("message") or {}).get("date")

def callback_handle(update):
    q=update.get("callback_query") or {}
    if not isinstance(q,dict):return None
    msg=q.get("message") or {}
    if not isinstance(msg,dict):return None
    chat=msg.get("chat") or {}
    sender=q.get("from") or {};data=q.get("data");date=msg.get("date");qid=q.get("id")
    if (not _private(chat,sender) or type(date) is not int or not isinstance(qid,str) or not qid or len(qid)>128
        or not isinstance(data,str) or len(data.encode("utf-8","surrogatepass"))>64 or type(update.get("update_id")) is not int or update["update_id"]<0):
        return None
    tid=sender["id"]
    with L.connect(True) as c:
        u=L.user_by_telegram(c,tid,date)
        if not u:return tid,"Open your own PocketLedger website and securely link Telegram before using buttons.",None,GB.markup([[GB.web_button()],[GB.website_button()]])
        if not L.rate(c,"tg-command:"+str(tid),60,60):return tid,"Too many requests. Please wait a minute.",u
        try:
            result=GB.callback(c,u,tid,date,update["update_id"],data)
            return (tid,result[0],u,*result[1:])
        except (L.Invalid,ValueError) as e:
            text=str(e) if isinstance(e,L.Invalid) else "Invalid or stale button. Open the menu."
            return tid,text,u,GB.section()
        except S.StoreError:
            return tid,"Something went wrong on our side. Open the menu and check your ledger before trying again.",u,GB.section()

def _handle(update):
    if update.get("callback_query"):return callback_handle(update)
    msg=update.get("message") or {};chat=msg.get("chat") or {};sender=msg.get("from") or {}
    if chat.get("type")!="private" or type(sender.get("id")) is not int or chat.get("id")!=sender["id"] or sender["id"]<=0:return None
    if type(update.get("update_id")) is not int or update["update_id"]<0:return None
    tid=sender["id"];text=msg.get("text");message_date=msg.get("date")
    if type(message_date) is not int:return None
    photos=msg.get("photo")
    if isinstance(photos,list) and photos and len(photos)<=20:
        import guided_receipts as RC
        with L.connect(True) as c:
            u=L.user_by_telegram(c,tid,message_date)
            if not u:return tid,"Link your own PocketLedger account first."
            if not L.rate(c,"tg-command:"+str(tid),60,60):return tid,"Too many requests. Wait a minute.",u
            try:
                result=RC.photo(c,u,tid,message_date,update["update_id"],photos)
                return (tid,result[0],u,*result[1:])
            except L.Invalid as e:return tid,str(e),u,GB.section()
    if not isinstance(text,str) or len(text)>1000:return None
    text=text.strip().translate(L.DIGITS);bits=text.split(maxsplit=1);cmd=bits[0].split("@")[0].lower() if bits else ""
    arg=bits[1] if len(bits)>1 else ""
    with L.connect(True) as c:
        if cmd in {"/start","/link"} and len(bits)==2:
            if not L.rate(c,"tg-link:"+str(tid),10,600):return tid,"Too many link attempts. Try again later."
            try:
                confirmation=L.redeem(c,tid,bits[1])
                return tid,"Confirm your own Telegram on the PocketLedger website. Go to Telegram bot → Confirm connection and paste this code:\n"+confirmation+"\nNo ledger access is granted until you confirm. Never share this code with anybody."
            except L.Invalid as e:return tid,str(e)
        u=L.user_by_telegram(c,tid,message_date)
        site=os.getenv("PUBLIC_ORIGIN","https://pocketledger.zerostudio.tech").rstrip("/")
        if not u:return tid,"Welcome to PocketLedger!\n1. Tap Open PocketLedger App below and create your own account or sign in.\n2. Open Telegram bot → Generate secure link → Open Telegram.\n3. Confirm the code here on your signed-in website.\nOne bot, your own private ledger. No bank/MFS login needed.",None,GB.markup([[GB.web_button()],[GB.website_button()]])
        if not L.rate(c,"tg-command:"+str(tid),60,60):return tid,"Too many requests. Please wait a minute."
        try:
            if cmd in {"/start","/menu"}:
                title,keys=GB.menu_action(c,u,tid,message_date,update["update_id"],"home")
                return tid,title,u,keys
            if cmd=="/reset":
                title,keys=GB.menu_action(c,u,tid,message_date,update["update_id"],"reset")
                return tid,title,u,keys
            if cmd=="/settings":
                title,keys=GB.menu_action(c,u,tid,message_date,update["update_id"],"settings")
                return tid,title,u,keys
            if cmd=="/language":
                title,keys=GB.menu_action(c,u,tid,message_date,update["update_id"],"language")
                return tid,title,u,keys
            if cmd in {"/app","/web","/website","/dashboard"}:
                title,keys=GB.menu_action(c,u,tid,message_date,update["update_id"],"app")
                return tid,title,u,keys
            if cmd=="/help":return tid,LB.HELP+"\n/menu opens the button-first guided menu.\n/app opens the full PocketLedger dashboard inside Telegram.\n/reset starts fresh after confirmation (account and Telegram link stay).",u,GB.section()
            if cmd in {"/balance","/wallets"}:
                ws=L.wallets(c,u);return tid,"\n".join([*(f"{w['name']}: {L.money(w['balance'])}" for w in ws),f"Total: {L.money(sum(w['balance'] for w in ws))}"]),u,GB.section()
            if cmd in {"/today","/month"}:return tid,report(c,u,cmd[1:]),u,GB.section()
            reply=LB.command(c,u,tid,message_date,update["update_id"],cmd,arg)
            if reply is not None:return tid,reply,u
            if cmd=="/undo":
                ref=f"undo:{update['update_id']}"
                result=L.undo_telegram(c,u,ref)
                return tid,{"already":"Already handled.","none":"No Telegram entry to undo.","done":"Last Telegram entry undone.",
                    "blocked":"Cannot undo this principal while a related settlement depends on it. Review settlements on the website first.",
                    "busy":"Your ledger is busy. Try /undo again."}[result],u
            guided=GB.text_input(c,u,tid,message_date,update["update_id"],text,ALIASES)
            if guided is not None:return tid,guided[0],u,guided[1]
            if cmd in {"/lend","/collect","/borrow","/repay"}:text=cmd[1:]+" "+arg
            text=GB.normalize_loan_shortcut(text)
            p=parse(c,u,text)
            if p["kind"] in L.LOAN_KINDS:
                result=L.stage_loan(c,u,tid,message_date,f"tgloan:{update['update_id']}",p)
                reply=LB.result_text(c,u,result)
                return tid,reply,u,GB.loan_buttons(reply) or GB.section()
            e,fresh=L.add_entry(c,u,p,"telegram",f"tg:{update['update_id']}")
            if not fresh:return tid,"Already recorded.",u
            ws=L.wallets(c,u);w=next(w for w in ws if w["id"]==p["wallet_id"]);reply=f"Saved {p['kind']}: {L.money(L.amount(p['amount']))} · {p['category']}\n{w['name']}: {L.money(w['balance'])}\nTotal: {L.money(sum(w['balance'] for w in ws))}"
            if p["kind"]=="expense":
                for b in L.budgets(c,u):
                    if b["spent"]>=b["limit_amount"]*.8 and b["category"] in {"All",p["category"]}:
                        reply+=f"\nBudget alert: {b['category']} {b['period']} {b['spent']*100//b['limit_amount']}% used."
            return tid,reply,u
        except L.Invalid as e:return tid,str(e),u
        except S.StoreError:
            return tid,"Something went wrong on our side. Open the menu and check your ledger before trying again.",u,GB.section()
def handle(update):
    result=_handle(update)
    if not result:return result
    lang="en"
    if len(result)>=3 and type(result[2]) is int:
        try:
            with L.connect() as c:lang=UI.locale(c,result[2],result[0],message_date(update))
        except Exception:lang="en"  # Presentation lookup must not suppress an already committed reply.
    else:
        sender=((update.get("callback_query") or {}).get("from") or (update.get("message") or {}).get("from") or {})
        if isinstance(sender,dict) and str(sender.get("language_code","")).lower().startswith("bn"):lang="bn"
    # Menu button sobsomoy: linked user-er prottek reply-te Main menu thakbe.
    if len(result)>=3 and type(result[2]) is int:
        mark=result[3] if len(result)>3 else None
        result=(result[0],result[1],result[2],GB.with_menu(mark),*result[4:])
    return UI.localize(result,lang)

def deliverable(result, message_date=None):
    if not result:return False
    if len(result)==2 or result[2] is None:return True
    with L.connect() as c:return L.user_by_telegram(c,result[0],message_date)==result[2]

def api(token,method,payload):
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/"+method,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=40) as r:result=json.load(r)
    if not result.get("ok"):raise RuntimeError("Telegram API error")
    return result["result"]
def api_document(token,chat_id,document):
    """Send bytes directly to the linked private Telegram chat, never a public URL."""
    import secrets
    filename=document.get("filename");data=document.get("data")
    if not isinstance(filename,str) or not re.fullmatch(r"pocketledger-(month|all)\.csv",filename) or not isinstance(data,bytes) or len(data)>2_000_000:
        raise RuntimeError("Invalid private export")
    boundary="PocketLedger-"+secrets.token_hex(16)
    body=(f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{int(chat_id)}\r\n'
          f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{filename}"\r\nContent-Type: text/csv\r\n\r\n').encode()+data+f"\r\n--{boundary}--\r\n".encode()
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/sendDocument",data=body,headers={"Content-Type":"multipart/form-data; boundary="+boundary})
    with urllib.request.urlopen(req,timeout=40) as r:result=json.load(r)
    if not result.get("ok"):raise RuntimeError("Telegram export delivery failed")
    return result["result"]

def send_result(token,update,result):
    if not deliverable(result,message_date(update)):return False
    if update.get("callback_query"):
        try:api(token,"answerCallbackQuery",{"callback_query_id":update["callback_query"]["id"]})
        except Exception:pass  # An expired callback acknowledgement must not hide a saved ledger response.
    if update.get("callback_query") and not deliverable(result,message_date(update)):return False
    payload={"chat_id":result[0],"text":result[1]}
    if len(result)>3 and result[3]:payload["reply_markup"]=result[3]
    if len(result)>4 and result[4]:api_document(token,result[0],result[4])
    api(token,"sendMessage",payload)
    return True

def daily(token):
    if os.getenv("TELEGRAM_SCHEDULE_ENABLED","0")!="1":return
    import guided_schedules as SC
    return SC.run_batch(lambda tid,msg:api(token,"sendMessage",{"chat_id":tid,"text":msg,"reply_markup":GB.section()}))
def run():
    token=os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:raise SystemExit("Set TELEGRAM_BOT_TOKEN in the environment.")
    L.init()
    with L.connect() as c:v=L.bot_state_get(c,'offset');offset=int(v) if v else 0
    while True:
        try:
            for update in api(token,"getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message","callback_query"]}):
                result=handle(update)
                send_result(token,update,result)
                offset=update["update_id"]+1
                with L.connect(True) as c:L.bot_state_set(c,'offset',offset)
            daily(token)
        except (OSError,RuntimeError,ValueError):
            print("Telegram connection or response error; retrying.",flush=True);time.sleep(5)
if __name__=="__main__":run()
