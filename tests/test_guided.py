import json, tempfile, time, unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import bot,ledger as L,guided_store as G,store
class GuidedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"guided.sqlite");L.init()
        self.a=L.create_user("guided-alice","fixture-password-one");self.b=L.create_user("guided-bob","fixture-password-two")
        self.n=1000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                link=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,link))
            self.cash,self.bank,self.bkash=[w["id"] for w in L.wallets(c,self.a)[:3]]
            self.other=L.wallets(c,self.b)[0]["id"]
    def tearDown(self):self.tmp.cleanup()
    def event(self,text,tid=101,callback=False,n=None,kind="private",chat=None,date=None):
        if n is None:self.n+=1;n=self.n
        message={"chat":{"type":kind,"id":tid if chat is None else chat},"date":int(time.time()) if date is None else date}
        if callback:return {"update_id":n,"callback_query":{"id":"fixture-"+str(n),"from":{"id":tid},"data":text,"message":message}}
        return {"update_id":n,"message":{**message,"from":{"id":tid},"text":text}}
    def send(self,text,tid=101,**kwargs):return bot.handle(self.event(text,tid,**kwargs))
    def cb(self,data,tid=101,**kwargs):return self.send(data,tid,callback=True,**kwargs)
    def choose(self,r,label,tid=101,**kwargs):
        data=next(b["callback_data"] for row in r[3]["inline_keyboard"] for b in row if b["text"]==label)
        return self.cb(data,tid,**kwargs)
    def code(self,r,label):return next(b["callback_data"] for row in r[3]["inline_keyboard"] for b in row if b["text"]==label)
    def entries(self,u=None):
        with L.connect() as c:return L.list_entries(c,u or self.a)
    def state(self,u=None):
        with L.connect() as c:return L.state(c,u or self.a)
    def test_menu_income_private_confirm_duplicate_and_history(self):
        r=self.send("/start");self.assertIn("Choose",r[1]);self.assertEqual(len(r[3]["inline_keyboard"]),6)
        r=self.choose(r,"＋ Income");self.assertIn("Enter BDT",r[1])
        r=self.send("১২০.৫০");self.assertIn("category",r[1])
        r=self.choose(r,"Family");self.assertIn("wallet",r[1])
        r=self.choose(r,"bKash");self.assertIn("Who paid",r[1])
        r=self.send("Baba");r=self.choose(r,"Skip note");self.assertIn("No balance changed yet",r[1])
        code=self.code(r,"✓ Confirm")
        self.assertEqual(self.entries(),[])
        self.assertIn("no longer active",self.cb(code,202)[1])
        self.assertIn("Saved Income",self.cb(code,n=4000)[1])
        self.assertIn("Already",self.cb(code,n=4000)[1])
        self.assertEqual(len(self.entries()),1)
        e=self.entries()[0];self.assertEqual((e["amount"],e["kind"],e["wallet_id"],e["category"],e["person"]),(12050,"income",self.bkash,"Family","Baba"))
        self.assertEqual(self.entries(self.b),[])
        self.assertEqual(self.state()["summary"]["income"],12050)
        history=self.cb("m:history");self.assertIn("Baba",history[1])
        search=self.choose(history,"Search");self.assertIn("search",search[1].lower())
        self.assertIn("Baba",self.send("baba")[1])
    def test_cancel_and_stale_version_wrong_chat_wallet(self):
        r=self.cb("m:expense");r=self.send("100")
        cat=self.code(r,"Food");r=self.cb(cat);self.assertIn("wallet",r[1])
        # A replay of the old category button cannot advance or choose another stage.
        self.assertIn("wallet",self.cb(cat)[1])
        foreign=r[3]["inline_keyboard"][0][0]["callback_data"].rsplit(":",1)[0]+":"+str(self.other)
        self.assertIn("Unknown account",self.cb(foreign)[1])
        self.assertIsNone(self.cb("m:wallets",kind="group"))
        self.assertIsNone(self.cb("m:income",chat=202))
        self.assertIn("Cancelled",self.choose(r,"✕ Cancel")[1]);self.assertEqual(self.entries(),[])
    def test_smart_ambiguity_short_loans_transfer_and_unlink(self):
        r=self.send("খরচ ১০০ food bus bKash");self.assertIn("category",r[1])
        r=self.choose(r,"Food");self.assertIn("Confirm",r[1]);self.assertIn("Saved Expense",self.choose(r,"✓ Confirm")[1])
        r=self.cb("m:transfer");r=self.send("50");r=self.choose(r,"Cash");r=self.choose(r,"Bank")
        r=self.choose(r,"Skip note");self.assertIn("No balance changed",r[1]);self.assertIn("Saved Transfer",self.choose(r,"✓ Confirm")[1])
        r=self.send("dhar dilam 300 Rahim cash");self.assertIn("No balance changed",r[1])
        self.assertIn("Saved Lend",self.choose(r,"✓ Confirm")[1])
        r=self.cb("m:collect");r=self.send("100");r=self.send("Rahim");r=self.choose(r,"Cash");r=self.choose(r,"Skip note")
        self.assertIn("Saved Collect",self.choose(r,"✓ Confirm")[1])
        self.assertEqual(self.state()["debts"]["Rahim"]["receivable"],20000)
        # Old flow is revoked by unlink and cannot survive relinking.
        r=self.cb("m:income");old=self.code(r,"✕ Cancel")
        with L.connect(True) as c:
            L.telegram_unlink(c,self.a);link=L.link_code(c,self.a);L.confirm_link(c,self.a,L.redeem(c,101,link))
        self.assertIn("no longer active",self.cb(old)[1])
        self.assertEqual(len(self.entries()),4)
    def test_concurrent_confirm_once_and_malformed_callbacks(self):
        r=self.send("expense 30 food cash");self.assertIn("Confirm",r[1]);code=self.code(r,"✓ Confirm")
        events=[self.event(code,callback=True,n=5001),self.event(code,callback=True,n=5002)]
        with ThreadPoolExecutor(max_workers=2) as ex:results=list(ex.map(bot.handle,events))
        self.assertEqual(sum("Saved" in a[1] for a in results),1);self.assertEqual(len(self.entries()),1)
        self.assertIsNone(self.cb("m:income"+"x"*100))
        self.assertIn("Unknown",self.cb("forged")[1])
    def test_settlement_change_cancels_confirm_not_replayable(self):
        with L.connect(True) as c:
            L.add_entry(c,self.a,{"kind":"lend","amount":100,"wallet_id":self.cash,"person":"R","category":"Loans"})
        r=self.cb("m:collect");r=self.send("80");r=self.send("R");r=self.choose(r,"Cash");r=self.choose(r,"Skip note")
        code=self.code(r,"✓ Confirm")
        with L.connect(True) as c:
            L.add_entry(c,self.a,{"kind":"collect","amount":30,"wallet_id":self.cash,"person":"R","category":"Loans"})
        self.assertIn("cancelled",self.cb(code)[1])
        with L.connect(True) as c:
            L.add_entry(c,self.a,{"kind":"lend","amount":50,"wallet_id":self.cash,"person":"R","category":"Loans"})
        self.assertNotIn("Saved",self.cb(code)[1])
        self.assertEqual(len(self.entries()),3)
    def test_delivery_callback_ack_and_no_sensitive_group_message(self):
        event=self.event("m:income",callback=True);result=bot.handle(event)
        with patch("bot.api",return_value=True) as api:
            self.assertTrue(bot.send_result("fixture",event,result));self.assertEqual(api.call_args_list[0].args[1],"answerCallbackQuery")
            self.assertEqual(api.call_args_list[1].args[1],"sendMessage");self.assertIn("reply_markup",api.call_args_list[1].args[2])
            self.assertIsNone(bot.handle(self.event("m:wallets",callback=True,kind="group")))
    def test_rpc_dispatch_and_old_schema(self):
        c=object.__new__(store.SupabaseStore)
        t=int(time.time())
        with patch.object(G,"ready",return_value=True),patch.object(G,"current",return_value=None),patch.object(c,"rpc",return_value={"status":"ok"}) as rpc:
            G.put(c,self.a,101,t,123,None,"amount",{"kind":"income"})
            self.assertEqual(rpc.call_args.args[0],"ui_put")
            G.confirm(c,self.a,101,t,124,"AABBCCDDEEFF",1)
            self.assertEqual(rpc.call_args.args[0],"ui_commit")
        with patch.object(G,"ready",return_value=False),patch.object(G,"binding",return_value={"telegram_linked_at":0}):
            self.assertIsNone(G.current(c,self.a,101,t))
            with self.assertRaisesRegex(L.Invalid,"migration"):G.put(c,self.a,101,t,1,None,"amount",{})
if __name__=="__main__":unittest.main()
