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
