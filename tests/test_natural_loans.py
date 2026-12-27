import tempfile,time,unittest
from pathlib import Path
import natural_loans as NL,ledger as L,bot
class NaturalLoansTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();L.DB=str(Path(self.tmp.name)/'db.sqlite');L.init();self.a=L.create_user('alice','fixture-password-one');self.b=L.create_user('bob','fixture-password-two');self.n=2000
  with L.connect(True) as c:
   for u,t in [(self.a,101),(self.b,202)]:k=L.link_code(c,u);L.confirm_link(c,u,L.redeem(c,t,k))
   self.wallets=L.wallets(c,self.a)
 def tearDown(self):self.tmp.cleanup()
 def msg(self,text,tid=101,callback=False,n=None):
  if n is None:self.n+=1;n=self.n
  m={'chat':{'type':'private','id':tid},'date':int(time.time())};u={'update_id':n,'callback_query':{'id':str(n),'from':{'id':tid},'data':text,'message':m}} if callback else {'update_id':n,'message':{**m,'from':{'id':tid},'text':text}}
  return bot.handle(u)
 def test_examples(self):
  for text,kind,person,amount in [('Dhar dilam Rohan ke 500 TK cash','lend','Rohan','500'),('Rohan ke 500 TK dhar dilam cash theke','lend','Rohan','500'),('রোহানকে ৫০০ টাকা বিকাশ থেকে ধার দিলাম','lend','রোহান','500'),('রোহানের কাছ থেকে ১০০০ টাকা ধার নিলাম','borrow','রোহান','1000'),('Rohan theke 200 tk ferot pailam','collect','Rohan','200'),('Loan dilam 2000 rohan ke cash','lend','rohan','2000'),('Loan dilam 2000 rohan cash','lend','rohan','2000'),('rohan ke 2000 loan dilam cash','lend','rohan','2000'),('Loan nilam 500 Karim theke bkash','borrow','Karim','500'),('Rohan theke loan ferot pelam 300 cash','collect','Rohan','300'),('Karim ke loan ferot dilam 200 bkash','repay','Karim','200')]:
   k,d=NL.parse(text,self.wallets);self.assertEqual((k,d['person'],d['amount']),(kind,person,amount))
  k,d=NL.parse('Dhar er TK ferot pailam',self.wallets);self.assertEqual(k,'collect');self.assertNotIn('amount',d);self.assertNotIn('person',d)
  k,d=NL.parse('Dhar dilam Rohan ke 500 TK cash/bkash',self.wallets);self.assertNotIn('wallet_id',d)
  self.assertIsNone(NL.parse('dhar dilam 300 Rahim cash',self.wallets));self.assertIsNone(NL.parse('lend 300 to Rahim cash',self.wallets));self.assertIsNone(NL.parse('I like cash',self.wallets))
  for x in ['Rohan ke 500 tk dhar dilam na','dhar dilam Rohan 500 600 cash','dhar dilam Rohan -500 cash','dhar dilam Rohan 500 cash ferot pailam','Rohan ke 500 tk dhar dilam?']:
   with self.assertRaises(L.Invalid):NL.parse(x,self.wallets)
 def test_loan_dilam_word_order_regression(self):
  for text,kind,person,amount,wallet in [
   ('Loan dilam 2000 rohan ke cash','lend','rohan','2000','Cash'),
   ('Loan dilam 2000 rohan cash','lend','rohan','2000','Cash'),
   ('Rohan ke 2000 TK loan dilam cash theke','lend','Rohan','2000','Cash'),
   ('Loan nilam 500 Karim bkash','borrow','Karim','500','bKash'),
   ('করিমের কাছ থেকে ৫০০ টাকা লোন নিলাম বিকাশে','borrow','করিম','500','bKash'),
   ('রোহানকে ২০০০ টাকা লোন দিলাম ক্যাশ থেকে','lend','রোহান','2000','Cash'),
   ('loan er 200 tk ferot pailam Rohan theke cash','collect','Rohan','200','Cash'),
   ('Rohan ke 200 tk loan ferot dilam cash','repay','Rohan','200','Cash')]:
   with self.subTest(text=text):
    k,d=NL.parse(text,self.wallets);self.assertEqual((k,d['person'],d['amount'],d['wallet_id']),(kind,person,amount,next(w['id'] for w in self.wallets if w['name']==wallet)))
  for text in ['Loan dilam 2000 Rohan cash na','Loan dilam 2000 500 rohan cash','Loan dilam 2000 Rohan cash?','Loan nilam 500 Karim cash ferot dilam']:
   with self.subTest(text=text),self.assertRaises(L.Invalid):NL.parse(text,self.wallets)
  self.assertIsNone(NL.parse('loan 2000 rohan cash',self.wallets))
  r=self.msg('Loan dilam 2000 rohan ke cash');self.assertIn('No balance changed',r[1]);self.assertIn('rohan',r[1]);self.assertIn('2,000.00',r[1]);self.assertIn('Cash',r[1])
  with L.connect() as c:self.assertEqual(L.debts(c,self.a),{})
  self.msg('/cancel')
  r=self.msg('Loan dilam 2000 rohan cash');self.assertIn('No balance changed',r[1]);code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm')
  self.assertNotIn('Saved',self.msg(code,202,True)[1]);self.assertIn('Saved',self.msg(code,101,True,n=9998)[1]);self.msg(code,101,True,n=9998)
  with L.connect() as c:
   self.assertEqual(L.debts(c,self.a)['rohan']['receivable'],200000)
   self.assertEqual(L.debts(c,self.b),{})
   self.assertEqual(next(w['balance'] for w in L.wallets(c,self.a) if w['name']=='Cash'),-200000)
 def test_banglish_variants_cash_default(self):
  cash=next(w['id'] for w in self.wallets if w['name']=='Cash');bkash=next(w['id'] for w in self.wallets if w['name']=='bKash');nagad=next(w['id'] for w in self.wallets if w['name']=='Nagad')
  # (text, kind, person or None, amount or None, wallet_id or None)
  for text,kind,person,amount,wallet in [
   ('loan dilam rohan e 1000','lend','rohan','1000',cash),
   ('loan er TK ferot pailam 500 Rohan er theke','collect','Rohan','500',cash),
   ('Rohan loan er TK ferot dilo','collect','Rohan',None,cash),
   ('Ami loan nilam 200 ayuf er theke','borrow','ayuf','200',cash),
   ('Loan mitiye dici 200','repay',None,'200',cash),
   ('rohan ferot dilo 500','collect','rohan','500',cash),
   ('rohan loan ferot diche 500 bkash e','collect','rohan','500',bkash),
   ('rohan dhar ferot diyeche 500','collect','rohan','500',cash),
   ('loan mitiye dilam 200 karim ke','repay','karim','200',cash),
   ('karim er loan mitiye disi 200 nagad','repay','karim','200',nagad),
   ('porishodh kore dilam 200','repay',None,'200',cash),
   ('loan shodh kore dilam 200 karim ke','repay','karim','200',cash),
   ('mitiye dilam loan 200 karim ke','repay','karim','200',cash),
   ('rohan loan mitiye dilo 500','collect','rohan','500',cash),
   ('karim porishodh korlo 300 bkash','collect','karim','300',bkash),
   ('ayuf er kach theke 200 tk loan nilam','borrow','ayuf','200',cash),
   ('rohan ke 1000 tk loan dici','lend','rohan','1000',cash),
   ('dhar kore nilam 300 karim er theke','borrow','karim','300',cash),
   ('রোহান ফেরত দিলো ৫০০','collect','রোহান','500',cash),
   ('লোন মিটিয়ে দিছি ২০০','repay',None,'200',cash),
   ('loan dilam rohan 1000 cash/bkash','lend','rohan','1000',None)]:
   with self.subTest(text=text):
    k,d=NL.parse(text,self.wallets);self.assertEqual(k,kind)
    self.assertEqual(d.get('person'),person);self.assertEqual(d.get('amount'),amount);self.assertEqual(d.get('wallet_id'),wallet)
 def test_missing_amount_person_and_cash_confirm(self):
  # Amount nai: invent na kore amount chaibe; wallet Cash default confirm-e dekhabe.
  r=self.msg('Loan dilam 1000 rohan ke');self.assertIn('Lend',r[1]);self.assertIn('Wallet: Cash',r[1]);self.assertIn('No balance changed',r[1]);self.msg('/cancel')
  # Existing receivable thakle ferot dilo (amount chara) amount chaibe, tarpor confirm.
  r=self.msg('loan dilam rohan e 1000');code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1])
  r=self.msg('Rohan loan er TK ferot dilo');self.assertIn('Enter BDT amount',r[1])
  r=self.msg('500');self.assertIn('Collect',r[1]);self.assertIn('Rohan',r[1]);self.assertIn('Wallet: Cash',r[1]);self.assertIn('No balance changed',r[1])
  code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1])
  with L.connect() as c:self.assertEqual(L.debts(c,self.a)['rohan']['receivable'],50000)
  # Name nai + ekta matro payable: auto-match, confirm screen-e name+Cash.
  r=self.msg('Ami loan nilam 200 ayuf er theke');self.assertIn('Wallet: Cash',r[1]);code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1])
  r=self.msg('Loan mitiye dici 200');self.assertIn('Repay',r[1]);self.assertIn('ayuf',r[1]);self.assertIn('Wallet: Cash',r[1]);self.assertIn('No balance changed',r[1]);self.msg('/cancel')
  # Dui payable thakle guess na kore name chaibe.
  r=self.msg('loan nilam 300 karim er theke');code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1])
  r=self.msg('Loan mitiye dici 200');self.assertIn("person's name",r[1]);self.msg('/cancel')
  # Income/expense wallet chara Cash default.
  r=self.msg('baba theke 500 tk pailam');self.assertIn('Wallet: Cash',r[1]);self.msg('/cancel')
  r=self.msg('khawadawa 100 tk khoroch korlam');self.assertIn('Wallet: Cash',r[1]);self.msg('/cancel')
  r=self.msg('expense 100 food');self.assertIn('Wallet: Cash',r[1]);self.msg('/cancel')
 def test_natural_confirm_and_isolation(self):
  r=self.msg('Rohan ke 500 TK dhar dilam cash theke');self.assertIn('No balance changed',r[1]);self.assertIn('Rohan',r[1]);code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm')
  with L.connect() as c:self.assertEqual(L.debts(c,self.a),{})
  r=self.msg(code,202,True);self.assertNotIn('Saved',r[1]);r=self.msg(code,101,True,n=9999);self.assertIn('Saved',r[1]);self.msg(code,101,True,n=9999)
  with L.connect() as c:self.assertEqual(L.debts(c,self.a)['Rohan']['receivable'],50000);self.assertEqual(L.debts(c,self.b),{})
 def test_missing_fields(self):
  r=self.msg('Dhar er TK ferot pailam');self.assertIn('Enter BDT amount',r[1]);r=self.msg('200');self.assertIn("person's name",r[1]);self.msg('/cancel')
  r=self.msg('Dhar dilam Rohan ke 500 TK cash/bkash');self.assertIn('Choose a wallet',r[1]);self.msg('/cancel')

 def test_natural_income_expense(self):
  a=self.msg('খাবারে ১০০ টাকা খরচ করলাম cash থেকে');self.assertIn('No balance changed',a[1]);self.assertIn('Food',a[1]);code=next(b['callback_data'] for row in a[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1]);
  a=self.msg('baba theke 500 tk pailam bkash e');self.assertIn('No balance changed',a[1]);self.assertIn('Family',a[1]);code=next(b['callback_data'] for row in a[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1]);
  with L.connect() as c:self.assertEqual(L.summary(c,self.a,L.today(),L.today())['income'],50000);self.assertEqual(L.summary(c,self.a,L.today(),L.today())['expenses'],10000);self.assertEqual(L.summary(c,self.b,L.today(),L.today())['income'],0)

 def test_natural_transfer(self):
  r=self.msg('cash theke bkash e 500 tk transfer korlam');self.assertIn('No balance changed',r[1]);code=next(b['callback_data'] for row in r[3]['inline_keyboard'] for b in row if b['text']=='✓ Confirm');self.assertIn('Saved',self.msg(code,101,True)[1]);
  with L.connect() as c:
   vals={w['name']:w['balance'] for w in L.wallets(c,self.a)};self.assertEqual(vals['Cash'],-50000);self.assertEqual(vals['bKash'],50000);self.assertEqual(sum(vals.values()),0)
