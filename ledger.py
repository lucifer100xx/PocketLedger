"""PocketLedger: integer minor units, tenant-scoped atomic ledger."""
import sqlite3, os, re, secrets, hashlib, hmac, calendar
from contextlib import contextmanager
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path
try: TZ=ZoneInfo("Asia/Dhaka")
except ZoneInfoNotFoundError: TZ=timezone(timedelta(hours=6))
DB=os.getenv("LEDGER_DB","data/pocketledger.sqlite")
KINDS={"income","expense","transfer","lend","collect","borrow","repay","adjust_in","adjust_out"}
CATS={"Food","Transport","Education","Shopping","Bills","Subscriptions","Health","Entertainment","Housing","Family","Business","Freelance","Salary","Gift","Other"}
DEFAULT_WALLETS=[("Cash","cash"),("Bank","bank"),("bKash","mfs"),("Nagad","mfs"),("Rocket","mfs")]
DIGITS=str.maketrans("০১২৩৪৫৬৭৮৯","0123456789")
class Invalid(ValueError): pass
def now(): return datetime.now(TZ)
def today(): return now().date().isoformat()
def amount(v,zero=False):
    try:
        d=Decimal(str(v).translate(DIGITS).replace(",",""))
        if not d.is_finite() or d<0 or (d==0 and not zero) or d>100000000 or d*100!=(d*100).to_integral_value(): raise ValueError()
        return int(d*100)
    except (InvalidOperation,ValueError,TypeError): raise Invalid("Enter a valid BDT amount (up to 2 decimal places).")
def money(v): return f"৳{Decimal(v)/100:,.2f}"
def clean(v,limit=100,required=False):
    if not isinstance(v,str): raise Invalid("Invalid text.")
    v=v.strip()
    if len(v)>limit or (required and not v): raise Invalid("Invalid or missing text.")
    return v
def valid_date(v):
    try: return date.fromisoformat(v).isoformat()
    except (ValueError,TypeError): raise Invalid("Invalid date.")
