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
 const x=await a.newPage(),y=await b.newPage();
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
 console.log('Browser UI: two self-registered accounts, cross-confirmation rejected, both Telegram identities paired, balances ৳400/৳250 isolated, 320/393/1440 widths.');
}finally{if(browser)await browser.close();srv.kill();rmSync(dir,{recursive:true,force:true})}
