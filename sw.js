// Bollette Pro — Service Worker PWA con notifica aggiornamento
const CACHE_NAME = 'bollette-pro-pwa-v1';
const CORE_ASSETS = [
  './',
  './index.html',
  './manifest.webmanifest',
  './icon.svg',
  './icon-192.png',
  './icon-512.png',
  './arera_offers.js',
  './arera_offers.json'
];

self.addEventListener('install', function(event) {
  event.waitUntil(
    caches.open(CACHE_NAME).then(function(cache) {
      return cache.addAll(CORE_ASSETS).catch(function() {
        // Non blocca l'installazione se un singolo asset opzionale non risponde
      });
    })
  );
  // NON chiamiamo skipWaiting() automaticamente: lasciamo che index.html mostri
  // il banner "Nuova versione disponibile" e aggiorni al clic dell'utente!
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

  // Lascia passare senza interferire le chiamate esterne (Gemini API, CDN, ARERA, ecc.)
  if (url.origin !== self.location.origin) return;

  // Network-First per HTML e Open Data ARERA (sempre dati freschi se online, fallback cache se offline)
  var isDynamic = req.mode === 'navigate' ||
    /\/(index\.html|arera_offers\.json|arera_offers\.js)$/i.test(url.pathname) ||
    url.pathname.endsWith('/');

  if (isDynamic) {
    event.respondWith(
      fetch(req).then(function(networkRes) {
        if (networkRes && networkRes.status === 200) {
          var copy = networkRes.clone();
          caches.open(CACHE_NAME).then(function(cache) { cache.put(req, copy); });
        }
        return networkRes;
      }).catch(function() {
        return caches.match(req).then(function(cached) {
          return cached || caches.match('./index.html');
        });
      })
    );
    return;
  }

  // Cache-First con aggiornamento in background per icone, manifest, PDF
  event.respondWith(
    caches.match(req).then(function(cached) {
      var fetchPromise = fetch(req).then(function(networkRes) {
        if (networkRes && networkRes.status === 200) {
          var copy = networkRes.clone();
          caches.open(CACHE_NAME).then(function(cache) { cache.put(req, copy); });
        }
        return networkRes;
      }).catch(function() { return cached; });
      return cached || fetchPromise;
    })
  );
});
