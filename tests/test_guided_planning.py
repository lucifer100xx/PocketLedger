import time,tempfile,unittest
from pathlib import Path
import bot,ledger as L
class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"planning.sqlite");L.init()
        self.a=L.create_user("plan-alice","fixture-password-one");self.b=L.create_user("plan-bob","fixture-password-two");self.n=5000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                k=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,k))
    def tearDown(self):self.tmp.cleanup()
    def send(self,text,tid=101,callback=False,n=None):
        if n is None:self.n+=1;n=self.n
        m={"chat":{"type":"private","id":tid},"date":int(time.time())}
        return bot.handle({"update_id":n,"callback_query":{"id":"fixture"+str(n),"from":{"id":tid},"data":text,"message":m}} if callback else {"update_id":n,"message":{**m,"from":{"id":tid},"text":text}})
    def cb(self,s,tid=101,**kw):return self.send(s,tid,True,**kw)
    def code(self,r,l):return next(b["callback_data"] for row in r[3]["inline_keyboard"] for b in row if b["text"]==l)
    def choose(self,r,l,tid=101,**kw):return self.cb(self.code(r,l),tid,**kw)
    def state(self,u=None):
        with L.connect() as c:return L.state(c,u or self.a)
    def test_wallet_create_rename_and_no_delete(self):
        r=self.cb("m:wallets");r=self.choose(r,"Add Wallet");r=self.send("Savings");r=self.choose(r,"Bank");r=self.send("১০০.৫০")
        self.assertNotIn("Savings",[w["name"] for w in self.state()["wallets"]])
        code=self.code(r,"✓ Confirm");self.assertIn("no longer active",self.cb(code,202)[1])
        self.assertIn("saved",self.cb(code,n=5555)[1]);self.assertIn("Already",self.cb(code,n=5555)[1])
        w=next(w for w in self.state()["wallets"] if w["name"]=="Savings");self.assertEqual(w["balance"],10050)
        self.assertNotIn("Savings",[w["name"] for w in self.state(self.b)["wallets"]])
        r=self.cb(f"m:planedit:wallets:{w['id']}:name");r=self.send("Reserve");self.choose(r,"✓ Confirm")
        self.assertEqual(next(x for x in self.state()["wallets"] if x["id"]==w["id"])["opening"],10050)
        self.assertIn("unavailable",self.cb(f"m:planview:wallets:{w['id']}",202)[1])
        self.assertIn("Invalid action",self.cb(f"m:plandelete:wallets:{w['id']}")[1])
    def test_budget_and_stale_edit(self):
        r=self.cb("m:planadd:budgets");r=self.choose(r,"Food");r=self.choose(r,"Monthly");r=self.send("1000")
        self.assertEqual(self.state()["budgets"],[]);self.choose(r,"✓ Confirm")
        b=self.state()["budgets"][0];self.assertEqual(b["limit_amount"],100000)
        r=self.cb(f"m:planedit:budgets:{b['id']}:limit_amount");r=self.send("1200")
        with L.connect(True) as c:L.save_budget(c,self.a,{"category":"Food","period":"monthly","limit_amount":1100})
        self.assertIn("changed since",self.choose(r,"✓ Confirm")[1]);self.assertEqual(self.state()["budgets"][0]["limit_amount"],110000)
        r=self.cb(f"m:planedit:budgets:{b['id']}:limit_amount");r=self.send("1300");self.choose(r,"✓ Confirm")
        self.assertEqual(self.state()["budgets"][0]["limit_amount"],130000)
        r=self.cb(f"m:plandelete:budgets:{b['id']}");self.choose(r,"✕ Cancel");self.assertEqual(len(self.state()["budgets"]),1)
        r=self.cb(f"m:plandelete:budgets:{b['id']}");self.choose(r,"✓ Confirm");self.assertEqual(self.state()["budgets"],[])
    def test_goal_create_edit_delete(self):
        r=self.cb("m:planadd:goals");r=self.send("Laptop");r=self.send("10000");r=self.send("1000");r=self.choose(r,"No due date")
        self.choose(r,"✓ Confirm");g=self.state()["goals"][0];self.assertEqual(g["saved"],100000);self.assertIsNone(g["due"])
        r=self.cb(f"m:planedit:goals:{g['id']}:saved");r=self.send("2500");self.choose(r,"✓ Confirm")
        self.assertEqual(self.state()["goals"][0]["saved"],250000)
        r=self.cb(f"m:planedit:goals:{g['id']}:due");r=self.send("২০২৭-০১-২০");self.choose(r,"✓ Confirm")
        self.assertEqual(self.state()["goals"][0]["due"],"2027-01-20")
        self.assertIn("unavailable",self.cb(f"m:plandelete:goals:{g['id']}",202)[1])
        self.assertEqual(self.state(self.b)["goals"],[]);self.choose(self.cb(f"m:plandelete:goals:{g['id']}"),"✓ Confirm");self.assertEqual(self.state()["goals"],[])
if __name__=="__main__":unittest.main()
