import tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
import bot,ledger as L,guided_schedules as SC
class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"schedule.sqlite");L.init()
        self.a=L.create_user("schedule-alice","fixture-password-one");self.b=L.create_user("schedule-bob","fixture-password-two");self.n=8000
        with L.connect(True) as c:
            for u,tid in [(self.a,101),(self.b,202)]:
                k=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,tid,k))
        self.now=L.now().replace(hour=21,minute=0)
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
    def test_recurring_create_edit_pause_resume(self):
        r=self.cb("m:recurring");r=self.choose(r,"Add Recurring template");r=self.send("Internet");r=self.choose(r,"Expense");r=self.send("500");r=self.choose(r,"Cash");r=self.choose(r,"Bills");r=self.send(L.today());r=self.choose(r,"Monthly")
        self.assertEqual(self.state()["recurring"],[]);self.choose(r,"✓ Confirm")
        x=self.state()["recurring"][0];self.assertEqual(x["amount"],50000);self.assertEqual(self.state()["entries"],[])
        r=self.cb(f"m:planedit:recurring:{x['id']}:amount");r=self.send("700");self.choose(r,"✓ Confirm")
        self.assertEqual(self.state()["recurring"][0]["amount"],70000)
        r=self.cb(f"m:planpause:recurring:{x['id']}");self.choose(r,"✓ Confirm");self.assertEqual(self.state()["recurring"][0]["active"],0)
        with L.connect() as c:self.assertEqual(L.due_recurring(c,self.a),[])
        self.assertIn("unavailable",self.cb(f"m:planpause:recurring:{x['id']}",202)[1])
        r=self.cb(f"m:planpause:recurring:{x['id']}");self.choose(r,"✓ Confirm");self.assertEqual(self.state()["recurring"][0]["active"],1)
        self.assertEqual(self.state(self.b)["recurring"],[])
    def test_opt_in_and_dedup_quiet_unlink(self):
        send=Mock();self.assertEqual(SC.run_batch(send,self.now)["sent"],0);send.assert_not_called()
        r=self.cb("m:schedule:daily");code=self.code(r,"✓ Confirm");self.assertIn("no longer active",self.cb(code,202)[1])
        self.assertIn("saved",self.cb(code,n=9000)[1]);self.assertIn("Already",self.cb(code,n=9000)[1])
        self.assertEqual(SC.run_batch(send,self.now.replace(hour=23))["sent"],0)
        self.assertEqual(SC.run_batch(send,self.now)["sent"],1);self.assertEqual(send.call_args.args[0],101)
        self.assertEqual(SC.run_batch(send,self.now)["sent"],0);self.assertEqual(send.call_count,1)
        with L.connect(True) as c:L.telegram_unlink(c,self.a);self.assertEqual(SC.read(c,self.a)[0],"{}")
        self.assertEqual(SC.run_batch(send,self.now)["sent"],0)
    def test_preferences_hour_and_stale(self):
        r=self.cb("m:schedule:hour");r=self.send("10");self.choose(r,"✓ Confirm")
        r=self.cb("m:schedule:budget")
        with L.connect(True) as c:c.update("users",[("id","eq",self.a)],{"telegram_schedule":"{}"})
        self.assertIn("changed",self.choose(r,"✓ Confirm")[1])
        with L.connect() as c:self.assertEqual(SC.read(c,self.a)[1],SC.DEFAULT)
    def test_due_budget_and_ambiguous_transport(self):
        with L.connect(True) as c:
            w=L.wallets(c,self.a)[0]["id"]
            L.save_recurring(c,self.a,{"name":"Private rent","kind":"expense","amount":100,"wallet_id":w,"category":"Bills","due":L.today(),"interval":"monthly"})
            L.save_budget(c,self.a,{"category":"Food","period":"daily","limit_amount":100})
            L.add_entry(c,self.a,{"kind":"expense","amount":90,"wallet_id":w,"category":"Food","note":"Private note"})
        self.choose(self.cb("m:schedule:due"),"✓ Confirm");self.choose(self.cb("m:schedule:budget"),"✓ Confirm")
        send=Mock(side_effect=OSError("ambiguous transport"));self.assertEqual(SC.run_batch(send,self.now)["sent"],0)
        self.assertIn("Due: 1",send.call_args.args[1]);self.assertIn("Budget alert: 1",send.call_args.args[1]);self.assertNotIn("Private",send.call_args.args[1].split("\n",1)[1])
        send.reset_mock();self.assertEqual(SC.run_batch(send,self.now)["sent"],0);send.assert_not_called()
        with patch.dict("os.environ",{"TELEGRAM_DAILY_SUMMARY":"1","TELEGRAM_SCHEDULE_ENABLED":"0"}),patch("bot.api") as real:
            bot.daily("fixture");real.assert_not_called()
    def test_privacy_recheck_after_reservation(self):
        self.choose(self.cb("m:schedule:daily"),"✓ Confirm")
        old_claim=SC.claim
        def unlink_after_claim(c,u,tid,epoch,raw,key):
            result=old_claim(c,u,tid,epoch,raw,key)
            L.telegram_unlink(c,u)
            return result
        send=Mock()
        with patch.object(SC,"claim",side_effect=unlink_after_claim):
            self.assertEqual(SC.run_batch(send,self.now)["sent"],0)
        send.assert_not_called()
if __name__=="__main__":unittest.main()
