const CACHE_NAME = 'fl-v-20261229_134418'; // seed_ns=1798577058495707488
const DATA_CACHE = 'dbr-data-v1';
const CORE_ASSETS = [
  '/foundations/index.html',
  '/foundations/what-does-the-bible-say-about-god.html',
  '/foundations/what-does-the-bible-say-about-education.html',
  '/foundations/what-does-the-bible-say-about-government.html',
  '/foundations/what-does-the-bible-say-about-love.html',
  '/foundations/what-does-the-bible-say-about-the-church.html',
  '/foundations/what-does-the-bible-say-about-time.html',
  '/foundations/what-does-the-bible-say-about-words.html',
  '/foundations/fl-core.css?v=14',
  '/foundations/fl-god.css',
  '/foundations/fl-education.css',
  '/foundations/fl-government.css',
  '/foundations/fl-love.css',
  '/foundations/fl-church.css',
  '/foundations/fl-time.css',
  '/foundations/fl-words.css',
  '/foundations/fl-core.js?v=8',
  '/foundations/fl-tts.js?v=11',
  '/foundations/fl-pwa.js',
  '/foundations/manifest.webmanifest',
  '/foundations/icons/icon-192.png',
  '/foundations/icons/icon-512.png',
  '/foundations/icons/apple-touch-icon.png',
  '/foundations/icons/favicon.svg'
];

function canonicalHtmlKey(pathname) {
  if (pathname === "/foundations/" || pathname === "/foundations/index.html") return "/foundations/index.html";
  if (pathname === "/365DBR/bible.html") return "/365DBR/bible.html";
  if (pathname === "/365DBR/" || pathname === "/365DBR/index.html") return "/365DBR/index.html";
  return pathname;
}

function canonicalRequestKey(request) {
  const url = new URL(request.url);
  if (url.pathname.startsWith("/365DBR/data/")) return url.origin + url.pathname;
  return url.origin + canonicalHtmlKey(url.pathname);
}

function offlineFallbackResponse() {
  return new Response("Offline", {
    status: 503,
    statusText: "Offline",
    headers: { "Content-Type": "text/plain" }
  });
}

async function matchStored(request, cacheName, cacheKey) {
  const direct = await caches.match(request);
  if (direct) return direct;
  const cache = await caches.open(cacheName);
  const exact = await cache.match(cacheKey);
  if (exact) return exact;
  const byReq = await cache.match(request);
  if (byReq) return byReq;
  return (await cache.match(cacheKey, { ignoreSearch: true })) || null;
}

function requestBypassesDataCache(request) {
  if (request.cache === "reload") return true;
  try {
    return request.headers.get("X-Force-Refresh") === "1";
  } catch (_) {
    return false;
  }
}

async function storeNetworkResponse(cacheName, request, cacheKey, res) {
  const cache = await caches.open(cacheName);
  await cache.put(cacheKey, res.clone());
  const reqUrl = new URL(request.url);
  const bare = reqUrl.origin + reqUrl.pathname;
  if (bare !== cacheKey && !reqUrl.pathname.startsWith("/365DBR/data/")) {
    await cache.put(bare, res.clone());
  }
}

