import csv,io,time,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
import bot,ledger as L,guided_management as M
class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"management.sqlite");L.init()
        self.a=L.create_user("manage-alice","fixture-password-one");self.b=L.create_user("manage-bob","fixture-password-two");self.n=1000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                link=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,link))
            self.cash,self.bank,self.bkash=[w["id"] for w in L.wallets(c,self.a)[:3]]
            self.other=L.wallets(c,self.b)[0]["id"]
    def tearDown(self):self.tmp.cleanup()
    def event(self,text,tid=101,callback=False,n=None,kind="private",chat=None):
        if n is None:self.n+=1;n=self.n
        message={"chat":{"type":kind,"id":tid if chat is None else chat},"date":int(time.time())}
        if callback:return {"update_id":n,"callback_query":{"id":"fixture-"+str(n),"from":{"id":tid},"data":text,"message":message}}
        return {"update_id":n,"message":{**message,"from":{"id":tid},"text":text}}
    def send(self,text,tid=101,**kw):return bot.handle(self.event(text,tid,**kw))
    def cb(self,text,tid=101,**kw):return self.send(text,tid,callback=True,**kw)
    def code(self,r,label):return next(b["callback_data"] for row in r[3]["inline_keyboard"] for b in row if b["text"]==label)
    def choose(self,r,label,tid=101,**kw):return self.cb(self.code(r,label),tid,**kw)
    def make(self,k="income",amount=100,person="",note="",u=None,w=None,source="web"):
        with L.connect(True) as c:return L.add_entry(c,u or self.a,{"kind":k,"amount":amount,"wallet_id":w or self.cash,"category":"Other","person":person,"note":note},source)[0]
    def entries(self,u=None):
        with L.connect() as c:return L.list_entries(c,u or self.a)
    def test_details_edit_delete_stale_and_foreign(self):
        eid=self.make(note="Original note")
        other=self.make(note="Other private",u=self.b,w=self.other)
        self.assertIn("Original",self.cb(f"m:entry:{eid}")[1])
        self.assertIn("unavailable",self.cb(f"m:entry:{other}")[1])
        self.assertIn("unavailable",self.cb(f"m:delete:{eid}",202)[1])
        r=self.cb(f"m:edit:{eid}:amount");self.assertIn("Edit Amount",r[1])
        r=self.send("১৫০.৫০");self.assertIn("No changes",r[1]);self.assertEqual(self.entries()[0]["amount"],10000)
        code=self.code(r,"✓ Confirm");self.assertIn("Entry updated",self.cb(code,n=1111)[1]);self.assertIn("Already",self.cb(code,n=1111)[1])
        self.assertEqual(self.entries()[0]["amount"],15050)
        r=self.cb(f"m:edit:{eid}:note");r=self.send("New")
        with L.connect(True) as c:
            e=M.get_entry(c,self.a,eid);L.edit_entry(c,self.a,eid,{**e,"amount":"150.50","note":"Changed on web"})
        self.assertIn("changed since",self.choose(r,"✓ Confirm")[1])
        self.assertEqual(self.entries()[0]["note"],"Changed on web")
        r=self.cb(f"m:delete:{eid}");self.assertEqual(len(self.entries()),1);self.assertIn("Cancelled",self.choose(r,"✕ Cancel")[1])
        r=self.cb(f"m:delete:{eid}");self.assertIn("deleted",self.choose(r,"✓ Confirm")[1])
        self.assertEqual(self.entries(),[]);self.assertEqual(len(self.entries(self.b)),1)
    def test_undo_guard_latest_and_loan_dependency(self):
        principal=self.make("lend",100,person="R",source="telegram")
        collect=self.make("collect",30,person="R")
        self.assertIn("dependent",self.cb(f"m:delete:{principal}")[1])
        r=self.cb(f"m:edit:{principal}:amount");self.assertIn("excess",self.send("20")[1]);self.send("/cancel")
        r=self.cb(f"m:edit:{principal}:amount");r=self.send("120");self.assertIn("Entry updated",self.choose(r,"✓ Confirm")[1])
        # A later settlement can race with an earlier preview.
        r=self.cb(f"m:edit:{principal}:amount");r=self.send("50")
        self.make("collect",30,person="R")
        self.assertIn("excess settlement",self.choose(r,"✓ Confirm")[1])
        # Undo confirmation must still target the latest Telegram-origin entry.
        self.make("expense",10,source="telegram");r=self.send("/undo_confirm")
        self.make("expense",20,source="telegram")
        self.assertIn("changed since",self.choose(r,"✓ Confirm")[1]);r=self.send("/undo_confirm")
        self.assertIn("undone",self.choose(r,"✓ Confirm")[1])
    def test_csv_private_formula_and_duplicate_delivery(self):
        self.make(note=" =HYPERLINK(1)");self.make(note="SecretB",u=self.b,w=self.other)
        r=self.send("/export");r=self.choose(r,"This month");self.assertIn("not end-to-end encrypted",r[1])
        code=self.code(r,"✓ Confirm export")
        self.assertNotIn("ready",self.cb(code,202)[1])
        event=self.event(code,callback=True,n=2010);result=bot.handle(event)
        self.assertEqual(len(result),5);doc=result[4];self.assertEqual(doc["filename"],"pocketledger-month.csv")
        rows=list(csv.reader(io.StringIO(doc["data"].decode("utf-8-sig"))));self.assertEqual(len(rows),2)
        self.assertTrue(any(x.startswith("'") and x[1:].lstrip().startswith("=") for x in rows[1]));self.assertNotIn("SecretB",doc["data"].decode("utf-8"))
        with patch("bot.api",return_value=True),patch("bot.api_document",return_value=True) as send:
            self.assertTrue(bot.send_result("fixture",event,result));self.assertEqual(send.call_args.args[1],101)
            retry=bot.handle(event);self.assertEqual(len(retry),4);self.assertTrue(bot.send_result("fixture",event,retry));self.assertEqual(send.call_count,1)
        self.assertIsNone(bot.handle(self.event(code,callback=True,kind="group")))
    def test_csv_transport_and_unlink_after_ack(self):
        self.make(note="Own")
        r=self.send("/export");r=self.choose(r,"All records");event=self.event(self.code(r,"✓ Confirm export"),callback=True);result=bot.handle(event)
        def ack(*args):
            if args[1]=="answerCallbackQuery":
                with L.connect(True) as c:L.telegram_unlink(c,self.a)
            return True
        with patch("bot.api",side_effect=ack),patch("bot.api_document") as send:
            self.assertFalse(bot.send_result("fixture",event,result));send.assert_not_called()
        class Reply:
            def __enter__(self):return io.BytesIO(b'{"ok":true,"result":true}')
            def __exit__(self,*args):pass
        with patch("urllib.request.urlopen",return_value=Reply()) as opener:
            bot.api_document("fixture",101,{"filename":"pocketledger-all.csv","data":b"CSV"})
            req=opener.call_args.args[0];self.assertIn(b'101',req.data);self.assertIn(b'CSV',req.data)
            self.assertIn("multipart/form-data",req.get_header("Content-type"))
if __name__=="__main__":unittest.main()
