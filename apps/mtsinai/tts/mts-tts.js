/**
 * Mt. Sinai Shared Self-Hosted Text-to-Speech Client & Gapless Speech Queue
 * (apps/mtsinai/tts/mts-tts.js -> /tts/mts-tts.js on mt-sin.ai)
 *
 * Shared across:
 *   - 365DBR (Daily Reading, Browse Bible, and ?mode=kids embed)
 *   - Foundations Library (Book + Verbatim Cited Scripture Reader)
 *   - Local Voice Audition Harness (/tts/audition.html)
 *
 * Zero external runtime CDNs, zero API tokens, zero third-party wrapper libraries.
 */

export const TTS_PREF_TIER_KEY = 'mts.tts.tier';
export const TTS_PREF_VOICE_PREFIX = 'mts.tts.voice.';

const LOW_QUALITY_VOICE_RE = /espeak|festival|flite|mbrola|speechd/i;

// Shared pronunciation fixes needed by BOTH OS voices and neural eSpeak-NG voices
const CORE_SPEECH_LEXICON = [
  [/\bYHWH\b/g, 'Yahweh'],
  [/\bJob\b/g, 'Jobe'],
  [/\barchangels\b/gi, 'ark-angels'],
  [/\barchangel\b/gi, 'ark-angel'],
  [/\bshewbread\b/gi, 'showbread'],
  [/\bshewed\b/gi, 'showed'],
  [/\bshewing\b/gi, 'showing'],
  [/\bshew\b/gi, 'show'],
  [/\bdivers\b/gi, 'diverse'],
  [/\bdraughts\b/gi, 'drafts'],
  [/\bdraught\b/gi, 'draft'],
  [/\bbdellium\b/gi, 'dellium'],
  [/\bNebuchadnezzar\b/gi, 'Nebukadnezzar'],
  [/\bMelchizedek\b/gi, 'Melkizedek'],
  [/\bZechariah\b/gi, 'Zekariah'],
  [/\bIssachar\b/gi, 'Issakar'],
  [/\bShadrach\b/gi, 'Shadrak'],
  [/\bMeshach\b/gi, 'Meeshak'],
  [/\bAbednego\b/gi, 'Abednehgo'],
  [/\bSennacherib\b/gi, 'Sennakerib'],
  [/\bAchan\b/g, 'Akan'],
  [/\bJochebed\b/gi, 'Jockebed'],
  [/\bElimelech\b/gi, 'Elimelek'],
  [/\bAhimelech\b/gi, 'Ahimelek'],
  [/\bAbimelech\b/gi, 'Abimelek'],
  [/\bdrachmas\b/gi, 'drakmas'],
  [/\bdrachma\b/gi, 'drakma'],
  [/\bchalcedony\b/gi, 'kalsedony'],
  [/\bSelah\b/gi, 'Seelah'],
  [/\bSheol\b/gi, 'Sheeole'],
  [/\bEphod\b/gi, 'Eefod'],
];

// Additional English homograph respellings needed ONLY by quirky OS SpeechSynthesis engines
const DEVICE_ONLY_SPEECH_LEXICON = [
  [/\bsakes\b/gi, 'sayks'],
  [/\bsake\b/gi, 'sayk'],
  [/\bpate\b/gi, 'payt'],
  [/\bGethsemane\b/gi, 'Geth-sem-uh-nee'],
  [/\bLeah\b/g, 'Lee-uh'],
  [/\bBoaz\b/g, 'Bow-az'],
  [/\bEli\b/g, 'Ee-lie'],
  [/\bEsau\b/gi, 'Ee-saw'],
  [/\bHosea\b/gi, 'Hoh-zay-uh'],
  [/\bAmos\b/gi, 'Ay-mus'],
  [/\bAhaz\b/gi, 'Ay-haz'],
  [/\bAchzib\b/gi, 'Ak-zib'],
  [/\bprophesying\b/gi, 'prof-eh-sighing'],
  [/\bprophesied\b/gi, 'prof-eh-sighed'],
  [/\bprophesies\b/gi, 'prof-eh-sighs'],
  [/\bprophesy\b/gi, 'prof-eh-sigh'],
  [/\bSodomites\b/gi, 'Sod-uh-mites'],
  [/\bSodomite\b/gi, 'Sod-uh-mite'],
  [/\bSodom\b/gi, 'Sod-um'],
  [/\bPhilemon\b/gi, 'Fih-lee-mun'],
  [/\bColossians\b/gi, 'Kuh-losh-unz'],
  [/\bColossian\b/gi, 'Kuh-losh-un'],
  [/\bBalaam\b/gi, 'Bay-lum'],
  [/\bJapheth\b/gi, 'Jay-feth'],
  [/\bCanaanites\b/gi, 'Kay-nuh-nites'],
  [/\bCanaanite\b/gi, 'Kay-nuh-nite'],
  [/\bCanaan\b/gi, 'Kay-nun'],
  [/\bPhilistines\b/gi, 'Fil-ih-steens'],
  [/\bPhilistine\b/gi, 'Fil-ih-steen'],
  [/\bGilgal\b/gi, 'Gil-gal'],
  [/\bGibeonites\b/gi, 'Gib-ee-uh-nites'],
  [/\bGibeonite\b/gi, 'Gib-ee-uh-nite'],
  [/\bGibeon\b/gi, 'Gib-ee-un'],
  [/\bNehemiah\b/gi, 'Nee-uh-my-uh'],
  [/\bObadiah\b/gi, 'Oh-buh-die-uh'],
  [/\bLevites\b/gi, 'Lee-vites'],
  [/\bLevite\b/gi, 'Lee-vite'],
  [/\bLevi\b/g, 'Lee-vigh'],
  [/\bAdonijah\b/gi, 'Ad-oh-nigh-juh'],
  [/\bHaman\b/gi, 'Hay-mun'],
  [/\bEcclesiastes\b/gi, 'Ih-klee-zee-as-teez'],
  [/\bNahum\b/gi, 'Nay-hum'],
  [/\bZephaniah\b/gi, 'Zef-uh-nigh-uh'],
  [/\brefiners\b/gi, 'ree-fine-ers'],
  [/\brefiner\b/gi, 'ree-fine-er'],
];

const ONES_WORDS = [
  '', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
  'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen',
  'seventeen', 'eighteen', 'nineteen',
];
const TENS_WORDS = ['', '', 'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'];
const SCALE_WORDS = ['', 'thousand', 'million', 'billion', 'trillion'];

function underThousandToWords(n) {
  const parts = [];
  const hundreds = Math.floor(n / 100);
  const rem = n % 100;
  if (hundreds > 0) parts.push(`${ONES_WORDS[hundreds]} hundred`);
  if (rem >= 20) {
    const tens = Math.floor(rem / 10);
    const ones = rem % 10;
    parts.push(ones > 0 ? `${TENS_WORDS[tens]}-${ONES_WORDS[ones]}` : TENS_WORDS[tens]);
  } else if (rem > 0) {
    parts.push(ONES_WORDS[rem]);
  }
  return parts.join(' ');
}

function expandCommaSeparatedNumber(match) {
  const digits = match.replace(/,/g, '');
  if (!/^\d+$/.test(digits)) return match;
  if (digits.length > SCALE_WORDS.length * 3) return digits;
  const n = Number(digits);
  if (!Number.isSafeInteger(n)) return digits;
  if (n === 0) return 'zero';
  const groups = [];
  let rem = n;
  let scaleIdx = 0;
  while (rem > 0) {
    const chunk = rem % 1000;
    if (chunk > 0) {
      const words = underThousandToWords(chunk);
      groups.unshift(scaleIdx > 0 ? `${words} ${SCALE_WORDS[scaleIdx]}` : words);
    }
    rem = Math.floor(rem / 1000);
    scaleIdx++;
  }
  return groups.join(' ');
}

// Optional neural-only overrides (populated if audition surfaces any specific neural quirk)
export const NEURAL_LEXICON_OVERRIDES = [];

/**
 * Resolves the root-relative base path to /tts/ across local dev (`cd apps && python -m http.server 8080`
 * -> `/mtsinai/tts/`) and production (`mt-sin.ai/tts/` -> `/tts/`).
 */
export function resolveTtsBaseUrl() {
  if (typeof window === 'undefined') return '/tts/';
  const { hostname, pathname } = window.location;
  if (pathname.startsWith('/mtsinai/')) return '/mtsinai/tts/';
  if (
    hostname === 'localhost' ||
    hostname === '127.0.0.1' ||
    hostname === '0.0.0.0' ||
    hostname === '::1' ||
    hostname === '[::1]' ||
    /^192\.168\.|^10\.|^172\.(1[6-9]|2\d|3[01])\./.test(hostname)
  ) {
    return '/mtsinai/tts/';
  }
  return '/tts/';
}

