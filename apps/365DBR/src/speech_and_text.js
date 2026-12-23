/**
 * Shared Scripture Reader typography & Text-to-Speech utilities
 * used by Daily Reading (index.jsx) and Browse Bible (bible.jsx).
 *
 * Speech sanitization & voice filtering are shared monorepo-wide from /tts/mts-tts.js.
 */

export {
  NEURAL_LEXICON_OVERRIDES,
  sanitizeForSpeech,
  selectUsableEnglishVoice,
} from '../../mtsinai/tts/mts-tts.js';

const DOUBLE_QUOTES = new Set(['\u201C', '\u201D', '"']);
const SINGLE_QUOTES = new Set(['\u2018', '\u2019', "'"]);

/**
 * Separates adjacent double/single quotation marks (e.g. “‘“ -> “ ‘ “ and ’” -> ’ ”)
 * with a thin space (U+2009), matching LSB typography so nested quotes in WEB
 * do not visually merge into double-double quotes without altering any words or punctuation.
 */
export function spaceNestedQuotes(text) {
  if (!text) return '';
  return String(text)
    .replace(/([\u201C\u201D"])([\u2018\u2019'])/g, '$1\u2009$2')
    .replace(/([\u2018\u2019'])([\u201C\u201D"])/g, '$1\u2009$2');
}

function firstVisibleChar(node) {
  if (!node) return '';
  if (node.type === 'text') return (node.text || '').slice(0, 1);
  const items = node.items || [];
  for (let i = 0; i < items.length; i++) {
    const ch = firstVisibleChar(items[i]);
    if (ch) return ch;
  }
  return '';
}

function lastVisibleChar(node) {
  if (!node) return '';
  if (node.type === 'text') return (node.text || '').slice(-1);
  const items = node.items || [];
  for (let i = items.length - 1; i >= 0; i--) {
    const ch = lastVisibleChar(items[i]);
    if (ch) return ch;
  }
  return '';
}

/**
 * Returns true when two sibling inline AST nodes touch with a double quote on
 * one side and a single quote on the other (e.g. `<char style="wj">‘Who touched me?’</char>”`).
 */
export function needsThinQuoteGap(leftNode, rightNode) {
  const l = lastVisibleChar(leftNode);
  const r = firstVisibleChar(rightNode);
  if (!l || !r) return false;
  return (
    (DOUBLE_QUOTES.has(l) && SINGLE_QUOTES.has(r)) ||
    (SINGLE_QUOTES.has(l) && DOUBLE_QUOTES.has(r))
  );
}

/**
 * True strictly on mobile phones held in landscape orientation (excludes portrait phones, tablets, desktops,
 * and desktop browsers rendering inside a short embedded iframe).
 */
export function isPhoneLandscape() {
  if (typeof window === 'undefined') return false;
  const w = window.innerWidth || 0;
  const h = window.innerHeight || 0;
  if (!(w > h && h <= 540 && w <= 960)) return false;
  const isTouch =
    (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches) ||
    (typeof navigator !== 'undefined' && (navigator.maxTouchPoints || 0) > 0);
  return isTouch;
}

/**
 * Returns the vertical offset (px) needed to place a verse cleanly below the sticky header.
 * Returns `fallback` (60px) on standard single-row desktop headers and grows automatically
 * for taller two-row headers (e.g., Kids Mode).
 */
export function getHeaderClearance(fallback = 60) {
  if (typeof document === 'undefined') return fallback;
  const hdr = document.querySelector('header');
  if (!hdr) return fallback;
  const h = Math.ceil(hdr.getBoundingClientRect().height || hdr.offsetHeight || 0);
  return h > 0 ? Math.max(fallback, h + 10) : fallback;
}

/**
 * Picks the top-most readable verse below the sticky header for single-translation layouts
 * (Kids Mode), avoiding IntersectionObserver skip-ahead on short single-translation cards.
 */
export function findTopVisibleVerseId(groupedVids, clearance = getHeaderClearance(60)) {
  if (!Array.isArray(groupedVids) || groupedVids.length === 0 || typeof window === 'undefined') {
    return null;
  }
  if (window.scrollY <= 12) {
    return groupedVids[0][0];
  }
  const readingLine = clearance;
  let bestVid = groupedVids[0][0];
  let bestDist = Infinity;
  for (let i = 0; i < groupedVids.length; i++) {
    const vid = groupedVids[i][0];
    const el = document.getElementById(`verse-${vid}`);
    if (!el) continue;
    const rect = el.getBoundingClientRect();
    if (rect.bottom <= readingLine + 6) continue;
    if (rect.top <= readingLine + 16 && rect.bottom > readingLine + 6) {
      return vid;
    }
    const dist = Math.abs(rect.top - readingLine);
    if (dist < bestDist) {
      bestDist = dist;
      bestVid = vid;
    }
    if (rect.top > readingLine + 16) break;
  }
  return bestVid;
}

/**
 * Computes the document scrollTop for a verse block.
 * On phone landscape ONLY, guarantees the entire focal slot (Slot 3 / [data-slot="bottom"])
 * is visible and ends cleanly above the fixed footer—scrolling Slot 1 (and Slot 2 if needed)
 * off the top so long verses are never clipped behind the footer.
 */
export function computeVerseScrollTop(el, defaultOffset = 60) {
  if (!el || typeof window === 'undefined') return 0;
  const rect = el.getBoundingClientRect();
  const absoluteTop = window.scrollY + rect.top;

  if (!isPhoneLandscape()) {
    return Math.max(0, absoluteTop - defaultOffset);
  }

  const hdr = document.querySelector('header');
  const ftr = document.getElementById('footer') || document.querySelector('footer');
  const headerBottom = hdr ? hdr.getBoundingClientRect().bottom : 48;
  const footerTop = ftr ? ftr.getBoundingClientRect().top : window.innerHeight - 44;
  const safeTop = Math.max(headerBottom + 6, 44);
  const safeBottom = Math.max(safeTop + 60, footerTop - 6);

  const defaultY = Math.max(0, absoluteTop - safeTop);
  const focalSlot = el.querySelector('[data-slot="bottom"]') || el;
  const focalRect = focalSlot.getBoundingClientRect();
  const focalTopDoc = window.scrollY + focalRect.top;
  const focalBottomDoc = window.scrollY + focalRect.bottom;

  const minYForFooterClearance = focalBottomDoc - safeBottom;
  if (defaultY >= minYForFooterClearance) {
    return defaultY;
  }

  const maxYToKeepFocalTopVisible = focalTopDoc - safeTop;
  return Math.max(0, Math.min(minYForFooterClearance, maxYToKeepFocalTopVisible));
}
