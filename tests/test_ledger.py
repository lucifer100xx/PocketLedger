import json, os, tempfile, unittest, time
from decimal import Decimal
from pathlib import Path
import ledger as L, bot
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();L.DB=str(Path(self.dir.name)/"db.sqlite");L.init()
        self.u=L.create_user("alice","long-test-password");self.v=L.create_user("bobbb","different-passphrase")
        with L.connect() as c:
            self.w=L.wallets(c,self.u);self.other=L.wallets(c,self.v)[0]["id"]
        self.cash=self.w[0]["id"];self.bank=self.w[1]["id"];self.bkash=self.w[2]["id"]
    def tearDown(self):self.dir.cleanup()
    def entry(self,k,a,**kwargs):return {"kind":k,"amount":a,"wallet_id":self.cash,"category":"Food",**kwargs}
    def test_money_transfer(self):
        with L.connect(True) as c:
            L.add_entry(c,self.u,self.entry("income","500.25"))
            L.add_entry(c,self.u,self.entry("expense","100.10"))
            L.add_entry(c,self.u,self.entry("transfer","50.05",to_wallet=self.bkash))
            st=L.state(c,self.u)
            self.assertEqual(st["summary"]["income"],50025);self.assertEqual(st["summary"]["expenses"],10010)
            self.assertEqual(st["wallets"][0]["balance"],35010);self.assertEqual(st["wallets"][2]["balance"],5005)
            self.assertEqual(sum(w["balance"] for w in st["wallets"]),40015)
    def test_isolation(self):
        with L.connect(True) as c:
            i,_=L.add_entry(c,self.u,self.entry("income",500))
            with self.assertRaises(L.Invalid):L.add_entry(c,self.u,self.entry("transfer",100,to_wallet=self.other))
            with self.assertRaises(L.Invalid):L.edit_entry(c,self.v,i,self.entry("expense",100,wallet_id=self.other))
            with self.assertRaises(L.Invalid):L.delete_entry(c,self.v,i)
            self.assertEqual(L.list_entries(c,self.v),[])
    def test_edit_and_delete(self):
        with L.connect(True) as c:
            i,_=L.add_entry(c,self.u,self.entry("income",500))
            L.edit_entry(c,self.u,i,self.entry("income",700));self.assertEqual(L.wallets(c,self.u)[0]["balance"],70000)
            L.delete_entry(c,self.u,i);self.assertEqual(L.wallets(c,self.u)[0]["balance"],0)
    def test_reconcile_debts(self):
        with L.connect(True) as c:
            L.reconcile(c,self.u,self.cash,800)
            L.add_entry(c,self.u,self.entry("lend",200,person="Friend"))
            L.add_entry(c,self.u,self.entry("collect",50,person="Friend"))
            L.add_entry(c,self.u,self.entry("borrow",500,person="Baba"))
            L.add_entry(c,self.u,self.entry("repay",100,person="Baba"))
            self.assertEqual(L.debts(c,self.u)["Friend"]["receivable"],15000)
            self.assertEqual(L.debts(c,self.u)["Baba"]["payable"],40000)
            self.assertEqual(L.summary(c,self.u,*L.month_range())["income"],0)
            self.assertEqual(L.wallets(c,self.u)[0]["balance"],105000)
    def test_invalid_amounts(self):
        for a in ["0","-1","0.001","NaN","Infinity","100000001",None]:
            with self.assertRaises(L.Invalid):L.amount(a)
        self.assertEqual(L.amount("৫০০.২৫"),50025)
    def test_budgets_goals_recurring(self):
        with L.connect(True) as c:
            L.save_budget(c,self.u,{"category":"All","period":"daily","limit_amount":100})
            L.add_entry(c,self.u,self.entry("expense",85))
            self.assertEqual(L.budgets(c,self.u)[0]["spent"],8500)
            L.save_goal(c,self.u,{"name":"Laptop","target":5000,"saved":300})
            L.save_recurring(c,self.u,{"name":"Internet","kind":"expense","amount":500,"wallet_id":self.bank,"category":"Bills","due":L.today(),"interval":"monthly"})
            i=L.state(c,self.u)["recurring"][0]["id"];L.pay_recurring(c,self.u,i)
            with self.assertRaises(L.Invalid):L.pay_recurring(c,self.u,i)
            self.assertEqual(L.summary(c,self.u,*L.month_range())["expenses"],58500)
    def test_link_and_bot(self):
        with L.connect(True) as c:
            code=L.link_code(c,self.u);confirmation=L.redeem(c,101,code)
            assert L.user_by_telegram(c,101) is None
            with self.assertRaises(L.Invalid):L.confirm_link(c,self.v,confirmation)
            assert L.confirm_link(c,self.u,confirmation)
            with self.assertRaises(L.Invalid):L.confirm_link(c,self.u,confirmation)
            with self.assertRaises(L.Invalid):L.redeem(c,102,code)
            code2=L.link_code(c,self.v)
            with self.assertRaises(L.Invalid):L.redeem(c,101,code2)
        def update(n,t,tid=101,kind="private"):return {"update_id":n,"message":{"chat":{"type":kind,"id":tid},"from":{"id":tid},"date":int(time.time()),"text":t}}
        assert "Saved" in bot.handle(update(1,"+500 from baba"))[1]
        assert "Saved" in bot.handle(update(2,"-100 food"))[1]
        assert "Saved" in bot.handle(update(3,"transfer 50 cash to nagad"))[1]
        assert "Already" in bot.handle(update(2,"-100 food"))[1]
        assert bot.handle(update(4,"-1 food",kind="group")) is None
        assert "Open" in bot.handle(update(5,"-20 food",999))[1]
        with L.connect() as c:
            s=L.summary(c,self.u,*L.month_range());assert s["income"]==50000 and s["expenses"]==10000
            assert len(L.list_entries(c,self.u))==3 and not L.list_entries(c,self.v)
        assert "undone" in bot.handle(update(6,"/undo"))[1]
        assert "Already" in bot.handle(update(6,"/undo"))[1]
        with L.connect() as c:assert len(L.list_entries(c,self.u))==2
    def test_password(self):
        self.assertEqual(L.authenticate("Alice","long-test-password"),self.u)
        self.assertIsNone(L.authenticate("alice","wrong"))
if __name__=="__main__":unittest.main()
