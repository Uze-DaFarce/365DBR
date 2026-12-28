import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react';
import { createRoot } from 'react-dom/client';
import { spaceNestedQuotes, needsThinQuoteGap, computeVerseScrollTop, isPhoneLandscape, getHeaderClearance, findTopVisibleVerseId } from './speech_and_text.js';
import { useVoiceEngine } from './use_voice_engine.js';
import { VoicePicker } from './VoicePicker.jsx';

// Optional DB Strong's — loaded via classic <script src="strongs_optional.js"> (not ES import;
// esm.sh/run rewrites ./relative imports under script-0.tsx/… and breaks resolution).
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
// BOOK_NAMES is defined later; wrap so call sites can use formatVerseRef(vid).
const formatVerseRef = (vid) => formatVerseRefRaw(vid, typeof BOOK_NAMES !== 'undefined' ? BOOK_NAMES : undefined);

/** --- CONFIGURATION --- **/
const IS_KIDS_MODE = new URLSearchParams(window.location.search).get('mode') === 'kids';
const LS_PREFIX = IS_KIDS_MODE ? 'kids_' : '';
if (IS_KIDS_MODE && typeof document !== 'undefined') {
  document.documentElement.classList.add('kids-mode', 'kids-dbr-page');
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
  // Original Language (Always present as 'content')
  original: {
    source: 'original', // Explicit source key for data lookup
    label: (isHebrew) => `ORIGINAL ${isHebrew ? 'HEBREW' : 'GREEK'}`,
    isHebrewGreek: true
  },
  // English Parallels (Detected by bibleId and/or translationCode)
  lsb: {
    idPrefix: '8011347e', // DBL 8011347e1aa60e8a → api.bible-style 8011347e1aa60e8a-01
    altIds: ['8011347e1aa60e8a-01'],
    translationCode: 'LSB',
    label: 'LSB - Legacy Standard Bible',
    attribution: {
      text: '©',
      link: '#footer',
      title: 'View Copyright Information'
    }
  },
  kjv: {
            idPrefix: 'de4e12af',
            translationCode: 'KJV',
            label: 'KJV - King James Version'
          },
  lsv: {
            idPrefix: '06125ada',
            altIds: ['01b29f4b342acc35-01'],
            translationCode: 'LSV',
            label: 'LSV - Literal Standard Version',
    attribution: {
      text: '©',
      link: '#footer',
      title: 'View Copyright Information'
    }
  },
  web: {
            idPrefix: '9879dbb7',
            translationCode: 'WEB',
            label: 'WEB - World English Bible'
          },
          ylt: {
            idPrefix: 'ylt',
            translationCode: 'YLT',
            label: "YLT - Young's Literal Translation"
          },
  nlt: {
    idPrefix: 'd6e14a62',
    label: 'NLT - New Living Translation',
    attribution: {
        text: '©',
        link: '#footer', // Placeholder, would need update if NLT specific footer requirement
        title: 'View Copyright Information'
    }
  }
};

/** --- DATA UTILITIES --- **/
/**
 * English-primary verseMap (production / static JSON).
 * - English (LSB/LSV/KJV): keyed by modern English verseId (NOT org/hebrew id).
 * - Original: remapped onto those English keys via verseOrgIds.
 * - USFM title paras (style d/s/…): stored as entry.titles[], NEVER appended into verse body.
 * Fixes Psalms empty slots (org superscription with no English) and titles glued onto v.1 text.
 */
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

// Focal translation whitespace tokens at 180 wpm. Ceiling turns 11.51 into "12 min read".
const WORDS_PER_MINUTE = 180;

const countTranslationWords = (verseMap, translationKey) => {
  if (!verseMap || !translationKey) return 0;
  const code = String(translationKey).toUpperCase();
  let wordCount = 0;
  Object.values(verseMap).forEach((block) => {
    const text = extractText(block && block.verses && block.verses[code]).trim();
    if (text) wordCount += text.split(/\s+/).length;
  });
  return wordCount;
};

const readingMinutesFor = (verseMap, translationKey) => {
  const words = countTranslationWords(verseMap, translationKey);
  return words > 0 ? Math.ceil(words / WORDS_PER_MINUTE) : 0;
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


const getBasePath = () => {
    // If we are serving from a subdirectory (e.g. /0225/), we need to go up one level to access data/
    if (window.location.pathname.match(/\/(\d{4})(\/|\/index\.html)?$/)) {
        return '../';
    }
    return '';
};
const STATIC_CACHE = 'dbr-data-v1';
const canonicalCacheUrl = (url) => {
  try {
    const u = new URL(url, window.location.href);
    return u.origin + u.pathname;
  } catch (_) {
    return url;
  }
};

const fetchStaticJson = async (url, opts = {}) => {
  const { cacheOnly = false, timeoutMs = 6000 } = opts;
  const cacheKey = canonicalCacheUrl(url);
  const isSameOrigin = (() => {
    try { return new URL(cacheKey).origin === window.location.origin; } catch (_) { return false; }
  })();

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
};

const loadDailyBread = async (dateFolder, opts = {}) => {
  const basePath = getBasePath();
  const url = `${basePath}data/${dateFolder}/canonical_map.json`;
  const res = await fetchStaticJson(url, opts);

  if (!res || !res.ok) throw new Error(`Canonical data for ${dateFolder} not found.`);
  
  const canonicalMap = await res.json();
  const vids = Object.keys(canonicalMap);
  if (!vids.length) throw new Error("Empty reading map.");

  // Extract translation keys (e.g., LSB, KJV, LSV) but exclude the primary Hebrew/Greek base
  const availableKeys = Object.keys(canonicalMap[vids[0]].verses).filter(k => k !== 'HEB');

  return {
      verseMap: canonicalMap,
      availableTranslations: availableKeys
  };
};

/** --- UTILS --- **/
const calculateDate = (currentDate, direction) => {
    const month = parseInt(currentDate.substring(0, 2)) - 1; // 0-based month
    const day = parseInt(currentDate.substring(2, 4));
    const currentYear = new Date().getFullYear();
    const date = new Date(currentYear, month, day);
    date.setDate(date.getDate() + direction);
    if (date.getMonth() === 1 && date.getDate() === 29) {
        date.setDate(date.getDate() + (direction > 0 ? 1 : -1));
    }
    const nm = String(date.getMonth() + 1).padStart(2, '0');
    const nd = String(date.getDate()).padStart(2, '0');
    return `${nm}${nd}`;
};

const LinkOrButton = ({ isStatic, currentDate, direction, children, onClick, ...props }) => {
    const handleClick = (e) => {
        if (e.currentTarget instanceof HTMLElement) e.currentTarget.blur();
        if (onClick) onClick(e);
    };

    // If static, render an <a> tag for standard navigation
    if (isStatic) {
        const nextDate = calculateDate(currentDate, direction);
        return (
            <a href={`../${nextDate}/index.html`} {...props} onClick={handleClick} title={props['aria-label']}>
                {children}
            </a>
        );
    }
    // Else render button for SPA navigation
    return (
        <button onClick={handleClick} type="button" {...props}>
            {children}
        </button>
    );
};

/** --- APP COMPONENT --- **/
const BOOK_NAMES = {
  GEN: 'Genesis', EXO: 'Exodus', LEV: 'Leviticus', NUM: 'Numbers', DEU: 'Deuteronomy', JOS: 'Joshua', JDG: 'Judges', RUT: 'Ruth', '1SA': '1 Samuel', '2SA': '2 Samuel', '1KI': '1 Kings', '2KI': '2 Kings', '1CH': '1 Chronicles', '2CH': '2 Chronicles', EZR: 'Ezra', NEH: 'Nehemiah', EST: 'Esther', JOB: 'Job', PSA: 'Psalms', PRO: 'Proverbs', ECC: 'Ecclesiastes', SNG: 'Song of Solomon', ISA: 'Isaiah', JER: 'Jeremiah', LAM: 'Lamentations', EZK: 'Ezekiel', DAN: 'Daniel', HOS: 'Hosea', JOL: 'Joel', AMO: 'Amos', OBA: 'Obadiah', JON: 'Jonah', MIC: 'Micah', NAM: 'Nahum', HAB: 'Habakkuk', ZEP: 'Zephaniah', HAG: 'Haggai', ZEC: 'Zechariah', MAL: 'Malachi',
  MAT: 'Matthew', MRK: 'Mark', LUK: 'Luke', JHN: 'John', ACT: 'Acts', ROM: 'Romans', '1CO': '1 Corinthians', '2CO': '2 Corinthians', GAL: 'Galatians', EPH: 'Ephesians', PHP: 'Philippians', COL: 'Colossians', '1TH': '1 Thessalonians', '2TH': '2 Thessalonians', '1TI': '1 Timothy', '2TI': '2 Timothy', TIT: 'Titus', PHM: 'Philemon', HEB: 'Hebrews', JAS: 'James', '1PE': '1 Peter', '2PE': '2 Peter', '1JN': '1 John', '2JN': '2 John', '3JN': '3 John', JUD: 'Jude', REV: 'Revelation'
};

const BIBLE_BOOK_ORDER = [
  // OT
  "GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "RUT", "1SA", "2SA", "1KI", "2KI", "1CH", "2CH", "EZR", "NEH", "EST", "JOB", "PSA", "PRO", "ECC", "SNG", "ISA", "JER", "LAM", "EZK", "DAN", "HOS", "JOL", "AMO", "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL",
  // NT
  "MAT", "MRK", "LUK", "JHN", "ACT", "ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM", "HEB", "JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD", "REV"
];

// O(1) Lookups for Sorting
const BIBLE_BOOK_ORDER_MAP = new Map(BIBLE_BOOK_ORDER.map((b, i) => [b, i]));
const NT_BOOKS = new Set(["MAT", "MRK", "LUK", "JHN", "ACT", "ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM", "HEB", "JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD", "REV"]);

const PILL_LABELS = ['OT', 'NT', 'PS', 'PR'];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "June", "July", "Aug", "Sept", "Oct", "Nov", "Dec"];

const getSectionIndex = (vid) => {
    if (!vid) return -1;
    const book = vid.substring(0, 3);
    if (book === 'PSA') return 2;
    if (book === 'PRO') return 3;
    return NT_BOOKS.has(book) ? 1 : 0;
};

