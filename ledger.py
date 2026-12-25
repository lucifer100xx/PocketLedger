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

def create_user(username, password):
    username = clean(username, 60, True)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,60}", username):
        raise Invalid("Use 3-60 letters, digits, dot, underscore or hyphen.")
    if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
        raise Invalid("Password must be 12-256 characters.")
    ph = pw_hash(password)
    with connect(True) as c:
        try:
            user = c.insert("users", {"username": username, "password": ph, "theme": "sage", "created": now().isoformat()})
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

def authenticate(username, password):
    if not isinstance(username, str) or not isinstance(password, str) or len(password) > 256:
        return None
    with connect() as c:
        rows = c.select("users", [("username", "ilike_exact", username.strip())], limit=1)
    r = rows[0] if rows else None
    return r["id"] if r and pw_check(password, r["password"]) else None

def count_users(c): return len(c.select("users", limit=2))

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

def create_session(c, u, ttl):
    t = secrets.token_urlsafe(32)
    c.delete("sessions", [("expires", "lt", int(time.time()))])
    c.insert("sessions", {"token": digest(t), "user_id": u, "expires": int(time.time()) + ttl})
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
    if k in {"lend", "collect", "borrow", "repay"} and not person: raise Invalid("Enter a person.")
    return {"kind": k, "amount": a, "wallet_id": w, "to_wallet": to, "category": category(p.get("category")), "note": clean(p.get("note", ""), 300), "person": person, "day": day}

def audit(c, u, action, e=None):
    c.insert("audit", {"user_id": u, "action": action, "entry_id": e, "created": now().isoformat()})

def add_entry(c, u, p, source="web", ref=None):
    if ref:
        found = c.select("entries", [("user_id", "eq", u), ("ref", "eq", ref)], limit=1)
        if found: return found[0]["id"], False
    row = {"user_id": u, **entry_values(c, u, p), "source": source, "created": now().isoformat(), "deleted": 0, "ref": ref}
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
    rows = c.update("entries", [("id", "eq", e), ("user_id", "eq", u), ("deleted", "eq", 0)], entry_values(c, u, p))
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

def debts(c, u):
    out = {}
    for e in list_entries(c, u):
        k, p = e["kind"], e["person"]
        if k not in {"lend", "collect", "borrow", "repay"}: continue
        a = e["amount"]; v = out.setdefault(p, {"receivable": 0, "payable": 0})
        if k in {"lend", "collect"}: v["receivable"] += a * (1 if k == "lend" else -1)
        else: v["payable"] += a * (1 if k == "borrow" else -1)
    return out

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
    code = secrets.token_urlsafe(24)
    c.delete("links", [("user_id", "eq", u)])
    c.delete("links", [("expires", "lt", int(now().timestamp()))])
    c.insert("links", {"code": digest(code), "user_id": u, "expires": int(now().timestamp()) + 600})
    return code

def redeem(c, telegram_id, code):
    rows = c.select("links", [("code", "eq", digest(code)), ("expires", "gte", int(now().timestamp()))], limit=1)
    if not rows: raise Invalid("Link expired or invalid. Generate a new one in your website.")
    u = rows[0]["user_id"]
    existing = c.select("users", [("telegram_id", "eq", telegram_id)], limit=1)
    if existing and existing[0]["id"] != u: raise Invalid("Telegram already linked to another account.")
    current = profile(c, u)["telegram_id"]
    if current and current != telegram_id: raise Invalid("Unlink existing Telegram in the website first.")
    c.update("users", [("id", "eq", u)], {"telegram_id": telegram_id})
    c.delete("links", [("user_id", "eq", u)])
    return u

def user_by_telegram(c, telegram_id):
    rows = c.select("users", [("telegram_id", "eq", telegram_id)], limit=1)
    return rows[0]["id"] if rows else None

def telegram_unlink(c, u):
    c.update("users", [("id", "eq", u)], {"telegram_id": None})
    c.delete("links", [("user_id", "eq", u)])

def due_recurring(c, u):
    return c.select("recurring", [("user_id", "eq", u), ("due", "lte", today()), ("active", "eq", 1)], order=[("due", False)])

def last_telegram_entry(c, u):
    rows = c.select("entries", [("user_id", "eq", u), ("deleted", "eq", 0), ("source", "eq", "telegram")], order=[("id", True)], limit=1)
    return rows[0] if rows else None

def notified(c, u, key):
    return bool(c.select("notifications", [("user_id", "eq", u), ("key", "eq", key)], limit=1))

def mark_notified(c, u, key): c.insert_ignore("notifications", {"user_id": u, "key": key})

def telegram_users(c):
    return [(r["id"], r["telegram_id"]) for r in c.select("users") if r.get("telegram_id")]

def bot_state_get(c, key):
    rows = c.select("bot_state", [("key", "eq", key)], limit=1)
    return rows[0]["value"] if rows else None

def bot_state_set(c, key, value): c.upsert("bot_state", {"key": key, "value": str(value)}, ["key"])
