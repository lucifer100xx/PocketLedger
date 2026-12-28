import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const handlers = {};
let fail = false, requests = [];
const self = {location:{origin:'https://ledger.example'},addEventListener:(type,fn)=>handlers[type]=fn,skipWaiting:async()=>{},clients:{claim:async()=>{}}};
vm.runInNewContext(readFileSync(new URL('../web/sw.js',import.meta.url),'utf8'),{
  self, URL, Response, fetch:async (request,options)=>{
    requests.push([request,options]);
    if(fail)throw Error('offline');
    return new Response('network only');
  }
});
for(const type of ['install','activate']){
  let job;handlers[type]({waitUntil:p=>job=p});
  await job;
}
function fetchEvent(path,method='GET',mode='navigate'){
  let response;
  handlers.fetch({request:{url:path,method,mode},respondWith:r=>{response=r}});
  return response;
}
for(const [path,method,mode] of [
 ['/api/state','GET','cors'],['/api/receipt?entry=1'],['/api/entries','POST','cors'],
 ['/setup?token=secret'],['/?token=secret'],['/api/backup'],['/app.js','GET','no-cors'],
 ['https://other.example/']
]){
 const url=path.startsWith('http')?path:'https://ledger.example'+path;
 assert.equal(fetchEvent(url,method,mode),undefined,'Unexpected interception: '+url);
}
assert.equal(await (await fetchEvent('https://ledger.example/')).text(),'network only');
assert.equal(requests[0][1].cache,'no-store');
fail=true;
const fallback=await fetchEvent('https://ledger.example/');
assert.equal(fallback.status,503);
assert.equal(fallback.headers.get('Cache-Control'),'no-store');
assert.match(await fallback.text(),/Internet connection needed/);
assert.equal(requests.length,2);
console.log('PWA worker: network-only root, private endpoints bypassed, offline fallback passed.');
