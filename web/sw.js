'use strict';
// A finance app should not retain private records in Cache Storage.
// No API calls, POSTs, setup links, receipts, downloads, or cross-origin requests
// are intercepted; even the root document is network-only.
self.addEventListener('install', event => {
  event.waitUntil(self.skipWaiting());
});
self.addEventListener('activate', event => {
  event.waitUntil(self.clients.claim());
});
self.addEventListener('fetch', event => {
  const r = event.request;
  const url = new URL(r.url);
  if (r.method !== 'GET' || r.mode !== 'navigate' ||
      url.origin !== self.location.origin || url.pathname !== '/' || url.search) return;
  event.respondWith(fetch(r, { cache: 'no-store' }).catch(() => new Response(
    '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#24594f"><title>PocketLedger — Offline</title><style>body{font:1rem system-ui,sans-serif;background:#f6f2e7;color:#173a30;display:grid;place-items:center;min-height:90vh;margin:1rem}main{max-width:27rem}a{display:inline-block;padding:.8rem 1.3rem;background:#24594f;color:#fff;border-radius:.8rem;text-decoration:none}</style></head><body><main><h1>PocketLedger</h1><h2>Internet connection needed</h2><p>Your financial information is not stored in the app cache. Connect to the internet to open your private ledger.</p><p lang="bn">ইন্টারনেট সংযোগ চালু করে আবার চেষ্টা করুন।</p><a href="/">Try again · আবার চেষ্টা করুন</a></main></body></html>',
    {status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"}}
  )));
});
