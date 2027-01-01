"""PocketLedger web server.

Local: dependency-light HTTP server (python server.py).
Production: Vercel Python function (api/index.py) with Supabase Postgres.
Run behind HTTPS in production; set PUBLIC_ORIGIN + COOKIE_SECURE=1.
"""
import csv, getpass, hashlib, hmac, io, json, os, secrets, sys, time, zipfile, html, ipaddress, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, parse_qsl
from http.cookies import SimpleCookie
from decimal import Decimal
import ledger as L
import receipts as R

ROOT = Path(__file__).resolve().parent
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
PUBLIC_SIGNUP = os.getenv("PUBLIC_SIGNUP", "0") == "1"
BOT_NAME = os.getenv("TELEGRAM_BOT_USERNAME", "").lstrip("@")
if not re.fullmatch(r"[A-Za-z0-9_]{5,32}",BOT_NAME): BOT_NAME=""
ORIGIN = os.getenv("PUBLIC_ORIGIN", "http://localhost:8080").rstrip("/")
SETUP_HASH = os.getenv("POCKETLEDGER_SETUP_TOKEN_HASH", "")
SETUP_EXPIRES = int(os.getenv("POCKETLEDGER_SETUP_EXPIRES", "0") or 0)
SESS_TTL = 86400 * 14
def throttle(key, maxn=8, period=600):
    # shared database counter also works across separate Vercel instances.
    with L.connect(True) as c:return L.rate(c,key,maxn,period)

def bot_configured():
    return bool(BOT_NAME and re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}",os.getenv("TELEGRAM_BOT_TOKEN","")) and re.fullmatch(r"[A-Za-z0-9_-]{32,256}",os.getenv("TELEGRAM_WEBHOOK_SECRET","")))

def signup_available():
    if not PUBLIC_SIGNUP:return False
    if L.backend()=="supabase" and (not COOKIE_SECURE or not ORIGIN.startswith("https://") or not bot_configured()):return False
    try:
        with L.connect() as c:return L.public_ready(c)
    except Exception:return False

def setup_available():
    if not SETUP_HASH or not SETUP_EXPIRES or time.time() > SETUP_EXPIRES:
        return False
    with L.connect() as c:
        return L.count_users(c) == 0

def setup_token_ok(token):
    if not SETUP_HASH or not isinstance(token, str): return False
    if not SETUP_EXPIRES or time.time() > SETUP_EXPIRES: return False
    return hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), SETUP_HASH)

