/* ==========================================================================
   Foundations Library (FL) — Self-Hosted 3-Mode Text-to-Speech (fl-tts.js)
   Reuses /tts/mts-tts.js (prod) / /mtsinai/tts/mts-tts.js (local), shared
   mts-tts-v1 CacheStorage, mts.tts.* prefs, and verbatim 365DBR JSON data.
   Zero per-book hardcoding: mounts automatically on any body[data-fl-book].
   ========================================================================== */

const FL_TTS_MODE_KEY = "fl.tts.mode";
const FL_TTS_REVIEW_MODE_KEY = "fl.tts.reviewMode";
const FL_TTS_TRANSLATION_KEY = "fl.tts.translation";
const DBR_STATE_KEY = "biblical_reading_state";
const DBR_DATA_CACHE = "dbr-data-v1";

const VALID_MODES = ["both", "book", "scriptures"];
const MODE_META = {
  both: {
    label: "Both",
    shortLabel: "Both",
    desc: "Book prose + verbatim Bible inline",
  },
  book: {
    label: "Book Only",
    shortLabel: "Book",
    desc: "Read book smoothly, skip citation clutter",
  },
  scriptures: {
    label: "Bible Only",
    shortLabel: "Bible",
    desc: "Read cited Scriptures verbatim in order",
  },
};

const VALID_REVIEW_MODES = ["read", "pause", "skip"];
const REVIEW_MODE_LABELS = {
  read: "Read reviews",
  pause: "Pause at questions",
  skip: "Skip reviews",
};

const TRANSLATION_LABELS = {
  lsb: "LSB",
  kjv: "KJV",
  lsv: "LSV",
  web: "WEB",
  ylt: "YLT",
};

const BOOK_ABBREV = {
  GEN: "Gen", EXO: "Exod", LEV: "Lev", NUM: "Num", DEU: "Deut",
  JOS: "Josh", JDG: "Judg", RUT: "Ruth", "1SA": "1 Sam", "2SA": "2 Sam",
  "1KI": "1 Kgs", "2KI": "2 Kgs", "1CH": "1 Chr", "2CH": "2 Chr",
  EZR: "Ezra", NEH: "Neh", EST: "Esth", JOB: "Job", PSA: "Ps",
  PRO: "Prov", ECC: "Eccl", SNG: "Song", ISA: "Isa", JER: "Jer",
  LAM: "Lam", EZK: "Ezek", DAN: "Dan", HOS: "Hos", JOL: "Joel",
  AMO: "Amos", OBA: "Obad", JON: "Jonah", MIC: "Mic", NAM: "Nah",
  HAB: "Hab", ZEP: "Zeph", HAG: "Hag", ZEC: "Zech", MAL: "Mal",
  MAT: "Matt", MRK: "Mark", LUK: "Luke", JHN: "John", ACT: "Acts",
  ROM: "Rom", "1CO": "1 Cor", "2CO": "2 Cor", GAL: "Gal", EPH: "Eph",
  PHP: "Phil", COL: "Col", "1TH": "1 Thess", "2TH": "2 Thess",
  "1TI": "1 Tim", "2TI": "2 Tim", TIT: "Titus", PHM: "Phlm",
  HEB: "Heb", JAS: "Jas", "1PE": "1 Pet", "2PE": "2 Pet",
  "1JN": "1 John", "2JN": "2 John", "3JN": "3 John", JUD: "Jude",
  REV: "Rev",
};

const BOOK_NAMES = {
  GEN: "Genesis", EXO: "Exodus", LEV: "Leviticus", NUM: "Numbers", DEU: "Deuteronomy",
  JOS: "Joshua", JDG: "Judges", RUT: "Ruth", "1SA": "1 Samuel", "2SA": "2 Samuel",
  "1KI": "1 Kings", "2KI": "2 Kings", "1CH": "1 Chronicles", "2CH": "2 Chronicles",
  EZR: "Ezra", NEH: "Nehemiah", EST: "Esther", JOB: "Job", PSA: "Psalms",
  PRO: "Proverbs", ECC: "Ecclesiastes", SNG: "Song of Solomon", ISA: "Isaiah",
  JER: "Jeremiah", LAM: "Lamentations", EZK: "Ezekiel", DAN: "Daniel",
  HOS: "Hosea", JOL: "Joel", AMO: "Amos", OBA: "Obadiah", JON: "Jonah",
  MIC: "Micah", NAM: "Nahum", HAB: "Habakkuk", ZEP: "Zephaniah", HAG: "Haggai",
  ZEC: "Zechariah", MAL: "Malachi",
  MAT: "Matthew", MRK: "Mark", LUK: "Luke", JHN: "John", ACT: "Acts",
  ROM: "Romans", "1CO": "1 Corinthians", "2CO": "2 Corinthians", GAL: "Galatians",
  EPH: "Ephesians", PHP: "Philippians", COL: "Colossians",
  "1TH": "1 Thessalonians", "2TH": "2 Thessalonians", "1TI": "1 Timothy", "2TI": "2 Timothy",
  TIT: "Titus", PHM: "Philemon", HEB: "Hebrews", JAS: "James",
  "1PE": "1 Peter", "2PE": "2 Peter", "1JN": "1 John", "2JN": "2 John", "3JN": "3 John",
  JUD: "Jude", REV: "Revelation",
};
const ONE_CHAPTER_CODES = new Set(["OBA", "PHM", "2JN", "3JN", "JUD"]);

const SKIP_ELEMENT_SELECTOR = [
  ".no-print",
  ".print-only",
  ".print-qr",
  "#support-fl",
  ".fl-study-bar",
  ".fl-study-trigger",
  ".fl-sec-play-btn",
  ".fl-study-note-card",
  ".fl-unit-complete-bar",
  ".fl-chapter-feedback",
  ".fl-lab-actions",
  ".fl-preview-banner",
  ".fl-calculator-card",
  ".fl-chart-card",
  ".fl-print-blank-line",
  ".fl-print-check-box",
  ".fl-calc-print-line",
  ".fl-social-link",
  "#ch-8-sec-5",
  "svg",
  "button",
  "input",
  "textarea",
  "select",
  "script",
  "style",
].join(",");

const CITATION_GLUE_RE = /^[\s;,:\-–—&./]*(?:(?:cf|see|also|and|or|compare|esp|e\.g|vs|v|vv)\.?\s*)*[\s;,:\-–—&./]*$/i;
const CLOSING_QUOTE_BEFORE_LINK_RE = /["\u201D][\s.,;:!?\u2014\u2013\-]*\(?\s*$/;
const SPOKEN_TRANSLATION_TAGS = {
  KJV: "King James Version",
  WEB: "World English Bible",
  YLT: "Young's Literal Translation",
  LSV: "Literal Standard Version",
  LSB: "Legacy Standard Bible",
  ESV: "English Standard Version",
};

function resolveTtsBaseUrlLocal() {
  if (typeof window === "undefined") return "/tts/";
  const { hostname, pathname } = window.location;
  if (pathname.startsWith("/mtsinai/")) return "/mtsinai/tts/";
  if (
    hostname === "localhost" ||
    hostname === "127.0.0.1" ||
    hostname === "0.0.0.0" ||
    hostname === "::1" ||
    hostname === "[::1]" ||
    /^192\.168\.|^10\.|^172\.(1[6-9]|2\d|3[01])\./.test(hostname)
  ) {
    return "/mtsinai/tts/";
  }
  return "/tts/";
}

/* ==========================================================================
   1. Verbatim 365DBR AST Extractor & Data Loader (Exact Parity with bible.jsx)
   ========================================================================== */
export function extractAstText(nodes) {
  if (!nodes || !Array.isArray(nodes)) return "";
  let out = "";
  for (const n of nodes) {
    if (!n) continue;
    if (n.name === "br") {
      if (out && !/\s$/.test(out)) out += " ";
      continue;
    }
    const piece = n.type === "text" ? (n.text || "") : extractAstText(n.items);
    if (!piece) continue;
    if (n.name === "para" && out && !/\s$/.test(out) && !/^\s/.test(piece)) out += " ";
    out += piece;
  }
  return out;
}

export function parseScriptureHref(rawHref) {
  if (!rawHref) return null;
  try {
    const parsed = new URL(rawHref, typeof window !== "undefined" ? window.location.origin : "https://mt-sin.ai");
    if (!parsed.pathname.includes("/365DBR/")) return null;
    const book = String(parsed.searchParams.get("book") || "").trim().toUpperCase();
    const chapterNum = parseInt(parsed.searchParams.get("chapter") || "", 10);
    const rawVerse = String(parsed.searchParams.get("verse") || "1").trim().replace(/[–—]/g, "-");
    if (!book || !BOOK_NAMES[book] || !Number.isFinite(chapterNum) || chapterNum < 1) return null;

    const verses = [];
    const segs = rawVerse.split(",").map((s) => s.trim()).filter(Boolean);
    for (const seg of segs) {
      const m = seg.match(/^(\d+)(?:-(\d+))?$/);
      if (!m) continue;
      const start = parseInt(m[1], 10);
      const end = m[2] ? parseInt(m[2], 10) : start;
      if (start >= 1 && end >= start && end - start <= 176) {
        for (let v = start; v <= end; v++) {
          if (!verses.includes(v)) verses.push(v);
        }
      }
    }
    if (!verses.length) verses.push(1);
    const startVerse = verses[0];
    const endVerse = verses[verses.length - 1];
    const verseSpec = startVerse === endVerse ? String(startVerse) : `${startVerse}-${endVerse}`;
    const url = `/365DBR/bible.html?book=${book}&chapter=${chapterNum}&verse=${verseSpec}&fullverse=1`;
    return {
      book,
      bookName: BOOK_NAMES[book],
      chapter: chapterNum,
      startVerse,
      endVerse,
      verseSpec,
      verses,
      url,
    };
  } catch (_) {
    return null;
  }
}

export function formatRefCompact(ref) {
  if (!ref) return "";
  const name = BOOK_ABBREV[ref.book] || ref.book || "";
  if (ONE_CHAPTER_CODES.has(ref.book)) {
    return ref.startVerse === ref.endVerse
      ? `${name} ${ref.startVerse}`
      : `${name} ${ref.startVerse}-${ref.endVerse}`;
  }
  return ref.startVerse === ref.endVerse
    ? `${name} ${ref.chapter}:${ref.startVerse}`
    : `${name} ${ref.chapter}:${ref.startVerse}-${ref.endVerse}`;
}

export function formatRefDisplay(ref, singleVerse = null) {
  if (!ref) return "";
  const name = ref.book === "PSA" ? "Psalm" : (ref.bookName || BOOK_NAMES[ref.book] || ref.book);
  if (ONE_CHAPTER_CODES.has(ref.book)) {
    if (singleVerse != null) return `${name} ${singleVerse}`;
    return ref.startVerse === ref.endVerse ? `${name} ${ref.startVerse}` : `${name} ${ref.startVerse}–${ref.endVerse}`;
  }
  if (singleVerse != null) return `${name} ${ref.chapter}:${singleVerse}`;
  return ref.startVerse === ref.endVerse
    ? `${name} ${ref.chapter}:${ref.startVerse}`
    : `${name} ${ref.chapter}:${ref.startVerse}–${ref.endVerse}`;
}

export function formatSpokenRefIntro(ref, { prevRef = null } = {}) {
  if (!ref) return "";
  const isPsalm = ref.book === "PSA";
  const isOneCh = ONE_CHAPTER_CODES.has(ref.book);
  const name = isPsalm ? "Psalm" : (ref.bookName || BOOK_NAMES[ref.book] || ref.book);
  const sameBookAndChapter = prevRef && prevRef.book === ref.book && prevRef.chapter === ref.chapter;

  const versePhrase =
    ref.startVerse === ref.endVerse
      ? `verse ${ref.startVerse}`
      : `verses ${ref.startVerse} through ${ref.endVerse}`;

  if (sameBookAndChapter) {
    return `${versePhrase}.`;
  }
  if (isOneCh) {
    return `${name}, ${versePhrase}.`;
  }
  if (isPsalm) {
    return `Psalm ${ref.chapter}, ${versePhrase}.`;
  }
  return `${name} chapter ${ref.chapter}, ${versePhrase}.`;
}

function getSavedFocalTranslation() {
  try {
    const flSaved = String(localStorage.getItem(FL_TTS_TRANSLATION_KEY) || "").toLowerCase();
    if (flSaved && TRANSLATION_LABELS[flSaved]) return flSaved;
    const raw = localStorage.getItem(DBR_STATE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      const f = String(parsed.focal || "").toLowerCase();
      if (f && TRANSLATION_LABELS[f]) return f;
    }
  } catch (_) {}
  return "lsb";
}

function saveFlTranslation(focal) {
  const clean = String(focal || "").toLowerCase();
  if (!TRANSLATION_LABELS[clean]) return;
  try {
    localStorage.setItem(FL_TTS_TRANSLATION_KEY, clean);
  } catch (_) {}
}

function getSavedCompareTranslation(activeFocal = "lsb") {
  const focalLower = String(activeFocal || "lsb").toLowerCase();
  try {
    const raw = localStorage.getItem(DBR_STATE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      const c = String(parsed.compare || "").toLowerCase();
      if (c && TRANSLATION_LABELS[c] && c !== focalLower) return c;
    }
  } catch (_) {}
  return focalLower === "kjv" ? "lsb" : "kjv";
}

function saveCompareTranslation(compare) {
  const clean = String(compare || "").toLowerCase();
  if (!TRANSLATION_LABELS[clean]) return;
  try {
    const saved = JSON.parse(localStorage.getItem(DBR_STATE_KEY) || "{}");
    saved.compare = clean.toUpperCase();
    localStorage.setItem(DBR_STATE_KEY, JSON.stringify(saved));
  } catch (_) {}
}

function getSavedMode() {
  try {
    const saved = localStorage.getItem(FL_TTS_MODE_KEY);
    if (VALID_MODES.includes(saved)) return saved;
  } catch (_) {}
  return "both";
}

function setSavedMode(mode) {
  if (!VALID_MODES.includes(mode)) return;
  try {
    localStorage.setItem(FL_TTS_MODE_KEY, mode);
  } catch (_) {}
}

function getSavedReviewMode() {
  try {
    const saved = localStorage.getItem(FL_TTS_REVIEW_MODE_KEY);
    if (VALID_REVIEW_MODES.includes(saved)) return saved;
  } catch (_) {}
  return "read";
}

function setSavedReviewMode(rm) {
  if (!VALID_REVIEW_MODES.includes(rm)) return;
  try {
    localStorage.setItem(FL_TTS_REVIEW_MODE_KEY, rm);
  } catch (_) {}
}

function createScriptureDataLoader() {
  let indexPromise = null;
  let indexGen = 0;
  let chapterDays = null;
  let readings = null;
  const chapterCache = new Map(); // "BOOK.CH" -> merged day-pack { finalMap, sortedVids }

  function resolveFetchOptions(options) {
    if (typeof options === "number") return { timeoutMs: options, cache: "no-cache" };
    const opts = options || {};
    return {
      timeoutMs: opts.timeoutMs || 7000,
      cache: opts.cache === "reload" ? "reload" : "no-cache",
    };
  }

  async function readDataCache(absUrl, url) {
    if (typeof caches === "undefined") return null;
    try {
      const c = await caches.open(DBR_DATA_CACHE);
      const hit = (await c.match(absUrl)) || (await c.match(url));
      if (hit) return await hit.json();
    } catch (_) {}
    return null;
  }

  async function deleteDataCacheEntry(url) {
    if (typeof caches === "undefined") return;
    try {
      const c = await caches.open(DBR_DATA_CACHE);
      const abs = new URL(url, window.location.origin);
      const bare = abs.origin + abs.pathname;
      const keys = await c.keys();
      await Promise.all(keys.map((req) => {
        try {
          const u = new URL(req.url);
          if (u.origin + u.pathname === bare) return c.delete(req);
        } catch (_) {}
        return undefined;
      }));
      await c.delete(bare);
      await c.delete(url);
    } catch (_) {}
  }

  function daysTouchingRef(ref) {
    if (!ref || !chapterDays) return [];
    const chStr = String(ref.chapter);
    const initialDays = new Set((chapterDays[ref.book] && chapterDays[ref.book][chStr]) || []);
    const daysToLoad = new Set(initialDays);
    if (Array.isArray(readings)) {
      readings.forEach((r, i) => {
        if (!initialDays.has(r.day)) return;
        if (i > 0) daysToLoad.add(readings[i - 1].day);
        if (i + 1 < readings.length) daysToLoad.add(readings[i + 1].day);
      });
    }
    return Array.from(daysToLoad).filter((day) => /^\d{4}$/.test(day));
  }

  async function purgeStaleCitation(ref) {
    const urls = ["/365DBR/data/chapter_days.json"];
    for (const day of daysTouchingRef(ref)) {
      urls.push(`/365DBR/data/${day}/canonical_map.json`);
    }
    await Promise.all(urls.map((url) => deleteDataCacheEntry(url)));
    invalidateCitation(ref);
  }

  async function fetchCachedJson(url, options) {
    const { timeoutMs, cache } = resolveFetchOptions(options);
    const absUrl = new URL(url, window.location.origin).href;
    // A self-heal or Retry passes cache:"reload". Delete the permanent
    // dbr-data-v1 entry first, then force the network. Other fetches may
    // use that cache and fall back to it only when offline.
    if (cache === "reload") {
      await deleteDataCacheEntry(absUrl);
    } else {
      const cached = await readDataCache(absUrl, url);
      if (cached) return cached;
    }
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      const cached = await readDataCache(absUrl, url);
      if (cached) return cached;
      throw new Error("Offline and passage is not cached on this device yet.");
    }
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = setTimeout(() => { try { ctrl && ctrl.abort(); } catch (_) {} }, timeoutMs);
    try {
      const headers = cache === "reload" ? { "X-Force-Refresh": "1" } : undefined;
      const res = await fetch(absUrl, { cache, headers, signal: ctrl ? ctrl.signal : undefined });
      if (!res || !res.ok) throw new Error(`HTTP ${res ? res.status : "network error"}`);
      if (res.headers.get("X-SW-Fallback") === "timeout") {
        throw new Error("Stale cached passage was returned before the network.");
      }
      if (typeof caches !== "undefined") {
        try {
          const c = await caches.open(DBR_DATA_CACHE);
          await c.put(absUrl, res.clone());
        } catch (_) {}
      }
      return await res.json();
    } finally {
      clearTimeout(timer);
    }
  }

  async function ensureIndex(fetchOpts) {
    const reload = !!(fetchOpts && fetchOpts.cache === "reload");
    if (!reload && chapterDays && readings) return;
    if (!reload && indexPromise) {
      try { await indexPromise; } catch (_) {}
      if (chapterDays && readings) return;
    }
    const gen = ++indexGen;
    const pending = Promise.all([
      fetchCachedJson("/365DBR/data/chapter_days.json", fetchOpts),
      fetchCachedJson("/365DBR/data/readings.json", fetchOpts),
    ]).then(([cd, rd]) => {
      if (gen !== indexGen) return;
      chapterDays = cd || {};
      readings = Array.isArray(rd) ? rd : [];
    });
    if (!reload) {
      indexPromise = pending;
      pending.catch(() => { if (indexPromise === pending) indexPromise = null; });
    }
    await pending;
  }

  function invalidateCitation(ref) {
    if (!ref) return;
    chapterCache.delete(`${ref.book}.${ref.chapter}`);
    chapterDays = null;
    readings = null;
    indexPromise = null;
  }

  async function loadChapter(book, chapter, fetchOpts) {
    const key = `${book}.${chapter}`;
    const reload = !!(fetchOpts && fetchOpts.cache === "reload");
    if (!reload && chapterCache.has(key)) return chapterCache.get(key);
    if (reload) chapterCache.delete(key);
    await ensureIndex(fetchOpts);

    const chStr = String(chapter);
    const initialDays = new Set((chapterDays?.[book]?.[chStr]) || []);
    const daysToLoad = new Set(initialDays);
    if (Array.isArray(readings)) {
      readings.forEach((r, i) => {
        if (!initialDays.has(r.day)) return;
        if (i > 0) daysToLoad.add(readings[i - 1].day);
        if (i + 1 < readings.length) daysToLoad.add(readings[i + 1].day);
      });
    }
    const dayList = Array.from(daysToLoad);
    if (!dayList.length) {
      throw new Error(`No 365DBR data index found for ${BOOK_NAMES[book] || book} ${chapter}.`);
    }

    const settled = await Promise.allSettled(
      dayList.map((d) => fetchCachedJson(`/365DBR/data/${d}/canonical_map.json`, fetchOpts))
    );
    const mergedMap = {};
    let loadedAny = false;
    for (const res of settled) {
      if (res.status === "fulfilled" && res.value && typeof res.value === "object") {
        loadedAny = true;
        Object.entries(res.value).forEach(([vid, blk]) => {
          mergedMap[vid] = blk;
        });
      }
    }
    if (!loadedAny) {
      throw new Error(`Could not fetch ${BOOK_NAMES[book] || book} ${chapter} verbatim (offline or unavailable).`);
    }
    const prefix = `${book}.${chStr}.`;
    const sortedVids = Object.keys(mergedMap)
      .filter((v) => v.startsWith(prefix))
      .sort((a, b) => parseInt(a.split(".")[2], 10) - parseInt(b.split(".")[2], 10));
    const finalMap = {};
    for (const v of sortedVids) finalMap[v] = mergedMap[v];
    const pack = { finalMap, sortedVids };
    chapterCache.set(key, pack);
    if (chapterCache.size > 24) {
      const oldest = chapterCache.keys().next().value;
      chapterCache.delete(oldest);
    }
    return pack;
  }

  function resolveVerseBlock(pack, book, chapter, verseNum, focalKey) {
    const cleanTarget = `${book}.${chapter}.${verseNum}`;
    const { finalMap, sortedVids } = pack;
    if (finalMap[cleanTarget]) return { vid: cleanTarget, block: finalMap[cleanTarget] };

    for (const vid of sortedVids) {
      const blk = finalMap[vid];
      if (!blk) continue;
      if (blk.displayVid === cleanTarget) return { vid, block: blk };
      if (focalKey && blk[focalKey]?.displayVid === cleanTarget) return { vid, block: blk };
      for (const k in blk) {
        if (blk[k]?.displayVid === cleanTarget) return { vid, block: blk };
      }
    }
    for (const vid of sortedVids) {
      const blk = finalMap[vid];
      const dVid = blk?.displayVid || blk?.[focalKey]?.displayVid;
      if (dVid && dVid.includes("-")) {
        const parts = dVid.split("-");
        if (parts.length === 2 && parts[0].includes(".") && parts[1].includes(".")) {
          const sV = parseInt(parts[0].split(".")[2], 10);
          const eV = parseInt(parts[1].split(".")[2], 10);
          if (verseNum >= sV && verseNum <= eV) return { vid, block: blk };
        }
      }
    }
    return null;
  }

  async function fetchVerbatimVerses(ref, focalKey = "lsb", fetchOpts) {
    const pack = await loadChapter(ref.book, ref.chapter, fetchOpts);
    const src = String(focalKey || "lsb").toUpperCase();
    const results = [];
    const seenActualVids = new Set();

    for (const vNum of ref.verses) {
      const hit = resolveVerseBlock(pack, ref.book, ref.chapter, vNum, focalKey);
      if (!hit || !hit.block) {
        throw new Error(`Verbatim verse ${formatRefDisplay(ref, vNum)} was not found in 365DBR data.`);
      }
      if (seenActualVids.has(hit.vid)) continue;
      seenActualVids.add(hit.vid);

      const nodes = hit.block?.verses?.[src] || hit.block?.verses?.LSB || hit.block?.verses?.KJV;
      const text = extractAstText(nodes || []).replace(/\s+/g, " ").trim();
      if (!text) {
        throw new Error(`Verbatim text for ${formatRefDisplay(ref, vNum)} (${src}) is unavailable.`);
      }
      results.push({
        verseNum: vNum,
        vid: hit.vid,
        text,
        translation: hit.block?.verses?.[src] ? src : (hit.block?.verses?.LSB ? "LSB" : "KJV"),
      });
    }
    return results;
  }

  return { fetchVerbatimVerses, loadChapter, invalidateCitation, purgeStaleCitation };
}

