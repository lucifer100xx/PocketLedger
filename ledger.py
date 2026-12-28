"""PocketLedger: integer minor units, tenant-scoped atomic ledger.

Storage is local SQLite by default and Supabase Postgres in production
(see store.py). Every query is scoped by user_id.
"""
import os, re, secrets, hashlib, hmac, calendar, time
from contextlib import contextmanager
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import store as _store
from store import Conflict  # noqa: F401

try: TZ = ZoneInfo("Asia/Dhaka")
except ZoneInfoNotFoundError: TZ = timezone(timedelta(hours=6))
DB = os.getenv("LEDGER_DB", "data/pocketledger.sqlite")
LOAN_KINDS = {"lend", "collect", "borrow", "repay"}
LOAN_TTL = 600
KINDS = {"income", "expense", "transfer", "lend", "collect", "borrow", "repay", "adjust_in", "adjust_out"}
DEFAULT_WALLETS = [("Cash", "cash"), ("Bank", "bank"), ("bKash", "mfs"), ("Nagad", "mfs"), ("Rocket", "mfs")]
DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

class Invalid(ValueError): pass

def now(): return datetime.now(TZ)
def today(): return now().date().isoformat()

def amount(v, zero=False):
    try:
        d = Decimal(str(v).translate(DIGITS).replace(",", ""))
        if not d.is_finite() or d < 0 or (d == 0 and not zero) or d > 100000000 or d * 100 != (d * 100).to_integral_value():
            raise ValueError()
        return int(d * 100)
    except (InvalidOperation, ValueError, TypeError):
        raise Invalid("Enter a valid BDT amount (up to 2 decimal places).")

def money(v): return f"৳{Decimal(v)/100:,.2f}"

def clean(v, limit=100, required=False):
    if not isinstance(v, str): raise Invalid("Invalid text.")
    v = v.strip()
    if len(v) > limit or (required and not v): raise Invalid("Invalid or missing text.")
    return v

def valid_date(v):
    try: return date.fromisoformat(v).isoformat()
    except (ValueError, TypeError): raise Invalid("Invalid date.")