/**
 * Rejects robotic formant voices (Linux eSpeak-NG / speechd / Festival / Flite) and non-English
 * voices so Tier 1 (Device Voice) is hidden completely unless a genuine natural OS/browser voice exists.
 */
export function selectUsableEnglishVoice(voices) {
  if (!Array.isArray(voices) || voices.length === 0) return null;

  const usableEnglish = voices.filter((v) => {
    const lang = String(v?.lang || '').toLowerCase();
    const id = `${v?.name || ''} ${v?.voiceURI || ''}`;
    if (!lang.startsWith('en')) return false;
    if (LOW_QUALITY_VOICE_RE.test(id)) return false;
    return true;
  });

  if (usableEnglish.length === 0) return null;

  return (
    usableEnglish.find((v) => /natural|neural/i.test(v.name) && /^en[-_]us/i.test(v.lang)) ||
    usableEnglish.find((v) => /google/i.test(v.name) && /^en[-_]us/i.test(v.lang)) ||
    usableEnglish.find((v) => /natural|neural|google|samantha|daniel|ava|allison/i.test(v.name)) ||
    usableEnglish.find((v) => /^en[-_]us/i.test(v.lang)) ||
    usableEnglish.find((v) => v.default) ||
    usableEnglish[0]
  );
}

/**
 * Normalizes Scripture & Christian study text for TTS without breaking contractions
 * or LSV/archaic orthography.
 */
