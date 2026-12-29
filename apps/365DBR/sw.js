const SHELL_CACHE = "dbr-shell-v-20261229_122421";
const DATA_CACHE = "dbr-data-v1";
const KEEP_CACHES = new Set([SHELL_CACHE, DATA_CACHE, "mts-tts-v1"]);

const SHELL_ASSETS = [
  "/365DBR/",
  "/365DBR/index.html",
  "/365DBR/bible.html",
  "/365DBR/bible.bundle.js",
  "/365DBR/index.bundle.js",
  "/365DBR/tailwind.prod.css",
  "/365DBR/bible_meta.js",
  "/365DBR/strongs_optional.js",
  "/365DBR/kids.css",
  "/365DBR/kids_bridge.js",
  "/365DBR/dbr-pwa.js",
  "/365DBR/manifest.webmanifest",
  "/365DBR/icons/icon-192.png",
  "/365DBR/icons/icon-512.png",
  "/365DBR/icons/apple-touch-icon.png",
  "/365DBR/icons/favicon.svg",
  "/365DBR/icons/favicon-32x32.png",
  "/365DBR/icons/favicon-16x16.png"
];

const DATA_PRECACHE_ASSETS = [
  "/365DBR/data/readings.json",
  "/365DBR/data/chapter_days.json"
];

const NAV_TIMEOUT_MS = 2000;

function raceWithTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("sw-timeout")), ms);
    promise.then(
      (val) => {
        clearTimeout(timer);
        resolve(val);
      },
      (err) => {
        clearTimeout(timer);
        reject(err);
      }
    );
  });
}