def pw_hash(p, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256", p.encode(), bytes.fromhex(salt), 600000).hex()

def pw_check(p, stored):
    try: return hmac.compare_digest(pw_hash(p, stored.split(":")[0]), stored)
    except (ValueError, TypeError): return False

def digest(v): return hashlib.sha256(v.encode()).hexdigest()

@contextmanager
def connect(write=False):
    with _store.connect(DB, write) as c:
        yield c

def init(): _store.init(DB)
def backend(): return "supabase" if _store.supabase_configured() else "sqlite"

def create_user(username, password, mode="cli"):
    username = clean(username, 60, True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,60}", username):
        raise Invalid("Use 3-60 letters, digits, dot, underscore or hyphen.")
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise Invalid("Password must be 12-256 characters.")
    ph = pw_hash(password)
    with connect(True) as c:
        if mode not in ("cli","owner","public"): raise Invalid("Invalid registration.")
        if isinstance(c, _store.SupabaseStore):
            try: u = c.rpc("create_account", {"p_username":username,"p_password":ph,"p_created":now().isoformat(),"p_mode":mode})
            except Conflict: raise Invalid("Username unavailable.")
            if not u: raise Invalid("Registration is not available.")
            return u
        if mode=="owner" and count_users(c) or mode=="public" and not count_users(c): raise Invalid("Registration is not available.")
        try:
            user = c.insert("users", {"username": username, "password": ph, "theme": "pocketbook", "created": now().isoformat()})
        except Conflict:
            raise Invalid("Username unavailable.")
        u = user["id"]
        try:
            first = None
            for n, k in DEFAULT_WALLETS:
                w = c.insert("wallets", {"user_id": u, "name": n, "kind": k, "opening": 0})
                first = first or w["id"]
            c.update("users", [("id", "eq", u)], {"default_wallet": first})
        except Exception:
            c.delete("users", [("id", "eq", u)])
            raise
        return u

def authenticate_credential(username, password):
    if not isinstance(username, str) or not isinstance(password, str) or len(username)>60 or len(password) > 256:
        return None
    with connect() as c:
        rows = c.select("users", [("username", "ilike_exact", username.strip())], limit=1)
    r = rows[0] if rows else None
    valid = pw_check(password, r["password"] if r else ("00"*16)+":"+("00"*32))
    return (r["id"],r["password"]) if r and valid else None

def authenticate(username,password):
    result=authenticate_credential(username,password)
    return result[0] if result else None

def count_users(c): return len(c.select("users", limit=2))

def public_ready(c):
    return bool(c.rpc("public_ready", {})) if isinstance(c, _store.SupabaseStore) else count_users(c)>0

def rate(c, key, maximum, period):
    t=int(time.time()); key=digest(str(key))
    if isinstance(c, _store.SupabaseStore):
        return bool(c.rpc("rate", {"p_key":key,"p_max":maximum,"p_period":period,"p_now":t}))
    c.conn.execute("DELETE FROM rate_limits WHERE expires<=? AND key IN (SELECT key FROM rate_limits WHERE expires<=? LIMIT 100)",(t,t))
    c.conn.execute("INSERT INTO rate_limits VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET attempts=CASE WHEN expires<=? THEN 1 ELSE min(attempts+1,?) END,expires=CASE WHEN expires<=? THEN excluded.expires ELSE expires END",(key,t+period,t,maximum+1,t))
    return c.select("rate_limits",[("key","eq",key)])[0]["attempts"]<=maximum


def profile(c, u):
    rows = c.select("users", [("id", "eq", u)], limit=1)
    if not rows: raise Invalid("Unknown user.")
    r = rows[0]
    return {k: r.get(k) for k in ("id", "username", "telegram_id", "theme", "default_wallet")}

def change_password(c, u, current, new):
    rows = c.select("users", [("id", "eq", u)], limit=1)
    if not rows or not isinstance(current, str) or not pw_check(current, rows[0]["password"]):
        raise Invalid("Current password is wrong.")
    if not isinstance(new, str) or len(new) < 12 or len(new) > 256:
        raise Invalid("Password must be 12-256 characters.")
    c.update("users", [("id", "eq", u)], {"password": pw_hash(new)})

def create_session(c, u, ttl, expected_password=None):
    t=secrets.token_urlsafe(32);epoch=int(time.time())
    if isinstance(c,_store.SupabaseStore):
        if not c.rpc("issue_session",{"p_user":u,"p_expected":expected_password,"p_token":digest(t),"p_expires":epoch+ttl,"p_now":epoch}):raise Invalid("Credentials changed. Sign in again.")
    else:
        if expected_password is not None and not c.select("users",[("id","eq",u),("password","eq",expected_password)],limit=1):raise Invalid("Credentials changed. Sign in again.")
        c.delete("sessions",[("expires","lt",epoch)])
        c.insert("sessions",{"token":digest(t),"user_id":u,"expires":epoch+ttl})
    return t

def session_user(c, token):
    if not token: return None
    rows = c.select("sessions", [("token", "eq", digest(token)), ("expires", "gt", int(time.time()))], limit=1)
    return rows[0]["user_id"] if rows else None

def delete_session(c, token): c.delete("sessions", [("token", "eq", digest(token))])

def delete_other_sessions(c, u, keep_token):
    for s in c.select("sessions", [("user_id", "eq", u)]):
        if s["token"] != digest(keep_token):
            c.delete("sessions", [("token", "eq", s["token"])])

def wallets(c, u):
    ws = c.select("wallets", [("user_id", "eq", u)], order=[("id", False)])
    entries = c.select("entries", [("user_id", "eq", u), ("deleted", "eq", 0)])
    for w in ws:
        bal = w["opening"]
        for e in entries:
            if e["wallet_id"] == w["id"]:
                bal += e["amount"] if e["kind"] in ("income", "borrow", "collect", "adjust_in") else -e["amount"]
            if e["kind"] == "transfer" and e.get("to_wallet") == w["id"]:
                bal += e["amount"]
        w["balance"] = bal
    return ws

def require_wallet(c, u, v):
    try: v = int(v)
    except (TypeError, ValueError): raise Invalid("Choose an account.")
    if not c.select("wallets", [("id", "eq", v), ("user_id", "eq", u)], limit=1):
        raise Invalid("Unknown account.")
    return v

def add_wallet(c, u, p):
    name = clean(p.get("name"), 60, True); kind = p.get("kind")
    if kind not in {"cash", "bank", "mfs", "other"}: raise Invalid("Invalid wallet type.")
    if any(w["name"].casefold() == name.casefold() for w in c.select("wallets", [("user_id", "eq", u)])):
        raise Invalid("Wallet name already exists.")
    try:
        return c.insert("wallets", {"user_id": u, "name": name, "kind": kind, "opening": amount(p.get("opening", 0), True)})["id"]
    except Conflict:
        raise Invalid("Wallet name already exists.")

def update_wallet(c, u, w, p):
    w = require_wallet(c, u, w)
    name = clean(p.get("name"), 60, True); kind = p.get("kind")
    if kind not in {"cash", "bank", "mfs", "other"}: raise Invalid("Invalid wallet type.")
    if any(x["id"] != w and x["name"].casefold() == name.casefold() for x in c.select("wallets", [("user_id", "eq", u)])):
        raise Invalid("Wallet name already exists.")
    try:
        c.update("wallets", [("id", "eq", w), ("user_id", "eq", u)], {"name": name, "kind": kind})
    except Conflict:
        raise Invalid("Wallet name already exists.")

def reconcile(c, u, w, actual):
    w = require_wallet(c, u, w); actual = amount(actual, True)
    existing = next(x["balance"] for x in wallets(c, u) if x["id"] == w)
    delta = actual - existing
    if delta == 0: return
    add_entry(c, u, {"kind": "adjust_in" if delta > 0 else "adjust_out", "amount": str(Decimal(abs(delta)) / 100), "wallet_id": w, "category": "Balance adjustment", "note": "Reconciliation"})

def category(v): return clean(v or "Other", 60, True)

def loan_schema_ready(c,u):
    if not isinstance(c,_store.SupabaseStore):return True
    rows=c.select("users",[("id","eq",u)],limit=1)
    return bool(rows and "loan_reminders" in rows[0])

def require_loan_schema(c,u):
    if not loan_schema_ready(c,u):
        raise Invalid("Loan confirmations and due dates require the PocketLedger Telegram-loans database migration. Existing balances are unchanged.")

def entry_values(c, u, p):
    k = p.get("kind")
    if k not in KINDS: raise Invalid("Unknown transaction type.")
    a = amount(p.get("amount")); w = require_wallet(c, u, p.get("wallet_id")); to = None
    if k == "transfer":
        to = require_wallet(c, u, p.get("to_wallet"))
        if w == to: raise Invalid("Transfer accounts must differ.")
    day = valid_date(p.get("day") or today())
    if day > today(): raise Invalid("Future entries belong in recurring reminders.")
    person = clean(p.get("person", ""), 100)
    if k in LOAN_KINDS:
        person = " ".join(person.split())
        if not person: raise Invalid("Enter a person.")
    loan_due = valid_date(p["loan_due"]) if p.get("loan_due") else None
    if loan_due and k not in {"lend","borrow"}: raise Invalid("A due date belongs to lending or borrowing, not a settlement.")
    if loan_due and loan_due < day: raise Invalid("Loan due date cannot be before the entry date.")
    if loan_due: require_loan_schema(c,u)
    return {"kind": k, "amount": a, "wallet_id": w, "to_wallet": to, "category": category(p.get("category")), "note": clean(p.get("note", ""), 300), "person": person, "day": day, "loan_due": loan_due}

def audit(c, u, action, e=None):
    c.insert("audit", {"user_id": u, "action": action, "entry_id": e, "created": now().isoformat()})

def add_entry(c, u, p, source="web", ref=None):
    if ref:
        found = c.select("entries", [("user_id", "eq", u), ("ref", "eq", ref)], limit=1)
        if found: return found[0]["id"], False
    values=entry_values(c,u,p)
    # Avoid writing a newly added column for ordinary undated records until the
    # operator applies the additive production migration.
    if values["loan_due"] is None:values.pop("loan_due")
    row = {"user_id": u, **values, "source": source, "created": now().isoformat(), "deleted": 0, "ref": ref}
    try:
        e = c.insert("entries", row)["id"]
    except Conflict:
        if ref:
            found = c.select("entries", [("user_id", "eq", u), ("ref", "eq", ref)], limit=1)
            if found: return found[0]["id"], False
        raise
    audit(c, u, "add", e)
    return e, True

def edit_entry(c, u, e, p):
    values=entry_values(c,u,p)
    filters=[("id","eq",e),("user_id","eq",u),("deleted","eq",0)]
    if values["loan_due"] is None and isinstance(c,_store.SupabaseStore) and not loan_schema_ready(c,u):
        values.pop("loan_due")
    rows = c.update("entries", filters, values)
    if not rows: raise Invalid("Entry not found.")
    audit(c, u, "edit", e)

def delete_entry(c, u, e):
    rows = c.update("entries", [("id", "eq", e), ("user_id", "eq", u), ("deleted", "eq", 0)], {"deleted": 1})
    if not rows: raise Invalid("Entry not found.")
    audit(c, u, "delete", e)

def list_entries(c, u, start="0001-01-01", end="9999-12-31"):
    rows = c.select("entries", [("user_id", "eq", u), ("deleted", "eq", 0), ("day", "gte", start), ("day", "lte", end)], order=[("day", True), ("id", True)])
    names = {w["id"]: w["name"] for w in c.select("wallets", [("user_id", "eq", u)])}
    for e in rows:
        e["wallet"] = names.get(e["wallet_id"], "")
        e["destination"] = names.get(e.get("to_wallet"))
    return rows

def summary(c, u, start, end):
    es = list_entries(c, u, start, end)
    income = sum(v["amount"] for v in es if v["kind"] == "income")
    expenses = sum(v["amount"] for v in es if v["kind"] == "expense")
    cats, sources, days = {}, {}, {}
    for e in es:
        a, k = e["amount"], e["kind"]
        if k == "expense": cats[e["category"]] = cats.get(e["category"], 0) + a
        if k == "income":
            key = e["person"] or e["category"]; sources[key] = sources.get(key, 0) + a
        if k in {"income", "expense"}:
            days.setdefault(e["day"], {"income": 0, "expense": 0})[k] += a
    return dict(income=income, expenses=expenses, savings=income - expenses, categories=cats, sources=sources, days=days)

def month_range(month=None):
    try: d = date.fromisoformat((month or today()[:7]) + "-01")
    except (ValueError, TypeError): raise Invalid("Invalid month.")
    return d.isoformat(), d.replace(day=calendar.monthrange(d.year, d.month)[1]).isoformat()

def person_key(person): return " ".join(person.split()).lower()

def loan_entries(c, u, person=None):
    rows = c.select("entries", [("user_id","eq",u),("deleted","eq",0),("kind","in",sorted(LOAN_KINDS))],
                    order=[("day",False),("id",False)])
    names = {w["id"]: w["name"] for w in c.select("wallets",[("user_id","eq",u)])}
    for e in rows: e["wallet"] = names.get(e["wallet_id"],"")
    return [e for e in rows if person is None or person_key(e["person"]) == person_key(person)]

def debts(c, u):
    # Case/spacing matching without rewriting history. Settlement amounts are
    # allocated FIFO to original principal entries separately in both directions.
    grouped = {}
    for e in loan_entries(c,u):
        grouped.setdefault(person_key(e["person"]),{"name":" ".join(e["person"].split()),"entries":[]})["entries"].append(e)
    out={}
    for g in grouped.values():
        d={}
        for principal,settlement,direction in (("lend","collect","receivable"),("borrow","repay","payable")):
            originals=[e for e in g["entries"] if e["kind"]==principal]
            total=sum(e["amount"] for e in originals)
            paid=sum(e["amount"] for e in g["entries"] if e["kind"]==settlement)
            d[direction]=total-paid;d[principal+"_total"]=total;d[settlement+"_total"]=paid
            credit=paid;items=[]
            for e in originals:
                allocated=min(credit,e["amount"]);credit-=allocated;remaining=e["amount"]-allocated
                if remaining>0 and e.get("loan_due"):
                    items.append({"id":e["id"],"due":e["loan_due"],"remaining":remaining,"direction":direction})
            d[direction+"_due_items"]=items
            d["overdue_"+direction]=sum(i["remaining"] for i in items if i["due"]<today())
        d["due_items"]=sorted(d["receivable_due_items"]+d["payable_due_items"],key=lambda i:(i["due"],i["id"]))
        d["next_due"]=d["due_items"][0]["due"] if d["due_items"] else None
        out[g["name"]]=d
    return out

def debt_for(c,u,person):
    return next((d for name,d in debts(c,u).items() if person_key(name)==person_key(person)),None)

def loan_status(d, direction):
    principal,settlement=("lend","collect") if direction=="receivable" else ("borrow","repay")
    remaining=d[direction]
    if remaining<0:return "Needs review (excess settlement)"
    if remaining==0:return "Settled" if d[principal+"_total"] else "None"
    if d["overdue_"+direction]>0:return "Overdue · partially settled" if d[settlement+"_total"] else "Overdue"
    return "Partially settled" if d[settlement+"_total"] else "Open"

def due_loans(c,u):
    return [(name,i) for name,d in debts(c,u).items() for i in d["due_items"] if i["due"]<=today()]

def outstanding(c,u,person,kind):
    direction="receivable" if kind in {"collect","lend"} else "payable"
    row=debt_for(c,u,person)
    return max(0,row[direction] if row else 0)

def _telegram_binding(c,u,tid,message_date):
    rows=c.select("users",[("id","eq",u),("telegram_id","eq",tid)],limit=1)
    if not rows or message_date<rows[0].get("telegram_linked_at",0):return None
    return rows[0]

def stage_loan(c,u,tid,message_date,ref,p):
    t=int(time.time())
    if message_date<t-LOAN_TTL or message_date>t+60:return {"status":"stale"}
    # Preserve the original command day even if a retry crosses Dhaka midnight.
    values=entry_values(c,u,{**p,"day":datetime.fromtimestamp(message_date,TZ).date().isoformat()})
    if not values["loan_due"]:require_loan_schema(c,u)
    if values["kind"] not in LOAN_KINDS:raise Invalid("Invalid loan command.")
    for _ in range(3):
        code=secrets.token_hex(4).upper()
        if isinstance(c,_store.SupabaseStore):
            try:return c.rpc("stage_loan",{"p_user":u,"p_telegram":tid,"p_message_date":message_date,
                "p_ref":ref,"p_code":code,"p_kind":values["kind"],"p_amount":values["amount"],
                "p_wallet":values["wallet_id"],"p_person":values["person"],"p_day":values["day"],
                "p_due":values["loan_due"],"p_now":t})
            except Conflict:continue
        binding=_telegram_binding(c,u,tid,message_date)
        if not binding:return {"status":"unlinked"}
        existing=c.select("telegram_loan_drafts",[("user_id","eq",u),("ref","eq",ref)],limit=1)
        if existing:
            d=existing[0]
            if d["status"]=="pending" and d["expires"]<=t:
                c.update("telegram_loan_drafts",[("user_id","eq",u),("id","eq",d["id"])],{"status":"expired"});d["status"]="expired"
            return {"status":d["status"],"draft":d}
        if values["kind"] in {"collect","repay"}:
            available=outstanding(c,u,values["person"],values["kind"])
            if values["amount"]>available:return {"status":"overpayment","outstanding":available}
        c.conn.execute("DELETE FROM telegram_loan_drafts WHERE user_id=? AND created<?",(u,t-30*86400))
        try:
            d=c.insert("telegram_loan_drafts",{"user_id":u,"ref":ref,"code":code,"telegram_id":tid,
                "linked_at":binding.get("telegram_linked_at",0),"kind":values["kind"],"amount":values["amount"],
                "wallet_id":values["wallet_id"],"person":values["person"],"day":values["day"],"loan_due":values["loan_due"],
                "created":t,"expires":t+LOAN_TTL,"status":"pending"})
            return {"status":"pending","draft":d}
        except Conflict:continue
    raise Invalid("Unable to create confirmation. Send the loan command again.")

def _loan_draft(c,u,tid,message_date,code):
    binding=_telegram_binding(c,u,tid,message_date)
    if not binding:return None
    rows=c.select("telegram_loan_drafts",[("user_id","eq",u),("code","eq",code),("telegram_id","eq",tid),
        ("linked_at","eq",binding.get("telegram_linked_at",0))],limit=1)
    return rows[0] if rows else None

def confirm_loan(c,u,tid,message_date,code):
    t=int(time.time())
    if message_date<t-LOAN_TTL or message_date>t+60:return {"status":"stale"}
    if isinstance(c,_store.SupabaseStore):
        require_loan_schema(c,u)
        return c.rpc("confirm_loan",{"p_user":u,"p_telegram":tid,"p_message_date":message_date,"p_code":code,
                                    "p_now":t,"p_created":now().isoformat()})
    d=_loan_draft(c,u,tid,message_date,code)
    if not d:return {"status":"invalid"}
    if d["status"]!="pending":return {"status":d["status"]}
    if d["expires"]<=t:
        c.update("telegram_loan_drafts",[("id","eq",d["id"]),("user_id","eq",u)],{"status":"expired"})
        return {"status":"expired"}
    if d["kind"] in {"collect","repay"}:
        available=outstanding(c,u,d["person"],d["kind"])
        if d["amount"]>available:
            c.update("telegram_loan_drafts",[("id","eq",d["id"]),("user_id","eq",u)],{"status":"cancelled"})
            return {"status":"overpayment","outstanding":available}
    p={"kind":d["kind"],"amount":str(Decimal(d["amount"])/100),"wallet_id":d["wallet_id"],"category":"Loans",
       "person":d["person"],"note":d["kind"].title()+" · "+d["person"],"day":d["day"],"loan_due":d["loan_due"]}
    eid,fresh=add_entry(c,u,p,"telegram",d["ref"])
    c.update("telegram_loan_drafts",[("id","eq",d["id"]),("user_id","eq",u)],{"status":"confirmed","entry_id":eid})
    return {"status":"saved" if fresh else "confirmed","draft":d}

def cancel_loan(c,u,tid,message_date,code):
    t=int(time.time())
    if message_date<t-LOAN_TTL or message_date>t+60:return {"status":"stale"}
    if isinstance(c,_store.SupabaseStore):
        require_loan_schema(c,u)
        return c.rpc("cancel_loan",{"p_user":u,"p_telegram":tid,"p_message_date":message_date,"p_code":code,"p_now":t})
    d=_loan_draft(c,u,tid,message_date,code)
    if not d:return {"status":"invalid"}
    if d["status"]!="pending":return {"status":d["status"]}
    status="expired" if d["expires"]<=t else "cancelled"
    c.update("telegram_loan_drafts",[("id","eq",d["id"]),("user_id","eq",u)],{"status":status})
    return {"status":status}

def loan_reminders(c,u,tid,enabled=None):
    filters=[("id","eq",u),("telegram_id","eq",tid)]
    if enabled is not None:
        require_loan_schema(c,u)
        c.update("users",filters,{"loan_reminders":int(enabled)})
    rows=c.select("users",filters,limit=1)
    return bool(rows and rows[0].get("loan_reminders",0))

def budgets(c, u, month=None):
    st, en = month_range(month); m = summary(c, u, st, en); d = summary(c, u, today(), today())
    out = []
    for row in c.select("budgets", [("user_id", "eq", u)], order=[("period", False), ("category", False)]):
        s = d if row["period"] == "daily" else m
        row["spent"] = s["expenses"] if row["category"] == "All" else s["categories"].get(row["category"], 0)
        out.append(row)
    return out

def save_budget(c, u, p):
    period = p.get("period")
    if period not in {"daily", "monthly"}: raise Invalid("Invalid period.")
    c.upsert("budgets", {"user_id": u, "category": category(p.get("category")), "period": period, "limit_amount": amount(p.get("limit_amount"))}, ["user_id", "category", "period"])

def save_goal(c, u, p, i=None):
    row = {"name": clean(p.get("name"), 60, True), "target": amount(p.get("target")), "saved": amount(p.get("saved", 0), True), "due": valid_date(p["due"]) if p.get("due") else None}
    if i is None: c.insert("goals", {"user_id": u, **row})
    elif not c.update("goals", [("id", "eq", int(i)), ("user_id", "eq", u)], row): raise Invalid("Goal not found.")

def save_recurring(c, u, p, i=None):
    k, interval = p.get("kind"), p.get("interval")
    if k not in {"income", "expense"} or interval not in {"weekly", "monthly", "yearly"}: raise Invalid("Invalid recurring type.")
    row = {"name": clean(p.get("name"), 60, True), "kind": k, "amount": amount(p.get("amount")), "wallet_id": require_wallet(c, u, p.get("wallet_id")), "category": category(p.get("category")), "due": valid_date(p.get("due")), "interval": interval, "active": 1}
    if i is None: c.insert("recurring", {"user_id": u, **row})
    elif not c.update("recurring", [("id", "eq", int(i)), ("user_id", "eq", u)], row): raise Invalid("Recurring item not found.")

def next_due(d, interval):
    d = date.fromisoformat(d)
    if interval == "weekly": return (d + timedelta(days=7)).isoformat()
    m = d.month + (12 if interval == "yearly" else 1); y = d.year + (m - 1) // 12; m = (m - 1) % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()

def pay_recurring(c, u, i):
    rows = c.select("recurring", [("id", "eq", int(i)), ("user_id", "eq", u), ("active", "eq", 1)], limit=1)
    if not rows: raise Invalid("Recurring item not found.")
    r = rows[0]
    if r["due"] > today(): raise Invalid("Not due yet.")
    add_entry(c, u, {"kind": r["kind"], "amount": str(Decimal(r["amount"]) / 100), "wallet_id": r["wallet_id"], "category": r["category"], "note": r["name"], "day": r["due"]}, "recurring", f"recurring:{i}:{r['due']}")
    c.update("recurring", [("id", "eq", int(i)), ("user_id", "eq", u)], {"due": next_due(r["due"], r["interval"])})

def delete_record(c, u, table, i):
    if table not in {"budgets", "goals", "recurring"}: raise Invalid("Unknown record.")
    c.delete(table, [("user_id", "eq", u), ("id", "eq", int(i))])

def state(c, u, month=None):
    st, en = month_range(month)
    return {"profile": profile(c, u), "wallets": wallets(c, u), "entries": list_entries(c, u, st, en), "summary": summary(c, u, st, en), "budgets": budgets(c, u, month), "goals": c.select("goals", [("user_id", "eq", u)], order=[("id", False)]), "recurring": c.select("recurring", [("user_id", "eq", u)], order=[("due", False)]), "debts": debts(c, u), "today": today()}

def link_code(c, u):
    code = secrets.token_urlsafe(24); t=int(time.time())
    if isinstance(c, _store.SupabaseStore):
        ok=c.rpc("new_link", {"p_user":u,"p_code":digest(code),"p_expires":t+600,"p_now":t})
        if not ok: raise Invalid("Unlink existing Telegram before creating a new link.")
    else:
        if profile(c,u)["telegram_id"]: raise Invalid("Unlink existing Telegram before creating a new link.")
        c.delete("links", [("user_id", "eq", u)])
        c.delete("links", [("expires", "lt", t)])
        c.insert("links", {"code": digest(code), "user_id": u, "expires": t + 600})
    return code

def redeem(c, telegram_id, code):
    # First step claims the token; it NEVER grants access to financial records.
    if not isinstance(code,str) or not re.fullmatch(r"[A-Za-z0-9_-]{32}",code) or type(telegram_id) is not int or not 0<telegram_id<2**63:
        raise Invalid("Link expired or invalid. Generate a new one on the website.")
    confirmation=secrets.token_urlsafe(9);t=int(time.time())
    if isinstance(c, _store.SupabaseStore):
        ok=c.rpc("claim_link", {"p_code":digest(code),"p_telegram":telegram_id,"p_confirmation":digest(confirmation),"p_now":t})
        if not ok: raise Invalid("Link unavailable or Telegram already linked. Generate a new link on the website.")
    else:
        rows=c.select("links",[("code","eq",digest(code)),("expires","gt",t),("claimed_telegram_id","is",None)],limit=1)
        if not rows: raise Invalid("Link expired or invalid. Generate a new one on the website.")
        u=rows[0]["user_id"]
        if user_by_telegram(c,telegram_id) or profile(c,u)["telegram_id"]:
            raise Invalid("Unlink existing Telegram first.")
        if not c.update("links",[("code","eq",digest(code)),("claimed_telegram_id","is",None)],{"claimed_telegram_id":telegram_id,"confirmation_hash":digest(confirmation)}):
            raise Invalid("Link expired or invalid.")
    return confirmation

def confirm_link(c,u,confirmation):
    if not isinstance(confirmation,str) or not re.fullmatch(r"[A-Za-z0-9_-]{12}",confirmation):
        raise Invalid("Enter the confirmation code from your own private Telegram chat.")
    t=int(time.time())
    if isinstance(c,_store.SupabaseStore):
        if not c.rpc("confirm_link", {"p_user":u,"p_confirmation":digest(confirmation),"p_now":t}):
            raise Invalid("Confirmation unavailable. Generate a new link.")
    else:
        rows=c.select("links",[("user_id","eq",u),("confirmation_hash","eq",digest(confirmation)),("expires","gt",t)],limit=1)
        if not rows or not rows[0]["claimed_telegram_id"]: raise Invalid("Confirmation unavailable. Generate a new link.")
        tid=rows[0]["claimed_telegram_id"]
        if profile(c,u)["telegram_id"] or user_by_telegram(c,tid): raise Invalid("Telegram already linked.")
        try:c.update("users",[("id","eq",u),("telegram_id","is",None)],{"telegram_id":tid,"telegram_linked_at":t})
        except Conflict:raise Invalid("Telegram already linked.")
        c.delete("links",[("user_id","eq",u)])
    return True

def user_by_telegram(c, telegram_id, message_date=None):
    rows = c.select("users", [("telegram_id", "eq", telegram_id)], limit=1)
    if not rows:return None
    if message_date is not None and message_date<rows[0].get("telegram_linked_at",0):return None
    return rows[0]["id"]

def telegram_unlink(c, u):
    if isinstance(c,_store.SupabaseStore):
        c.rpc("unlink",{"p_user":u})
    else:
        c.update("users", [("id", "eq", u)], {"telegram_id": None,"telegram_linked_at":0})
        c.delete("links", [("user_id", "eq", u)])

def make_recovery(c,u,current):
    rec=c.select("users",[("id","eq",u)],limit=1)
    if not rec or not isinstance(current,str) or len(current)>256 or not pw_check(current,rec[0]["password"]):raise Invalid("Current password is wrong.")
    code=secrets.token_urlsafe(32)
    c.update("users",[("id","eq",u)],{"recovery_hash":digest(code)})
    return code

def reset_password(username,recovery,new):
    if not isinstance(username,str) or not re.fullmatch(r"[A-Za-z0-9_.-]{3,60}",username) or not isinstance(recovery,str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}",recovery):
        raise Invalid("Invalid recovery details.")
    if not isinstance(new,str) or not 12<=len(new)<=256:raise Invalid("Password must be 12-256 characters.")
    password=pw_hash(new)
    with connect(True) as c:
        if isinstance(c,_store.SupabaseStore):
            if not c.rpc("reset_password",{"p_username":username,"p_recovery":digest(recovery),"p_password":password}):raise Invalid("Invalid recovery details.")
        else:
            rows=c.select("users",[("username","ilike_exact",username),("recovery_hash","eq",digest(recovery))],limit=1)
            if not rows:raise Invalid("Invalid recovery details.")
            u=rows[0]["id"]
            c.update("users",[("id","eq",u)],{"password":password,"recovery_hash":None})
            c.delete("sessions",[("user_id","eq",u)])
            telegram_unlink(c,u)

def delete_account(c,u,password):
    rows=c.select("users",[("id","eq",u)],limit=1)
    if not rows or not isinstance(password,str) or len(password)>256 or not pw_check(password,rows[0]["password"]):raise Invalid("Current password is wrong.")
    c.delete("users",[("id","eq",u)])


def reset_counts(c, u):
    """Counts shown before a fresh-start reset; scoped to one account."""
    rows = c.select("users", [("id", "eq", u)], limit=1)
    if not rows: raise Invalid("Unknown user.")
    user = rows[0]
    # Select only key columns: counting must never download receipt
    # image data or full entry rows just to show the warning screen.
    return {
        "entries": len(c.select("entries", [("user_id", "eq", u)], columns=("id",))),
        "receipts": len(c.select("receipts", [("user_id", "eq", u)], columns=("entry_id",))) if "receipt_version" in user else 0,
        "budgets": len(c.select("budgets", [("user_id", "eq", u)], columns=("id",))),
        "goals": len(c.select("goals", [("user_id", "eq", u)], columns=("id",))),
        "recurring": len(c.select("recurring", [("user_id", "eq", u)], columns=("id",))),
    }

def reset_ledger(c, u, expected=None):
    """Start fresh without deleting the account or Telegram link.

    Removes this account's entries, receipts, budgets, goals, recurring
    templates, pending loan drafts and audit rows, returns every wallet
    opening balance to zero, and restores the Bangla Pocketbook default.
    Wallets, password/recovery, sessions, language and the Telegram link stay.
    Notifications are kept so an old Telegram update cannot replay into the
    fresh ledger. The preview counts must still match, so a record added
    after the warning screen is never silently swept into the reset.
    """
    counts = reset_counts(c, u)
    if expected is not None and counts != expected:
        raise Invalid("Ledger changed since preview. Open reset again and review the new counts.")
    user = c.select("users", [("id", "eq", u)], limit=1)[0]
    if "receipt_version" in user:
        c.delete("receipts", [("user_id", "eq", u)])
    if "loan_reminders" in user:
        c.delete("telegram_loan_drafts", [("user_id", "eq", u)])
    for table in ("recurring", "budgets", "goals", "entries", "audit"):
        c.delete(table, [("user_id", "eq", u)])
    c.update("wallets", [("user_id", "eq", u)], {"opening": 0})
    changes = {"theme": "pocketbook"}
    if "loan_reminders" in user: changes["loan_reminders"] = 0
    if "telegram_schedule" in user: changes["telegram_schedule"] = "{}"
    c.update("users", [("id", "eq", u)], changes)
    return counts

def due_recurring(c, u):
    return c.select("recurring", [("user_id", "eq", u), ("due", "lte", today()), ("active", "eq", 1)], order=[("due", False)])

def last_telegram_entry(c, u):
    rows = c.select("entries", [("user_id", "eq", u), ("deleted", "eq", 0), ("source", "eq", "telegram")], order=[("id", True)], limit=1)
    return rows[0] if rows else None

def undo_telegram(c,u,ref):
    if isinstance(c,_store.SupabaseStore):return c.rpc("undo_telegram",{"p_user":u,"p_ref":ref,"p_created":now().isoformat()})
    if notified(c,u,ref):return "already"
    row=last_telegram_entry(c,u)
    mark_notified(c,u,ref)
    if not row:return "none"
    if row["kind"] in {"lend","borrow"} and row["amount"]>outstanding(c,u,row["person"],row["kind"]):return "blocked"
    delete_entry(c,u,row["id"])
    return "done"

def notified(c, u, key):
    return bool(c.select("notifications", [("user_id", "eq", u), ("key", "eq", key)], limit=1))

def mark_notified(c, u, key): return c.insert_ignore("notifications", {"user_id": u, "key": key})

def telegram_users(c):
    return [(r["id"], r["telegram_id"]) for r in c.select("users") if r.get("telegram_id")]

def bot_state_get(c, key):
    rows = c.select("bot_state", [("key", "eq", key)], limit=1)
    return rows[0]["value"] if rows else None

def bot_state_set(c, key, value): c.upsert("bot_state", {"key": key, "value": str(value)}, ["key"])
