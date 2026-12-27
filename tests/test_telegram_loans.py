import os, re, sqlite3, tempfile, time, unittest, json
from datetime import timedelta
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import bot, ledger as L, store

class TelegramLoanTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"loans.sqlite");L.init()
        self.a=L.create_user("loan-alice","fixture-password-one")
        self.b=L.create_user("loan-bob","fixture-password-two")
        self.i=1000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                code=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,code))
            self.cash,self.bank,self.bkash=[w["id"] for w in L.wallets(c,self.a)[:3]]
            self.other=L.wallets(c,self.b)[0]["id"]
    def tearDown(self):self.tmp.cleanup()
    def upd(self,text,tid=101,n=None,when=None):
        if n is None:self.i+=1;n=self.i
        return {"update_id":n,"message":{"chat":{"type":"private","id":tid},"from":{"id":tid},"date":int(time.time()) if when is None else when,"text":text}}
    def send(self,text,tid=101,n=None,when=None):return bot.handle(self.upd(text,tid,n,when))[1]
    def preview(self,text,tid=101,n=None):
        r=self.send(text,tid,n)
        self.assertIn("No balance changed yet",r)
        return re.search(r"/confirmloan ([A-F0-9]{8})",r).group(1)
    def record(self,text,tid=101):
        code=self.preview(text,tid);r=self.send("/confirmloan "+code,tid)
        self.assertIn("Saved",r)
        return r,code
    def state(self,u=None):
        with L.connect() as c:return L.state(c,u or self.a)
    def test_four_kinds_legacy_balances_and_retries(self):
        due=L.today()
        self.assertIn("Saved",self.send("+500 from baba"))
        self.assertIn("Saved",self.send("-100 food"))
        self.assertIn("Saved",self.send("transfer 100 cash to bkash"))
        before=self.state()
        text=f"lend ১,০০০ to Rahim bKash due {due}"
        code=self.preview(text,n=2000)
        self.assertEqual(code,self.preview(text,n=2000))
        self.assertEqual(before["wallets"],self.state()["wallets"])
        self.assertEqual(before["entries"],self.state()["entries"])
        self.assertIn("unavailable",self.send("/confirmloan "+code,202))
        self.assertIn("Saved",self.send("/confirmloan "+code,n=2001))
        self.assertIn("Already confirmed",self.send("/confirmloan "+code,n=2001))
        self.assertIn("Already confirmed",self.send(text,n=2000))
        self.record("collect 300 from rahim cash")
        self.record("borrow 500 from Karim cash")
        self.record("repay 200 to KARIM bkash")
        s=self.state()
        self.assertEqual(s["debts"]["Rahim"]["receivable"],70000)
        self.assertEqual(s["debts"]["Karim"]["payable"],30000)
        self.assertEqual(s["summary"]["income"],50000);self.assertEqual(s["summary"]["expenses"],10000)
        self.assertEqual(sum(w["balance"] for w in s["wallets"]),0)
        self.assertEqual(len(s["entries"]),7)
        self.assertEqual(s["debts"]["Rahim"]["next_due"],due)
        self.assertIn("Partially settled",self.send("/loan Rahim"))
        self.assertIn("৳700.00",self.send("/loans"))
        self.assertIn("Loan · Rahim",self.send("/due"))
        self.assertIn("No loan history",self.send("/loans",202))
        self.assertEqual(self.state(self.b)["entries"],[])
        self.record("collect 700 from Rahim cash")
        self.assertIn("Settled",self.send("/loan Rahim"))
        self.assertIsNone(self.state()["debts"]["Rahim"]["next_due"])
        self.assertNotIn("Loan · Rahim",self.send("/due"))
    def test_parser_wallet_ambiguity_and_invalid_amounts(self):
        with L.connect(True) as c:
            wallet=L.add_wallet(c,self.a,{"name":"Personal bKash","kind":"mfs"})
            p=bot.parse(c,self.a,'lend 500 to Abdul Rahim Personal bKash')
            self.assertEqual((p["wallet_id"],p["person"]),(wallet,"Abdul Rahim"))
            p=bot.parse(c,self.a,'borrow ৫০০ from "Rahim Cash" via Personal bKash')
            self.assertEqual((p["wallet_id"],p["person"]),(wallet,"Rahim Cash"))
            self.assertEqual(bot.parse(c,self.a,"lend 10 to রহিম")["wallet_id"],self.cash)
            L.add_wallet(c,self.a,{"name":"Personal  bKash","kind":"mfs"})
            with self.assertRaisesRegex(L.Invalid,"ambiguous"):bot.parse(c,self.a,"lend 10 to R via Personal bKash")
            for text in ["lend 0 to Rahim","lend 1.001 to Rahim","lend 10 from Rahim","collect 10 to Rahim",
                         "lend 10 to Rahim via nonexistent","lend 10 to cash","lend 10 to Rahim due tomorrow",
                         'borrow 80 from "unclosed']:
                with self.assertRaises(L.Invalid,msg=text):bot.parse(c,self.a,text)
        self.assertIn("due date",self.send("collect 10 from Rahim cash due "+L.today()).lower())
        self.assertEqual(self.state()["entries"],[])
    def test_concurrent_confirmation_cancel_expire_and_relink(self):
        code=self.preview("lend 100 to R cash")
        with ThreadPoolExecutor(max_workers=2) as ex:
            answers=list(ex.map(bot.handle,[self.upd("/confirmloan "+code,n=3000),self.upd("/confirmloan "+code,n=3001)]))
        self.assertEqual(sum("Saved" in r[1] for r in answers),1)
        self.assertEqual(sum("Already confirmed" in r[1] for r in answers),1)
        with L.connect() as c:self.assertEqual(len(c.select("audit",[("user_id","eq",self.a)])),1)
        c2=self.preview("lend 50 to R cash");self.assertIn("cancelled",self.send("/cancelloan "+c2))
        self.assertIn("cancelled",self.send("/confirmloan "+c2))
        c3=self.preview("lend 50 to R cash")
        with L.connect(True) as c:c.update("telegram_loan_drafts",[("user_id","eq",self.a),("code","eq",c3)],{"expires":int(time.time())-1})
        self.assertIn("expired",self.send("/confirmloan "+c3))
        c4=self.preview("borrow 75 from R")
        self.assertIn("enabled",self.send("/loanreminders on"))
        with L.connect(True) as c:
            L.telegram_unlink(c,self.a)
            link=L.link_code(c,self.a);L.confirm_link(c,self.a,L.redeem(c,101,link))
            self.assertFalse(L.loan_reminders(c,self.a,101))
        self.assertNotIn("Saved",self.send("/confirmloan "+c4))
        self.assertNotIn("Confirm this",self.send("lend 100 to R",when=int(time.time())-601))
        self.assertEqual(len(self.state()["entries"]),1)
    def test_settlement_race_undo_and_noop_retry(self):
        self.assertIn("No Telegram",self.send("/undo",n=6000))
        self.record("lend 100 to R cash")
        self.assertIn("Already",self.send("/undo",n=6000))
        self.assertIn("outstanding",self.send("collect 101 from R cash"))
        a=self.preview("collect 70 from R cash");b=self.preview("collect 80 from R cash")
        self.assertIn("Saved",self.send("/confirmloan "+a))
        self.assertIn("৳30.00",self.send("/confirmloan "+b))
        self.assertEqual(self.state()["debts"]["R"]["receivable"],3000)
        self.assertIn("undone",self.send("/undo",n=6001))
        self.assertIn("Already",self.send("/undo",n=6001))
        self.assertEqual(self.state()["debts"]["R"]["receivable"],10000)
        with L.connect(True) as c:
            L.add_entry(c,self.a,{"kind":"collect","amount":"5","wallet_id":self.cash,"person":"R","category":"Loans"})
        self.assertIn("Cannot undo",self.send("/undo",n=6002))
        self.assertIn("Already",self.send("/undo",n=6002))
        self.assertEqual(self.state()["debts"]["R"]["receivable"],9500)
        self.assertIn("outstanding",self.send("repay 5 to R"))
    def test_fifo_overdue_and_private_reminders(self):
        day=(L.now().date()-timedelta(days=8)).isoformat()
        old_due=(L.now().date()-timedelta(days=2)).isoformat()
        new_due=(L.now().date()+timedelta(days=5)).isoformat()
        with L.connect(True) as c:
            for amt,due in [(100,old_due),(200,new_due)]:
                L.add_entry(c,self.a,{"kind":"lend","amount":amt,"wallet_id":self.cash,"person":"Rahim","category":"Loans","day":day,"loan_due":due})
            self.assertEqual(L.debts(c,self.a)["Rahim"]["overdue_receivable"],10000)
        self.record("collect 40 from RAHIM")
        d=self.state()["debts"]["Rahim"]
        self.assertEqual(d["overdue_receivable"],6000);self.assertEqual(d["receivable"],26000)
        self.assertIn("Overdue · partially settled",self.send("/loan Rahim"))
        self.assertIn(old_due,self.send("/due"))
        self.assertIn("enabled",self.send("/loanreminders on"))
        # New schedule requires both the explicit due preference and legacy
        # loan-specific opt-in, and sends aggregate counts only to that owner.
        evening=L.now().replace(hour=21)
        with L.connect(True) as c:c.update("users",[("id","eq",self.a)],{"telegram_schedule":json.dumps({"due":True,"daily":False,"weekly":False,"budget":False,"hour":21})})
        with patch.dict(os.environ,{"TELEGRAM_SCHEDULE_ENABLED":"1"}),patch("ledger.now",return_value=evening),patch("bot.api",return_value=True) as send:
            bot.daily("fixture");bot.daily("fixture")
            msgs=[call.args[2] for call in send.call_args_list]
            self.assertEqual(len(msgs),1)
            self.assertEqual(msgs[0]["chat_id"],101)
            self.assertIn("1 loan records",msgs[0]["text"])
            self.assertNotIn("Rahim",msgs[0]["text"])
        self.record("collect 60 from Rahim")
        d=self.state()["debts"]["Rahim"]
        self.assertEqual(d["next_due"],new_due);self.assertEqual(d["overdue_receivable"],0)
        self.assertNotIn("Loan · Rahim",self.send("/due"))
    def test_pagination_and_legacy_overpayment_not_hidden(self):
        with L.connect(True) as c:
            for i in range(14):
                L.add_entry(c,self.a,{"kind":"lend","amount":"1","wallet_id":self.cash,"person":"Long Name","category":"Loans"})
            for i in range(8):
                L.add_entry(c,self.a,{"kind":"borrow","amount":"1","wallet_id":self.cash,"person":"Person "+str(i),"category":"Loans"})
            L.add_entry(c,self.a,{"kind":"collect","amount":"2","wallet_id":self.cash,"person":"Legacy","category":"Loans"})
        self.assertIn("Page 1/2",self.send("/loan Long Name"))
        self.assertIn("Page 2/2",self.send("/loan Long Name page 2"))
        self.assertIn("Page 1/2",self.send("/loans"))
        self.assertIn("Needs review",self.send("/loan Legacy"))
        self.assertEqual(self.state()["debts"]["Legacy"]["receivable"],-200)
    def test_rpc_dispatch_uses_atomic_backend_functions(self):
        c=object.__new__(store.SupabaseStore)
        payload={"kind":"lend","amount":1,"wallet_id":self.cash,"person":"R","category":"Loans"}
        values={"kind":"lend","amount":100,"wallet_id":self.cash,"person":"R","day":L.today(),"loan_due":None}
        t=int(time.time())
        with patch.object(L,"loan_schema_ready",return_value=True),patch.object(L,"entry_values",return_value=values),patch.object(c,"rpc",return_value={"status":"pending"}) as rpc:
            L.stage_loan(c,self.a,101,t,"tgloan:42",payload)
            self.assertEqual(rpc.call_args.args[0],"stage_loan")
            self.assertEqual(rpc.call_args.args[1]["p_user"],self.a)
            L.confirm_loan(c,self.a,101,t,"AABBCCDD")
            self.assertEqual(rpc.call_args.args[0],"confirm_loan")
            L.cancel_loan(c,self.a,101,t,"AABBCCDD")
            self.assertEqual(rpc.call_args.args[0],"cancel_loan")

    def test_old_supabase_schema_keeps_ordinary_operations(self):
        c=object.__new__(store.SupabaseStore)
        row={"kind":"income","amount":100,"wallet_id":self.cash,"to_wallet":None,
             "category":"Other","person":"","note":"","day":L.today(),"loan_due":None}
        with patch.object(L,"entry_values",side_effect=lambda *args:row.copy()),patch.object(c,"insert",return_value={"id":3}) as insert,patch.object(L,"audit"):
            self.assertEqual(L.add_entry(c,self.a,{}),(3,True))
            self.assertNotIn("loan_due",insert.call_args.args[1])
        with patch.object(L,"entry_values",side_effect=lambda *args:row.copy()),patch.object(L,"loan_schema_ready",return_value=False),patch.object(c,"update",return_value=[{"id":3}]) as update,patch.object(L,"audit"):
            L.edit_entry(c,self.a,3,{})
            self.assertNotIn("loan_due",update.call_args.args[2])
            with self.assertRaisesRegex(L.Invalid,"database migration"):
                L.stage_loan(c,self.a,101,int(time.time()),"tgloan:1",{})

class LegacyLoanMigrationTests(unittest.TestCase):
    def test_existing_sqlite_rows_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            L.DB=str(Path(d)/"old.sqlite")
            con=sqlite3.connect(L.DB)
            con.executescript(store.SQLITE_SCHEMA.split("CREATE TABLE IF NOT EXISTS telegram_loan_drafts")[0])
            con.execute("insert into users(id,username,password,telegram_id,default_wallet,created) values(1,'legacy','fixture',101,1,'old')")
            con.execute("insert into wallets(id,user_id,name,kind,opening) values(1,1,'Cash','cash',10000)")
            con.execute("insert into entries(id,user_id,kind,amount,wallet_id,category,note,person,day,source,created) values(1,1,'lend',5000,1,'Loans','','Legacy','2026-01-01','web','old')")
            con.commit();con.close();L.init();L.init()
            with L.connect() as c:
                self.assertEqual(L.profile(c,1)["telegram_id"],101)
                self.assertEqual(L.wallets(c,1)[0]["balance"],5000)
                self.assertEqual(L.debts(c,1)["Legacy"]["receivable"],5000)
                self.assertIsNone(L.list_entries(c,1)[0]["loan_due"])

if __name__=="__main__":unittest.main()
