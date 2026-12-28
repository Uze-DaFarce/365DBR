const CACHE_NAME = 'fl-v-20261228_161840'; // seed_ns=1798499920086160432
const CORE_ASSETS = [
  '/foundations/index.html',
  '/foundations/what-does-the-bible-say-about-god.html',
  '/foundations/what-does-the-bible-say-about-education.html',
  '/foundations/what-does-the-bible-say-about-government.html',
  '/foundations/what-does-the-bible-say-about-love.html',
  '/foundations/what-does-the-bible-say-about-the-church.html',
  '/foundations/what-does-the-bible-say-about-time.html',
  '/foundations/what-does-the-bible-say-about-words.html',
  '/foundations/fl-core.css?v=13',
  '/foundations/fl-god.css',
  '/foundations/fl-education.css',
  '/foundations/fl-government.css',
  '/foundations/fl-love.css',
  '/foundations/fl-church.css',
  '/foundations/fl-time.css',
  '/foundations/fl-words.css',
  '/foundations/fl-core.js?v=8',
  '/foundations/fl-tts.js?v=10',
  '/foundations/fl-pwa.js',
  '/foundations/manifest.webmanifest',
  '/foundations/icons/icon-192.png',
  '/foundations/icons/icon-512.png',
  '/foundations/icons/apple-touch-icon.png',
  '/foundations/icons/favicon.svg'
];

self.addEventListener('install', (event) => {
  const manifestUrl = '/foundations/manifest.webmanifest';
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      const precache = CORE_ASSETS.filter((path) => path !== manifestUrl);
      return cache.addAll(precache).then(() =>
        fetch(manifestUrl, { cache: 'reload' }).then((res) => {
          if (!res.ok) throw new Error('manifest fetch failed');
          return cache.put(manifestUrl, res);
        })
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k.startsWith('fl-v-') && k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;

  // Explicit 365DBR & shared self-hosted TTS pass-through (mts-tts-v1 manages its own CacheStorage)
  if (url.pathname.startsWith('/365DBR/') || url.pathname.startsWith('/tts/') || url.pathname.startsWith('/mtsinai/tts/')) return;

  const isHtml = event.request.mode === 'navigate' || url.pathname.endsWith('.html') || url.pathname === '/foundations/';
  // Chrome bakes manifest orientation into the installed app. Apache caches this
  // file for an hour, and a normal addAll/cache-first fetch can keep portrait-primary.
  const isManifest = url.pathname === '/foundations/manifest.webmanifest';

  if (isHtml || isManifest) {
    event.respondWith(
      fetch(event.request, { cache: isManifest ? 'reload' : 'no-cache' })
        .then((res) => {
          if (isManifest && !res.ok) return res;
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          return res;
        })
        .catch(() => caches.match(isManifest ? '/foundations/manifest.webmanifest' : event.request))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      if (cached) return cached;
      return fetch(event.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        return res;
      });
    })
  );
});