function canonicalHtmlKey(pathname) {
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

self.addEventListener("install", (event) => {
  event.waitUntil(
    Promise.all([
      caches.open(SHELL_CACHE).then((cache) =>
        cache.addAll(SHELL_ASSETS.map((u) => new Request(u, { cache: "reload" })))
      ),
      caches.open(DATA_CACHE).then((dataCache) =>
        Promise.all(
          DATA_PRECACHE_ASSETS.map((u) =>
            fetch(u, { cache: "no-cache" })
              .then((res) => {
                if (res && res.ok) {
                  const absUrl = new URL(u, self.location.origin).href;
                  return dataCache.put(absUrl, res);
                }
              })
              .catch(() => {})
          )
        )
      )
    ]).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      // dbr-data-v1 is permanent. Activate may drop old shell caches only.
      const staleDbrKeys = keys.filter(
        (k) =>
          k !== DATA_CACHE &&
          !KEEP_CACHES.has(k) &&
          (k.startsWith("dbr-shell-v-") || k.startsWith("dbr-v-") || k === "365dbr-static")
      );
      if (staleDbrKeys.length > 0) {
        const dataCache = await caches.open(DATA_CACHE);
        for (const oldKey of staleDbrKeys) {
          try {
            const oldCache = await caches.open(oldKey);
            const oldReqs = await oldCache.keys();
            for (const oldReq of oldReqs) {
              const u = new URL(oldReq.url);
              if (u.pathname.startsWith("/365DBR/data/")) {
                const canonicalUrl = u.origin + u.pathname;
                const existing = await dataCache.match(canonicalUrl);
                if (!existing) {
                  const oldRes = await oldCache.match(oldReq);
                  if (oldRes) await dataCache.put(canonicalUrl, oldRes);
                }
              }
            }
          } catch (_) {}
          await caches.delete(oldKey);
        }
      }
      await self.clients.claim();
    })()
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) {
    return;
  }

  // Shared self-hosted neural TTS assets (/tts/ in prod, /mtsinai/tts/ in local dev):
  // Large model/WASM binaries (.onnx, .bin, .wasm) are already SHA-256 verified and persisted in 'mts-tts-v1'
  // directly by mts-tts-worker.js before calling fetch(); bypass Service Worker interception on them so iOS Safari's
  // ~50 MB Service Worker Jetsam limit and Android Chrome's Response.clone() Mojo pipe never choke 63–325 MB downloads!
  if (url.pathname.startsWith("/tts/") || url.pathname.startsWith("/mtsinai/tts/")) {
    if (/\.(onnx|bin|wasm)$/i.test(url.pathname)) {
      return;
    }
    // WebKit on iOS often reports req.destination === "" or "script" on Worker fetches and aborts Worker
    // startup if a Service Worker wraps the response; always bypass SW for worker scripts while online.
    if (
      self.navigator?.onLine !== false &&
      (req.destination === "worker" ||
        url.pathname.endsWith("/mts-tts-worker.js") ||
        url.pathname.endsWith("/kokoro-phonemize.js"))
    ) {
      return;
    }
    const isImmutableVendorJs =
      url.pathname.includes("/vendor/") || url.pathname.includes("/voices/");
    const canonicalTtsKey = url.origin + url.pathname;
    event.respondWith(
      (async () => {
        const ttsCache = await caches.open("mts-tts-v1");
        if (isImmutableVendorJs) {
          const cached = await ttsCache.match(canonicalTtsKey);
          if (cached) return cached;
          const live = await fetch(req);
          if (live && live.ok) {
            ttsCache.put(canonicalTtsKey, live.clone()).catch(() => {});
          }
          return live;
        }
        try {
          const live = await raceWithTimeout(fetch(req, { cache: "no-cache" }), NAV_TIMEOUT_MS);
          if (live && live.ok) {
            ttsCache.put(canonicalTtsKey, live.clone()).catch(() => {});
            return live;
          }
        } catch (_) {}
        const fallback = await ttsCache.match(canonicalTtsKey);
        if (fallback) return fallback;
        return fetch(req);
      })()
    );
    return;
  }

  if (!url.pathname.startsWith("/365DBR/")) {
    return;
  }

  // Word study packs (/365DBR/ws/) are network-only; bypass SW completely so they are never cached.
  if (url.pathname.startsWith("/365DBR/ws/")) {
    return;
  }

  // Lie-fi failover for HTML navigations. Shell HTML updates in place.
  if (req.mode === "navigate" || url.pathname.endsWith(".html") || url.pathname === "/365DBR/") {
    networkFirstWithTimeout(event, req, SHELL_CACHE, 2500);
    return;
  }

  // Lie-fi failover for /365DBR/data/ only.
  // dbr-data-v1 stays permanent: one entry is replaced in place, never the whole cache.
  // cache:"no-cache" sends If-None-Match / If-Modified-Since. A page retry with
  // cache:"reload" stays reload so a stale Cache API entry cannot answer it.
  if (url.pathname.startsWith("/365DBR/data/")) {
    networkFirstWithTimeout(event, req, DATA_CACHE, 2500);
    return;
  }

  // Cache-First (matching versioned ?v= assets against precached pathname) for static shell assets
  event.respondWith(
    (async () => {
      const shellCache = await caches.open(SHELL_CACHE);
      const exactHit = await shellCache.match(req);
      if (exactHit) return exactHit;

      const stamp = SHELL_CACHE.replace(/^dbr-shell-v-/, "");
      const vParam = url.searchParams.get("v");
      const isNewerBundle = url.pathname.endsWith(".bundle.js") && vParam && vParam !== stamp;

      if (!isNewerBundle) {
        const pathHit = await shellCache.match(url.pathname);
        if (pathHit) return pathHit;
      }

      const netPromise = fetch(req).then((res) => {
        if (res && res.ok) {
          shellCache.put(req, res.clone()).catch(() => {});
        }
        return res;
      });
      netPromise.catch(() => {});

      try {
        const liveRes = await raceWithTimeout(netPromise, NAV_TIMEOUT_MS);
        if (liveRes && liveRes.ok) return liveRes;
      } catch (_) {}

      const fallbackHit = await shellCache.match(url.pathname);
      if (fallbackHit) return fallbackHit;

      return netPromise;
    })()
  );
});
