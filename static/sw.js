/*
 * droid-wms Service Worker
 *
 * Regole (pensate per ngrok free + riavvii del S22):
 *  - Richieste cross-origin (CDN ZXing, risorse ngrok): mai toccate.
 *  - Navigazioni, /login, /api/ e /sw.js: Network-Only. Il SW non chiama
 *    respondWith(), quindi il browser gestisce la richiesta come se il SW non
 *    ci fosse: la pagina intermedia di ngrok, i 502/503/504 al riavvio e i
 *    redirect al login arrivano all'utente così come sono e non restano mai in cache.
 *  - Asset statici same-origin (/static/...): Cache-First con aggiornamento in
 *    background. Si salvano solo risposte res.ok && res.type === 'basic' e
 *    mai HTML (es. pagina intermedia ngrok servita al posto di un .js/.css).
 *  - Nessun fallback offline per la navigazione: offline vale la pagina di
 *    errore del browser, non una copia vecchia dell'app.
 */
const CACHE_NAME = 'droid-wms-static-v6.1.4';
const STATIC_PREFIX = '/static/';
const NETWORK_ONLY_PATHS = ['/login', '/sw.js'];

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

function isCacheableResponse(res) {
  if (!res || !res.ok || res.type !== 'basic') return false;
  const type = (res.headers.get('content-type') || '').toLowerCase();
  return !type.includes('text/html');
}

async function cacheFirstWithRefresh(event, request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);

  const refresh = fetch(request)
    .then(async (res) => {
      if (isCacheableResponse(res)) await cache.put(request, res.clone());
      return res;
    })
    .catch(() => null);

  if (cached) {
    event.waitUntil(refresh);
    return cached;
  }
  const fresh = await refresh;
  return fresh || Response.error();
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  if (request.mode === 'navigate') return;

  let url;
  try {
    url = new URL(request.url);
  } catch {
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/') || NETWORK_ONLY_PATHS.includes(url.pathname)) return;
  if (!url.pathname.startsWith(STATIC_PREFIX)) return;

  event.respondWith(cacheFirstWithRefresh(event, request));
});