def pw_hash(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+":"+hashlib.pbkdf2_hmac("sha256",p.encode(),bytes.fromhex(salt),600000).hex()
def pw_check(p,stored):
    try:return hmac.compare_digest(pw_hash(p,stored.split(":")[0]),stored)
    except (ValueError,TypeError):return False
def digest(v):return hashlib.sha256(v.encode()).hexdigest()
@contextmanager
def connect(write=False):
    c=sqlite3.connect(DB,timeout=15,isolation_level=None)
    c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON");c.execute("PRAGMA busy_timeout=15000")
    try:
        if write:c.execute("BEGIN IMMEDIATE")
        yield c
        if write:c.commit()
    except:
        if write:c.rollback()
        raise
    finally:c.close()
def init():
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    with connect() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,password TEXT NOT NULL, telegram_id INTEGER UNIQUE, theme TEXT DEFAULT 'sage', default_wallet INTEGER, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS links(code TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS wallets(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL COLLATE NOCASE,kind TEXT NOT NULL,opening INTEGER NOT NULL DEFAULT 0, UNIQUE(user_id,name), UNIQUE(user_id,id));
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,kind TEXT NOT NULL,amount INTEGER NOT NULL CHECK(amount>0),wallet_id INTEGER NOT NULL,to_wallet INTEGER,category TEXT NOT NULL,note TEXT NOT NULL,person TEXT NOT NULL DEFAULT '',day TEXT NOT NULL,source TEXT NOT NULL,created TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0,ref TEXT, UNIQUE(user_id,ref), FOREIGN KEY(user_id,wallet_id) REFERENCES wallets(user_id,id),FOREIGN KEY(user_id,to_wallet) REFERENCES wallets(user_id,id));
CREATE INDEX IF NOT EXISTS entries_user_day ON entries(user_id,day,deleted);
CREATE TABLE IF NOT EXISTS budgets(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,category TEXT NOT NULL,period TEXT NOT NULL,limit_amount INTEGER NOT NULL,UNIQUE(user_id,category,period));
CREATE TABLE IF NOT EXISTS goals(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,target INTEGER NOT NULL,saved INTEGER NOT NULL DEFAULT 0,due TEXT);
CREATE TABLE IF NOT EXISTS recurring(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,name TEXT NOT NULL,kind TEXT NOT NULL,amount INTEGER NOT NULL,wallet_id INTEGER NOT NULL,category TEXT NOT NULL,due TEXT NOT NULL,interval TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1,FOREIGN KEY(user_id,wallet_id) REFERENCES wallets(user_id,id));
CREATE TABLE IF NOT EXISTS bot_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,key TEXT NOT NULL,PRIMARY KEY(user_id,key));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,action TEXT NOT NULL,entry_id INTEGER,created TEXT NOT NULL);
""")
def create_user(username,password):
    username=clean(username,60,True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,60}",username):raise Invalid("Use 3–60 letters, digits, dot, underscore or hyphen.")
    if not isinstance(password,str) or len(password)<12 or len(password)>256:raise Invalid("Password must be 12–256 characters.")
    ph=pw_hash(password)
    with connect(True) as c:
        try:u=c.execute("INSERT INTO users(username,password,created) VALUES(?,?,?)",(username,ph,now().isoformat())).lastrowid
        except sqlite3.IntegrityError:raise Invalid("Username unavailable.")
        for n,k in DEFAULT_WALLETS:c.execute("INSERT INTO wallets(user_id,name,kind) VALUES(?,?,?)",(u,n,k))
        c.execute("UPDATE users SET default_wallet=(SELECT min(id) FROM wallets WHERE user_id=?) WHERE id=?",(u,u))
        return u
def authenticate(username,password):
    if not isinstance(username,str) or not isinstance(password,str) or len(password)>256:return None
    with connect() as c:r=c.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
    return r["id"] if r and pw_check(password,r["password"]) else None
def profile(c,u):
    r=c.execute("SELECT id,username,telegram_id,theme,default_wallet FROM users WHERE id=?",(u,)).fetchone()
    if not r:raise Invalid("Unknown user.")
    return dict(r)
def wallets(c,u):
    q="""SELECT w.*,w.opening+COALESCE((SELECT sum(CASE WHEN e.kind IN ('income','borrow','collect','adjust_in') AND e.wallet_id=w.id THEN e.amount WHEN e.kind IN ('expense','transfer','lend','repay','adjust_out') AND e.wallet_id=w.id THEN -e.amount ELSE 0 END + CASE WHEN e.kind='transfer' AND e.to_wallet=w.id THEN e.amount ELSE 0 END) FROM entries e WHERE e.user_id=w.user_id AND e.deleted=0 AND (e.wallet_id=w.id OR e.to_wallet=w.id)),0) balance FROM wallets w WHERE w.user_id=? ORDER BY w.id"""
    return [dict(r) for r in c.execute(q,(u,))]
def require_wallet(c,u,v):
    try:v=int(v)
    except (TypeError,ValueError):raise Invalid("Choose an account.")
    r=c.execute("SELECT id FROM wallets WHERE id=? AND user_id=?",(v,u)).fetchone()
    if not r:raise Invalid("Unknown account.")
    return v
def category(v):return clean(v or "Other",60,True)
def entry_values(c,u,p):
    k=p.get("kind")
    if k not in KINDS:raise Invalid("Unknown transaction type.")
    a=amount(p.get("amount"));w=require_wallet(c,u,p.get("wallet_id"));to=None
    if k=="transfer":
        to=require_wallet(c,u,p.get("to_wallet"))
        if w==to:raise Invalid("Transfer accounts must differ.")
    day=valid_date(p.get("day") or today())
    if day>today():raise Invalid("Future entries belong in recurring reminders.")
    person=clean(p.get("person",""),100)
    if k in {"lend","collect","borrow","repay"} and not person:raise Invalid("Enter a person.")
    return (k,a,w,to,category(p.get("category")),clean(p.get("note",""),300),person,day)
def audit(c,u,action,e=None):c.execute("INSERT INTO audit(user_id,action,entry_id,created) VALUES(?,?,?,?)",(u,action,e,now().isoformat()))
def add_entry(c,u,p,source="web",ref=None):
    if ref:
        found=c.execute("SELECT id FROM entries WHERE user_id=? AND ref=?",(u,ref)).fetchone()
        if found:return found["id"],False
    vals=entry_values(c,u,p)
    e=c.execute("INSERT INTO entries(user_id,kind,amount,wallet_id,to_wallet,category,note,person,day,source,created,ref) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(u,*vals,source,now().isoformat(),ref)).lastrowid
    audit(c,u,"add",e)
    return e,True
def edit_entry(c,u,e,p):
    vals=entry_values(c,u,p)
    n=c.execute("UPDATE entries SET kind=?,amount=?,wallet_id=?,to_wallet=?,category=?,note=?,person=?,day=? WHERE user_id=? AND id=? AND deleted=0",(*vals,u,e)).rowcount
    if not n:raise Invalid("Entry not found.")
    audit(c,u,"edit",e)
def delete_entry(c,u,e):
    n=c.execute("UPDATE entries SET deleted=1 WHERE user_id=? AND id=? AND deleted=0",(u,e)).rowcount
    if not n:raise Invalid("Entry not found.")
    audit(c,u,"delete",e)
def list_entries(c,u,start="0001-01-01",end="9999-12-31"):
    return [dict(r) for r in c.execute("""SELECT e.*,w.name wallet,t.name destination FROM entries e JOIN wallets w ON w.id=e.wallet_id AND w.user_id=e.user_id LEFT JOIN wallets t ON t.id=e.to_wallet AND t.user_id=e.user_id WHERE e.user_id=? AND e.deleted=0 AND e.day BETWEEN ? AND ? ORDER BY e.day DESC,e.id DESC""",(u,start,end))]
def summary(c,u,start,end):
    es=list_entries(c,u,start,end)
    income=sum(v["amount"] for v in es if v["kind"]=="income");expenses=sum(v["amount"] for v in es if v["kind"]=="expense")
    cats={};sources={};days={}
    for e in es:
        a=e["amount"];k=e["kind"]
        if k=="expense":cats[e["category"]]=cats.get(e["category"],0)+a
        if k=="income":
            key=e["person"] or e["category"];sources[key]=sources.get(key,0)+a
        if k in {"income","expense"}:
            days.setdefault(e["day"],{"income":0,"expense":0})[k]+=a
    return dict(income=income,expenses=expenses,savings=income-expenses,categories=cats,sources=sources,days=days)
def month_range(month=None):
    try:
        d=date.fromisoformat((month or today()[:7])+"-01")
    except (ValueError,TypeError):raise Invalid("Invalid month.")
    return d.isoformat(),d.replace(day=calendar.monthrange(d.year,d.month)[1]).isoformat()
def debts(c,u):
    out={}
    for e in list_entries(c,u):
        k=e["kind"];p=e["person"]
        if k not in {"lend","collect","borrow","repay"}:continue
        a=e["amount"];v=out.setdefault(p,{"receivable":0,"payable":0})
        if k in {"lend","collect"}:v["receivable"]+=a*(1 if k=="lend" else -1)
        else:v["payable"]+=a*(1 if k=="borrow" else -1)
    return out
def budgets(c,u,month=None):
    st,en=month_range(month);m=summary(c,u,st,en);d=summary(c,u,today(),today())
    out=[]
    for row in c.execute("SELECT * FROM budgets WHERE user_id=? ORDER BY period,category",(u,)):
        r=dict(row);s=d if r["period"]=="daily" else m;r["spent"]=s["expenses"] if r["category"]=="All" else s["categories"].get(r["category"],0);out.append(r)
    return out
def state(c,u,month=None):
    st,en=month_range(month)
    return {"profile":profile(c,u),"wallets":wallets(c,u),"entries":list_entries(c,u,st,en),"summary":summary(c,u,st,en),"budgets":budgets(c,u,month),"goals":[dict(r) for r in c.execute("SELECT * FROM goals WHERE user_id=? ORDER BY id",(u,))],"recurring":[dict(r) for r in c.execute("SELECT * FROM recurring WHERE user_id=? ORDER BY due",(u,))],"debts":debts(c,u),"today":today()}
def add_wallet(c,u,p):
    name=clean(p.get("name"),60,True);kind=p.get("kind")
    if kind not in {"cash","bank","mfs","other"}:raise Invalid("Invalid wallet type.")
    try:return c.execute("INSERT INTO wallets(user_id,name,kind,opening) VALUES(?,?,?,?)",(u,name,kind,amount(p.get("opening",0),True))).lastrowid
    except sqlite3.IntegrityError:raise Invalid("Wallet name already exists.")
def update_wallet(c,u,w,p):
    w=require_wallet(c,u,w);name=clean(p.get("name"),60,True);kind=p.get("kind")
    if kind not in {"cash","bank","mfs","other"}:raise Invalid("Invalid wallet type.")
    try:c.execute("UPDATE wallets SET name=?,kind=? WHERE user_id=? AND id=?",(name,kind,u,w))
    except sqlite3.IntegrityError:raise Invalid("Wallet name already exists.")
def reconcile(c,u,w,actual):
    w=require_wallet(c,u,w);actual=amount(actual,True);existing=next(x["balance"] for x in wallets(c,u) if x["id"]==w);delta=actual-existing
    if delta==0:return
    add_entry(c,u,{"kind":"adjust_in" if delta>0 else "adjust_out","amount":str(Decimal(abs(delta))/100),"wallet_id":w,"category":"Balance adjustment","note":"Reconciliation"})
def save_budget(c,u,p):
    period=p.get("period")
    if period not in {"daily","monthly"}:raise Invalid("Invalid period.")
    c.execute("INSERT INTO budgets(user_id,category,period,limit_amount) VALUES(?,?,?,?) ON CONFLICT(user_id,category,period) DO UPDATE SET limit_amount=excluded.limit_amount",(u,category(p.get("category")),period,amount(p.get("limit_amount"))))
def save_goal(c,u,p,i=None):
    v=(clean(p.get("name"),60,True),amount(p.get("target")),amount(p.get("saved",0),True),valid_date(p["due"]) if p.get("due") else None)
    if i is None:c.execute("INSERT INTO goals(user_id,name,target,saved,due) VALUES(?,?,?,?,?)",(u,*v))
    elif not c.execute("UPDATE goals SET name=?,target=?,saved=?,due=? WHERE user_id=? AND id=?",(*v,u,i)).rowcount:raise Invalid("Goal not found.")
def save_recurring(c,u,p,i=None):
    k=p.get("kind");interval=p.get("interval")
    if k not in {"income","expense"} or interval not in {"weekly","monthly","yearly"}:raise Invalid("Invalid recurring type.")
    v=(clean(p.get("name"),60,True),k,amount(p.get("amount")),require_wallet(c,u,p.get("wallet_id")),category(p.get("category")),valid_date(p.get("due")),interval)
    if i is None:c.execute("INSERT INTO recurring(user_id,name,kind,amount,wallet_id,category,due,interval) VALUES(?,?,?,?,?,?,?,?)",(u,*v))
    elif not c.execute("UPDATE recurring SET name=?,kind=?,amount=?,wallet_id=?,category=?,due=?,interval=? WHERE user_id=? AND id=?",(*v,u,i)).rowcount:raise Invalid("Recurring item not found.")
def next_due(d,interval):
    d=date.fromisoformat(d)
    if interval=="weekly":return (d+timedelta(days=7)).isoformat()
    m=d.month+(12 if interval=="yearly" else 1);y=d.year+(m-1)//12;m=(m-1)%12+1
    return date(y,m,min(d.day,calendar.monthrange(y,m)[1])).isoformat()
def pay_recurring(c,u,i):
    r=c.execute("SELECT * FROM recurring WHERE id=? AND user_id=? AND active=1",(i,u)).fetchone()
    if not r:raise Invalid("Recurring item not found.")
    if r["due"]>today():raise Invalid("Not due yet.")
    add_entry(c,u,{"kind":r["kind"],"amount":str(Decimal(r["amount"])/100),"wallet_id":r["wallet_id"],"category":r["category"],"note":r["name"],"day":r["due"]},"recurring",f"recurring:{i}:{r['due']}")
    c.execute("UPDATE recurring SET due=? WHERE user_id=? AND id=?",(next_due(r["due"],r["interval"]),u,i))
def link_code(c,u):
    code=secrets.token_urlsafe(24)
    c.execute("DELETE FROM links WHERE user_id=? OR expires<?",(u,int(now().timestamp())))
    c.execute("INSERT INTO links(code,user_id,expires) VALUES(?,?,?)",(digest(code),u,int(now().timestamp())+600))
    return code
def redeem(c,telegram_id,code):
    row=c.execute("SELECT user_id FROM links WHERE code=? AND expires>=?",(digest(code),int(now().timestamp()))).fetchone()
    if not row:raise Invalid("Link expired or invalid. Generate a new one in your website.")
    u=row["user_id"]
    existing=c.execute("SELECT id FROM users WHERE telegram_id=?",(telegram_id,)).fetchone()
    if existing and existing["id"]!=u:raise Invalid("Telegram already linked to another account.")
    current=profile(c,u)["telegram_id"]
    if current and current!=telegram_id:raise Invalid("Unlink existing Telegram in the website first.")
    c.execute("UPDATE users SET telegram_id=? WHERE id=?",(telegram_id,u));c.execute("DELETE FROM links WHERE user_id=?",(u,));return u
