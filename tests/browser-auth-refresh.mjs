const pw=await import(process.env.PL_PLAYWRIGHT_MODULE||'playwright');const {chromium}=pw.default||pw;
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const dir=mkdtempSync(join(tmpdir(),'pl-auth-')),origin='http://127.0.0.1:8816',env={...process.env,LEDGER_DB:join(dir,'fixture.sqlite'),PUBLIC_SIGNUP:'0',PUBLIC_ORIGIN:origin,HOST:'127.0.0.1',PORT:'8816',SUPABASE_URL:'',SUPABASE_SERVICE_ROLE_KEY:''};
execFileSync('python3',['-c',"import ledger as L;L.init();L.create_user('ownerfixture','fixture-password-1234',mode='owner')"],{env,stdio:'ignore'});
const srv=spawn('python3',['server.py'],{env,stdio:'ignore'});let browser;
try{
 for(let n=0;n<40;n++){try{if((await fetch(origin+'/health')).ok)break}catch{}await new Promise(r=>setTimeout(r,150))}
 browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE||undefined,args:['--no-sandbox']});
 for(const viewport of [{width:393,height:852},{width:1440,height:1000}]){
  const ctx=await browser.newContext({viewport});const p=await ctx.newPage();
  let release,held;const block=()=>{let r;held=new Promise(v=>r=v);release=r};
  block();await p.route('**/api/state?*',async route=>{await held;await route.continue()});
  await p.goto(origin);await p.locator('#auth-pending').waitFor({state:'visible'});assert.equal(await p.locator('#login').isVisible(),false);assert.equal(await p.locator('#shell').isVisible(),false);release();await p.locator('#login').waitFor({state:'visible'});
  await p.locator('#auth-form input[name=username]').fill('ownerfixture');await p.locator('#auth-form input[name=password]').fill('fixture-password-1234');await p.locator('#auth-form button.primary').click();await p.locator('#shell').waitFor({state:'visible'});
  await ctx.addInitScript(()=>{window.loginFlashed=false;new MutationObserver(()=>{const el=document.querySelector('#login');if(el&&!el.hidden&&getComputedStyle(el).display!=='none')window.loginFlashed=true}).observe(document,{subtree:true,childList:true,attributes:true})});
  block();await p.reload();await p.locator('#auth-pending').waitFor({state:'visible'});await p.waitForTimeout(650);assert.equal(await p.locator('#login').isVisible(),false);assert.equal(await p.locator('#shell').isVisible(),false);release();await p.locator('#shell').waitFor({state:'visible'});assert.equal(await p.evaluate(()=>window.loginFlashed),false);
  await p.unroute('**/api/state?*');await p.route('**/api/state?*',route=>route.fulfill({status:503,contentType:'application/json',body:'{"error":"temporary"}'}));await p.reload();await p.locator('#auth-retry').waitFor({state:'visible'});assert.equal(await p.locator('#login').isVisible(),false);assert.equal(await p.locator('#shell').isVisible(),false);await p.unroute('**/api/state?*');await p.locator('#auth-retry').click();await p.locator('#shell').waitFor({state:'visible'});assert.equal(await p.evaluate(()=>window.loginFlashed),false);await ctx.close();console.log('Auth refresh, stale screen, network retry passed',viewport.width);
 }
}finally{await browser?.close();srv.kill();rmSync(dir,{recursive:true,force:true})}
