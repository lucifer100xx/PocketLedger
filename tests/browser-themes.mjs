import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const pw=await import(process.env.PL_PLAYWRIGHT_MODULE||'playwright');const {chromium}=pw.default||pw;
const dir=mkdtempSync(join(tmpdir(),'pl-themes-')),origin='http://127.0.0.1:8817',env={...process.env,LEDGER_DB:join(dir,'fixture.sqlite'),PUBLIC_SIGNUP:'0',PUBLIC_ORIGIN:origin,HOST:'127.0.0.1',PORT:'8817',SUPABASE_URL:'',SUPABASE_SERVICE_ROLE_KEY:''};
execFileSync('python3',['-c',`import ledger as L
L.init()
a=L.create_user('artfixture','fixture-password-1234',mode='owner')
b=L.create_user('otherfixture','fixture-password-1234')
with L.connect(True) as c:
    ws=L.wallets(c,a)
    for w,amount in zip(ws,[4500,13000,6200,1150]):
        L.add_entry(c,a,{"kind":"income","amount":str(amount),"wallet_id":w["id"],"category":"Family","person":"Baba","note":"Allowance"})
    L.add_entry(c,a,{"kind":"expense","amount":"100","wallet_id":ws[0]["id"],"category":"Food","note":"Lunch"})
    L.add_entry(c,a,{"kind":"expense","amount":"60","wallet_id":ws[0]["id"],"category":"Transport","note":"Bus fare"})
    L.add_entry(c,a,{"kind":"lend","amount":"500","wallet_id":ws[0]["id"],"category":"Loans","person":"Rohan"})
    L.save_budget(c,a,{"category":"Food","period":"monthly","limit_amount":"4000"})
    L.save_budget(c,a,{"category":"Transport","period":"monthly","limit_amount":"2000"})
`],{env,stdio:'inherit'});
const srv=spawn('python3',['server.py'],{env,stdio:'ignore'});let browser;
try{
 for(let n=0;n<50;n++){try{if((await fetch(origin+'/health')).ok)break}catch{}await new Promise(r=>setTimeout(r,150))}
 browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE||undefined,args:['--no-sandbox']});
 const ctx=await browser.newContext({viewport:{width:1440,height:1000}}),p=await ctx.newPage(),errors=[];
 p.on('pageerror',e=>errors.push(e.message));p.on('response',r=>{if(r.url().includes('/art/')&&r.status()!==200)errors.push(r.url()+': '+r.status())});
 async function login(page,user){await page.goto(origin);await page.locator('#login').waitFor({state:'visible'});await page.locator('#auth-form input[name=username]').fill(user);await page.locator('#auth-form input[name=password]').fill('fixture-password-1234');await page.locator('#auth-form button.primary').click();await page.locator('#shell').waitFor({state:'visible'});}
 const profile=async page=>await page.evaluate(async()=>await (await fetch('/api/state')).json());
 async function go(page,name){let link=page.locator('[data-page="'+name+'"]:visible').first();if(!await link.count()){await page.locator('[data-page=more]:visible').click();link=page.locator('[data-page="'+name+'"]:visible').first()}await link.click();}
 async function theme(t){await p.locator('#theme-switch').selectOption(t);await p.waitForFunction(t=>document.documentElement.dataset.theme===t&&!document.querySelector('#theme-switch').disabled,t);assert.equal((await profile(p)).profile.theme,t)}
 async function within(width){await p.setViewportSize({width,height:900});await p.waitForTimeout(120);const overflow=await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1?Array.from(document.querySelectorAll('body *')).filter(e=>e.getBoundingClientRect().right>innerWidth+1&&getComputedStyle(e).display!=='none').slice(0,10).map(e=>[e.tagName,e.className,e.id,Math.round(e.getBoundingClientRect().right)]):[]);assert.deepEqual(overflow,[],'overflow at '+width+' '+await p.locator('#title').innerText());}
 await login(p,'artfixture');assert.equal(await p.locator('html').getAttribute('data-theme'),'everyday');
 assert.equal(await p.locator('#theme-switch option').count(),2);
 const before=await profile(p);assert.equal(before.profile.theme,'sage');await theme('everyday');
 for(const t of ['everyday','pocketbook']){
  if(t!=='everyday')await theme(t);
  await p.reload();await p.locator('#shell').waitFor({state:'visible'});assert.equal(await p.locator('html').getAttribute('data-theme'),t);
  for(const width of [320,393,768,1440]){await within(width);if(process.env.PL_SCREENSHOTS&&[393,1440].includes(width))await p.screenshot({path:join(process.env.PL_SCREENSHOTS,t+'-'+width+'.png'),fullPage:true});}
  const after=await profile(p);assert.deepEqual(after.entries,before.entries);assert.deepEqual(after.wallets,before.wallets);assert.equal(after.profile.default_wallet,before.profile.default_wallet);
  assert.equal(await p.getByText('Receivable',{exact:true}).first().isVisible(),true);
  for(const name of ['transactions','wallets','budgets','reports','calendar','goals','debts','recurring','telegram','settings']){await within(1440);await go(p,name);await within(320);await within(393);}
  await go(p,'overview');await within(1440);
  await p.locator('#add').click();await p.locator('#dialog').waitFor({state:'visible'});await p.locator('#close').click();
 }
 await go(p,'settings');assert.equal(await p.locator('#settings-form select[name=theme] option').count(),2);await p.locator('#settings-form select[name=theme]').selectOption('everyday');const settingResponse=p.waitForResponse(r=>r.url().endsWith('/api/settings')&&r.request().method()==='POST');await p.locator('#settings-form button.primary').click();const saved=await settingResponse;assert.equal(saved.status(),200,await saved.text());await p.waitForFunction(()=>document.documentElement.dataset.theme==='everyday');
 const phone=await browser.newContext({viewport:{width:393,height:852}});const q=await phone.newPage();await login(q,'artfixture');assert.equal(await q.locator('html').getAttribute('data-theme'),'everyday');await phone.close();
 const other=await browser.newContext();const o=await other.newPage();await login(o,'otherfixture');assert.equal((await profile(o)).profile.theme,'sage');assert.equal((await profile(o)).entries.length,0);await other.close();
 assert.deepEqual(errors,[]);console.log('Both themes persist after reload, settings and second device; all 11 pages fit mobile and desktop, account isolation, entry dialog, actual local assets and original financial state verified.');
}finally{await browser?.close();srv.kill();rmSync(dir,{recursive:true,force:true})}
