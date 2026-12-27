import json, re, tempfile, unittest, time, threading, urllib.request, urllib.error, http.cookiejar
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import ledger as L, server as S, bot, store
class PublicPairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/"db.sqlite");L.init()
        self.old_signup,self.old_origin=S.PUBLIC_SIGNUP,S.ORIGIN
        S.PUBLIC_SIGNUP=True
        self.srv=S.ThreadingHTTPServer(("127.0.0.1",0),S.Handler);self.root="http://127.0.0.1:"+str(self.srv.server_port);S.ORIGIN=self.root
        threading.Thread(target=self.srv.serve_forever,daemon=True).start()
    def tearDown(self):
        self.srv.shutdown();self.srv.server_close();self.tmp.cleanup();S.PUBLIC_SIGNUP=self.old_signup;S.ORIGIN=self.old_origin
    def client(self):
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def req(self,c,p,d=None,origin=True,headers=None):
        h={"Content-Type":"application/json","X-Ledger-Request":"1"}
        if origin:h["Origin"]=self.root
        h.update(headers or {})
        r=urllib.request.Request(self.root+p,data=None if d is None else json.dumps(d).encode(),headers=h)
        try:
            with c.open(r) as x:return x.status,json.loads(x.read()) if p!='/api/export.csv' else x.read()
        except urllib.error.HTTPError as e:return e.code,json.loads(e.read())
    def upd(self,n,tid,text,chat=None,date=None,kind="private"):
        return {"update_id":n,"message":{"chat":{"type":kind,"id":tid if chat is None else chat},"from":{"id":tid},"date":int(time.time()) if date is None else date,"text":text}}
    def register(self,c,username):
        r=self.req(c,'/api/register',{"username":username,"password":"fixture-passphrase-2026"})
        self.assertEqual(r[0],200,r)
        return self.req(c,'/api/state')[1]
    def owner(self):L.create_user("test-owner","fixture-owner-passphrase",mode="owner")
    def pair(self,c,tid,n):
        status,link=self.req(c,'/api/telegram/link',{});self.assertEqual(status,200)
        result=bot.handle(self.upd(n,tid,'/start '+link['code']))
        self.assertIn('No ledger access',result[1]);confirm=result[1].split('\n')[1]
        self.assertEqual(self.req(c,'/api/telegram/confirm',{"confirmation":confirm})[0],200)
        return link['code'],confirm
    def test_public_owner_setup_gate_and_separate_accounts(self):
        a,b=self.client(),self.client()
        self.assertFalse(self.req(a,'/api/config')[1]['signup'])
        self.assertEqual(self.req(a,'/api/register',{"username":"stranger","password":"fixture-passphrase-2026"})[0],403)
        self.owner();self.assertTrue(self.req(a,'/api/config')[1]['signup'])
        sa=self.register(a,'alice1');sb=self.register(b,'bob123')
        self.assertNotEqual(sa['profile']['id'],sb['profile']['id'])
        l=self.req(a,'/api/telegram/link',{})[1]
        r=bot.handle(self.upd(1,101,'/start '+l['code']))
        confirmation=r[1].split('\n')[1]
        self.assertIn('Welcome',bot.handle(self.upd(2,101,'/balance'))[1])
        self.assertEqual(self.req(b,'/api/telegram/confirm',{"confirmation":confirmation})[0],400)
        self.assertIn('invalid',bot.handle(self.upd(3,102,'/start '+l['code']))[1].lower())
        self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":confirmation},False)[0],403)
        self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":confirmation})[0],200)
        self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":confirmation})[0],400)
        self.pair(b,202,4)
        self.assertIsNone(bot.handle(self.upd(5,101,'/balance',chat=202)))
        self.assertIsNone(bot.handle(self.upd(6,101,'/balance',kind="group")))
        self.assertIn('Saved',bot.handle(self.upd(7,101,'+500 from baba'))[1])
        self.assertIn('Saved',bot.handle(self.upd(8,101,'-100 food'))[1])
        self.assertIn('Saved',bot.handle(self.upd(9,202,'+250 gift'))[1])
        self.assertIn('Already',bot.handle(self.upd(8,101,'-100 food'))[1])
        self.assertIn('৳400.00',bot.handle(self.upd(10,101,'/balance'))[1])
        self.assertIn('৳250.00',bot.handle(self.upd(11,202,'/balance'))[1])
        self.assertEqual(sum(w["balance"] for w in self.req(a,'/api/state')[1]['wallets']),40000)
        self.assertEqual(sum(w["balance"] for w in self.req(b,'/api/state')[1]['wallets']),25000)
        victim=self.req(a,'/api/state')[1]['entries'][0]['id']
        self.assertEqual(self.req(b,'/api/entries/delete',{"id":victim})[0],400)
        response=bot.handle(self.upd(12,101,'/balance'))
        self.assertEqual(self.req(a,'/api/telegram/unlink',{})[0],200)
        self.assertFalse(bot.deliverable(response))
        self.assertIn('Welcome',bot.handle(self.upd(13,101,'/balance'))[1])
        self.pair(a,303,14)
        self.assertIn('Welcome',bot.handle(self.upd(15,303,'/balance',date=int(time.time())-60))[1])
    def test_recovery_revokes_sessions_and_bot_then_delete_own_account(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'alice1');self.pair(a,101,1)
        self.assertEqual(self.req(b,'/api/login',{"username":"alice1","password":"fixture-passphrase-2026"})[0],200)
        self.assertEqual(self.req(a,'/api/recovery/create',{"current":"wrong"})[0],400)
        code=self.req(a,'/api/recovery/create',{"current":"fixture-passphrase-2026"})[1]['recovery']
        self.assertEqual(self.req(a,'/api/recovery/reset',{"username":"alice1","recovery":code,"new":"new-fixture-password-2026"})[0],200)
        self.assertEqual(self.req(b,'/api/state')[0],401);self.assertEqual(self.req(a,'/api/state')[0],401)
        self.assertEqual(self.req(a,'/api/recovery/reset',{"username":"alice1","recovery":code,"new":"new-fixture-password-2026"})[0],400)
        self.assertIn('Welcome',bot.handle(self.upd(3,101,'/balance'))[1])
        self.assertEqual(self.req(a,'/api/login',{"username":"alice1","password":"new-fixture-password-2026"})[0],200)
        cash=self.req(a,'/api/state')[1]['wallets'][0]['id']
        self.assertEqual(self.req(a,'/api/entries',{"kind":"income","amount":"500","wallet_id":cash,"category":"Family"})[0],200)
        self.assertEqual(self.req(a,'/api/account/delete',{"password":"wrong","confirm":"DELETE"})[0],400)
        self.assertEqual(self.req(a,'/api/account/delete',{"password":"new-fixture-password-2026","confirm":"DELETE"})[0],200)
        self.assertEqual(self.req(a,'/api/state')[0],401)
        self.assertIsNone(L.authenticate('alice1','new-fixture-password-2026'))
    def test_concurrent_claim_only_one_can_confirm(self):
        self.owner();a=self.client();self.register(a,'alice1')
        link=self.req(a,'/api/telegram/link',{})[1]['code']
        with ThreadPoolExecutor(max_workers=2) as ex:
            results=list(ex.map(lambda tid:bot.handle(self.upd(tid,tid,'/start '+link)),[101,202]))
        successful=[r for r in results if 'No ledger access' in r[1]]
        self.assertEqual(len(successful),1)
        code=successful[0][1].split('\n')[1]
        self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":code})[0],200)
        self.assertEqual(self.req(a,'/api/state')[1]['profile']['telegram_id'],successful[0][0])
    def test_rate_persistent_across_requests(self):
        self.owner();a=self.client();self.register(a,'alice1')
        for _ in range(8):self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":"x"*12})[0],400)
        self.assertEqual(self.req(a,'/api/telegram/confirm',{"confirmation":"x"*12})[0],429)
        with L.connect(True) as c:
            self.assertTrue(L.rate(c,'fixture',2,60));self.assertTrue(L.rate(c,'fixture',2,60))
        with L.connect(True) as c:self.assertFalse(L.rate(c,'fixture',2,60))
    def test_supabase_reads_do_not_truncate_under_server_row_cap(self):
        st=object.__new__(store.SupabaseStore)
        rows=[{"id":i,"amount":100} for i in range(1251)]
        def fake(method,table,params=None,**kw):
            query=dict(params);offset=int(query['offset'])
            batch=rows[offset:offset+300]
            return (batch,len(rows)) if kw.get('count') else batch
        with patch.object(st,'_request',side_effect=fake):
            data=st.select('entries',[('user_id','eq',1)])
            self.assertEqual(len(data),1251)
            self.assertEqual(sum(x['amount'] for x in data),125100)
    def test_webhook_private_and_duplicate_update(self):
        self.owner();a=self.client();self.register(a,'alice1');self.pair(a,101,1)
        event=self.upd(12,101,'+500 from baba')
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            self.assertEqual(self.req(a,'/api/telegram/webhook',event,False)[0],403)
            self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,{'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'})[0],200)
            self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,{'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'})[0],200)
            self.assertEqual(send.call_count,2)
            self.assertEqual(sum(w['balance'] for w in self.req(a,'/api/state')[1]['wallets']),50000)

    def test_loan_webhook_confirmation_and_web_state(self):
        self.owner();a,b=self.client(),self.client()
        self.register(a,'loan-alice');self.register(b,'loan-bob');self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            def webhook(n,tid,text):
                self.assertEqual(self.req(a,'/api/telegram/webhook',self.upd(n,tid,text),False,headers)[0],200)
                return send.call_args.args[2]['text']
            preview=webhook(10,101,'lend 1000 to Rahim bkash due '+L.today())
            code=re.search(r'/confirmloan ([A-F0-9]{8})',preview).group(1)
            self.assertIn('No balance changed',preview)
            self.assertEqual(self.req(a,'/api/state')[1]['entries'],[])
            self.assertIn('unavailable',webhook(11,202,'/confirmloan '+code))
            self.assertIn('Saved',webhook(12,101,'/confirmloan '+code))
            self.assertIn('Already confirmed',webhook(12,101,'/confirmloan '+code))
            preview=webhook(13,101,'collect 300 from Rahim cash')
            self.assertIn('No balance changed',preview)
            code2=re.search(r'/confirmloan ([A-F0-9]{8})',preview).group(1)
            self.assertIn('Saved',webhook(14,101,'/confirmloan '+code2))
        state=self.req(a,'/api/state')[1]
        self.assertEqual(state['debts']['Rahim']['receivable'],70000)
        self.assertEqual(state['debts']['Rahim']['next_due'],L.today())
        self.assertEqual(state['summary']['income'],0)
        self.assertEqual(state['summary']['expenses'],0)
        self.assertEqual(sum(w['balance'] for w in state['wallets']),-70000)
        self.assertEqual(self.req(b,'/api/state')[1]['debts'],{})
        self.assertEqual(self.req(b,'/api/state')[1]['entries'],[])
        self.assertIn(b'Loan due date',self.req(a,'/api/export.csv')[1])

    def test_guided_callback_webhook_and_private_web_balance(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'guided-a');self.register(b,'guided-b')
        self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            def webhook(n,tid,text,callback=False):
                event=self.upd(n,tid,text)
                if callback:
                    m=event['message'];event={'update_id':n,'callback_query':{'id':'fixture'+str(n),'from':m['from'],'data':text,'message':{'chat':m['chat'],'date':m['date']}}}
                self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,headers)[0],200)
                return send.call_args.args[2]
            r=webhook(100,101,'expense 25 food cash')
            self.assertIn('No balance changed',r['text'])
            code=next(b['callback_data'] for row in r['reply_markup']['inline_keyboard'] for b in row if b['text']=='✓ Confirm')
            self.assertIn('no longer active',webhook(101,202,code,True)['text'])
            self.assertIn('Saved Expense',webhook(102,101,code,True)['text'])
            self.assertIn('Already',webhook(102,101,code,True)['text'])
            self.assertTrue(any(call.args[1]=='answerCallbackQuery' for call in send.call_args_list))
        state=self.req(a,'/api/state')[1];self.assertEqual(state['summary']['expenses'],2500)
        self.assertEqual(len(state['entries']),1);self.assertEqual(self.req(b,'/api/state')[1]['entries'],[])

    def test_management_webhook_csv_and_edit_web_sync(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'manage-a');self.register(b,'manage-b')
        self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send,patch('bot.api_document',return_value=True) as document:
            def webhook(n,tid,text,callback=False):
                event=self.upd(n,tid,text)
                if callback:
                    m=event['message'];event={'update_id':n,'callback_query':{'id':'fixture'+str(n),'from':m['from'],'data':text,'message':{'chat':m['chat'],'date':m['date']}}}
                self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,headers)[0],200)
                return send.call_args.args[2]
            self.assertIn('Saved',webhook(100,101,'+100 salary')['text'])
            entry=self.req(a,'/api/state')[1]['entries'][0]
            self.assertIn('Edit Amount',webhook(101,101,f"m:edit:{entry['id']}:amount",True)['text'])
            r=webhook(102,101,'150')
            code=next(x['callback_data'] for row in r['reply_markup']['inline_keyboard'] for x in row if x['text']=='✓ Confirm')
            self.assertIn('no longer active',webhook(103,202,code,True)['text'])
            self.assertIn('Entry updated',webhook(104,101,code,True)['text'])
            self.assertEqual(sum(w['balance'] for w in self.req(a,'/api/state')[1]['wallets']),15000)
            r=webhook(105,101,'m:csv:month',True)
            code=next(x['callback_data'] for row in r['reply_markup']['inline_keyboard'] for x in row if x['text']=='✓ Confirm export')
            webhook(106,101,code,True);webhook(106,101,code,True)
            self.assertEqual(document.call_count,1)
            self.assertEqual(document.call_args.args[1],101)
            self.assertIn(b'150.00',document.call_args.args[2]['data'])
            self.assertEqual(self.req(b,'/api/state')[1]['entries'],[])

    def test_planning_webhook_and_web_sync(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'planning-a');self.register(b,'planning-b')
        self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            def webhook(n,tid,text,callback=False):
                event=self.upd(n,tid,text)
                if callback:
                    m=event['message'];event={'update_id':n,'callback_query':{'id':'fixture'+str(n),'from':m['from'],'data':text,'message':{'chat':m['chat'],'date':m['date']}}}
                self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,headers)[0],200)
                return send.call_args.args[2]
            def code(r,label):return next(x['callback_data'] for row in r['reply_markup']['inline_keyboard'] for x in row if x['text']==label)
            r=webhook(101,101,'m:planadd:budgets',True)
            r=webhook(102,101,code(r,'Food'),True);r=webhook(103,101,code(r,'Monthly'),True);r=webhook(104,101,'1500')
            self.assertEqual(self.req(a,'/api/state')[1]['budgets'],[])
            confirmation=code(r,'✓ Confirm')
            self.assertIn('no longer active',webhook(105,202,confirmation,True)['text'])
            self.assertIn('saved',webhook(106,101,confirmation,True)['text'])
            self.assertIn('Already',webhook(106,101,confirmation,True)['text'])
            self.assertEqual(self.req(a,'/api/state')[1]['budgets'][0]['limit_amount'],150000)
            self.assertEqual(self.req(b,'/api/state')[1]['budgets'],[])

    def test_recurring_schedule_webhook_private_sync(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'schedules-a');self.register(b,'schedules-b')
        self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            def webhook(n,tid,text,callback=False):
                event=self.upd(n,tid,text)
                if callback:
                    m=event['message'];event={'update_id':n,'callback_query':{'id':'fixture'+str(n),'from':m['from'],'data':text,'message':{'chat':m['chat'],'date':m['date']}}}
                self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,headers)[0],200)
                return send.call_args.args[2]
            def code(r,label):return next(x['callback_data'] for row in r['reply_markup']['inline_keyboard'] for x in row if x['text']==label)
            r=webhook(201,101,'m:planadd:recurring',True);r=webhook(202,101,'Phone bill')
            r=webhook(203,101,code(r,'Expense'),True);r=webhook(204,101,'500')
            r=webhook(205,101,code(r,'Cash'),True);r=webhook(206,101,code(r,'Bills'),True)
            r=webhook(207,101,L.today());r=webhook(208,101,code(r,'Monthly'),True)
            self.assertEqual(self.req(a,'/api/state')[1]['recurring'],[])
            confirmation=code(r,'✓ Confirm')
            self.assertIn('no longer active',webhook(209,202,confirmation,True)['text'])
            self.assertIn('saved',webhook(210,101,confirmation,True)['text'])
            self.assertEqual(self.req(a,'/api/state')[1]['recurring'][0]['amount'],50000)
            self.assertEqual(self.req(a,'/api/state')[1]['entries'],[])
            self.assertEqual(self.req(b,'/api/state')[1]['recurring'],[])
            r=webhook(211,101,'m:schedule:daily',True);confirmation=code(r,'✓ Confirm')
            self.assertIn('saved',webhook(212,101,confirmation,True)['text'])
            self.assertIn('Already',webhook(212,101,confirmation,True)['text'])
    def test_natural_bangla_webhook_and_profile_isolation(self):
        self.owner();a,b=self.client(),self.client();self.register(a,'natural-alice');self.register(b,'natural-bob');self.pair(a,101,1);self.pair(b,202,2)
        headers={'X-Telegram-Bot-Api-Secret-Token':'fixture-secret'}
        with patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'test-token-only','TELEGRAM_WEBHOOK_SECRET':'fixture-secret'}),patch('bot.api',return_value=True) as send:
            def webhook(n,tid,text,callback=False):
                event=self.upd(n,tid,text)
                if callback:
                    m=event['message'];event={'update_id':n,'callback_query':{'id':'fixture'+str(n),'from':m['from'],'data':text,'message':{'chat':m['chat'],'date':m['date']}}}
                self.assertEqual(self.req(a,'/api/telegram/webhook',event,False,headers)[0],200)
                return send.call_args.args[2]
            self.assertIn('বাংলা',webhook(501,101,'m:lang:bn',True)['text']);self.assertIn('Choose what to do',webhook(502,202,'/menu')['text'])
            r=webhook(503,101,'Rohan ke 500 TK dhar dilam cash theke');self.assertIn('এখনও ব্যালেন্স বদলায়নি',r['text']);self.assertEqual(self.req(a,'/api/state')[1]['entries'],[])
            code=next(x['callback_data'] for row in r['reply_markup']['inline_keyboard'] for x in row if x['text']=='✓ নিশ্চিত করুন')
            self.assertIn('no longer active',webhook(504,202,code,True)['text']);self.assertIn('সেভ হয়েছে',webhook(505,101,code,True)['text']);webhook(505,101,code,True)
            self.assertEqual(self.req(a,'/api/state')[1]['debts']['Rohan']['receivable'],50000);self.assertEqual(self.req(b,'/api/state')[1]['entries'],[])
            self.assertIn('মোট পাওনা',webhook(506,101,'/loans')['text']);self.assertIn('English',webhook(507,101,'m:lang:en',True)['text'])
            self.assertIn('Choose what to do',webhook(508,101,'/menu')['text'])

if __name__=='__main__':unittest.main()
