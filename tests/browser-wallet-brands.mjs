import assert from 'node:assert/strict';
import {spawn,execFileSync} from 'node:child_process';
import {mkdtempSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
const pw=await import(process.env.PL_PLAYWRIGHT_MODULE||'playwright');
const {chromium}=pw.default||pw;
const dir=mkdtempSync(join(tmpdir(),'pl-brands-')),origin='http://127.0.0.1:8822';
const env={...process.env,LEDGER_DB:join(dir,'fixture.sqlite'),PUBLIC_SIGNUP:'0',PUBLIC_ORIGIN:origin,HOST:'127.0.0.1',PORT:'8822',SUPABASE_URL:'',SUPABASE_SERVICE_ROLE_KEY:''};
execFileSync('python3',['-c',`import ledger as L
L.init()
u=L.create_user('brandfixture','fixture-password-1234',mode='owner')
with L.connect(True) as c:
 for name,kind in [('বিকাশ Personal','mfs'),('নগদ savings','mfs'),('রকেট personal','mfs'),('Dutch-Bangla Bank','bank'),('BRAC Bank','bank'),('EBL savings','bank'),('ইসলামী ব্যাংক','bank'),('Unknown bank','bank'),('My bKash backup','other'),('Notrocket','mfs')]:
  L.add_wallet(c,u,{'name':name,'kind':kind,'opening':'1234'})
`],{env,stdio:'inherit'});
const srv=spawn('python3',['server.py'],{env,stdio:'ignore'});
let browser;
try {
 for(let n=0;n<50;n++){try{if((await fetch(origin+'/health')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100))}
 browser=await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE||undefined,args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu','--no-zygote','--single-process']});
 const ctx=await browser.newContext({viewport:{width:1440,height:1000}}),page=await ctx.newPage(),errors=[],failed=[];
 // No external traffic for test fixtures.
 await page.route('**/*',r=>r.request().url().startsWith(origin)?r.continue():r.abort());
 page.on('pageerror',e=>errors.push(e.message));
 page.on('response',r=>{if(r.url().includes('/icons/wallet/')&&r.status()!==200)failed.push(r.url())});
 await page.goto(origin);await page.locator('#login').waitFor({state:'visible'});
 await page.locator('#auth-form input[name=username]').fill('brandfixture');
 await page.locator('#auth-form input[name=password]').fill('fixture-password-1234');
 await page.locator('#auth-form button.primary').click();await page.locator('#shell').waitFor({state:'visible'});
 const before=await page.evaluate(async()=>await (await fetch('/api/state')).json());
 const expected={'bKash':'bkash','Nagad':'nagad','Rocket':'rocket','বিকাশ Personal':'bkash','নগদ savings':'nagad','রকেট personal':'rocket','Dutch-Bangla Bank':'dbbl','BRAC Bank':'brac','EBL savings':'ebl','ইসলামী ব্যাংক':'ibbl'};
 const fallback=['Cash','Bank','Unknown bank','My bKash backup','Notrocket'];
 async function check(){
  await page.waitForFunction(()=>Array.from(document.querySelectorAll('.wallet-brand-logo')).every(i=>i.complete&&i.naturalWidth>0));
  const cards=await page.locator('.wallet-panel').evaluateAll(nodes=>nodes.map(n=>({label:n.querySelector('.small').textContent.split(' · ')[0],image:n.querySelector('img')?.getAttribute('src'),svg:!!n.querySelector('.blob svg')})));
  assert.equal(cards.length,Object.keys(expected).length+fallback.length);
  for(const [label,brand] of Object.entries(expected)) assert.equal(cards.find(c=>c.label===label)?.image,'/icons/wallet/'+brand+'.png',label);
  for(const label of fallback){const row=cards.find(c=>c.label===label);assert.ok(row?.svg&&!row.image,label);}
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true,'No horizontal overflow');
 }
 for(const theme of ['pocketbook','everyday']){
  await page.setViewportSize({width:1440,height:1000});
  await page.locator('#theme-switch').selectOption(theme);
  await page.waitForFunction(t=>document.documentElement.dataset.theme===t&&!document.querySelector('#theme-switch').disabled,theme);
  for(const view of ['overview','wallets']){
   await page.locator('[data-page="'+view+'"]:visible').first().click();
   for(const width of [320,393,768,1440]){
    await page.setViewportSize({width,height:900});await check();
    if(theme==='pocketbook'&&view==='wallets'&&[393,1440].includes(width)&&process.env.PL_SCREENSHOTS)await page.screenshot({path:join(process.env.PL_SCREENSHOTS,'wallet-brands-'+width+'.png'),fullPage:true});
   }
  }
 }
 const after=await page.evaluate(async()=>await (await fetch('/api/state')).json());
 assert.deepEqual(after.wallets,before.wallets);assert.deepEqual(after.entries,before.entries);assert.equal(after.profile.default_wallet,before.profile.default_wallet);
 for(const name of ['bkash','nagad','rocket','dbbl','brac','ebl','ibbl']){const r=await fetch(origin+'/icons/wallet/'+name+'.png');assert.equal(r.status,200);assert.match(r.headers.get('content-type'),/image\/png/);assert.equal(r.headers.get('cache-control'),'no-store');}
 assert.deepEqual(errors,[]);assert.deepEqual(failed,[]);
 console.log('PASS: 10 named branded cards, 5 generic fallbacks, English/Bangla aliases, 16 responsive theme/view combinations, 7 local PNG routes; balances and entries unchanged.');
}finally{if(browser)await browser.close();srv.kill();rmSync(dir,{recursive:true,force:true})}
