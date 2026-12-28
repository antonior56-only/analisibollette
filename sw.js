// Bollette Pro — Service Worker PWA con notifica aggiornamento e chiavi cache normalizzate
const CACHE_NAME = 'bollette-pro-pwa-v15';
const CORE_ASSETS = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icon.svg',
  './icon-192.png',
  './icon-512.png',
  './arera_offers.js',
  './arera_offers.json',
  './Manuale_Bollette_Pro.pdf'
];

self.addEventListener('install', function(event) {
  event.waitUntil(
    caches.open(CACHE_NAME).then(function(cache) {
      // Precache non-atomico resiliente: un singolo asset opzionale non blocca gli altri
      return Promise.allSettled(
        CORE_ASSETS.map(function(assetUrl) {
          return cache.add(assetUrl);
        })
      );
    })
  );
});

self.addEventListener('activate', function(event) {
  event.waitUntil(
    caches.keys().then(function(keys) {
      return Promise.all(
        keys.filter(function(k) { return k !== CACHE_NAME; }).map(function(k) { return caches.delete(k); })
      );
    }).then(function() {
      return self.clients.claim();
    })
  );
});

self.addEventListener('message', function(event) {
  if (event && event.data && event.data.type === 'SKIP_WAITING') {
    self.skipWaiting();
  }
});

self.addEventListener('fetch', function(event) {
  var req = event.request;
  if (req.method !== 'GET') return;

  var url;
  try { url = new URL(req.url); } catch (e) { return; }

  // Non intercettare chiamate cross-origin (Gemini API, CDN pdf.js, ARERA, ecc.)
  if (url.origin !== self.location.origin) return;

  // Chiave cache normalizzata senza query string (?t=..., ?v=...) per evitare cache bloat e cache miss offline
  var cleanKey = url.origin + url.pathname;
  var isHtmlNavigation = req.mode === 'navigate' && !/\.(pdf|json|js|png|svg|webmanifest)$/i.test(url.pathname);
  var isDynamicData = isHtmlNavigation ||
    /\/(index\.html|arera_offers\.json|arera_offers\.js)$/i.test(url.pathname) ||
    url.pathname.endsWith('/');

  if (isDynamicData) {
    event.respondWith(
      fetch(req).then(function(networkRes) {
        if (networkRes && networkRes.status === 200) {
          var copy = networkRes.clone();
          caches.open(CACHE_NAME).then(function(cache) {
            cache.put(cleanKey, copy).catch(function() {});
          }).catch(function() {});
        }
        return networkRes;
      }).catch(function() {
        return caches.match(cleanKey, { ignoreSearch: true }).then(function(cached) {
          if (cached) return cached;
          if (isHtmlNavigation) return caches.match('./index.html', { ignoreSearch: true });
          return new Response('Offline', { status: 503, statusText: 'Offline' });
        });
      })
    );
    return;
  }

  // Cache-First con aggiornamento in background per icone, manifest, Manuale PDF
  event.respondWith(
    caches.match(cleanKey, { ignoreSearch: true }).then(function(cached) {
      var fetchPromise = fetch(req).then(function(networkRes) {
        if (networkRes && networkRes.status === 200) {
          var copy = networkRes.clone();
          caches.open(CACHE_NAME).then(function(cache) {
            cache.put(cleanKey, copy).catch(function() {});
          }).catch(function() {});
        }
        return networkRes;
      }).catch(function() {
        return cached || new Response('Offline', { status: 503, statusText: 'Offline' });
      });
      return cached || fetchPromise;
    })
  );
});
