import base64,io,tempfile,time,unittest,zipfile,json
from pathlib import Path
from unittest.mock import patch,Mock
from PIL import Image,PngImagePlugin
import bot,ledger as L,receipts as R,guided_receipts as GR,store
def image(mime="PNG"):
    f=io.BytesIO();im=Image.new("RGB",(64,40),"white")
    if mime=="PNG":
        info=PngImagePlugin.PngInfo();info.add_text("Secret","metadata-secret")
        im.save(f,"PNG",pnginfo=info)
    else:im.save(f,"JPEG")
    return f.getvalue()
class ReceiptsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"receipts.sqlite");L.init()
        self.a=L.create_user("receipt-alice","fixture-password-one");self.b=L.create_user("receipt-bob","fixture-password-two");self.n=9000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                k=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,k))
            self.e=L.add_entry(c,self.a,{"kind":"expense","amount":100,"wallet_id":L.wallets(c,self.a)[0]["id"],"category":"Food"})[0]
            self.f=L.add_entry(c,self.b,{"kind":"expense","amount":100,"wallet_id":L.wallets(c,self.b)[0]["id"],"category":"Food"})[0]
    def tearDown(self):self.tmp.cleanup()
    def update(self,tid=101,callback=None,photos=None,kind="private",n=None):
        if n is None:self.n+=1;n=self.n
        m={"chat":{"type":kind,"id":tid},"date":int(time.time())}
        return {"update_id":n,"callback_query":{"id":"fixture"+str(n),"from":{"id":tid},"data":callback,"message":m}} if callback else {"update_id":n,"message":{**m,"from":{"id":tid},"photo":photos}}
    def cb(self,s,tid=101,**kw):return bot.handle(self.update(tid,callback=s,**kw))
    def code(self,r,l):return next(b["callback_data"] for row in r[3]["inline_keyboard"] for b in row if b["text"]==l)
    def test_normalize_validate_and_scope(self):
        raw=image();out=R.normalize(raw,"image/png");normalized=base64.b64decode(out["data"]);self.assertNotIn(b"metadata-secret",normalized)
        self.assertEqual(Image.open(io.BytesIO(normalized)).format,"JPEG")
        for data,mime in [(raw,"image/jpeg"),(b"not-image","image/png"),(b"x"*(R.MAX_BYTES+1),"image/jpeg"),(raw,"image/svg+xml")]:
            with self.assertRaises(L.Invalid):R.normalize(data,mime)
        with L.connect(True) as c:
            R.save(c,self.a,self.e,out);self.assertEqual(R.ids(c,self.a),[self.e]);self.assertEqual(R.ids(c,self.b),[])
            self.assertEqual(R.fetch(c,self.a,self.e),normalized)
            with self.assertRaises(L.Invalid):R.fetch(c,self.b,self.e)
            with self.assertRaises(L.Invalid):R.save(c,self.b,self.e,out)
            with self.assertRaises(L.Invalid):R.remove(c,self.b,self.e)
            with self.assertRaises(L.Invalid):R.save(c,self.a,self.e,out)
            L.delete_entry(c,self.a,self.e);self.assertEqual(R.ids(c,self.a),[])
    def test_telegram_confirmation_and_retries(self):
        photos=[{"file_id":"fixture_photo","file_size":1000}]
        self.assertIn("choose Attach receipt",bot.handle(self.update(photos=photos))[1])
        self.assertIsNone(bot.handle(self.update(photos=photos,kind="group")))
        self.assertIn("unavailable",self.cb(f"m:receipt:{self.e}",202)[1])
        r=self.cb(f"m:receipt:{self.e}");self.assertIn("not downloaded",r[1])
        r=bot.handle(self.update(photos=photos));self.assertIn("Store the receipt",r[1])
        code=self.code(r,"✓ Confirm receipt")
        with patch("guided_receipts.download",return_value=R.normalize(image(),"image/png")) as download:
            self.assertIn("no longer active",self.cb(code,202)[1]);download.assert_not_called()
            self.assertIn("saved privately",self.cb(code,n=9999)[1]);self.assertIn("Already",self.cb(code,n=9999)[1]);download.assert_called_once_with("fixture_photo")
        with L.connect() as c:
            self.assertEqual(R.ids(c,self.a),[self.e]);self.assertEqual(R.ids(c,self.b),[])
            self.assertEqual(c.select("telegram_ui",[("user_id","eq",self.a)])[0]["state"],"{}")
    def test_cancel_and_download_path_safety(self):
        self.cb(f"m:receipt:{self.e}");r=bot.handle(self.update(photos=[{"file_id":"fixture_photo","file_size":300}]))
        code=self.code(r,"✓ Confirm receipt");self.cb(self.code(r,"✕ Cancel"))
        with patch("guided_receipts.download") as download:
            self.cb(code);download.assert_not_called()
        with patch.dict("os.environ",{"TELEGRAM_BOT_TOKEN":"fixture"}),patch("bot.api",return_value={"file_path":"../evil.jpg","file_size":100}),patch("urllib.request.build_opener") as opener:
            with self.assertRaises(L.Invalid):GR.download("fixture_photo")
            opener.assert_not_called()
        with patch.dict("os.environ",{"TELEGRAM_BOT_TOKEN":"fixture"}),patch("bot.api",return_value={"file_path":"photos/file_1.jpg","file_size":len(image("JPEG"))}),patch("urllib.request.build_opener") as opener:
            response=opener.return_value.open.return_value.__enter__.return_value;response.read.return_value=image("JPEG")
            self.assertEqual(GR.download("fixture_photo")["mime"],"image/jpeg")
            response.read.assert_called_once_with(R.MAX_BYTES+1)
    def test_old_schema_readiness_and_delete_account(self):
        st=object.__new__(store.SupabaseStore)
        with patch.object(st,"select",return_value=[{"id":1}]):self.assertFalse(R.ready(st,1));self.assertEqual(R.ids(st,1),[])
        with L.connect(True) as c:
            R.save(c,self.a,self.e,R.normalize(image(),"image/png"));R.save(c,self.b,self.f,R.normalize(image(),"image/png"))
            L.delete_account(c,self.a,"fixture-password-one")
            self.assertEqual(c.select("receipts",[("user_id","eq",self.a)]),[])
            self.assertEqual(R.ids(c,self.b),[self.f])
if __name__=="__main__":unittest.main()
