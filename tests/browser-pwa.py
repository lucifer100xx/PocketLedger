import os,sys,tempfile,threading
from pathlib import Path
sys.path.insert(0,os.getcwd())
from playwright.sync_api import sync_playwright
import ledger as L,server as S
with tempfile.TemporaryDirectory() as tmp:
 L.DB=str(Path(tmp)/'pwa.sqlite');L.init();L.create_user('pwa_qa','synthetic-password-123')
 server=S.ThreadingHTTPServer(('127.0.0.1',0),S.Handler);S.ORIGIN=f'http://127.0.0.1:{server.server_port}';threading.Thread(target=server.serve_forever,daemon=True).start()
 try:
  with sync_playwright() as pw:
   b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE') or None,headless=True,args=['--no-sandbox','--disable-dev-shm-usage','--no-zygote'])
   ctx=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,service_workers='allow')
   p=ctx.new_page();errs=[];p.on('pageerror',lambda e:errs.append(str(e)))
   p.goto(S.ORIGIN);p.locator('#login').wait_for(state='visible',timeout=15000)
   p.wait_for_function("navigator.serviceWorker.controller!==null",timeout=15000)
   cdp=ctx.new_cdp_session(p);cdp.send('Page.enable')
   manifest=cdp.send('Page.getAppManifest');print('manifest',manifest.get('url'),manifest.get('errors'),flush=True)
   assert manifest.get('url').endswith('/manifest.webmanifest') and not manifest.get('errors')
   install=cdp.send('Page.getInstallabilityErrors');print('installability',install,flush=True)
   assert not install.get('installabilityErrors'),install
   assert p.locator('#login [data-install-app]').is_visible()
   # Verify fallback or native prompt invocation deterministically using a synthetic event.
   p.evaluate("""() => {window.qaPromptCalls=0;const e=new Event('beforeinstallprompt',{cancelable:true});e.prompt=async()=>{window.qaPromptCalls++};e.userChoice=Promise.resolve({outcome:'dismissed'});window.dispatchEvent(e)}""")
   p.locator('#login [data-install-app]').click()
   p.wait_for_function('window.qaPromptCalls===1')
   p.locator('#login [data-install-app]').click()
   p.locator('#install-help').wait_for(state='visible')
   p.locator('#install-help').get_by_role('button',name='Got it · বুঝেছি').click()
   p.locator('#auth-form input[name=username]').fill('pwa_qa')
   p.locator('#auth-form input[name=password]').fill('synthetic-password-123')
   p.get_by_role('button',name='Sign in',exact=True).click()
   p.locator('#shell').wait_for(state='visible')
   assert 'pwa_qa' in p.locator('#user').inner_text()
   p.locator('#mobile [data-page=more]').click()
   p.locator('#content [data-page=settings]').click()
   assert p.locator('#content [data-install-app]').is_visible()
   print('Install buttons, prompt, fallback, login and mobile settings passed',flush=True)
   assert p.evaluate('caches.keys()')==[]
   status=p.evaluate("fetch('/api/state').then(r=>r.status)");assert status==200
   assert p.evaluate('caches.keys()')==[]
   ctx.set_offline(True)
   response=p.goto(S.ORIGIN)
   assert response.status==503
   assert 'Internet connection needed' in p.locator('body').inner_text()
   assert 'pwa_qa' not in p.locator('body').inner_text()
   assert p.evaluate('caches.keys()')==[]
   ctx.set_offline(False);p.goto(S.ORIGIN);p.locator('#shell').wait_for(state='visible')
   assert p.evaluate('caches.keys()')==[]
   print('Offline fallback hides finance; reconnect restores real session; no cache entries',flush=True)
   assert not errs,errs
   b.close()
 finally:
  server.shutdown();server.server_close()
