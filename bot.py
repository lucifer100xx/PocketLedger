"""Telegram long polling worker; no messages processed until securely linked."""
import json, os, re, urllib.request, urllib.error, time
from decimal import Decimal
import ledger as L
ALIASES={"food":"Food","lunch":"Food","dinner":"Food","breakfast":"Food","khawa":"Food","khabar":"Food","খাবার":"Food","খাওয়া":"Food","riksha":"Transport","rickshaw":"Transport","bus":"Transport","uber":"Transport","transport":"Transport","রিকশা":"Transport","ভাড়া":"Transport","study":"Education","education":"Education","book":"Education","university":"Education","shopping":"Shopping","bill":"Bills","internet":"Bills","subscription":"Subscriptions","medicine":"Health","health":"Health","rent":"Housing","salary":"Salary","freelance":"Freelance","business":"Business","baba":"Family","ma":"Family","maa":"Family","mother":"Family","father":"Family","বাবা":"Family","মা":"Family","gift":"Gift"}
def parse(c,u,text):
    text=text.translate(L.DIGITS).strip().replace("−","-")
    ws=L.wallets(c,u); byname={w["name"].casefold():w["id"] for w in ws}
    default=L.profile(c,u)["default_wallet"]
    names=sorted(byname,key=len,reverse=True)
    m=re.fullmatch(r"(?:transfer|ট্রান্সফার)\s+([\d,.]+)\s+(.+?)\s+(?:to|থেকে)\s+(.+)",text,re.I)
    if m:
        a,src,dst=m.groups();src=byname.get(src.casefold());dst=byname.get(dst.casefold())
        if not src or not dst:raise L.Invalid("Use transfer 500 cash to nagad, with your account names.")
        return {"kind":"transfer","amount":a,"wallet_id":src,"to_wallet":dst,"category":"Transfer","note":"Own wallet transfer"}
    m=re.fullmatch(r"([+-])\s*([\d,.]+)(?:\s+(.*))?",text)
    if not m:raise L.Invalid("Examples: +500 from baba | -100 food bkash | transfer 500 cash to nagad")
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
def handle(update):
    msg=update.get("message") or {};chat=msg.get("chat") or {};sender=msg.get("from") or {}
    if chat.get("type")!="private" or not isinstance(sender.get("id"),int):return None
    tid=sender["id"];text=msg.get("text")
    if not isinstance(text,str) or len(text)>1000:return None
    text=text.strip();bits=text.split(maxsplit=1);cmd=bits[0].split("@")[0].lower() if bits else ""
    with L.connect(True) as c:
        if cmd in {"/start","/link"} and len(bits)==2:
            try:L.redeem(c,tid,bits[1]);return tid,"Linked securely! Try +500 from baba or -100 food. /help for more."
            except L.Invalid as e:return tid,str(e)
        r=c.execute("SELECT id FROM users WHERE telegram_id=?",(tid,)).fetchone()
        if not r:return tid,"Open your PocketLedger website, sign in, choose Connect Telegram, then use its one-time link."
        u=r["id"]
        try:
            if cmd in {"/start","/help"}:return tid,"+500 from baba | -100 food bkash | transfer 500 cash to nagad\n/balance /today /month /undo /wallets /due\nOnly your linked account is accessible."
            if cmd in {"/balance","/wallets"}:
                ws=L.wallets(c,u);return tid,"\n".join([*(f"{w['name']}: {L.money(w['balance'])}" for w in ws),f"Total: {L.money(sum(w['balance'] for w in ws))}"])
            if cmd in {"/today","/month"}:return tid,report(c,u,cmd[1:])
            if cmd=="/due":
                rr=c.execute("SELECT name,due,amount FROM recurring WHERE user_id=? AND due<=? AND active=1 ORDER BY due",(u,L.today())).fetchall()
                return tid,"\n".join(f"{r['name']}: {L.money(r['amount'])} · {r['due']}" for r in rr) or "No due recurring items."
            if cmd=="/undo":
                ref=f"undo:{update['update_id']}"
                if c.execute("SELECT 1 FROM notifications WHERE user_id=? AND key=?",(u,ref)).fetchone():return tid,"Already handled."
                row=c.execute("SELECT id FROM entries WHERE user_id=? AND deleted=0 AND source='telegram' ORDER BY id DESC LIMIT 1",(u,)).fetchone()
                if not row:return tid,"No Telegram entry to undo."
                L.delete_entry(c,u,row["id"]);c.execute("INSERT INTO notifications VALUES(?,?)",(u,ref));return tid,"Last Telegram entry undone."
            p=parse(c,u,text);e,fresh=L.add_entry(c,u,p,"telegram",f"tg:{update['update_id']}")
            if not fresh:return tid,"Already recorded."
            ws=L.wallets(c,u);w=next(w for w in ws if w["id"]==p["wallet_id"]);reply=f"Saved {p['kind']}: {L.money(L.amount(p['amount']))} · {p['category']}\n{w['name']}: {L.money(w['balance'])}\nTotal: {L.money(sum(w['balance'] for w in ws))}"
            if p["kind"]=="expense":
                for b in L.budgets(c,u):
                    if b["spent"]>=b["limit_amount"]*.8 and b["category"] in {"All",p["category"]}:
                        reply+=f"\nBudget alert: {b['category']} {b['period']} {b['spent']*100//b['limit_amount']}% used."
            return tid,reply
        except L.Invalid as e:return tid,str(e)
def api(token,method,payload):
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/"+method,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=40) as r:result=json.load(r)
    if not result.get("ok"):raise RuntimeError("Telegram API error")
    return result["result"]
def daily(token):
    if L.now().hour<21:return
    with L.connect() as c:users=c.execute("SELECT id,telegram_id FROM users WHERE telegram_id IS NOT NULL").fetchall()
    for u,tid in users:
        key="daily:"+L.today()
        with L.connect() as c:
            if c.execute("SELECT 1 FROM notifications WHERE user_id=? AND key=?",(u,key)).fetchone():continue
            msg=report(c,u,"today")
            dues=c.execute("SELECT name,due FROM recurring WHERE user_id=? AND due<=? AND active=1",(u,L.today())).fetchall()
            if dues:msg+="\nDue: "+", ".join(r["name"] for r in dues)
        api(token,"sendMessage",{"chat_id":tid,"text":msg})
        with L.connect(True) as c:c.execute("INSERT OR IGNORE INTO notifications VALUES(?,?)",(u,key))
def run():
    token=os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:raise SystemExit("Set TELEGRAM_BOT_TOKEN in the environment.")
    L.init()
    with L.connect() as c:r=c.execute("SELECT value FROM bot_state WHERE key='offset'").fetchone();offset=int(r[0]) if r else 0
    while True:
        try:
            for update in api(token,"getUpdates",{"offset":offset,"timeout":25,"allowed_updates":["message"]}):
                result=handle(update)
                if result:api(token,"sendMessage",{"chat_id":result[0],"text":result[1]})
                offset=update["update_id"]+1
                with L.connect(True) as c:c.execute("INSERT INTO bot_state VALUES('offset',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(str(offset),))
            daily(token)
        except (OSError,RuntimeError,ValueError):
            print("Telegram connection or response error; retrying.",flush=True);time.sleep(5)
if __name__=="__main__":run()
