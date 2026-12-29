import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { spaceNestedQuotes, needsThinQuoteGap, computeVerseScrollTop, isPhoneLandscape, getHeaderClearance, findTopVisibleVerseId } from './speech_and_text.js';
import { useVoiceEngine } from './use_voice_engine.js';
import { VoicePicker } from './VoicePicker.jsx';

// Optional DB Strong's — classic <script> (not ES import; esm.sh/run breaks ./relative paths).
const {
  probeQueryApi,
  fetchVerseDetail,
  fetchStrongHits,
  fetchWordHits,
  resolveQueryApiBase,
  formatVerseRef: formatVerseRefRaw,
} = window.__DBR_STRONGs__ || {
  probeQueryApi: async () => null,
  fetchVerseDetail: async () => { throw new Error('strongs_optional.js not loaded'); },
  fetchStrongHits: async () => { throw new Error('strongs_optional.js not loaded'); },
  fetchWordHits: async () => { throw new Error('strongs_optional.js not loaded'); },
  resolveQueryApiBase: () => 'http://127.0.0.1:8765',
  formatVerseRef: (vid) => vid,
};
const formatVerseRef = (vid) => formatVerseRefRaw(vid, typeof BOOK_NAMES !== 'undefined' ? BOOK_NAMES : undefined);

/** --- CONFIGURATION & CONSTANTS --- **/
const IS_KIDS_MODE = new URLSearchParams(window.location.search).get('mode') === 'kids';
const IS_FL_EMBED = !IS_KIDS_MODE && typeof window !== 'undefined' && window !== window.parent && new URLSearchParams(window.location.search).has('fullverse');
const LS_PREFIX = IS_KIDS_MODE ? 'kids_' : '';
if (IS_FL_EMBED && typeof document !== 'undefined') {
  try {
    if (!document.getElementById('dbr-fl-tts-style')) {
      const st = document.createElement('style');
      st.id = 'dbr-fl-tts-style';
      st.textContent = '::highlight(dbr-fl-word){background-color:rgba(251,191,36,0.72);color:#1c1917;}';
      document.head.appendChild(st);
    }
  } catch (_) {}
}
if (IS_KIDS_MODE && typeof document !== 'undefined') {
  document.documentElement.classList.add('kids-mode');
  if (window !== window.parent) document.documentElement.classList.add('kids-embedded');
  if (!document.getElementById('dbr-kids-css')) {
    const kl = document.createElement('link');
    kl.id = 'dbr-kids-css';
    kl.rel = 'stylesheet';
    kl.href = 'kids.css?v=20261221_2';
    document.head.appendChild(kl);
  if (!document.getElementById('dbr-kids-bridge')) {
    const kb = document.createElement('script');
    kb.id = 'dbr-kids-bridge';
    kb.src = 'kids_bridge.js?v=20261125_143720';
    kb.defer = true;
    document.head.appendChild(kb);
  }
  }
}

const TRANSLATION_REGISTRY = {
  original: { source: 'original', label: (isHebrew) => `ORIGINAL ${isHebrew ? 'HEBREW' : 'GREEK'}`, isHebrewGreek: true },
  lsb: { idPrefix: '8011347e', altIds: ['8011347e1aa60e8a-01'], translationCode: 'LSB', label: 'LSB - Legacy Standard Bible', attribution: { text: '©', link: '#footer', title: 'View Copyright Information' } },
  kjv: { idPrefix: 'de4e12af', translationCode: 'KJV', label: 'KJV - King James Version' },
  lsv: { idPrefix: '06125ada', altIds: ['01b29f4b342acc35-01'], translationCode: 'LSV', label: 'LSV - Literal Standard Version', attribution: { text: '©', link: '#footer', title: 'View Copyright Information' } },
  web: { idPrefix: '9879dbb7', translationCode: 'WEB', label: 'WEB - World English Bible' },
        ylt: { idPrefix: 'ylt', translationCode: 'YLT', label: "YLT - Young's Literal Translation" },
  nlt: { idPrefix: 'd6e14a62', label: 'NLT - New Living Translation' }
};

const matchParallelTranslation = (parallel) => {
  if (!parallel) return null;
  const injected = String(parallel.translationCode || '').toLowerCase();
  if (injected && TRANSLATION_REGISTRY[injected] && !TRANSLATION_REGISTRY[injected].isHebrewGreek) return injected;
  const bibleId = parallel.bibleId || '';
  return Object.keys(TRANSLATION_REGISTRY).find((key) => {
    const config = TRANSLATION_REGISTRY[key];
    if (!config || config.isHebrewGreek) return false;
    if (config.translationCode && String(parallel.translationCode || '').toUpperCase() === config.translationCode) return true;
    if (config.idPrefix && bibleId.includes(config.idPrefix)) return true;
    if (config.altIds && config.altIds.some((id) => bibleId === id)) return true;
    return false;
  }) || null;
};

// Book order, names, and verse counts: bible_common.py → export_bible_meta.py → bible_meta.js
const _BIBLE_META = window.__BIBLE_META__;
if (!_BIBLE_META || !_BIBLE_META.verseCounts) {
  throw new Error('bible_meta.js missing or invalid. Run: python export_bible_meta.py');
}
const BOOK_NAMES = _BIBLE_META.bookNames;
const BIBLE_BOOK_ORDER = _BIBLE_META.bookOrder;
const VERSE_COUNTS = _BIBLE_META.verseCounts;
const BIBLE_BOOK_ORDER_MAP = new Map(BIBLE_BOOK_ORDER.map((b, i) => [b, i]));
const NT_BOOKS = new Set(_BIBLE_META.ntBooks);

const SECTION_THEMES = [
  { bg: 'bg-amber-600', shadow: 'shadow-amber-500/50', hover: 'hover:bg-amber-700', text: 'text-amber-600', ring: 'focus-visible:ring-amber-500' },
  { bg: 'bg-blue-600', shadow: 'shadow-blue-500/50', hover: 'hover:bg-blue-700', text: 'text-blue-600', ring: 'focus-visible:ring-blue-500' },
  { bg: 'bg-rose-600', shadow: 'shadow-rose-500/50', hover: 'hover:bg-rose-700', text: 'text-rose-600', ring: 'focus-visible:ring-rose-500' },
  { bg: 'bg-emerald-600', shadow: 'shadow-emerald-500/50', hover: 'hover:bg-emerald-700', text: 'text-emerald-600', ring: 'focus-visible:ring-emerald-500' }
];

const FOCAL_THEMES = [
  { bg: 'bg-amber-100', border: 'border-amber-500', ring: 'ring-amber-500/50', text: 'text-amber-700', linkHover: 'hover:text-amber-600', linkRing: 'focus-visible:ring-amber-500' },
  { bg: 'bg-blue-100', border: 'border-blue-500', ring: 'ring-blue-500/50', text: 'text-blue-700', linkHover: 'hover:text-blue-600', linkRing: 'focus-visible:ring-blue-500' },
  { bg: 'bg-rose-100', border: 'border-rose-500', ring: 'ring-rose-500/50', text: 'text-rose-700', linkHover: 'hover:text-rose-600', linkRing: 'focus-visible:ring-rose-500' },
  { bg: 'bg-emerald-100', border: 'border-emerald-500', ring: 'ring-emerald-500/50', text: 'text-emerald-700', linkHover: 'hover:text-emerald-600', linkRing: 'focus-visible:ring-emerald-500' }
];

/** --- AST RENDERER & TEXT EXTRACTOR --- **/
const extractText = (nodes) => {
    if (!nodes || !Array.isArray(nodes)) return '';
    let out = '';
    for (const n of nodes) {
        if (!n) continue;
        if (n.name === 'br') {
            if (out && !/\s$/.test(out)) out += ' ';
            continue;
        }
        const piece = n.type === 'text' ? (n.text || '') : extractText(n.items);
        if (!piece) continue;
        if (n.name === 'para' && out && !/\s$/.test(out) && !/^\s/.test(piece)) out += ' ';
        out += piece;
    }
    return out;
};

function normStrong(value) {
    const raw = String(value || '').trim().toUpperCase();
    const m = raw.match(/^([HG])0*(\d+)(.*)$/);
    if (!m) return raw;
    return m[1] + String(parseInt(m[2], 10)) + m[3];
}

// Digits only. G2424G is not G2424. Same rule as db/query/verify.py.
function plainStrong(value) {
    const raw = String(value || '').trim().toUpperCase();
    const m = raw.match(/^([HG])0*(\d+)$/);
    if (!m) return '';
    return m[1] + String(parseInt(m[2], 10));
}

function storedNumberMatch(token) {
    if (token && typeof token.number_match === 'boolean') return token.number_match;
    const notes = (token && token.step_notes) || [];
    if (notes.length !== 1) return null;
    const stored = String(token.strong || '').trim();
    const dstrong = String(notes[0].dstrong || '').trim();
    if (!stored && !dstrong) return null;
    const left = plainStrong(stored);
    const right = plainStrong(dstrong);
    if (left && right) return left === right;
    return stored.toUpperCase() === dstrong.toUpperCase();
}

function originalLetters(text) {
    let out = '';
    for (const ch of String(text || '').normalize('NFD')) {
        const c = ch.codePointAt(0);
        if (c >= 0x0300 && c <= 0x036F) continue;
        if (c >= 0x0591 && c <= 0x05C7) continue;
        if (c >= 0x05D0 && c <= 0x05EA) out += ch;
        else if (c === 0x03C2) out += '\u03C3';
        else if ((c >= 0x0370 && c <= 0x03FF) || (c >= 0x1F00 && c <= 0x1FFF)) out += ch.toLowerCase();
    }
    return out;
}

function isAttachedMark(ch) {
    const c = ch.codePointAt(0);
    return (c >= 0x0591 && c <= 0x05C7) || (c >= 0x0300 && c <= 0x036F);
}

function HighlightedText({ text, letters }) {
    if (!text) return null;
    if (!letters) return <>{text}</>;
    const parts = [];
    let buf = '';
    const flushWord = () => {
        if (!buf) return;
        if (originalLetters(buf) === letters) {
            parts.push(<span key={parts.length} className="rounded-sm bg-amber-300 text-stone-900">{buf}</span>);
        } else {
            parts.push(buf);
        }
        buf = '';
    };
    for (const ch of text) {
        if (originalLetters(ch) || (buf && isAttachedMark(ch))) buf += ch;
        else {
            flushWord();
            parts.push(ch);
        }
    }
    flushWord();
    return <>{parts}</>;
}

const RichTextNode = ({ node, markStrong, markLetters, inWord, isWeb }) => {
    if (!node) return null;
    if (node.type === 'text') {
        const text = isWeb ? spaceNestedQuotes(node.text) : node.text;
        if (inWord || !markLetters) return <>{text}</>;
        return <HighlightedText text={text} letters={markLetters} />;
    }

    const Tag = node.name === 'para' ? 'div' : 'span';
    const style = node.attrs?.style || '';
    const nodeStrong = normStrong(node.attrs?.strong);
    let marked = false;
    if (style === 'w') {
        if (markStrong && nodeStrong && nodeStrong === markStrong) marked = true;
        else if (!nodeStrong && markLetters && originalLetters(extractText(node.items)) === markLetters) marked = true;
    }

    let cls = '';
    if (['ide', 'id', 'h', 'toc1', 'toc2', 'toc3', 'rem'].includes(style)) return null;
    if (['q', 'q1', 'q2'].includes(style)) cls += ' ml-4 sm:ml-8 block';
    if (style === 'wj') cls += ' text-red-600';
    if (style === 'add') cls += ' italic opacity-80';
    if (style === 'nd') cls += ' font-bold uppercase tracking-wider text-[0.85em]';
    if (['s', 's1', 'd'].includes(style)) cls += ' font-bold mt-2 mb-1 block text-amber-900 text-sm md:text-lg tracking-wide uppercase';
    if (marked) cls += ' rounded-sm bg-amber-300 text-stone-900';

    const items = node.items || [];
    return (
        <Tag className={cls.trim() || undefined}>
            {items.map((child, i) => (
                <React.Fragment key={i}>
                    {isWeb && i > 0 && needsThinQuoteGap(items[i - 1], child) ? '\u2009' : null}
                    <RichTextNode node={child} markStrong={markStrong} markLetters={markLetters} inWord={inWord || style === 'w'} isWeb={isWeb} />
                </React.Fragment>
            ))}
        </Tag>
    );
};

function getBasePath() {
    // If serving from /GEN/1/ -> Go up two levels
    if (window.location.pathname.match(/\/([A-Z0-9]{3})\/(\d+)(\/|\/index\.html)?$/)) {
        return '../../';
    }
    return '';
}

const STATIC_CACHE = 'dbr-data-v1';
function canonicalCacheUrl(url) {
  try {
    const u = new URL(url, window.location.href);
    return u.origin + u.pathname;
  } catch (_) {
    return url;
  }
}

function daysListedForChapter(chapterDays, book, chapter) {
  const bookDays = chapterDays && chapterDays[book];
  if (!bookDays || typeof bookDays !== "object") return [];
  const chapterKey = String(chapter);
  const parsed = parseInt(chapterKey, 10);
  const raw = bookDays[chapterKey] || (Number.isFinite(parsed) ? bookDays[String(parsed)] : null);
  if (!Array.isArray(raw)) return [];
  return raw.filter((day) => typeof day === "string" && /^\d{4}$/.test(day));
}

async function fetchStaticJson(url, opts = {}) {
  const { cacheOnly = false, timeoutMs = 6000, bypassCache = false } = opts;
  const cacheKey = canonicalCacheUrl(url);
  const isSameOrigin = (() => {
    try { return new URL(cacheKey).origin === window.location.origin; } catch (_) { return false; }
  })();

  // One online self-heal path. Skip the Cache API so a stale day map cannot answer the retry.
  if (bypassCache) {
    if (navigator.onLine === false) return null;
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = setTimeout(() => { try { ctrl && ctrl.abort(); } catch (_) {} }, timeoutMs);
    try {
      const res = await fetch(cacheKey, {
        cache: "reload",
        signal: ctrl ? ctrl.signal : undefined,
      });
      if (res && res.ok) {
        if (window.caches) {
          try {
            const cache = await caches.open(STATIC_CACHE);
            await cache.put(cacheKey, res.clone());
          } catch (_) {}
        }
        return res;
      }
    } catch (_) {
    } finally {
      clearTimeout(timer);
    }
    return null;
  }

  if (window.caches) {
    try {
      const cache = await caches.open(STATIC_CACHE);
      const cached = (await cache.match(cacheKey)) || (await cache.match(url));
      if (cached) {
        if (!cacheOnly && navigator.onLine !== false) {
          const bgCtrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
          const bgTimer = setTimeout(() => { try { bgCtrl && bgCtrl.abort(); } catch (_) {} }, 5000);
          fetch(cacheKey, {
            cache: 'no-cache',
            headers: isSameOrigin ? { 'x-dbr-revalidate': '1' } : undefined,
            signal: bgCtrl ? bgCtrl.signal : undefined,
          })
            .then(async (fresh) => {
              if (fresh && fresh.ok) {
                try { await cache.put(cacheKey, fresh.clone()); } catch (_) {}
              }
            })
            .catch(() => {})
            .finally(() => clearTimeout(bgTimer));
        }
        return cached;
      }
    } catch (_) {}
  }

  if (cacheOnly || navigator.onLine === false) return null;

  const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = setTimeout(() => { try { ctrl && ctrl.abort(); } catch (_) {} }, timeoutMs);
  try {
    const res = await fetch(cacheKey, {
      cache: 'no-cache',
      signal: ctrl ? ctrl.signal : undefined,
    });
    if (res && res.ok) {
      if (window.caches) {
        try {
          const cache = await caches.open(STATIC_CACHE);
          await cache.put(cacheKey, res.clone());
        } catch (_) {}
      }
      return res;
    }
  } catch (_) {
  } finally {
    clearTimeout(timer);
  }

  if (window.caches) {
    try {
      const cache = await caches.open(STATIC_CACHE);
      const fallback = (await cache.match(cacheKey)) || (await cache.match(url));
      if (fallback) return fallback;
    } catch (_) {}
  }
  return null;
}

async function loadDailyBread(dateFolder, opts = {}) {
  const basePath = getBasePath();
  const url = `${basePath}data/${dateFolder}/canonical_map.json`;
  const res = await fetchStaticJson(url, opts);

  if (!res || !res.ok) throw new Error(`Manifest for folder ${dateFolder} not found.`);
  const canonicalMap = await res.json();
  const vids = Object.keys(canonicalMap);
  const availableKeys = vids.length > 0 ? Object.keys(canonicalMap[vids[0]].verses).filter(k => k !== 'HEB') : [];

  return { verseMap: canonicalMap, availableTranslations: availableKeys, label: "" };
}

function getSectionIndex(vid) {
    if (!vid) return -1;
    const book = vid.substring(0, 3);
    if (book === 'PSA') return 2;
    if (book === 'PRO') return 3;
    return NT_BOOKS.has(book) ? 1 : 0;
}

// --- COMPONENTS ---