// Lie-fi: a cached copy is served at 2.5s while a slow 200 still updates cacheName.
// A cold miss is never aborted; the caller waits for the network or the 503 fallback.
// A /365DBR/data/ retry (cache "reload" or X-Force-Refresh: 1) skips Cache Storage
// and the timeout race, then overwrites that one dbr-data-v1 entry on HTTP 200.
function networkFirstWithTimeout(event, request, cacheName, timeoutMs = 2500) {
  const cacheKey = canonicalRequestKey(request);
  if (cacheName === DATA_CACHE && requestBypassesDataCache(request)) {
    event.respondWith((async () => {
      try {
        const res = await fetch(request, { cache: "reload" });
        if (res && res.ok) {
          await storeNetworkResponse(cacheName, request, cacheKey, res);
          return res;
        }
        if (res && res.status === 304) {
          const cached304 = await matchStored(request, cacheName, cacheKey);
          if (cached304) return cached304;
        }
        return res;
      } catch (_) {
        return offlineFallbackResponse();
      }
    })());
    return;
  }

  const networkPromise = fetch(request, {
    cache: request.cache === "reload" ? "reload" : "no-cache"
  }).then(async (res) => {
    if (res && res.ok) {
      await storeNetworkResponse(cacheName, request, cacheKey, res);
      return res;
    }
    // 304 has an empty body. Never store it over the permanent entry.
    if (res && res.status === 304) {
      const cached304 = await matchStored(request, cacheName, cacheKey);
      if (cached304) return cached304;
    }
    return res;
  });
  networkPromise.catch(() => {});

  event.respondWith((async () => {
    const cached = await matchStored(request, cacheName, cacheKey);
    if (!cached) {
      try {
        return await networkPromise;
      } catch (_) {
        return offlineFallbackResponse();
      }
    }

    let timer = 0;
    const timeoutPromise = new Promise((resolve) => {
      timer = setTimeout(() => resolve({ timedOut: true }), timeoutMs);
    });
    let raced;
    try {
      raced = await Promise.race([
        networkPromise.then(
          (res) => ({ timedOut: false, res }),
          (err) => ({ timedOut: false, err })
        ),
        timeoutPromise
      ]);
    } finally {
      clearTimeout(timer);
    }

    if (raced.timedOut) {
      event.waitUntil(networkPromise.catch(() => {}));
      const headers = new Headers();
      const type = cached.headers.get("Content-Type");
      if (type) headers.set("Content-Type", type);
      headers.set("X-SW-Fallback", "timeout");
      return new Response(cached.clone().body, {
        status: cached.status,
        statusText: cached.statusText,
        headers
      });
    }
    if (raced.err) return cached;
    return raced.res;
  })());
}

self.addEventListener('install', (event) => {
  const manifestUrl = '/foundations/manifest.webmanifest';
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      const precache = CORE_ASSETS.filter((path) => path !== manifestUrl);
      return cache.addAll(precache.map((path) => new Request(path, { cache: 'reload' }))).then(() =>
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

  // mts-tts-v1 manages its own CacheStorage. Do not intercept voice files.
  if (url.pathname.startsWith('/tts/') || url.pathname.startsWith('/mtsinai/tts/')) return;

  // Lie-fi failover for /365DBR/data/ only.
  // dbr-data-v1 stays permanent: one entry is replaced in place, never the whole cache.
  // cache:"no-cache" sends If-None-Match / If-Modified-Since. A page retry with
  // cache:"reload" stays reload so a stale Cache API entry cannot answer it.
  if (url.pathname.startsWith('/365DBR/data/')) {
    networkFirstWithTimeout(event, event.request, DATA_CACHE, 2500);
    return;
  }

  // Reader shell and other 365DBR routes stay pass-through.
  if (url.pathname.startsWith('/365DBR/')) return;

  const isHtml = event.request.mode === 'navigate' || url.pathname.endsWith('.html') || url.pathname === '/foundations/';
  // Chrome bakes manifest orientation into the installed app. Apache caches this
  // file for an hour, and a normal addAll/cache-first fetch can keep portrait-primary.
  const isManifest = url.pathname === '/foundations/manifest.webmanifest';

  if (isManifest) {
    event.respondWith(
      fetch(event.request, { cache: 'reload' })
        .then((res) => {
          if (!res.ok) return res;
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          return res;
        })
        .catch(() => caches.match('/foundations/manifest.webmanifest'))
    );
    return;
  }

  if (isHtml) {
    networkFirstWithTimeout(event, event.request, CACHE_NAME, 2500);
    return;
  }

  // Query-stamped shell files. A normal cache-first hit would keep the previous
  // fl-tts.js / fl-core.css after an upload until the ?v= stamp changes.
  const isStampedCore = url.pathname === '/foundations/fl-core.css' || url.pathname === '/foundations/fl-tts.js';
  if (isStampedCore) {
    event.respondWith(
      fetch(event.request, { cache: 'reload' })
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          }
          return res;
        })
        .catch(() => caches.match(event.request).then((hit) => hit || offlineFallbackResponse()))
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
