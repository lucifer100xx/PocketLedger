const {chromium}=await import(process.env.PL_PLAYWRIGHT_MODULE||'playwright');
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const dir=mkdtempSync(join(tmpdir(),'pl-ui-')),env={...process.env,LEDGER_DB:join(dir,'fixture.sqlite'),PUBLIC_SIGNUP:'1',PUBLIC_ORIGIN:'http://127.0.0.1:8815',HOST:'127.0.0.1',PORT:'8815',TELEGRAM_BOT_USERNAME:'pocketledger_fixture_bot',SUPABASE_URL:'',SUPABASE_SERVICE_ROLE_KEY:''};
const run=(code,extra=[])=>execFileSync('python',['-c',code,...extra],{cwd:process.cwd(),env,encoding:'utf8'}).trim();
run("import ledger as L;L.init();L.create_user('ownerfixture','fixture-password-1234',mode='owner')");
const srv=spawn('python',['server.py'],{env,stdio:'ignore'});
let browser;
try{
 for(let n=0;n<40;n++){try{const r=await fetch(env.PUBLIC_ORIGIN+'/health');if(r.ok)break}catch{}await new Promise(r=>setTimeout(r,150))}
 browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE||undefined,args:['--no-sandbox']});
 const a=await browser.newContext({viewport:{width:393,height:852}}),b=await browser.newContext({viewport:{width:1440,height:1000}});
 const x=await a.newPage(),y=await b.newPage();x.setDefaultTimeout(90000);y.setDefaultTimeout(90000);
 const signup=async(p,n)=>{p.on('dialog',d=>d.accept());await p.goto(env.PUBLIC_ORIGIN);await p.locator('#auth-form input[name=username]').fill(n);await p.locator('#auth-form input[name=password]').fill('fixture-password-2026');await p.locator('#register').click();await p.getByRole('heading',{name:'Settings',exact:true}).waitFor();};
 await signup(x,'browseralice');await signup(y,'browserbob');
 async function go(p,page){const link=p.locator('[data-page="'+page+'"]:visible').first();if(await link.count())await link.click();else{await p.locator('[data-page=more]:visible').first().click();await p.locator('[data-page="'+page+'"]:visible').first().click();}}
 const tg=(n,id,t)=>JSON.parse(run("import bot,json,sys,time;print(json.dumps(bot.handle({'update_id':int(sys.argv[1]),'message':{'chat':{'type':'private','id':int(sys.argv[2])},'from':{'id':int(sys.argv[2])},'text':sys.argv[3],'date':int(time.time())}})))",[String(n),String(id),t]));
 async function claim(p,tid){await go(p,'telegram');await p.getByRole('button',{name:'Generate secure link'}).click();await p.locator('.link-code').waitFor();const code=(await p.locator('.link-code').innerText()).split(' ')[1];return tg(tid,tid,'/start '+code)[1].split('\n')[1]}
 const ca=await claim(x,101),cb=await claim(y,202);
 // Attempt cross-account approval through the actual web form.
 await y.locator('input[name=confirmation]').fill(ca);await y.getByRole('button',{name:'Confirm connection'}).click();await y.locator('#pair-error').filter({hasText:'Confirmation unavailable'}).waitFor();
 await x.locator('input[name=confirmation]').fill(ca);await x.getByRole('button',{name:'Confirm connection'}).click();await x.getByRole('heading',{name:'✓ Connected to your Telegram'}).waitFor();
 await y.locator('input[name=confirmation]').fill(cb);await y.getByRole('button',{name:'Confirm connection'}).click();await y.getByRole('heading',{name:'✓ Connected to your Telegram'}).waitFor();
 assert.match(tg(1011,101,'+500 from baba')[1],/Saved/);assert.match(tg(1012,101,'-100 food')[1],/Saved/);assert.match(tg(2021,202,'+250 gift')[1],/Saved/);
 await go(x,'overview');await x.reload();await x.getByText('৳400',{exact:true}).first().waitFor();await go(y,'overview');await y.reload();await y.getByText('৳250',{exact:true}).first().waitFor();
 for(const p of [x,y])for(const width of [320,393,1440]){await p.setViewportSize({width,height:900});assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true)}
 const due=run("import ledger as L;print(L.today())");
 const preview=tg(3001,101,'lend 1000 to Rahim bkash due '+due)[1];assert.match(preview,/No balance changed/);
 const loanCode=preview.match(/\/confirmloan ([A-F0-9]{8})/)[1];
 await x.setViewportSize({width:393,height:852});await go(x,'debts');await x.getByText('No loan history.',{exact:true}).waitFor();
 assert.match(tg(3002,202,'/confirmloan '+loanCode)[1],/unavailable/);
 assert.match(tg(3003,101,'/confirmloan '+loanCode)[1],/Saved/);
 assert.match(tg(3003,101,'/confirmloan '+loanCode)[1],/Already confirmed/);
 // Real visible loan view refreshes without reloading the page.
 await x.locator('.loan-card').filter({hasText:'Rahim'}).getByText('৳1,000',{exact:true}).first().waitFor({timeout:35000});
 const collect=tg(3004,101,'collect 300 from Rahim cash')[1].match(/\/confirmloan ([A-F0-9]{8})/)[1];
 assert.match(tg(3005,101,'/confirmloan '+collect)[1],/Saved/);
 await x.getByRole('button',{name:'Refresh',exact:true}).click();
 await x.locator('.loan-card').filter({hasText:'Rahim'}).getByText('৳700',{exact:true}).first().waitFor();
 await x.getByText('Partially settled',{exact:true}).waitFor();
 await go(y,'debts');await y.getByText('No loan history.',{exact:true}).waitFor();assert.equal(await y.locator('.loan-card').count(),0);
 // Real web add flow with due date is visible from the linked Telegram bot.
 await x.getByRole('button',{name:'Record loan'}).click();
 await x.locator('#fields input[name=amount]').fill('250');
 await x.locator('#fields input[name=person]').fill('Web Friend');
 await x.locator('#fields input[name=loan_due]').fill(due);
 await x.locator('#editor button[type=submit]').click();
 await x.locator('.loan-card').filter({hasText:'Web Friend'}).waitFor();
 assert.match(tg(3006,101,'/loan Web Friend')[1],/৳250.00/);
 for(const width of [320,393,1440]){await x.setViewportSize({width,height:900});assert.equal(await x.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);}
 console.log('Browser UI: legacy two-account pairing, balances ৳400/৳250 isolated, loan confirmation with no premature effect, cross-user rejection, live Loans view sync to ৳700 partial settlement, web due-date form round-trip, 320/393/1440 widths passed.');
}finally{if(browser)await browser.close();srv.kill();rmSync(dir,{recursive:true,force:true})}
