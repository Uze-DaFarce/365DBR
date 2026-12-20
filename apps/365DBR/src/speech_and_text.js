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