// ⚡ Bolt Optimization: Optimized VID parser to avoid array allocation from split()
const parseVid = (vid) => {
    // If it is a range (e.g. SNG.4.1-SNG.4.2), just grab the first one to determine the book
    if (vid && vid.includes('-')) vid = vid.split('-')[0];

    const dot1 = vid.indexOf('.');
    const dot2 = vid.indexOf('.', dot1 + 1);

    // Fallback for malformed VIDs (though unlikely given strict data)
    if (dot1 === -1 || dot2 === -1) {
        const parts = vid.split('.');
        return { book: parts[0], chapter: parseInt(parts[1]), verse: parseInt(parts[2]) };
    }

    return {
        book: vid.substring(0, dot1),
        chapter: parseInt(vid.substring(dot1 + 1, dot2)),
        verse: parseInt(vid.substring(dot2 + 1))
    };
};

const generateSmartLabel = (verseMap, sortedVids, focalKey) => {
    if (!verseMap) return "";

    const getEngVid = (vid) => {
        return verseMap[vid]?.displayVid || vid;
    };

    const vids = sortedVids || [];

    const sections = [[], [], [], []];
    vids.forEach(vid => sections[getSectionIndex(vid)].push(vid));

    const parts = [];
    sections.forEach((grp, idx) => {
        if (grp.length === 0) return;

        const startVid = grp[0];
        const endVid = grp[grp.length - 1];

        // English Range
        const sEngVid = getEngVid(startVid);
        const eEngVid = getEngVid(endVid);
        const sEng = parseVid(sEngVid);
        const eEng = parseVid(eEngVid);

        const sBookName = BOOK_NAMES[sEng.book] || sEng.book;
        const eBookName = BOOK_NAMES[eEng.book] || eEng.book;

        let engStr = `${sBookName} ${sEng.chapter}:${sEng.verse}`;
        if (sEngVid !== eEngVid) {
            if (sEng.book === eEng.book) {
                if (sEng.chapter === eEng.chapter) {
                    engStr += `-${eEng.verse}`;
                } else {
                    engStr += `-${eEng.chapter}:${eEng.verse}`;
                }
            } else {
                engStr += ` – ${eBookName} ${eEng.chapter}:${eEng.verse}`;
            }
        }

        // Original Range
        const sOrig = parseVid(startVid);
        const eOrig = parseVid(endVid);
        const sOrigBookName = BOOK_NAMES[sOrig.book] || sOrig.book;
        const eOrigBookName = BOOK_NAMES[eOrig.book] || eOrig.book;
        let origStr = `${sOrigBookName} ${sOrig.chapter}:${sOrig.verse}`;
        if (startVid !== endVid) {
            if (sOrig.book === eOrig.book) {
                 if (sOrig.chapter === eOrig.chapter) {
                    origStr += `-${eOrig.verse}`;
                } else {
                    origStr += `-${eOrig.chapter}:${eOrig.verse}`;
                }
            } else {
                origStr += ` – ${eOrigBookName} ${eOrig.chapter}:${eOrig.verse}`;
            }
        }

        if (engStr !== origStr) {
            const suffix = (idx === 1) ? "OG" : "OH";
            // Shorten Orig if matches Eng context
            let shortOrig = origStr;
            // 1. Same Book
            if (sOrig.book === sEng.book && (sEng.book === eEng.book) && (sOrig.book === eOrig.book)) {
                 shortOrig = shortOrig.replace(`${sOrigBookName} `, '');
            }
            parts.push(`${engStr} (${shortOrig} ${suffix}*)`);
        } else {
            parts.push(engStr);
        }
    });

    return parts.join(', ');
};
const CopyButton = ({ text, reference, version, ...props }) => {
    const [status, setStatus] = useState('idle');

    useEffect(() => {
        setStatus('idle');
    }, [text, reference]);

    const handleCopy = async (e) => {
        e.stopPropagation();
        if (!navigator.clipboard) return;
        try {
            setStatus('copying');
            const content = `${text}\n— ${reference} (${version})`;
            await navigator.clipboard.writeText(content);
            setStatus('copied');
            setTimeout(() => setStatus('idle'), 2000);
        } catch (err) {
            console.error("Failed to copy", err);
            setStatus('idle');
        }
    };

    return (
        <button
            {...props}
            onClick={handleCopy}
            type="button"
            className="ml-2 p-1 rounded hover:bg-black/5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 print:hidden"
            aria-label={status === 'copied' ? "Copied" : "Copy verse"}
            title={status === 'copied' ? "Copied!" : `Copy ${version}`}
        >
            {status === 'copied' ? (
                 <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3 text-green-600" viewBox="0 0 20 20" fill="currentColor">
                    <path fillRule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clipRule="evenodd" />
                </svg>
            ) : (
                <svg xmlns="http://www.w3.org/2000/svg" className="h-3 w-3 text-stone-400 hover:text-stone-900 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 5H6a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2v-1M8 5a2 2 0 002 2h2a2 2 0 002-2M8 5a2 2 0 012-2h2a2 2 0 012 2m0 0h2a2 2 0 012 2v3m2 4H10m0 0l3-3m-3 3l3 3" />
                </svg>
            )}
        </button>
    );
};

const BookmarkButton = React.memo(({ onBookmark, ...props }) => {
    return (
        <button {...props} onClick={(e) => { e.stopPropagation(); onBookmark(); }} type="button" className="ml-1 p-1 rounded hover:bg-black/5 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 print:hidden" aria-label="Bookmark verse" title="Bookmark verse">
            <svg className="h-3 w-3 text-stone-400 hover:text-stone-900 transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 5a2 2 0 012-2h10a2 2 0 012 2v16l-7-3.5L5 21V5z" /></svg>
        </button>
    );
});

/** Word study control — only when local query API is available. */
const StrongsButton = React.memo(({ onOpen, ...props }) => (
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
));

/**
 * Word study sheet: interactive original words (hover highlight, click to find other uses).
 * Results strip only after a word is chosen — not a debug/API dump.
 * Static JSON remains primary for the reader.
 */
