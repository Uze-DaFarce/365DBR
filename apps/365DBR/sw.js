const SHELL_CACHE = "dbr-shell-v-20261222_195410";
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
      const staleDbrKeys = keys.filter(
        (k) =>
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

  // Timeout-bounded Network-First with exact pathname fallback for HTML navigations
  if (req.mode === "navigate" || url.pathname.endsWith(".html") || url.pathname === "/365DBR/") {
    const htmlKey = canonicalHtmlKey(url.pathname);
    event.respondWith(
      (async () => {
        const shellCache = await caches.open(SHELL_CACHE);
        const netPromise = fetch(req).then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            shellCache.put(htmlKey, copy).catch(() => {});
          }
          return res;
        });
        // Prevent unhandled rejection if raceWithTimeout times out first
        netPromise.catch(() => {});

        try {
          const liveRes = await raceWithTimeout(netPromise, NAV_TIMEOUT_MS);
          if (liveRes && liveRes.ok) return liveRes;
        } catch (_) {}

        const cachedHtml =
          (await shellCache.match(htmlKey)) ||
          (url.pathname === "/365DBR/" ? await shellCache.match("/365DBR/") : null) ||
          (await caches.match(htmlKey, { ignoreSearch: true }));
        if (cachedHtml) return cachedHtml;

        return netPromise;
      })()
    );
    return;
  }

  // Persistent Stale-While-Revalidate in DATA_CACHE ("dbr-data-v1") ONLY for /365DBR/data/ requests
  if (url.pathname.startsWith("/365DBR/data/")) {
    const canonicalDataUrl = url.origin + url.pathname;
    const isRevalidateOnly = req.headers.get("x-dbr-revalidate") === "1";

    if (isRevalidateOnly) {
      event.respondWith(
        caches.open(DATA_CACHE).then((cache) =>
          fetch(req).then((res) => {
            if (res && res.ok) {
              cache.put(canonicalDataUrl, res.clone()).catch(() => {});
            }
            return res;
          })
        )
      );
      return;
    }

    event.respondWith(
      caches.open(DATA_CACHE).then(async (cache) => {
        const cached = await cache.match(canonicalDataUrl);
        const netFetch = fetch(req).then((res) => {
          if (res && res.ok) {
            cache.put(canonicalDataUrl, res.clone()).catch(() => {});
          }
          return res;
        });
        if (cached) {
          netFetch.catch(() => {});
          return cached;
        }
        return netFetch;
      })
    );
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