/* ==========================================================================
   2. Surgical Audio Text Cleaner & DOM Walker (3 Modes + 3 Review Modes)
   ========================================================================== */
function isSkippedElement(el) {
  if (!el || el.nodeType !== 1) return false;
  return Boolean(el.matches(SKIP_ELEMENT_SELECTOR) || el.closest(SKIP_ELEMENT_SELECTOR));
}

function isScriptureAnchor(el) {
  if (!el || el.nodeType !== 1 || el.tagName !== "A") return false;
  const href = el.getAttribute("href") || "";
  return href.includes("/365DBR/") && href.includes("book=");
}

const BIBLE_BOOK_PATTERN = Object.values(BOOK_NAMES)
  .concat(["Psalm", "Ps", "Gen", "Ex", "Exod", "Lev", "Num", "Deut", "Josh", "Judg", "1 Sam", "2 Sam", "1 Kgs", "2 Kgs", "1 Chr", "2 Chr", "Neh", "Esth", "Prov", "Eccl", "Isa", "Jer", "Lam", "Ezek", "Dan", "Hos", "Obad", "Mic", "Hab", "Zeph", "Hag", "Zech", "Mal", "Matt", "Mk", "Lk", "Jn", "Rom", "1 Cor", "2 Cor", "Gal", "Eph", "Phil", "Col", "1 Thess", "2 Thess", "1 Tim", "2 Tim", "Phlm", "Heb", "Jas", "1 Pet", "2 Pet", "1 Jn", "2 Jn", "3 Jn", "Rev"])
  .sort((a, b) => b.length - a.length)
  .map((b) => b.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
  .join("|");

const BOOK_CH_VERSE_RANGE_RE = new RegExp(
  `\\b(${BIBLE_BOOK_PATTERN})\\.?\\s+(\\d+):(\\d+)\\s*[–—-]\\s*(\\d+)\\b`,
  "g"
);
const BOOK_CH_VERSE_SINGLE_RE = new RegExp(
  `\\b(${BIBLE_BOOK_PATTERN})\\.?\\s+(\\d+):(\\d+)\\b`,
  "g"
);
const BOOK_CH_RANGE_RE = new RegExp(
  `\\b(${BIBLE_BOOK_PATTERN})\\.?\\s+(\\d+)\\s*[–—-]\\s*(\\d+)\\b`,
  "g"
);
const BOOK_CH_SINGLE_IN_PAREN_RE = new RegExp(
  `([;(]\\s*)(${BIBLE_BOOK_PATTERN})\\.?\\s+(\\d+)(?=\\s*[);,])`,
  "g"
);

/**
 * Strips Hebrew/Greek Unicode characters (leaving adjacent English transliterations intact)
 * and expands verse/chapter shorthand (v., vv., ch., 19:27–29, 1–11) into natural spoken English.
 * Applied strictly at audio-generation time (visible HTML & print output stay 100% untouched).
 */
export function normalizeProseForSpeech(text) {
  let s = String(text || "");

  // 1. Normalize Latin macron vowels in biblical transliterations (ekklēsia -> ekklesia, aiōnios -> aionios)
  s = s
    .replace(/ā/g, "a").replace(/Ā/g, "A")
    .replace(/ē/g, "e").replace(/Ē/g, "E")
    .replace(/ī/g, "i").replace(/Ī/g, "I")
    .replace(/ō/g, "o").replace(/Ō/g, "O")
    .replace(/ū/g, "u").replace(/Ū/g, "U");

  // 2. Skip actual Hebrew (\u0590-\u05FF, \uFB1D-\uFB4F) and Greek (\u0370-\u03FF, \u1F00-\u1FFF) script
  //    while cleanly preserving surrounding English transliterations and glosses:
  //    e.g. "tannin (תַּנִּין — dragons)" -> "tannin (dragons)", "chadal (חַדַל)" -> "chadal"
  const HG = "[\\u0590-\\u05FF\\uFB1D-\\uFB4F\\u0370-\\u03FF\\u1F00-\\u1FFF]";
  const HG_RUN = `${HG}(?:[\\s'"\\u2018\\u2019\\u05F3\\u05F4\\u05BE.,;:!?/\\-]*${HG})*`;
  s = s.replace(new RegExp(`\\(\\s*${HG_RUN}\\s*[—–\\-]+\\s*`, "g"), "(");
  s = s.replace(new RegExp(`\\s*[—–\\-]+\\s*${HG_RUN}(?=\\s*[),.;:!?]|$)`, "g"), "");
  s = s.replace(new RegExp(`\\(\\s*${HG_RUN}\\s*\\)`, "g"), "");
  s = s.replace(new RegExp(`\\s*${HG_RUN}\\s*`, "g"), " ");
  // Clean any leftover empty parens or orphan separators after script removal
  s = s.replace(/\(\s*[;,—–\-:/]*\s*\)/g, "");
  s = s.replace(/\(\s*[;,—–\-:]+\s*(?!(?:KJV|WEB|YLT|LSV|LSB|ESV)\b)/g, "(");
  s = s.replace(/\s*[;,—–\-:]+\s*\)/g, ")");

  // 3. Expand verse & chapter abbreviations: (vv. 3–4), (v. 5; Genesis 1), ch. 2
  s = s.replace(/\bvv\.?\s*(\d+)\s*[–—-]\s*(\d+)\b/gi, "verses $1 to $2");
  s = s.replace(/\bvv\.?\s*(\d+)\s*,\s*(\d+)\b/gi, "verses $1 and $2");
  s = s.replace(/\bvv\.?\s*(\d+)\b/gi, "verses $1");
  s = s.replace(/\bv\.\s*(\d+)\s*[–—-]\s*(\d+)\b/gi, "verses $1 to $2");
  s = s.replace(/\bv\.\s*(\d+)\b/gi, "verse $1");
  s = s.replace(/\bchs\.?\s*(\d+)\s*[–—-]\s*(\d+)\b/gi, "chapters $1 to $2");
  s = s.replace(/\bch\.\s*(\d+)\b/gi, "chapter $1");

  const isOneChBook = (bk) => /^(?:Obadiah|Obad|Philemon|Phlm|2\s*John|2\s*Jn|3\s*John|3\s*Jn|Jude)$/i.test(bk.trim());

  // 4. Expand Bible book chapter:verse ranges & singles (e.g., Proverbs 19:27–29, Psalm 90:2, Genesis 1–11, Jude 3–4)
  s = s.replace(BOOK_CH_VERSE_RANGE_RE, (_, bk, ch, v1, v2) => {
    if (isOneChBook(bk)) return `${bk}, verses ${v1} to ${v2}`;
    const isPsa = /^Ps(?:alms?)?$/i.test(bk);
    return isPsa ? `Psalm ${ch}, verses ${v1} to ${v2}` : `${bk} chapter ${ch}, verses ${v1} to ${v2}`;
  });
  s = s.replace(BOOK_CH_VERSE_SINGLE_RE, (_, bk, ch, v1) => {
    if (isOneChBook(bk)) return `${bk}, verse ${v1}`;
    const isPsa = /^Ps(?:alms?)?$/i.test(bk);
    return isPsa ? `Psalm ${ch}, verse ${v1}` : `${bk} chapter ${ch}, verse ${v1}`;
  });
  // Continuation chapter:verse after semicolon (e.g., "; 8:20–22", "; 2:3")
  s = s.replace(/;\s*(\d+):(\d+)\s*[–—-]\s*(\d+)\b/g, "; chapter $1, verses $2 to $3");
  s = s.replace(/;\s*(\d+):(\d+)\b/g, "; chapter $1, verse $2");

  // Chapter ranges & single chapters after a Bible book (e.g., "Genesis 1–11", "(verse 5; Genesis 1)", "Jude 3–4")
  s = s.replace(BOOK_CH_RANGE_RE, (_, bk, c1, c2) => {
    if (isOneChBook(bk)) return `${bk} verses ${c1} to ${c2}`;
    const isPsa = /^Ps(?:alms?)?$/i.test(bk);
    return isPsa ? `Psalms ${c1} to ${c2}` : `${bk} chapters ${c1} to ${c2}`;
  });
  s = s.replace(BOOK_CH_SINGLE_IN_PAREN_RE, (_, lead, bk, ch) => {
    if (isOneChBook(bk)) return `${lead}${bk} verse ${ch}`;
    const isPsa = /^Ps(?:alms?)?$/i.test(bk);
    return isPsa ? `${lead}Psalm ${ch}` : `${lead}${bk} chapter ${ch}`;
  });

  // 4b. Minimal spoken translation attribution for manuscript-quoted tags (strip raw '-' and '©', zero inline copyright boilerplate)
  //     Collapse redundant attribution-section pairs first so "## Scripture & Attribution Notes" never repeats a name twice.
  s = s.replace(/\bLegacy Standard Bible\s*\(\s*[\-\u2013\u2014]\s*LSB\s*©?\s*\)/g, "Legacy Standard Bible");
  s = s.replace(/\bEnglish Standard Version\s*\(\s*[\-\u2013\u2014]\s*ESV\s*©?\s*\)/g, "English Standard Version");
  s = s.replace(/\(\s*[\-\u2013\u2014]\s*LSV\s*,\s*Literal Standard Version\s*\)/g, "(Literal Standard Version)");
  s = s.replace(
    /(\d)\s*[\-\u2013\u2014]\s*(KJV|WEB|YLT|LSV|LSB|ESV)\s*©?(?=$|[\s),.;:!?\]"'\u201D])/g,
    (_, digit, code) => `${digit}, ${SPOKEN_TRANSLATION_TAGS[code]}`
  );
  s = s.replace(
    /(^|[\s(\["'\u201D,;:])[\-\u2013\u2014]\s*(KJV|WEB|YLT|LSV|LSB|ESV)\s*©?(?=$|[\s),.;:!?\]"'\u201D])/g,
    (_, lead, code) => `${lead}${SPOKEN_TRANSLATION_TAGS[code]}`
  );
  // 1. Prevent "copyright ©" -> "copyright copyright"
  s = s.replace(/\bcopyright\s*©/gi, 'copyright');

  // 2. Scope "Job" -> "Jobe" strictly to biblical contexts (protects "Job Title")
  s = s.replace(/\bJob(?=\s+\d+|'s\b|\u2019s\b)/g, 'Jobe');
  s = s.replace(/\b(book of )Job\b/gi, '$1Jobe');

  // 3. Decimal section/version numbers ("6.3" -> "6 point 3" for natural voices)
  s = s.replace(/\b(\d+)\.(\d+)\b/g, '$1 point $2');

  // 4. Bare all-caps initialisms (spelled out cleanly without breaking LORD/GOD)
  const INITIALISMS = /\b(AI|KJV|YLT|WEB|LSB|LSV|WLC|TR|NT|OT|PTA|SA|USA|CC)\b/g;
  s = s.replace(INITIALISMS, (m) => m.split('').join('. ') + '.');
  // 5. Strip raw web URLs & dangling link glue (never read "h t t p s colon slash slash..." aloud),
  //    expand #1–#4 -> numbers 1 to 4, #N -> number N (leaving #Word hashtags alone),
  //    Part Roman numerals (Part I -> Part One), general numeric ranges, tilde approximations,
  //    vs. -> versus, and add a natural brief pause at em-dashes
  s = s.replace(/\bFor\s+permission\s+to\s+reuse,\s+visit\s+(?:https?:\/\/|www\.)[^\s)\]>,"']+\.?\s*/gi, "");
  s = s.replace(/\s*\(\s*(?:https?:\/\/|www\.)[^\s)\]>,"']+\s*\)/gi, "");
  s = s.replace(/\b(?:https?:\/\/|www\.)[^\s)\]>,"']+/gi, "");
  // Clean up orphan connectors left behind when a URL or .fl-social-link handle is skipped
  s = s.replace(/\(\s*(?:&|and|or|\||,|;|:|\s)*\s*\)/gi, "");
  s = s.replace(/\s*(?:&|and|\|)\s*(?=\))/gi, "");
  s = s.replace(/\(\s*(?:&|and|\|)\s*/gi, "(");
  s = s.replace(/\s*\|\s*/g, ", ");
  s = s.replace(/(^|[\s(\[—–-])#(\d+)\s*[–—-]\s*#(\d+)\b/g, "$1numbers $2 to $3");
  s = s.replace(/(^|[\s(\[—–-])#(\d+)\b/g, "$1number $2");
  const PART_ROMAN_MAP = {
    I: "One", II: "Two", III: "Three", IV: "Four", V: "Five",
    VI: "Six", VII: "Seven", VIII: "Eight", IX: "Nine", X: "Ten",
    XI: "Eleven", XII: "Twelve", XIII: "Thirteen", XIV: "Fourteen", XV: "Fifteen",
    XVI: "Sixteen", XVII: "Seventeen", XVIII: "Eighteen", XIX: "Nineteen", XX: "Twenty",
  };
  s = s.replace(
    /\bPart\s+(XX|XIX|XVIII|XVII|XVI|XV|XIV|XIII|XII|XI|X|IX|VIII|VII|VI|V|IV|III|II|I)\b/g,
    (_, r) => `Part ${PART_ROMAN_MAP[r] || r}`
  );
  s = s.replace(/\b(a|the|literal)\s+~\s*(?=\$?\d)/gi, "$1 roughly ");
  s = s.replace(/(^|[\s(\[—–-])~\s*(?=\$?\d)/g, "$1about ");
  s = s.replace(/~/g, " ");
  s = s.replace(/\bvs\.?(?=\s|$|[,;:)\]])/gi, "versus");
  s = s.replace(/\bK\s*[–—-]\s*12\b/g, "K through 12");
  s = s.replace(/\b(Chapters?|Days?|Points?|Parts?|Verses?|Labs?|Checks?|Steps?)\s+(\d+)\s*[–—-]\s*(\d+)\b/gi, "$1 $2 to $3");
  s = s.replace(/(\b\d{1,3}(?:,\d{3})*)\s*[–—]\s*(\d{1,3}(?:,\d{3})*\b)/g, "$1 to $2");
  // Insert natural brief comma pause at em-dashes between words/quotes/parens across all TTS engines
  s = s.replace(/([A-Za-z0-9)\]"'\u2019\u201D])\s*—\s*(?=[A-Za-z0-9(\["'\u2018\u201C])/g, "$1, ");
  s = s.replace(/,\s*,+/g, ",");

  return s
    .replace(/\u00a0/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\s+([.,;:!?])/g, "$1")
    .replace(/\(\s*\)/g, "")
    .trim();
}

const CLICK_READER_INSTRUCTION_RE =
  /\b(?:Click|Tap)\s+any\s+(?:Scripture\s+reference|verse\s+link)\s+as\s+you\s+read\s+to\s+open\s+the\s+(?:365DBR\s+)?Scripture\s+Reader[^.!?]*(?:[.!?]\s*|\(\s*$|$)/gi;
const ENDS_WITH_CLICK_READER_RE =
  /\b(?:Click|Tap)\s+any\s+(?:Scripture\s+reference|verse\s+link)\s+as\s+you\s+read\s+to\s+open\s+the\s+(?:365DBR\s+)?Scripture\s+Reader[^.!?]*\(?\s*$/i;

/**
 * Strips visual/click-only web/print instructions strictly for audio playback
 * (leaving rendered page & print copy 100% untouched).
 */
export function stripVisualUiPhrasesForAudio(text, { mode = "both", inReview = false, precedesRefs = false } = {}) {
  let s = String(text || "");

  // Parenthetical & inline click/tap web UI chrome irrelevant to audio listeners
  s = s.replace(/\s*\(\s*or\s+(?:tap|click|use)\s+(?:the\s+)?(?:interactive\s+)?(?:verse\s+links|integrated\s+365DBR\s+Scripture\s+[Rr]eader)[^)]*\)/gi, "");
  s = s.replace(/\s*or\s+by\s+using\s+the\s+integrated\s+365DBR\s+Scripture\s+[Rr]eader/gi, "");
  s = s.replace(/\s*or\s+the\s+integrated\s+365DBR\s+Scripture\s+[Rr]eader/gi, "");
  s = s.replace(/\s*or\s+the\s+online\s+text\b/gi, "");
  s = s.replace(CLICK_READER_INSTRUCTION_RE, "");

  // In Both mode inside Review/Lab cards, skip "Open your Bible to " / "Open your Bible and read " right before auto-read verse lists
  if (mode === "both" && inReview && precedesRefs) {
    s = s.replace(/\bOpen\s+your\s+(?:print\s+)?Bible(?:s)?\s+(?:to|and\s+read)\s*$/i, "");
    s = s.replace(/\bOpen\s+your\s+(?:print\s+)?Bible(?:s)?\s+(?:to|and\s+read)\s+/i, "");
  }

  return normalizeProseForSpeech(s);
}

function collectReadableBlocks(rootEl, { reviewMode = "read" } = {}) {
  if (!rootEl) return [];
  const raw = Array.from(
    rootEl.querySelectorAll(
      [
        ".fl-hero-header h1",
        ".fl-hero-header .fl-hero-subtitle",
        ".page-hero h1",
        ".page-hero .subtitle",
        ".fl-part-banner h1",
        ".fl-part-banner .fl-part-subtitle",
        ".fl-part-banner .fl-part-tagline",
        "h2",
        "h3",
        "h4",
        ".fl-day-sub",
        ".fl-chapter-subtitle",
        ".fl-challenges-lead",
        "[data-pid]",
        "blockquote",
        "ul.fl-list > li",
        "ol.fl-list > li",
        ".fl-audit-item .fl-audit-label > span:last-child",
        ".fl-lab-response-block > label.fl-response-label",
        ".fl-challenge-verses",
      ].join(",")
    )
  );

  const seen = new Set();
  const filtered = [];
  for (const el of raw) {
    if (seen.has(el) || isSkippedElement(el)) continue;
    if (reviewMode === "skip" && el.closest(".fl-lab-card")) continue;
    seen.add(el);
    filtered.push(el);
  }
  return filtered.filter((el) => {
    if (el.tagName === "ASIDE" || el.tagName === "BLOCKQUOTE") {
      const hasChildBlock = filtered.some((other) => other !== el && el.contains(other));
      if (hasChildBlock) return false;
    }
    return true;
  });
}

function tokenizeBlock(blockEl) {
  const tokens = [];

  function walk(node) {
    if (!node) return;
    if (node.nodeType === 3) {
      const txt = node.nodeValue || "";
      if (txt) tokens.push({ type: "text", text: txt });
      return;
    }
    if (node.nodeType !== 1) return;
    if (isSkippedElement(node)) return;

    if (node.classList.contains("refs")) {
      const anchors = Array.from(node.querySelectorAll("a")).filter(isScriptureAnchor);
      const links = anchors
        .map((a) => ({ ref: parseScriptureHref(a.getAttribute("href")), linkEl: a, label: (a.textContent || "").trim() }))
        .filter((x) => x.ref);
      if (links.length) {
        tokens.push({ type: "refs-group", links });
      }
      return;
    }

    if (isScriptureAnchor(node)) {
      const ref = parseScriptureHref(node.getAttribute("href"));
      if (ref) {
        tokens.push({ type: "ref-link", ref, linkEl: node, label: (node.textContent || "").trim() });
        return;
      }
    }

    for (let child = node.firstChild; child; child = child.nextSibling) {
      walk(child);
    }
  }

  walk(blockEl);

  const merged = [];
  for (const tok of tokens) {
    if (tok.type === "text" && merged.length && merged[merged.length - 1].type === "text") {
      merged[merged.length - 1].text += tok.text;
    } else {
      merged.push(tok);
    }
  }

  const normalized = [];
  let i = 0;
  while (i < merged.length) {
    const cur = merged[i];
    if (cur.type === "text" && cur.text.includes("(")) {
      const openIdx = cur.text.lastIndexOf("(");
      const beforeParen = cur.text.slice(0, openIdx);
      const afterOpen = cur.text.slice(openIdx + 1);

      if (!afterOpen.includes(")") && CITATION_GLUE_RE.test(afterOpen)) {
        let j = i + 1;
        const parenLinks = [];
        let closedAt = -1;
        let tailAfterClose = "";
        let validGroup = true;
        let lastSep = afterOpen;

        while (j < merged.length) {
          const t = merged[j];
          if (t.type === "ref-link") {
            parenLinks.push({ ref: t.ref, linkEl: t.linkEl, label: t.label, sepBefore: lastSep });
            lastSep = "";
            j++;
          } else if (t.type === "refs-group") {
            t.links.forEach((lk, idx) => {
              parenLinks.push({ ...lk, sepBefore: idx === 0 ? lastSep : (lk.sepBefore || "") });
            });
            lastSep = "";
            j++;
          } else if (t.type === "text") {
            const closePos = t.text.indexOf(")");
            if (closePos !== -1) {
              const insideBeforeClose = t.text.slice(0, closePos);
              if (CITATION_GLUE_RE.test(insideBeforeClose)) {
                closedAt = j;
                tailAfterClose = t.text.slice(closePos + 1);
              } else {
                validGroup = false;
              }
              break;
            } else if (CITATION_GLUE_RE.test(t.text)) {
              lastSep = t.text;
              j++;
            } else {
              validGroup = false;
              break;
            }
          } else {
            validGroup = false;
            break;
          }
        }

        if (validGroup && closedAt !== -1 && parenLinks.length > 0) {
          const afterClosingQuote = CLOSING_QUOTE_BEFORE_LINK_RE.test(cur.text);
          if (beforeParen) normalized.push({ type: "text", text: beforeParen });
          normalized.push({ type: "refs-group", links: parenLinks, afterClosingQuote });
          if (tailAfterClose) {
            merged[closedAt] = { type: "text", text: tailAfterClose };
            i = closedAt;
          } else {
            i = closedAt + 1;
          }
          continue;
        }
      }
    }
    normalized.push(cur);
    i++;
  }

  return normalized;
}

/**
 * Builds the ordered reading plan for a book root in one of the 3 modes:
 *   - 'book': prose/headings only, skipping <span class="refs"> and parenthetical citation groups
 *   - 'scriptures' (Bible Only): all cited 365DBR references in DOM order
 *   - 'both': DOM-order interleaving, splitting prose right at parenthetical or inline citations
 * Respects reviewMode ('read' | 'pause' | 'skip') and assigns stable blockKey & unitId for verified completion.
 */
export function buildListeningPlan(mode = "both", rootEl = null, startBlockEl = null, { reviewMode = "read" } = {}) {
  const main = rootEl || document.querySelector(".fl-main") || document.body;
  const blocks = collectReadableBlocks(main, { reviewMode });
  const plan = [];
  let citationGroupCounter = 0;

  let startIdx = 0;
  if (startBlockEl) {
    const exactIdx = blocks.indexOf(startBlockEl);
    if (exactIdx !== -1) {
      startIdx = exactIdx;
    } else {
      const containedIdx = blocks.findIndex((b) => startBlockEl.contains(b) || b.contains(startBlockEl));
      if (containedIdx !== -1) {
        startIdx = containedIdx;
      } else {
        const afterIdx = blocks.findIndex(
          (b) => (startBlockEl.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
        );
        if (afterIdx !== -1) startIdx = afterIdx;
      }
    }
  }

  const unitLocalCounters = new Map();
  const blockKeys = blocks.map((el) => {
    const uEl = el.closest("[data-fl-unit]");
    const uId = uEl ? (uEl.getAttribute("data-fl-unit") || "") : "";
    const pid = el.getAttribute("data-pid");
    if (pid) return `pid:${pid}`;
    if (el.id) return `id:${el.id}`;
    const cKey = `${uId}:${el.tagName.toLowerCase()}`;
    const n = unitLocalCounters.get(cKey) || 0;
    unitLocalCounters.set(cKey, n + 1);
    return `${cKey}:${n}`;
  });

  for (let bIdx = startIdx; bIdx < blocks.length; bIdx++) {
    const blockEl = blocks[bIdx];
    const unitEl = blockEl.closest("[data-fl-unit]");
    const unitId = unitEl ? (unitEl.getAttribute("data-fl-unit") || "") : "";
    const unitTitle = unitEl ? (unitEl.getAttribute("data-fl-unit-title") || "") : "";
    const inReview = Boolean(blockEl.closest(".fl-lab-card"));
    const isReviewQuestion = blockEl.matches("label.fl-response-label");
    const responseContainer = isReviewQuestion ? blockEl.closest(".fl-lab-response-block") : null;
    const responseInputEl = responseContainer ? responseContainer.querySelector("textarea, input") : null;
    const blockKey = blockKeys[bIdx];
    const tokens = tokenizeBlock(blockEl);
    if (!tokens.length) continue;

    const markPauseOnLastOfBlock = (itemsAddedBefore) => {
      if (reviewMode === "pause" && isReviewQuestion && plan.length > itemsAddedBefore) {
        plan[plan.length - 1].pauseAfter = true;
        plan[plan.length - 1].responseInputEl = responseInputEl;
      }
    };

    const planLenBefore = plan.length;

    if (mode === "book") {
      let buf = "";
      for (const tok of tokens) {
        if (tok.type === "text") buf += tok.text;
        else if (tok.type === "ref-link") buf += tok.label;
      }
      const clean = stripVisualUiPhrasesForAudio(buf, { mode, inReview, precedesRefs: false });
      if (clean) {
        plan.push({
          kind: "prose",
          id: `prose-${bIdx}`,
          blockKey,
          blockEl,
          unitId,
          unitTitle,
          inReview,
          text: clean,
        });
      }
      markPauseOnLastOfBlock(planLenBefore);
      continue;
    }

    if (mode === "scriptures") {
      for (const tok of tokens) {
        if (tok.type === "refs-group") {
          citationGroupCounter++;
          const gid = `cg-${citationGroupCounter}`;
          tok.links.forEach((lk, lIdx) => {
            plan.push({
              kind: "scripture-ref",
              id: `ref-${bIdx}-${citationGroupCounter}-${lIdx}`,
              groupId: gid,
              blockKey,
              ref: lk.ref,
              linkEl: lk.linkEl,
              label: lk.label,
              blockEl,
              unitId,
              unitTitle,
              inReview,
              prevRefInGroup: lIdx > 0 ? tok.links[lIdx - 1].ref : null,
              spokenInProse: false,
            });
          });
        } else if (tok.type === "ref-link") {
          citationGroupCounter++;
          const gid = `cg-${citationGroupCounter}`;
          plan.push({
            kind: "scripture-ref",
            id: `ref-${bIdx}-${citationGroupCounter}-0`,
            groupId: gid,
            blockKey,
            ref: tok.ref,
            linkEl: tok.linkEl,
            label: tok.label,
            blockEl,
            unitId,
            unitTitle,
            inReview,
            prevRefInGroup: null,
            spokenInProse: false,
          });
        }
      }
      markPauseOnLastOfBlock(planLenBefore);
      continue;
    }

    // Mode === "both": split prose right at parenthetical citation groups & inline links
    let proseBuf = "";
    let segIdx = 0;

    const flushProse = ({ absorbLeadingPunct = false, precedesRefs = false } = {}) => {
      let txt = proseBuf;
      proseBuf = "";
      if (absorbLeadingPunct) {
        txt = txt.replace(/^[\s.,;:—–\-]+/, "");
      }
      const clean = stripVisualUiPhrasesForAudio(txt, { mode, inReview, precedesRefs });
      if (clean && /[A-Za-z0-9]/.test(clean)) {
        plan.push({
          kind: "prose",
          id: `prose-${bIdx}-${segIdx++}`,
          blockKey,
          blockEl,
          unitId,
          unitTitle,
          inReview,
          text: clean,
        });
      }
    };

    let justEndedCitation = false;
    let swallowClosingParen = false;
    for (let tIdx = 0; tIdx < tokens.length; tIdx++) {
      const tok = tokens[tIdx];

      if (tok.type === "text") {
        let piece = tok.text;
        if (swallowClosingParen) {
          piece = piece.replace(/^\s*\)\s*[.,;:!?]*/, "");
          swallowClosingParen = false;
        }
        if (justEndedCitation) {
          const leadPunct = piece.match(/^(\s*[.,;:!?]+)(.*)$/s);
          if (leadPunct) {
            piece = leadPunct[2] || "";
          }
          justEndedCitation = false;
        }
        proseBuf += piece;
        continue;
      }

      if (tok.type === "refs-group") {
        const wasClickReaderPrompt = ENDS_WITH_CLICK_READER_RE.test(proseBuf);
        if (wasClickReaderPrompt) {
          flushProse({ precedesRefs: true });
          justEndedCitation = true;
          continue;
        }

        let linksToFetch = tok.links;
        if (tok.afterClosingQuote || CLOSING_QUOTE_BEFORE_LINK_RE.test(proseBuf)) {
          // Suppress duplicate Scripture Reader fetch for the link immediately following a closing quote
          // (plus any comma-chained same-chapter verse continuation like "Romans 13:1, 4").
          const firstLk = tok.links[0];
          let suppressedCount = 1;
          while (suppressedCount < tok.links.length) {
            const nextLk = tok.links[suppressedCount];
            if (
              nextLk.ref.book === firstLk.ref.book &&
              nextLk.ref.chapter === firstLk.ref.chapter &&
              /^\s*,\s*$/.test(nextLk.sepBefore || "") &&
              /^\d+(?:[–—-]\d+)?$/.test(nextLk.label || "")
            ) {
              suppressedCount++;
            } else {
              break;
            }
          }
          const inlineLabel = tok.links
            .slice(0, suppressedCount)
            .map((lk) => lk.label)
            .join(", ");
          proseBuf += /\(\s*$/.test(proseBuf) ? `${inlineLabel})` : ` (${inlineLabel})`;
          linksToFetch = tok.links.slice(suppressedCount);
          if (!linksToFetch.length) {
            continue;
          }
        }

        flushProse({ precedesRefs: true });
        citationGroupCounter++;
        const gid = `cg-${citationGroupCounter}`;
        linksToFetch.forEach((lk, lIdx) => {
          plan.push({
            kind: "scripture-ref",
            id: `ref-${bIdx}-${citationGroupCounter}-${lIdx}`,
            groupId: gid,
            blockKey,
            ref: lk.ref,
            linkEl: lk.linkEl,
            label: lk.label,
            blockEl,
            unitId,
            unitTitle,
            inReview,
            prevRefInGroup: lIdx > 0 ? linksToFetch[lIdx - 1].ref : null,
            spokenInProse: false,
          });
        });
        justEndedCitation = true;
        continue;
      }

      if (tok.type === "ref-link") {
        // Adjacent closing-quote + link guard: read quoted text + inline reference once, skip Scripture Reader fetch.
        if (CLOSING_QUOTE_BEFORE_LINK_RE.test(proseBuf)) {
          const suppressedLabels = [tok.label];
          let look = tIdx + 1;
          while (look + 1 < tokens.length && tokens[look].type === "text" && tokens[look + 1].type === "ref-link") {
            const between = tokens[look].text;
            const nextTok = tokens[look + 1];
            if (
              /^\s*,\s*$/.test(between) &&
              nextTok.ref.book === tok.ref.book &&
              nextTok.ref.chapter === tok.ref.chapter &&
              /^\d+(?:[–—-]\d+)?$/.test(nextTok.label || "")
            ) {
              suppressedLabels.push(nextTok.label);
              look += 2;
            } else {
              break;
            }
          }
          proseBuf += suppressedLabels.join(", ");
          tIdx = look - 1;
          continue;
        }

        const chainedLinks = [{ ref: tok.ref, linkEl: tok.linkEl, label: tok.label }];
        let look = tIdx + 1;
        while (look + 1 < tokens.length && tokens[look].type === "text" && tokens[look + 1].type === "ref-link") {
          const between = tokens[look].text;
          if (/^\s*(?:;|,|and|&)\s*$/i.test(between)) {
            chainedLinks.push({
              ref: tokens[look + 1].ref,
              linkEl: tokens[look + 1].linkEl,
              label: tokens[look + 1].label,
            });
            look += 2;
          } else {
            break;
          }
        }

        if (ENDS_WITH_CLICK_READER_RE.test(proseBuf)) {
          flushProse({ precedesRefs: true });
          tIdx = look - 1;
          swallowClosingParen = true;
          justEndedCitation = true;
          continue;
        }

        // Inside Review/Lab cards, if prose before this ref list is just "Open your Bible to ", strip it and read verses directly!
        const strippedBefore = stripVisualUiPhrasesForAudio(proseBuf, { mode, inReview, precedesRefs: true });
        const wasReviewOpenBible =
          inReview &&
          /\bOpen\s+your\s+(?:print\s+)?Bible(?:s)?\s+(?:to|and\s+read)\s*$/i.test(proseBuf.trim()) &&
          !strippedBefore;

        if (wasReviewOpenBible) {
          proseBuf = "";
        } else {
          const inlineLabels = chainedLinks.map((x) => x.label).join(", ");
          proseBuf += inlineLabels;
          flushProse({ precedesRefs: true });
        }

        citationGroupCounter++;
        const gid = `cg-${citationGroupCounter}`;
        chainedLinks.forEach((lk, lIdx) => {
          plan.push({
            kind: "scripture-ref",
            id: `ref-${bIdx}-${citationGroupCounter}-${lIdx}`,
            groupId: gid,
            blockKey,
            ref: lk.ref,
            linkEl: lk.linkEl,
            label: lk.label,
            blockEl,
            unitId,
            unitTitle,
            inReview,
            prevRefInGroup: lIdx > 0 ? chainedLinks[lIdx - 1].ref : null,
            spokenInProse: !wasReviewOpenBible && chainedLinks.length === 1,
          });
        });

        tIdx = look - 1;
        justEndedCitation = true;
      }
    }

    flushProse({ precedesRefs: false });
    markPauseOnLastOfBlock(planLenBefore);
  }

  return plan;
}

/* ==========================================================================
   3. Zero-DOM-Mutation Word & Clause Highlighter (CSS Custom Highlight API)
   ========================================================================== */
function createProseWordHighlighter({ onActiveRect = null } = {}) {
  const supported =
    typeof CSS !== "undefined" &&
    Boolean(CSS.highlights) &&
    typeof Highlight !== "undefined";

  let rafId = 0;
  let paused = false;
  let elapsedMs = 0;
  let lastTs = 0;
  let totalMs = 0;
  let timeline = [];
  let activeIdx = -1;
  let lastBlockEl = null;
  let lastChunkEndWordIdx = 0;

  function clear() {
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    paused = false;
    elapsedMs = 0;
    timeline = [];
    activeIdx = -1;
    lastBlockEl = null;
    lastChunkEndWordIdx = 0;
    if (supported) {
      try {
        CSS.highlights.delete("fl-tts-word");
        CSS.highlights.delete("fl-tts-clause");
      } catch (_) {}
    }
  }

  function applyWord(idx, forceScroll = false) {
    if (idx === activeIdx) return;
    activeIdx = idx;
    const entry = timeline[idx];
    if (!entry || !entry.range) return;
    if (supported) {
      try {
        CSS.highlights.set("fl-tts-word", new Highlight(entry.range));
      } catch (_) {}
    }
    if (typeof onActiveRect === "function") {
      try {
        const rect = entry.range.getBoundingClientRect();
        if (rect && rect.height > 0) onActiveRect(rect, { force: forceScroll });
      } catch (_) {}
    }
  }

  function runLoop() {
    lastTs = performance.now();
    const tick = (now) => {
      if (paused) return;
      elapsedMs += Math.max(0, now - lastTs);
      lastTs = now;
      let idx = timeline.length - 1;
      for (let i = 0; i < timeline.length; i++) {
        if (elapsedMs < timeline[i].endMs) {
          idx = i;
          break;
        }
      }
      applyWord(idx);
      if (elapsedMs < totalMs + 250) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };
    rafId = requestAnimationFrame(tick);
  }

  function pause() {
    paused = true;
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
  }

  function resume() {
    if (!paused || !timeline.length) return;
    paused = false;
    runLoop();
  }

  function highlightChunk(blockEl, chunkText, durationSec) {
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (!blockEl || !chunkText) {
      if (supported) {
        try {
          CSS.highlights.delete("fl-tts-word");
          CSS.highlights.delete("fl-tts-clause");
        } catch (_) {}
      }
      return false;
    }

    if (lastBlockEl !== blockEl) {
      lastBlockEl = blockEl;
      lastChunkEndWordIdx = 0;
    }

    const textNodes = [];
    let fullText = "";
    const walker = document.createTreeWalker(blockEl, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent) return NodeFilter.FILTER_REJECT;
        if (parent.closest(".refs") || isSkippedElement(parent)) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let n;
    while ((n = walker.nextNode())) {
      const val = n.nodeValue || "";
      if (!val) continue;
      textNodes.push({ node: n, start: fullText.length, end: fullText.length + val.length });
      fullText += val;
    }
    if (!fullText.trim()) return;

    const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9'\s]/g, " ").replace(/\s+/g, " ").trim();
    const wordRe = /[A-Za-z0-9\u2019']+(?:-[A-Za-z0-9\u2019']+)*[,.;:!?]*/g;
    const domWords = [];
    let m;
    while ((m = wordRe.exec(fullText)) !== null) {
      domWords.push({ raw: m[0], norm: norm(m[0]), start: m.index, end: m.index + m[0].length });
    }
    const chunkWords = String(chunkText).match(wordRe) || [];
    if (!domWords.length || !chunkWords.length) return;

    const chunkNorms = chunkWords.map((w) => norm(w)).filter(Boolean);
    const searchFrom = Math.min(lastChunkEndWordIdx, Math.max(0, domWords.length - 1));
    let matchStart = searchFrom;

    if (chunkNorms.length > 0) {
      const probeLen = Math.min(4, chunkNorms.length);
      let bestScore = -1;
      for (let pass = 0; pass < 2; pass++) {
        const lo = pass === 0 ? searchFrom : 0;
        const hi = pass === 0 ? domWords.length - probeLen : Math.min(searchFrom, domWords.length - probeLen);
        for (let i = lo; i <= hi; i++) {
          let sc = 0;
          for (let k = 0; k < probeLen; k++) {
            if (domWords[i + k].norm === chunkNorms[k]) sc++;
          }
          if (sc > bestScore) {
            bestScore = sc;
            matchStart = i;
            if (sc === probeLen) break;
          }
        }
        if (bestScore >= Math.ceil(probeLen * 0.75)) break;
      }
    }

    const sliceEnd = Math.min(domWords.length, matchStart + Math.max(1, chunkWords.length));
    const matched = domWords.slice(matchStart, sliceEnd);
    if (!matched.length) return;
    lastChunkEndWordIdx = sliceEnd;

    const makeRange = (cStart, cEnd) => {
      let sNode = null, sOff = 0, eNode = null, eOff = 0;
      for (let i = 0; i < textNodes.length; i++) {
        const tn = textNodes[i];
        if (!sNode && cStart >= tn.start && cStart <= tn.end) {
          sNode = tn.node;
          sOff = cStart - tn.start;
        }
        if (cEnd >= tn.start && cEnd <= tn.end) {
          eNode = tn.node;
          eOff = cEnd - tn.start;
          break;
        }
      }
      if (!sNode || !eNode) return null;
      try {
        const r = document.createRange();
        r.setStart(sNode, sOff);
        r.setEnd(eNode, eOff);
        return r;
      } catch (_) {
        return null;
      }
    };

    const clauseRange = makeRange(matched[0].start, matched[matched.length - 1].end);
    if (supported) {
      try {
        if (clauseRange) CSS.highlights.set("fl-tts-clause", new Highlight(clauseRange));
      } catch (_) {}
    }

    const weights = matched.map((w) => {
      const letters = w.raw.replace(/[^A-Za-z0-9]/g, "").length;
      let wt = Math.max(2.2, letters * 0.95 + 1.2);
      if (/[.?!]$/.test(w.raw)) wt += 5.5;
      else if (/[,;:—–]$/.test(w.raw)) wt += 2.8;
      return wt;
    });
    const totalWt = weights.reduce((a, b) => a + b, 0) || 1;
    const estDurationMs =
      durationSec && durationSec > 0.15 ? durationSec * 1000 : Math.max(700, matched.length * 370);

    let acc = 0;
    timeline = matched.map((w, idx) => {
      const startMs = (acc / totalWt) * estDurationMs;
      acc += weights[idx];
      const endMs = (acc / totalWt) * estDurationMs;
      const trimPunct = (w.raw.match(/[,.;:!?—–]+$/)?.[0]?.length) || 0;
      return {
        startMs,
        endMs,
        range: makeRange(w.start, Math.max(w.start + 1, w.end - trimPunct)),
      };
    });

    totalMs = estDurationMs;
    elapsedMs = 0;
    paused = false;
    activeIdx = -1;
    applyWord(0, true);
    runLoop();
    return true;
  }

  return { highlightChunk, pause, resume, clear };
}

/* ==========================================================================
   4. Verified Full-Unit Listening Tracker (Zero Penalty for Pause / Re-Read)
   ========================================================================== */
function createUnitCompletionTracker(bookId) {
  const storageKey = `fl.tts.heard.${bookId || "book"}`;
  const heardByUnit = new Map(); // unitId -> Set<blockKey>

  // Restore session progress so page reloads or re-reading never erase heard sections
  try {
    const raw = sessionStorage.getItem(storageKey);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        Object.entries(parsed).forEach(([uid, arr]) => {
          if (Array.isArray(arr)) heardByUnit.set(uid, new Set(arr));
        });
      }
    }
  } catch (_) {}

  function persist() {
    try {
      const obj = {};
      for (const [uid, set] of heardByUnit.entries()) {
        obj[uid] = Array.from(set);
      }
      sessionStorage.setItem(storageKey, JSON.stringify(obj));
    } catch (_) {}
  }

  function recordHeard(unitId, blockKey) {
    if (!unitId || !blockKey) return;
    let set = heardByUnit.get(unitId);
    if (!set) {
      set = new Set();
      heardByUnit.set(unitId, set);
    }
    if (!set.has(blockKey)) {
      set.add(blockKey);
      persist();
    }
  }

  function getRequiredBlockKeys(unitId, mode, reviewMode) {
    const unitEl = document.querySelector(`[data-fl-unit="${CSS.escape(unitId)}"]`);
    if (!unitEl) return [];
    const fullPlanForUnit = buildListeningPlan(mode, unitEl, null, { reviewMode });
    const req = new Set();
    for (const step of fullPlanForUnit) {
      if (step.unitId === unitId && step.blockKey) {
        req.add(step.blockKey);
      }
    }
    return Array.from(req);
  }

  function isUnitFullyHeard(unitId, mode, reviewMode) {
    if (!unitId) return false;
    const req = getRequiredBlockKeys(unitId, mode, reviewMode);
    if (!req.length) return false;
    const heard = heardByUnit.get(unitId);
    if (!heard || heard.size < req.length) return false;
    return req.every((k) => heard.has(k));
  }

  return { recordHeard, isUnitFullyHeard, getHeardMap: () => heardByUnit };
}

/* ==========================================================================
   5. Main Foundations Library TTS Controller & Compact Header UI
   ========================================================================== */
async function initFlTts() {
  if (typeof document === "undefined" || !document.body) return;
  const bookId = document.body.getAttribute("data-fl-book");
  if (!bookId) return;

  const row2 = document.querySelector(".fl-topbar-row2");
  if (!row2 || document.getElementById("fl-tts-controls")) return;

  const ttsBase = resolveTtsBaseUrlLocal();
  let mts;
  try {
    mts = await import(`${ttsBase}mts-tts.js`);
  } catch (err) {
    console.warn("[fl-tts] Could not load shared mts-tts.js:", err);
    return;
  }

  const engine = mts.createTtsEngine({ baseUrl: ttsBase });
  const dataLoader = createScriptureDataLoader();
  let lastWordScrollTs = 0;
  const wordHL = createProseWordHighlighter({
    onActiveRect: (rect, opts) => scrollRectIntoComfortableView(rect, opts),
  });
  const unitTracker = createUnitCompletionTracker(bookId);

  // State
  let mode = getSavedMode();
  let reviewMode = getSavedReviewMode();
  let focalTranslation = getSavedFocalTranslation();
  let compareTranslation = getSavedCompareTranslation(focalTranslation);
  const sessionDownloadedVoices = new Set(); // tracks voices downloaded in current tab when CacheStorage is unavailable on plain HTTP LAN
  let deviceVoice = null;
  let tiers = [];
  let selectedTierId = mts.getSavedTierPref() || null;
  let voiceByTier = {};
  let playbackStatus = "stopped"; // 'stopped' | 'loading' | 'playing' | 'paused'
  let downloadState = null; // { tierId, voiceId, pct, phase, label }
  let ttsError = "";
  let offlineNotice = "";
  let offlineNoticeTitle = "";
  function clearOfflineNotice() {
    offlineNotice = "";
    offlineNoticeTitle = "";
  }
  let completionToast = "";
  let completionToastTimer = null;
  let isPickerOpen = false;
  let isModeMenuOpen = false;

  // Plan, streaming cursor, section anchors & pause states
  let masterPlan = [];
  let planCursor = 0;
  let currentItem = null;
  let activeProseEl = null;
  let activeRefLinkEl = null;
  let lastActiveUnitId = "";
  let lastActiveUnitTitle = "";
  let readerAutoOpenedByTts = false;
  let userClosedRunId = null;
  let iframeReady = false;
  let pendingIframeNav = null;
  let pausedForFetchErrorStepIdx = -1;
  const skippedCitationKeys = new Set();
  const verbatimRetriedKeys = new Set();
  let pausedAtReviewStepIdx = -1;
  let pausedAtReviewPrompt = false;
  let lastAnchorEl = null;
  let lastAnchorTime = 0;
  let pausedScrollY = 0;
  let userMovedWhilePaused = false;
  let isAutoScrolling = false;
  let autoScrollTimer = null;

  function detectDeviceVoice() {
    if (typeof window === "undefined" || !window.speechSynthesis) return null;
    return mts.selectUsableEnglishVoice(window.speechSynthesis.getVoices());
  }

  async function refreshCatalog(probeWebGPU = false) {
    deviceVoice = detectDeviceVoice();
    tiers = await engine.getTierCatalog(deviceVoice, { probeWebGPU });
    const nextVoices = {};
    for (const t of tiers) {
      nextVoices[t.id] = mts.getSavedVoicePref(t.id, t.defaultVoice) || t.selectedVoiceId || t.defaultVoice;
    }
    voiceByTier = nextVoices;

    if (!selectedTierId || !tiers.some((t) => t.id === selectedTierId)) {
      const cachedNeural = tiers.find((t) => t.isNeural && t.cached);
      selectedTierId = cachedNeural
        ? cachedNeural.id
        : (tiers.find((t) => t.id === "device")?.id || tiers[0]?.id || null);
    }
    renderControls();
    if (isPickerOpen) renderPicker();
  }

  function getActiveTierObj() {
    return tiers.find((t) => t.id === selectedTierId) || tiers[0] || null;
  }

  function getActiveVoiceId(tierId = selectedTierId) {
    const t = tiers.find((x) => x.id === tierId);
    if (!t) return null;
    return voiceByTier[tierId] || t.selectedVoiceId || t.defaultVoice || null;
  }

  function isVoiceReady(tierObj, voiceId) {
    if (!tierObj) return false;
    if (!tierObj.isNeural) return true;
    const vid = voiceId || getActiveVoiceId(tierObj.id);
    if (vid && sessionDownloadedVoices.has(`${tierObj.id}::${vid}`)) return true;
    const vObj = (tierObj.voices || []).find((v) => v.id === vid);
    return Boolean(vObj ? vObj.cached : tierObj.cached);
  }

  function isActiveVoiceCached() {
    const t = getActiveTierObj();
    if (!t) return false;
    return isVoiceReady(t, getActiveVoiceId(t.id));
  }

  function flashCompletionToast(msg) {
    completionToast = msg;
    if (completionToastTimer) clearTimeout(completionToastTimer);
    completionToastTimer = setTimeout(() => {
      completionToast = "";
      renderControls();
    }, 5000);
    renderControls();
  }

  function maybeAutoMarkUnitComplete(unitId, unitTitle) {
    if (!unitId) return;
    if (!unitTracker.isUnitFullyHeard(unitId, mode, reviewMode)) return;
    if (window.FLApp && typeof window.FLApp.markUnitComplete === "function") {
      window.FLApp.markUnitComplete(unitId);
      const shortTitle = (unitTitle || unitId).split(":")[0].trim();
      flashCompletionToast(`✓ ${shortTitle} marked complete`);
    }
  }

  // --- Embedded 365DBR Scripture Reader Sync (With Temporary Focal Translation Match) ---
  function postToBibleFrame(payload) {
    const frame = document.getElementById("bible-frame");
    if (!frame || !frame.contentWindow) return false;
    try {
      frame.contentWindow.postMessage(payload, window.location.origin);
      return true;
    } catch (_) {
      return false;
    }
  }

  function prewarmBibleFrame(firstRef) {
    if (!firstRef) return;
    const frame = document.getElementById("bible-frame");
    if (!frame) return;
    const curSrc = frame.getAttribute("src") || "";
    if (!curSrc || curSrc === "about:blank") {
      iframeReady = false;
      frame.setAttribute("src", firstRef.url);
    }
  }

  function openAndSyncReader(ref, verseNum, speechText, durationSec, isContinuation, spokenTr = null) {
    const drawer = document.getElementById("bible-drawer");
    const frame = document.getElementById("bible-frame");
    const titleEl = document.getElementById("drawer-title");
    const extEl = document.getElementById("drawer-ext");
    if (!drawer || !frame || !ref) return;

    const suppressed =
      (mode === "scriptures" && userClosedRunId === "scriptures-all") ||
      (mode === "both" && userClosedRunId && userClosedRunId === currentItem?.groupId);

    const activeTr = String(spokenTr || focalTranslation || "lsb").toLowerCase();
    const trLabel = TRANSLATION_LABELS[activeTr] || activeTr.toUpperCase();
    const displayRef = formatRefDisplay(ref, verseNum);
    if (titleEl) titleEl.textContent = `${displayRef} (${trLabel})`;
    if (extEl) extEl.setAttribute("href", ref.url);

    const vid = `${ref.book}.${ref.chapter}.${verseNum}`;
    const navMsg = {
      type: "dbr-navigate",
      book: ref.book,
      chapter: String(ref.chapter),
      verse: String(verseNum),
      focal: activeTr,
      temporaryFocal: true,
      speaking: true,
      text: speechText || "",
      durationSec: durationSec || 0,
    };

    const curSrc = frame.getAttribute("src") || "";
    if (!curSrc || curSrc === "about:blank") {
      iframeReady = false;
      pendingIframeNav = navMsg;
      frame.setAttribute("src", `/365DBR/bible.html?book=${ref.book}&chapter=${ref.chapter}&verse=${verseNum}&fullverse=1`);
    } else if (iframeReady) {
      if (isContinuation) {
        postToBibleFrame({
          type: "dbr-fl-speech",
          verseId: vid,
          text: speechText || "",
          durationSec: durationSec || 0,
        });
      } else {
        postToBibleFrame(navMsg);
      }
    } else {
      pendingIframeNav = navMsg;
    }

    if (!suppressed && !drawer.classList.contains("open")) {
      readerAutoOpenedByTts = true;
      if (window.FLApp && typeof window.FLApp.openReader === "function") {
        window.FLApp.openReader(ref.url, `${displayRef} (${trLabel})`, activeRefLinkEl || activeProseEl, {
          skipIframeSrc: true,
          fromTts: true,
        });
      } else {
        drawer.classList.add("open");
        drawer.setAttribute("aria-hidden", "false");
        drawer.removeAttribute("inert");
        drawer.inert = false;
        document.body.classList.add("drawer-open");
      }
    }
  }

  function closeReaderIfAutoOpened(restoreFocal = false) {
    postToBibleFrame({ type: "dbr-fl-speech", stopped: true, restoreFocal });
    const drawer = document.getElementById("bible-drawer");
    if (!drawer) return;
    if (drawer.classList.contains("open") && (readerAutoOpenedByTts || mode === "both")) {
      readerAutoOpenedByTts = false;
      if (window.FLApp && typeof window.FLApp.closeReader === "function") {
        window.FLApp.closeReader({ fromTts: true });
      } else {
        drawer.classList.remove("open");
        drawer.setAttribute("aria-hidden", "true");
        drawer.setAttribute("inert", "");
        drawer.inert = true;
        document.body.classList.remove("drawer-open");
      }
    }
  }

  window.addEventListener("message", (e) => {
    if (e.origin !== window.location.origin) return;
    const msg = e.data;
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "dbr-ready") {
      iframeReady = true;
      if (pendingIframeNav) {
        const toSend = pendingIframeNav;
        pendingIframeNav = null;
        postToBibleFrame(toSend);
      }
    } else if (msg.type === "dbr-focal-changed") {
      const next = String(msg.focal || "").toLowerCase();
      if (next && TRANSLATION_LABELS[next] && next !== focalTranslation) {
        focalTranslation = next;
        saveFlTranslation(next);
        if (compareTranslation === next) {
          compareTranslation = getSavedCompareTranslation(next);
        }
        renderControls();
        if (isPickerOpen) renderPicker();
      }
    } else if (msg.type === "dbr-compare-changed") {
      const next = String(msg.compare || "").toLowerCase();
      if (next && TRANSLATION_LABELS[next] && next !== compareTranslation) {
        compareTranslation = next;
        saveCompareTranslation(next);
        if (isPickerOpen) renderPicker();
      }
    }
  });

  document.addEventListener("fl:reader-closed", (ev) => {
    if (ev.detail && ev.detail.fromTts) return;
    readerAutoOpenedByTts = false;
    if (playbackStatus === "playing" || playbackStatus === "loading") {
      if (mode === "scriptures") {
        userClosedRunId = "scriptures-all";
      } else if (mode === "both" && currentItem?.groupId) {
        userClosedRunId = currentItem.groupId;
      }
      renderControls();
    }
  });

  // --- Visual Highlight & Scroll Helpers on FL Page ---
  function clearPageHighlights() {
    wordHL.clear();
    if (activeProseEl) {
      activeProseEl.classList.remove("fl-tts-speaking");
      activeProseEl = null;
    }
    if (activeRefLinkEl) {
      activeRefLinkEl.classList.remove("fl-tts-ref-active");
      activeRefLinkEl = null;
    }
  }

  function scrollRectIntoComfortableView(rect, { force = false } = {}) {
    if (!rect || !rect.height) return;
    // Never fight the embedded Scripture Reader overlay on mobile
    if (document.body.classList.contains("drawer-open") && window.innerWidth <= 900) return;
    const now = performance.now();
    if (!force && now - lastWordScrollTs < 420) return;
    const isImmersive = document.body.classList.contains("fl-tts-mobile-immersive");
    const topbarH = isImmersive
      ? 42
      : parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--fl-topbar-height")) || 76;
    const viewH = window.innerHeight;
    const topEdge = topbarH + 10;
    const bottomClearance = isImmersive ? 26 : 96;
    const bottomEdge = Math.max(topEdge + 80, viewH - bottomClearance);
    if (rect.top < topEdge || rect.bottom > bottomEdge) {
      const leadOffset = Math.min(72, Math.max(24, Math.round((bottomEdge - topEdge) * 0.2)));
      const targetY = Math.max(0, Math.round(window.scrollY + rect.top - topEdge - leadOffset));
      if (Math.abs(targetY - window.scrollY) < 12) return;
      lastWordScrollTs = now;
      isAutoScrolling = true;
      if (autoScrollTimer) clearTimeout(autoScrollTimer);
      autoScrollTimer = setTimeout(() => { isAutoScrolling = false; }, 750);
      window.scrollTo({ top: targetY, behavior: "smooth" });
    }
  }

  function scrollBlockIntoComfortableView(el) {
    if (!el || !el.getBoundingClientRect) return;
    scrollRectIntoComfortableView(el.getBoundingClientRect(), { force: true });
  }

  // --- Inject Subtle 1-Tap Play Buttons on Section / Chapter / Day / Lab Headings ---
  function injectSectionPlayButtons() {
    const main = document.querySelector(".fl-main");
    if (!main) return;
    const headings = main.querySelectorAll(
      [
        "#about-resource > h2",
        ".fl-chapter-header > h2",
        ".fl-day-header > h3",
        ".fl-chapter-subsection > h3",
        ".fl-lab-header > h3",
        ".fl-lab-header > h4",
        "#reader-challenges > h2",
      ].join(",")
    );
    headings.forEach((h) => {
      if (h.querySelector(".fl-sec-play-btn")) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "fl-sec-play-btn no-print";
      btn.title = "Listen from this section";
      btn.setAttribute("aria-label", `Listen from ${(h.textContent || "this section").trim()}`);
      btn.textContent = "▶";
      btn.addEventListener("click", async (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        lastAnchorEl = h;
        lastAnchorTime = Date.now();
        userMovedWhilePaused = false;
        queue.unlockAudio();
        if (!isActiveVoiceCached()) {
          isPickerOpen = true;
          await refreshCatalog(true);
          renderPicker();
          return;
        }
        await startPlayback(h);
      });
      h.appendChild(btn);
    });
  }

  // Track last-clicked TOC links & reading blocks for smart Start & Resume
  function initAnchorTracking() {
    document.addEventListener("click", (e) => {
      const tocLink = e.target.closest(".fl-sidebar a[href^='#']");
      if (tocLink) {
        const hash = (tocLink.getAttribute("href") || "").replace(/^#/, "");
        if (hash) {
          const target = document.getElementById(hash) || document.querySelector(`[data-fl-unit="${CSS.escape(hash)}"]`);
          if (target) {
            lastAnchorEl = target;
            lastAnchorTime = Date.now();
            if (playbackStatus === "paused") userMovedWhilePaused = true;
          }
        }
        return;
      }

      if (e.target.closest("a, button, input, textarea, select, label, .fl-topbar, #bible-drawer, #fl-tts-picker, #fl-tts-mode-menu, #fl-study-popover")) {
        return;
      }
      if (window.getSelection && window.getSelection().toString().length > 0) return;

      const blk = e.target.closest(".fl-main [data-pid], .fl-main h2, .fl-main h3, .fl-main h4");
      if (blk && !isSkippedElement(blk)) {
        lastAnchorEl = blk;
        lastAnchorTime = Date.now();
        if (playbackStatus === "paused" && blk !== activeProseEl) {
          userMovedWhilePaused = true;
        }
      }
    });

    window.addEventListener(
      "scroll",
      () => {
        if (isAutoScrolling) {
          if (playbackStatus === "paused") pausedScrollY = window.scrollY;
          return;
        }
        if (playbackStatus === "paused" && !userMovedWhilePaused) {
          if (Math.abs(window.scrollY - pausedScrollY) > 150) {
            userMovedWhilePaused = true;
          }
        }
      },
      { passive: true }
    );
  }

  function resolveStartAnchor(explicitEl) {
    if (explicitEl) return explicitEl;
    if (lastAnchorEl && lastAnchorEl.isConnected) {
      const rect = lastAnchorEl.getBoundingClientRect();
      const recent = Date.now() - lastAnchorTime < 15000;
      const inView = rect.bottom > 40 && rect.top < window.innerHeight;
      if (recent || inView) return lastAnchorEl;
    }
    if (window.scrollY >= 40 && window.FLApp && typeof window.FLApp.findReadingAnchor === "function") {
      return window.FLApp.findReadingAnchor(null);
    }
    return null;
  }

  function citationIdentity(ref) {
    if (!ref) return "";
    const spec = ref.verseSpec
      || (ref.startVerse === ref.endVerse ? String(ref.startVerse) : `${ref.startVerse}-${ref.endVerse}`);
    return `${ref.book}.${ref.chapter}:${spec}`;
  }

  // --- Batch Expander for Streaming Queue (Preserves WebGPU-Safe Chunking & Zero-Bleed Review Pause!) ---
  async function loadVerbatimWithSelfHeal(step, useReload) {
    const key = `${citationIdentity(step.ref)}|${focalTranslation}`;
    try {
      if (useReload && step.ref) await dataLoader.purgeStaleCitation(step.ref);
      return await dataLoader.fetchVerbatimVerses(
        step.ref,
        focalTranslation,
        useReload ? { cache: "reload" } : undefined
      );
    } catch (err) {
      const online = typeof navigator === "undefined" || navigator.onLine !== false;
      if (useReload || !online || !key || verbatimRetriedKeys.has(key)) throw err;
      verbatimRetriedKeys.add(key);
      if (step.ref) await dataLoader.purgeStaleCitation(step.ref);
      return await dataLoader.fetchVerbatimVerses(step.ref, focalTranslation, { cache: "reload" });
    }
  }

  async function expandNextPlanBatch(maxSteps = 6, opts = {}) {
    const out = [];
    let stepsConsumed = 0;
    let reloadNextScripture = !!opts.reloadFirstScripture;

    while (planCursor < masterPlan.length && stepsConsumed < maxSteps) {
      const stepIdx = planCursor;
      const step = masterPlan[stepIdx];

      if (step.kind === "prose") {
        planCursor++;
        stepsConsumed++;
        out.push({
          id: step.id,
          kind: "prose",
          blockKey: step.blockKey,
          blockEl: step.blockEl,
          unitId: step.unitId,
          unitTitle: step.unitTitle,
          inReview: step.inReview,
          text: step.text,
          planIndex: stepIdx,
          pauseAfter: Boolean(step.pauseAfter),
          responseInputEl: step.responseInputEl || null,
        });
        if (step.pauseAfter) {
          pausedAtReviewStepIdx = planCursor;
          break;
        }
        continue;
      }

      if (step.kind === "scripture-ref") {
        if (step.ref && skippedCitationKeys.has(citationIdentity(step.ref))) {
          planCursor++;
          continue;
        }
        const useReload = reloadNextScripture;
        reloadNextScripture = false;
        try {
          const verses = await loadVerbatimWithSelfHeal(step, useReload);
          planCursor++;
          stepsConsumed++;

          if (!step.spokenInProse) {
            const introText = formatSpokenRefIntro(step.ref, { prevRef: step.prevRefInGroup });
            if (introText) {
              out.push({
                id: `${step.id}-intro`,
                kind: "scripture",
                isIntro: true,
                blockKey: step.blockKey,
                ref: step.ref,
                verseNum: verses[0].verseNum,
                vid: verses[0].vid,
                translation: verses[0].translation,
                groupId: step.groupId,
                linkEl: step.linkEl,
                blockEl: step.blockEl,
                unitId: step.unitId,
                unitTitle: step.unitTitle,
                inReview: step.inReview,
                text: introText,
                planIndex: stepIdx,
              });
            }
          }

          verses.forEach((v, vIdx) => {
            const isLastOfStep = vIdx === verses.length - 1;
            out.push({
              id: `${step.id}-v${v.verseNum}`,
              kind: "scripture",
              isIntro: false,
              blockKey: step.blockKey,
              ref: step.ref,
              verseNum: v.verseNum,
              vid: v.vid,
              translation: v.translation,
              groupId: step.groupId,
              linkEl: step.linkEl,
              blockEl: step.blockEl,
              unitId: step.unitId,
              unitTitle: step.unitTitle,
              inReview: step.inReview,
              text: v.text,
              planIndex: stepIdx,
              isFirstVerseInRef: vIdx === 0,
              pauseAfter: Boolean(isLastOfStep && step.pauseAfter),
              responseInputEl: isLastOfStep ? (step.responseInputEl || null) : null,
            });
          });

          if (step.pauseAfter) {
            pausedAtReviewStepIdx = planCursor;
            break;
          }
        } catch (err) {
          offlineNotice = formatRefCompact(step.ref);
          offlineNoticeTitle = `Missing ${formatRefDisplay(step.ref)}`;
          pausedForFetchErrorStepIdx = stepIdx;
          renderControls();
          if (out.length === 0) {
            setTimeout(() => {
              if (
                pausedForFetchErrorStepIdx === stepIdx &&
                (playbackStatus === "playing" || playbackStatus === "loading")
              ) {
                queue.pause();
              }
            }, 0);
          }
          break;
        }
      }
    }
    return out;
  }

  async function resumeAfterFetchError(stepIdx, { reload = false, skipCurrent = false } = {}) {
    if (stepIdx < 0 || stepIdx >= masterPlan.length) return;
    const step = masterPlan[stepIdx];
    clearOfflineNotice();
    renderControls();
    if (skipCurrent) {
      if (step?.ref) skippedCitationKeys.add(citationIdentity(step.ref));
      planCursor = stepIdx + 1;
    } else {
      if (step?.ref) {
        verbatimRetriedKeys.delete(`${citationIdentity(step.ref)}|${focalTranslation}`);
      }
      planCursor = stepIdx;
    }
    pausedForFetchErrorStepIdx = -1;
    const batch = await expandNextPlanBatch(6, { reloadFirstScripture: reload && !skipCurrent });
    renderControls();
    if (batch.length) {
      queue.playFrom(batch, 0);
      return;
    }
    if (!offlineNotice && playbackStatus !== "stopped") stopPlayback();
  }

  const queue = mts.createSpeechQueue({
    engine,
    getTier: () => selectedTierId || "device",
    getVoice: (tid) => getActiveVoiceId(tid),
    getDeviceVoice: () => deviceVoice || detectDeviceVoice(),
    getNextItems: async () => {
      if (pausedForFetchErrorStepIdx !== -1 || pausedAtReviewStepIdx !== -1) return null;
      const batch = await expandNextPlanBatch(6);
      return batch.length > 0 ? batch : null;
    },
    rate: 0.94,
    lookahead: 2,
    onStatusChange: (next) => {
      // If we intentionally paused at a review question when the batch ended, keep UI status 'paused'
      if (next === "stopped" && pausedAtReviewPrompt) {
        playbackStatus = "paused";
        renderControls();
        return;
      }
      playbackStatus = next;
      if (next === "paused") {
        pausedScrollY = window.scrollY;
        userMovedWhilePaused = false;
        wordHL.pause();
        if (currentItem?.kind === "scripture") {
          postToBibleFrame({ type: "dbr-fl-speech", paused: true });
        }
      } else if (next === "playing") {
        pausedAtReviewPrompt = false;
        wordHL.resume();
        if (currentItem?.kind === "scripture") {
          postToBibleFrame({ type: "dbr-fl-speech", resumed: true });
        }
      } else if (next === "stopped") {
        clearPageHighlights();
        postToBibleFrame({ type: "dbr-fl-speech", stopped: true, restoreFocal: true });
      }
      renderControls();
    },
    onItemStart: (itemObj) => {
      if (!itemObj) return;
      const prevUnit = lastActiveUnitId;
      const prevUnitTitle = lastActiveUnitTitle;
      currentItem = itemObj;
      ttsError = "";

      // Track unit listening coverage and verify full-unit completion on natural rollover
      if (itemObj.unitId) {
        if (prevUnit && prevUnit !== itemObj.unitId) {
          maybeAutoMarkUnitComplete(prevUnit, prevUnitTitle);
        }
        lastActiveUnitId = itemObj.unitId;
        lastActiveUnitTitle = itemObj.unitTitle || "";
        unitTracker.recordHeard(itemObj.unitId, itemObj.blockKey);
      }

      const durationSec = queue.metrics?.activePlayback?.durationSec || 0;

      if (itemObj.kind === "prose") {
        userClosedRunId = null;
        if (mode === "both") {
          closeReaderIfAutoOpened(false);
        }
        if (activeRefLinkEl) {
          activeRefLinkEl.classList.remove("fl-tts-ref-active");
          activeRefLinkEl = null;
        }
        const prevProseEl = activeProseEl;
        if (activeProseEl && activeProseEl !== itemObj.blockEl) {
          activeProseEl.classList.remove("fl-tts-speaking");
        }
        activeProseEl = itemObj.blockEl || null;
        if (activeProseEl) {
          activeProseEl.classList.add("fl-tts-speaking");
        }
        const matchedWord = wordHL.highlightChunk(activeProseEl, itemObj.text, durationSec);
        if (!matchedWord && activeProseEl && activeProseEl !== prevProseEl) {
          scrollBlockIntoComfortableView(activeProseEl);
        }
      } else if (itemObj.kind === "scripture") {
        wordHL.clear();
        if (activeProseEl && activeProseEl !== itemObj.blockEl) {
          activeProseEl.classList.remove("fl-tts-speaking");
        }
        activeProseEl = itemObj.blockEl || null;
        if (activeProseEl) {
          activeProseEl.classList.add("fl-tts-speaking");
        }
        if (activeRefLinkEl && activeRefLinkEl !== itemObj.linkEl) {
          activeRefLinkEl.classList.remove("fl-tts-ref-active");
        }
        activeRefLinkEl = itemObj.linkEl || null;
        if (activeRefLinkEl) {
          activeRefLinkEl.classList.add("fl-tts-ref-active");
          scrollBlockIntoComfortableView(activeRefLinkEl);
        }
        openAndSyncReader(
          itemObj.ref,
          itemObj.verseNum,
          itemObj.isIntro ? "" : itemObj.text,
          itemObj.isIntro ? 0 : durationSec,
          Boolean(itemObj.isContinuation),
          itemObj.translation || focalTranslation
        );
      }

      renderControls();
    },
    onDone: () => {
      // Zero-bleed pause at review question!
      if (pausedAtReviewStepIdx !== -1 && pausedAtReviewStepIdx < masterPlan.length) {
        pausedAtReviewPrompt = true;
        playbackStatus = "paused";
        pausedScrollY = window.scrollY;
        userMovedWhilePaused = false;
        wordHL.pause();
        if (currentItem?.responseInputEl) {
          scrollBlockIntoComfortableView(currentItem.responseInputEl);
        }
        renderControls();
        return;
      }

      // Check completion of final unit when book playback finishes naturally
      if (lastActiveUnitId) {
        maybeAutoMarkUnitComplete(lastActiveUnitId, lastActiveUnitTitle);
      }
      clearPageHighlights();
      if (mode === "both" && readerAutoOpenedByTts) {
        closeReaderIfAutoOpened(true);
      } else {
        postToBibleFrame({ type: "dbr-fl-speech", stopped: true, restoreFocal: true });
      }
      currentItem = null;
      lastActiveUnitId = "";
      lastActiveUnitTitle = "";
      userClosedRunId = null;
      renderControls();
    },
    onError: (err) => {
      ttsError = err?.message || String(err || "Audio playback failed.");
      clearPageHighlights();
      renderControls();
    },
  });

  async function startPlayback(startAnchorEl = null, voiceOverride = null) {
    ttsError = "";
    clearOfflineNotice();
    pausedForFetchErrorStepIdx = -1;
    pausedAtReviewStepIdx = -1;
    pausedAtReviewPrompt = false;
    userClosedRunId = null;
    userMovedWhilePaused = false;
    lastActiveUnitId = "";
    lastActiveUnitTitle = "";

    const anchor = resolveStartAnchor(startAnchorEl);
    masterPlan = buildListeningPlan(mode, document.querySelector(".fl-main"), anchor, { reviewMode });
    planCursor = 0;

    if (!masterPlan.length) {
      ttsError =
        mode === "scriptures"
          ? "No Bible citations were found from this position onward."
          : "No readable passages were found from this position onward.";
      renderControls();
      return;
    }

    if (mode === "both" || mode === "scriptures") {
      const firstRefStep = masterPlan.find((s) => s.kind === "scripture-ref");
      if (firstRefStep) prewarmBibleFrame(firstRefStep.ref);
    }

    queue.unlockAudio();

    const initialBatch = await expandNextPlanBatch(6);
    if (!initialBatch.length) {
      if (!offlineNotice) {
        ttsError = "Could not prepare audio items for playback.";
      }
      renderControls();
      return;
    }

    queue.playFrom(initialBatch, 0, voiceOverride);
  }

  function stopPlayback() {
    pausedForFetchErrorStepIdx = -1;
    pausedAtReviewStepIdx = -1;
    pausedAtReviewPrompt = false;
    clearOfflineNotice();
    userClosedRunId = null;
    userMovedWhilePaused = false;
    lastActiveUnitId = "";
    lastActiveUnitTitle = "";
    queue.stop();
    playbackStatus = "stopped";
    postToBibleFrame({ type: "dbr-fl-speech", stopped: true, restoreFocal: true });
    clearPageHighlights();
    currentItem = null;
    renderControls();
  }

  async function handleListenToggle() {
    queue.unlockAudio();
    if (playbackStatus === "playing" || playbackStatus === "loading") {
      queue.pause();
      return;
    }
    if (playbackStatus === "paused") {
      if (userMovedWhilePaused) {
        await startPlayback(null);
        return;
      }
      if (pausedAtReviewPrompt && pausedAtReviewStepIdx !== -1) {
        pausedAtReviewPrompt = false;
        planCursor = pausedAtReviewStepIdx;
        pausedAtReviewStepIdx = -1;
        const nextBatch = await expandNextPlanBatch(6);
        if (nextBatch.length) {
          queue.playFrom(nextBatch, 0);
        } else {
          stopPlayback();
        }
        return;
      }
      if (pausedForFetchErrorStepIdx !== -1) {
        await resumeAfterFetchError(pausedForFetchErrorStepIdx, { reload: true });
        return;
      }
      queue.resume();
      return;
    }
    if (!isActiveVoiceCached()) {
      isPickerOpen = true;
      await refreshCatalog(true);
      renderPicker();
      return;
    }
    await startPlayback(null);
  }

  async function handleDownloadAndPlay(tierId, voiceId, alreadyCached) {
    queue.unlockAudio();
    ttsError = "";
    if (!alreadyCached) {
      const tObj = tiers.find((t) => t.id === tierId);
      const vObj = (tObj?.voices || []).find((v) => v.id === voiceId);
      downloadState = {
        tierId,
        voiceId,
        pct: 0,
        phase: "downloading",
        label: vObj?.label || tObj?.label || "Voice",
      };
      renderControls();
      renderPicker();
      try {
        await engine.download(tierId, voiceId, (prog) => {
          if (!downloadState) return;
          const pct =
            typeof prog?.percent === "number"
              ? Math.round(prog.percent)
              : prog?.total > 0
                ? Math.min(100, Math.round((prog.loaded / prog.total) * 100))
                : downloadState.pct;
          downloadState = {
            ...downloadState,
            pct,
            phase: prog?.phase || "downloading",
          };
          renderControls();
          renderPicker();
        });
      } catch (err) {
        const msg = err?.message || String(err);
        if (!/cancel/i.test(msg)) {
          ttsError = msg;
        }
        downloadState = null;
        await refreshCatalog(false);
        renderControls();
        renderPicker();
        return;
      }
      downloadState = null;
      if (tierId && voiceId) sessionDownloadedVoices.add(`${tierId}::${voiceId}`);
    }

    selectedTierId = tierId;
    voiceByTier[tierId] = voiceId;
    mts.setSavedTierPref(tierId);
    if (tierId !== "device" && voiceId) mts.setSavedVoicePref(tierId, voiceId);
    await refreshCatalog(false);
    isPickerOpen = false;
    renderControls();
    renderPicker();

    const resumeAnchor = activeProseEl || null;
    await startPlayback(resumeAnchor, { tierId, voiceId });
  }

  function handleCancelDownload() {
    engine.cancelDownload();
    downloadState = null;
    renderControls();
    renderPicker();
  }

  async function handleRemoveVoice(tierId, voiceId) {
    if (playbackStatus !== "stopped") stopPlayback();
    if (tierId && voiceId) sessionDownloadedVoices.delete(`${tierId}::${voiceId}`);
    try {
      await engine.remove(tierId, voiceId);
    } catch (err) {
      ttsError = err?.message || String(err);
    }
    await refreshCatalog(false);
  }

  // --- Wrap Existing Row 2 Bookshelf Links for Single-Row Mobile Scroll (Zero Desktop Impact) ---
  if (!row2.querySelector(".fl-bookshelf-scroll")) {
    const shelfWrap = document.createElement("div");
    shelfWrap.className = "fl-bookshelf-scroll";
    while (row2.firstChild) {
      shelfWrap.appendChild(row2.firstChild);
    }
    row2.appendChild(shelfWrap);
    requestAnimationFrame(() => {
      const activeBook = shelfWrap.querySelector(".fl-active-book");
      if (activeBook && shelfWrap.scrollWidth > shelfWrap.clientWidth) {
        const targetLeft = Math.max(0, activeBook.offsetLeft - 56);
        shelfWrap.scrollLeft = targetLeft;
      }
    });
  }

  // --- Build Compact Header Controls DOM ---
  const controls = document.createElement("div");
  controls.id = "fl-tts-controls";
  controls.className = "fl-tts-controls no-print";
  controls.setAttribute("role", "region");
  controls.setAttribute("aria-label", "Audio Reader Controls");

  controls.innerHTML = `
    <button type="button" id="fl-tts-stop" class="fl-btn fl-tts-stop-btn" title="Stop Audio" aria-label="Stop Audio" hidden>✕</button>
    <button type="button" id="fl-tts-play" class="fl-btn fl-tts-play-btn" title="Listen to this book" aria-label="Listen">
      <span class="fl-tts-play-ico" aria-hidden="true">▶</span>
      <span id="fl-tts-play-lbl" class="fl-tts-play-lbl">Listen</span>
    </button>
    <button type="button" id="fl-tts-mode-btn" class="fl-btn fl-tts-mode-btn" aria-haspopup="menu" aria-expanded="false" title="Choose listening mode">
      <span id="fl-tts-mode-full" class="fl-lbl-full">Both</span><span id="fl-tts-mode-short" class="fl-lbl-short">Both</span><span class="fl-tts-caret" aria-hidden="true">▾</span>
    </button>
    <button type="button" id="fl-tts-voice-btn" class="fl-btn fl-tts-voice-btn" aria-haspopup="dialog" aria-expanded="false" aria-label="Audio voice, Bible translation, and review settings" title="Voice, Bible Translation &amp; Review Settings">
      <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>
      <span id="fl-tts-voice-badge" class="fl-tts-voice-badge fl-tts-hide-mobile">LSB</span>
    </button>
  `;
  row2.appendChild(controls);

  // Floating Mobile Immersive Pill (Pause + Stop + Show Header)
  const floatPill = document.createElement("div");
  floatPill.id = "fl-tts-float-pill";
  floatPill.className = "fl-tts-float-pill no-print";
  floatPill.setAttribute("role", "region");
  floatPill.setAttribute("aria-label", "Quick Audio Controls");
  floatPill.hidden = true;
  floatPill.innerHTML = `
    <button type="button" class="fl-tts-float-btn fl-tts-float-show" data-fl-tts-float="show" title="Show header and menu" aria-label="Show header and menu">☰</button>
    <button type="button" class="fl-tts-float-btn fl-tts-float-pause" data-fl-tts-float="pause" title="Pause audio" aria-label="Pause audio">❚❚</button>
    <button type="button" class="fl-tts-float-btn fl-tts-float-stop" data-fl-tts-float="stop" title="Stop audio" aria-label="Stop audio">✕</button>
  `;
  document.body.appendChild(floatPill);

  let mobileImmersiveTimer = null;
  let mobileImmersiveDelayMs = 3500;
  let isMobileImmersive = false;

  function isMobileViewport() {
    return window.matchMedia("(max-width: 1100px), (max-height: 500px)").matches;
  }

  function canEnterMobileImmersive() {
    return (
      isMobileViewport() &&
      (playbackStatus === "playing" || (isMobileImmersive && playbackStatus === "loading")) &&
      !isPickerOpen &&
      !isModeMenuOpen &&
      !downloadState &&
      !ttsError &&
      !offlineNotice &&
      !pausedAtReviewPrompt &&
      !document.body.classList.contains("toc-open")
    );
  }

  function exitMobileImmersive(reschedule = false) {
    if (mobileImmersiveTimer) {
      clearTimeout(mobileImmersiveTimer);
      mobileImmersiveTimer = null;
    }
    if (isMobileImmersive) {
      isMobileImmersive = false;
      document.body.classList.remove("fl-tts-mobile-immersive");
      floatPill.hidden = true;
    }
    if (reschedule) scheduleMobileImmersive();
  }

  function scheduleMobileImmersive() {
    if (!canEnterMobileImmersive()) {
      exitMobileImmersive(false);
      return;
    }
    if (isMobileImmersive || mobileImmersiveTimer) return;
    mobileImmersiveTimer = setTimeout(() => {
      mobileImmersiveTimer = null;
      if (!canEnterMobileImmersive()) return;
      isMobileImmersive = true;
      document.body.classList.add("fl-tts-mobile-immersive");
      floatPill.hidden = false;
    }, mobileImmersiveDelayMs);
  }

  floatPill.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-fl-tts-float]");
    if (!btn) return;
    const act = btn.getAttribute("data-fl-tts-float");
    if (act === "pause") {
      exitMobileImmersive(false);
      handleListenToggle();
    } else if (act === "stop") {
      exitMobileImmersive(false);
      stopPlayback();
    } else if (act === "show") {
      exitMobileImmersive(true);
    }
  });

  // Wider Mode Popover Menu (opens wider than the compact button!)
  const modeMenu = document.createElement("div");
  modeMenu.id = "fl-tts-mode-menu";
  modeMenu.className = "fl-tts-mode-menu no-print";
  modeMenu.setAttribute("role", "menu");
  modeMenu.setAttribute("aria-label", "Listening Mode");
  modeMenu.hidden = true;
  document.body.appendChild(modeMenu);

  // Live Status & Notice Bar (inside .fl-topbar below Row 2; hidden when idle & no notice)
  const topbar = document.querySelector(".fl-topbar");
  const statusBar = document.createElement("div");
  statusBar.id = "fl-tts-status-bar";
  statusBar.className = "fl-tts-status-bar no-print";
  statusBar.hidden = true;
  if (topbar) topbar.appendChild(statusBar);

  // Wider Voice, Translation & Reviews Picker Popover
  const picker = document.createElement("div");
  picker.id = "fl-tts-picker";
  picker.className = "fl-tts-picker no-print";
  picker.setAttribute("role", "dialog");
  picker.setAttribute("aria-label", "Audio Voice, Bible Translation, and Review Settings");
  picker.hidden = true;
  document.body.appendChild(picker);

  const playBtn = document.getElementById("fl-tts-play");
  const playLbl = document.getElementById("fl-tts-play-lbl");
  const playIco = controls.querySelector(".fl-tts-play-ico");
  const stopBtn = document.getElementById("fl-tts-stop");
  const modeBtn = document.getElementById("fl-tts-mode-btn");
  const modeFullLbl = document.getElementById("fl-tts-mode-full");
  const modeShortLbl = document.getElementById("fl-tts-mode-short");
  const voiceBtn = document.getElementById("fl-tts-voice-btn");
  const voiceBadge = document.getElementById("fl-tts-voice-badge");

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function positionPopover(popEl, anchorBtn, preferredWidth) {
    if (!popEl || popEl.hidden || !anchorBtn) return;
    const btnRect = anchorBtn.getBoundingClientRect();
    const popW = Math.min(preferredWidth, window.innerWidth - 16);
    popEl.style.width = `${popW}px`;
    const top = Math.min(btnRect.bottom + 6, window.innerHeight - 120);
    const left = Math.max(8, Math.min(btnRect.right - popW, window.innerWidth - popW - 8));
    popEl.style.top = `${Math.round(top)}px`;
    popEl.style.left = `${Math.round(left)}px`;
  }

  function renderModeMenu() {
    modeMenu.hidden = !isModeMenuOpen;
    modeBtn.setAttribute("aria-expanded", isModeMenuOpen ? "true" : "false");
    if (isModeMenuOpen) exitMobileImmersive(false);
    else scheduleMobileImmersive();
    if (!isModeMenuOpen) return;

    modeMenu.innerHTML = VALID_MODES.map((mKey) => {
      const meta = MODE_META[mKey];
      const active = mode === mKey;
      return `
        <button type="button" role="menuitemradio" aria-checked="${active ? "true" : "false"}" class="fl-tts-mode-opt ${active ? "is-active" : ""}" data-fl-tts-mode="${mKey}">
          <span class="fl-tts-mode-opt-title">${active ? "✓ " : ""}${escapeHtml(meta.label)}</span>
          <span class="fl-tts-mode-opt-desc">${escapeHtml(meta.desc)}</span>
        </button>
      `;
    }).join("");
    positionPopover(modeMenu, modeBtn, 236);
  }

  function renderControls() {
    const active = playbackStatus !== "stopped";
    stopBtn.hidden = !active;
    playBtn.classList.toggle("is-playing", playbackStatus === "playing" || playbackStatus === "loading");
    playBtn.classList.toggle("is-paused", playbackStatus === "paused");

    // On mobile, hide Pause/Resume/Listen word labels so only crisp icons show (except % during active download)
    playLbl.classList.toggle("fl-tts-hide-mobile", !downloadState);

    if (downloadState) {
      playIco.textContent = "↓";
      playLbl.textContent = `${downloadState.pct}%`;
      playBtn.setAttribute("aria-label", `Downloading ${downloadState.pct}%`);
    } else if (playbackStatus === "loading") {
      playIco.textContent = "…";
      playLbl.textContent = "Load…";
      playBtn.setAttribute("aria-label", "Loading audio");
    } else if (playbackStatus === "playing") {
      playIco.textContent = "❚❚";
      playLbl.textContent = "Pause";
      playBtn.setAttribute("aria-label", "Pause audio");
    } else if (playbackStatus === "paused") {
      playIco.textContent = "▶";
      playLbl.textContent = "Resume";
      playBtn.setAttribute("aria-label", "Resume audio");
    } else {
      playIco.textContent = "▶";
      playLbl.textContent = "Listen";
      playBtn.setAttribute("aria-label", "Listen");
    }

    const mMeta = MODE_META[mode] || MODE_META.both;
    if (modeFullLbl) modeFullLbl.textContent = mMeta.label;
    if (modeShortLbl) modeShortLbl.textContent = mMeta.shortLabel;

    const tObj = getActiveTierObj();
    const trLabel = TRANSLATION_LABELS[focalTranslation] || "LSB";
    if (voiceBadge) {
      voiceBadge.textContent = mode === "book" ? (tObj?.isNeural ? "AI" : "Voice") : trLabel;
    }
    voiceBtn.setAttribute("aria-expanded", isPickerOpen ? "true" : "false");
    modeBtn.setAttribute("aria-expanded", isModeMenuOpen ? "true" : "false");

    // Status bar
    const hasNotice = Boolean(ttsError || offlineNotice || downloadState || completionToast);
    const showStatus = active || hasNotice;
    statusBar.hidden = !showStatus;
    if (!showStatus) {
      statusBar.innerHTML = "";
      scheduleMobileImmersive();
      return;
    }

    const parts = [];
    if (downloadState) {
      parts.push(`
        <div class="fl-tts-dl-strip">
          <span class="fl-tts-dl-text" title="Downloading ${escapeHtml(downloadState.label)}">${escapeHtml(downloadState.label)}… ${downloadState.pct}%</span>
          <div class="fl-tts-dl-track"><div class="fl-tts-dl-fill" style="width:${downloadState.pct}%"></div></div>
          <button type="button" class="fl-tts-cancel-btn" data-fl-tts-act="cancel-dl">✕ Cancel ${downloadState.pct}%</button>
        </div>
      `);
    }

    if (active && currentItem && !offlineNotice) {
      const isScripture = currentItem.kind === "scripture";
      const spokenTr = TRANSLATION_LABELS[String(currentItem.translation || focalTranslation).toLowerCase()] || trLabel;
      const pillCls = isScripture ? "fl-tts-kind-scripture" : "fl-tts-kind-book";
      const kindLabel = isScripture ? `📜 Bible (${spokenTr})` : "📖 Book";
      let detail = isScripture
        ? formatRefDisplay(currentItem.ref, currentItem.verseNum)
        : (currentItem.unitTitle || "Reading Book");
      if (pausedAtReviewPrompt) {
        detail = "Paused at review question — tap Resume when ready";
      } else if (playbackStatus === "paused") {
        detail += " (Paused)";
      }
      const showReopen =
        isScripture &&
        ((mode === "scriptures" && userClosedRunId === "scriptures-all") ||
          (mode === "both" && userClosedRunId === currentItem.groupId));
      parts.push(`
        <div class="fl-tts-now-row">
          <span class="fl-tts-kind-pill ${pillCls}">${escapeHtml(kindLabel)}</span>
          <span class="fl-tts-now-detail">${escapeHtml(detail)}</span>
          ${showReopen ? `<button type="button" class="fl-tts-mini-btn" data-fl-tts-act="reopen-reader">Show Scripture Reader</button>` : ""}
        </div>
      `);
    }

    if (completionToast) {
      parts.push(`<div class="fl-tts-done-toast" role="status">${escapeHtml(completionToast)}</div>`);
    }

    if (offlineNotice) {
      parts.push(`
        <div class="fl-tts-err-banner" role="alert">
          <span class="fl-tts-err-msg" title="${escapeHtml(offlineNoticeTitle || offlineNotice)}">⚠ ${escapeHtml(offlineNotice)}</span>
          <div class="fl-tts-err-actions">
            <button type="button" class="fl-tts-mini-btn" data-fl-tts-act="retry-fetch">Retry</button>
            <button type="button" class="fl-tts-mini-btn" data-fl-tts-act="skip-fetch">Skip</button>
            <button type="button" class="fl-tts-mini-btn" data-fl-tts-act="dismiss-notice" aria-label="Dismiss">×</button>
          </div>
        </div>
      `);
    }

    if (ttsError) {
      parts.push(`
        <div class="fl-tts-err-banner" role="alert">
          <span class="fl-tts-err-msg">⚠ ${escapeHtml(ttsError)}</span>
          <button type="button" class="fl-tts-mini-btn" data-fl-tts-act="dismiss-error" aria-label="Dismiss">×</button>
        </div>
      `);
    }

    statusBar.innerHTML = parts.join("");
    scheduleMobileImmersive();
  }

  function renderPicker() {
    picker.hidden = !isPickerOpen;
    voiceBtn.setAttribute("aria-expanded", isPickerOpen ? "true" : "false");
    if (isPickerOpen) exitMobileImmersive(false);
    else scheduleMobileImmersive();
    if (!isPickerOpen) return;

    const trButtons = Object.entries(TRANSLATION_LABELS)
      .map(([k, lbl]) => {
        const sel = focalTranslation === k ? "is-active" : "";
        return `<button type="button" class="fl-tts-tr-chip ${sel}" data-fl-tts-tr="${k}">${lbl}</button>`;
      })
      .join("");

    const cmpButtons = Object.entries(TRANSLATION_LABELS)
      .filter(([k]) => k !== focalTranslation)
      .map(([k, lbl]) => {
        const sel = compareTranslation === k ? "is-active" : "";
        return `<button type="button" class="fl-tts-tr-chip ${sel}" data-fl-tts-cmp="${k}">${lbl}</button>`;
      })
      .join("");

    const reviewOpts = VALID_REVIEW_MODES.map((rm) => {
      const sel = reviewMode === rm ? "selected" : "";
      return `<option value="${rm}" ${sel}>${escapeHtml(REVIEW_MODE_LABELS[rm])}</option>`;
    }).join("");

    const tierHtml = tiers
      .map((tier) => {
        const activeVoiceId = getActiveVoiceId(tier.id);
        const voices = tier.voices || [];
        const voiceRows = voices
          .map((v) => {
            const isSelected = selectedTierId === tier.id && activeVoiceId === v.id;
            const isDownloadingThis =
              downloadState && downloadState.tierId === tier.id && downloadState.voiceId === v.id;
            const ready = !tier.isNeural || v.cached || sessionDownloadedVoices.has(`${tier.id}::${v.id}`);

            let actionHtml = "";
            if (isDownloadingThis) {
              actionHtml = `<button type="button" class="fl-tts-cancel-btn" data-fl-tts-act="cancel-dl">✕ Cancel ${downloadState.pct}%</button>`;
            } else if (ready) {
              actionHtml = `
                <button type="button" class="fl-btn ${isSelected ? "fl-btn-primary" : "fl-btn-light"} fl-tts-v-act" data-fl-tts-pick-tier="${escapeHtml(tier.id)}" data-fl-tts-pick-voice="${escapeHtml(v.id)}" data-fl-tts-cached="1">${isSelected ? "✓ Active" : "Use"}</button>
                ${tier.isNeural && v.cached ? `<button type="button" class="fl-tts-v-del" data-fl-tts-del-tier="${escapeHtml(tier.id)}" data-fl-tts-del-voice="${escapeHtml(v.id)}" title="Remove downloaded voice">🗑</button>` : ""}
              `;
            } else {
              actionHtml = `<button type="button" class="fl-btn fl-btn-support fl-tts-v-act" data-fl-tts-pick-tier="${escapeHtml(tier.id)}" data-fl-tts-pick-voice="${escapeHtml(v.id)}" data-fl-tts-cached="0">Download ${escapeHtml(v.sizeLabel || "")}</button>`;
            }

            const statusMeta = v.cached
              ? "Ready offline"
              : ready && tier.isNeural
                ? "Ready (this tab)"
                : `${escapeHtml(v.sizeLabel || "")} one-time download`;

            return `
              <div class="fl-tts-voice-row ${isSelected ? "is-selected" : ""}">
                <div class="fl-tts-voice-info">
                  <div class="fl-tts-voice-name">${escapeHtml(v.label)}</div>
                  <div class="fl-tts-voice-meta">${statusMeta}</div>
                </div>
                <div class="fl-tts-voice-actions">${actionHtml}</div>
              </div>
            `;
          })
          .join("");

        return `
          <div class="fl-tts-tier-group">
            <div class="fl-tts-tier-head">
              <strong>${escapeHtml(tier.label)}</strong>
              <span class="fl-tts-tier-hw">${escapeHtml(tier.hardwareLabel || "")}</span>
            </div>
            <div class="fl-tts-tier-sub">${escapeHtml(tier.subtitle || "")}</div>
            ${voiceRows}
          </div>
        `;
      })
      .join("");

    const dlProgressHtml = downloadState
      ? `
        <div class="fl-tts-dl-box">
          <div class="fl-tts-dl-box-top">
            <span>Downloading ${escapeHtml(downloadState.label)}… ${downloadState.pct}%</span>
            <button type="button" class="fl-tts-cancel-btn" data-fl-tts-act="cancel-dl">✕ Cancel ${downloadState.pct}%</button>
          </div>
          <div class="fl-tts-dl-track"><div class="fl-tts-dl-fill" style="width:${downloadState.pct}%"></div></div>
        </div>
      `
      : "";

    const errHtml = ttsError
      ? `<div class="fl-tts-err-banner" role="alert"><span class="fl-tts-err-msg">⚠ ${escapeHtml(ttsError)}</span></div>`
      : "";

    const cacheHint =
      typeof window !== "undefined" && !window.isSecureContext
        ? " Local HTTP preview: browser disables offline voice cache across refreshes (persists automatically on HTTPS / localhost)."
        : "";

    picker.innerHTML = `
      <div class="fl-tts-picker-head">
        <span>🔊 Audio Settings</span>
        <button type="button" class="fl-tts-picker-close" data-fl-tts-act="close-picker" aria-label="Close">✕</button>
      </div>
      <div class="fl-tts-picker-body">
        <div class="fl-tts-tr-section">
          <div class="fl-tts-tr-label">Bible Translation (Spoken &amp; Focal):</div>
          <div class="fl-tts-tr-row">${trButtons}</div>
          <div class="fl-tts-tr-label" style="margin-top:8px;">Compare Translation (Slot 2):</div>
          <div class="fl-tts-tr-row">${cmpButtons}</div>
        </div>
        <div class="fl-tts-review-section">
          <label class="fl-tts-review-label" for="fl-tts-review-select">Reviews:</label>
          <select id="fl-tts-review-select" class="fl-tts-review-select">${reviewOpts}</select>
        </div>
        ${dlProgressHtml}
        ${errHtml}
        <div class="fl-tts-tiers">
          ${tierHtml || '<p class="fl-tts-empty">Loading self-hosted voices…</p>'}
        </div>
        <p class="fl-tts-picker-foot">100% self-hosted on mt-sin.ai · Voices are shared offline with 365DBR (never downloaded twice).${cacheHint}</p>
      </div>
    `;
    positionPopover(picker, voiceBtn, 360);
  }

  // --- Wire Events ---
  playBtn.addEventListener("click", () => {
    handleListenToggle();
  });

  stopBtn.addEventListener("click", () => {
    stopPlayback();
  });

  modeBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    isModeMenuOpen = !isModeMenuOpen;
    if (isModeMenuOpen) {
      isPickerOpen = false;
      renderPicker();
    }
    renderModeMenu();
  });

  modeMenu.addEventListener("click", async (e) => {
    e.stopPropagation();
    const opt = e.target.closest("[data-fl-tts-mode]");
    if (!opt) return;
    const nextMode = opt.getAttribute("data-fl-tts-mode");
    isModeMenuOpen = false;
    renderModeMenu();
    if (!VALID_MODES.includes(nextMode) || nextMode === mode) return;
    mode = nextMode;
    setSavedMode(mode);
    renderControls();
    if (playbackStatus === "playing" || playbackStatus === "loading") {
      const anchor = activeProseEl || null;
      if (mode === "book") closeReaderIfAutoOpened(true);
      await startPlayback(anchor);
    }
  });

  voiceBtn.addEventListener("click", async (e) => {
    e.stopPropagation();
    isPickerOpen = !isPickerOpen;
    if (isPickerOpen) {
      isModeMenuOpen = false;
      renderModeMenu();
      renderPicker();
      await refreshCatalog(true);
    } else {
      renderPicker();
    }
  });

  picker.addEventListener("change", async (e) => {
    e.stopPropagation();
    const sel = e.target.closest("#fl-tts-review-select");
    if (!sel) return;
    const nextRm = sel.value;
    if (!VALID_REVIEW_MODES.includes(nextRm) || nextRm === reviewMode) return;
    reviewMode = nextRm;
    setSavedReviewMode(reviewMode);
    if (playbackStatus === "playing" || playbackStatus === "loading") {
      const anchor = activeProseEl || null;
      await startPlayback(anchor);
    }
  });

  picker.addEventListener("click", async (e) => {
    e.stopPropagation();
    const closeEl = e.target.closest('[data-fl-tts-act="close-picker"]');
    if (closeEl) {
      isPickerOpen = false;
      renderPicker();
      return;
    }
    const cancelEl = e.target.closest('[data-fl-tts-act="cancel-dl"]');
    if (cancelEl) {
      handleCancelDownload();
      return;
    }
    const trBtn = e.target.closest("[data-fl-tts-tr]");
    if (trBtn) {
      const nextTr = trBtn.getAttribute("data-fl-tts-tr");
      if (nextTr && TRANSLATION_LABELS[nextTr]) {
        focalTranslation = nextTr;
        saveFlTranslation(nextTr);
        if (compareTranslation === nextTr) {
          compareTranslation = getSavedCompareTranslation(nextTr);
          saveCompareTranslation(compareTranslation);
        }
        postToBibleFrame({ type: "dbr-set-focal", focal: nextTr, temporary: true });
        renderControls();
        renderPicker();
      }
      return;
    }
    const cmpBtn = e.target.closest("[data-fl-tts-cmp]");
    if (cmpBtn) {
      const nextCmp = cmpBtn.getAttribute("data-fl-tts-cmp");
      if (nextCmp && TRANSLATION_LABELS[nextCmp] && nextCmp !== focalTranslation) {
        compareTranslation = nextCmp;
        saveCompareTranslation(nextCmp);
        postToBibleFrame({ type: "dbr-set-compare", compare: nextCmp });
        renderPicker();
      }
      return;
    }
    const delBtn = e.target.closest("[data-fl-tts-del-tier]");
    if (delBtn) {
      await handleRemoveVoice(
        delBtn.getAttribute("data-fl-tts-del-tier"),
        delBtn.getAttribute("data-fl-tts-del-voice")
      );
      return;
    }
    const pickBtn = e.target.closest("[data-fl-tts-pick-tier]");
    if (pickBtn) {
      const tId = pickBtn.getAttribute("data-fl-tts-pick-tier");
      const vId = pickBtn.getAttribute("data-fl-tts-pick-voice");
      const cached = pickBtn.getAttribute("data-fl-tts-cached") === "1";
      await handleDownloadAndPlay(tId, vId, cached);
    }
  });

  statusBar.addEventListener("click", async (e) => {
    const actEl = e.target.closest("[data-fl-tts-act]");
    if (!actEl) return;
    const act = actEl.getAttribute("data-fl-tts-act");
    if (act === "cancel-dl") {
      handleCancelDownload();
    } else if (act === "dismiss-error") {
      ttsError = "";
      renderControls();
    } else if (act === "dismiss-notice") {
      if (pausedForFetchErrorStepIdx !== -1) {
        await resumeAfterFetchError(pausedForFetchErrorStepIdx, { skipCurrent: true });
      } else {
        clearOfflineNotice();
        renderControls();
      }
    } else if (act === "reopen-reader" && currentItem?.kind === "scripture") {
      userClosedRunId = null;
      openAndSyncReader(currentItem.ref, currentItem.verseNum, "", 0, false, currentItem.translation || focalTranslation);
      renderControls();
    } else if (act === "retry-fetch" && pausedForFetchErrorStepIdx !== -1) {
      await resumeAfterFetchError(pausedForFetchErrorStepIdx, { reload: true });
    } else if (act === "skip-fetch" && pausedForFetchErrorStepIdx !== -1) {
      await resumeAfterFetchError(pausedForFetchErrorStepIdx, { skipCurrent: true });
    }
  });

  document.addEventListener("click", (e) => {
    const path = typeof e.composedPath === "function" ? e.composedPath() : [];
    if (isPickerOpen && !path.includes(picker) && !path.includes(voiceBtn) && !e.target.closest?.("#fl-tts-picker") && !e.target.closest?.("#fl-tts-voice-btn")) {
      isPickerOpen = false;
      renderPicker();
    }
    if (isModeMenuOpen && !path.includes(modeMenu) && !path.includes(modeBtn) && !e.target.closest?.("#fl-tts-mode-menu") && !e.target.closest?.("#fl-tts-mode-btn")) {
      isModeMenuOpen = false;
      renderModeMenu();
    }
  });

  window.addEventListener("resize", () => {
    positionPopover(picker, voiceBtn, 360);
    positionPopover(modeMenu, modeBtn, 236);
    if (!isMobileViewport() && isMobileImmersive) {
      exitMobileImmersive(false);
    } else {
      scheduleMobileImmersive();
    }
  });

  // Watch mobile TOC open/close so immersive mode yields while TOC is open
  if (typeof MutationObserver !== "undefined") {
    let prevTocOpen = document.body.classList.contains("toc-open");
    new MutationObserver(() => {
      const nowTocOpen = document.body.classList.contains("toc-open");
      if (nowTocOpen === prevTocOpen) return;
      prevTocOpen = nowTocOpen;
      if (nowTocOpen) {
        exitMobileImmersive(false);
      } else {
        scheduleMobileImmersive();
      }
    }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
  }

  document.addEventListener("fl:tts-start-from", async (ev) => {
    const el = ev.detail && ev.detail.el;
    lastAnchorEl = el || null;
    lastAnchorTime = Date.now();
    userMovedWhilePaused = false;
    queue.unlockAudio();
    if (!isActiveVoiceCached()) {
      isPickerOpen = true;
      await refreshCatalog(true);
      renderPicker();
      return;
    }
    await startPlayback(el || null);
  });

  window.addEventListener("storage", (e) => {
    if (e.key === FL_TTS_TRANSLATION_KEY || e.key === DBR_STATE_KEY) {
      focalTranslation = getSavedFocalTranslation();
      compareTranslation = getSavedCompareTranslation(focalTranslation);
      renderControls();
      if (isPickerOpen) renderPicker();
    } else if (e.key === mts.TTS_PREF_TIER_KEY || (e.key && e.key.startsWith(mts.TTS_PREF_VOICE_PREFIX))) {
      selectedTierId = mts.getSavedTierPref() || selectedTierId;
      refreshCatalog(false);
    }
  });

  if (typeof window !== "undefined" && window.speechSynthesis) {
    window.speechSynthesis.addEventListener?.("voiceschanged", () => {
      refreshCatalog(false);
    });
  }

  window.addEventListener("beforeunload", () => {
    queue.dispose();
    engine.dispose();
  });

  injectSectionPlayButtons();
  initAnchorTracking();
  await refreshCatalog(false);

  window.FLTTS = {
    buildListeningPlan,
    parseScriptureHref,
    formatRefDisplay,
    formatRefCompact,
    formatSpokenRefIntro,
    extractAstText,
    stripVisualUiPhrasesForAudio,
    normalizeProseForSpeech,
    startFrom: (el) => startPlayback(el),
    stop: stopPlayback,
    getMode: () => mode,
    setMode: (m) => {
      if (VALID_MODES.includes(m)) {
        mode = m;
        setSavedMode(m);
        renderControls();
      }
    },
    getReviewMode: () => reviewMode,
    setReviewMode: (rm) => {
      if (VALID_REVIEW_MODES.includes(rm)) {
        reviewMode = rm;
        setSavedReviewMode(rm);
        if (isPickerOpen) renderPicker();
      }
    },
    getStatus: () => playbackStatus,
    getFocalTranslation: () => focalTranslation,
    isUnitFullyHeard: (uid) => unitTracker.isUnitFullyHeard(uid, mode, reviewMode),
    isMobileImmersive: () => isMobileImmersive,
    setMobileImmersiveDelayMs: (ms) => {
      const n = Number(ms);
      if (Number.isFinite(n) && n >= 0) {
        mobileImmersiveDelayMs = n;
        if (mobileImmersiveTimer) {
          clearTimeout(mobileImmersiveTimer);
          mobileImmersiveTimer = null;
          scheduleMobileImmersive();
        }
      }
    },
  };
}

if (typeof document !== "undefined") {
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { initFlTts(); });
  } else {
    initFlTts();
  }
}
