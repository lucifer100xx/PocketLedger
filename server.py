"""Dependency-light private web server. Run behind HTTPS reverse proxy in production."""
import csv, getpass, io, json, os, re, secrets, sys, time, zipfile, html
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from http.cookies import SimpleCookie
from decimal import Decimal
import ledger as L
ROOT=Path(__file__).resolve().parent
COOKIE_SECURE=os.getenv("COOKIE_SECURE","0")=="1"
PUBLIC_SIGNUP=os.getenv("PUBLIC_SIGNUP","0")=="1"
BOT_NAME=os.getenv("TELEGRAM_BOT_USERNAME","").lstrip("@")
ORIGIN=os.getenv("PUBLIC_ORIGIN","http://localhost:8080").rstrip("/")
SESS_TTL=86400*14
attempts={}
import threading
lock=threading.Lock()
def throttle(key,maxn=8,period=600):
    with lock:
        now=time.monotonic()
        if len(attempts)>5000:
            for k,v in list(attempts.items()):
                if now-v[0]>period:attempts.pop(k,None)
            if len(attempts)>5000:return False
        start,n=attempts.get(key,(now,0))
        if now-start>period:start,n=now,0
        if n>=maxn:return False
        attempts[key]=(start,n+1);return True
def xlsx(rows):
    def col(n):
        s=""
        while n:n,r=divmod(n-1,26);s=chr(65+r)+s
        return s
    def cell(v,i,j):
        a=f"{col(j)}{i}"
        if isinstance(v,(int,float,Decimal)):return f'<c r="{a}"><v>{v}</v></c>'
        return f'<c r="{a}" t="inlineStr"><is><t xml:space="preserve">{html.escape(str(v))}</t></is></c>'
    sheet='<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+''.join(f'<row r="{i}">'+''.join(cell(v,i,j) for j,v in enumerate(row,1))+'</row>' for i,row in enumerate(rows,1))+'</sheetData></worksheet>'
    f=io.BytesIO()
    with zipfile.ZipFile(f,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels",'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Transactions" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/worksheets/sheet1.xml",sheet)
    return f.getvalue()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass # no financial details or secret URLs in logs
    def send(self,status,body,typ="application/json; charset=utf-8",extra=None):
        self.send_response(status);self.send_header("Content-Type",typ);self.send_header("Content-Length",str(len(body)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY");self.send_header("Referrer-Policy","no-referrer");self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if COOKIE_SECURE:self.send_header("Strict-Transport-Security","max-age=31536000")
        for k,v in (extra or {}).items():self.send_header(k,v)
        self.end_headers();self.wfile.write(body)
    def json(self,x,status=200,extra=None):self.send(status,json.dumps(x,ensure_ascii=False).encode(),extra=extra)
    def token(self):
        try:c=SimpleCookie(self.headers.get("Cookie",""));return c["pl_session"].value if "pl_session" in c else ""
        except:return ""
    def user(self):
        t=self.token()
        if not t:return None
        with L.connect() as c:r=c.execute("SELECT user_id FROM sessions WHERE token=? AND expires>?",(L.digest(t),int(time.time()))).fetchone()
        return r[0] if r else None
    def cookie(self,t,maxage=SESS_TTL):return f"pl_session={t}; Path=/; HttpOnly; SameSite=Strict; Max-Age={maxage}"+("; Secure" if COOKIE_SECURE else "")
    def start_session(self,u):
        t=secrets.token_urlsafe(32)
        with L.connect(True) as c:
            c.execute("DELETE FROM sessions WHERE expires<?",(int(time.time()),))
            c.execute("INSERT INTO sessions VALUES(?,?,?)",(L.digest(t),u,int(time.time())+SESS_TTL))
        self.json({"ok":True},extra={"Set-Cookie":self.cookie(t)})
    def payload(self):
        if not self.headers.get("Content-Type","").startswith("application/json"):raise L.Invalid("JSON required.")
        n=int(self.headers.get("Content-Length","0"))
        if not 0<n<=2_000_000:raise L.Invalid("Invalid request size.")
        p=json.loads(self.rfile.read(n))
        if not isinstance(p,dict):raise L.Invalid("Invalid JSON.")
        return p
    def do_GET(self):
        try:
            url=urlsplit(self.path);p=url.path;q=parse_qs(url.query)
            static={"/":("index.html","text/html; charset=utf-8"),"/app.js":("app.js","text/javascript; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8")}
            if p in static:
                file,typ=static[p];return self.send(200,(ROOT/"web"/file).read_bytes(),typ)
            if p=="/health":return self.json({"ok":True})
            if p=="/api/config":return self.json({"signup":PUBLIC_SIGNUP,"bot":BOT_NAME})
            u=self.user()
            if not u:return self.json({"error":"Sign in required."},401)
            with L.connect() as c:
                if p=="/api/state":return self.json(L.state(c,u,q.get("month",[None])[0]))
                if p in {"/api/export.csv","/api/export.xlsx"}:
                    st,en=L.month_range(q.get("month",[None])[0]); entries=L.list_entries(c,u,st,en)
                    rows=[["Date","Type","Account","Destination","Category","Description","Person","Amount BDT","Source"]]+[[e["day"],e["kind"],e["wallet"],e["destination"] or "",e["category"],e["note"],e["person"],Decimal(e["amount"])/100,e["source"]] for e in entries]
                    if p.endswith("xlsx"):return self.send(200,xlsx(rows),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",{"Content-Disposition":"attachment; filename=pocketledger.xlsx"})
                    f=io.StringIO(); csv.writer(f).writerows([[("'"+v if isinstance(v,str) and v[:1] in "=+-@\t\r" and v else v) for v in r] for r in rows]);return self.send(200,f.getvalue().encode("utf-8-sig"),"text/csv; charset=utf-8",{"Content-Disposition":"attachment; filename=pocketledger.csv"})
                if p=="/api/backup":
                    backup={"version":1,"exported":L.now().isoformat(),"wallets":L.wallets(c,u),"entries":L.list_entries(c,u),"budgets":L.budgets(c,u),"goals":[dict(r) for r in c.execute("SELECT * FROM goals WHERE user_id=?",(u,))],"recurring":[dict(r) for r in c.execute("SELECT * FROM recurring WHERE user_id=?",(u,))]}
                    return self.send(200,json.dumps(backup,ensure_ascii=False).encode(),"application/json",{"Content-Disposition":"attachment; filename=pocketledger-backup.json"})
            self.json({"error":"Not found."},404)
        except L.Invalid as e:self.json({"error":str(e)},400)
    def do_POST(self):
        try:
            if self.headers.get("Origin")!=ORIGIN or self.headers.get("X-Ledger-Request")!="1":return self.json({"error":"Invalid origin."},403)
            p=urlsplit(self.path).path;d=self.payload()
            if p in {"/api/login","/api/register"}:
                if not throttle((self.client_address[0],p)):return self.json({"error":"Too many attempts. Try again later."},429)
                if p.endswith("register"):
                    if not PUBLIC_SIGNUP:return self.json({"error":"Registration is closed."},403)
                    return self.start_session(L.create_user(d.get("username"),d.get("password")))
                u=L.authenticate(d.get("username"),d.get("password"))
                if not u:return self.json({"error":"Invalid credentials."},401)
                return self.start_session(u)
            u=self.user()
            if not u:return self.json({"error":"Sign in required."},401)
            with L.connect(True) as c:
                if p=="/api/logout":c.execute("DELETE FROM sessions WHERE token=?",(L.digest(self.token()),));return self.json({"ok":True},extra={"Set-Cookie":self.cookie("",0)})
                if p=="/api/entries":L.add_entry(c,u,d)
                elif p=="/api/entries/edit":L.edit_entry(c,u,int(d["id"]),d)
                elif p=="/api/entries/delete":L.delete_entry(c,u,int(d["id"]))
                elif p=="/api/wallets":L.add_wallet(c,u,d)
                elif p=="/api/wallets/edit":L.update_wallet(c,u,d["id"],d)
                elif p=="/api/wallets/reconcile":L.reconcile(c,u,d["id"],d["actual"])
                elif p=="/api/budgets":L.save_budget(c,u,d)
                elif p=="/api/goals":L.save_goal(c,u,d,d.get("id"))
                elif p=="/api/recurring":L.save_recurring(c,u,d,d.get("id"))
                elif p=="/api/recurring/pay":L.pay_recurring(c,u,int(d["id"]))
                elif p in {"/api/budgets/delete","/api/goals/delete","/api/recurring/delete"}:
                    table=p.split("/")[2];c.execute(f"DELETE FROM {table} WHERE user_id=? AND id=?",(u,int(d["id"])))
                elif p=="/api/settings":
                    theme=d.get("theme")
                    if theme not in {"sage","dark","navy"}:raise L.Invalid("Invalid theme.")
                    w=L.require_wallet(c,u,d.get("default_wallet"));c.execute("UPDATE users SET theme=?,default_wallet=? WHERE id=?",(theme,w,u))
                elif p=="/api/telegram/link":
                    code=L.link_code(c,u);return self.json({"code":code,"url":f"https://t.me/{BOT_NAME}?start={code}" if BOT_NAME else None})
                elif p=="/api/telegram/unlink":
                    c.execute("UPDATE users SET telegram_id=NULL WHERE id=?",(u,));c.execute("DELETE FROM links WHERE user_id=?",(u,))
                elif p=="/api/restore":
                    # Restore only into a new, unused account; all IDs remapped, never overwrite existing records.
                    b=d.get("backup")
                    if not isinstance(b,dict) or b.get("version")!=1:raise L.Invalid("Unsupported backup.")
                    if c.execute("SELECT 1 FROM entries WHERE user_id=? LIMIT 1",(u,)).fetchone() or any(w["opening"] for w in L.wallets(c,u)) or any(c.execute(f"SELECT 1 FROM {t} WHERE user_id=? LIMIT 1",(u,)).fetchone() for t in ("budgets","goals","recurring")):raise L.Invalid("Restore requires an unused account; existing data will not be overwritten.")
                    prev=L.profile(c,u)["default_wallet"];c.execute("UPDATE users SET default_wallet=NULL WHERE id=?",(u,));c.execute("DELETE FROM wallets WHERE user_id=?",(u,))
                    remap={}
                    for w in b["wallets"]:remap[w["id"]]=L.add_wallet(c,u,{"name":w["name"],"kind":w["kind"],"opening":str(Decimal(w["opening"])/100)})
                    if not remap:raise L.Invalid("Backup has no wallets.")
                    c.execute("UPDATE users SET default_wallet=? WHERE id=?",(next(iter(remap.values())),u))
                    for e in reversed(b["entries"]):L.add_entry(c,u,{**e,"amount":str(Decimal(e["amount"])/100),"wallet_id":remap[e["wallet_id"]],"to_wallet":remap.get(e.get("to_wallet"))},"restore")
                    for x in b.get("budgets",[]):L.save_budget(c,u,{**x,"limit_amount":str(Decimal(x["limit_amount"])/100)})
                    for x in b.get("goals",[]):L.save_goal(c,u,{**x,"target":str(Decimal(x["target"])/100),"saved":str(Decimal(x["saved"])/100)})
                    for x in b.get("recurring",[]):L.save_recurring(c,u,{**x,"amount":str(Decimal(x["amount"])/100),"wallet_id":remap[x["wallet_id"]]})
                else:return self.json({"error":"Not found."},404)
            self.json({"ok":True})
        except (L.Invalid,KeyError,TypeError,ValueError,ArithmeticError) as e:self.json({"error":str(e) if isinstance(e,L.Invalid) else "Invalid request."},400)
        except Exception:self.json({"error":"Request failed."},500)
def main():
    L.init()
    if len(sys.argv)>1 and sys.argv[1]=="create-user":
        u=input("Username: ");p=getpass.getpass("Password (12+ chars): ");q=getpass.getpass("Repeat: ")
        if p!=q:raise SystemExit("Passwords do not match.")
        L.create_user(u,p);print("Account created.");return
    port=int(os.getenv("PORT","8080"));host=os.getenv("HOST","127.0.0.1")
    if COOKIE_SECURE and not ORIGIN.startswith("https://"):raise SystemExit("COOKIE_SECURE requires HTTPS PUBLIC_ORIGIN.")
    print(f"PocketLedger listening on {host}:{port}");ThreadingHTTPServer((host,port),Handler).serve_forever()
if __name__=="__main__":main()