function StrongsPanel({ verseId, apiBase, onClose, onJumpVerse, onMarkWord, preferredTranslation, verseMap, groupedVids }) {
    const [status, setStatus] = useState('loading'); // loading | ready | error
    const [error, setError] = useState(null);
    const [payload, setPayload] = useState(null);
    const [hoverKey, setHoverKey] = useState(null);
    const [selected, setSelected] = useState(null); // { strong, surface, order }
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
                if (!cancelled) {
                    setPayload(data);
                    setStatus('ready');
                }
            } catch (e) {
                if (!cancelled) {
                    setError(e.message || String(e));
                    setStatus('error');
                }
            }
        })();
        return () => { cancelled = true; };
    }, [verseId, apiBase, onMarkWord]);

    useEffect(() => {
        const onKey = (e) => {
            if (e.key === 'Escape') {
                if (selected) {
                    setSelected(null);
                    setPlaceLists([]);
                    onMarkWord?.(null);
                } else {
                    onClose();
                }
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
        if (!hits || !hits.length) {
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
        <div
            ref={panelRef}
            role="dialog"
            aria-modal="false"
            aria-label={`Word study for ${humanRef}`}
            tabIndex={-1}
            className="fixed bottom-0 inset-x-0 z-[60] print:hidden outline-none"
        >
            <div className="max-w-7xl mx-auto px-2 pb-2 md:pb-3">
                <div className="bg-white border border-stone-200 shadow-2xl rounded-t-xl md:rounded-xl max-h-[48vh] md:max-h-[52vh] flex flex-col overflow-hidden">
                    <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-stone-100 bg-stone-50 shrink-0">
                        <div className="min-w-0">
                            <div className="text-[10px] uppercase font-bold tracking-wide text-stone-400">Word study</div>
                            <div className="text-sm font-serif font-bold truncate text-stone-900">{humanRef}</div>
                        </div>
                        <button
                            type="button"
                            onClick={onClose}
                            className="shrink-0 px-2.5 py-1 text-[11px] font-semibold text-stone-600 hover:text-stone-900 border border-stone-200 rounded-md bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
                            aria-label="Done"
                        >
                            Done
                        </button>
                    </div>
                    <div className="overflow-y-auto p-3 md:p-4 space-y-3 text-stone-800">
                      {englishBody && (
                        <p className="text-sm md:text-base font-serif text-stone-800 leading-snug">
                          {focalCode === 'WEB' ? spaceNestedQuotes(englishBody) : englishBody}
                        </p>
                      )}
                        {status === 'loading' && (
                            <p className="text-sm text-stone-500 font-serif italic">Loading…</p>
                        )}
                        {status === 'error' && (
                            <p className="text-sm text-red-600">Word study is unavailable right now.</p>
                        )}
                        {status === 'ready' && (
                            <>
                                {tokens.length === 0 ? (
                                    <p className="text-sm text-stone-500">No original-language words are stored for this verse.</p>
                                ) : (
                                    <div>
                                        {withStrong && (
                                            <p className="text-[11px] text-stone-400 mb-2">
                                                Hover a word to highlight · click a word to read the notes on it
                                            </p>
                                        )}
                                        {/* Flowing original line — RTL for Hebrew, LTR for Greek */}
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
                                                            onClick={(e) => {
                                                                if (!openable) return;
                                                                e.stopPropagation();
                                                                loadStrong(t);
                                                            }}
                                                            onMouseEnter={() => setHoverKey(key)}
                                                            onMouseLeave={() => setHoverKey(null)}
                                                            onFocus={() => setHoverKey(key)}
                                                            onBlur={() => setHoverKey(null)}
                                                            title={tip}
                                                            aria-label={tip}
                                                            className={`inline rounded-sm px-0.5 transition-colors duration-100 align-baseline ${
                                                                openable
                                                                    ? 'cursor-pointer focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500'
                                                                    : 'cursor-default'
                                                            } ${
                                                                isSel
                                                                    ? 'bg-amber-300 text-stone-900 ring-1 ring-amber-500'
                                                                    : isHover && openable
                                                                      ? 'bg-amber-200 text-stone-900'
                                                                      : openable
                                                                        ? 'hover:bg-amber-100'
                                                                        : ''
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
                                            <p className="text-[11px] text-stone-400 mt-2">
                                                Word numbers are not available for these original words.
                                            </p>
                                        )}
                                    </div>
                                )}
                                {/* Results only after a word is clicked */}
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

    const handleVerseClick = (e) => {
        if (isPlaying) return;
        const selection = window.getSelection();
        if (selection && selection.type === 'Range' && selection.toString().length > 0) return;
        const el = document.getElementById(`verse-${vid}`);
        if (el) {
            const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
            const targetY = computeVerseScrollTop(el, offset);
            window.scrollTo({ top: targetY, behavior: 'smooth' });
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

// Helper to format MMDD into a human date like "Jan 2nd"
const formatDate = (mmdd) => {
  const m = parseInt(mmdd.substring(0, 2)) - 1;
  const d = parseInt(mmdd.substring(2, 4));
  const j = d % 10, k = d % 100;
  let suffix = "th";
  if (j == 1 && k != 11) suffix = "st";
  else if (j == 2 && k != 12) suffix = "nd";
  else if (j == 3 && k != 13) suffix = "rd";
  return `${MONTHS[m]} ${d}${suffix}`;
};

const Loader = () => (
  <div role="status" aria-live="polite" className="flex flex-col items-center justify-center py-20 md:py-32">
    <div className="w-8 h-8 border-2 border-stone-200 border-t-stone-800 rounded-full animate-spin mb-4"></div>
    <p className="text-stone-500 font-serif italic text-xs uppercase tracking-widest">Loading God's Word</p>
  </div>
);

const ErrorDisplay = ({ error, date, onRetry }) => (
  <div className="flex flex-col items-center justify-center py-12 px-4 text-center animate-in fade-in zoom-in duration-300">
    <div className="w-12 h-12 bg-red-50 text-red-500 rounded-full flex items-center justify-center mb-4 ring-1 ring-red-100">
        <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
        </svg>
    </div>
    <h3 className="text-lg font-serif font-bold text-stone-800 mb-2">Reading Unavailable</h3>
    <p className="text-stone-500 text-sm mb-6 max-w-xs mx-auto leading-relaxed">
        We couldn't load the reading for <span className="font-semibold text-stone-700">{formatDate(date)}</span>.
        {error ? ` (${error})` : " It might be missing or you may be offline."}
    </p>
    <button
        onClick={onRetry}
        className="inline-flex items-center gap-2 px-4 py-2 bg-white border border-stone-200 rounded-md text-xs font-bold uppercase tracking-wider text-stone-600 hover:bg-stone-50 hover:text-stone-900 hover:border-stone-300 transition-all focus:outline-none focus:ring-2 focus:ring-stone-400 focus:ring-offset-1 shadow-sm"
    >
        <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
        </svg>
        Retry Connection
    </button>
  </div>
);

const SECTION_THEMES = [
  { bg: 'bg-amber-600', shadow: 'shadow-amber-500/50', hover: 'hover:bg-amber-700', text: 'text-amber-600', ring: 'focus-visible:ring-amber-500' }, // OT
  { bg: 'bg-blue-600', shadow: 'shadow-blue-500/50', hover: 'hover:bg-blue-700', text: 'text-blue-600', ring: 'focus-visible:ring-blue-500' },   // NT
  { bg: 'bg-rose-600', shadow: 'shadow-rose-500/50', hover: 'hover:bg-rose-700', text: 'text-rose-600', ring: 'focus-visible:ring-rose-500' },   // Psalms
  { bg: 'bg-emerald-600', shadow: 'shadow-emerald-500/50', hover: 'hover:bg-emerald-700', text: 'text-emerald-600', ring: 'focus-visible:ring-emerald-500' } // Proverbs
];

const FOCAL_THEMES = [
  // OT (Amber)
  {
    bg: 'bg-amber-100',
    border: 'border-amber-500',
    ring: 'ring-amber-500/50',
    text: 'text-amber-700',
    linkHover: 'hover:text-amber-600',
    linkRing: 'focus-visible:ring-amber-500'
  },
  // NT (Blue)
  {
    bg: 'bg-blue-100',
    border: 'border-blue-500',
    ring: 'ring-blue-500/50',
    text: 'text-blue-700',
    linkHover: 'hover:text-blue-600',
    linkRing: 'focus-visible:ring-blue-500'
  },
  // Psalms (Rose)
  {
    bg: 'bg-rose-100',
    border: 'border-rose-500',
    ring: 'ring-rose-500/50',
    text: 'text-rose-700',
    linkHover: 'hover:text-rose-600',
    linkRing: 'focus-visible:ring-rose-500'
  },
  // Proverbs (Emerald)
  {
    bg: 'bg-emerald-100',
    border: 'border-emerald-500',
    ring: 'ring-emerald-500/50',
    text: 'text-emerald-700',
    linkHover: 'hover:text-emerald-600',
    linkRing: 'focus-visible:ring-emerald-500'
  }
];

const ReadingProgress = React.memo(({ sectionIndex }) => {
  const barRef = useRef(null);
  // Default to OT theme if sectionIndex is invalid or initial
  const theme = SECTION_THEMES[sectionIndex] || SECTION_THEMES[0];

  useEffect(() => {
    let ticking = false;
    const updateWidth = () => {
       if (barRef.current) {
          const scrollHeight = document.body.scrollHeight - window.innerHeight;
          if (scrollHeight > 0) {
            const scrolled = (window.scrollY / scrollHeight) * 100;
            const val = Math.min(100, Math.max(0, scrolled));
            barRef.current.style.width = `${val}%`;
            barRef.current.setAttribute('aria-valuenow', Math.round(val));
          }
       }
       ticking = false;
    };

    const handleScroll = () => {
      if (!ticking) {
        window.requestAnimationFrame(updateWidth);
        ticking = true;
      }
    };

    window.addEventListener('scroll', handleScroll, { passive: true });
    updateWidth(); // Initial check
    return () => window.removeEventListener('scroll', handleScroll);
  }, []);

  return (
    <div className="absolute bottom-0 left-0 right-0 h-[3px] bg-transparent pointer-events-none z-50 print:hidden flex justify-center">
      <div className="w-full max-w-7xl h-full relative">
        <div
            ref={barRef}
            className={`h-full w-0 transition-all duration-300 ease-out shadow-lg ${theme.bg} ${theme.shadow}`}
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={0}
            aria-label={`Reading Progress (Current Section: ${['Old Testament', 'New Testament', 'Psalms', 'Proverbs'][sectionIndex] || 'Unknown'})`}
        />
      </div>
    </div>
  );
});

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

const BookmarkDialog = React.memo(({ isOpen, onClose, onSave, bookmarks, targetVid }) => {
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
                                        aria-label={`Select slot ${slot}`}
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
});

const Header = React.memo(({
  isStatic,
  currentDate,
  todayString,
  formattedDate,
  navigateDate,
  setCurrentDate,
  labelParts,
  activeSectionIndex,
  scrollToSection,
  availableTranslations,
  compareTranslation,
  focalTranslation,
  isCompareOpen,
  setIsCompareOpen,
  isFocalOpen,
  setIsFocalOpen,
  setCompareTranslation,
  handleFocalChange,
  playbackStatus,
  onStopPlayback,
  handleToggle,
  hasUsableVoice,
  voicePickerProps,
  bookmarks
}) => {
  const handleNavigateToBookmark = (vid) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const parts = vid.split('.');
      if (parts.length === 3) {
          window.location.href = `bible.html?${IS_KIDS_MODE ? 'mode=kids&' : ''}book=${parts[0]}&chapter=${parts[1]}&verse=${parts[2]}`;
      } else {
          window.location.href = IS_KIDS_MODE ? 'bible.html?mode=kids' : 'bible.html';
      }
  };

  // Safe fallback to prevent rendering crash if bookmarks is undefined
  const safeBookmarks = bookmarks || {};

  return (
      <header className="w-full bg-white/95 border-b border-stone-200 py-1 px-2 min-[450px]:px-3 sticky top-0 z-50 backdrop-blur-md shadow-sm print:static print:border-none print:shadow-none">
        <div className="max-w-7xl mx-auto flex flex-col min-[450px]:flex-row items-center justify-between gap-1 min-[450px]:gap-3 min-[450px]:h-10">

          {/* Row 1 (Mobile) / Left Side (Desktop) */}
          <div className="flex items-center justify-between min-[450px]:justify-start gap-1 min-w-0 w-full min-[450px]:w-auto flex-1">
             <div className="flex items-center gap-1 min-w-0 flex-1">
                 <div className="flex items-center bg-stone-100 rounded-md px-0.5 relative group shrink-0">
                   <LinkOrButton isStatic={isStatic} currentDate={currentDate} direction={-1} onClick={() => navigateDate(-1)} aria-label="Previous Day" aria-keyshortcuts="ArrowLeft" className="p-1 font-black text-stone-900 hover:text-amber-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded print:hidden"><svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={4} d="M15 19l-7-7 7-7" /></svg></LinkOrButton>
                   <h1 className="text-[11px] min-[450px]:text-sm font-black text-stone-900 uppercase whitespace-nowrap flex items-center">
                      {currentDate === todayString ? (
                          <span className="px-1 cursor-default">{formattedDate}</span>
                      ) : (
                          <button
                              onClick={(e) => { e.currentTarget.blur(); setCurrentDate(todayString); window.scrollTo({ top: 0 }); }}
                              title="Jump to Today"
                              aria-label={`Current reading: ${formattedDate}. Click to jump to Today.`}
                              className="px-1 hover:text-amber-600 uppercase transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded flex items-center gap-1"
                          >
                              {formattedDate}
                              <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-3 w-3 print:hidden" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9" /></svg>
                          </button>
                      )}
                   </h1>
                   <LinkOrButton isStatic={isStatic} currentDate={currentDate} direction={1} onClick={() => navigateDate(1)} aria-label="Next Day" aria-keyshortcuts="ArrowRight" className="p-1 font-black text-stone-900 hover:text-amber-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 rounded print:hidden"><svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={4} d="M9 5l7 7-7 7" /></svg></LinkOrButton>
                 </div>

                 <a href={IS_KIDS_MODE ? "bible.html?mode=kids" : "bible.html"} className="hidden min-[450px]:flex items-center gap-1 px-2 py-1 text-[10px] font-black uppercase text-stone-400 hover:text-amber-600 transition-colors tracking-widest border border-transparent hover:border-stone-200 rounded print:hidden" aria-label="Switch to Bible Browser" title="Switch to Bible Browser">
                    <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" /></svg>
                    <span className="hidden min-[450px]:inline">Browse</span>
                 </a>
                 <div className="flex items-center justify-center min-[450px]:justify-start gap-1 min-w-0 overflow-hidden print:hidden flex-1 kids-dbr-pills">
                    {labelParts.map((part, i) => {
                      const isActive = activeSectionIndex === i;
                      const isClickable = !isActive && playbackStatus !== 'playing';
                      const sectionNames = ['Old Testament', 'New Testament', 'Psalms', 'Proverbs'];

                      return (
                        <button
                            key={i}
                            type="button"
                            onClick={(e) => { e.currentTarget.blur(); scrollToSection(i); }}
                            title={isClickable ? `Jump to ${sectionNames[i]}` : ''}
                            aria-label={isActive ? `Current section: ${sectionNames[i]}` : `Jump to ${sectionNames[i]}`}
                            aria-current={isActive ? 'step' : undefined}
                            aria-disabled={!isClickable && !isActive}
                            className={`transition-all duration-500 flex items-center shrink-0 focus:outline-none focus-visible:ring-2 ${SECTION_THEMES[i]?.ring || 'focus-visible:ring-amber-500'} ${isActive
                                ? `${SECTION_THEMES[i]?.bg || 'bg-amber-600'} px-2 py-0.5 rounded-full shadow-sm cursor-default`
                                : isClickable
                                    ? 'px-1.5 py-0.5 rounded hover:bg-stone-200 cursor-pointer text-stone-500 hover:text-stone-800'
                                    : 'px-1.5 py-0.5 rounded cursor-default text-stone-400 opacity-50'
                            }`}
                        >
                            {isActive
                                ? <span className="text-[10px] min-[450px]:text-xs font-bold text-white whitespace-nowrap">{part}</span>
                                : <span className="text-[9px] font-black uppercase tracking-tighter">{PILL_LABELS[i]}</span>
                            }
                        </button>
                      );
                    })}
                 </div>
             </div>

          </div>

          {/* Row 2 (Mobile) / Right Side (Desktop) */}
          <div className="flex items-center justify-between min-[450px]:justify-end gap-2 shrink-0 print:hidden w-full min-[450px]:w-auto mt-1 min-[450px]:mt-0">
             <div className="flex items-center gap-2">
                 <a href={IS_KIDS_MODE ? "bible.html?mode=kids" : "bible.html"} className="min-[450px]:hidden flex items-center gap-1 px-2 py-1 text-[10px] font-black uppercase text-stone-400 hover:text-amber-600 transition-colors tracking-widest border border-transparent hover:border-stone-200 rounded print:hidden" aria-label="Switch to Bible Browser" title="Switch to Bible Browser">
                    <svg className="h-3 w-3" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 6.253v13m0-13C10.832 5.477 9.246 5 7.5 5S4.168 5.477 3 6.253v13C4.168 18.477 5.754 18 7.5 18s3.332.477 4.5 1.253m0-13C13.168 5.477 14.754 5 16.5 5c1.747 0 3.332.477 4.5 1.253v13C19.832 18.477 18.247 18 16.5 18c-1.746 0-3.332.477-4.5 1.253" /></svg>
                    <span className="hidden min-[450px]:inline">Browse</span>
                 </a>

                 {/* Bookmarks (Mobile Only - positioned before Focal Dropdown per spec) */}
                 <div className="flex min-[450px]:hidden items-center gap-1 bg-stone-100 rounded-full px-1.5 py-0.5 border border-stone-200 shadow-sm">
                     {[1, 2, 3, 4, 5].map(slot => {
                         const bm = safeBookmarks[slot];
                         if (!bm) return null;
                         return (
                             <button
                                 key={slot}
                                 onClick={() => handleNavigateToBookmark(bm.vid)}
                                 aria-label={`Go to bookmark in slot ${slot}`}
                                 className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-black text-white ${bm.color.bg} ${bm.color.hover} transition-transform transform hover:scale-110 focus:outline-none focus:ring-2 focus:ring-offset-1 ${bm.color.ring} shadow-sm`}
                                 title={`Go to ${bm.vid.replace(/\./g, ' ')}`}
                             >
                                 {slot}
                             </button>
                         );
                     })}
                 </div>

             {/* Slot 2 Selector (Middle) */}
             {!IS_KIDS_MODE && (availableTranslations.length > 2 ? (
              <div className="relative">
                <button onClick={() => { setIsCompareOpen(!isCompareOpen); setIsFocalOpen(false); }} aria-haspopup="true" aria-expanded={isCompareOpen} aria-label="Select Comparison Translation" className="flex items-center gap-1 text-[10px] min-[450px]:text-xs font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Select Translation for Middle Slot">
                  {compareTranslation ? compareTranslation.toUpperCase() : '-'}
                  <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 transition-transform duration-200 ${isCompareOpen ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" /></svg>
                </button>
                {isCompareOpen && (
                  <>
                    <div className="fixed inset-0 z-40" onClick={() => setIsCompareOpen(false)}></div>
                    <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 shadow-lg rounded-md overflow-hidden z-50">
                      {availableTranslations.filter(k => k !== focalTranslation).map(key => (
                        <button key={key} aria-label={`Select translation ${key}`} onClick={(e) => { e.currentTarget.blur(); setCompareTranslation(key); setIsCompareOpen(false); }} className={`w-full flex items-center justify-between px-3 py-2 text-[10px] font-bold uppercase hover:bg-stone-100 focus:outline-none focus-visible:bg-stone-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-amber-500 ${compareTranslation === key ? 'text-amber-600' : 'text-stone-600'}`}>
                          <span>{key}</span>
                          {compareTranslation === key && (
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
             ) : (
                availableTranslations.length > 1 && (
                  <span className="text-[10px] min-[450px]:text-xs font-black uppercase text-stone-600 cursor-default" title="Middle Slot (Fixed)">
                    {compareTranslation ? compareTranslation.toUpperCase() : '-'}
                  </span>
                )
             ))}

                 {/* Slot 3 Selector (Focal) */}
                 {!IS_KIDS_MODE && availableTranslations.length > 0 && (
                  <div className="relative mr-1">
                    <button onClick={() => { setIsFocalOpen(!isFocalOpen); setIsCompareOpen(false); }} aria-haspopup="true" aria-expanded={isFocalOpen} aria-label="Select Focal Translation" className="flex items-center gap-1 text-[10px] min-[450px]:text-xs font-black uppercase text-stone-600 hover:text-stone-900 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 rounded" title="Select Focal (Audio) Translation">
                      {focalTranslation ? focalTranslation.toUpperCase() : '-'}
                      <svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" className={`h-3 w-3 transition-transform duration-200 ${isFocalOpen ? 'rotate-180' : ''}`} viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M5.293 7.293a1 1 0 011.414 0L10 10.586l3.293-3.293a1 1 0 111.414 1.414l-4 4a1 1 0 01-1.414 0l-4-4a1 1 0 010-1.414z" clipRule="evenodd" /></svg>
                    </button>
                    {isFocalOpen && (
                      <>
                        <div className="fixed inset-0 z-40" onClick={() => setIsFocalOpen(false)}></div>
                        <div className="absolute right-0 top-full mt-1 w-24 bg-white border border-stone-200 shadow-lg rounded-md overflow-hidden z-50">
                          {availableTranslations.map(key => (
                            <button key={key} aria-label={`Select translation ${key}`} onClick={() => handleFocalChange(key)} className={`w-full flex items-center justify-between px-3 py-2 text-[10px] font-bold uppercase hover:bg-stone-100 focus:outline-none focus-visible:bg-stone-100 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-amber-500 ${focalTranslation === key ? 'text-amber-600' : 'text-stone-600'}`}>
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

                 {/* Bookmarks (Desktop Only - positioned after Focal Dropdown per spec) */}
                 <div className="hidden min-[450px]:flex items-center gap-1 bg-stone-100 rounded-full px-1.5 py-0.5 border border-stone-200 shadow-sm">
                     {[1, 2, 3, 4, 5].map(slot => {
                         const bm = safeBookmarks[slot];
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

             </div>

             {/* Compact Listen Pill & Icon-Only Offline Neural Voice Picker */}
             {hasUsableVoice && (
               <div className="flex items-center shrink-0">
                   {playbackStatus !== 'stopped' && <button onClick={onStopPlayback} aria-label="Stop Playback" aria-keyshortcuts="Escape" title="Stop Playback (Escape)" className="p-1 text-stone-400 hover:text-red-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-500 rounded shrink-0"><svg aria-hidden="true" xmlns="http://www.w3.org/2000/svg" width="14" height="14" style={{ width: '14px', height: '14px', display: 'block' }} fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M6 18L18 6M6 6l12 12" /></svg></button>}
                   <button onClick={handleToggle} aria-keyshortcuts="k" title="Toggle Playback (k)" className={`px-2 min-[450px]:px-2.5 py-0.5 rounded-full font-black text-[10px] min-[450px]:text-[11px] leading-tight uppercase tracking-tighter transition-all shrink-0 focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-500 focus-visible:ring-offset-1 ${playbackStatus === 'playing' || playbackStatus === 'loading' ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600'}`}>{playbackStatus === 'loading' ? 'Load…' : playbackStatus === 'playing' ? 'Pause' : playbackStatus === 'paused' ? 'Resume' : 'Listen'}</button>
                   {voicePickerProps && <VoicePicker {...voicePickerProps} />}
               </div>
             )}
          </div>
        </div>
        <ReadingProgress sectionIndex={activeSectionIndex} />
      </header>
  );
});

const FoundationsLibraryLink = () => (
  <a href="/fl/" className="dbr-fl-link" aria-label="Foundations Library" title="Foundations Library">
    <span className="dbr-fl-wide">Foundations Library ↗</span>
    <span className="dbr-fl-mid">Foundations ↗</span>
    <span className="dbr-fl-narrow">FL ↗</span>
  </a>
);

const Footer = React.memo(({ isStatic, currentDate, readingLabel, readingTime, navigateDate, navigateVerse, handleToggle, hasUsableVoice }) => {
  return (
    <footer id="footer" className="fixed bottom-0 left-0 right-0 z-50 w-full bg-stone-100/95 backdrop-blur border-t border-stone-200 py-1 px-1 shadow-[0_-4px_6px_-1px_rgba(0,0,0,0.1)] print:static print:shadow-none">
      <div className="max-w-7xl mx-auto text-[8px] md:text-[8px] text-stone-500 leading-tight text-center font-serif" style={{ paddingRight: '2rem', paddingLeft: '2rem' }}>
        <span className="font-serif italic block mb-0.5 tracking-widest text-stone-400 max-w-xl mx-auto">
            {readingLabel}
            {readingTime > 0 && <span className="opacity-75"> · {readingTime} min read</span>}
        </span>

        <div className="hidden md:flex justify-center gap-3 md:gap-4 my-1 text-[9px] text-stone-400 font-mono uppercase tracking-wider select-none print:hidden flex-wrap">
          <LinkOrButton isStatic={isStatic} currentDate={currentDate} direction={-1} onClick={() => navigateDate(-1)} aria-label="Previous Day (Shortcut: Left Arrow)" className="flex items-center gap-1 hover:text-stone-600 transition-colors cursor-pointer group focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-400 rounded"><kbd className="font-sans border border-stone-300 rounded px-1 min-w-[1.2em] text-center group-hover:border-stone-400 group-hover:bg-white transition-colors">←</kbd> Day</LinkOrButton>
          <LinkOrButton isStatic={isStatic} currentDate={currentDate} direction={1} onClick={() => navigateDate(1)} aria-label="Next Day (Shortcut: Right Arrow)" className="flex items-center gap-1 hover:text-stone-600 transition-colors cursor-pointer group focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-400 rounded"><kbd className="font-sans border border-stone-300 rounded px-1 min-w-[1.2em] text-center group-hover:border-stone-400 group-hover:bg-white transition-colors">→</kbd> Day</LinkOrButton>
          <button onClick={(e) => { e.currentTarget.blur(); navigateVerse(-1); }} type="button" aria-label="Previous Verse (Shortcut: Up Arrow)" className="flex items-center gap-1 hover:text-stone-600 transition-colors cursor-pointer group focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-400 rounded"><kbd className="font-sans border border-stone-300 rounded px-1 min-w-[1.2em] text-center group-hover:border-stone-400 group-hover:bg-white transition-colors">↑</kbd> Verse</button>
          <button onClick={(e) => { e.currentTarget.blur(); navigateVerse(1); }} type="button" aria-label="Next Verse (Shortcut: Down Arrow)" className="flex items-center gap-1 hover:text-stone-600 transition-colors cursor-pointer group focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-400 rounded"><kbd className="font-sans border border-stone-300 rounded px-1 min-w-[1.2em] text-center group-hover:border-stone-400 group-hover:bg-white transition-colors">↓</kbd> Verse</button>
          {hasUsableVoice && <button onClick={handleToggle} type="button" aria-label="Toggle Playback (Shortcut: K)" className="flex items-center gap-1 hover:text-stone-600 transition-colors cursor-pointer group focus:outline-none focus-visible:ring-2 focus-visible:ring-stone-400 rounded"><kbd className="font-sans border border-stone-300 rounded px-1 min-w-[1.2em] text-center group-hover:border-stone-400 group-hover:bg-white transition-colors">K</kbd> Play</button>}
          <FoundationsLibraryLink />
        </div>

        {IS_KIDS_MODE ? (
          <div className="flex flex-wrap items-center justify-center gap-2 text-[10px]">
            <span>World English Bible (WEB) is public domain.</span>
            <span>·</span>
            <span>&copy; 2025-2026 <a href="https://mt-sin.ai" target="_blank" rel="noopener noreferrer" className="underline">Mt. Sinai LLC</a>.</span>
            <span className="md:hidden">·</span>
            <span className="md:hidden"><FoundationsLibraryLink /></span>
          </div>
        ) : (
        <>
        <div className="hidden md:block">
          <p className="mb-1 text-[9px] text-stone-500">
              The <strong>(LSB®) Legacy Standard Bible®</strong> is copyright © 2021 by The Lockman Foundation. Used by permission. All rights reserved. Managed in partnership with Three Sixteen Publishing, Inc.
              The <strong>Literal Standard Version (LSV)</strong> is © Covenant Press (CC BY-SA 4.0).
              The <strong>King James Version (KJV)</strong> and <strong>WEB</strong> are public domain.
          </p>
          <div className="pt-1 border-t border-stone-200 text-stone-400 flex justify-center gap-2">
              <span>{readingLabel}</span>
              <span>·</span>
              <span>* OH = Original Hebrew / OG = Original Greek versification.</span>
              <span>·</span>
              <span>&copy; 2025-2026 <a href="https://mt-sin.ai" target="_blank" rel="noopener noreferrer" className="text-stone-400 underline">Mt. Sinai LLC</a>.</span>
          </div>
        </div>

        {/* Mobile Simplified Footer */}
        <div className="md:hidden flex flex-col items-center gap-1 text-[8px] text-stone-400">
            <div>
              LSB® © Lockman Foundation · LSV © Covenant Press · <a href="https://mt-sin.ai" target="_blank" rel="noopener noreferrer" className="text-stone-400 underline">&copy; Mt. Sinai LLC</a>
            </div>
            <div className="text-[7px] opacity-75 inline-flex items-center justify-center gap-1 max-w-full">
              <span>* OH = Orig. Hebrew / OG = Orig. Greek</span>
              <span aria-hidden="true">·</span>
              <FoundationsLibraryLink />
            </div>
        </div>
        </>
        )}
      </div>
      <ScrollToTop />
    </footer>
  );
});

const ScrollToTop = React.memo(() => {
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
});

const App = () => {
  // Helper to resolve initial state from URL -> LocalStorage -> Today
  const getInitialState = () => {
    // 1. Load Saved Session First (to get preferences & history)
    let savedState = {};
    try {
        const saved = localStorage.getItem(`${LS_PREFIX}biblical_reading_state`);
        if (saved) savedState = JSON.parse(saved);
    } catch (e) { console.warn("Failed to load saved state", e); }

    // 2. Determine Date (URL > Saved > Today)
    let initialDate = savedState.date;

    const params = new URLSearchParams(window.location.search);
    const urlDate = params.get('startDate');
    if (urlDate && /^\d{4}$/.test(urlDate)) {
        initialDate = urlDate;
    }

    // Support Path-based routing (Static Site Generation)
    // Format: /365DBR/0224/ or /0224/
    const pathMatch = window.location.pathname.match(/\/(\d{4})(\/|\/index\.html)?$/);
    if (pathMatch) {
        initialDate = pathMatch[1];
    }

    if (!initialDate || !/^\d{4}$/.test(initialDate)) {
        const now = new Date();
        const month = String(now.getMonth() + 1).padStart(2, '0');
        const day = String(now.getDate()).padStart(2, '0');
        initialDate = `${month}${day}`;
    }

    // 3. Resolve Verse ID from History
    // Check if we have a saved spot for this SPECIFIC date in history
    let initialVerseId = null;
    if (savedState.history && savedState.history[initialDate]) {
        initialVerseId = savedState.history[initialDate];
    } else if (savedState.date === initialDate && savedState.verseId) {
        // Fallback to legacy single-verseId if history missing but date matches
        initialVerseId = savedState.verseId;
    }

    return {
        ...savedState,
        date: initialDate,
        verseId: initialVerseId
    };
  };

  const initialState = useMemo(() => getInitialState(), []);

  const todayString = useMemo(() => {
    const now = new Date();
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${m}${d}`;
  }, []);

  const [verseMap, setVerseMap] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retryTick, setRetryTick] = useState(0);

  const [currentDate, setCurrentDate] = useState(() => {
      const params = new URLSearchParams(window.location.search);
      const d = params.get('d');
      return d || initialState.date;
  });

  // ⚡ Bolt Optimization: Memoize formatted date string to avoid parsing/formatting on every render frame
  const formattedDate = useMemo(() => formatDate(currentDate), [currentDate]);
  const [activeVerseId, setActiveVerseId] = useState(initialState.verseId || null); // Visual position (scroll tracking)
  const activeVerseIdRef = useRef(activeVerseId);
  const isNavigatingRef = useRef(false);
  const navigationTimeoutRef = useRef(null);
  useEffect(() => { activeVerseIdRef.current = activeVerseId; }, [activeVerseId]);

  const [playbackVerseId, setPlaybackVerseId] = useState(null); // Where playback is at
  const playbackVerseIdRef = useRef(playbackVerseId);
  useEffect(() => { playbackVerseIdRef.current = playbackVerseId; }, [playbackVerseId]);
  const userMovedWhilePausedRef = useRef(false);
  const pausedScrollYRef = useRef(0);

  const scrollVerseIntoReadingView = useCallback((vid) => {
    if (!vid) return;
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
      // Re-verify after React renders playing header/card state so focal verse is never clipped or off-screen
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

  const handleVerseSpeechStart = useCallback((leaderVid) => {
    const changed = playbackVerseIdRef.current !== leaderVid;
    setPlaybackVerseId(leaderVid);
    setActiveVerseId(leaderVid);
    if (changed) {
      scrollVerseIntoReadingView(leaderVid);
    }
  }, [scrollVerseIntoReadingView]);

  const handleSpeechPlaybackEnd = useCallback(() => {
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
  });
  const { playbackStatus, canListen: hasUsableVoice } = voiceEngine;
  
  // Dynamic State for Translation Slots
  const [availableTranslations, setAvailableTranslations] = useState([]);
  const [focalTranslation, setFocalTranslation] = useState(IS_KIDS_MODE ? 'web' : (initialState.focal || null)); // Slot 3 (Bottom)
  const [compareTranslation, setCompareTranslation] = useState(initialState.compare || null); // Slot 2 (Middle)
  const readingTime = useMemo(
    () => readingMinutesFor(verseMap, IS_KIDS_MODE ? 'web' : focalTranslation),
    [verseMap, focalTranslation]
  );

  // Scroll target for restoration
  const [targetScrollVerse, setTargetScrollVerse] = useState(initialState.verseId || null);

  // Bookmarks State
  const [bookmarks, setBookmarks] = useState({});
  const [bookmarkDialogTarget, setBookmarkDialogTarget] = useState(null);

  const closeBookmarkDialog = useCallback(() => setBookmarkDialogTarget(null), []);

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

  // Close Strong's panel during audio playback (do not fight playVerse UX)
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
      const loadBookmarks = () => {
          try {
              const saved = localStorage.getItem(`${LS_PREFIX}bible_browser_bookmarks`);
              if (saved) setBookmarks(JSON.parse(saved));
          } catch (e) { console.warn("Failed to load bookmarks", e); }
      };

      loadBookmarks();

      window.addEventListener('bookmarksUpdated', loadBookmarks);
      window.addEventListener('storage', (e) => {
          if (e.key === `${LS_PREFIX}bible_browser_bookmarks`) loadBookmarks();
      });

      return () => {
          window.removeEventListener('bookmarksUpdated', loadBookmarks);
          window.removeEventListener('storage', loadBookmarks);
      };
  }, []);

  const handleSaveBookmark = useCallback((slot, vid, color) => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      setBookmarks(prevBookmarks => {
          const newBookmarks = { ...prevBookmarks };
          if (!vid) {
              delete newBookmarks[slot];
          } else {
              newBookmarks[slot] = { vid, color };
          }
          localStorage.setItem(`${LS_PREFIX}bible_browser_bookmarks`, JSON.stringify(newBookmarks));
          window.dispatchEvent(new Event('bookmarksUpdated'));
          return newBookmarks;
      });
  }, []);

  // Check if running in Static Mode (preloaded data present)
  // We use a ref to track if we *started* with preloaded data, but strictly checking DOM is fine.
  const isStatic = !!document.getElementById('preloaded-data') || new URLSearchParams(window.location.search).get('static') === 'true';

  // Persistence with Smart Debounce
  // ⚡ Bolt Optimization: Debounce scroll updates (activeVerseId) to prevent blocking main thread with synchronous localStorage writes.
  // Immediate saves are still performed for critical user actions (Date/Translation changes).
  const prevDate = useRef(currentDate);
  const prevFocal = useRef(focalTranslation);
  const prevCompare = useRef(compareTranslation);

  useEffect(() => {
      if (loading) return;

      const isCriticalChange = (
          currentDate !== prevDate.current ||
          focalTranslation !== prevFocal.current ||
          compareTranslation !== prevCompare.current
      );

      const save = () => {
          // Smart Bookmark: Only save progress if reading today or in the past.
          // This prevents "looking ahead" (e.g., previewing tomorrow) from overwriting your actual spot.
          // Translation preferences (focal/compare) are always saved.
          const today = new Date();
          // Reset time to ensure we compare just dates
          today.setHours(0, 0, 0, 0);

          // Smart Bookmark: Use dynamic year to compare dates correctly
          const currentYear = today.getFullYear();
          const currentMonth = parseInt(currentDate.substring(0, 2)) - 1;
          const currentDay = parseInt(currentDate.substring(2, 4));

          // Construct View Date using current year
          const viewDate = new Date(currentYear, currentMonth, currentDay);

          // Handle Year Wrap for View Date (e.g. Viewing Jan 01 when Today is Dec 31)
          // If Today is Dec and View is Jan, View is clearly Next Year
          if (today.getMonth() === 11 && currentMonth === 0) {
              viewDate.setFullYear(currentYear + 1);
          }
          // If Today is Jan and View is Dec, View is clearly Last Year (Past)
          else if (today.getMonth() === 0 && currentMonth === 11) {
              viewDate.setFullYear(currentYear - 1);
          }

          // Construct Max Allowed Date (Today + 1 Day)
          const maxAllowedDate = new Date(today);
          maxAllowedDate.setDate(today.getDate() + 1);

          // Logic: Save verseId ONLY if viewDate <= maxAllowedDate
          const isFuture = viewDate > maxAllowedDate;

          const state = {
              date: currentDate,
              focal: focalTranslation,
              compare: compareTranslation,
              // If viewing future, preserve the LAST SAVED verseId (from initial load or previous save)
              // rather than overwriting it with the future date's scroll position.
              // However, we only have 'activeVerseId' or 'targetScrollVerse' here.
              // We need to know what the *persisted* verseId was if we want to "not save" the new one.
              // Actually, simply NOT updating the 'verseId' field in the new state object would delete it if we overwrite.
              // So we should read the OLD state to preserve it?
              // No, simpler: If future, just save the preferences, BUT keep the date synced?
              // User requirement: "If they look ahead... they will have to remember where they were."
              // Wait, the user said: "I am trying to keep track of where they are in their reading, not in their looking ahead."
              // This implies we should NOT update the 'date' and 'verseId' in localStorage if they are just peeking.
              // BUT, if we don't save 'date', when they reload, they will be back at the old date.
              // This might be what they want? "Smart Bookmark" usually implies "save my place in the book", not "save which page I'm looking at right now".

              // Let's interpret "Smart Bookmark" strictly:
              // 1. Always save TRANSLATION preferences (focal/compare).
              // 2. If Date <= Today: Save Date + VerseID.
              // 3. If Date > Today: Do NOT save Date + VerseID (keep the old ones in localStorage).

              // Implementation: Read existing state to merge? Or just conditional update?
              // LocalStorage is a key-value store. We overwrite the whole JSON.
          };

          // We need to fetch the PREVIOUSLY SAVED state to preserve it if we are "looking ahead".
          let previousState = {};
          try {
              previousState = JSON.parse(localStorage.getItem(`${LS_PREFIX}biblical_reading_state`) || '{}');
          } catch (e) {}

          const newState = {
              ...previousState, // Keep old date/verse if we don't overwrite them
              focal: focalTranslation,
              compare: compareTranslation
          };

          if (!isFuture) {
              // We are in the past/present -> Update Reading Progress
              newState.date = currentDate;
              newState.verseId = activeVerseId || targetScrollVerse;

              // Update History
              if (!newState.history) newState.history = {};
              if (newState.verseId) {
                  newState.history[currentDate] = newState.verseId;
              }
          }

          localStorage.setItem(`${LS_PREFIX}biblical_reading_state`, JSON.stringify(newState));

          // Update refs to current state
          prevDate.current = currentDate;
          prevFocal.current = focalTranslation;
          prevCompare.current = compareTranslation;
      };

      if (isCriticalChange) {
          save();
      } else {
          // Debounce scroll updates
          const handler = setTimeout(save, 500);
          return () => clearTimeout(handler);
      }
  }, [currentDate, focalTranslation, compareTranslation, activeVerseId, loading]);

  // URL Sync
  useEffect(() => {
      const url = new URL(window.location);
      if (url.searchParams.get('startDate') !== currentDate) {
          url.searchParams.set('startDate', currentDate);
          window.history.pushState({}, '', url);
      }

      // Reset or Restore Active Verse State on Date Change
      // This is critical to prevent stale state from previous day being saved to new day.
      // We check if we have a history entry for the NEW date.
      let historyVerse = null;
      try {
          const s = JSON.parse(localStorage.getItem(`${LS_PREFIX}biblical_reading_state`) || '{}');
          if (s.history && s.history[currentDate]) {
              historyVerse = s.history[currentDate];
          }
      } catch (e) {}

      // If we have history, we set it (so it highlights/saves correctly).
      // If not, we set null (so we start fresh at top).
      // Note: targetScrollVerse handles the initial scroll, but activeVerseId needs to be in sync for state saving.
      setActiveVerseId(historyVerse);

  }, [currentDate]);

  // Scroll Restoration
  useEffect(() => {
      if (!loading && targetScrollVerse && verseMap) {
          const el = document.getElementById(`verse-${targetScrollVerse}`);
          if (el) {
              const offset = IS_KIDS_MODE ? getHeaderClearance(60) : 60;
              const targetY = computeVerseScrollTop(el, offset);
              isNavigatingRef.current = true;
              if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
              navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 900);
              setActiveVerseId(targetScrollVerse);
              window.scrollTo({ top: targetY, behavior: IS_KIDS_MODE ? 'auto' : 'smooth' });
              setTargetScrollVerse(null);
          }
      }
  }, [loading, targetScrollVerse, verseMap]);

  // Dropdown States
  const [isCompareOpen, setIsCompareOpen] = useState(false);
  const [isFocalOpen, setIsFocalOpen] = useState(false);
  const isTransitioningRef = useRef(false);

  // Focal change: previous focal moves to the middle (compare) slot.
  // e.g. LSV focal + KJV middle → pick KJV focal ⇒ middle becomes LSV.
  const handleFocalChange = useCallback((newFocal) => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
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

  // getSectionIndex moved outside App

  const sortedVids = useMemo(() => {
    if (!verseMap) return [];
    return Object.keys(verseMap).sort((a, b) => {
      // ⚡ Bolt Optimization: Use fast substring(0,3) for book extraction and manual integer parsing
      // instead of slow localeCompare(numeric:true) and split(). 25x faster for large sets.

      const bookA = a.substring(0, 3);
      const bookB = b.substring(0, 3);

      // 1. Primary Sort: By Section (OT, NT, Psalms, Proverbs)
      // Inline getSectionIndex logic to reuse bookA/bookB
      const getW = (bk) => (bk === 'PSA' ? 2 : bk === 'PRO' ? 3 : NT_BOOKS.has(bk) ? 1 : 0);
      const wA = getW(bookA);
      const wB = getW(bookB);
      if (wA !== wB) return wA - wB;

      // 2. Secondary Sort: By Book Order (Canonical)
      if (bookA !== bookB) {
        return (BIBLE_BOOK_ORDER_MAP.get(bookA) ?? 999) - (BIBLE_BOOK_ORDER_MAP.get(bookB) ?? 999);
      }

      // 3. Tertiary Sort: By Chapter/Verse (Numeric)
      // Since books are equal, we can skip the first 4 chars "XXX."
      const dotA = a.indexOf('.', 4);
      const dotB = b.indexOf('.', 4);

      const chA = parseInt(a.substring(4, dotA));
      const chB = parseInt(b.substring(4, dotB));

      if (chA !== chB) return chA - chB;

      const vA = parseInt(a.substring(dotA + 1));
      const vB = parseInt(b.substring(dotB + 1));

      return vA - vB;
    });
  }, [verseMap]);

  // ⚡ Bolt Optimization: Calculate reading label during render to avoid extra commit/render cycle.
  // This ensures the label is ready on first paint after data load.
  const readingLabel = useMemo(() =>
      generateSmartLabel(verseMap, sortedVids, focalTranslation),
  [verseMap, sortedVids, focalTranslation]);

  const labelParts = useMemo(() => readingLabel.split(',').map(s => s.trim()), [readingLabel]);
  const activeSectionIndex = useMemo(() => getSectionIndex(playbackStatus === 'playing' ? playbackVerseId || sortedVids[0] : activeVerseId || sortedVids[0]), [playbackStatus, playbackVerseId, activeVerseId, sortedVids]);

  // Dynamically generate the slots based on the selected focal/compare translations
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
        middle: {
            source: compareTranslation,
            label: compareConfig?.label || compareTranslation.toUpperCase(),
            isHebrewGreek: false
        },
        bottom: {
            source: focalTranslation,
            label: focalConfig?.label || focalTranslation.toUpperCase(),
            isFocal: true,
            isHebrewGreek: false,
            attribution: focalConfig?.attribution
        }
    };
  }, [focalTranslation, compareTranslation]);

  // Grouping Logic is now handled by the backend canonical_map.json
  useEffect(() => {
    if (IS_KIDS_MODE && !activeVerseId && sortedVids && sortedVids.length > 0) {
      setActiveVerseId(sortedVids[0]);
    }
  }, [sortedVids, activeVerseId]);

  const groupedVids = useMemo(() => {
      if (!sortedVids || !sortedVids.length) return [];
      return sortedVids.map(vid => [vid]);
  }, [sortedVids]);

  useEffect(() => {
    const handleVerseClickedEvent = (e) => {
      if (e?.detail?.vid) {
        if (playbackStatus === 'paused') userMovedWhilePausedRef.current = true;
        isNavigatingRef.current = true;
        if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
        navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 750);
        setActiveVerseId(e.detail.vid);
      }
    };
    window.addEventListener('verseclicked', handleVerseClickedEvent);
    if (playbackStatus === 'playing' || playbackStatus === 'loading' || loading || !verseMap || groupedVids.length === 0) {
      return () => window.removeEventListener('verseclicked', handleVerseClickedEvent);
    }
    const observer = IS_KIDS_MODE
      ? null
      : new IntersectionObserver((entries) => {
          // Suspend observer during programmatic scroll to prevent bounce-back and skipped verses
          if (isNavigatingRef.current) {
            if (playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
              pausedScrollYRef.current = window.scrollY;
            }
            return;
          }
          // While paused, keep activeVerseId locked to the paused playback verse until the user actually scrolls (>30px)
          if (playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
            if (Math.abs(window.scrollY - pausedScrollYRef.current) <= 30) return;
            userMovedWhilePausedRef.current = true;
          }

          // Use scrollHeight and Math.ceil/floor tolerance for cross-browser sub-pixel accuracy
          if (Math.ceil(window.innerHeight + window.scrollY) >= document.documentElement.scrollHeight - 50) {
              return; // Let handleScroll manage the final verse
          }

          const intersecting = entries.filter(e => e.isIntersecting);
          if (intersecting.length > 0) {
            const bestEntry = intersecting.sort((a, b) => Math.abs(a.boundingClientRect.top - 120) - Math.abs(b.boundingClientRect.top - 120))[0];
            setActiveVerseId(bestEntry.target.id.replace('verse-', ''));
          }
        }, { rootMargin: '-15% 0px -70% 0px', threshold: 0 });
    if (observer) {
      groupedVids.forEach((group) => {
        const vid = group[0]; // Observe the group container ID
        const el = document.getElementById(`verse-${vid}`);
        if (el) observer.observe(el);
      });
    }

    let kidsScrollRaf = null;
    const handleScroll = () => {
      if (isNavigatingRef.current) {
        if (playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
          pausedScrollYRef.current = window.scrollY;
        }
        return;
      }
      if (playbackStatus === 'paused' && !userMovedWhilePausedRef.current) {
        if (Math.abs(window.scrollY - pausedScrollYRef.current) > 30) {
          userMovedWhilePausedRef.current = true;
        } else {
          return;
        }
      }
      if (Math.ceil(window.innerHeight + window.scrollY) >= document.documentElement.scrollHeight - 50) {
         // Prevent snapping to the last verse if the currently active verse is already fully visible on screen.
         // This preserves keyboard/click navigation for short verses at the end of the page.
         if (activeVerseIdRef.current) {
             const activeEl = document.getElementById(`verse-${activeVerseIdRef.current}`);
             if (activeEl) {
                 const rect = activeEl.getBoundingClientRect();
                 // If the active verse is visible within the viewport (allowing some margin for sticky headers)
                 const topMargin = IS_KIDS_MODE ? getHeaderClearance(60) - 10 : 50;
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
          if (isNavigatingRef.current) return;
          const topVid = findTopVisibleVerseId(groupedVids, getHeaderClearance(60));
          if (topVid && topVid !== activeVerseIdRef.current) {
            setActiveVerseId(topVid);
          }
        });
      }
    };
    window.addEventListener('scroll', handleScroll, { passive: true });

    return () => {
        if (observer) observer.disconnect();
        if (kidsScrollRaf) cancelAnimationFrame(kidsScrollRaf);
        window.removeEventListener('scroll', handleScroll);
        window.removeEventListener('verseclicked', handleVerseClickedEvent);
    };
  }, [playbackStatus, loading, verseMap, groupedVids]);

  const onStopPlayback = useCallback(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    userMovedWhilePausedRef.current = false;
    voiceEngine.stop();
    setPlaybackVerseId(null);
  }, [voiceEngine]);

  const buildDailySpeechQueue = useCallback((startVid, prevSectionVid = null) => {
    if (!verseMap || !groupedVids.length) return [];
    const focalSlot = dynamicSlots.bottom;
    if (!focalSlot) return [];
    const src = focalSlot.source === 'original' ? 'HEB' : focalSlot.source.toUpperCase();

    const startGroup = groupedVids.find((g) => g.includes(startVid)) || groupedVids[0];
    const startIdx = Math.max(0, groupedVids.findIndex((g) => g[0] === startGroup[0]));

    let prevSec = prevSectionVid ? getSectionIndex(prevSectionVid) : -1;
    const queueItems = [];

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

      const currentIdx = getSectionIndex(leaderVid);
      if (currentIdx !== prevSec) {
        const sectionGroups = groupedVids.filter((g) => getSectionIndex(g[0]) === currentIdx);
        const sStartVid = sectionGroups[0][0];
        const sLastGroup = sectionGroups[sectionGroups.length - 1];
        const sEndVid = sLastGroup[sLastGroup.length - 1];
        const getEnglishVid = (v) => verseMap[v]?.displayVid || v;
        const [book, ch, verse] = getEnglishVid(sStartVid).split('.');
        const [endBook, endCh, endVerse] = getEnglishVid(sEndVid).split('.');

        let introText = '';
        if (currentIdx === 0) {
          introText = `Today's reading from the Old Testament, ${BOOK_NAMES[book] || book} chapter ${ch} verse ${verse}`;
        } else if (currentIdx === 1) {
          introText = `Today's reading from the New Testament, ${BOOK_NAMES[book] || book} chapter ${ch} verse ${verse}`;
        } else if (currentIdx === 2) {
          introText = `Today's reading from the Psalms, chapter ${ch} verse ${verse}`;
        } else {
          introText = `Today's reading from the Proverbs, chapter ${ch} verse ${verse}`;
        }

        if (sStartVid !== sEndVid) {
          if (book !== endBook) {
            introText += ` to ${BOOK_NAMES[endBook] || endBook} chapter ${endCh} verse ${endVerse}`;
          } else if (endCh !== ch) {
            introText += ` to chapter ${endCh} verse ${endVerse}`;
          } else {
            introText += ` to verse ${endVerse}`;
          }
        }
        queueItems.push({ id: `intro-${leaderVid}`, vid: leaderVid, isIntro: true, text: introText });
        prevSec = currentIdx;
      }

      queueItems.push({ id: `verse-${leaderVid}`, vid: leaderVid, text: rawText });
    }
    return queueItems;
  }, [verseMap, groupedVids, dynamicSlots]);

  const startPlaybackFrom = useCallback((startVid, prevSectionVid = null, voiceOverride = null) => {
    const items = buildDailySpeechQueue(startVid, prevSectionVid);
    if (!items.length) return;
    userMovedWhilePausedRef.current = false;
    const firstVid = items[0].vid;
    setPlaybackVerseId(firstVid);
    setActiveVerseId(firstVid);
    scrollVerseIntoReadingView(firstVid);
    voiceEngine.playItems(items, 0, voiceOverride);
  }, [buildDailySpeechQueue, voiceEngine, scrollVerseIntoReadingView]);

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
      startPlaybackFrom(startVid, wasMidReading ? startVid : null, {
        tierId: targetTierId,
        voiceId: targetVoiceId,
      });
    }
  }, [voiceEngine, sortedVids, verseMap, startPlaybackFrom]);

  const handleToggle = useCallback(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    if (!hasUsableVoice || !verseMap) return;

    const currentActive = activeVerseIdRef.current;
    const currentPlayback = playbackVerseIdRef.current;

    if (playbackStatus === 'playing' || playbackStatus === 'loading') {
      userMovedWhilePausedRef.current = false;
      pausedScrollYRef.current = window.scrollY;
      if (currentPlayback) setActiveVerseId(currentPlayback);
      voiceEngine.pause();
      isTransitioningRef.current = false;
      return;
    }

    if (!voiceEngine.isActiveVoiceCached) {
      voiceEngine.setIsPickerOpen(true);
      return;
    }

    if (playbackStatus === 'paused') {
      const targetGroup = currentActive ? (groupedVids.find((g) => g.includes(currentActive)) || [currentActive]) : null;
      const targetLeader = targetGroup ? targetGroup[0] : null;
      if (userMovedWhilePausedRef.current && targetLeader && targetLeader !== currentPlayback && verseMap[targetLeader]) {
        isTransitioningRef.current = true;
        startPlaybackFrom(targetLeader, currentPlayback);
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

    isTransitioningRef.current = true;
    const startVerse = (currentActive && verseMap[currentActive]) ? currentActive : sortedVids[0];
    if (startVerse && verseMap[startVerse]) {
      startPlaybackFrom(startVerse, null);
    }
  }, [hasUsableVoice, verseMap, playbackStatus, voiceEngine, groupedVids, sortedVids, startPlaybackFrom, scrollVerseIntoReadingView]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || e.target.isContentEditable || e.ctrlKey || e.metaKey || e.altKey) return;
      switch(e.key) {
        case 'ArrowLeft': navigateDate(-1); break;
        case 'ArrowRight': navigateDate(1); break;
        case 'ArrowUp': e.preventDefault(); navigateVerse(-1); break;
        case 'ArrowDown': e.preventDefault(); navigateVerse(1); break;
        case 'k': case 'K': if (hasUsableVoice) handleToggle(); break;
        case 'Escape':
          if (voiceEngine.isPickerOpen) { voiceEngine.setIsPickerOpen(false); }
          else if (isCompareOpen || isFocalOpen) { setIsCompareOpen(false); setIsFocalOpen(false); }
          else if (playbackStatus !== 'stopped') { onStopPlayback(); }
          break;
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [currentDate, playbackStatus, isCompareOpen, isFocalOpen, sortedVids, verseMap, hasUsableVoice, handleToggle, onStopPlayback, voiceEngine.isPickerOpen, voiceEngine.setIsPickerOpen]);

  useEffect(() => {
    let isMounted = true;
    const initDay = async () => {
      setLoading(true);
      setError(null);
      voiceEngine.stop();
      setPlaybackVerseId(null);
      setActiveVerseId(null);
      try {
        const data = await loadDailyBread(currentDate);
        if (!isMounted) return;
        setVerseMap(data.verseMap);
        setAvailableTranslations(data.availableTranslations);

        // Smart Defaults: 
        // 1. Try to keep current selection if valid.
        // 2. Fallback to LSB, then LSV, then KJV if available.
        // 3. Fallback to first available.
        const keys = data.availableTranslations;
        if (keys.length > 0) {
           const pickDefaultFocal = () => keys.includes('lsb') ? 'lsb' : (keys.includes('lsv') ? 'lsv' : keys[0]);
           let newFocal = keys.includes(focalTranslation) ? focalTranslation : pickDefaultFocal();
           let newCompare = keys.includes(compareTranslation) ? compareTranslation : (keys.includes('kjv') ? 'kjv' : keys.find(k => k !== newFocal) || keys[0]);
           
           // If we only have one translation, ensure both slots aren't empty (though rendering handles this)
           if (newCompare === newFocal && keys.length > 1) {
              newCompare = keys.find(k => k !== newFocal);
           }

           setFocalTranslation(newFocal);
           setCompareTranslation(newCompare);
        }

        setLoading(false);

        if (!isStatic && !navigator.webdriver && navigator.onLine !== false) {
          prefetchTimer = setTimeout(() => {
            if (!isMounted || navigator.onLine === false) return;
            const basePath = getBasePath();
            const warmDays = new Set([
              calculateDate(currentDate, -1),
              calculateDate(currentDate, 1),
              todayString,
            ]);
            warmDays.delete(currentDate);
            warmDays.forEach((d) => {
              fetchStaticJson(`${basePath}data/${d}/canonical_map.json`, { timeoutMs: 5000 }).catch(() => {});
            });
            fetchStaticJson(`${basePath}data/readings.json`, { timeoutMs: 5000 }).catch(() => {});
            fetchStaticJson(`${basePath}data/chapter_days.json`, { timeoutMs: 5000 }).catch(() => {});
          }, 2000);
        }
      } catch (err) {
        console.error("Data loading error:", err);
        if (isMounted) {
            setError(err.message || "Unknown error occurred while loading reading.");
            setLoading(false);
        }
      }
    };
    let prefetchTimer = null;
    initDay();
    return () => {
      isMounted = false;
      if (prefetchTimer) clearTimeout(prefetchTimer);
    };
  }, [currentDate, retryTick]);
  
  const navigateDate = useCallback((direction) => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    // If static mode, navigation is handled by LinkOrButton hrefs unless we intercept here.
    // Since we want full page reload for static, we let default happen?
    // Actually LinkOrButton handles rendering. If we click a button (SPA), we run this.
    // If we click a link (Static), we run this IF onClick is attached.
    // In LinkOrButton, we pass `undefined` for onClick if static. So this won't run.

    // Legacy logic for SPA mode:
    const nextDate = calculateDate(currentDate, direction);
    setCurrentDate(nextDate);
    window.scrollTo({ top: 0 });
  }, [currentDate]);

  const navigateVerse = useCallback((direction) => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    if (!sortedVids || sortedVids.length === 0) return;

    // Find current index
    let currentIndex = -1;
    if (activeVerseIdRef.current) {
        currentIndex = sortedVids.indexOf(activeVerseIdRef.current);
    }
    // If no active verse (e.g., at very top), assume first verse is next logical step
    if (currentIndex === -1 && direction > 0) currentIndex = -1;
    else if (currentIndex === -1 && direction < 0) currentIndex = 0;

    let nextIndex = currentIndex + direction;

    // Bounds check
    if (nextIndex < 0) nextIndex = 0;
    if (nextIndex >= sortedVids.length) nextIndex = sortedVids.length - 1;

    if (nextIndex !== currentIndex) {
        const nextVid = sortedVids[nextIndex];
        if (voiceEngine.playbackStatusRef.current === 'paused') {
          userMovedWhilePausedRef.current = true;
        }
        // ⚡ Bolt Optimization: Update state immediately so subsequent key presses have correct reference context
        // and the UI highlights the target verse even if smooth scrolling lands outside the observer rootMargin.
        setActiveVerseId(nextVid);

        // Suspend IntersectionObserver during programmatic smooth scroll (approx 500ms-700ms)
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

  const scrollToSection = useCallback((index) => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    if (playbackStatus === 'playing' || activeSectionIndex === index) return;
    if (playbackStatus === 'paused') userMovedWhilePausedRef.current = true;
    const targetVid = sortedVids.find(vid => getSectionIndex(vid) === index);
    if (targetVid) {
      const el = document.getElementById(`verse-${targetVid}`);
      if (el) {
          const rect = el.getBoundingClientRect();
          const absoluteTop = window.scrollY + rect.top;
          if (IS_KIDS_MODE) {
              const hdr = document.querySelector('header');
              const offset = (hdr ? hdr.offsetHeight : 56) + 12;
              isNavigatingRef.current = true;
              if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
              setActiveVerseId(targetVid);
              window.scrollTo({ top: Math.max(0, absoluteTop - offset), behavior: 'auto' });
              navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 500);
          } else {
              const targetY = absoluteTop - 60;
              window.scrollTo({ top: targetY, behavior: 'smooth' });
          }
      }
    }
  }, [playbackStatus, activeSectionIndex, sortedVids]);

  const voicePickerProps = useMemo(() => ({
    tiers: voiceEngine.tiers,
    tierId: voiceEngine.tierId,
    voiceByTier: voiceEngine.voiceByTier,
    isOpen: voiceEngine.isPickerOpen,
    setIsOpen: voiceEngine.setIsPickerOpen,
    downloadState: voiceEngine.downloadState,
    ttsError: voiceEngine.ttsError,
    onSelectTierAndVoice: voiceEngine.selectTierAndVoice,
    onDownloadAndPlay: handleDownloadAndPlay,
    onRemoveVoice: voiceEngine.removeVoice,
  }), [
    voiceEngine.tiers,
    voiceEngine.tierId,
    voiceEngine.voiceByTier,
    voiceEngine.isPickerOpen,
    voiceEngine.setIsPickerOpen,
    voiceEngine.downloadState,
    voiceEngine.ttsError,
    voiceEngine.selectTierAndVoice,
    handleDownloadAndPlay,
    voiceEngine.removeVoice,
  ]);

  return (
    <div className="min-h-screen bg-[#fdfcfb] text-stone-900 pb-12">
      <a href="#main-content" className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-[100] focus:px-4 focus:py-2 focus:bg-stone-900 focus:text-white focus:font-bold focus:rounded-md focus:outline-none focus:ring-2 focus:ring-amber-500 shadow-xl transition-all print:hidden">Skip to Content</a>
      <Header
        isStatic={isStatic}
        currentDate={currentDate}
        todayString={todayString}
        formattedDate={formattedDate}
        navigateDate={navigateDate}
        setCurrentDate={setCurrentDate}
        labelParts={labelParts}
        activeSectionIndex={activeSectionIndex}
        scrollToSection={scrollToSection}
        availableTranslations={availableTranslations}
        compareTranslation={compareTranslation}
        focalTranslation={focalTranslation}
        isCompareOpen={isCompareOpen}
        setIsCompareOpen={setIsCompareOpen}
        isFocalOpen={isFocalOpen}
        setIsFocalOpen={setIsFocalOpen}
        setCompareTranslation={setCompareTranslation}
        handleFocalChange={handleFocalChange}
        playbackStatus={playbackStatus}
        onStopPlayback={onStopPlayback}
        handleToggle={handleToggle}
        hasUsableVoice={hasUsableVoice}
        voicePickerProps={voicePickerProps}
        bookmarks={bookmarks}
      />

      <main id="main-content" tabIndex={-1} className="max-w-7xl mx-auto py-3 md:py-6 px-2 pb-32 md:pb-40 space-y-6 md:space-y-10 outline-none">
        {loading ? (
          <Loader />
        ) : error ? (
          <ErrorDisplay error={error} date={currentDate} onRetry={() => setRetryTick((t) => t + 1)} />
        ) : groupedVids.map(group => {
            const vid = group[0];
            const isPlaying = playbackStatus === 'playing' || playbackStatus === 'loading';
            // ⚡ Bolt Optimization: Short-circuit includes() checks for single-item groups (99% of cases).
            // This avoids O(N) array scans in the hot render path.
            const isCurrentGroup = isPlaying ? (playbackVerseId === vid || (group.length > 1 && group.includes(playbackVerseId))) : false;
            const isActive = isPlaying ? isCurrentGroup : (activeVerseId === vid || (group.length > 1 && group.includes(activeVerseId)));
            const isDimmed = isPlaying && !isCurrentGroup;
            const effectiveActive = (IS_KIDS_MODE && !isPlaying) ? (getSectionIndex(vid) === activeSectionIndex) : isActive;

            return (
                <VerseGroup
                    key={vid}
                    group={group}
                    verseMap={verseMap}
                    dynamicSlots={dynamicSlots}
                    isActive={effectiveActive}
                    isDimmed={isDimmed}
                    isPlaying={isPlaying}
                    // ⚡ Bolt Optimization: Pass state setter directly instead of inline arrow function
                    // to maintain stable reference and prevent O(N) re-renders of React.memo component
                    onBookmark={setBookmarkDialogTarget}
                    onOpenStrongs={IS_KIDS_MODE ? null : openStrongs}
                    strongsAvailable={!!queryApiBase}
                    markStrong={isActive && studiedMark?.strong ? studiedMark.strong : null}
                    markLetters={isActive && studiedMark?.letters ? studiedMark.letters : null}
                />
            );
        })}
        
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
            const el = document.getElementById(`verse-${vid}`);
            if (!el) return;
            strongsJumpVid.current = vid;
            isNavigatingRef.current = true;
            if (navigationTimeoutRef.current) clearTimeout(navigationTimeoutRef.current);
            navigationTimeoutRef.current = setTimeout(() => { isNavigatingRef.current = false; }, 800);
            const rect = el.getBoundingClientRect();
            window.scrollTo({ top: window.scrollY + rect.top - 60, behavior: 'smooth' });
            setActiveVerseId(vid);
          }}
        />
      )}

      <BookmarkDialog
          isOpen={!!bookmarkDialogTarget}
          onClose={closeBookmarkDialog}
          onSave={handleSaveBookmark}
          bookmarks={bookmarks}
          targetVid={bookmarkDialogTarget}
      />

      <Footer
        isStatic={isStatic}
        currentDate={currentDate}
        readingLabel={readingLabel}
        readingTime={readingTime}
        navigateDate={navigateDate}
        navigateVerse={navigateVerse}
        handleToggle={handleToggle}
        hasUsableVoice={hasUsableVoice}
      />
    </div>
  );
};

const root = createRoot(document.getElementById('root'));
root.render(<App />);