function CopyButton({ text, reference, version, ...props }) {
    const [status, setStatus] = useState('idle');
    useEffect(() => { setStatus('idle'); }, [text, reference]);
    const handleCopy = async (e) => {
        e.stopPropagation();
        if (!navigator.clipboard) return;
        try {
            setStatus('copying');
            await navigator.clipboard.writeText(`${text}\n— ${reference} (${version})`);
            setStatus('copied');
            setTimeout(() => setStatus('idle'), 2000);
        } catch (err) { setStatus('idle'); }
    };
    return (
        <button {...props} onClick={handleCopy} type="button" className="ml-1 p-1 rounded hover:bg-black/5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 print:hidden" aria-label={status === 'copied' ? "Copied" : "Copy verse"} title={status === 'copied' ? "Copied!" : `Copy ${version}`}>
            {status === 'copied' ? <svg className="h-3 w-3 text-green-600" fill="currentColor" viewBox="0 0 20 20"><path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" /></svg> : <svg className="h-3 w-3 text-stone-400 hover:text-stone-900 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 5H6a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2v-1M8 5a2 2 0 002 2h2a2 2 0 002-2M8 5a2 2 0 012-2h2a2 2 0 012 2m0 0h2a2 2 0 012 2v3m2 4H10m0 0l3-3m-3 3l3 3" /></svg>}
        </button>
    );
}

function BookmarkButton({ onBookmark, ...props }) {
    return (
        <button {...props} onClick={(e) => { e.stopPropagation(); onBookmark(); }} type="button" className="ml-1 p-1 rounded hover:bg-black/5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 print:hidden" aria-label="Bookmark verse" title="Bookmark verse">
            <svg className="h-3 w-3 text-stone-400 hover:text-stone-900 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 5a2 2 0 012-2h10a2 2 0 012 2v16l-7-3.5L5 21V5z" /></svg>
        </button>
    );
}

/** Word study control — only when local query API is available. */
function StrongsButton({ onOpen, ...props }) {
    return (
        <button
            {...props}
            type="button"
            onClick={(e) => { e.stopPropagation(); onOpen(); }}
            className="ml-1 p-1 rounded hover:bg-black/5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 print:hidden"
            aria-label="Word study — original words and Strong's numbers"
            title="Word study"
        >
            <span className="text-[8px] md:text-[9px] font-black tracking-tighter text-amber-700/80 hover:text-amber-800">Aa</span>
        </button>
    );
}

/**
 * Word study sheet: interactive original words (hover highlight, click to find other uses).
 * Results only after a word is chosen. Static JSON remains primary for the reader.
 */
function StrongsPanel({ verseId, apiBase, onClose, onJumpVerse, onMarkWord, preferredTranslation, verseMap, groupedVids }) {
    const [status, setStatus] = useState('loading');
    const [error, setError] = useState(null);
    const [payload, setPayload] = useState(null);
    const [hoverKey, setHoverKey] = useState(null);
    const [selected, setSelected] = useState(null);
    const [placeLists, setPlaceLists] = useState([]);
    const [hitTexts, setHitTexts] = useState({});
    const [strongLoading, setStrongLoading] = useState(false);
    const panelRef = useRef(null);

    useEffect(() => {
        let cancelled = false;
        onMarkWord?.(null);
        setStatus('loading');
        setError(null);
        setPayload(null);
        setSelected(null);
        setPlaceLists([]);
        setHoverKey(null);
        (async () => {
            try {
                const data = await fetchVerseDetail(verseId, apiBase);
                if (!cancelled) { setPayload(data); setStatus('ready'); }
            } catch (e) {
                if (!cancelled) { setError(e.message || String(e)); setStatus('error'); }
            }
        })();
        return () => { cancelled = true; };
    }, [verseId, apiBase, onMarkWord]);

    useEffect(() => {
        const onKey = (e) => {
            if (e.key === 'Escape') {
                if (selected) { setSelected(null); setPlaceLists([]); onMarkWord?.(null); }
                else onClose();
            }
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose, onMarkWord, selected]);

    useEffect(() => {
        try { panelRef.current?.focus(); } catch (_) { /* ignore */ }
    }, [verseId]);

    const loadStrong = useCallback(async (token) => {
        if (!token) return;
        setSelected({ ...token });
        onMarkWord?.(token);
        const key = (window.__DBR_STRONGs__ && window.__DBR_STRONGs__.wordKey(token)) || '';
        if (!key || !apiBase) {
            setStrongLoading(false);
            setPlaceLists([]);
            return;
        }
        setStrongLoading(true);
        setPlaceLists([]);
        try {
            const hits = await fetchWordHits(token, apiBase, 12);
            setPlaceLists([{ id: key, label: 'word', ...hits }]);
        } catch (e) {
            setPlaceLists([{ id: key, label: 'word', error: e.message || String(e) }]);
        } finally {
            setStrongLoading(false);
        }
    }, [apiBase, onMarkWord]);

    const tokens = payload?.original?.tokens || [];
    const withStrong = tokens.some((t) => t.strong);
    const isHeb = (payload?.original?.language || '') === 'hebrew';
    const source = preferredTranslation || '';
    const group = (groupedVids && groupedVids.find((g) => g.includes(verseId))) || [verseId];
    const englishBody = group
        .map((vid) => {
            const block = verseMap?.[vid];
            if (!block) return '';
            if (block.verses) {
                const dataSrc = !source || source === 'original' ? 'HEB' : String(source).toUpperCase();
                return extractText(block.verses[dataSrc] || []);
            }
            const text = block[source]?.text;
            return Array.isArray(text) ? text.join(' ') : (text || '');
        })
        .filter(Boolean)
        .join(' ');
    const humanRef = formatVerseRef(verseId);
    const focalCode = String(source || '').toUpperCase();

    // Hit sentences follow the Focal slot only. Static packs store the LSB
    // verse on focal_text and the KJV verse on compare_text; those fields are
    // used only when that translation is the one in the Focal slot.
    const storedFocalSentence = (hit) => {
        if (!hit || !focalCode || focalCode === 'ORIGINAL' || focalCode === 'HEB') return '';
        const block = verseMap?.[hit.verse_id];
        if (block?.verses) {
            const fromReader = extractText(block.verses[focalCode] || []);
            if (fromReader) return fromReader;
        } else if (block) {
            const raw = block[source]?.text || block[focalCode]?.text || block[focalCode.toLowerCase()]?.text;
            const fromReader = Array.isArray(raw) ? raw.join(' ') : (raw || '');
            if (fromReader) return fromReader;
        }
        if (focalCode === 'LSB' && hit.focal_text) return hit.focal_text;
        if (focalCode === 'KJV' && hit.compare_text) return hit.compare_text;
        if (focalCode === 'LSV' && (hit.lsv || hit.snippet)) return hit.lsv || hit.snippet;
        const tr = hit.translations;
        if (tr) return tr[focalCode] || tr[focalCode.toLowerCase()] || '';
        return '';
    };

    useEffect(() => {
        const hits = (placeLists || []).flatMap((list) => list.hits || []);
        if (!hits.length) {
            setHitTexts({});
            return;
        }
        let cancelled = false;
        const next = {};
        const missing = [];
        hits.forEach((h) => {
            const inline = storedFocalSentence(h);
            if (inline) next[h.verse_id] = inline;
            else if (h.verse_id) missing.push(h.verse_id);
        });
        setHitTexts(next);
        if (!missing.length || !apiBase || !focalCode) return undefined;
        (async () => {
            const extra = {};
            await Promise.all(missing.map(async (vid) => {
                try {
                    const row = await fetchVerseDetail(vid, apiBase);
                    const tr = row?.translations || {};
                    extra[vid] = tr[focalCode] || tr[focalCode.toLowerCase()] || '';
                } catch (_) {
                    extra[vid] = '';
                }
            }));
            if (!cancelled) setHitTexts((prev) => ({ ...prev, ...extra }));
        })();
        return () => { cancelled = true; };
    }, [placeLists, source, apiBase, verseMap, focalCode]);

    return (
        <div ref={panelRef} role="dialog" aria-modal="false" aria-label={`Word study for ${humanRef}`} tabIndex={-1} className="fixed bottom-0 inset-x-0 z-[60] print:hidden outline-none">
            <div className="max-w-7xl mx-auto px-2 pb-2 md:pb-3">
                <div className="bg-white border border-stone-200 shadow-2xl rounded-t-xl md:rounded-xl max-h-[48vh] md:max-h-[52vh] flex flex-col overflow-hidden">
                    <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-stone-100 bg-stone-50 shrink-0">
                        <div className="min-w-0">
                            <div className="text-[10px] uppercase font-bold tracking-wide text-stone-400">Word study</div>
                            <div className="text-sm font-serif font-bold truncate text-stone-900">{humanRef}</div>
                        </div>
                        <button type="button" onClick={onClose} className="shrink-0 px-2.5 py-1 text-[11px] font-semibold text-stone-600 hover:text-stone-900 border border-stone-200 rounded-md bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500" aria-label="Done">Done</button>
                    </div>
                    <div className="overflow-y-auto p-3 md:p-4 space-y-3 text-stone-800">
                        {englishBody && <p className="text-sm md:text-base font-serif text-stone-800 leading-snug">{focalCode === 'WEB' ? spaceNestedQuotes(englishBody) : englishBody}</p>}
                        {status === 'loading' && <p className="text-sm text-stone-500 font-serif italic">Loading…</p>}
                        {status === 'error' && <p className="text-sm text-red-600">Word study is unavailable right now.</p>}
                        {status === 'ready' && (
                            <>
                                {tokens.length === 0 ? (
                                    <p className="text-sm text-stone-500">No original-language words are stored for this verse.</p>
                                ) : (
                                    <div>
                                        {withStrong && (
                                            <p className="text-[11px] text-stone-400 mb-2">Hover a word to highlight · click a word to read the notes on it</p>
                                        )}
                                        <p
                                            className={`text-lg md:text-2xl leading-relaxed ${isHeb ? 'hebrew' : 'greek'}`}
                                            dir={isHeb ? 'rtl' : 'ltr'}
                                            style={{ textAlign: isHeb ? 'right' : 'left', unicodeBidi: 'isolate' }}
                                        >
                                            {tokens.map((t, i) => {
                                                const openable = !!(t.surface && String(t.surface).trim());
                                                const key = `${t.order}-${t.strong || ''}-${i}`;
                                                const isHover = hoverKey === key;
                                                const isSel = selected && selected.order === t.order && selected.strong === t.strong;
                                                const tip = `${t.surface} · notes on this word`;
                                                const Tag = openable ? 'button' : 'span';
                                                return (
                                                    <React.Fragment key={key}>
                                                        {i > 0 && !isHeb && ' '}
                                                        <Tag
                                                            type={openable ? 'button' : undefined}
                                                            onClick={(e) => { if (!openable) return; e.stopPropagation(); loadStrong(t); }}
                                                            onMouseEnter={() => setHoverKey(key)}
                                                            onMouseLeave={() => setHoverKey(null)}
                                                            onFocus={() => setHoverKey(key)}
                                                            onBlur={() => setHoverKey(null)}
                                                            title={tip}
                                                            aria-label={tip}
                                                            className={`inline rounded-sm px-0.5 transition-colors duration-100 align-baseline ${
                                                                openable ? 'cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500' : 'cursor-default'
                                                            } ${
                                                                isSel ? 'bg-amber-300 text-stone-900 ring-1 ring-amber-500'
                                                                : isHover && openable ? 'bg-amber-200 text-stone-900'
                                                                : openable ? 'hover:bg-amber-100' : ''
                                                            }`}
                                                            style={{ unicodeBidi: 'isolate' }}
                                                        >
                                                            {t.surface}
                                                        </Tag>
                                                    </React.Fragment>
                                                );
                                            })}
                                        </p>
                                        {!withStrong && (
                                            <p className="text-[11px] text-stone-400 mt-2">Word numbers are not available for these original words.</p>
                                        )}
                                    </div>
                                )}
                                {selected && (
                                    <div className="border-t border-stone-100 pt-3 mt-1">
                                        <p className="mb-2 text-sm leading-snug text-stone-800" dir="ltr">
                                            <span className={`text-base ${isHeb ? 'hebrew' : 'greek'}`} dir={isHeb ? 'rtl' : 'ltr'} style={{ unicodeBidi: 'isolate' }}>{selected.surface}</span>
                                            {selected.transliteration && (
                                                <span className="text-xs text-stone-500"> {selected.transliteration}</span>
                                            )}
                                            {selected.step_english && (
                                                <span>
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    {selected.step_english}
                                                    <span className="ml-1 text-[10px] font-normal text-stone-400">(STEPBible contextual English)</span>
                                                </span>
                                            )}
                                            {selected.lemma && originalLetters(selected.lemma) && (
                                                <span>
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    <span className={isHeb ? 'hebrew' : 'greek'} dir={isHeb ? 'rtl' : 'ltr'} style={{ unicodeBidi: 'isolate' }}>{selected.lemma}</span>
                                                    <span className="ml-1 text-[10px] font-normal text-stone-400">(lemma)</span>
                                                </span>
                                            )}
                                            {selected.lexicon_gloss && (
                                                <span>
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    {selected.lexicon_gloss}
                                                    <span className="ml-1 text-[10px] font-normal text-stone-400">{storedNumberMatch(selected) === false ? '(TBESG gloss of the stored number)' : '(TBESG lexicon gloss)'}</span>
                                                </span>
                                            )}
                                            {(selected.step_notes || []).length > 0 && (
                                                <span className="text-[11px] font-normal text-stone-500" title={(selected.step_notes || []).map((note) => note.file).filter(Boolean).join(' · ')}>
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    {(selected.step_notes || []).map((note, noteIndex) => (
                                                        <span key={`${note.source}-${noteIndex}`}>
                                                            {noteIndex > 0 && ' · '}
                                                            {note.source}
                                                            {note.dstrong ? ` · dStrong ${note.dstrong}` : ''}
                                                            {note.sstrong ? ` · sStrong ${note.sstrong}` : ''}
                                                            {note.alt ? ` · Alt ${note.alt}` : ''}
                                                        </span>
                                                    ))}
                                                    {selected.strong ? ` · stored ${selected.strong}${storedNumberMatch(selected) === true ? ' matches dStrong' : storedNumberMatch(selected) === false ? ' does not match dStrong' : ''}` : ''}
                                                </span>
                                            )}
                                            {selected.strong && !(selected.step_notes && selected.step_notes.length) && (
                                                <span className="text-[11px] font-normal text-stone-500">
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    Stored {selected.strong} · no STEPBible row is linked to this word
                                                </span>
                                            )}
                                            {!selected.strong && !(selected.step_notes && selected.step_notes.length) && (
                                                <span className="text-[11px] font-normal text-stone-500">
                                                    <span className="mx-1.5 text-stone-300">|</span>
                                                    No number is stored on this word, and no STEPBible row is linked
                                                </span>
                                            )}
                                        </p>
                                        {strongLoading && <p className="text-sm text-stone-500">Finding places…</p>}
                                        {placeLists.map((list) => {
                                            const hits = list.hits || [];
                                            const show = !list.error && Number(list.total_verses) > 0 && hits.length > 0;
                                            if (!list.error && !show) return null;
                                            return (
                                                <div key={`${list.label}-${list.id}`}>
                                                    {list.error && <p className="text-sm text-red-600">Could not search {list.id} right now.</p>}
                                                    {show && (
                                                        <>
                                                            <p className="text-[11px] leading-snug text-stone-500">
                                                                {list.total_verses.toLocaleString()} place{list.total_verses === 1 ? '' : 's'} this word appears:
                                                            </p>
                                                            <ul className="space-y-2 max-h-36 overflow-y-auto">
                                                                {hits.map((h) => (
                                                                    <li key={`${list.id}-${h.verse_id}-${h.surface}`} className="text-sm leading-snug">
                                                                        <button type="button" className="font-serif font-bold text-amber-900 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded text-left" onClick={() => onJumpVerse?.(h.verse_id)}>
                                                                            {h.surface && <span className={h.language === 'hebrew' ? 'hebrew' : 'greek'} dir={h.language === 'hebrew' ? 'rtl' : 'ltr'}>{h.surface}</span>}
                                                                            {h.surface ? ' · ' : ''}
                                                                            {formatVerseRef(h.verse_id)}
                                                                        </button>
                                                                        {hitTexts[h.verse_id] && <span className="block text-stone-600 pl-0.5 line-clamp-2 font-serif">{focalCode === 'WEB' ? spaceNestedQuotes(hitTexts[h.verse_id]) : hitTexts[h.verse_id]}</span>}
                                                                    </li>
                                                                ))}
                                                            </ul>
                                                        </>
                                                    )}
                                                </div>
                                            );
                                        })}
                                    </div>
                                )}
                            </>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}

const VerseGroup = React.memo(({ group, verseMap, dynamicSlots, isActive, isDimmed, isPlaying, onBookmark, onOpenStrongs, strongsAvailable, markStrong, markLetters }) => {
    const vid = group[0];
    const block = verseMap[vid];
    if (!block) return null;

    const book = vid.substring(0, 3);
    const sectionIndex = getSectionIndex(vid);
    const focalTheme = FOCAL_THEMES[sectionIndex] || FOCAL_THEMES[0];
    const isHebrew = !NT_BOOKS.has(book);

    const handleVerseClick = () => {
        if (isPlaying || window.getSelection()?.toString().length > 0) return;
        const el = document.getElementById(`verse-${vid}`);
        if (el) {
            const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
            window.dispatchEvent(new CustomEvent('scrolllock'));
            window.scrollTo({ top: computeVerseScrollTop(el, offset), behavior: 'smooth' });
            window.dispatchEvent(new CustomEvent('verseclicked', { detail: { vid } }));
        }
    };

    const renderSlot = (slotConfig, isFocal, slotName) => {
        if (!slotConfig || !slotConfig.source) return null;
        
        const dataSrc = slotConfig.source === 'original' ? 'HEB' : slotConfig.source.toUpperCase();
        
        const headingNodes = block.headings[dataSrc] || [];
        const verseNodes = block.verses[dataSrc] || [];
        if (!headingNodes.length && !verseNodes.length) return null;

        const textStr = extractText(verseNodes);
        
        // Calculate transparent, localized reference labels
        const [b, c, v] = vid.split('.');
        const chapter = parseInt(c);
        const verse = parseInt(v);


        // 1. Calculate default English baseline
 
        let displayLabel = `${BOOK_NAMES[b] || b} ${c}:${v}`;

        // 2. Dynamically override label using actual AST data for 100% transparency
        if (verseNodes.length > 0 || headingNodes.length > 0) {
            const renderedVids = new Set();
            const extractVids = (nodes) => {
                if (!nodes || !Array.isArray(nodes)) return;
                nodes.forEach(n => {
                    if (n?.type === 'text' && n?.attrs?.verseId) {
                        renderedVids.add(n.attrs.verseId);
                    }
                    if (n?.items) extractVids(n.items);
                });
            };
            
            // Extract from both headings (e.g., Psalm titles) and verses
            extractVids(headingNodes); 
            extractVids(verseNodes);

            if (renderedVids.size > 0) {
                const vidsArr = Array.from(renderedVids);
                // Sort by chapter/verse to ensure chronological labeling
                vidsArr.sort((x, y) => {
                    const [, cx, vx] = x.split('.').map(Number);
                    const [, cy, vy] = y.split('.').map(Number);
                    return cx !== cy ? cx - cy : vx - vy;
                });

                const first = vidsArr[0].split('.');
                const last = vidsArr[vidsArr.length - 1].split('.');
                const bName = BOOK_NAMES[first[0]] || first[0];
                
                if (vidsArr.length === 1) {
                    displayLabel = `${bName} ${first[1]}:${first[2]}`;
                } else if (first[1] === last[1]) {
                    displayLabel = `${bName} ${first[1]}:${first[2]}-${last[2]}`; // e.g. Psalms 40:1-2
                } else {
                    displayLabel = `${bName} ${first[1]}:${first[2]} - ${last[1]}:${last[2]}`; // Cross-chapter spans
                }
            }
        }

        let bgClass = "";
        let textClass = "";
        let colorClass = "";

        if (slotName === 'top') {
            bgClass = isActive ? 'bg-stone-900 border-amber-600 shadow-md' : 'bg-stone-50/50 border-stone-100';
            textClass = slotConfig.isHebrewGreek ? (isHebrew ? 'hebrew text-[16px] md:text-2xl text-right dbr-slot-top-text' : 'greek text-base md:text-xl text-left dbr-slot-top-text') : 'text-lg md:text-3xl font-serif italic leading-tight dbr-slot-top-text';
            colorClass = isActive ? 'text-white' : 'text-stone-500';
        } else if (slotName === 'middle') {
            bgClass = isActive ? 'bg-stone-200 shadow-lg border-stone-800 ring-1 ring-stone-800/50' : 'bg-white/40 border-transparent opacity-80';
            textClass = 'text-lg md:text-3xl font-serif italic leading-tight tracking-tighter dbr-slot-middle-text';
            colorClass = isActive ? 'text-stone-900 font-bold' : 'text-stone-500';
        } else if (slotName === 'bottom') {
            bgClass = isActive ? `${focalTheme.bg} shadow-xl ${focalTheme.border} ring-1 ${focalTheme.ring}` : 'bg-white/40 border-transparent opacity-80';
            textClass = 'text-lg md:text-5xl font-serif font-black leading-[1.1] tracking-tight dbr-slot-bottom-text';
            colorClass = isActive ? 'text-black' : 'text-stone-500';
        }

        // Securely define the color based on slot position and active state
        let headingColor = isActive 
            ? (slotName === 'top' ? 'text-stone-300' : 'text-stone-700') 
            : 'text-stone-400';

        // Apply specific typography without overwriting the color
        let headingClass = slotConfig.isHebrewGreek 
            ? `mb-1 ${colorClass} ${isHebrew ? 'hebrew text-[16px] md:text-2xl text-right' : 'greek text-base md:text-xl text-left'}`
            : `text-xs md:text-sm font-serif italic mb-0.5 opacity-90 ${colorClass}`;

        return (
            <div data-slot={slotName} className={`px-2 py-1 md:px-3 md:py-1.5 rounded-lg transition-all duration-300 border-b-2 ${bgClass}`}>
                <div className="flex justify-between items-center mb-0.5">
                    <span className={`text-[7px] md:text-[10px] font-black uppercase mb-0.5 block ${isActive && slotName !== 'top' ? focalTheme.text : 'text-stone-400'}`}>
                        {typeof slotConfig.label === 'function' ? slotConfig.label(isHebrew) : slotConfig.label}
                        {slotConfig.attribution && (
                            <a href={slotConfig.attribution.link} className={`inline-block ml-1 transition-transform duration-200 hover:scale-150 active:scale-150 ${focalTheme.linkHover} cursor-pointer focus:outline-none focus-visible:ring-2 ${focalTheme.linkRing} rounded-sm`} title={slotConfig.attribution.title}>{slotConfig.attribution.text}</a>
                        )}
                    </span>
                    <div className={`flex items-center gap-1 text-[7px] md:text-[10px] font-black uppercase mb-0.5 ${isActive && slotName !== 'top' ? focalTheme.text : 'text-stone-400'}`}>
                        <span>{displayLabel}</span>
                        {!isPlaying && (
                            <div className="flex items-center opacity-100">
                                <CopyButton text={textStr} reference={displayLabel} version={dataSrc + ((slotConfig.source === 'lsv' || slotConfig.source === 'lsb') ? '©' : '')} tabIndex={isActive?0:-1} aria-hidden={!isActive} />
                                {slotName === 'bottom' && (
                                    <>
                                        <BookmarkButton onBookmark={() => onBookmark(vid)} tabIndex={isActive?0:-1} aria-hidden={!isActive} />
                                        {strongsAvailable && onOpenStrongs && (
                                            <StrongsButton onOpen={() => onOpenStrongs(vid)} tabIndex={isActive?0:-1} aria-hidden={!isActive} />
                                        )}
                                    </>
                                )}
                            </div>
                        )}
                    </div>
                </div>
                {headingNodes.length > 0 && (
                    <div className={headingClass} style={{ direction: dataSrc === 'HEB' && isHebrew ? 'rtl' : 'ltr' }}>
                        {headingNodes.map((n, i) => <RichTextNode key={`h-${i}`} node={n} markStrong={slotName === 'top' ? markStrong : null} markLetters={slotName === 'top' ? markLetters : null} isWeb={dataSrc === 'WEB'} />)}
                    </div>
                )}
                <div className={`${textClass}`} style={{ direction: dataSrc === 'HEB' && isHebrew ? 'rtl' : 'ltr' }}>
                    <div className={colorClass}>
                        {verseNodes.map((n, i) => <RichTextNode key={`v-${i}`} node={n} markStrong={slotName === 'top' ? markStrong : null} markLetters={slotName === 'top' ? markLetters : null} isWeb={dataSrc === 'WEB'} />)}
                    </div>
                </div>
            </div>
        );
    };

    return (
        <div id={`verse-${vid}`} onClick={handleVerseClick} className={`verse-block group transition-all duration-700 scroll-mt-12 md:scroll-mt-14 ${isDimmed ? 'opacity-10 grayscale' : 'opacity-100'} ${!isPlaying ? 'cursor-pointer' : ''}`}>
            <div className={`flex flex-col gap-1 transition-all duration-500 ${isActive ? 'scale-[1.01]' : 'scale-100'}`}>
                {renderSlot(dynamicSlots.top, false, 'top')}
                {renderSlot(dynamicSlots.middle, false, 'middle')}
                {renderSlot(dynamicSlots.bottom, true, 'bottom')}
            </div>
        </div>
    );
});

function Loader() {
  return (
  <div role="status" aria-live="polite" className="flex flex-col items-center justify-center py-20 md:py-32">
    <div className="w-8 h-8 border-2 border-stone-200 border-t-stone-800 rounded-full animate-spin mb-4"></div>
    <p className="text-stone-500 font-serif italic text-xs uppercase tracking-widest">Loading Bible Index</p>
  </div>
  );
}

// --- BOOKMARKS DIALOG ---
const BOOKMARK_COLORS = [
    { bg: 'bg-red-500', hover: 'hover:bg-red-600', ring: 'focus:ring-red-500', name: 'Red' },
    { bg: 'bg-orange-500', hover: 'hover:bg-orange-600', ring: 'focus:ring-orange-500', name: 'Orange' },
    { bg: 'bg-amber-500', hover: 'hover:bg-amber-600', ring: 'focus:ring-amber-500', name: 'Yellow' },
    { bg: 'bg-green-500', hover: 'hover:bg-green-600', ring: 'focus:ring-green-500', name: 'Green' },
    { bg: 'bg-blue-500', hover: 'hover:bg-blue-600', ring: 'focus:ring-blue-500', name: 'Blue' },
    { bg: 'bg-indigo-500', hover: 'hover:bg-indigo-600', ring: 'focus:ring-indigo-500', name: 'Indigo' },
    { bg: 'bg-purple-500', hover: 'hover:bg-purple-600', ring: 'focus:ring-purple-500', name: 'Purple' },
    { bg: 'bg-pink-500', hover: 'hover:bg-pink-600', ring: 'focus:ring-pink-500', name: 'Pink' },
    { bg: 'bg-stone-500', hover: 'hover:bg-stone-600', ring: 'focus:ring-stone-500', name: 'Stone' }
];

function BookmarkDialog({ isOpen, onClose, onSave, bookmarks, targetVid }) {
    const [selectedSlot, setSelectedSlot] = useState(1);
    const [selectedColor, setSelectedColor] = useState(BOOKMARK_COLORS[0]);

    useEffect(() => {
        if (isOpen) {
            // Find first empty slot or default to 1
            const firstEmpty = [1, 2, 3, 4, 5].find(slot => !bookmarks[slot]);
            const slotToSelect = firstEmpty || 1;
            setSelectedSlot(slotToSelect);

            // If slot has an existing bookmark, pre-select its color
            if (bookmarks[slotToSelect]) {
                const existingColor = BOOKMARK_COLORS.find(c => c.bg === bookmarks[slotToSelect].color.bg);
                if (existingColor) setSelectedColor(existingColor);
            }
        }
    }, [isOpen, bookmarks]);

    if (!isOpen) return null;

    const handleSave = () => {
        onSave(selectedSlot, targetVid, selectedColor);
        onClose();
    };

    const handleClear = () => {
        onSave(selectedSlot, null, null);
        onClose();
    };

    return (
        <div className="fixed inset-0 z-[100] bg-stone-50 md:bg-black/60 md:backdrop-blur-sm flex items-center justify-center p-4">
            <div className="bg-white rounded-xl shadow-2xl border border-stone-200 w-full max-w-md overflow-hidden">
                <div className="flex items-center justify-between px-4 py-3 border-b border-stone-200 bg-stone-50">
                    <h3 className="font-serif font-black uppercase text-stone-800 tracking-tight text-lg">Bookmark Verse</h3>
                    <button onClick={onClose} aria-label="Close Bookmark Dialog" className="p-1 text-stone-500 hover:text-stone-800 hover:bg-stone-200 rounded focus:outline-none focus:ring-2 focus:ring-amber-500">
                        <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" /></svg>
                    </button>
                </div>

                <div className="p-4 space-y-6">
                    <div>
                        <label className="block text-xs font-bold text-stone-500 uppercase tracking-widest mb-2">Select Slot (1-5)</label>
                        <div className="flex gap-2 justify-between">
                            {[1, 2, 3, 4, 5].map(slot => {
                                const isOccupied = !!bookmarks[slot];
                                const isSelected = selectedSlot === slot;
                                const slotColor = isOccupied ? bookmarks[slot].color.bg : 'bg-stone-200';

                                return (
                                    <button
                                        key={slot}
                                        onClick={() => {
                                            setSelectedSlot(slot);
                                            if (bookmarks[slot]) {
                                                const c = BOOKMARK_COLORS.find(col => col.bg === bookmarks[slot].color.bg);
                                                if (c) setSelectedColor(c);
                                            }
                                        }}
                                        className={`w-12 h-12 rounded-full flex items-center justify-center text-lg font-black transition-all transform hover:scale-105 focus:outline-none focus:ring-4 focus:ring-amber-500/50 ${isSelected ? 'ring-4 ring-amber-500 shadow-md scale-110' : 'ring-1 ring-stone-300'} ${isOccupied ? 'text-white ' + slotColor : 'text-stone-400 bg-stone-100 hover:bg-stone-200'}`}
                                    >
                                        {slot}
                                    </button>
                                );
                            })}
                        </div>
                        {bookmarks[selectedSlot] && (
                            <p className="mt-2 text-xs text-amber-600 font-bold uppercase tracking-tight">
                                Warning: This will overwrite the existing bookmark.
                            </p>
                        )}
                    </div>

                    <div>
                        <label className="block text-xs font-bold text-stone-500 uppercase tracking-widest mb-2">Select Color</label>
                        <div className="grid grid-cols-5 gap-2">
                            {BOOKMARK_COLORS.map(color => (
                                <button
                                    key={color.name}
                                    onClick={() => setSelectedColor(color)}
                                    className={`w-10 h-10 rounded-full ${color.bg} ${color.hover} transition-all transform hover:scale-110 focus:outline-none focus:ring-4 ${color.ring} ${selectedColor.name === color.name ? 'ring-4 ring-stone-800 shadow-lg scale-110' : 'shadow-sm'}`}
                                    aria-label={`Select color ${color.name}`}
                                    title={color.name}
                                />
                            ))}
                        </div>
                    </div>
                </div>

                <div className="px-4 py-3 border-t border-stone-200 bg-stone-50 flex justify-between">
                    {bookmarks[selectedSlot] ? (
                        <button onClick={handleClear} aria-label="Clear bookmark slot" className="px-4 py-2 text-xs font-bold uppercase tracking-widest text-red-600 hover:bg-red-50 rounded transition-colors focus:outline-none focus:ring-2 focus:ring-red-500">
                            Clear Slot
                        </button>
                    ) : (
                        <div></div>
                    )}
                    <button onClick={handleSave} aria-label="Save bookmark" className="px-6 py-2 bg-stone-900 hover:bg-black text-white text-xs font-bold uppercase tracking-widest rounded transition-colors focus:outline-none focus:ring-2 focus:ring-stone-900 shadow-md">
                        Save Bookmark
                    </button>
                </div>
            </div>
        </div>
    );
}

// --- MAIN APP (Bible Browser) ---

function FoundationsLibraryLink() {
  return (
    <a href="/fl/" className="dbr-fl-link" aria-label="Foundations Library" title="Foundations Library">
      <span className="dbr-fl-wide">Foundations Library ↗</span>
      <span className="dbr-fl-mid">Foundations ↗</span>
      <span className="dbr-fl-narrow">FL ↗</span>
    </a>
  );
}

function ScrollToTop() {
  const [show, setShow] = useState(false);

  useEffect(() => {
    let ticking = false;
    const handleScroll = () => {
      if (!ticking) {
        window.requestAnimationFrame(() => {
          setShow(window.scrollY > 400);
          ticking = false;
        });
        ticking = true;
      }
    };
    window.addEventListener('scroll', handleScroll, { passive: true });
    return () => window.removeEventListener('scroll', handleScroll);
  }, []);

  const scrollToTop = () => {
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  return (
    <button
      type="button"
      onClick={scrollToTop}
      aria-label="Scroll to top"
      title="Scroll to top"
      style={{ position: 'absolute', right: '4px', bottom: '4px', zIndex: 10 }}
      className={`w-6 h-6 flex items-center justify-center rounded-full bg-stone-900/85 text-white shadow transition-opacity duration-200 hover:bg-amber-600 focus:outline-none focus:ring-2 focus:ring-amber-500 print:hidden ${show ? 'opacity-100' : 'opacity-0 pointer-events-none'}`}
    >
      <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" style={{ width: '14px', height: '14px', display: 'block' }} fill="none" viewBox="0 0 24 24" stroke="currentColor">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 10l7-7m0 0l7 7m-7-7v18" />
      </svg>
    </button>
  );
}

// --- BIBLE BROWSE DIALOG ---
function BibleBrowseDialog({ isOpen, onClose, index, availableBooks, onSelect, initialStep = 'testament', initialTestament = null, initialBook = null, initialChapter = null }) {
    const [step, setStep] = useState(initialStep);
    const [testament, setTestament] = useState(initialTestament);
    const [book, setBook] = useState(initialBook);
    const [chapter, setChapter] = useState(initialChapter);
    const [sortDesc, setSortDesc] = useState(false);
    const [chunkIndex, setChunkIndex] = useState(0);

    // Reset when opened
    useEffect(() => {
        if (isOpen) {
            setStep(initialStep);
            setTestament(initialTestament);
            setBook(initialBook);
            setChapter(initialChapter);
            setSortDesc(false);
            setChunkIndex(0);
        }
    }, [isOpen, initialStep, initialTestament, initialBook, initialChapter]);

    if (!isOpen) return null;

    const CHUNK_SIZE = 50;

    const handleBack = () => {
        if (step === 'verse') { setStep('chapter'); setChunkIndex(0); }
        else if (step === 'chapter') { setStep('book'); setChunkIndex(0); }
        else if (step === 'book') setStep('testament');
    };

    const handleTestamentSelect = (t) => { setTestament(t); setStep('book'); setSortDesc(false); };
    const handleBookSelect = (b) => { setBook(b); setStep('chapter'); setChunkIndex(0); };
    const handleChapterSelect = (c) => { setChapter(c); setStep('verse'); setChunkIndex(0); };
    const handleVerseSelect = (v) => { onSelect(book, chapter, v); onClose(); };

    // Data Preparation
    const OT_BOOKS = BIBLE_BOOK_ORDER.slice(0, 39);
    const NT_BOOKS = BIBLE_BOOK_ORDER.slice(39);

    let displayBooks = [];
    if (step === 'book') {
        displayBooks = testament === 'OT' ? OT_BOOKS : NT_BOOKS;
        if (sortDesc) {
            displayBooks = [...displayBooks].sort((a, b) => BOOK_NAMES[a].localeCompare(BOOK_NAMES[b]));
        }
    }

    let chunks = [];
    let currentItems = [];

    if (step === 'chapter' && book) {
        // Independent of reading plan, use VERSE_COUNTS length for chapter count
        const totalChapters = VERSE_COUNTS[book] ? VERSE_COUNTS[book].length : 1;
        const chapters = Array.from({ length: totalChapters }, (_, i) => i + 1);
        for (let i = 0; i < chapters.length; i += CHUNK_SIZE) {
            chunks.push(chapters.slice(i, i + CHUNK_SIZE));
        }
        currentItems = chunks[chunkIndex] || [];
    }

    if (step === 'verse' && book && chapter) {
        // Source of truth for verses
        const totalVerses = (VERSE_COUNTS[book] && VERSE_COUNTS[book][chapter - 1]) || 1;
        const verses = Array.from({ length: totalVerses }, (_, i) => i + 1);
        for (let i = 0; i < verses.length; i += CHUNK_SIZE) {
            chunks.push(verses.slice(i, i + CHUNK_SIZE));
        }
        currentItems = chunks[chunkIndex] || [];
    }

    return (
        <div className="fixed inset-0 z-[100] bg-stone-50 flex flex-col md:items-center md:justify-center md:bg-black/60 md:backdrop-blur-sm md:p-4 transition-opacity">
            <div className="flex-1 w-full bg-stone-50 flex flex-col md:max-w-2xl md:h-[85vh] md:rounded-xl md:shadow-2xl overflow-hidden border border-stone-200">

                {/* Ultra-Dense Header */}
                <div className="flex-none bg-white border-b border-stone-300 shadow-sm z-20 sticky top-0">
                    <div className="flex items-center justify-between px-2 py-1.5 h-12">
                        {/* Left: Back & Breadcrumb */}
                        <div className="flex items-center gap-2 overflow-hidden flex-1">
                            {step !== 'testament' && (
                                <button onClick={handleBack} className="p-1.5 text-stone-600 hover:bg-stone-100 rounded focus:outline-none focus:ring-2 focus:ring-amber-500 shrink-0" aria-label="Back">
                                    <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M15 19l-7-7 7-7" /></svg>
                                </button>
                            )}
                            <div className="font-serif font-black uppercase text-stone-800 tracking-tight truncate text-sm sm:text-base leading-none flex items-center gap-1">
                                {step === 'testament' && "Browse Bible"}
                                {step === 'book' && `${testament === 'OT' ? 'Old' : 'New'} Testament`}
                                {step === 'chapter' && `${BOOK_NAMES[book]}`}
                                {step === 'verse' && (
                                    <>
                                        <span>{BOOK_NAMES[book]} {chapter}</span>
                                        <span className="text-stone-400">:</span>
                                    </>
                                )}
                            </div>
                        </div>

                        {/* Right: Controls */}
                        <div className="flex items-center gap-1 shrink-0">
                            {step === 'book' && (
                                <button onClick={() => setSortDesc(!sortDesc)} className="flex items-center gap-1 text-stone-600 font-bold text-[10px] uppercase bg-stone-100 hover:bg-stone-200 px-2 py-1.5 rounded transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500 mr-1 border border-stone-200">
                                    {sortDesc ? 'A-Z' : '#'}
                                    {sortDesc ? (
                                        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 4h13M3 8h9m-9 4h6m4 0l4-4m0 0l4 4m-4-4v12" /></svg>
                                    ) : (
                                        <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M3 4h13M3 8h9m-9 4h9m5-4v12m0 0l-4-4m4 4l4-4" /></svg>
                                    )}
                                </button>
                            )}
                            <button onClick={onClose} className="p-1.5 text-stone-500 hover:text-stone-800 hover:bg-stone-100 rounded focus:outline-none focus:ring-2 focus:ring-amber-500" aria-label="Close dialog">
                                <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" /></svg>
                            </button>
                        </div>
                    </div>

                    {/* Tight Chunk Selectors (Only if needed) */}
                    {(step === 'chapter' || step === 'verse') && chunks.length > 1 && (
                        <div className="flex flex-nowrap overflow-x-auto gap-1 px-2 pb-1.5 no-scrollbar bg-stone-50 border-t border-stone-200 pt-1">
                            {chunks.map((chunk, idx) => (
                                <button key={idx} onClick={() => setChunkIndex(idx)} className={`px-3 py-1 text-[11px] font-black tracking-tight whitespace-nowrap rounded-sm transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500 border ${chunkIndex === idx ? 'bg-amber-600 text-white border-amber-700 shadow-inner' : 'bg-white text-stone-600 border-stone-300 hover:bg-stone-100'}`}>
                                    {`${chunk[0]}-${chunk[chunk.length-1]}`}
                                </button>
                            ))}
                        </div>
                    )}
                </div>

                {/* Main Content Scroll Area */}
                <div className="flex-1 overflow-y-auto p-2 bg-stone-100">

                    {step === 'testament' && (
                        <div className="flex flex-col gap-3 h-full justify-center px-4 py-8">
                            <button onClick={() => handleTestamentSelect('OT')} aria-label="Select Old Testament" className="flex-1 min-h-[140px] max-h-[200px] bg-white border-2 border-stone-300 rounded-xl flex flex-col items-center justify-center gap-1 shadow-sm hover:border-amber-500 hover:bg-amber-50 transition-all focus:outline-none focus:ring-4 focus:ring-amber-500/50">
                                <span className="text-4xl sm:text-5xl font-serif font-black uppercase text-stone-800 tracking-tighter">Old</span>
                                <span className="text-xl sm:text-2xl font-serif italic text-stone-500">Testament</span>
                            </button>
                            <button onClick={() => handleTestamentSelect('NT')} aria-label="Select New Testament" className="flex-1 min-h-[140px] max-h-[200px] bg-white border-2 border-stone-300 rounded-xl flex flex-col items-center justify-center gap-1 shadow-sm hover:border-blue-500 hover:bg-blue-50 transition-all focus:outline-none focus:ring-4 focus:ring-blue-500/50">
                                <span className="text-4xl sm:text-5xl font-serif font-black uppercase text-stone-800 tracking-tighter">New</span>
                                <span className="text-xl sm:text-2xl font-serif italic text-stone-500">Testament</span>
                            </button>
                        </div>
                    )}

                    {step === 'book' && (
                        <div className="grid grid-cols-4 sm:grid-cols-5 gap-1.5 sm:gap-2 content-start">
                            {displayBooks.map(b => (
                                <button key={b} onClick={() => handleBookSelect(b)} className="bg-white border border-stone-300 rounded p-1.5 flex flex-col items-center justify-center shadow-sm hover:border-amber-500 hover:bg-amber-50 transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500 min-h-[64px]">
                                    <span className="text-lg sm:text-xl font-black text-stone-900 uppercase leading-none">{b}</span>
                                    <span className="text-[9px] sm:text-[10px] text-stone-500 truncate w-full text-center mt-1 leading-none">{BOOK_NAMES[b]}</span>
                                </button>
                            ))}
                        </div>
                    )}

                    {(step === 'chapter' || step === 'verse') && (
                        <div className="grid grid-cols-5 sm:grid-cols-7 gap-1.5 sm:gap-2 content-start pb-8">
                            {currentItems.map(item => (
                                <button key={item} onClick={() => step === 'chapter' ? handleChapterSelect(item) : handleVerseSelect(item)} className="bg-white border border-stone-300 rounded shadow-sm hover:border-amber-500 hover:bg-amber-50 transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500 flex items-center justify-center aspect-square text-lg sm:text-xl font-black text-stone-800 leading-none">
                                    {item}
                                </button>
                            ))}
                        </div>
                    )}

                </div>
            </div>
        </div>
    );
}

// --- END BIBLE BROWSE DIALOG ---

function App() {

  const [index, setIndex] = useState(null); // { GEN: { 1: [days], ... }, ... }
  const [availableBooks, setAvailableBooks] = useState([]);

  const [selectedBook, setSelectedBook] = useState(null);
  const [selectedChapter, setSelectedChapter] = useState(null);
  const selectedBookRef = useRef(selectedBook);
  const selectedChapterRef = useRef(selectedChapter);
  useEffect(() => {
    selectedBookRef.current = selectedBook;
    selectedChapterRef.current = selectedChapter;
  }, [selectedBook, selectedChapter]);
  const indexRef = useRef(index);
  const availableBooksRef = useRef(availableBooks);
  useEffect(() => {
    indexRef.current = index;
    availableBooksRef.current = availableBooks;
  }, [index, availableBooks]);
  // Preloaded chapter data cache (`${book}.${chapter}` -> { finalMap, filteredVids, keysArr })
  // Enables zero-pause chapter transitions during continuous Bible audio reading!
  const preloadedChaptersRef = useRef(new Map());
  const continuousChapterSwitchRef = useRef(false);

  // Data for View
  const [verseMap, setVerseMap] = useState(null);
  const [sortedVids, setSortedVids] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retryTick, setRetryTick] = useState(0);
  const [isBrowseOpen, setIsBrowseOpen] = useState(false);

  // Navigation Dialog State
  const [browseInitialStep, setBrowseInitialStep] = useState('testament');
  const [browseInitialTestament, setBrowseInitialTestament] = useState(null);
  const [browseInitialBook, setBrowseInitialBook] = useState(null);
  const [browseInitialChapter, setBrowseInitialChapter] = useState(null);

  // Translation State
  const initialPrefs = useMemo(() => {
      try {
          const saved = localStorage.getItem(`${LS_PREFIX}biblical_reading_state`);
          if (saved) return JSON.parse(saved);
      } catch (e) { console.warn(e); }
      return {};
  }, []);

  const [availableTranslations, setAvailableTranslations] = useState([]);
  const [focalTranslation, setFocalTranslation] = useState(IS_KIDS_MODE ? 'web' : (initialPrefs.focal || 'lsb'));
  const [compareTranslation, setCompareTranslation] = useState(initialPrefs.compare || 'kjv');
  const compareTranslationRef = useRef(compareTranslation);
  useEffect(() => { compareTranslationRef.current = compareTranslation; }, [compareTranslation]);
  const flTempFocalActiveRef = useRef(false);
  const flSavedFocalRef = useRef(null);

  // Sync preferences so bible.html and index.html share the same configuration
  // (Skip writing localStorage while an FL embedded temporary TTS focal override is active)
  useEffect(() => {
      if (IS_FL_EMBED && flTempFocalActiveRef.current) return;
      if (focalTranslation || compareTranslation) {
          try {
              const saved = JSON.parse(localStorage.getItem(`${LS_PREFIX}biblical_reading_state`) || '{}');
              if (focalTranslation) saved.focal = focalTranslation;
              if (compareTranslation) saved.compare = compareTranslation;
              localStorage.setItem(`${LS_PREFIX}biblical_reading_state`, JSON.stringify(saved));
          } catch (e) {}
      }
  }, [focalTranslation, compareTranslation]);

  const [isCompareOpen, setIsCompareOpen] = useState(false);
  const [isFocalOpen, setIsFocalOpen] = useState(false);
  const readingsRef = useRef([]);
  // One cache-bypass retry per book/chapter navigation. Cleared when the selection changes.
  const chapterHealSeenRef = useRef("");
  const chapterHealNavRef = useRef("");
  const chapterDayOverrideRef = useRef(null);

  // Playback
  const [playbackVerseId, setPlaybackVerseId] = useState(null);
  const playbackVerseIdRef = useRef(playbackVerseId);
  useEffect(() => { playbackVerseIdRef.current = playbackVerseId; }, [playbackVerseId]);
  const [flSpeechVerseId, setFlSpeechVerseId] = useState(null);
  const flSpeechVerseIdRef = useRef(flSpeechVerseId);
  useEffect(() => { flSpeechVerseIdRef.current = flSpeechVerseId; }, [flSpeechVerseId]);
  const flWordAnimRef = useRef({ raf: 0, paused: false, elapsedMs: 0, lastTs: 0, words: [], ranges: [], totalMs: 0, activeIdx: -1 });
  const flPendingWordRef = useRef(null);
  const [activeVerseId, setActiveVerseId] = useState(null);
  const [activeVerseRange, setActiveVerseRange] = useState(null); // { book, chapter, start, end }
  const activeVerseIdRef = useRef(activeVerseId);
  useEffect(() => { activeVerseIdRef.current = activeVerseId; }, [activeVerseId]);
  const userMovedWhilePausedRef = useRef(false);
  const pausedScrollYRef = useRef(0);

  // Track scroll lock across hook remounts
  const isScrollLockedRef = useRef(false);
  const isNavigatingRef = useRef(false);
  const navigationTimeoutRef = useRef(null);
  const scrollLockTimeoutRef = useRef(null);

  const scrollVerseIntoReadingView = useCallback((vid) => {
    if (!vid || IS_FL_EMBED) return;
    const doScroll = (behavior) => {
      const el = document.getElementById(`verse-${vid}`);
      if (!el) return;
      const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
      const targetY = computeVerseScrollTop(el, offset);
      isNavigatingRef.current = true;
      if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
      navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 900);
      window.scrollTo({ top: targetY, behavior });
    };
    doScroll('smooth');
    if (IS_KIDS_MODE) {
      requestAnimationFrame(() => {
        const el = document.getElementById(`verse-${vid}`);
        if (!el) return;
        const offset = getHeaderClearance(60);
        const rect = el.getBoundingClientRect();
        const ftr = document.getElementById('footer') || document.querySelector('footer');
        const safeBottom = ftr ? ftr.getBoundingClientRect().top : window.innerHeight;
        if (rect.top < offset - 6 || rect.top > safeBottom - 36) {
          doScroll('smooth');
        }
      });
    }
  }, []);

  useEffect(() => {
    if (IS_FL_EMBED) return undefined;
    const onOrientationChange = () => {
      if (!isPhoneLandscape()) return;
      const vid = playbackVerseIdRef.current || activeVerseIdRef.current;
      if (!vid) return;
      setTimeout(() => {
        if (isPhoneLandscape()) scrollVerseIntoReadingView(vid);
      }, 150);
    };
    window.addEventListener('orientationchange', onOrientationChange);
    return () => window.removeEventListener('orientationchange', onOrientationChange);
  }, [scrollVerseIntoReadingView]);

  const focalTranslationRef = useRef(focalTranslation);
  useEffect(() => {
    focalTranslationRef.current = focalTranslation;
  }, [focalTranslation]);

  const fetchChapterData = useCallback(async (targetBook, targetChapter) => {
    const cacheKey = `${targetBook}.${targetChapter}`;
    if (preloadedChaptersRef.current.has(cacheKey)) {
      return preloadedChaptersRef.current.get(cacheKey);
    }
    const idxObj = indexRef.current;
    if (!idxObj || !idxObj[targetBook] || !idxObj[targetBook][targetChapter]) return null;
    const initialDays = new Set(idxObj[targetBook][targetChapter] || []);
    const daysToLoad = new Set(initialDays);
    const readingDays = readingsRef.current;
    readingDays.forEach((reading, i) => {
      if (!initialDays.has(reading.day)) return;
      if (i > 0) daysToLoad.add(readingDays[i - 1].day);
      if (i + 1 < readingDays.length) daysToLoad.add(readingDays[i + 1].day);
    });
    const dayList = Array.from(daysToLoad);
    if (!dayList.length) return null;

    const settled = await Promise.allSettled(
      dayList.map((d) => loadDailyBread(d, { timeoutMs: 7000 }))
    );
    const mergedMap = {};
    const keys = new Set();
    settled.forEach((res) => {
      if (res.status === 'fulfilled' && res.value?.verseMap) {
        Object.entries(res.value.verseMap).forEach(([vid, incoming]) => {
          mergedMap[vid] = incoming;
        });
        (res.value.availableTranslations || []).forEach((k) => keys.add(k));
      }
    });
    const prefix = `${targetBook}.${targetChapter}.`;
    const filteredVids = Object.keys(mergedMap).filter((v) => v.startsWith(prefix));
    if (!filteredVids.length) return null;
    filteredVids.sort((a, b) => parseInt(a.split('.')[2], 10) - parseInt(b.split('.')[2], 10));
    const finalMap = {};
    filteredVids.forEach((v) => {
      finalMap[v] = mergedMap[v];
    });
    const pack = { finalMap, filteredVids, keysArr: Array.from(keys) };
    preloadedChaptersRef.current.set(cacheKey, pack);
    if (preloadedChaptersRef.current.size > 6) {
      const oldest = preloadedChaptersRef.current.keys().next().value;
      preloadedChaptersRef.current.delete(oldest);
    }
    return pack;
  }, []);

  const getNextChapterSpeechItems = useCallback(async (lastItem) => {
    const baseVid = lastItem?.vid || playbackVerseIdRef.current || activeVerseIdRef.current;
    if (!baseVid) return null;
    const [curBook, curChStr] = String(baseVid).split('.');
    const books = availableBooksRef.current;
    if (!curBook || !curChStr || !books.length) return null;

    const bookIdx = books.indexOf(curBook);
    if (bookIdx === -1) return null;
    const curCh = parseInt(curChStr, 10);
    const maxCh = VERSE_COUNTS[curBook] ? VERSE_COUNTS[curBook].length : curCh;

    let nextBook = curBook;
    let nextCh = curCh + 1;
    if (nextCh > maxCh) {
      if (bookIdx + 1 >= books.length) {
        return null; // Reached the end of Revelation 22
      }
      nextBook = books[bookIdx + 1];
      nextCh = 1;
    }

    const pack = await fetchChapterData(nextBook, String(nextCh));
    if (!pack || !pack.filteredVids.length) return null;

    const focal = IS_KIDS_MODE ? 'web' : (focalTranslationRef.current || 'lsb');
    const src = focal === 'original' ? 'HEB' : String(focal).toUpperCase();
    const out = [];
    let addedIntro = false;

    for (const vid of pack.filteredVids) {
      const block = pack.finalMap[vid];
      const rawText = block?.verses?.[src] ? extractText(block.verses[src]).trim() : '';
      if (!rawText) continue;
      if (!addedIntro) {
        const engVid = block?.displayVid || vid;
        const [bCode, cNum] = engVid.split('.');
        const bName = BOOK_NAMES[bCode] || bCode;
        out.push({
          id: `intro-${vid}`,
          vid,
          isIntro: true,
          text: `${bName} chapter ${cNum}`,
        });
        addedIntro = true;
      }
      out.push({ id: `verse-${vid}`, vid, text: rawText });
    }
    return out.length > 0 ? out : null;
  }, [fetchChapterData]);

  const handleVerseSpeechStart = useCallback((leaderVid) => {
    const changed = playbackVerseIdRef.current !== leaderVid;
    setPlaybackVerseId(leaderVid);
    setActiveVerseId(leaderVid);
    if (leaderVid) {
      const [vBook, vCh] = String(leaderVid).split('.');
      if (
        vBook &&
        vCh &&
        (vBook !== selectedBookRef.current || String(vCh) !== String(selectedChapterRef.current))
      ) {
        // Continuous cross-chapter transition: swap view cleanly without stopping voiceEngine!
        continuousChapterSwitchRef.current = true;
        selectedBookRef.current = vBook;
        selectedChapterRef.current = String(vCh);
        setSelectedBook(vBook);
        setSelectedChapter(String(vCh));
        window.scrollTo({ top: 0, behavior: 'auto' });
        return;
      }
    }
    if (changed) {
      scrollVerseIntoReadingView(leaderVid);
    }
  }, [scrollVerseIntoReadingView]);

  const handleSpeechPlaybackEnd = useCallback(() => {
    // Keep activeVerseId locked to the final verse that just finished so IntersectionObserver never snaps backward
    if (playbackVerseIdRef.current) {
      setActiveVerseId(playbackVerseIdRef.current);
      isNavigatingRef.current = true;
      if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
      navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 900);
    }
    setPlaybackVerseId(null);
    userMovedWhilePausedRef.current = false;
  }, []);

  const voiceEngine = useVoiceEngine({
    onVerseStart: handleVerseSpeechStart,
    onPlaybackEnd: handleSpeechPlaybackEnd,
    getNextItems: getNextChapterSpeechItems,
    disabled: IS_FL_EMBED,
  });
  const { playbackStatus, canListen } = voiceEngine;

  // Persistence: Scroll Target
  const [targetScrollVerse, setTargetScrollVerse] = useState(null);

  // Bookmarks State
  const [bookmarks, setBookmarks] = useState({});
  const [bookmarkDialogTarget, setBookmarkDialogTarget] = useState(null);

  // Optional Strong's (feature-detect local query API). Null base ⇒ UI hidden.
  const [queryApiBase, setQueryApiBase] = useState(null);
  const [strongsVerseId, setStrongsVerseId] = useState(null);
  const [studiedMark, setStudiedMark] = useState(null);
  const strongsAnchorVid = useRef(null);
  const strongsJumpVid = useRef(null);
  const onMarkWord = useCallback((token) => {
    if (!token) { setStudiedMark(null); return; }
    const strong = token.strong ? normStrong(token.strong) : '';
    setStudiedMark({ strong, letters: originalLetters(token.surface || '') });
  }, []);
  const openStrongs = useCallback((vid) => {
    if (!vid) return;
    strongsAnchorVid.current = activeVerseIdRef.current;
    strongsJumpVid.current = null;
    setStrongsVerseId(vid);
  }, []);
  const closeStrongs = useCallback(() => {
    strongsAnchorVid.current = null;
    strongsJumpVid.current = null;
    setStrongsVerseId(null);
    setStudiedMark(null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    const refreshWordStudy = async () => {
      if (navigator.onLine === false) {
        if (!cancelled) setQueryApiBase(null);
        return;
      }
      const base = await probeQueryApi(resolveQueryApiBase());
      if (!cancelled) setQueryApiBase(base);
    };
    const handleOffline = () => {
      if (!cancelled) {
        setQueryApiBase(null);
        closeStrongs();
      }
    };
    refreshWordStudy();
    window.addEventListener('online', refreshWordStudy);
    window.addEventListener('offline', handleOffline);
    return () => {
      cancelled = true;
      window.removeEventListener('online', refreshWordStudy);
      window.removeEventListener('offline', handleOffline);
    };
  }, []);

  useEffect(() => {
    if (!error) return;
    const onReconnect = () => setRetryTick((t) => t + 1);
    window.addEventListener('online', onReconnect);
    return () => window.removeEventListener('online', onReconnect);
  }, [error]);

  useEffect(() => {
    if (playbackStatus === 'playing') {
      setStrongsVerseId(null);
      setStudiedMark(null);
    }
  }, [playbackStatus]);

  // Follow the reading when the reader moves. A hit click sets strongsJumpVid
  // so the page moves and this study stays.
  useEffect(() => {
    if (!strongsVerseId || !activeVerseId) return;
    if (activeVerseId === strongsJumpVid.current) return;
    if (activeVerseId === strongsAnchorVid.current) return;
    strongsAnchorVid.current = activeVerseId;
    strongsJumpVid.current = null;
    if (activeVerseId !== strongsVerseId) setStrongsVerseId(activeVerseId);
  }, [activeVerseId, strongsVerseId]);

  // Load bookmarks on mount
  useEffect(() => {
      try {
          const saved = localStorage.getItem(`${LS_PREFIX}bible_browser_bookmarks`);
          if (saved) setBookmarks(JSON.parse(saved));
      } catch (e) { console.warn("Failed to load bookmarks", e); }
  }, []);

  const handleSaveBookmark = (slot, vid, color) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const newBookmarks = { ...bookmarks };
      if (!vid) {
          delete newBookmarks[slot];
      } else {
          newBookmarks[slot] = { vid, color };
      }
      setBookmarks(newBookmarks);
      localStorage.setItem(`${LS_PREFIX}bible_browser_bookmarks`, JSON.stringify(newBookmarks));
  };

  const handleNavigateToBookmark = (vid) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const parts = vid.split('.');
      if (parts.length === 3) {
          setSelectedBook(parts[0]);
          setSelectedChapter(parts[1]);
          setTargetScrollVerse(vid);
      }
  };

  // 1. Build Index on Mount
  useEffect(() => {
    const initIndex = async () => {
        try {
            const basePath = getBasePath();
            const res = await fetchStaticJson(`${basePath}data/readings.json`);
            if (!res || !res.ok) throw new Error(`Failed to load readings.json`);
            const readings = await res.json();
            readingsRef.current = readings;
            console.log("Loaded readings:", readings.length);

            const newIndex = {};
            const books = new Set();

            const chapterDaysRes = await fetchStaticJson(`${basePath}data/chapter_days.json`);
            if (chapterDaysRes && chapterDaysRes.ok) {
                const chapterDays = await chapterDaysRes.json();
                Object.entries(chapterDays).forEach(([book, chs]) => {
                    books.add(book);
                    if (!newIndex[book]) newIndex[book] = {};
                    Object.entries(chs).forEach(([ch, days]) => {
                        newIndex[book][ch] = Array.isArray(days) ? days.slice() : [];
                    });
                });
            }

            readings.forEach(day => {
                if (!day.api_format) return;
                const ranges = day.api_format.split(',');
                ranges.forEach(range => {
                    const subRanges = range.split(';');
                    subRanges.forEach(part => {
                        // GEN.1.1-GEN.1.31
                        const [start, end] = part.split('-');
                        if (!end) return; // Guard against malformed ranges
                        const [sBook, sCh] = start.split('.');
                        const [eBook, eCh] = end.split('.');

                        const sBookIdx = BIBLE_BOOK_ORDER_MAP.get(sBook);
                        const eBookIdx = BIBLE_BOOK_ORDER_MAP.get(eBook);

                        if (sBookIdx === undefined || eBookIdx === undefined) {
                            console.warn("Unknown book code:", sBook, eBook);
                            return;
                        }

                        // Iterate Books
                        for (let bIdx = sBookIdx; bIdx <= eBookIdx; bIdx++) {
                            const book = BIBLE_BOOK_ORDER[bIdx];
                            books.add(book);
                            if (!newIndex[book]) newIndex[book] = {};

                            const isStartBook = (bIdx === sBookIdx);
                            const isEndBook = (bIdx === eBookIdx);

                            // Chapter Logic (Heuristic for sparse data)
                            // If same book range: iterate chapters sCh to eCh
                            if (isStartBook && isEndBook) {
                                for (let c = parseInt(sCh); c <= parseInt(eCh); c++) {
                                    if (!newIndex[book][c]) newIndex[book][c] = [];
                                    if (!newIndex[book][c].includes(day.day)) newIndex[book][c].push(day.day);
                                }
                            } else if (isStartBook) {
                                // Cross book: Add from start chapter to end of book
                                const startC = parseInt(sCh);
                                const maxC = VERSE_COUNTS[book] ? VERSE_COUNTS[book].length : startC;
                                for (let c = startC; c <= maxC; c++) {
                                    if (!newIndex[book][c]) newIndex[book][c] = [];
                                    if (!newIndex[book][c].includes(day.day)) newIndex[book][c].push(day.day);
                                }
                            } else if (isEndBook) {
                                // Cross book: Add from chapter 1 to end chapter
                                const endC = parseInt(eCh);
                                for (let c = 1; c <= endC; c++) {
                                    if (!newIndex[book][c]) newIndex[book][c] = [];
                                    if (!newIndex[book][c].includes(day.day)) newIndex[book][c].push(day.day);
                                }
                            } else {
                                // Cross book: Entire book is in between, add all its chapters
                                const maxC = VERSE_COUNTS[book] ? VERSE_COUNTS[book].length : 1;
                                for (let c = 1; c <= maxC; c++) {
                                    if (!newIndex[book][c]) newIndex[book][c] = [];
                                    if (!newIndex[book][c].includes(day.day)) newIndex[book][c].push(day.day);
                                }
                            }
                        }
                    });
                });
            });

            setIndex(newIndex);
            const bookList = Array.from(books).sort((a,b) => (BIBLE_BOOK_ORDER_MAP.get(a)||0) - (BIBLE_BOOK_ORDER_MAP.get(b)||0));
            console.log("Books found:", bookList);
            if (bookList.length === 0) {
                setError("No books found in index. Please verify data.");
            } else {
                setAvailableBooks(bookList);

                // Initialize State from URL or LocalStorage
                const params = new URLSearchParams(window.location.search);
                let urlBook = params.get('book');
                let urlChapter = params.get('chapter');
                const urlVerse = params.get('verse');

                // Support Path-based routing (Static Site Generation)
                // Format: .../GEN/1/...
                const pathMatch = window.location.pathname.match(/\/([A-Z0-9]{3})\/(\d+)(\/|\/index\.html)?$/);
                if (pathMatch) {
                    urlBook = pathMatch[1];
                    urlChapter = pathMatch[2];
                }

                if (urlBook && urlChapter && newIndex[urlBook] && newIndex[urlBook][urlChapter]) {
                    setSelectedBook(urlBook);
                    setSelectedChapter(urlChapter);
                    if (urlVerse) {
                        const rMatch = String(urlVerse).match(/^(\d+)(?:-(\d+))?$/);
                        const startV = rMatch ? rMatch[1] : urlVerse;
                        const endV = rMatch && rMatch[2] ? parseInt(rMatch[2], 10) : parseInt(startV, 10);
                        const fullVid = `${urlBook}.${urlChapter}.${startV}`;
                        setTargetScrollVerse(fullVid);
                        setActiveVerseId(fullVid);
                        if (rMatch) {
                            setActiveVerseRange({ book: urlBook, chapter: String(urlChapter), start: parseInt(startV, 10), end: endV });
                        } else {
                            setActiveVerseRange(null);
                        }
                    }
                } else {
                    try {
                        const saved = localStorage.getItem(`${LS_PREFIX}bible_browser_state`);
                        if (saved) {
                            const state = JSON.parse(saved);
                            if (state.book && state.chapter && newIndex[state.book] && newIndex[state.book][state.chapter]) {
                                setSelectedBook(state.book);
                                setSelectedChapter(state.chapter);
                                if (state.verseId) {
                                    setTargetScrollVerse(state.verseId);
                                    setActiveVerseId(state.verseId);
                                }
                            } else {
                                setIsBrowseOpen(true);
                            }
                        } else {
                            setIsBrowseOpen(true);
                        }
                    } catch (e) { console.warn("Failed to load state", e); setIsBrowseOpen(true); }
                }
            }
            setLoading(false);
        } catch (e) {
            console.error(e);
            setError(`Failed to load Bible Index: ${e.message}`);
            setLoading(false);
        }
    };
    if (!index) initIndex();
  }, [retryTick]);

  // Auto-open Dialog if no book is selected
  useEffect(() => {
      if (!loading && !selectedBook && !error) {
          openBrowseDialog();
      }
  }, [loading, selectedBook, error]);

  const openBrowseDialog = (step = 'testament', testament = null, book = null, chapter = null) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      setBrowseInitialStep(step);
      setBrowseInitialTestament(testament);
      setBrowseInitialBook(book);
      setBrowseInitialChapter(chapter);
      setIsBrowseOpen(true);
  };

  // Optional external browse trigger (used by kids_bridge.js or ?browse=1)
  const didAutoBrowseRef = useRef(false);
  useEffect(() => {
      if (loading || !index || didAutoBrowseRef.current) return;
      if (new URLSearchParams(window.location.search).get('browse') === '1') {
          didAutoBrowseRef.current = true;
          openBrowseDialog('testament');
      }
  }, [loading, index]);

  useEffect(() => {
      const onOpen = () => openBrowseDialog('testament');
      window.addEventListener('dbr:open-browse', onOpen);
      return () => window.removeEventListener('dbr:open-browse', onOpen);
  }, []);

  // Same-origin postMessage navigation & read-along sync for embedded Foundations Scripture Reader
  const resolveVidInChapter = useCallback((rawVid) => {
      if (!rawVid || !sortedVids || !sortedVids.length) return rawVid;
      let cleanTarget = String(rawVid);
      const parts = cleanTarget.split('.');
      if (parts.length === 3) {
          cleanTarget = `${parts[0]}.${parts[1]}.${parseInt(parts[2], 10)}`;
      }
      if (sortedVids.includes(cleanTarget)) return cleanTarget;
      if (verseMap) {
          for (const vid of sortedVids) {
              const blk = verseMap[vid];
              if (!blk) continue;
              if (blk.displayVid === cleanTarget) return vid;
              if (focalTranslation && blk[focalTranslation]?.displayVid === cleanTarget) return vid;
              for (const key in blk) {
                  if (blk[key]?.displayVid === cleanTarget) return vid;
              }
          }
          if (parts.length === 3) {
              const targetInt = parseInt(parts[2], 10);
              for (const vid of sortedVids) {
                  const blk = verseMap[vid];
                  const dVid = blk?.displayVid || blk?.[focalTranslation]?.displayVid;
                  if (dVid && dVid.includes('-')) {
                      const rParts = dVid.split('-');
                      if (rParts.length === 2 && rParts[0].includes('.') && rParts[1].includes('.')) {
                          const sV = parseInt(rParts[0].split('.')[2], 10);
                          const eV = parseInt(rParts[1].split('.')[2], 10);
                          if (targetInt >= sV && targetInt <= eV) return vid;
                      }
                  }
              }
          }
      }
      return cleanTarget;
  }, [sortedVids, verseMap, focalTranslation]);

  const clearFlWordHighlight = useCallback(() => {
      if (!IS_FL_EMBED) return;
      const st = flWordAnimRef.current;
      if (st.raf) {
          cancelAnimationFrame(st.raf);
          st.raf = 0;
      }
      st.paused = false;
      st.elapsedMs = 0;
      st.words = [];
      st.ranges = [];
      st.activeIdx = -1;
      try {
          if (typeof CSS !== 'undefined' && CSS.highlights) {
              CSS.highlights.delete('dbr-fl-word');
          }
      } catch (_) {}
  }, []);

  const startFlWordHighlight = useCallback((vid, chunkText, durationSec, resetClock = true) => {
      if (!IS_FL_EMBED || typeof CSS === 'undefined' || !CSS.highlights || typeof Highlight === 'undefined') return;
      const st = flWordAnimRef.current;
      if (st.raf) {
          cancelAnimationFrame(st.raf);
          st.raf = 0;
      }
      if (!vid || !chunkText) {
          clearFlWordHighlight();
          return;
      }
      const resolved = resolveVidInChapter(vid);
      const card = document.getElementById(`verse-${resolved}`);
      if (!card) return;
      const container = card.querySelector('[data-slot="bottom"] .dbr-slot-bottom-text') || card.querySelector('[data-slot="bottom"]');
      if (!container) return;

      const textNodes = [];
      const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null);
      let node;
      let fullText = '';
      while ((node = walker.nextNode())) {
          const val = node.nodeValue || '';
          if (!val) continue;
          textNodes.push({ node, start: fullText.length, end: fullText.length + val.length });
          fullText += val;
      }
      if (!fullText.trim()) return;

      // Locate chunk substring inside verse text (exact or normalized word-anchor match)
      const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9'\s]/g, ' ').replace(/\s+/g, ' ').trim();
      const rawChunkWords = String(chunkText).match(/[A-Za-z0-9\u2019']+(?:-[A-Za-z0-9\u2019']+)*[,.;:!?—–]*/g) || [];
      if (!rawChunkWords.length) return;

      // Map all word spans in fullText
      const domWords = [];
      const wordRe = /[A-Za-z0-9\u2019']+(?:-[A-Za-z0-9\u2019']+)*[,.;:!?—–]*/g;
      let m;
      while ((m = wordRe.exec(fullText)) !== null) {
          domWords.push({ raw: m[0], norm: norm(m[0]), start: m.index, end: m.index + m[0].length });
      }
      if (!domWords.length) return;

      const chunkNorms = rawChunkWords.map((w) => norm(w)).filter(Boolean);
      let matchStart = 0;
      if (chunkNorms.length > 0 && domWords.length > chunkNorms.length) {
          let bestScore = -1;
          const probeLen = Math.min(4, chunkNorms.length);
          for (let i = 0; i <= domWords.length - probeLen; i++) {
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
      }

      const sliceEnd = Math.min(domWords.length, matchStart + Math.max(1, rawChunkWords.length));
      const matched = domWords.slice(matchStart, sliceEnd);
      if (!matched.length) return;

      const makeRange = (charStart, charEnd) => {
          let startNode = null, startOff = 0, endNode = null, endOff = 0;
          for (let i = 0; i < textNodes.length; i++) {
              const tn = textNodes[i];
              if (!startNode && charStart >= tn.start && charStart <= tn.end) {
                  startNode = tn.node;
                  startOff = charStart - tn.start;
              }
              if (charEnd >= tn.start && charEnd <= tn.end) {
                  endNode = tn.node;
                  endOff = charEnd - tn.start;
                  break;
              }
          }
          if (!startNode || !endNode) return null;
          try {
              const r = document.createRange();
              r.setStart(startNode, startOff);
              r.setEnd(endNode, endOff);
              return r;
          } catch (_) {
              return null;
          }
      };

      const weights = matched.map((w) => {
          const letters = w.raw.replace(/[^A-Za-z0-9]/g, '').length;
          let wt = Math.max(2.2, letters * 0.95 + 1.2);
          if (/[.?!]$/.test(w.raw)) wt += 5.5;
          else if (/[,;:—–]$/.test(w.raw)) wt += 2.8;
          return wt;
      });
      const totalWt = weights.reduce((a, b) => a + b, 0) || 1;
      const estDurationMs = durationSec && durationSec > 0.15
          ? durationSec * 1000
          : Math.max(800, matched.length * 380);

      let acc = 0;
      const timeline = matched.map((w, idx) => {
          const startMs = (acc / totalWt) * estDurationMs;
          acc += weights[idx];
          const endMs = (acc / totalWt) * estDurationMs;
          const cleanEnd = w.end - (w.raw.match(/[,.;:!?—–]+$/)?.[0]?.length || 0);
          return { startMs, endMs, range: makeRange(w.start, Math.max(w.start + 1, cleanEnd)) };
      });

      st.words = timeline;
      st.totalMs = estDurationMs;
      if (resetClock) st.elapsedMs = 0;
      st.paused = false;
      st.activeIdx = -1;
      st.lastTs = performance.now();

      const applyIdx = (idx) => {
          if (idx === st.activeIdx) return;
          st.activeIdx = idx;
          const item = st.words[idx];
          try {
              if (item && item.range) {
                  CSS.highlights.set('dbr-fl-word', new Highlight(item.range));
              }
          } catch (_) {}
      };

      applyIdx(0);
      const tick = (now) => {
          if (st.paused) return;
          st.elapsedMs += Math.max(0, now - st.lastTs);
          st.lastTs = now;
          let idx = st.words.length - 1;
          for (let i = 0; i < st.words.length; i++) {
              if (st.elapsedMs < st.words[i].endMs) {
                  idx = i;
                  break;
              }
          }
          applyIdx(idx);
          if (st.elapsedMs < st.totalMs + 250) {
              st.raf = requestAnimationFrame(tick);
          } else {
              st.raf = 0;
          }
      };
      st.raf = requestAnimationFrame(tick);
  }, [resolveVidInChapter, clearFlWordHighlight]);

  const scrollFlEmbeddedVerseIntoView = useCallback((rawVid, behavior = 'smooth') => {
      if (!IS_FL_EMBED || !rawVid) return;
      const resolved = resolveVidInChapter(rawVid);
      const el = document.getElementById(`verse-${resolved}`);
      if (!el) return;
      const headerClearance = getHeaderClearance(54);
      const focalSlot = el.querySelector('[data-slot="bottom"]');
      const rect = el.getBoundingClientRect();
      let targetY = Math.max(0, window.scrollY + rect.top - headerClearance - 8);
      if (focalSlot) {
          const fRect = focalSlot.getBoundingClientRect();
          const availH = window.innerHeight - headerClearance - 42;
          if (rect.height > availH) {
              targetY = Math.max(0, window.scrollY + fRect.top - headerClearance - 12);
          }
      }
      isNavigatingRef.current = true;
      if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
      navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 900);
      window.dispatchEvent(new CustomEvent('scrolllock'));
      window.scrollTo({ top: targetY, behavior });
  }, [resolveVidInChapter]);

  // Notify Foundations Library parent when embedded reader is ready or focal translation changes
  useEffect(() => {
      if (!IS_FL_EMBED || !index) return;
      try {
          window.parent.postMessage({
              type: 'dbr-ready',
              focal: focalTranslationRef.current || 'lsb',
              availableTranslations,
          }, window.location.origin);
      } catch (_) {}
  }, [index, availableTranslations]);

  useEffect(() => {
      if (!IS_FL_EMBED || !focalTranslation || flTempFocalActiveRef.current) return;
      try {
          window.parent.postMessage({
              type: 'dbr-focal-changed',
              focal: focalTranslation,
          }, window.location.origin);
      } catch (_) {}
  }, [focalTranslation]);

  const applyFlEmbeddedFocal = useCallback((rawFocal, temporary = false) => {
      if (!IS_FL_EMBED || !rawFocal) return;
      const nextLower = String(rawFocal).toLowerCase();
      if (!TRANSLATION_REGISTRY[nextLower] || TRANSLATION_REGISTRY[nextLower].isHebrewGreek) return;
      const curFocal = focalTranslationRef.current || '';
      const curCompare = compareTranslationRef.current || '';
      const curFocalLower = String(curFocal).toLowerCase();
      const curCompareLower = String(curCompare).toLowerCase();
      // Match the uppercase key convention of canonical_map.json ('LSB', 'KJV', etc.)
      const nextKey = nextLower.toUpperCase();
      if (temporary && !flTempFocalActiveRef.current) {
          flSavedFocalRef.current = { focal: curFocal, compare: curCompare, compareAutoSwapped: false };
          flTempFocalActiveRef.current = true;
      } else if (!temporary) {
          flTempFocalActiveRef.current = false;
          flSavedFocalRef.current = null;
      }
      if (nextLower !== curFocalLower) {
          focalTranslationRef.current = nextKey;
          setFocalTranslation(nextKey);
          if (nextLower === curCompareLower) {
              const swapped = (curFocal && curFocalLower !== nextLower)
                  ? curFocal.toUpperCase()
                  : (nextLower === 'kjv' ? 'LSB' : 'KJV');
              compareTranslationRef.current = swapped;
              setCompareTranslation(swapped);
              if (flSavedFocalRef.current) {
                  flSavedFocalRef.current.compareAutoSwapped = true;
              }
          }
      }
  }, []);

  const handleCompareChange = useCallback((rawCompare, { fromParent = false } = {}) => {
      if (!rawCompare) return;
      const nextLower = String(rawCompare).toLowerCase();
      if (!TRANSLATION_REGISTRY[nextLower] || TRANSLATION_REGISTRY[nextLower].isHebrewGreek) return;
      const nextKey = nextLower.toUpperCase();
      if (nextLower === String(focalTranslationRef.current || '').toLowerCase()) return;
      compareTranslationRef.current = nextKey;
      setCompareTranslation(nextKey);
      // Always persist explicit Slot 2 choice (never reverted by temporary FL focal restore)
      if (flSavedFocalRef.current) {
          flSavedFocalRef.current.compare = nextKey;
          flSavedFocalRef.current.compareAutoSwapped = false;
      }
      try {
          const saved = JSON.parse(localStorage.getItem(`${LS_PREFIX}biblical_reading_state`) || '{}');
          saved.compare = nextKey;
          localStorage.setItem(`${LS_PREFIX}biblical_reading_state`, JSON.stringify(saved));
      } catch (_) {}
      if (IS_FL_EMBED && !fromParent) {
          try {
              window.parent.postMessage({ type: 'dbr-compare-changed', compare: nextKey }, window.location.origin);
          } catch (_) {}
      }
  }, []);

  const restoreFlTemporaryFocal = useCallback(() => {
      if (!IS_FL_EMBED || !flTempFocalActiveRef.current) return;
      const saved = flSavedFocalRef.current;
      flTempFocalActiveRef.current = false;
      flSavedFocalRef.current = null;
      if (saved) {
          if (saved.focal && saved.focal !== focalTranslationRef.current) {
              focalTranslationRef.current = saved.focal;
              setFocalTranslation(saved.focal);
          }
          if (saved.compareAutoSwapped && saved.compare && saved.compare !== compareTranslationRef.current) {
              compareTranslationRef.current = saved.compare;
              setCompareTranslation(saved.compare);
          }
      }
  }, []);

  useEffect(() => {
      if (!index) return undefined;
      const onMessage = (e) => {
          if (e.origin !== window.location.origin) return;
          const msg = e.data;
          if (!msg || typeof msg !== 'object') return;

          if (IS_FL_EMBED && msg.type === 'dbr-set-focal') {
              applyFlEmbeddedFocal(msg.focal, Boolean(msg.temporary));
              return;
          }

          if (IS_FL_EMBED && msg.type === 'dbr-set-compare') {
              handleCompareChange(msg.compare, { fromParent: true });
              return;
          }

          if (IS_FL_EMBED && msg.type === 'dbr-fl-speech') {
              if (msg.stopped) {
                  flPendingWordRef.current = null;
                  setFlSpeechVerseId(null);
                  clearFlWordHighlight();
                  if (msg.restoreFocal !== false) restoreFlTemporaryFocal();
                  return;
              }
              if (msg.paused) {
                  const st = flWordAnimRef.current;
                  st.paused = true;
                  if (st.raf) {
                      cancelAnimationFrame(st.raf);
                      st.raf = 0;
                  }
                  return;
              }
              if (msg.resumed) {
                  const st = flWordAnimRef.current;
                  if (st.paused && st.words.length > 0) {
                      st.paused = false;
                      st.lastTs = performance.now();
                      const tick = (now) => {
                          if (st.paused) return;
                          st.elapsedMs += Math.max(0, now - st.lastTs);
                          st.lastTs = now;
                          let idx = st.words.length - 1;
                          for (let i = 0; i < st.words.length; i++) {
                              if (st.elapsedMs < st.words[i].endMs) { idx = i; break; }
                          }
                          if (idx !== st.activeIdx) {
                              st.activeIdx = idx;
                              const item = st.words[idx];
                              try {
                                  if (item && item.range) CSS.highlights.set('dbr-fl-word', new Highlight(item.range));
                              } catch (_) {}
                          }
                          if (st.elapsedMs < st.totalMs + 250) st.raf = requestAnimationFrame(tick);
                          else st.raf = 0;
                      };
                      st.raf = requestAnimationFrame(tick);
                  }
                  return;
              }
              if (msg.verseId) {
                  const resolved = resolveVidInChapter(msg.verseId);
                  setFlSpeechVerseId(resolved);
                  setActiveVerseId(resolved);
                  if (msg.text) {
                      const card = document.getElementById(`verse-${resolved}`);
                      if (card) {
                          flPendingWordRef.current = null;
                          setTimeout(() => startFlWordHighlight(resolved, msg.text, msg.durationSec || 0, true), 30);
                      } else {
                          flPendingWordRef.current = { verseId: msg.verseId, text: msg.text, durationSec: msg.durationSec || 0, sentAt: performance.now() };
                      }
                  }
              } else {
                  flPendingWordRef.current = null;
                  setFlSpeechVerseId(null);
                  clearFlWordHighlight();
              }
              return;
          }

          if (msg.type !== 'dbr-navigate') return;
          const b = String(msg.book || '').toUpperCase();
          const c = String(msg.chapter || '');
          if (!b || !c || !index[b] || !index[b][c]) return;
          setIsBrowseOpen(false);

          if (IS_FL_EMBED && msg.focal) {
              applyFlEmbeddedFocal(msg.focal, Boolean(msg.temporaryFocal));
          }

          const sameChapter = b === selectedBookRef.current && c === String(selectedChapterRef.current);
          if (!sameChapter) {
              setSelectedBook(b);
              setSelectedChapter(c);
          }

          if (msg.verse) {
              const rMatch = String(msg.verse).match(/^(\d+)(?:[-–](\d+))?$/);
              const startV = rMatch ? rMatch[1] : String(msg.verse);
              const endV = rMatch && rMatch[2] ? parseInt(rMatch[2], 10) : parseInt(startV, 10);
              const fullVid = `${b}.${c}.${startV}`;
              const resolved = sameChapter ? resolveVidInChapter(fullVid) : fullVid;

              if (IS_FL_EMBED) {
                  if (msg.speaking === true) {
                      setFlSpeechVerseId(resolved);
                  } else if (msg.speaking === false) {
                      flPendingWordRef.current = null;
                      setFlSpeechVerseId(null);
                      clearFlWordHighlight();
                  }
              }

              setActiveVerseId(resolved);
              if (rMatch) {
                  setActiveVerseRange({ book: b, chapter: c, start: parseInt(startV, 10), end: endV });
              } else {
                  setActiveVerseRange(null);
              }

              if (sameChapter && IS_FL_EMBED) {
                  setTargetScrollVerse(null);
                  scrollFlEmbeddedVerseIntoView(resolved, 'smooth');
                  if (msg.speaking && msg.text) {
                      flPendingWordRef.current = null;
                      setTimeout(() => startFlWordHighlight(resolved, msg.text, msg.durationSec || 0, true), 30);
                  }
              } else {
                  if (IS_FL_EMBED && msg.speaking && msg.text) {
                      flPendingWordRef.current = { verseId: fullVid, text: msg.text, durationSec: msg.durationSec || 0, sentAt: performance.now() };
                  } else {
                      flPendingWordRef.current = null;
                  }
                  setTargetScrollVerse(fullVid);
              }
          } else {
              const firstVid = `${b}.${c}.1`;
              if (IS_FL_EMBED && msg.speaking === false) {
                  flPendingWordRef.current = null;
                  setFlSpeechVerseId(null);
                  clearFlWordHighlight();
              }
              setTargetScrollVerse(firstVid);
              setActiveVerseId(firstVid);
              setActiveVerseRange(null);
          }
      };
      window.addEventListener('message', onMessage);
      return () => {
          window.removeEventListener('message', onMessage);
          clearFlWordHighlight();
      };
  }, [index, resolveVidInChapter, scrollFlEmbeddedVerseIntoView, clearFlWordHighlight, startFlWordHighlight, applyFlEmbeddedFocal, handleCompareChange, restoreFlTemporaryFocal]);


  // Persistence & URL Sync
  useEffect(() => {
      if (loading || !selectedBook || !selectedChapter) return;

      const save = () => {
          // Force the URL to prioritize targetScrollVerse until it is explicitly cleared
          const vToSave = targetScrollVerse || activeVerseId || activeVerseIdRef.current;
          const state = { book: selectedBook, chapter: selectedChapter, verseId: vToSave };
          localStorage.setItem(`${LS_PREFIX}bible_browser_state`, JSON.stringify(state));

          const url = new URL(window.location);
          url.searchParams.set('book', selectedBook);
          url.searchParams.set('chapter', selectedChapter);

          if (vToSave) {
              const parts = vToSave.split('.');
              if (parts.length === 3) url.searchParams.set('verse', parts[2]);
          } else {
              url.searchParams.delete('verse');
          }
          window.history.replaceState({}, '', url);
      };

      // Debounce saves
      const handler = setTimeout(save, 500);
      return () => clearTimeout(handler);
  }, [selectedBook, selectedChapter, activeVerseId, loading, targetScrollVerse]); // Ensure targetScrollVerse is in dependency array

  // Scroll Restoration
  useEffect(() => {
      // Don't attempt scroll until loading is finished and data is present
      if (!loading && targetScrollVerse && verseMap && sortedVids.length > 0) {

          let cleanTarget = targetScrollVerse;
          if (cleanTarget.split('.').length === 3) {
             const [b, c, v] = cleanTarget.split('.');
             cleanTarget = `${b}.${c}.${parseInt(v)}`; // ensure v is clean integer string
          }

          // If the targetScrollVerse is exactly in our sortedVids (e.g. from the dialog), use it immediately
          let resolvedVid = sortedVids.includes(cleanTarget) ? cleanTarget : null;

          // We search verseMap to see if the focalTranslation (or any translation) has a matching displayVid.
          if (!resolvedVid) {
              const searchTarget = cleanTarget;
              for (const vid of sortedVids) {
                  const translations = verseMap[vid];
                  if (!translations) continue;

                  // Check focal first
                  if (focalTranslation && translations[focalTranslation]?.displayVid === searchTarget) {
                      resolvedVid = vid;
                      break;
                  }

                  // Fallback to checking any translation
                  for (const key in translations) {
                      if (translations[key]?.displayVid === searchTarget) {
                          resolvedVid = vid;
                          break;
                      }
                  }
                  if (resolvedVid) {
                      console.log("Resolved via translation displayVid:", resolvedVid);
                      break;
                  }
              }
          }

          // Third fallback: we know it's missing from the data exactly, but maybe it's combined into a range
          // Check if any visible display string contains the target verse (e.g., "PSA.119.150-PSA.119.151")
          if (!resolvedVid && cleanTarget.split('.').length === 3) {
              const [, , targetV] = cleanTarget.split('.');
              const targetInt = parseInt(targetV);

              for (const vid of sortedVids) {
                  const translations = verseMap[vid];
                  if (!translations) continue;

                  const fData = translations[focalTranslation];
                  if (fData && fData.displayVid) {
                     const parts = fData.displayVid.split('-');
                     if (parts.length === 2 && parts[0].includes('.') && parts[1].includes('.')) {
                         const startV = parseInt(parts[0].split('.')[2]);
                         const endV = parseInt(parts[1].split('.')[2]);
                         if (targetInt >= startV && targetInt <= endV) {
                             resolvedVid = vid;
                             console.log("Resolved via translation displayVid range fallback:", resolvedVid);
                             break;
                         }
                     }
                  }
              }
          }

          // Final fallback: if the target verse is completely missing (not in ranges or exact IDs),
          // fallback to the closest preceding verse to at least get them to the right general area,
          // instead of failing silently and causing URL to clear/overwrite.
          if (!resolvedVid && cleanTarget.split('.').length === 3) {
              const targetV = parseInt(cleanTarget.split('.')[2]);
              let bestDiff = Infinity;

              for (const vId of sortedVids) {
                  const curV = parseInt(vId.split('.')[2]);
                  const diff = Math.abs(curV - targetV);
                  if (diff < bestDiff) {
                      bestDiff = diff;
                      resolvedVid = vId;
                  }
              }
              console.log("Resolved via closest visible verse fallback:", resolvedVid);
          }

          if (!resolvedVid && sortedVids.length > 0) {
              resolvedVid = sortedVids[0];
          }

          // Exact match was handled above.
          // If the target verse doesn't exist in our sparse data, default to the closest visible verse
          // to prevent the target scroll loop from clearing the URL entirely.
          if (!resolvedVid) {
              // Attempt to find the closest verse in the chapter
              const [b, c, v] = cleanTarget.split('.');
              const targetV = parseInt(v);
              let closestVid = sortedVids[0];
              let minDiff = Infinity;

              for (const vId of sortedVids) {
                  const curV = parseInt(vId.split('.')[2]);
                  const diff = Math.abs(curV - targetV);
                  if (diff < minDiff) {
                      minDiff = diff;
                      closestVid = vId;
                  }
              }
              resolvedVid = closestVid;
          }

          if (resolvedVid) {
              let attempts = 0;
              let foundAndScrolled = 0;
              const tryScroll = () => {
                  const el = document.getElementById(`verse-${resolvedVid}`);
                  if (el) {
                    const isIframe = !IS_KIDS_MODE && window !== window.parent;
                    let targetY;
                    if (isIframe) {
                        const useFullVerse = IS_KIDS_MODE || new URLSearchParams(window.location.search).has('fullverse');
                        const focalSlot = useFullVerse ? null : el.querySelector('.flex.flex-col > div:nth-child(3)');
                        if (focalSlot) {
                            const rect = focalSlot.getBoundingClientRect();
                            targetY = window.scrollY + rect.top - 80;
                        } else {
                            const rect = el.getBoundingClientRect();
                            targetY = window.scrollY + rect.top - 80;
                        }
                    } else {
                          const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
                          const rect = el.getBoundingClientRect();
                          const absoluteTop = window.scrollY + rect.top;
                          targetY = Math.max(0, absoluteTop - offset);
                      }

                      window.dispatchEvent(new CustomEvent('scrolllock'));
                      window.scrollTo({ top: targetY, behavior: 'auto' });
                      setActiveVerseId(resolvedVid);
                      if (IS_FL_EMBED && flPendingWordRef.current) {
                          const pending = flPendingWordRef.current;
                          flPendingWordRef.current = null;
                          const elapsedSec = Math.max(0, (performance.now() - (pending.sentAt || 0)) / 1000);
                          const remSec = pending.durationSec > 0 ? Math.max(0.25, pending.durationSec - elapsedSec) : 0;
                          startFlWordHighlight(resolvedVid, pending.text, remSec, true);
                      }
                      foundAndScrolled++;

                      if (foundAndScrolled < 3) {
                          setTimeout(tryScroll, 150);
                      } else {
                          // Final scroll using smooth behavior to ensure it lands exactly where intended
                          window.dispatchEvent(new CustomEvent('scrolllock'));
                          window.scrollTo({ top: targetY, behavior: 'smooth' });
                          setTargetScrollVerse(null);
                      }
                  } else if (attempts < 20) {
                      attempts++;
                      setTimeout(tryScroll, 50);
                  } else {
                      setTargetScrollVerse(null);
                  }
              };
              setTimeout(tryScroll, 50);
          } else {
             setTargetScrollVerse(null);
          }
      }
  }, [loading, targetScrollVerse, verseMap, sortedVids, focalTranslation]);

  // 2. Load Content when Selection Changes
  useEffect(() => {
    if (!selectedBook || !selectedChapter || !index) return;
    let cancelled = false;
    const navKey = `${selectedBook}.${selectedChapter}`;
    if (chapterHealSeenRef.current !== navKey) {
      chapterHealSeenRef.current = navKey;
      chapterHealNavRef.current = "";
    }

    const applyDayData = (dayDataList) => {
      const mergedMap = {};
      const keys = new Set();

      dayDataList.forEach(d => {
        if (d && d.verseMap) {
          Object.entries(d.verseMap).forEach(([vid, incoming]) => {
            mergedMap[vid] = incoming;
          });
          (d.availableTranslations || []).forEach(k => keys.add(k));
        }
      });

      const prefix = `${selectedBook}.${selectedChapter}.`;
      const filteredVids = Object.keys(mergedMap).filter(vid => vid.startsWith(prefix));
      if (filteredVids.length === 0) return false;

      filteredVids.sort((a, b) => {
        const vA = parseInt(a.split('.')[2]);
        const vB = parseInt(b.split('.')[2]);
        return vA - vB;
      });

      const finalMap = {};
      filteredVids.forEach(vid => { finalMap[vid] = mergedMap[vid]; });

      preloadedChaptersRef.current.set(`${selectedBook}.${selectedChapter}`, {
        finalMap,
        filteredVids,
        keysArr: Array.from(keys),
      });

      setVerseMap(finalMap);
      setSortedVids(filteredVids);
      setAvailableTranslations(Array.from(keys));

      if (keys.size > 0) {
        const keyArr = Array.from(keys);
        const matchKey = (val) => val ? keyArr.find((k) => k.toLowerCase() === String(val).toLowerCase()) || null : null;
        let newFocal = matchKey(IS_FL_EMBED ? focalTranslationRef.current : focalTranslation);
        let newCompare = matchKey(IS_FL_EMBED ? compareTranslationRef.current : compareTranslation);

        if (!newFocal) {
          newFocal = matchKey('lsb') || matchKey('lsv') || keyArr[0];
          setFocalTranslation(newFocal);
        }

        if (!newCompare || newCompare.toLowerCase() === newFocal.toLowerCase()) {
          const availableAlts = keyArr.filter(k => k.toLowerCase() !== newFocal.toLowerCase());
          const prefCompare = matchKey('kjv');
          newCompare = (prefCompare && prefCompare.toLowerCase() !== newFocal.toLowerCase())
            ? prefCompare
            : (availableAlts.length > 0 ? availableAlts[0] : newFocal);
          setCompareTranslation(newCompare);
        }
      }
      return true;
    };

    const loadContent = async () => {
        const isAutoContinuous = continuousChapterSwitchRef.current;
        continuousChapterSwitchRef.current = false;
        const preloaded = preloadedChaptersRef.current.get(`${selectedBook}.${selectedChapter}`);

        if (isAutoContinuous && preloaded) {
            setError(null);
            setVerseMap(preloaded.finalMap);
            setSortedVids(preloaded.filteredVids);
            setAvailableTranslations(preloaded.keysArr);
            setLoading(false);
            return;
        }

        setLoading(true);
        setError(null);
        setVerseMap(null);
        if (!isAutoContinuous) {
            voiceEngine.stop();
            setPlaybackVerseId(null);
        }

        const reloadChapterAfterMiss = async () => {
            if (navigator.onLine === false) return null;
            if (chapterHealNavRef.current === navKey) return null;
            chapterHealNavRef.current = navKey;
            const basePath = getBasePath();
            let days = [];
            try {
                const chapterDaysRes = await fetchStaticJson(`${basePath}data/chapter_days.json`, { bypassCache: true, timeoutMs: 7000 });
                if (chapterDaysRes && chapterDaysRes.ok) {
                    const chapterDays = await chapterDaysRes.json();
                    days = daysListedForChapter(chapterDays, selectedBook, selectedChapter);
                }
            } catch (_) {}
            if (!days.length) {
                const indexed = index[selectedBook] && index[selectedBook][selectedChapter];
                if (Array.isArray(indexed)) days = indexed.filter((day) => typeof day === "string" && /^\d{4}$/.test(day));
            }
            if (!days.length) return null;
            chapterDayOverrideRef.current = { key: navKey, days: days.slice() };
            const settled = await Promise.allSettled(
                days.map((day) => loadDailyBread(day, { bypassCache: true, timeoutMs: 7000 }))
            );
            if (cancelled) return null;
            const maps = [];
            settled.forEach((res) => {
                if (res.status === "fulfilled" && res.value) maps.push(res.value);
            });
            return maps.length ? maps : null;
        };

        try {
            const dayOverride = chapterDayOverrideRef.current;
            const indexedDays = (dayOverride && dayOverride.key === navKey && dayOverride.days.length)
                ? dayOverride.days
                : index[selectedBook][selectedChapter];
            const initialDays = new Set(indexedDays || []);
            const daysToLoad = new Set(initialDays);
            const readingDays = readingsRef.current;
            readingDays.forEach((reading, i) => {
                if (!initialDays.has(reading.day)) return; // Check the FROZEN initial set
                if (i > 0) daysToLoad.add(readingDays[i - 1].day);
                if (i + 1 < readingDays.length) daysToLoad.add(readingDays[i + 1].day);
            });
            const dayList = Array.from(daysToLoad);
            if (!dayList.length) throw new Error("No data found for this chapter.");

            // Phase 1: Instant local cache lookup so offline / dead-air classrooms never wait on uncached neighbor days
            const cachedSettled = await Promise.allSettled(
                dayList.map(d => loadDailyBread(d, { cacheOnly: true }))
            );
            if (cancelled) return;

            const loadedByDay = new Map();
            dayList.forEach((d, idx) => {
                const res = cachedSettled[idx];
                if (res.status === 'fulfilled' && res.value) {
                    loadedByDay.set(d, res.value);
                }
            });

            const renderedFromCache = applyDayData(Array.from(loadedByDay.values()));
            if (renderedFromCache) {
                setLoading(false);
            }

            // Phase 2: Load any missing days over the network via Promise.allSettled (never discard cached verses)
            const missingDays = dayList.filter(d => !loadedByDay.has(d));
            if (missingDays.length === 0) {
                if (!renderedFromCache) {
                    const healed = await reloadChapterAfterMiss();
                    if (cancelled) return;
                    if (healed && applyDayData(healed)) {
                        setLoading(false);
                        return;
                    }
                    throw new Error("Chapter content missing from data.");
                }
                return;
            }

            if (navigator.onLine === false && renderedFromCache) {
                return;
            }

            const netSettled = await Promise.allSettled(
                missingDays.map(d => loadDailyBread(d, { timeoutMs: renderedFromCache ? 4000 : 7000 }))
            );
            if (cancelled) return;

            let addedAny = false;
            missingDays.forEach((d, idx) => {
                const res = netSettled[idx];
                if (res.status === 'fulfilled' && res.value) {
                    loadedByDay.set(d, res.value);
                    addedAny = true;
                }
            });

            if (renderedFromCache) {
                if (addedAny) {
                    applyDayData(Array.from(loadedByDay.values()));
                }
                return;
            }

            const renderedAfterNet = applyDayData(Array.from(loadedByDay.values()));
            if (!renderedAfterNet) {
                const offlineMsg = navigator.onLine === false
                    ? "You're offline and this chapter hasn't been cached on this device yet."
                    : "Unable to load chapter (no connection and not yet cached on this device).";
                throw new Error(offlineMsg);
            }
            setLoading(false);
        } catch (e) {
            if (cancelled) return;
            console.error(e);
            setError(e.message);
            setLoading(false);
        }
    };
    loadContent();
    return () => { cancelled = true; };
  }, [selectedBook, selectedChapter, index, retryTick]);

  // Dynamic Slots & Grouping
  const dynamicSlots = useMemo(() => {
    if (IS_KIDS_MODE) {
        const webConfig = TRANSLATION_REGISTRY.web;
        return { top: null, middle: null, bottom: { source: 'web', label: webConfig?.label || 'WEB - World English Bible', isFocal: true, isHebrewGreek: false, attribution: webConfig?.attribution } };
    }
    if (!focalTranslation || !compareTranslation) return { top: TRANSLATION_REGISTRY.original, middle: {}, bottom: {} };
    const focalConfig = TRANSLATION_REGISTRY[focalTranslation];
    const compareConfig = TRANSLATION_REGISTRY[compareTranslation];
    return {
        top: TRANSLATION_REGISTRY.original,
        middle: { source: compareTranslation, label: compareConfig?.label || compareTranslation.toUpperCase(), isHebrewGreek: false },
        bottom: { source: focalTranslation, label: focalConfig?.label || focalTranslation.toUpperCase(), isFocal: true, isHebrewGreek: false, attribution: focalConfig?.attribution }
    };
  }, [focalTranslation, compareTranslation]);

  const groupedVids = useMemo(() => {
      if (!sortedVids || !sortedVids.length) return [];
      return sortedVids.map(vid => [vid]);
  }, [sortedVids]);

  // Observer for Scroll Tracking
  useEffect(() => {
    const handleVerseClickedEvent = (e) => {
        if (playbackStatus === 'paused') userMovedWhilePausedRef.current = true;
        setActiveVerseId(e.detail.vid);
        setTargetScrollVerse(e.detail.vid);
        setActiveVerseRange(null);
    };
    window.addEventListener('verseclicked', handleVerseClickedEvent);

    if (playbackStatus === 'playing' || playbackStatus === 'loading' || (IS_FL_EMBED && flSpeechVerseId) || loading || !verseMap || groupedVids.length === 0 || targetScrollVerse) {
        return () => window.removeEventListener('verseclicked', handleVerseClickedEvent);
    }
    const isIframe = !IS_KIDS_MODE && window !== window.parent;

    const handleScrollLock = () => {
        isScrollLockedRef.current = true;
        if (scrollLockTimeoutRef.current) clearTimeout(scrollLockTimeoutRef.current);
        // Extend the lock slightly in iframe to ensure the programmatic scroll completely settles
        // before the intersection observer starts firing again and potentially jumping verses.
        const lockDuration = isIframe ? 1200 : 800;
        scrollLockTimeoutRef.current = setTimeout(() => { isScrollLockedRef.current = false; }, lockDuration);
    };
    window.addEventListener('scrolllock', handleScrollLock);

    // For small iframes, use a tighter margin so we don't prematurely detect the next verse
    // when scrolled down to the focal translation (slot 3).
    // Using a very aggressive top margin to guarantee the target verse (which lands 80px from top)
    // is fully encompassed. We also add a threshold of [0, 0.1] to trigger more reliably when scrolling settles.
    const observerMargin = isIframe ? '200px 0px -40% 0px' : '-15% 0px -70% 0px';

    const observer = IS_KIDS_MODE
      ? null
      : new IntersectionObserver((entries) => {
          if (isScrollLockedRef.current || isNavigatingRef.current) {
            if (!IS_FL_EMBED && playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
              pausedScrollYRef.current = window.scrollY;
            }
            return;
          }
          // While paused (standalone / Kids mode), keep activeVerseId locked to the paused playback verse until the user actually scrolls (>30px)
          if (!IS_FL_EMBED && playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
            if (Math.abs(window.scrollY - pausedScrollYRef.current) <= 30) return;
            userMovedWhilePausedRef.current = true;
          }
          // Check if we are at the absolute bottom of the page first to prevent bounce-back
          // Use scrollHeight and Math.ceil/floor tolerance for cross-browser sub-pixel accuracy
          if (Math.ceil(window.innerHeight + window.scrollY) >= document.documentElement.scrollHeight - 50) {
              return; // Let handleScroll manage the final verse
          }

          const intersecting = entries.filter(e => e.isIntersecting);
          if (intersecting.length > 0) {
            // We set targetY to window.scrollY + rect.top - 80 when programmatic scrolling.
            // This places the top of the element exactly 80px from the top of the viewport.
            // The referenceLine must match this behavior to prevent immediate reverting.
            const referenceLine = isIframe ? 80 : 120;
            const bestEntry = intersecting.sort((a, b) => Math.abs(a.boundingClientRect.top - referenceLine) - Math.abs(b.boundingClientRect.top - referenceLine))[0];
            setActiveVerseId(bestEntry.target.id.replace('verse-', ''));
          }
        }, { rootMargin: observerMargin, threshold: [0, 0.1] });

    if (observer) {
      groupedVids.forEach((group) => {
        const vid = group[0];
        const el = document.getElementById(`verse-${vid}`);
        if (el) observer.observe(el);
      });
    } else if (!activeVerseIdRef.current && groupedVids.length > 0) {
      const topVid = findTopVisibleVerseId(groupedVids, getHeaderClearance(60));
      if (topVid) setActiveVerseId(topVid);
    }

    let kidsScrollRaf = null;
    const handleScroll = () => {
      if (isScrollLockedRef.current || isNavigatingRef.current) {
        if (!IS_FL_EMBED && playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
          pausedScrollYRef.current = window.scrollY;
        }
        return;
      }
      if (!IS_FL_EMBED && playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
        if (Math.abs(window.scrollY - pausedScrollYRef.current) > 30) {
          userMovedWhilePausedRef.current = true;
        } else {
          return;
        }
      }
      if (Math.ceil(window.innerHeight + window.scrollY) >= document.documentElement.scrollHeight - 50) {
         if (activeVerseIdRef.current) {
           const activeEl = document.getElementById(`verse-${activeVerseIdRef.current}`);
           if (activeEl) {
             const rect = activeEl.getBoundingClientRect();
             const topMargin = IS_KIDS_MODE ? getHeaderClearance(60) - 10 : 40;
             if (rect.top >= topMargin && rect.bottom <= window.innerHeight) {
               return;
             }
           }
         }
         const lastGroup = groupedVids[groupedVids.length - 1];
         if (lastGroup) setActiveVerseId(lastGroup[0]);
         return;
      }
      if (IS_KIDS_MODE) {
        if (kidsScrollRaf) return;
        kidsScrollRaf = requestAnimationFrame(() => {
          kidsScrollRaf = null;
          if (isScrollLockedRef.current || isNavigatingRef.current) return;
          const topVid = findTopVisibleVerseId(groupedVids, getHeaderClearance(60));
          if (topVid && topVid !== activeVerseIdRef.current) {
            setActiveVerseId(topVid);
          }
        });
      }
    };
    window.addEventListener('scroll', handleScroll, { passive: true });

    return () => {
        window.removeEventListener('verseclicked', handleVerseClickedEvent);
        window.removeEventListener('scrolllock', handleScrollLock);
        if (scrollLockTimeoutRef.current) clearTimeout(scrollLockTimeoutRef.current);
        if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
        if (observer) observer.disconnect();
        if (kidsScrollRaf) cancelAnimationFrame(kidsScrollRaf);
        window.removeEventListener('scroll', handleScroll);
    };
  }, [playbackStatus, flSpeechVerseId, loading, verseMap, groupedVids, targetScrollVerse]);

  // Audio Playback Queue (Shared Device + Self-Hosted Neural TTS)
  const buildChapterSpeechQueue = useCallback((startVid, includeFirstIntro = true) => {
    if (!verseMap || !groupedVids.length) return [];
    const focalSlot = dynamicSlots.bottom;
    if (!focalSlot) return [];
    const src = focalSlot.source === 'original' ? 'HEB' : focalSlot.source.toUpperCase();

    const startGroup = groupedVids.find((g) => g.includes(startVid)) || groupedVids[0];
    const startIdx = Math.max(0, groupedVids.findIndex((g) => g[0] === startGroup[0]));

    const queueItems = [];
    let addedIntro = !includeFirstIntro;

    for (let i = startIdx; i < groupedVids.length; i++) {
      const group = groupedVids[i];
      const leaderVid = group[0];
      let groupText = '';
      for (const gVid of group) {
        const block = verseMap[gVid];
        if (block?.verses?.[src]) {
          groupText += extractText(block.verses[src]).trim() + ' ';
        }
      }
      const rawText = groupText.trim();
      if (!rawText) continue;

      if (!addedIntro) {
        const getEnglishVid = (v) => verseMap[v]?.displayVid || v;
        const [book, ch, verse] = getEnglishVid(leaderVid).split('.');
        const bookName = BOOK_NAMES[book] || book;
        queueItems.push({
          id: `intro-${leaderVid}`,
          vid: leaderVid,
          isIntro: true,
          text: `${bookName} chapter ${ch} verse ${verse}`,
        });
        addedIntro = true;
      }

      queueItems.push({ id: `verse-${leaderVid}`, vid: leaderVid, text: rawText });
    }
    return queueItems;
  }, [verseMap, groupedVids, dynamicSlots]);

  const startPlaybackFrom = useCallback((startVid, includeFirstIntro = true, voiceOverride = null) => {
    const items = buildChapterSpeechQueue(startVid, includeFirstIntro);
    if (!items.length) return;
    userMovedWhilePausedRef.current = false;
    const firstVid = items[0].vid;
    setPlaybackVerseId(firstVid);
    setActiveVerseId(firstVid);
    scrollVerseIntoReadingView(firstVid);
    voiceEngine.playItems(items, 0, voiceOverride);
  }, [buildChapterSpeechQueue, voiceEngine, scrollVerseIntoReadingView]);

  // True when Next advances to the following book (last chapter of current book).
  const nextIsBook = useMemo(() => {
      if (!selectedBook || !selectedChapter) return false;
      const bookData = VERSE_COUNTS[selectedBook];
      if (!bookData) return false;
      return parseInt(selectedChapter, 10) >= bookData.length;
  }, [selectedBook, selectedChapter]);

  const isEndOfBible = selectedBook === 'REV' && parseInt(selectedChapter, 10) === VERSE_COUNTS['REV'].length;

  // True when Previous advances to the previous book (first chapter of current book).
  const prevIsBook = useMemo(() => {
      if (!selectedChapter) return false;
      return parseInt(selectedChapter, 10) <= 1;
  }, [selectedChapter]);

  const navigateChapter = useCallback((direction) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      if (!selectedBook || !selectedChapter || !availableBooks.length) return;

      const currentBookIndex = availableBooks.indexOf(selectedBook);
      if (currentBookIndex === -1) return;

      const currentChapter = parseInt(selectedChapter);
      let nextBookIndex = currentBookIndex;
      let nextChapter = currentChapter + direction;

      // Chapter bounds from VERSE_COUNTS (sourced from bible_common via bible_meta.js)
      const bookData = VERSE_COUNTS[selectedBook];
      if (!bookData) return;

      const maxChapter = bookData.length;

      if (nextChapter > maxChapter) {
          // Go to next book
          nextBookIndex++;
          if (nextBookIndex >= availableBooks.length) {
              nextBookIndex = 0;
              nextChapter = 1;
          } else {
              nextChapter = 1;
          }
      } else if (nextChapter < 1) {
          // Go to previous book
          nextBookIndex--;
          if (nextBookIndex < 0) return; // Beginning of Bible
          // Set to last chapter of the previous book
          const prevBook = availableBooks[nextBookIndex];
          nextChapter = VERSE_COUNTS[prevBook] ? VERSE_COUNTS[prevBook].length : 1;
      }

      const nextBook = availableBooks[nextBookIndex];
      setSelectedBook(nextBook);
      setSelectedChapter(nextChapter.toString());
      setTargetScrollVerse(`${nextBook}.${nextChapter}.1`);
      setActiveVerseId(`${nextBook}.${nextChapter}.1`);
      window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [selectedBook, selectedChapter, availableBooks]);

  const navigateVerse = useCallback((direction) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      if (!sortedVids || sortedVids.length === 0) return;
      
      let currentIndex = -1;
      if (activeVerseIdRef.current) currentIndex = sortedVids.indexOf(activeVerseIdRef.current);
      if (currentIndex === -1 && direction > 0) currentIndex = -1;
      else if (currentIndex === -1 && direction < 0) currentIndex = 0;
      
      let nextIndex = currentIndex + direction;
      
      if (nextIndex < 0) nextIndex = 0;
      if (nextIndex >= sortedVids.length) nextIndex = sortedVids.length - 1;
      
      if (nextIndex !== currentIndex) {
          const nextVid = sortedVids[nextIndex];
          if (voiceEngine.playbackStatusRef.current === 'paused') {
            userMovedWhilePausedRef.current = true;
          }
          setActiveVerseId(nextVid);
          
          // Suspend IntersectionObserver during programmatic smooth scroll (approx 500ms-800ms)
          isNavigatingRef.current = true;
          if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
          navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 800);
          
          const el = document.getElementById(`verse-${nextVid}`);
          if (el) {
              const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
              const targetY = computeVerseScrollTop(el, offset);
              window.scrollTo({ top: targetY, behavior: 'smooth' });
          }
      }
  }, [sortedVids]);

  const onStopPlayback = useCallback(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      userMovedWhilePausedRef.current = false;
      voiceEngine.stop();
      setPlaybackVerseId(null);
  }, [voiceEngine]);

  const handleDownloadAndPlay = useCallback(async (targetTierId, targetVoiceId, alreadyCached) => {
      const wasMidReading = Boolean(playbackVerseIdRef.current && !userMovedWhilePausedRef.current);
      const savedCandidate =
          (!userMovedWhilePausedRef.current && playbackVerseIdRef.current) ||
          activeVerseIdRef.current ||
          playbackVerseIdRef.current;
      if (!alreadyCached) {
          const ok = await voiceEngine.downloadVoice(targetTierId, targetVoiceId);
          if (!ok) return;
      } else {
          voiceEngine.selectTierAndVoice(targetTierId, targetVoiceId);
      }
      voiceEngine.setIsPickerOpen(false);
      const candidate = savedCandidate || activeVerseIdRef.current || playbackVerseIdRef.current;
      const startVid = (candidate && verseMap?.[candidate]) ? candidate : sortedVids[0];
      if (startVid && verseMap?.[startVid]) {
          startPlaybackFrom(startVid, !wasMidReading, {
            tierId: targetTierId,
            voiceId: targetVoiceId,
          });
      }
  }, [voiceEngine, sortedVids, verseMap, startPlaybackFrom]);

  const handleToggle = useCallback(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      if (IS_FL_EMBED || !canListen || !verseMap) return;
      const currentActive = activeVerseIdRef.current;
      const currentPlayback = playbackVerseIdRef.current;

      if (playbackStatus === 'playing' || playbackStatus === 'loading') {
          userMovedWhilePausedRef.current = false;
          pausedScrollYRef.current = window.scrollY;
          if (currentPlayback) setActiveVerseId(currentPlayback);
          voiceEngine.pause();
          return;
      }

      if (!voiceEngine.isActiveVoiceCached) {
          voiceEngine.setIsPickerOpen(true);
          return;
      }

      if (playbackStatus === 'paused') {
          const targetGroup = currentActive ? (groupedVids.find(g => g.includes(currentActive)) || [currentActive]) : null;
          const targetLeader = targetGroup ? targetGroup[0] : null;
          if (userMovedWhilePausedRef.current && targetLeader && targetLeader !== currentPlayback && verseMap[targetLeader]) {
              startPlaybackFrom(targetLeader, false);
          } else {
              const resumeVid = currentPlayback || targetLeader;
              if (resumeVid) {
                  setActiveVerseId(resumeVid);
                  scrollVerseIntoReadingView(resumeVid);
              }
              voiceEngine.resume();
          }
          return;
      }

      const startVerse = (currentActive && verseMap[currentActive]) ? currentActive : sortedVids[0];
      if (startVerse && verseMap[startVerse]) {
          startPlaybackFrom(startVerse, true);
      }
  }, [canListen, verseMap, playbackStatus, voiceEngine, groupedVids, sortedVids, startPlaybackFrom, scrollVerseIntoReadingView]);

  // Focal change: previous focal moves to the middle (compare) slot.
  const handleFocalChange = useCallback((newFocal) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      flTempFocalActiveRef.current = false;
      flSavedFocalRef.current = null;
      if (!newFocal || newFocal === focalTranslation) {
        setIsFocalOpen(false);
        return;
      }
      const prevFocal = focalTranslation;
            setFocalTranslation(newFocal);
            if (newFocal === compareTranslation) {
              if (prevFocal && prevFocal !== newFocal && availableTranslations.includes(prevFocal)) {
                setCompareTranslation(prevFocal);
              } else {
                const alt = availableTranslations.find((k) => k !== newFocal);
                if (alt) setCompareTranslation(alt);
              }
            }
      setIsFocalOpen(false);
  }, [focalTranslation, compareTranslation, availableTranslations]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName) || e.target.isContentEditable || e.ctrlKey || e.metaKey || e.altKey) return;
      switch(e.key) {
        case 'ArrowLeft': navigateChapter(-1); break;
        case 'ArrowRight': navigateChapter(1); break;
        case 'ArrowUp': e.preventDefault(); navigateVerse(-1); break;
        case 'ArrowDown': e.preventDefault(); navigateVerse(1); break;
        case 'k': case 'K': if (!IS_FL_EMBED && canListen && verseMap) handleToggle(); break;
        case 'Escape':
          if (isBrowseOpen) return;
          if (voiceEngine.isPickerOpen) {
            voiceEngine.setIsPickerOpen(false);
          } else if (isCompareOpen || isFocalOpen) {
            setIsCompareOpen(false);
            setIsFocalOpen(false);
          } else if (playbackStatus !== 'stopped') {
            onStopPlayback();
          }
          break;
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [sortedVids, playbackStatus, isBrowseOpen, isCompareOpen, isFocalOpen, navigateChapter, navigateVerse, canListen, verseMap, handleToggle, onStopPlayback, voiceEngine.isPickerOpen, voiceEngine.setIsPickerOpen]);

  return (
    <div className="min-h-screen bg-[#fdfcfb] text-stone-900 pb-20">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-[100] focus:px-4 focus:py-2 focus:bg-stone-900 focus:text-white focus:font-bold focus:rounded-md focus:outline-none focus:ring-2 focus:ring-amber-500 shadow-xl transition-all print:hidden">Skip to Content</a>
      <header className="w-full bg-white/95 border-b border-stone-200 py-1 px-2 min-[450px]:px-3 sticky top-0 z-50 backdrop-blur-md shadow-sm">
        <div className="max-w-7xl mx-auto flex flex-col min-[450px]:flex-row items-center justify-between gap-1 min-[450px]:gap-3 min-[450px]:h-10">
            {/* Top Row / Left Side */}
            <div className="flex items-center gap-2 w-full min-[450px]:w-auto justify-between min-[450px]:justify-start">
                <div className="flex items-center gap-2 overflow-x-auto no-scrollbar min-w-0">
                    <a href={IS_KIDS_MODE ? "index.html?mode=kids" : "index.html"} className="text-stone-400 hover:text-amber-600 transition-colors font-bold text-[10px] min-[450px]:text-[10px] uppercase tracking-widest flex items-center gap-1 shrink-0 px-1 py-1 border border-transparent hover:border-stone-200 rounded hidden min-[450px]:flex">
                        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 19l-7-7 7-7m8 14l-7-7 7-7" /></svg>
                        DBR
                    </a>

                    <button
                        onClick={(e) => { e.currentTarget.blur(); openBrowseDialog('testament'); }}
                        className="bg-stone-100 hover:bg-stone-200 border-none rounded text-[10px] min-[450px]:text-xs font-black uppercase tracking-tight py-1 px-2 min-[450px]:px-3 focus:ring-2 focus:ring-amber-500 transition-colors flex items-center gap-1 shrink-0"
                        aria-label="Browse Bible"
                    >
                        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" /></svg>
                        <span className="hidden min-[450px]:inline">Browse</span>
                    </button>
                    {selectedBook && selectedChapter && (
                        <div className="flex items-center text-xs min-[450px]:text-sm font-bold text-stone-600 shrink-0 uppercase tracking-tight gap-1 bg-stone-100 rounded px-0.5 relative group">
                            <button onClick={(e) => { e.currentTarget.blur(); navigateChapter(-1); }} aria-label={prevIsBook ? "Previous Book" : "Previous Chapter"} aria-keyshortcuts="ArrowLeft" title={prevIsBook ? "Previous Book (Left Arrow)" : "Previous Chapter (Left Arrow)"} className="p-1 font-black text-stone-900 hover:text-amber-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded print:hidden">
                                <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M15 19l-7-7 7-7" /></svg>
                            </button>
                            <button onClick={(e) => { e.currentTarget.blur(); openBrowseDialog('book', NT_BOOKS.has(selectedBook) ? 'NT' : 'OT', null, null); }} className="hover:text-amber-600 hover:bg-stone-200 px-1 py-0.5 rounded transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500">{BOOK_NAMES[selectedBook]}</button>
                            <button onClick={(e) => { e.currentTarget.blur(); openBrowseDialog('chapter', NT_BOOKS.has(selectedBook) ? 'NT' : 'OT', selectedBook, null); }} className="hover:text-amber-600 hover:bg-stone-200 px-1 py-0.5 rounded transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500">{selectedChapter}</button>
                            {activeVerseId && activeVerseId.split('.').length === 3 && (
                                <>
                                    <span className="text-stone-400 font-black">:</span>
                                    <button onClick={(e) => { e.currentTarget.blur(); openBrowseDialog('verse', NT_BOOKS.has(selectedBook) ? 'NT' : 'OT', selectedBook, selectedChapter); }} className="hover:text-amber-600 hover:bg-stone-200 px-1 py-0.5 rounded transition-colors focus:outline-none focus:ring-2 focus:ring-amber-500">{activeVerseId.split('.')[2]}</button>
                                </>
                            )}
                            <button onClick={(e) => { e.currentTarget.blur(); navigateChapter(1); }} aria-label={nextIsBook ? "Next Book" : "Next Chapter"} aria-keyshortcuts="ArrowRight" title={nextIsBook ? "Next Book (Right Arrow)" : "Next Chapter (Right Arrow)"} className="p-1 font-black text-stone-900 hover:text-amber-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded print:hidden">
                                <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M9 5l7 7-7 7" /></svg>
                            </button>
                        </div>
                    )}
                </div>

                {/* Slot 2 and Slot 3, phone width. Outside the scroller so the menu is not clipped. */}
                <div className="flex items-center gap-2 shrink-0 min-[450px]:hidden">
                {!IS_KIDS_MODE && availableTranslations.length > 2 && (
                  <div className="relative flex items-center">
                    <button onClick={() => { setIsCompareOpen(!isCompareOpen); setIsFocalOpen(false); }} aria-haspopup="true" aria-expanded={isCompareOpen} aria-label="Select Comparison Translation" className="flex items-center gap-1 text-[10px] font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Slot 2 Comparison Translation">
                      {compareTranslation ? compareTranslation.toUpperCase() : '-'}
                      <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 transition-transform duration-200 ${isCompareOpen ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" /></svg>
                    </button>
                    {isCompareOpen && (
                      <>
                        <div className="fixed inset-0 z-40" onClick={() => setIsCompareOpen(false)}></div>
                        <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 shadow-lg rounded-md overflow-hidden z-50">
                          {availableTranslations.filter(k => k.toLowerCase() !== String(focalTranslation || '').toLowerCase()).map(key => (
                            <button key={key} onClick={() => { handleCompareChange(key); setIsCompareOpen(false); }} className={`w-full flex items-center justify-between px-3 py-2 text-[10px] font-bold uppercase hover:bg-stone-100 focus:outline-none focus-visible:bg-stone-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-amber-500 ${String(compareTranslation || '').toLowerCase() === key.toLowerCase() ? 'text-amber-600' : 'text-stone-600'}`}>
                              <span>{key}</span>
                              {String(compareTranslation || '').toLowerCase() === key.toLowerCase() && (
                                <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3" viewBox="0 0 20 20" fill="currentColor">
                                  <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                                </svg>
                              )}
                            </button>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                )}
                {!IS_KIDS_MODE && availableTranslations.length > 0 && (
                  <div className="relative flex items-center">
                    <button onClick={() => { setIsFocalOpen(!isFocalOpen); setIsCompareOpen(false); }} aria-haspopup="true" aria-expanded={isFocalOpen} aria-label="Select Focal Translation" className="flex items-center gap-1 text-[10px] font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Select Focal (Audio) Translation">
                      {focalTranslation ? focalTranslation.toUpperCase() : '-'}
                      <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 transition-transform duration-200 ${isFocalOpen ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" /></svg>
                    </button>
                    {isFocalOpen && (
                      <>
                        <div className="fixed inset-0 z-40" onClick={() => setIsFocalOpen(false)}></div>
                        <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 shadow-lg rounded-md overflow-hidden z-50">
                          {availableTranslations.map(key => (
                            <button key={key} onClick={() => handleFocalChange(key)} className={`w-full flex items-center justify-between px-3 py-2 text-[10px] font-bold uppercase hover:bg-stone-100 focus:outline-none focus-visible:bg-stone-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-amber-500 ${focalTranslation === key ? 'text-amber-600' : 'text-stone-600'}`}>
                              <span>{key}</span>
                              {focalTranslation === key && (
                                <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3" viewBox="0 0 20 20" fill="currentColor">
                                  <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                                </svg>
                              )}
                            </button>
                          ))}
                        </div>
                      </>
                    )}
                  </div>
                 )}
                </div>
            </div>

            {/* Bottom Row / Right Side: Translation Settings & Bookmarks */}
            <div className="flex w-full min-[450px]:w-auto items-center justify-between min-[450px]:justify-end gap-2 shrink-0 mt-1 min-[450px]:mt-0">
                 <div className="flex items-center gap-2">
                     <a href={IS_KIDS_MODE ? "index.html?mode=kids" : "index.html"} className="text-stone-400 hover:text-amber-600 transition-colors font-bold text-[10px] min-[450px]:text-[10px] uppercase tracking-widest flex items-center gap-1 shrink-0 px-2 py-1 border border-transparent hover:border-stone-200 rounded min-[450px]:hidden">
                        <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M10 19l-7-7 7-7m8 14l-7-7 7-7" /></svg>
                        DBR
                    </a>

                     {/* Bookmarks */}
                     <div className="flex items-center gap-1 bg-stone-100 rounded-full px-1.5 py-0.5 border border-stone-200 shadow-sm">
                         {[1, 2, 3, 4, 5].map(slot => {
                             const bm = bookmarks[slot];
                             if (!bm) return null;
                             return (
                                 <button
                                     key={slot}
                                     onClick={() => handleNavigateToBookmark(bm.vid)}
                                     className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-black text-white ${bm.color.bg} ${bm.color.hover} transition-transform transform hover:scale-110 focus:outline-none focus:ring-2 focus:ring-offset-1 ${bm.color.ring} shadow-sm`}
                                     title={`Go to ${bm.vid.replace(/\./g, ' ')}`}
                                 >
                                     {slot}
                                 </button>
                             );
                         })}
                     </div>

                     {/* Slot 2 Selector (Desktop Compare) */}
                                    {!IS_KIDS_MODE && availableTranslations.length > 2 && (
                                        <div className="relative mr-1 hidden min-[450px]:flex items-center">
                                            <button onClick={() => { setIsCompareOpen(!isCompareOpen); setIsFocalOpen(false); }} aria-haspopup="true" aria-expanded={isCompareOpen} aria-label="Select Comparison Translation" className="flex items-center gap-1 text-[10px] min-[450px]:text-xs font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Slot 2 Comparison Translation">
                                                <span>{compareTranslation ? compareTranslation.toUpperCase() : '-'}</span>
                                                <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 text-stone-400 transition-transform ${isCompareOpen ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" /></svg>
                                            </button>
                                            {isCompareOpen && (
                                                <>
                                                    <div className="fixed inset-0 z-40" onClick={() => setIsCompareOpen(false)}></div>
                                                    <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 rounded-lg shadow-lg py-1 z-50">
                                                        {availableTranslations.filter(k => k.toLowerCase() !== String(focalTranslation || '').toLowerCase()).map(key => (
                                                            <button key={key} onClick={() => { handleCompareChange(key); setIsCompareOpen(false); }} className={`w-full text-left px-3 py-1.5 text-xs transition-colors flex items-center justify-between ${String(compareTranslation || '').toLowerCase() === key.toLowerCase() ? 'bg-amber-50/80 text-amber-900 font-bold' : 'text-stone-600 hover:bg-stone-50'}`}>
                                                                <span>{key.toUpperCase()}</span>
                                                                {String(compareTranslation || '').toLowerCase() === key.toLowerCase() && <span className="text-amber-600 text-[10px]">●</span>}
                                                            </button>
                                                        ))}
                                                    </div>
                                                </>
                                            )}
                                        </div>
                                    )}
                                    {/* Slot 3 Selector (Desktop Focal) */}
                     {!IS_KIDS_MODE && availableTranslations.length > 0 && (
                      <div className="relative mr-1 hidden min-[450px]:flex items-center">
                        <button onClick={() => { setIsFocalOpen(!isFocalOpen); setIsCompareOpen && setIsCompareOpen(false); }} aria-haspopup="true" aria-expanded={isFocalOpen} aria-label="Select Focal Translation" className="flex items-center gap-1 text-[10px] min-[450px]:text-xs font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Select Focal (Audio) Translation">
                          {focalTranslation ? focalTranslation.toUpperCase() : '-'}
                          <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 transition-transform duration-200 ${isFocalOpen ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" /></svg>
                        </button>
                        {isFocalOpen && (
                          <>
                            <div className="fixed inset-0 z-40" onClick={() => setIsFocalOpen(false)}></div>
                            <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 shadow-lg rounded-md overflow-hidden z-50">
                              {availableTranslations.map(key => (
                                <button key={key} onClick={() => handleFocalChange(key)} className={`w-full flex items-center justify-between px-3 py-2 text-[10px] font-bold uppercase hover:bg-stone-100 focus:outline-none focus-visible:bg-stone-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-amber-500 ${focalTranslation === key ? 'text-amber-600' : 'text-stone-600'}`}>
                                  <span>{key}</span>
                                  {focalTranslation === key && (
                                    <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3" viewBox="0 0 20 20" fill="currentColor">
                                      <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                                    </svg>
                                  )}
                                </button>
                              ))}
                            </div>
                          </>
                        )}
                      </div>
                     )}
                 </div>

                 {/* Compact Listen Pill & Icon-Only Offline Neural Voice Picker - Hidden in embedded Foundations Scripture Reader */}
                 {!IS_FL_EMBED && canListen && verseMap && (
                     <div className="flex items-center shrink-0">
                         {playbackStatus !== 'stopped' && (
                           <button onClick={onStopPlayback} aria-label="Stop Playback" aria-keyshortcuts="Escape" title="Stop Playback (Escape)" className="p-1 text-stone-400 hover:text-red-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500 rounded shrink-0">
                             <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="14" height="14" style={{ width: '14px', height: '14px', display: 'block' }} fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M6 18L18 6M6 6l12 12" /></svg>
                           </button>
                         )}
                         <button onClick={handleToggle} aria-keyshortcuts="k" title="Toggle Playback (k)" className={`px-2 min-[450px]:px-2.5 py-0.5 rounded-full font-black text-[10px] min-[450px]:text-[11px] leading-tight uppercase tracking-tighter transition-all shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 focus-visible:ring-offset-1 ${playbackStatus==='playing'||playbackStatus==='loading'?'bg-amber-600 text-white':'bg-stone-200 text-stone-600'} hover:opacity-90 transition-opacity`}>
                            {playbackStatus==='loading'?'Load…':playbackStatus==='playing'?'Pause':(playbackStatus==='paused'?'Resume':'Listen')}
                         </button>
                         <VoicePicker
                           tiers={voiceEngine.tiers}
                           tierId={voiceEngine.tierId}
                           voiceByTier={voiceEngine.voiceByTier}
                           isOpen={voiceEngine.isPickerOpen}
                           setIsOpen={voiceEngine.setIsPickerOpen}
                           downloadState={voiceEngine.downloadState}
                           ttsError={voiceEngine.ttsError}
                           onSelectTierAndVoice={voiceEngine.selectTierAndVoice}
                           onDownloadAndPlay={handleDownloadAndPlay}
                           onRemoveVoice={voiceEngine.removeVoice}
                         />
                     </div>
                 )}
            </div>
        </div>
      </header>


      <BibleBrowseDialog
        isOpen={isBrowseOpen}
        onClose={() => setIsBrowseOpen(false)}
        index={index}
        availableBooks={availableBooks}
        initialStep={browseInitialStep}
        initialTestament={browseInitialTestament}
        initialBook={browseInitialBook}
        initialChapter={browseInitialChapter}
        onSelect={(b, c, v) => {
            setSelectedBook(b);
            setSelectedChapter(c);
            setTargetScrollVerse(`${b}.${c}.${v}`);
        }}
      />

      <main id="main-content" tabIndex={-1} className="max-w-7xl mx-auto py-6 px-2 space-y-6 outline-none">
        {!selectedBook ? (
            <div className="text-center py-20 text-stone-400 font-serif italic">Select a book to begin</div>
        ) : loading ? (
            <Loader />
        ) : error ? (
            <div className="text-center py-10 space-y-4">
                <div className="text-red-500">{error}</div>
                <button
                    type="button"
                    onClick={() => setRetryTick((t) => t + 1)}
                    className="inline-flex items-center gap-2 px-4 py-2 bg-white border border-stone-200 rounded-md text-xs font-bold uppercase tracking-wider text-stone-600 hover:bg-stone-50 hover:text-stone-900 hover:border-stone-300 transition-all focus:outline-none focus:ring-2 focus:ring-stone-400 shadow-sm"
                >
                    Retry
                </button>
            </div>
        ) : (
            groupedVids.map(group => {
                const [gb, gc, gv] = group[0].split('.');
                const inRange = activeVerseRange && gb === activeVerseRange.book && gc === activeVerseRange.chapter && parseInt(gv, 10) >= activeVerseRange.start && parseInt(gv, 10) <= activeVerseRange.end;
                const resolvedFlSpeech = IS_FL_EMBED && flSpeechVerseId ? resolveVidInChapter(flSpeechVerseId) : null;
                const isSpeechActive = playbackStatus === 'playing' || playbackStatus === 'loading' || Boolean(resolvedFlSpeech);
                const activeSpeechVid = resolvedFlSpeech || playbackVerseId;
                const isActive = (isSpeechActive && activeSpeechVid === group[0]) || (!isSpeechActive && (activeVerseId === group[0] || !!inRange));
                return (
                <VerseGroup
                    key={group[0]}
                    group={group}
                    verseMap={verseMap}
                    dynamicSlots={dynamicSlots}
                    isActive={isActive}
                    isDimmed={isSpeechActive && activeSpeechVid !== group[0]}
                    isPlaying={isSpeechActive}
                    // ⚡ Bolt Optimization: Pass state setter directly instead of inline arrow function
                    // to maintain stable reference and prevent O(N) re-renders of React.memo component
                    onBookmark={setBookmarkDialogTarget}
                    onOpenStrongs={IS_KIDS_MODE ? null : openStrongs}
                    strongsAvailable={!!queryApiBase}
                    markStrong={isActive && studiedMark?.strong ? studiedMark.strong : null}
                    markLetters={isActive && studiedMark?.letters ? studiedMark.letters : null}
                />
                );
            })
        )}

        {selectedBook && selectedChapter && !loading && !error && (
            <div className="flex justify-center mt-12 mb-10 pb-20">
                <button
                    onClick={(e) => { e.currentTarget.blur(); navigateChapter(1); }}
                    aria-label={isEndOfBible ? "It is done. Begin Anew (Genesis 1)" : (nextIsBook ? "Next Book" : "Next Chapter")}
                    className="flex items-center gap-2 px-6 py-3 bg-white border border-stone-300 rounded-full shadow-sm text-sm font-black uppercase tracking-widest text-stone-700 hover:text-amber-600 hover:border-amber-400 hover:bg-amber-50 transition-all focus:outline-none focus:ring-4 focus:ring-amber-500/30 group"
                >
                    {isEndOfBible ? "It is done. Begin Anew (Genesis 1)" : (nextIsBook ? "Next Book" : "Next Chapter")}
                    <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 transform group-hover:translate-x-1 transition-transform" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M9 5l7 7-7 7" />
                    </svg>
                </button>
            </div>
        )}
      </main>

      {strongsVerseId && queryApiBase && (
        <StrongsPanel
          verseId={strongsVerseId}
          apiBase={queryApiBase}
                    preferredTranslation={focalTranslation}
                    verseMap={verseMap}
                    groupedVids={groupedVids}
          onClose={closeStrongs}
          onMarkWord={onMarkWord}
          onJumpVerse={(vid) => {
            const parts = String(vid).split('.');
            if (parts.length !== 3) return;
            strongsJumpVid.current = vid;
            isNavigatingRef.current = true;
            if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
            navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 800);
            setSelectedBook(parts[0]);
            setSelectedChapter(parts[1]);
            setTargetScrollVerse(vid);
            setActiveVerseId(vid);
          }}
        />
      )}

      <BookmarkDialog
          isOpen={!!bookmarkDialogTarget}
          onClose={() => setBookmarkDialogTarget(null)}
          onSave={handleSaveBookmark}
          bookmarks={bookmarks}
          targetVid={bookmarkDialogTarget}
      />

      {(() => {
        if (!IS_FL_EMBED) {
          return (
            <footer id="footer" className="fixed bottom-0 left-0 right-0 z-40 w-full bg-[#fdfcfb]/95 backdrop-blur border-t border-stone-200 px-3 py-1.5 text-[9px] text-stone-500 text-center font-serif leading-snug print:static">
              <div className="max-w-7xl mx-auto dbr-footer-legal" style={{ paddingRight: '2rem', paddingLeft: '2rem' }}>
              {IS_KIDS_MODE ? (
                <span>World English Bible (WEB) is public domain. · &copy; 2025-2026 <a href="https://mt-sin.ai" target="_blank" rel="noopener noreferrer" className="underline">Mt. Sinai LLC</a>.</span>
              ) : (
                <span>The (LSB®) Legacy Standard Bible® is copyright © 2021 by The Lockman Foundation. Used by permission. All rights reserved. Managed in partnership with Three Sixteen Publishing, Inc.{' '}LSV is © Covenant Press (CC BY-SA 4.0). KJV is public domain.</span>
              )}
              <FoundationsLibraryLink />
              </div>
              <ScrollToTop />
            </footer>
          );
        }
        const activeEmbedKeys = new Set([
          String(focalTranslation || '').toLowerCase(),
          String(compareTranslation || '').toLowerCase(),
        ]);
        const showLsb = activeEmbedKeys.has('lsb');
        const showLsv = activeEmbedKeys.has('lsv');
        if (!showLsb && !showLsv) return null;
        return (
          <footer id="footer" className="fixed bottom-0 left-0 right-0 z-40 w-full bg-[#fdfcfb]/95 backdrop-blur border-t border-stone-200 px-2 py-1 text-[8px] text-stone-500 text-center font-serif leading-tight print:static">
            <div className="max-w-7xl mx-auto">
              {showLsb && <>The (LSB®) Legacy Standard Bible® is copyright © 2021 by The Lockman Foundation. Used by permission. All rights reserved. Managed in partnership with Three Sixteen Publishing, Inc.</>}
              {showLsb && showLsv && ' '}
              {showLsv && <>LSV is © Covenant Press (CC BY-SA 4.0).</>}
            </div>
          </footer>
        );
      })()}
    </div>
  );
};

const root = createRoot(document.getElementById('root'));
root.render(<App />);