SETUP_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PocketLedger — owner setup</title><link rel="stylesheet" href="/style.css"></head>
<body><section class="auth"><div class="auth-card">
<div class="brand"><span class="logo">▣</span><div>PocketLedger<small>OWNER SETUP</small></div></div>
<h1>Create your owner account.</h1>
<p>One-time setup. Choose a username and a strong password (12+ characters). Registration stays closed afterwards.</p>
<form id="setup-form"><label>Username<input name="username" autocomplete="username" required></label>
<label>Password<input name="password" type="password" autocomplete="new-password" required></label>
<button class="primary" type="submit">Create account</button>
<p id="setup-error" class="error" role="alert"></p></form></div></section>
<script>
const token=new URLSearchParams(location.search).get('token')||'';
document.getElementById('setup-form').addEventListener('submit',async e=>{
  e.preventDefault();
  const d=Object.fromEntries(new FormData(e.target)); d.token=token;
  const r=await fetch('/api/setup',{method:'POST',headers:{'Content-Type':'application/json','X-Ledger-Request':'1'},body:JSON.stringify(d)});
  const x=await r.json().catch(()=>({}));
  if(r.ok){location.href='/';}else{document.getElementById('setup-error').textContent=x.error||'Setup failed.';}
});
</script></body></html>"""

def xlsx(rows):
    def col(n):
        s = ""
        while n: n, r = divmod(n - 1, 26); s = chr(65 + r) + s
        return s
    def cell(v, i, j):
        a = f"{col(j)}{i}"
        if isinstance(v, (int, float, Decimal)): return f'<c r="{a}"><v>{v}</v></c>'
        return f'<c r="{a}" t="inlineStr"><is><t xml:space="preserve">{html.escape(str(v))}</t></is></c>'
    sheet = '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + ''.join(f'<row r="{i}">' + ''.join(cell(v, i, j) for j, v in enumerate(row, 1)) + '</row>' for i, row in enumerate(rows, 1)) + '</sheetData></worksheet>'
    f = io.BytesIO()
    with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Transactions" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    return f.getvalue()

def telegram_webapp_user(init_data):
    """Verify Telegram Mini App initData (HMAC with the bot token) and return
    the linked PocketLedger user id, or None. Never trust unverified fields."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]{20,}", token): return None
    if not isinstance(init_data, str) or not 0 < len(init_data) <= 8192: return None
    try: pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError: return None
    fields = {}
    for k, v in pairs:
        if k in fields: return None
        fields[k] = v
    given = fields.pop("hash", "")
    if not re.fullmatch(r"[0-9a-f]{64}", given): return None
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expect = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, given): return None
    try:
        auth_date = int(fields.get("auth_date", "0"))
        user = json.loads(fields.get("user", "{}"))
    except (ValueError, TypeError): return None
    if not (time.time() - 3600 <= auth_date <= time.time() + 300): return None
    tid = user.get("id") if isinstance(user, dict) else None
    if type(tid) is not int or not 0 < tid < 2**63: return None
    with L.connect() as c:
        return L.user_by_telegram(c, tid, auth_date)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass

    def send(self, status, body, typ="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # Telegram Mini App webview: only Telegram's own web clients may frame
        # the dashboard; every other site is still blocked by frame-ancestors.
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline' https://telegram.org; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'self' https://web.telegram.org https://*.telegram.org; base-uri 'none'; form-action 'self'")
        if COOKIE_SECURE: self.send_header("Strict-Transport-Security", "max-age=31536000")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def json(self, x, status=200, extra=None):
        self.send(status, json.dumps(x, ensure_ascii=False).encode(), extra=extra)

    def token(self):
        header = self.headers.get("X-Session", "")
        if re.fullmatch(r"[A-Za-z0-9_-]{32,128}", header): return header
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
            return c["pl_session"].value if "pl_session" in c else ""
        except Exception:
            return ""

    def user(self):
        t = self.token()
        if not t: return None
        with L.connect() as c:
            return L.session_user(c, t)

    def cookie(self, t, maxage=SESS_TTL):
        return f"pl_session={t}; Path=/; HttpOnly; SameSite=Strict; Max-Age={maxage}" + ("; Secure" if COOKIE_SECURE else "")

    def start_session(self, u, expected_password=None):
        with L.connect(True) as c:
            prior=self.token()
            if prior: L.delete_session(c,prior)
            t = L.create_session(c, u, SESS_TTL,expected_password)
        self.json({"ok": True}, extra={"Set-Cookie": self.cookie(t)})

    def payload(self):
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise L.Invalid("JSON required.")
        n = int(self.headers.get("Content-Length", "0"))
        if not 0 < n <= 2_000_000: raise L.Invalid("Invalid request size.")
        p = json.loads(self.rfile.read(n))
        if not isinstance(p, dict): raise L.Invalid("Invalid JSON.")
        return p

    def client_key(self):
        # Vercel's own forwarding header is used only inside Vercel; never
        # trust a client-provided forwarding header on a standalone server.
        raw=self.headers.get("X-Vercel-Forwarded-For","").split(",")[0].strip() if os.getenv("VERCEL")=="1" else self.client_address[0]
        try:return str(ipaddress.ip_address(raw))
        except ValueError:return "unknown"


    def do_GET(self):
        try:
            url = urlsplit(self.path); p = url.path; q = parse_qs(url.query)
            static = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8"),
                      "/pwa.js": ("pwa.js", "text/javascript; charset=utf-8"),
                      "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
                      "/icons/pocketledger-180.png": ("icons/pocketledger-180.png", "image/png"),
                      "/icons/pocketledger-192.png": ("icons/pocketledger-192.png", "image/png"),
                      "/icons/pocketledger-512.png": ("icons/pocketledger-512.png", "image/png"),
                      "/icons/pocketledger-maskable-512.png": ("icons/pocketledger-maskable-512.png", "image/png"),
                      "/icons/wallet/bkash.png": ("icons/wallet/bkash.png", "image/png"),
                      "/icons/wallet/nagad.png": ("icons/wallet/nagad.png", "image/png"),
                      "/icons/wallet/rocket.png": ("icons/wallet/rocket.png", "image/png"),
                      "/icons/wallet/dbbl.png": ("icons/wallet/dbbl.png", "image/png"),
                      "/icons/wallet/brac.png": ("icons/wallet/brac.png", "image/png"),
                      "/icons/wallet/ebl.png": ("icons/wallet/ebl.png", "image/png"),
                      "/icons/wallet/ibbl.png": ("icons/wallet/ibbl.png", "image/png"),
                      "/art/everyday.svg": ("art/everyday.svg", "image/svg+xml"),
                      "/art/pocketbook.svg": ("art/pocketbook.svg", "image/svg+xml")}
            if p in static:
                file, typ = static[p]
                return self.send(200, (ROOT / "web" / file).read_bytes(), typ)
            if p == "/setup":
                if not setup_available():
                    return self.json({"error": "Setup is not available."}, 404)
                return self.send(200, SETUP_PAGE.encode(), "text/html; charset=utf-8")
            if p == "/health":
                # Queries the database so uptime pings keep Supabase awake.
                with L.connect() as c:
                    c.select("users", limit=1)
                return self.json({"ok": True, "db": L.backend()})
            if p == "/api/config":
                return self.json({"signup": signup_available(), "bot": BOT_NAME,
                                  "setup": setup_available(), "restore": L.backend()!="supabase", "bot_configured":bot_configured()})
            u = self.user()
            if not u: return self.json({"error": "Sign in required."}, 401)
            with L.connect() as c:
                if p == "/api/state":
                    state=L.state(c,u,q.get("month",[None])[0]);state["receipt_ids"]=R.ids(c,u);state["receipts_available"]=R.ready(c,u)
                    return self.json(state)
                if p=="/api/receipt":
                    data=R.fetch(c,u,q.get("entry",[""])[0])
                    return self.send(200,data,"image/jpeg",{"Content-Disposition":"attachment; filename=receipt.jpg"})
                if p=="/api/receipts/export":
                    f=io.BytesIO()
                    with zipfile.ZipFile(f,"w",zipfile.ZIP_DEFLATED) as z:
                        for r in R.rows(c,u,True):
                            data=R.fetch(c,u,r["entry_id"]);z.writestr(f"entry-{r['entry_id']}.jpg",data)
                    return self.send(200,f.getvalue(),"application/zip",{"Content-Disposition":"attachment; filename=pocketledger-receipts.zip"})
                if p in {"/api/export.csv", "/api/export.xlsx"}:
                    st, en = L.month_range(q.get("month", [None])[0])
                    entries = L.list_entries(c, u, st, en)
                    rows = [["Date", "Type", "Account", "Destination", "Category", "Description", "Person", "Amount BDT", "Source", "Loan due date"]] + [[e["day"], e["kind"], e["wallet"], e["destination"] or "", e["category"], e["note"], e["person"], Decimal(e["amount"]) / 100, e["source"], e.get("loan_due") or ""] for e in entries]
                    if p.endswith("xlsx"):
                        return self.send(200, xlsx(rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", {"Content-Disposition": "attachment; filename=pocketledger.xlsx"})
                    f = io.StringIO()
                    csv.writer(f).writerows([[("'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" and v else v) for v in r] for r in rows])
                    return self.send(200, f.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8", {"Content-Disposition": "attachment; filename=pocketledger.csv"})
                if p == "/api/backup":
                    backup = {"version": 1, "exported": L.now().isoformat(),
                              "wallets": L.wallets(c, u), "entries": L.list_entries(c, u),
                              "budgets": L.budgets(c, u),
                              "goals": c.select("goals", [("user_id", "eq", u)]),
                              "recurring": c.select("recurring", [("user_id", "eq", u)])}
                    return self.send(200, json.dumps(backup, ensure_ascii=False).encode(), "application/json", {"Content-Disposition": "attachment; filename=pocketledger-backup.json"})
            self.json({"error": "Not found."}, 404)
        except L.Invalid as e:
            self.json({"error": str(e)}, 400)
        except Exception:
            self.json({"error": "Request failed."}, 500)

    def do_POST(self):
        try:
            p = urlsplit(self.path).path
            if p == "/api/telegram/webhook":
                return self.telegram_webhook()
            if self.headers.get("Origin") != ORIGIN or self.headers.get("X-Ledger-Request") != "1":
                return self.json({"error": "Invalid origin."}, 403)
            d = self.payload()
            if p == "/api/telegram/webapp":
                if not throttle((self.client_key(), p), 30, 600):
                    return self.json({"error": "Too many attempts. Try again later."}, 429)
                u = telegram_webapp_user(d.get("init_data"))
                if not u:
                    return self.json({"error": "Telegram account is not linked yet. Sign in once and connect Telegram in Settings."}, 401)
                with L.connect(True) as c:
                    t = L.create_session(c, u, SESS_TTL)
                return self.json({"ok": True, "token": t}, extra={"Set-Cookie": self.cookie(t)})
            if p == "/api/setup":
                if not throttle((self.client_key(), p)):
                    return self.json({"error": "Too many attempts. Try again later."}, 429)
                if not setup_token_ok(d.get("token")) or not setup_available():
                    return self.json({"error": "Setup link is invalid or expired."}, 403)
                return self.start_session(L.create_user(d.get("username"), d.get("password"),mode="owner"))
            if p in {"/api/login", "/api/register", "/api/recovery/reset"}:
                if p.endswith("register") and not signup_available():
                    return self.json({"error": "Registration is closed until owner setup and public configuration are complete."},403)
                username=d.get("username","")
                if not isinstance(username,str) or len(username)>60:
                    return self.json({"error":"Invalid credentials."},400)
                if not throttle((self.client_key(),p),30,600) or not throttle((username.lower().strip(),p),8,600):
                    return self.json({"error":"Too many attempts. Try again later."},429)
                if p.endswith("register"):
                    return self.start_session(L.create_user(username,d.get("password"),mode="public"))
                if p.endswith("reset"):
                    L.reset_password(username,d.get("recovery"),d.get("new"))
                    return self.json({"ok":True})
                auth=L.authenticate_credential(username,d.get("password"))
                if not auth:return self.json({"error":"Invalid credentials."},401)
                return self.start_session(*auth)
            u = self.user()
            if not u: return self.json({"error": "Sign in required."}, 401)
            if p in {"/api/telegram/link","/api/telegram/confirm","/api/recovery/create","/api/account/delete","/api/password","/api/receipt/add","/api/receipt/delete"} and not throttle((u,p),8,600):
                return self.json({"error":"Too many attempts. Try again later."},429)
            with L.connect(True) as c:
                if p == "/api/logout":
                    L.delete_session(c, self.token())
                    return self.json({"ok": True}, extra={"Set-Cookie": self.cookie("", 0)})
                if p == "/api/password":
                    L.change_password(c, u, d.get("current"), d.get("new"))
                    L.delete_other_sessions(c, u, self.token())
                elif p == "/api/entries": L.add_entry(c, u, d)
                elif p == "/api/entries/edit": L.edit_entry(c, u, int(d["id"]), d)
                elif p == "/api/entries/delete": L.delete_entry(c, u, int(d["id"]))
                elif p=="/api/receipt/add":
                    if d.get("confirm") is not True:raise L.Invalid("Confirm receipt upload.")
                    R.entry(c,u,d.get("entry_id"));R.save(c,u,d.get("entry_id"),R.from_web(d))
                elif p=="/api/receipt/delete":
                    if d.get("confirm") is not True:raise L.Invalid("Confirm receipt removal.")
                    R.remove(c,u,d.get("entry_id"))
                elif p == "/api/wallets": L.add_wallet(c, u, d)
                elif p == "/api/wallets/edit": L.update_wallet(c, u, d["id"], d)
                elif p == "/api/wallets/reconcile": L.reconcile(c, u, d["id"], d["actual"])
                elif p == "/api/budgets": L.save_budget(c, u, d)
                elif p == "/api/goals": L.save_goal(c, u, d, d.get("id"))
                elif p == "/api/recurring": L.save_recurring(c, u, d, d.get("id"))
                elif p == "/api/recurring/pay": L.pay_recurring(c, u, int(d["id"]))
                elif p in {"/api/budgets/delete", "/api/goals/delete", "/api/recurring/delete"}:
                    L.delete_record(c, u, p.split("/")[2], d["id"])
                elif p == "/api/settings":
                    theme = d.get("theme")
                    if theme not in {"sage", "dark", "navy", "everyday", "pocketbook"}: raise L.Invalid("Invalid theme.")
                    changes = {"theme": theme}
                    if "default_wallet" in d:
                        changes["default_wallet"] = L.require_wallet(c, u, d["default_wallet"])
                    c.update("users", [("id", "eq", u)], changes)
                elif p == "/api/telegram/link":
                    code = L.link_code(c, u)
                    return self.json({"code": code, "url": f"https://t.me/{BOT_NAME}?start={code}" if BOT_NAME else None})
                elif p == "/api/telegram/confirm":
                    L.confirm_link(c,u,d.get("confirmation"))
                elif p == "/api/telegram/unlink":
                    L.telegram_unlink(c, u)
                elif p == "/api/recovery/create":
                    return self.json({"recovery":L.make_recovery(c,u,d.get("current"))})
                elif p == "/api/account/delete":
                    if d.get("confirm")!="DELETE":raise L.Invalid("Type DELETE to confirm.")
                    L.delete_account(c,u,d.get("password"))
                    return self.json({"ok":True},extra={"Set-Cookie":self.cookie("",0)})
                elif p == "/api/restore":
                    self.restore(c, u, d)
                else:
                    return self.json({"error": "Not found."}, 404)
            self.json({"ok": True})
        except (L.Invalid, KeyError, TypeError, ValueError, ArithmeticError) as e:
            self.json({"error": str(e) if isinstance(e, L.Invalid) else "Invalid request."}, 400)
        except Exception:
            self.json({"error": "Request failed."}, 500)

    def restore(self, c, u, d):
        if L.backend()=="supabase":
            raise L.Invalid("Online restore is paused until transactional restore is available. You can still export backups.")
        # Restore only into a new, unused account; IDs remapped, never overwrite.
        b = d.get("backup")
        if not isinstance(b, dict) or b.get("version") != 1:
            raise L.Invalid("Unsupported backup.")
        if (c.select("entries", [("user_id", "eq", u)], limit=1)
                or any(w["opening"] for w in L.wallets(c, u))
                or any(c.select(t, [("user_id", "eq", u)], limit=1)
                       for t in ("budgets", "goals", "recurring"))):
            raise L.Invalid("Restore requires an unused account; existing data will not be overwritten.")
        c.update("users", [("id", "eq", u)], {"default_wallet": None})
        c.delete("wallets", [("user_id", "eq", u)])
        remap = {}
        for w in b["wallets"]:
            remap[w["id"]] = L.add_wallet(c, u, {"name": w["name"], "kind": w["kind"], "opening": str(Decimal(w["opening"]) / 100)})
        if not remap: raise L.Invalid("Backup has no wallets.")
        c.update("users", [("id", "eq", u)], {"default_wallet": next(iter(remap.values()))})
        for e in reversed(b["entries"]):
            L.add_entry(c, u, {**e, "amount": str(Decimal(e["amount"]) / 100), "wallet_id": remap[e["wallet_id"]], "to_wallet": remap.get(e.get("to_wallet"))}, "restore")
        for x in b.get("budgets", []):
            L.save_budget(c, u, {**x, "limit_amount": str(Decimal(x["limit_amount"]) / 100)})
        for x in b.get("goals", []):
            L.save_goal(c, u, {**x, "target": str(Decimal(x["target"]) / 100), "saved": str(Decimal(x["saved"]) / 100)})
        for x in b.get("recurring", []):
            L.save_recurring(c, u, {**x, "amount": str(Decimal(x["amount"]) / 100), "wallet_id": remap[x["wallet_id"]]})

    def telegram_webhook(self):
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
        if not token or not secret:
            return self.json({"error": "Bot not configured."}, 503)
        given = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(given, secret):
            return self.json({"error": "Forbidden."}, 403)
        try:
            update = self.payload()
        except Exception:
            return self.json({"error": "Invalid update."}, 400)
        import bot
        result = bot.handle(update)
        if result:
            try:
                bot.send_result(token,update,result)
            except Exception:
                # Telegram may retry this update; entry refs and atomic undo
                # prevent a repeated debit from the same update.
                return self.json({"error":"Telegram response unavailable."},502)
        self.json({"ok": True})

def main():
    L.init()
    if len(sys.argv) > 1 and sys.argv[1] == "create-user":
        u = input("Username: ")
        p = getpass.getpass("Password (12+ chars): ")
        q = getpass.getpass("Repeat: ")
        if p != q: raise SystemExit("Passwords do not match.")
        L.create_user(u, p)
        print("Account created.")
        return
    port = int(os.getenv("PORT", "8080"))
    host = os.getenv("HOST", "127.0.0.1")
    if COOKIE_SECURE and not ORIGIN.startswith("https://"):
        raise SystemExit("COOKIE_SECURE requires HTTPS PUBLIC_ORIGIN.")
    print(f"PocketLedger listening on {host}:{port} (db: {L.backend()})")
    ThreadingHTTPServer((host, port), Handler).serve_forever()

if __name__ == "__main__":
    main()