export function sanitizeForSpeech(text, { neural = false } = {}) {
  if (!text) return '';

  let s = String(text)
    .replace(/ö/g, 'o')
    .replace(/Ö/g, 'O')
    .replace(/æ/g, 'ae')
    .replace(/Æ/g, 'Ae')
    .replace(/Ē/g, 'E')
    .replace(/ē/g, 'e')
    .replace(/([,;:])?\s*\|\|\s*/g, ', ')
    .replace(/[\[\]¶*\u2217]/g, '')
    .replace(/\b\d{1,3}(?:,\d{3})+\b/g, expandCommaSeparatedNumber)
    .replace(/([A-Za-z])[\u2018\u2019']([A-Za-z])/g, "$1'$2")
    .replace(/([A-Za-z])[\u2018\u2019'](?=\s|$|[.,;:!?—–-])/g, '$1')
    .replace(/[\u201C\u201D\u2018\u2019"]/g, '')
    .replace(/(^|[\s(\u2014\u2013-])'+|'+($|[\s).,;:!?\u2014\u2013-])/g, '$1$2');

  s = s.replace(/\b[A-Z]{2,}\b/g, (word) => {
    if (word === 'YHWH') return word;
    return word.charAt(0) + word.slice(1).toLowerCase();
  });

  for (const [pattern, replacement] of CORE_SPEECH_LEXICON) {
    s = s.replace(pattern, replacement);
  }

  const extra = neural ? NEURAL_LEXICON_OVERRIDES : DEVICE_ONLY_SPEECH_LEXICON;
  for (const [pattern, replacement] of extra) {
    s = s.replace(pattern, replacement);
  }

  return s.replace(/\s+/g, ' ').trim();
}

// ---------------------------------------------------------------------------
// Debug mode (?ttsdebug=1 in current URL only; never persisted in localStorage)
// Shows an on-screen log panel so phones can be tested without DevTools.
// ---------------------------------------------------------------------------
export function isTtsDebug() {
  if (typeof window === 'undefined') return false;
  try {
    return new URLSearchParams(window.location.search).get('ttsdebug') === '1';
  } catch (_) {
    return false;
  }
}

export function isMobileDevice() {
  if (typeof navigator === 'undefined') return false;
  if (navigator.userAgentData && typeof navigator.userAgentData.mobile === 'boolean') {
    if (navigator.userAgentData.mobile) return true;
  }
  const ua = navigator.userAgent || '';
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) return true;
  // iPadOS reports a Mac user agent but has touch
  return /Macintosh/.test(ua) && (navigator.maxTouchPoints || 0) > 1;
}

const ttsLogLines = [];
let ttsLogPanel = null;
export function ttsLog(event, data) {
  const t = typeof performance !== 'undefined' ? (performance.now() / 1000).toFixed(1) : '0';
  let line = `${t}s ${event}`;
  if (data !== undefined) {
    try {
      line += ' ' + (typeof data === 'string' ? data : JSON.stringify(data));
    } catch (_) {}
  }
  ttsLogLines.push(line);
  if (ttsLogLines.length > 300) ttsLogLines.shift();
  if (typeof window === 'undefined') return;
  window.__MTS_TTS_LOG__ = ttsLogLines;
  const debug = isTtsDebug();
  if (event.startsWith('error')) console.error('[mts-tts]', line);
  else if (debug) console.log('[mts-tts]', line);
  if (!debug || typeof document === 'undefined' || !document.body) return;
  if (!ttsLogPanel || !ttsLogPanel.box.isConnected) {
    const box = document.createElement('div');
    box.id = 'mts-tts-debug';
    box.style.cssText =
      'position:fixed;left:4px;bottom:4px;z-index:99999;max-width:96vw;width:560px;background:rgba(0,0,0,.88);color:#7CFC00;font:10px/1.3 monospace;border-radius:6px;padding:4px;';
    const bar = document.createElement('div');
    bar.style.cssText = 'display:flex;gap:6px;margin-bottom:2px;';
    const title = document.createElement('span');
    title.textContent = 'TTS debug (?ttsdebug=1)';
    title.style.cssText = 'flex:1;color:#fff;';
    const copyBtn = document.createElement('button');
    copyBtn.textContent = 'Copy';
    const hideBtn = document.createElement('button');
    hideBtn.textContent = 'Hide';
    [copyBtn, hideBtn].forEach((b) => {
      b.type = 'button';
      b.style.cssText = 'font:10px monospace;padding:1px 6px;';
    });
    const pre = document.createElement('pre');
    pre.style.cssText = 'margin:0;max-height:38vh;overflow:auto;white-space:pre-wrap;word-break:break-all;';
    copyBtn.onclick = () => {
      const txt = ttsLogLines.join('\n');
      if (navigator.clipboard?.writeText) navigator.clipboard.writeText(txt).catch(() => {});
    };
    hideBtn.onclick = () => {
      const hidden = pre.style.display === 'none';
      pre.style.display = hidden ? '' : 'none';
      hideBtn.textContent = hidden ? 'Hide' : 'Show';
    };
    bar.append(title, copyBtn, hideBtn);
    box.append(bar, pre);
    document.body.appendChild(box);
    ttsLogPanel = { box, pre };
  }
  ttsLogPanel.pre.textContent = ttsLogLines.slice(-60).join('\n');
  ttsLogPanel.pre.scrollTop = ttsLogPanel.pre.scrollHeight;
}

let webGpuProbePromise = null;
export function detectWebGPU() {
  if (webGpuProbePromise) return webGpuProbePromise;
  webGpuProbePromise = (async () => {
    if (typeof navigator === 'undefined' || !navigator.gpu) return false;
    try {
      if (sessionStorage.getItem('mts.tts.webgpu') === '1') return true;
    } catch (_) {}
    try {
      const adapter = await navigator.gpu.requestAdapter();
      const ok = !!adapter;
      if (ok) {
        try {
          sessionStorage.setItem('mts.tts.webgpu', '1');
        } catch (_) {}
      } else {
        webGpuProbePromise = null;
      }
      return ok;
    } catch (_) {
      webGpuProbePromise = null;
      return false;
    }
  })();
  return webGpuProbePromise;
}

export function supportsNeuralTts() {
  return (
    typeof window !== 'undefined' &&
    typeof Worker !== 'undefined' &&
    typeof WebAssembly !== 'undefined' &&
    (typeof window.AudioContext !== 'undefined' || typeof window.webkitAudioContext !== 'undefined')
  );
}

export function getSavedTierPref() {
  try {
    const saved = localStorage.getItem(TTS_PREF_TIER_KEY) || null;
    if (saved === 'studio_webgpu' && isMobileDevice()) {
      localStorage.setItem(TTS_PREF_TIER_KEY, 'natural');
      return 'natural';
    }
    return saved;
  } catch (_) {
    return null;
  }
}

export function setSavedTierPref(tierId) {
  try {
    if (!tierId) return;
    const normalized = tierId === 'studio_webgpu' && isMobileDevice() ? 'natural' : tierId;
    localStorage.setItem(TTS_PREF_TIER_KEY, normalized);
  } catch (_) {}
}

export function getSavedVoicePref(tierId, fallback = null) {
  try {
    return localStorage.getItem(`${TTS_PREF_VOICE_PREFIX}${tierId}`) || fallback;
  } catch (_) {
    return fallback;
  }
}

export function setSavedVoicePref(tierId, voiceId) {
  try {
    if (tierId && voiceId) localStorage.setItem(`${TTS_PREF_VOICE_PREFIX}${tierId}`, voiceId);
  } catch (_) {}
}

export function formatMegabytes(bytes) {
  if (!bytes || bytes <= 0) return '0 MB';
  const mb = bytes / (1024 * 1024);
  return mb >= 100 ? `${Math.round(mb)} MB` : `${mb.toFixed(0)} MB`;
}

function computeBundleBytes(manifest, tierId, voiceId) {
  const tier = manifest?.tiers?.[tierId];
  if (!tier) return 0;
  const voice = tier.voices?.[voiceId || tier.defaultVoice];
  const rt = manifest.runtimes?.[tier.runtime];
  const seen = new Map();
  for (const f of rt?.files || []) seen.set(f.path, f.bytes || 0);
  for (const f of tier.sharedFiles || []) {
    if (!f.clientOptional) seen.set(f.path, f.bytes || 0);
  }
  for (const f of voice?.files || []) {
    if (!f.clientOptional) seen.set(f.path, f.bytes || 0);
  }
  let sum = 0;
  for (const b of seen.values()) sum += b;
  return sum;
}

async function checkCachedOnMainThread(baseUrl, manifest, tierId, voiceId) {
  if (typeof caches === 'undefined' || !manifest) return false;
  try {
    const cache = await caches.open(manifest.cacheName || 'mts-tts-v1');
    const tier = manifest.tiers?.[tierId];
    if (!tier) return false;
    const voice = tier.voices?.[voiceId || tier.defaultVoice];
    const rt = manifest.runtimes?.[tier.runtime];
    if (!voice || !rt) return false;

    const paths = new Set();
    for (const f of rt.files || []) paths.add(f.path);
    for (const f of tier.sharedFiles || []) if (!f.clientOptional) paths.add(f.path);
    for (const f of voice.files || []) if (!f.clientOptional) paths.add(f.path);

    const absBase = new URL(baseUrl, window.location.origin).href;
    for (const rel of paths) {
      const hit = await cache.match(new URL(rel, absBase).href);
      if (!hit) return false;
    }
    return true;
  } catch (_) {
    return false;
  }
}

const TTS_WORKER_VER = '20261223_2';

function hashPcmAndRms(pcm) {
  if (!pcm || pcm.length === 0) return { rms: 0, hash: '00000000' };
  let sumSq = 0;
  let hash = 2166136261;
  const step = Math.max(1, Math.floor(pcm.length / 256));
  let count = 0;
  for (let i = 0; i < pcm.length; i += step) {
    const v = pcm[i];
    sumSq += v * v;
    count++;
    const q = Math.round(v * 32767) & 0xffff;
    hash = Math.imul(hash ^ q, 16777619) >>> 0;
  }
  const rms = count > 0 ? Number(Math.sqrt(sumSq / count).toFixed(5)) : 0;
  return { rms, hash: hash.toString(16).padStart(8, '0') };
}

/**
 * Creates a shared TTS engine controller that inspects manifest + CacheStorage on the main thread
 * with zero Worker overhead until a neural tier is downloaded or played.
 */
export function createTtsEngine({ baseUrl = resolveTtsBaseUrl() } = {}) {
  const absBase =
    typeof window !== 'undefined' ? new URL(baseUrl, window.location.origin).href : baseUrl;

  let manifest = null;
  let manifestPromise = null;
  let hasWebGPU = false;
  let workers = []; // [{ worker, loadedTier, loadedKey, sessionReady, busyReqs, busySynths }]
  let nextReqId = 1;
  let engineMinGen = 1;

  const pendingReqs = new Map();
  const pendingSynths = new Map();
  const progressListeners = new Map();
  // True work-stealing dispatch queue: jobs are NEVER pre-bound to a busy worker!
  // Whichever worker finishes first immediately pulls the highest-priority waiting job.
  const waitingSynthJobs = [];
  if (typeof navigator !== 'undefined') {
    ttsLog('device', {
      ua: navigator.userAgent,
      cores: navigator.hardwareConcurrency || null,
      memGB: navigator.deviceMemory ?? 'not reported',
      mobile: isMobileDevice(),
      secure: typeof window !== 'undefined' ? !!window.isSecureContext : false,
      crossOriginIsolated: typeof window !== 'undefined' ? !!window.crossOriginIsolated : false,
      webgpuApi: !!navigator.gpu,
    });
  }

  function maxWorkerPoolSize(tierId) {
    if (tierId !== 'studio_q8') return 1;
    // If crossOriginIsolated, ORT WASM already uses multi-threading internally inside 1 worker
    if (typeof window !== 'undefined' && window.crossOriginIsolated) return 1;
    // Each worker holds its own copy of the 92 MB model in memory. Phones get exactly 1.
    if (isMobileDevice()) return 1;
    const cores = (typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 2;
    const mem = typeof navigator !== 'undefined' ? navigator.deviceMemory : undefined; // undefined in Safari/Firefox
    if (cores >= 8 && (mem === undefined || mem >= 6)) return 3;
    if (cores >= 4 && (mem === undefined || mem >= 4)) return 2;
    return 1;
  }

  function dispatchWaitingJobs() {
    while (waitingSynthJobs.length > 0) {
      waitingSynthJobs.sort((a, b) => b.priority - a.priority || a.seq - b.seq);
      const nextJob = waitingSynthJobs[0];
      const entry = acquireIdleOrSpawnWorker(nextJob.tierId, nextJob.voiceId);
      if (!entry) break; // All pool workers are currently busy (1 job per worker max!)
      waitingSynthJobs.shift();
      entry.busySynths.add(nextJob.id);
      if (nextJob.onProgress) progressListeners.set(nextJob.id, nextJob.onProgress);
      entry.worker.postMessage({
        type: 'synth',
        id: nextJob.id,
        generation: nextJob.generation,
        tierId: nextJob.tierId,
        voiceId: nextJob.voiceId,
        text: nextJob.text,
        rate: nextJob.rate,
        priority: nextJob.priority,
      });
    }
  }

  function spawnWorkerEntry() {
    // Spawn as a Classic Worker (no { type: 'module' }) so iOS Safari / CriOS / GSA WKWebView never
    // blocks module-worker graph preflight at "spawning" under parent CSP/Trusted-Types headers.
    const w = new Worker(`${absBase}mts-tts-worker.js?v=${TTS_WORKER_VER}`);
    const entry = {
      worker: w,
      loadedTier: null,
      loadedKey: null,
      sessionReady: false,
      lastStep: 'spawning',
      busyReqs: new Set(),
      busySynths: new Set(),
    };
    w.addEventListener('error', (errEv) => {
      const loc =
        errEv?.filename || errEv?.lineno
          ? ` at ${String(errEv.filename || '').split('/').pop()}:${errEv.lineno || 0}`
          : '';
      const detail = errEv?.message
        ? `${errEv.message}${loc}`
        : `worker terminated by browser after step "${entry.lastStep}"${loc} (often mobile OS memory cap)`;
      const err = new Error(`[runtime] Voice worker stopped (${detail}).`);
      ttsLog('error-worker', err.message);
      for (const sid of Array.from(entry.busySynths)) {
        const s = pendingSynths.get(sid);
        pendingSynths.delete(sid);
        progressListeners.delete(sid);
        if (s) s.reject(err);
      }
      entry.busySynths.clear();
      for (const rid of Array.from(entry.busyReqs)) {
        const r = pendingReqs.get(rid);
        pendingReqs.delete(rid);
        progressListeners.delete(rid);
        if (r) r.reject(err);
      }
      entry.busyReqs.clear();
      const idx = workers.indexOf(entry);
      if (idx !== -1) workers.splice(idx, 1);
      try {
        w.terminate();
      } catch (_) {}
      dispatchWaitingJobs();
    });
    w.addEventListener('message', (event) => {
      const msg = event.data;
      if (!msg || typeof msg !== 'object') return;

      if (msg.type === 'worker-step') {
        entry.lastStep = msg.step || entry.lastStep;
        ttsLog(`worker-${msg.step}`, msg.detail);
        return;
      }

      if (msg.type === 'progress') {
        const cb = progressListeners.get(msg.reqId);
        if (cb) cb(msg);
        return;
      }

      if (msg.type === 'audio') {
        entry.busySynths.delete(msg.id);
        progressListeners.delete(msg.id);
        ttsLog('synth', {
          voice: msg.voiceId,
          audioSec: Number((msg.durationSec || 0).toFixed(1)),
          genSec: Number((msg.synthSec || 0).toFixed(1)),
          rtf: msg.rtf,
          workers: workers.length,
        });
        if (msg.tierId) {
          entry.loadedTier = msg.tierId;
          entry.loadedKey = msg.voiceId ? `${msg.tierId}::${msg.voiceId}` : null;
          entry.sessionReady = true;
        }
        const pending = pendingSynths.get(msg.id);
        if (pending) {
          pendingSynths.delete(msg.id);
          pending.resolve({
            pcm: new Float32Array(msg.pcmBuffer),
            sampleRate: msg.sampleRate,
            durationSec: msg.durationSec,
            synthSec: msg.synthSec,
            rtf: msg.rtf,
            tierId: msg.tierId,
            voiceId: msg.voiceId,
          });
        }
        dispatchWaitingJobs();
        return;
      }

      if (msg.type === 'cancelled') {
        entry.busySynths.delete(msg.id);
        progressListeners.delete(msg.id);
        if (msg.id && pendingSynths.has(msg.id)) {
          const s = pendingSynths.get(msg.id);
          pendingSynths.delete(msg.id);
          s.reject(new Error('cancelled'));
        }
        dispatchWaitingJobs();
        return;
      }

      if (msg.type === 'error') {
        if (msg.id) {
          entry.busySynths.delete(msg.id);
          progressListeners.delete(msg.id);
          if (pendingSynths.has(msg.id)) {
            const s = pendingSynths.get(msg.id);
            pendingSynths.delete(msg.id);
            ttsLog('error-synth', msg.message || 'no message');
            s.reject(
              new Error(msg.message || '[synth] Voice synthesis failed (worker returned no error details).')
            );
          }
        }
        if (msg.reqId) {
          entry.busyReqs.delete(msg.reqId);
          progressListeners.delete(msg.reqId);
          if (pendingReqs.has(msg.reqId)) {
            const r = pendingReqs.get(msg.reqId);
            pendingReqs.delete(msg.reqId);
            ttsLog('error-req', msg.message || 'no message');
            r.reject(
              new Error(msg.message || '[model-load] Voice worker request failed (worker returned no error details).')
            );
          }
        }
        dispatchWaitingJobs();
        return;
      }

      if (msg.reqId) {
        entry.busyReqs.delete(msg.reqId);
        progressListeners.delete(msg.reqId);
        if (msg.type === 'loaded' || msg.type === 'download-complete') {
          entry.loadedTier = msg.tierId || entry.loadedTier;
          entry.loadedKey =
            msg.tierId && msg.voiceId ? `${msg.tierId}::${msg.voiceId}` : entry.loadedKey;
          entry.sessionReady = true;
        } else if (msg.type === 'removed') {
          if (entry.loadedTier === msg.tierId && (!msg.voiceId || entry.loadedKey === `${msg.tierId}::${msg.voiceId}`)) {
            entry.loadedTier = null;
            entry.loadedKey = null;
            entry.sessionReady = false;
          }
        }
        if (pendingReqs.has(msg.reqId)) {
          const r = pendingReqs.get(msg.reqId);
          pendingReqs.delete(msg.reqId);
          r.resolve(msg);
        }
        dispatchWaitingJobs();
      }
    });
    workers.push(entry);
    return entry;
  }

  function acquireIdleOrSpawnWorker(tierId, voiceId) {
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice || '';
    const targetKey = tierId ? `${tierId}::${resolvedVoice}` : null;
    const cap = maxWorkerPoolSize(tierId);

    // 1. Idle worker holding exact tier::voice
    let chosen = workers.find(
      (e) => e.busyReqs.size === 0 && e.busySynths.size === 0 && targetKey && e.loadedKey === targetKey
    );
    // 2. Idle worker holding same tier
    if (!chosen && tierId) {
      chosen = workers.find(
        (e) => e.busyReqs.size === 0 && e.busySynths.size === 0 && e.loadedTier === tierId
      );
    }
    // 3. Any completely idle worker
    if (!chosen) {
      chosen = workers.find((e) => e.busyReqs.size === 0 && e.busySynths.size === 0);
    }
    // 4. Spawn a new parallel worker up to cap so all pool cores start lookahead synthesis immediately
    if (!chosen && workers.length < cap) {
      chosen = spawnWorkerEntry();
    }
    if (!chosen) return null; // Never double-queue onto a busy worker!

    if (tierId && !chosen.loadedTier) {
      chosen.loadedTier = tierId;
      chosen.loadedKey = targetKey;
    }
    return chosen;
  }

  function acquireWorker(tierId, voiceId) {
    const idle = acquireIdleOrSpawnWorker(tierId, voiceId);
    if (idle) return idle;
    if (workers.length === 0) return spawnWorkerEntry();
    return workers.reduce((best, cur) =>
      cur.busySynths.size + cur.busyReqs.size < best.busySynths.size + best.busyReqs.size
        ? cur
        : best
    );
  }

  async function init({ probeWebGPU = false } = {}) {
    if (!manifestPromise) {
      manifestPromise = (async () => {
        const url = `${absBase}manifest.json`;
        try {
          const res = await fetch(url, { cache: 'no-cache' });
          if (res.ok) {
            if (typeof caches !== 'undefined') {
              caches
                .open('mts-tts-v1')
                .then(async (c) => {
                  await c.put(url, res.clone());
                  for (const scriptName of ['mts-tts-worker.js', 'kokoro-phonemize.js']) {
                    const sUrl = `${absBase}${scriptName}`;
                    const sRes = await fetch(sUrl, { cache: 'no-cache' });
                    if (sRes.ok) await c.put(sUrl, sRes);
                  }
                })
                .catch(() => {});
            }
            manifest = await res.json();
            return manifest;
          }
        } catch (_) {}
        if (typeof caches !== 'undefined') {
          try {
            const c = await caches.open('mts-tts-v1');
            const hit = await c.match(url);
            if (hit) {
              manifest = await hit.json();
              return manifest;
            }
          } catch (_) {}
        }
        manifest = null;
        return null;
      })();
    }
    await manifestPromise;
    if (isMobileDevice()) {
      hasWebGPU = false;
      return { manifest, hasWebGPU };
    }
    let shouldProbe = probeWebGPU || getSavedTierPref() === 'studio_webgpu';
    if (!shouldProbe && typeof sessionStorage !== 'undefined') {
      try {
        shouldProbe = sessionStorage.getItem('mts.tts.webgpu') === '1';
      } catch (_) {}
    }
    if (shouldProbe && !webGpuProbePromise) {
      hasWebGPU = await detectWebGPU();
    } else if (webGpuProbePromise) {
      hasWebGPU = await webGpuProbePromise;
    }
    return { manifest, hasWebGPU };
  }

  async function getTierCatalog(deviceVoice = null, { probeWebGPU = false } = {}) {
    await init({ probeWebGPU });
    const list = [];

    if (deviceVoice) {
      list.push({
        id: 'device',
        label: 'Standard Voice',
        subtitle: `${deviceVoice.name} · Instant device voice`,
        hardwareLabel: 'Instant',
        isNeural: false,
        totalBytes: 0,
        sizeLabel: '0 MB',
        defaultVoice: deviceVoice.voiceURI || deviceVoice.name,
        voices: [
          {
            id: deviceVoice.voiceURI || deviceVoice.name,
            label: deviceVoice.name,
            lang: deviceVoice.lang,
            license: 'OS / Browser Built-in',
            cached: true,
            totalBytes: 0,
          },
        ],
        cached: true,
      });
    }

    if (manifest && supportsNeuralTts()) {
      for (const tierId of ['natural', 'studio_q8', 'studio_webgpu']) {
        const tier = manifest.tiers?.[tierId];
        if (!tier) continue;
        // Studio GPU is desktop-only (OOMs / ~3.5 RTF on mobile Android & iOS WebKit).
        if (tier.requiresWebGPU && (isMobileDevice() || !hasWebGPU)) continue;
        // Single-thread mobile CPU runs 82M-param Kokoro WASM (studio_q8) at 3.3x–7.3x RTF (6–12s gaps per verse);
        // hide CPU Studio AI on mobile phones unless ?ttsdebug=1 (phones get Standard, Natural, and Studio GPU on HTTPS).
        if (
          tierId === 'studio_q8' &&
          isMobileDevice() &&
          !(typeof window !== 'undefined' && window.crossOriginIsolated) &&
          !isTtsDebug()
        ) {
          continue;
        }

        const voices = [];
        for (const [vId, vObj] of Object.entries(tier.voices || {})) {
          const totalBytes = computeBundleBytes(manifest, tierId, vId);
          const cached = await checkCachedOnMainThread(absBase, manifest, tierId, vId);
          voices.push({
            id: vId,
            label: vObj.label,
            lang: vObj.lang,
            license: vObj.license,
            cached,
            totalBytes,
            sizeLabel: formatMegabytes(totalBytes),
          });
        }

        const selectedVoiceId = getSavedVoicePref(tierId, tier.defaultVoice);
        const activeVoice =
          voices.find((v) => v.id === selectedVoiceId) ||
          voices.find((v) => v.id === tier.defaultVoice) ||
          voices[0];

        list.push({
          id: tierId,
          label: tier.label,
          subtitle: tier.subtitle,
          hardwareLabel: tier.hardwareLabel,
          engine: tier.engine,
          dtype: tier.dtype || 'fp32',
          requiresWebGPU: !!tier.requiresWebGPU,
          isNeural: true,
          defaultVoice: tier.defaultVoice,
          selectedVoiceId: activeVoice?.id || tier.defaultVoice,
          totalBytes: activeVoice?.totalBytes || 0,
          sizeLabel: activeVoice?.sizeLabel || '',
          cached: !!activeVoice?.cached,
          voices,
        });
      }
    }

    return list;
  }

  function sendWorkerRequest(payload, onProgress = null) {
    const entry = acquireWorker(payload.tierId || null, payload.voiceId || null, {
      allowPool: false,
    });
    const reqId = `req-${nextReqId++}`;
    entry.busyReqs.add(reqId);
    return new Promise((resolve, reject) => {
      pendingReqs.set(reqId, { resolve, reject });
      if (onProgress) progressListeners.set(reqId, onProgress);
      entry.worker.postMessage({ ...payload, reqId });
    });
  }

  async function download(tierId, voiceId, onProgress = null) {
    await init();
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice;
    if (workers.length > 0 && pendingReqs.size === 0) {
      cancelAll(0, { nextTierId: tierId, nextVoiceId: resolvedVoice });
    }
    const res = await sendWorkerRequest(
      { type: 'download', tierId, voiceId: resolvedVoice },
      onProgress
    );
    if (typeof navigator !== 'undefined' && navigator.storage?.persist) {
      navigator.storage.persist().catch(() => {});
    }
    return res;
  }

  async function load(tierId, voiceId, onProgress = null) {
    // Only warm-load when completely idle (never interrupt an active download or synthesis!)
    if (pendingReqs.size > 0 || pendingSynths.size > 0) return null;
    await init();
    if (pendingReqs.size > 0 || pendingSynths.size > 0) return null;
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice;
    const targetKey = `${tierId}::${resolvedVoice}`;
    if (workers.some((e) => e.loadedKey === targetKey && e.sessionReady)) return null;
    if (workers.some((e) => e.loadedTier && e.loadedTier !== tierId)) {
      cancelAll(0, { nextTierId: tierId, nextVoiceId: resolvedVoice });
    }
    const res = await sendWorkerRequest({ type: 'load', tierId, voiceId: resolvedVoice }, onProgress);
    // For studio_q8 on non-COEP multi-core CPUs, warm the 2nd worker sequentially once idle so lookahead never cold-stalls
    const cap = maxWorkerPoolSize(tierId);
    if (cap >= 2 && workers.length < cap && pendingReqs.size === 0 && pendingSynths.size === 0) {
      const w2 = spawnWorkerEntry();
      const reqId2 = `req-${nextReqId++}`;
      w2.busyReqs.add(reqId2);
      pendingReqs.set(reqId2, { resolve: () => {}, reject: () => {} });
      w2.worker.postMessage({ type: 'load', reqId: reqId2, tierId, voiceId: resolvedVoice });
    }
    return res;
  }

  async function remove(tierId, voiceId) {
    await init();
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice;
    // Trim extra pool workers first so no idle worker holds a deleted session in RAM
    cancelAll(0, { forceKill: false, trimIdlePool: true });
    return sendWorkerRequest({ type: 'remove', tierId, voiceId: resolvedVoice });
  }

  async function isCached(tierId, voiceId) {
    await init();
    if (tierId === 'device') return true;
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice;
    return checkCachedOnMainThread(absBase, manifest, tierId, resolvedVoice);
  }

  function synthesize(
    text,
    {
      tierId,
      voiceId,
      rate = 1.0,
      priority = 0,
      generation = 0,
      onProgress = null,
    } = {}
  ) {
    const resolvedVoice = voiceId || manifest?.tiers?.[tierId]?.defaultVoice;
    if (workers.some((e) => e.loadedTier && e.loadedTier !== tierId)) {
      cancelAll(generation, { nextTierId: tierId, nextVoiceId: resolvedVoice });
    }
    const seq = nextReqId++;
    const id = `syn-${seq}`;
    const jobGen = Math.max(engineMinGen, generation || 0);
    engineMinGen = jobGen;
    return new Promise((resolve, reject) => {
      pendingSynths.set(id, { resolve, reject });
      waitingSynthJobs.push({
        id,
        seq,
        generation: jobGen,
        tierId,
        voiceId: resolvedVoice,
        text,
        rate,
        priority,
        onProgress,
      });
      dispatchWaitingJobs();
    });
  }

  function clearWaitingSynthJobs() {
    while (waitingSynthJobs.length > 0) {
      const dropped = waitingSynthJobs.shift();
      if (!dropped) continue;
      progressListeners.delete(dropped.id);
      const pending = pendingSynths.get(dropped.id);
      pendingSynths.delete(dropped.id);
      if (pending) pending.reject(new Error('cancelled'));
    }
  }

  function rejectPendingOnEntry(entry) {
    for (const sid of Array.from(entry.busySynths)) {
      const s = pendingSynths.get(sid);
      pendingSynths.delete(sid);
      progressListeners.delete(sid);
      if (s) s.reject(new Error('cancelled'));
    }
    entry.busySynths.clear();
  }

  function terminateEntry(entry) {
    rejectPendingOnEntry(entry);
    for (const rid of Array.from(entry.busyReqs)) {
      const r = pendingReqs.get(rid);
      pendingReqs.delete(rid);
      progressListeners.delete(rid);
      if (r) r.reject(new Error('cancelled'));
    }
    entry.busyReqs.clear();
    try {
      entry.worker.terminate();
    } catch (_) {}
  }

  function cancelAll(
    generation,
    { nextTierId = null, nextVoiceId = null, forceKill = false, trimIdlePool = false } = {}
  ) {
    clearWaitingSynthJobs();
    if (workers.length === 0) return;
    if (typeof generation === 'number' && generation > engineMinGen) {
      engineMinGen = generation;
    } else {
      engineMinGen += 1;
    }
    const cancelFloor = engineMinGen;
    const resolvedVoice = nextVoiceId || (nextTierId ? manifest?.tiers?.[nextTierId]?.defaultVoice : null);
    const nextKey = nextTierId && resolvedVoice ? `${nextTierId}::${resolvedVoice}` : null;

    const kept = [];
    for (const entry of workers) {
      // Never kill a worker that is mid-way through an explicit user voice download
      if (!forceKill && entry.busyReqs.size > 0 && entry.busySynths.size === 0) {
        kept.push(entry);
        continue;
      }

      const isSwitchingTier =
        nextTierId === 'device' ||
        (nextTierId && entry.loadedTier && entry.loadedTier !== nextTierId);
      const isSwitchingPiperSpeaker =
        nextTierId === 'natural' && nextKey && entry.loadedKey && entry.loadedKey !== nextKey;

      // Only terminate OS thread when switching to a different model/tier or forceKill.
      // Keep warm Kokoro / same-speaker sessions alive across Pause, Stop, Jump, and Kokoro voice swaps!
      // A worker mid-inference on a stale job can't be interrupted (one model run can take 15s+),
      // so it is terminated and respawned (~1s on desktop) instead of making the new voice wait.
      const isBusyOnStaleJob = entry.busySynths.size > 0;
      if (forceKill || isSwitchingTier || isSwitchingPiperSpeaker || isBusyOnStaleJob) {
        ttsLog('worker-terminate', {
          reason: forceKill ? 'forced' : isSwitchingTier ? 'tier-change' : isSwitchingPiperSpeaker ? 'speaker-change' : 'busy-on-stale-job',
        });
        terminateEntry(entry);
        continue;
      }

      rejectPendingOnEntry(entry);
      entry.worker.postMessage({ type: 'cancel', all: true, generation: cancelFloor });
      kept.push(entry);
    }

    if (trimIdlePool && kept.length > 1) {
      let retainedWarm = 0;
      const trimmed = [];
      for (const entry of kept) {
        if (entry.busyReqs.size > 0) {
          trimmed.push(entry);
        } else if (retainedWarm < 1 && (!nextKey || entry.loadedKey === nextKey || entry.loadedTier === nextTierId)) {
          retainedWarm++;
          trimmed.push(entry);
        } else if (retainedWarm < 1 && !nextTierId) {
          retainedWarm++;
          trimmed.push(entry);
        } else {
          terminateEntry(entry);
        }
      }
      workers = trimmed;
    } else {
      workers = kept;
    }
  }

  function cancelDownload() {
    cancelAll(0, { forceKill: true });
  }

  function dispose() {
    clearWaitingSynthJobs();
    for (const entry of workers) {
      terminateEntry(entry);
    }
    workers = [];
    pendingReqs.clear();
    pendingSynths.clear();
    progressListeners.clear();
  }

  return {
    baseUrl: absBase,
    init,
    getTierCatalog,
    download,
    cancelDownload,
    load,
    remove,
    isCached,
    synthesize,
    cancelAll,
    dispose,
  };
}

/**
 * Sample-accurate gapless SpeechQueue unifying Tier 1 (`speechSynthesis`) and
 * Tiers 2–4 (Neural Web Audio PCM with N+1 / N+2 lookahead pre-synthesis).
 */
export function createSpeechQueue({
  engine,
  getTier = () => 'device',
  getVoice = () => null,
  getDeviceVoice = () => null,
  getNextItems = null,
  rate = 0.94,
  lookahead = 2,
  interItemGapSec = 0.02,
  onStatusChange = () => {},
  onItemStart = () => {},
  onProgress = () => {},
  onPerformance = () => {},
  onDone = () => {},
  onError = () => {},
} = {}) {
  let audioCtx = null;
  let status = 'stopped'; // 'stopped' | 'loading' | 'playing' | 'paused'
  let generation = 1;
  let items = [];
  let activeIndex = -1;
  let nextItemsFetchPromise = null;
  let nextItemsExhausted = false;

  async function maybeExtendTail(gen, tierId) {
    if (typeof getNextItems !== 'function' || nextItemsExhausted || gen !== generation) return false;
    if (nextItemsFetchPromise) {
      await nextItemsFetchPromise;
      return gen === generation;
    }
    const lastItem = items[items.length - 1] || null;
    nextItemsFetchPromise = (async () => {
      try {
        const more = await getNextItems(lastItem);
        if (gen !== generation) return;
        if (!Array.isArray(more) || more.length === 0) {
          nextItemsExhausted = true;
          return;
        }
        const expanded = tierId === 'device' ? more.slice() : expandItemsForFastNeural(more.slice(), 0);
        if (expanded.length === 0) {
          nextItemsExhausted = true;
          return;
        }
        items.push(...expanded);
      } catch (_) {
        nextItemsExhausted = true;
      } finally {
        nextItemsFetchPromise = null;
      }
    })();
    await nextItemsFetchPromise;
    return gen === generation;
  }

  // Neural scheduling state
  let scheduledEndTime = 0;
  const synthPromises = new Map(); // index -> Promise<audioResult>
  const scheduledNodes = new Map(); // index -> { source, startAt, endAt, started }
  const startTimers = new Map();
  let pumpRunning = false;
  let lastItemEndedPerfMs = 0;

  const metrics = {
    lastRtf: 0,
    lastTransitionGapMs: 0,
    transitions: [],
    activePlayback: null,
    history: [],
  };

  function recordDebugPlayback(info) {
    metrics.activePlayback = info;
    metrics.history.push(info);
    if (metrics.history.length > 40) metrics.history.shift();
    if (typeof window !== 'undefined') {
      window.__MTS_TTS_DEBUG__ = {
        status,
        generation,
        audioContext: audioCtx
          ? () => ({ state: audioCtx?.state || 'none', currentTime: audioCtx?.currentTime || 0 })
          : null,
        getAudioState: () => ({
          state: audioCtx ? audioCtx.state : 'none',
          currentTime: audioCtx ? audioCtx.currentTime : 0,
        }),
        activePlayback: info,
        history: metrics.history,
        transitions: metrics.transitions,
      };
    }
  }

  function setStatus(next) {
    if (status !== next) {
      status = next;
      if (typeof window !== 'undefined' && window.__MTS_TTS_DEBUG__) {
        window.__MTS_TTS_DEBUG__.status = next;
      }
      onStatusChange(next);
    }
  }

  function ensureAudioContext() {
    if (!audioCtx) {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      audioCtx = new Ctx();
    }
    // NEVER call audioCtx.resume() here! Calling resume() unconditionally inside ensureAudioContext()
    // caused finishing background lookahead workers to un-pause a paused AudioContext 3–5s after Pause!
    return audioCtx;
  }

  /**
   * Must be called synchronously inside user click/keydown gestures BEFORE any
   * multi-second await (like a 100 MB voice download) so Chrome's transient user
   * activation unlocks Web Audio permanently.
   */
  function unlockAudio() {
    if (typeof window === 'undefined') return;
    try {
      const ctx = ensureAudioContext();
      // Play a 1-sample silent buffer at native AudioContext sampleRate to lock in iOS Safari / Chrome user-gesture activation
      const silent = ctx.createBuffer(1, 1, ctx.sampleRate || 24000);
      const src = ctx.createBufferSource();
      src.buffer = silent;
      src.connect(ctx.destination);
      src.start(0);
      if (ctx.state !== 'running') {
        ctx
          .resume()
          .then(() => {
            if (ctx.state !== 'running') ttsLog('audio-ctx-state', ctx.state);
          })
          .catch(() => {
            ttsLog('audio-ctx-state', ctx.state);
          });
      }
    } catch (_) {}
  }

  /**
   * Keeps short/medium verses intact as a single prosodic unit, splits long multi-sentence
   * verses on major stops (. ? ! ; :), and sub-splits long clauses on em-dash / conjunctions /
   * commas so no single neural chunk exceeds ~145 chars (avoiding both CPU head-of-line stalls
   * and WebGPU >128 MB intermediate buffer errors on slower Kokoro voices).
   */
  function expandItemsForFastNeural(rawItems, startIdx) {
    if (startIdx < 0 || startIdx >= rawItems.length) return rawItems;
    const out = rawItems.slice(0, startIdx);
    const CLAUSE_SPLIT_RE =
      /(?<=[—–])\s+|(?<=,)\s+(?=(?:and|but|for|yet|so|nor|which|who|whom|whose|that|when|where|while|because|though|although|if)\b)/i;

    const splitOverlongPiece = (piece, maxLen) => {
      if (piece.length <= maxLen) return [piece];
      const byClause = piece.split(CLAUSE_SPLIT_RE).filter(Boolean);
      const commaPass = [];
      for (const c of byClause) {
        if (c.length <= maxLen) {
          commaPass.push(c);
        } else {
          commaPass.push(...c.split(/(?<=,)\s+/).filter(Boolean));
        }
      }
      const finalPieces = [];
      for (const c of commaPass) {
        if (c.length <= maxLen) {
          finalPieces.push(c);
        } else {
          const words = c.split(/\s+/);
          let wAcc = '';
          for (const w of words) {
            if (wAcc && wAcc.length + 1 + w.length > maxLen) {
              finalPieces.push(wAcc);
              wAcc = w;
            } else {
              wAcc = wAcc ? `${wAcc} ${w}` : w;
            }
          }
          if (wAcc) finalPieces.push(wAcc);
        }
      }
      return finalPieces;
    };

    for (let idx = startIdx; idx < rawItems.length; idx++) {
      const item = rawItems[idx];
      if (!item || typeof item.getText === 'function' || !item.text) {
        out.push(item);
        continue;
      }
      const txt = String(item.text).replace(/\s+/g, ' ').trim();
      const isEarly = idx <= startIdx + 2;
      const maxChunk = isEarly ? 120 : 145;
      if (txt.length <= maxChunk) {
        out.push(item);
        continue;
      }

      // 1. Primary split on sentence / major stops (. ? ! ; :), sub-splitting any overlong segment on clauses/commas
      const rawStops = txt.split(/(?<=[.?!;:])\s+/).filter(Boolean);
      const parts = [];
      for (const seg of rawStops) {
        parts.push(...splitOverlongPiece(seg, maxChunk));
      }
      if (parts.length <= 1) {
        out.push(item);
        continue;
      }
      const sentenceChunks = [];
      let acc = '';
      const targetMin = isEarly ? 58 : 78;
      for (const p of parts) {
        if (!acc) {
          if (p.length >= targetMin) {
            sentenceChunks.push(p);
          } else {
            acc = p;
          }
          continue;
        }
        const next = `${acc} ${p}`;
        if (next.length > maxChunk) {
          sentenceChunks.push(acc);
          if (p.length >= targetMin) {
            sentenceChunks.push(p);
            acc = '';
          } else {
            acc = p;
          }
        } else if (next.length >= targetMin) {
          sentenceChunks.push(next);
          acc = '';
        } else {
          acc = next;
        }
      }
      if (acc) {
        if (
          sentenceChunks.length > 0 &&
          acc.length < 40 &&
          sentenceChunks[sentenceChunks.length - 1].length + 1 + acc.length <= maxChunk
        ) {
          sentenceChunks[sentenceChunks.length - 1] += ` ${acc}`;
        } else {
          sentenceChunks.push(acc);
        }
      }

      if (sentenceChunks.length <= 1) {
        out.push(item);
      } else {
        sentenceChunks.forEach((segText, sIdx) => {
          out.push({
            ...item,
            id: `${item.id || idx}-s${sIdx}`,
            text: segText,
            isContinuation: sIdx > 0,
          });
        });
      }
    }
    return out;
  }

  function clearNeuralNodes() {
    for (const t of startTimers.values()) clearTimeout(t);
    startTimers.clear();
    for (const entry of scheduledNodes.values()) {
      try {
        entry.source.onended = null;
        entry.source.stop(0);
        entry.source.disconnect();
      } catch (_) {}
    }
    scheduledNodes.clear();
    synthPromises.clear();
    scheduledEndTime = 0;
  }

  function requestPrefetch(idx, gen, tierId, voiceId, priority) {
    if (idx < 0 || idx >= items.length) return null;
    if (synthPromises.has(idx)) return synthPromises.get(idx);

    const item = items[idx];
    const p = (async () => {
      const rawText = typeof item.getText === 'function' ? await item.getText() : item.text;
      if (gen !== generation) throw new Error('cancelled');
      const cleanText = item.alreadySanitized
        ? String(rawText || '').trim()
        : sanitizeForSpeech(rawText, { neural: true });
      if (!cleanText) {
        return { empty: true, pcm: new Float32Array(0), sampleRate: 24000, durationSec: 0, rtf: 0 };
      }
      return engine.synthesize(cleanText, {
        tierId,
        voiceId,
        rate: item.rate || rate,
        priority,
        generation: gen,
        onProgress: idx === activeIndex ? onProgress : null,
      });
    })();

    // Prevent unhandled rejection when cancelled
    p.catch(() => {});
    synthPromises.set(idx, p);
    return p;
  }

  async function pumpNeuralSchedule(startIdx, gen, tierId, voiceId) {
    let cursor = startIdx;
    const effectiveLookahead = tierId === 'studio_q8' ? Math.max(5, lookahead) : Math.max(3, lookahead);

    // Pre-buffer check on CPU Kokoro (studio_q8) and mobile WebGPU (studio_webgpu): accumulate >=120 chars
    // (~8–10s of initial speech runway) before starting playback so WGSL shader warmup or short verse 1 never stalls!
    let prebufferCount = 1;
    if (tierId === 'studio_q8' || (tierId === 'studio_webgpu' && isMobileDevice())) {
      const maxInitialBatch = tierId === 'studio_q8' ? 3 : 2;
      let charRunway = String(items[startIdx]?.text || '').length;
      while (
        charRunway < 120 &&
        prebufferCount < maxInitialBatch &&
        startIdx + prebufferCount < items.length
      ) {
        charRunway += String(items[startIdx + prebufferCount]?.text || '').length;
        prebufferCount++;
      }
    }

    while (gen === generation) {
        if (cursor + effectiveLookahead >= items.length && !nextItemsExhausted && typeof getNextItems === 'function') {
          await maybeExtendTail(gen, tierId);
          if (gen !== generation) return;
        }
        if (cursor >= items.length) break;

        const currentPromise = requestPrefetch(
          cursor,
          gen,
          tierId,
          voiceId,
          Math.max(20, 1000 - (cursor - startIdx) * 10)
        );
        for (let k = 1; k <= effectiveLookahead; k++) {
          if (cursor + k < items.length) {
            requestPrefetch(
              cursor + k,
              gen,
              tierId,
              voiceId,
              Math.max(10, 1000 - (cursor + k - startIdx) * 10)
            );
          }
        }

        let result;
        try {
          if (cursor === startIdx && prebufferCount > 1) {
            const batch = [currentPromise];
            for (let b = 1; b < prebufferCount; b++) {
              batch.push(requestPrefetch(startIdx + b, gen, tierId, voiceId, 1000 - b * 5));
            }
            [result] = await Promise.all(batch);
          } else {
            result = await currentPromise;
          }
        } catch (err) {
          if (gen !== generation) return;
          onError(err);
          stop();
          return;
        }

        if (gen !== generation) return;
        if (!result || result.empty || result.pcm.length === 0) {
          cursor++;
          if (cursor >= items.length && nextItemsExhausted && scheduledNodes.size === 0) {
            setStatus('stopped');
            onDone();
          }
          continue;
        }

        if (result.rtf > 0) {
          metrics.lastRtf = result.rtf;
          onPerformance({ rtf: result.rtf, tierId, voiceId, durationSec: result.durationSec });
        }

        // Wait here BEFORE touching AudioContext if user paused while worker was finishing synthesis
        while (status === 'paused' && gen === generation) {
          if (audioCtx && audioCtx.state === 'running') {
            try {
              await audioCtx.suspend();
            } catch (_) {}
          }
          await new Promise((r) => setTimeout(r, 40));
        }
        if (gen !== generation) return;

        const ctx = ensureAudioContext();
        if (ctx.state !== 'running' && status !== 'paused') {
          try {
            await ctx.resume();
          } catch (_) {}
          if (status === 'paused' && ctx.state === 'running') {
            try {
              await ctx.suspend();
            } catch (_) {}
          } else if (ctx.state !== 'running' && status !== 'paused') {
            ttsLog('audio-ctx-state', ctx.state);
          }
        }
        while (status === 'paused' && gen === generation) {
          if (audioCtx && audioCtx.state === 'running') {
            try {
              await audioCtx.suspend();
            } catch (_) {}
          }
          await new Promise((r) => setTimeout(r, 40));
        }
        if (gen !== generation) return;

        const audioBuf = ctx.createBuffer(1, result.pcm.length, result.sampleRate);
        audioBuf.copyToChannel(result.pcm, 0);

        const source = ctx.createBufferSource();
        source.buffer = audioBuf;
        source.connect(ctx.destination);

        const now = ctx.currentTime;
        const isFirstNode = scheduledNodes.size === 0;
        const prevScheduledEndTime = scheduledEndTime;
        const startAt = isFirstNode
          ? now + 0.005
          : Math.max(now + 0.002, prevScheduledEndTime + interItemGapSec);
        // TRUE hardware audio clock dead-air silence (in ms) beyond the intentional 20ms breath!
        const deadAirSilenceMs =
          isFirstNode && prevScheduledEndTime === 0
            ? 0
            : Math.max(0, Number(((startAt - (prevScheduledEndTime + interItemGapSec)) * 1000).toFixed(2)));
        const endAt = startAt + audioBuf.duration;
        scheduledEndTime = endAt;
        if (deadAirSilenceMs >= 400) {
          ttsLog('stall', { ms: Math.round(deadAirSilenceMs), vid: items[cursor]?.vid || null });
          onPerformance({ stallMs: deadAirSilenceMs, generation: gen, tierId, voiceId });
        }

        const pcmStats = hashPcmAndRms(result.pcm);
        const itemIdx = cursor;
        const itemObj = items[itemIdx];
        const nodeRecord = { source, startAt, endAt, started: false };
        scheduledNodes.set(itemIdx, nodeRecord);

        if (status === 'loading') {
          setStatus('playing');
        }

        const fireStart = () => {
          if (gen !== generation || nodeRecord.started) return;
          nodeRecord.started = true;
          activeIndex = itemIdx;
          const startedPerf = performance.now();
          if (lastItemEndedPerfMs > 0) {
            const gapMs = Math.max(0, Number((startedPerf - lastItemEndedPerfMs).toFixed(2)));
            metrics.lastTransitionGapMs = gapMs;
            metrics.transitions.push({
              index: itemIdx,
              vid: itemObj?.vid || null,
              isContinuation: !!itemObj?.isContinuation,
              endedAtMs: lastItemEndedPerfMs,
              nextStartedAtMs: startedPerf,
              gapMs,
              deadAirSilenceMs,
            });
          }
          recordDebugPlayback({
            generation: gen,
            tierId: result.tierId || tierId,
            voiceId: result.voiceId || voiceId,
            vid: itemObj?.vid || null,
            itemId: itemObj?.id || String(itemIdx),
            sampleRate: result.sampleRate,
            durationSec: Number(audioBuf.duration.toFixed(2)),
            rms: pcmStats.rms,
            pcmHash: pcmStats.hash,
            audioContextState: ctx.state,
            startedAtMs: Math.round(startedPerf),
          });
          onItemStart(itemObj, itemIdx);
        };

        const delayMs = Math.max(0, (startAt - ctx.currentTime) * 1000);
        if (delayMs <= 12) {
          fireStart();
        } else {
          const timer = setTimeout(fireStart, delayMs);
          startTimers.set(itemIdx, timer);
        }

        source.onended = () => {
          if (gen !== generation) return;
          lastItemEndedPerfMs = performance.now();
          scheduledNodes.delete(itemIdx);
          synthPromises.delete(itemIdx);
          const tm = startTimers.get(itemIdx);
          if (tm) {
            clearTimeout(tm);
            startTimers.delete(itemIdx);
          }
          if (
            itemIdx >= items.length - 1 &&
            !nextItemsFetchPromise &&
            (nextItemsExhausted || typeof getNextItems !== 'function') &&
            scheduledNodes.size === 0
          ) {
            activeIndex = -1;
            setStatus('stopped');
            onDone();
          }
        };

        source.start(startAt);

        // Keep at most (effectiveLookahead + 1) AudioBuffers queued ahead in Web Audio so memory stays tiny
        while (scheduledNodes.size > effectiveLookahead + 1 && gen === generation) {
          await new Promise((r) => setTimeout(r, 60));
        }

        cursor++;
      }
  }

  // Tier 1 (Browser SpeechSynthesis) fallback runner
  async function playDeviceFrom(startIdx, gen) {
    if (typeof window === 'undefined' || !window.speechSynthesis) {
      onError(
        new Error('Standard browser speech (window.speechSynthesis) is not available in this browser.')
      );
      setStatus('stopped');
      return;
    }
    const voice =
      selectUsableEnglishVoice(window.speechSynthesis.getVoices()) || getDeviceVoice();
    if (!voice) {
      onError(
        new Error('No English system voice was provided by this browser for Standard Voice.')
      );
      setStatus('stopped');
      return;
    }

    window.speechSynthesis.cancel();
    setStatus('playing');

    const speakAt = async (idx) => {
      if (gen !== generation) return;
      if (idx >= items.length && !nextItemsExhausted && typeof getNextItems === 'function') {
        await maybeExtendTail(gen, 'device');
        if (gen !== generation) return;
      }
      if (idx >= items.length) {
        activeIndex = -1;
        setStatus('stopped');
        onDone();
        return;
      }
      const item = items[idx];
      const rawText = typeof item.getText === 'function' ? await item.getText() : item.text;
      if (gen !== generation) return;
      const cleanText = item.alreadySanitized
        ? String(rawText || '').trim()
        : sanitizeForSpeech(rawText, { neural: false });

      if (!cleanText) {
        speakAt(idx + 1);
        return;
      }

      activeIndex = idx;
      recordDebugPlayback({
        generation: gen,
        tierId: 'device',
        voiceId: voice.voiceURI || voice.name,
        vid: item?.vid || null,
        itemId: item?.id || String(idx),
        sampleRate: 0,
        durationSec: 0,
        rms: 1,
        pcmHash: 'device',
        audioContextState: 'speechSynthesis',
        startedAtMs: Math.round(performance.now()),
      });
      onItemStart(item, idx);

      const utt = new SpeechSynthesisUtterance(cleanText);
      utt.voice = voice;
      utt.rate = item.rate || Math.min(rate, 0.92);
      utt.onend = () => {
        if (gen !== generation || status !== 'playing') return;
        speakAt(idx + 1);
      };
      utt.onerror = (ev) => {
        if (gen !== generation || ev?.error === 'canceled' || ev?.error === 'interrupted') return;
        setStatus('stopped');
      };
      window.speechSynthesis.speak(utt);
    };

    speakAt(startIdx);
  }

  function playFrom(newItems, startIndex = 0, overrides = null) {
    generation++;
    const gen = generation;
    nextItemsFetchPromise = null;
    nextItemsExhausted = false;
    const rawList = Array.isArray(newItems) ? newItems.slice() : [];
    const idx = Math.max(0, Math.min(startIndex, rawList.length - 1));
    const tierId = overrides?.tierId || getTier() || 'device';
    const voiceId =
      tierId === 'device' ? null : overrides?.voiceId || getVoice(tierId);
    items = tierId === 'device' ? rawList : expandItemsForFastNeural(rawList, idx);
    activeIndex = idx;
    lastItemEndedPerfMs = 0;

    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    engine?.cancelAll?.(gen, { nextTierId: tierId, nextVoiceId: voiceId });
    clearNeuralNodes();

    if (items.length === 0) {
      setStatus('stopped');
      return;
    }

    if (tierId === 'device') {
      playDeviceFrom(idx, gen);
      return;
    }

    ttsLog('play', { tierId, voiceId, items: items.length, startIndex: idx });
    unlockAudio();
    setStatus('loading');
    pumpNeuralSchedule(idx, gen, tierId, voiceId);
  }

  function pause() {
    if (status !== 'playing' && status !== 'loading') return;
    const tierId = getTier() || 'device';
    if (tierId === 'device') {
      window.speechSynthesis?.pause();
      setStatus('paused');
      return;
    }
    // Set 'paused' synchronously first so no finishing worker resumes AudioContext, then suspend hardware clock
    setStatus('paused');
    for (const t of startTimers.values()) clearTimeout(t);
    startTimers.clear();
    if (audioCtx && audioCtx.state !== 'closed') {
      audioCtx.suspend().catch(() => {});
    }
  }

  function resume() {
    if (status !== 'paused') return;
    const tierId = getTier() || 'device';
    if (tierId === 'device') {
      if (window.speechSynthesis?.paused && window.speechSynthesis?.speaking) {
        window.speechSynthesis.resume();
        setStatus('playing');
      } else if (activeIndex >= 0 && activeIndex < items.length) {
        playFrom(items, activeIndex);
      }
      return;
    }

    if (audioCtx) {
      audioCtx
        .resume()
        .then(() => {
          if (audioCtx.state !== 'running') {
            ttsLog('audio-ctx-state', audioCtx.state);
          }
          // Re-arm start timers for any pre-scheduled future nodes
          const now = audioCtx.currentTime;
          for (const [itemIdx, rec] of scheduledNodes.entries()) {
            if (!rec.started) {
              const delayMs = Math.max(0, (rec.startAt - now) * 1000);
              const tm = setTimeout(() => {
                if (!rec.started && status === 'playing') {
                  rec.started = true;
                  activeIndex = itemIdx;
                  onItemStart(items[itemIdx], itemIdx);
                }
              }, delayMs);
              startTimers.set(itemIdx, tm);
            }
          }
        })
        .catch(() => {
          if (audioCtx) ttsLog('audio-ctx-state', audioCtx.state);
        });
    }
    setStatus('playing');
  }

  function stop() {
    generation++;
    nextItemsFetchPromise = null;
    nextItemsExhausted = false;
    if (typeof window !== 'undefined' && window.speechSynthesis) {
      window.speechSynthesis.cancel();
    }
    // Keep warm workers alive in RAM so resuming or picking another verse/voice never cold-recompiles ONNX!
    engine?.cancelAll?.(generation, { trimIdlePool: false });
    clearNeuralNodes();
    activeIndex = -1;
    lastItemEndedPerfMs = 0;
    setStatus('stopped');
  }

  function dispose() {
    stop();
    if (audioCtx) {
      audioCtx.close().catch(() => {});
      audioCtx = null;
    }
  }

  return {
    playFrom,
    unlockAudio,
    pause,
    resume,
    stop,
    dispose,
    get status() {
      return status;
    },
    get activeIndex() {
      return activeIndex;
    },
    metrics,
  };
}
