import json, os, tempfile, unittest, threading, urllib.request, urllib.error, http.cookiejar, io, zipfile
from pathlib import Path
import ledger as L,server as S
class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(cls.tmp.name)/"db.sqlite");L.init();L.create_user("owner","strong-test-password");L.create_user("other","second-test-password")
        cls.server=S.ThreadingHTTPServer(("127.0.0.1",0),S.Handler);cls.root="http://127.0.0.1:"+str(cls.server.server_port);S.ORIGIN=cls.root
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
    @classmethod
    def tearDownClass(cls):cls.server.shutdown();cls.server.server_close();cls.tmp.cleanup()
    def client(self):return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,c,p,d=None,origin=True):
        h={"Content-Type":"application/json","X-Ledger-Request":"1"}
        if origin:h["Origin"]=self.root
        r=urllib.request.Request(self.root+p,data=None if d is None else json.dumps(d).encode(),headers=h)
        try:
            with c.open(r) as res:return res.status,res.read(),res.headers
        except urllib.error.HTTPError as e:return e.code,e.read(),e.headers
    def test_end_to_end(self):
        a,b=self.client(),self.client()
        self.assertEqual(self.req(a,"/api/state")[0],401)
        self.assertEqual(self.req(a,"/api/register",{"username":"test","password":"testpass12345"})[0],403)
        self.assertEqual(self.req(a,"/api/login",{"username":"owner","password":"strong-test-password"},False)[0],403)
        self.assertEqual(self.req(a,"/api/login",{"username":"owner","password":"strong-test-password"})[0],200)
        self.assertEqual(self.req(b,"/api/login",{"username":"other","password":"second-test-password"})[0],200)
        state=json.loads(self.req(a,"/api/state")[1]);wid=state["wallets"][0]["id"];dest=state["wallets"][2]["id"]
        payload={"kind":"income","amount":"500","wallet_id":wid,"person":"Baba","category":"Family"}
        self.assertEqual(self.req(a,"/api/entries",payload)[0],200)
        self.assertEqual(self.req(a,"/api/entries",{**payload,"kind":"expense","amount":"100","category":"Food"})[0],200)
        self.assertEqual(self.req(a,"/api/entries",{**payload,"kind":"transfer","amount":"50","to_wallet":dest})[0],200)
        state=json.loads(self.req(a,"/api/state")[1]);self.assertEqual(state["summary"]["expenses"],10000);self.assertEqual(sum(w["balance"] for w in state["wallets"]),40000)
        self.assertEqual(json.loads(self.req(b,"/api/state")[1])["entries"],[])
        self.assertEqual(self.req(b,"/api/entries/delete",{"id":state["entries"][0]["id"]})[0],400)
        self.assertEqual(self.req(b,"/api/entries",payload)[0],400)
        self.assertEqual(self.req(a,"/api/entries/delete",{"id":state["entries"][0]["id"]},False)[0],403)
        x=self.req(a,"/api/export.xlsx");self.assertEqual(x[0],200)
        with zipfile.ZipFile(io.BytesIO(x[1])) as z:self.assertIn("xl/worksheets/sheet1.xml",z.namelist())
        backup=json.loads(self.req(a,"/api/backup")[1]);self.assertEqual(self.req(a,"/api/restore",{"backup":backup})[0],400)
        self.assertEqual(self.req(b,"/api/restore",{"backup":backup})[0],200)
        restored=json.loads(self.req(b,"/api/state")[1]);self.assertEqual(restored["summary"]["expenses"],10000)
        self.assertNotEqual(restored["wallets"][0]["id"],wid)
        self.assertEqual(self.req(a,"/api/logout",{})[0],200);self.assertEqual(self.req(a,"/api/state")[0],401)
        self.assertEqual(self.req(a,"/")[0],200);self.assertEqual(self.req(a,"/app.js")[0],200)

    def test_receipt_private_http(self):
        import base64
        from PIL import Image
        a,b=self.client(),self.client()
        self.assertEqual(self.req(a,"/api/login",{"username":"owner","password":"strong-test-password"})[0],200)
        self.assertEqual(self.req(b,"/api/login",{"username":"other","password":"second-test-password"})[0],200)
        wid=json.loads(self.req(a,"/api/state")[1])["wallets"][0]["id"]
        self.assertEqual(self.req(a,"/api/entries",{"kind":"expense","amount":"5","wallet_id":wid,"category":"Food","note":"receipt-http-fixture"})[0],200)
        entry=next(e["id"] for e in json.loads(self.req(a,"/api/state")[1])["entries"] if e["note"]=="receipt-http-fixture")
        f=io.BytesIO();Image.new("RGB",(24,24),"white").save(f,"PNG")
        d={"entry_id":entry,"mime":"image/png","data":base64.b64encode(f.getvalue()).decode(),"confirm":True}
        self.assertEqual(self.req(a,"/api/receipt/add",{**d,"confirm":False})[0],400)
        self.assertEqual(self.req(b,"/api/receipt/add",d)[0],400)
        self.assertEqual(self.req(a,"/api/receipt/add",d)[0],200)
        self.assertIn(entry,json.loads(self.req(a,"/api/state")[1])["receipt_ids"]);self.assertNotIn(entry,json.loads(self.req(b,"/api/state")[1])["receipt_ids"])
        path="/api/receipt?entry="+str(entry);st,raw,h=self.req(a,path);self.assertEqual(st,200);self.assertEqual(h["Cache-Control"],"no-store");self.assertEqual(Image.open(io.BytesIO(raw)).format,"JPEG")
        self.assertEqual(self.req(b,path)[0],400);self.assertEqual(self.req(self.client(),path)[0],401)
        with zipfile.ZipFile(io.BytesIO(self.req(a,"/api/receipts/export")[1])) as z:self.assertIn(f"entry-{entry}.jpg",z.namelist())
        with zipfile.ZipFile(io.BytesIO(self.req(b,"/api/receipts/export")[1])) as z:self.assertNotIn(f"entry-{entry}.jpg",z.namelist())
        self.assertEqual(self.req(a,"/api/receipt/delete",{"entry_id":entry,"confirm":True})[0],200);self.assertEqual(self.req(a,path)[0],400)
        self.assertEqual(self.req(a,"/api/entries/delete",{"id":entry})[0],200)

    def test_artwork_theme_preferences(self):
        a,b=self.client(),self.client()
        self.assertEqual(self.req(a,"/api/login",{"username":"owner","password":"strong-test-password"})[0],200)
        self.assertEqual(self.req(b,"/api/login",{"username":"other","password":"second-test-password"})[0],200)
        def state(c):return json.loads(self.req(c,"/api/state")[1])
        before,other=state(a),state(b)
        for theme in ("everyday","pocketbook"):
            self.assertEqual(self.req(a,"/api/settings",{"theme":theme})[0],200)
            now=state(a)
            self.assertEqual(now["profile"]["theme"],theme)
            self.assertEqual(now["profile"]["default_wallet"],before["profile"]["default_wallet"])
            self.assertEqual(now["wallets"],before["wallets"])
            self.assertEqual(now["entries"],before["entries"])
            self.assertEqual(state(b)["profile"],other["profile"])
        self.assertEqual(self.req(a,"/api/settings",{"theme":"unknown"})[0],400)
        self.assertEqual(self.req(a,"/api/settings",{"theme":"everyday","default_wallet":other["wallets"][0]["id"]})[0],400)
        self.assertEqual(state(a)["profile"]["theme"],"pocketbook")
        self.assertEqual(self.req(a,"/api/settings",{"theme":"everyday","default_wallet":before["wallets"][0]["id"]})[0],200)
        for path in ("/art/everyday.svg","/art/pocketbook.svg"):
            status,data,h=self.req(self.client(),path);self.assertEqual(status,200);self.assertEqual(h["Content-Type"],"image/svg+xml");self.assertIn(b"<svg",data)
        self.assertEqual(self.req(self.client(),"/api/settings",{"theme":"everyday"})[0],401)
