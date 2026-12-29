(() => {
  const gf = document.getElementById("dbr-gfonts");
  if (gf) {
    if (gf.sheet) {
      gf.media = "all";
    } else {
      gf.addEventListener("load", () => {
        gf.media = "all";
      });
    }
  }

  if ("serviceWorker" in navigator) {
    const registerSw = () => {
      navigator.serviceWorker
        .register("/365DBR/sw.js", { scope: "/365DBR/", updateViaCache: "none" })
        .then((reg) => reg.update().catch(() => {}))
        .catch((err) => console.warn("[365DBR PWA] SW registration failed:", err));
    };
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", registerSw, { once: true });
    } else {
      registerSw();
    }
  }
})();

// build_fl.py copies from this line into fl-pwa.js. Keep the mountOfflinePack({ pages: [] }) call.
const MTS_PROMPT_KEY = "mts_offline_pack_prompted_v1";
const MTS_READY_KEY = "mts_offline_pack_ready_at_v1";
const MTS_DATA_CACHE = "dbr-data-v1";
const MTS_POOL = 6;

function mountOfflinePack(options) {
  if (document.getElementById("mts-offline-pack-btn")) return;
  const pages = (options && options.pages) || [];
  const isFl = !!document.querySelector(".fl-top-actions");
  const packTitle = isFl ? "Download Books and Bible" : "Download Bible";
  const style = document.createElement("style");
  style.textContent = [
    "#mts-offline-anchor{position:relative;display:inline-flex;flex:0 0 auto;}",
    "#mts-offline-anchor.mts-offline-fixed{position:fixed;top:7px;right:8px;z-index:70;}",
    "body:has(.mts-offline-fixed) header.sticky{padding-right:42px;}",
    "#mts-offline-pack-btn{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;",
    "padding:0;border-radius:6px;border:1px solid #d6d3d1;background:#fff;color:#44403c;cursor:pointer;position:relative;}",
    "#mts-offline-pack-btn:disabled{opacity:0.45;cursor:not-allowed;}",
    "#mts-offline-pack-btn.is-ready{color:#3f6212;border-color:#84cc16;}",
    "#mts-offline-pack-btn svg{display:block;}",
    ".mts-offline-check{position:absolute;right:-4px;bottom:-4px;width:12px;height:12px;border-radius:50%;",
    "background:#3f6212;color:#fff;font:700 9px/12px Inter,sans-serif;text-align:center;pointer-events:none;}",
    "#mts-offline-pop{position:absolute;right:0;top:calc(100% + 6px);width:220px;max-width:70vw;padding:8px;",
    "background:#fff;color:#292524;border:1px solid #d6d3d1;border-radius:8px;",
    "box-shadow:0 8px 24px rgba(0,0,0,.16);font:12px/1.35 Inter,sans-serif;z-index:80;}",
    "#mts-offline-pop[hidden]{display:none !important;}",
    ".mts-offline-pop-head{display:flex;align-items:center;justify-content:space-between;gap:6px;font-weight:700;}",
    ".mts-offline-pop-head strong{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}",
    ".mts-offline-pop-x{border:0;background:transparent;cursor:pointer;font-size:16px;line-height:1;padding:0 2px;color:#44403c;}",
    "#mts-offline-status{margin:6px 0;min-height:1.2em;}",
    ".mts-offline-actions{display:flex;gap:6px;justify-content:flex-end;}",
    ".mts-offline-actions button{font:700 11px/1.2 Inter,sans-serif;padding:4px 8px;border-radius:4px;",
    "border:1px solid #d6d3d1;background:#fff;color:#44403c;cursor:pointer;}",
    ".mts-offline-actions button[data-act=now]{background:#44403c;color:#fff;border-color:#44403c;}",
    ".mts-offline-actions button:disabled{opacity:0.45;cursor:not-allowed;}",
    "@media (max-width:1100px),(max-height:500px){.fl-top-actions #mts-offline-pop{top:auto;bottom:calc(100% + 6px);}}",
    "@media print{#mts-offline-anchor{display:none !important;}}"
  ].join("");
  document.head.appendChild(style);

  const anchor = document.createElement("div");
  anchor.id = "mts-offline-anchor";
  const btn = document.createElement("button");
  btn.type = "button";
  btn.id = "mts-offline-pack-btn";
  btn.setAttribute("aria-haspopup", "dialog");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-label", packTitle);
  btn.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false"><path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M7 18h10a4 4 0 0 0 .5-8 5.5 5.5 0 0 0-10.6-1.6A3.5 3.5 0 0 0 7 18z"/><path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M12 10v6M9.5 13.5 12 16l2.5-2.5"/></svg>';
  const check = document.createElement("span");
  check.className = "mts-offline-check";
  check.textContent = "✓";
  check.hidden = true;
  check.setAttribute("aria-hidden", "true");
  btn.appendChild(check);

  const pop = document.createElement("div");
  pop.id = "mts-offline-pop";
  pop.hidden = true;
  pop.setAttribute("role", "dialog");
  pop.setAttribute("aria-label", packTitle);
  const head = document.createElement("div");
  head.className = "mts-offline-pop-head";
  const titleEl = document.createElement("strong");
  titleEl.id = "mts-offline-title";
  titleEl.textContent = packTitle;
  const closeBtn = document.createElement("button");
  closeBtn.type = "button";
  closeBtn.className = "mts-offline-pop-x";
  closeBtn.dataset.act = "close";
  closeBtn.setAttribute("aria-label", "Close");
  closeBtn.textContent = "×";
  head.append(titleEl, closeBtn);
  const statusEl = document.createElement("div");
  statusEl.id = "mts-offline-status";
  const actionsRow = document.createElement("div");
  actionsRow.className = "mts-offline-actions";
  const nowBtn = document.createElement("button");
  nowBtn.type = "button";
  nowBtn.dataset.act = "now";
  nowBtn.textContent = "Download";
  const laterBtn = document.createElement("button");
  laterBtn.type = "button";
  laterBtn.dataset.act = "later";
  laterBtn.textContent = "Later";
  actionsRow.append(nowBtn, laterBtn);
  pop.append(head, statusEl, actionsRow);
  anchor.append(btn, pop);

  const toolbar = document.querySelector(".fl-top-actions");
  if (toolbar) {
    anchor.classList.add("mts-offline-in-toolbar");
    toolbar.appendChild(anchor);
  } else {
    anchor.classList.add("mts-offline-fixed");
    document.body.appendChild(anchor);
  }

  const state = { busy: false, ready: readReady(), error: "", progress: "" };
  let abortCtrl = null;

  function readReady() {
    try { return localStorage.getItem(MTS_READY_KEY) || ""; } catch (_) { return ""; }
  }
  function prompted() {
    try { return localStorage.getItem(MTS_PROMPT_KEY) === "1"; } catch (_) { return true; }
  }
  function markPrompted() {
    try { localStorage.setItem(MTS_PROMPT_KEY, "1"); } catch (_) {}
  }
  function closePop() {
    pop.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }
  function openPop() {
    if (btn.disabled) return;
    pop.hidden = false;
    btn.setAttribute("aria-expanded", "true");
  }
  function togglePop() {
    if (pop.hidden) openPop();
    else closePop();
  }
  function maybeAutoOpen() {
    if (navigator.onLine === false || prompted() || state.busy) return;
    openPop();
  }
  function statusText() {
    if (state.busy) return state.progress || "Downloading 0/365...";
    if (state.error) return state.error;
    if (state.ready) return "Offline Ready ✓";
    return "Not downloaded yet.";
  }
  function paint() {
    const offline = navigator.onLine === false;
    btn.disabled = offline;
    btn.classList.toggle("is-ready", !!state.ready && !state.busy && !state.error);
    check.hidden = !(state.ready && !state.busy && !state.error);
    if (offline) btn.title = "Connect to download";
    else if (state.busy) btn.title = state.progress || "Downloading";
    else if (state.ready) btn.title = "Offline Ready ✓";
    else btn.title = packTitle;
    btn.setAttribute("aria-label", packTitle);
    statusEl.textContent = statusText();
    nowBtn.disabled = offline || state.busy;
  }

  async function storeResponse(cacheName, url, res) {
    if (res.headers.get("X-SW-Fallback") === "timeout") return;
    const cache = await caches.open(cacheName);
    const abs = new URL(url, location.origin);
    await cache.put(abs.origin + abs.pathname, res.clone());
  }

  async function fetchStore(url, cacheName, signal) {
    let lastErr = null;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        const res = await fetch(url, { cache: "no-cache", signal });
        if (!res || !res.ok) throw new Error("HTTP " + (res ? res.status : 0));
        await storeResponse(cacheName, url, res);
        return;
      } catch (err) {
        if (signal && signal.aborted) throw err;
        lastErr = err;
      }
    }
    throw lastErr || new Error("download failed");
  }

  async function runPool(items, limit, fn) {
    let next = 0;
    let failed = null;
    const workers = [];
    const count = Math.min(limit, items.length);
    for (let w = 0; w < count; w++) {
      workers.push((async () => {
        while (!failed && next < items.length) {
          const i = next;
          next += 1;
          try {
            await fn(items[i], i);
          } catch (err) {
            failed = err;
          }
        }
      })());
    }
    await Promise.all(workers);
    if (failed) throw failed;
  }

  function dayList(readings) {
    const out = [];
    const seen = new Set();
    const rows = Array.isArray(readings) ? readings : [];
    for (const row of rows) {
      const day = row && typeof row.day === "string" ? row.day : "";
      if (!/^\d{4}$/.test(day) || seen.has(day)) continue;
      seen.add(day);
      out.push(day);
    }
    return out;
  }

  async function flCacheName() {
    try {
      const keys = await caches.keys();
      const shells = keys.filter((k) => k.indexOf("fl-v-") === 0).sort();
      if (shells.length) return shells[shells.length - 1];
    } catch (_) {}
    return "fl-pages-v1";
  }

  async function startDownload() {
    if (state.busy || navigator.onLine === false || !window.caches) return;
    state.busy = true;
    state.error = "";
    paint();
    abortCtrl = new AbortController();
    const signal = abortCtrl.signal;
    const onOffline = () => { if (abortCtrl) abortCtrl.abort(); };
    window.addEventListener("offline", onOffline);
    try {
      state.progress = "Downloading 0/365...";
      paint();
      const readingsRes = await fetch("/365DBR/data/readings.json", { cache: "no-cache", signal });
      if (!readingsRes.ok) throw new Error("readings.json");
      const readings = await readingsRes.clone().json();
      await storeResponse(MTS_DATA_CACHE, "/365DBR/data/readings.json", readingsRes);
      const chapterRes = await fetch("/365DBR/data/chapter_days.json", { cache: "no-cache", signal });
      if (!chapterRes.ok) throw new Error("chapter_days.json");
      await storeResponse(MTS_DATA_CACHE, "/365DBR/data/chapter_days.json", chapterRes);
      const days = dayList(readings);
      const total = days.length;
      let done = 0;
      await runPool(days, MTS_POOL, async (mmdd) => {
        await fetchStore("/365DBR/data/" + mmdd + "/canonical_map.json", MTS_DATA_CACHE, signal);
        done += 1;
        state.progress = "Downloading " + done + "/" + total + "...";
        paint();
      });
      if (pages.length) {
        const pageCache = await flCacheName();
        for (const page of pages) {
          if (signal.aborted) throw new DOMException("Aborted", "AbortError");
          await fetchStore(page, pageCache, signal);
        }
      }
      const stamp = new Date().toISOString();
      try { localStorage.setItem(MTS_READY_KEY, stamp); } catch (_) {}
      state.ready = stamp;
    } catch (err) {
      state.error = "Download failed. Click to retry.";
      console.warn("[offline pack]", err);
    } finally {
      window.removeEventListener("offline", onOffline);
      abortCtrl = null;
      state.busy = false;
      paint();
    }
  }

  btn.addEventListener("click", () => { togglePop(); });
  closeBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    closePop();
  });
  nowBtn.addEventListener("click", () => {
    markPrompted();
    startDownload();
  });
  laterBtn.addEventListener("click", () => {
    markPrompted();
    closePop();
  });
  document.addEventListener("click", (ev) => {
    if (pop.hidden) return;
    if (anchor.contains(ev.target)) return;
    closePop();
  });
  window.addEventListener("online", () => { paint(); maybeAutoOpen(); });
  window.addEventListener("offline", () => { closePop(); paint(); });
  paint();
  maybeAutoOpen();
}

mountOfflinePack({ pages: [] });
