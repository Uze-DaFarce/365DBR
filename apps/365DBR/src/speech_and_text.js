/**
 * Shared Scripture Reader typography & Web Speech API (TTS) utilities
 * used by both Daily Reading (index.jsx) and Browse Bible (bible.jsx).
 */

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

const SPEECH_LEXICON = [
  // Divine Name & Book of Job homograph
  [/\bYHWH\b/g, 'Yahweh'],
  [/\bJob\b/g, 'Jobe'],

  // English words commonly hijacked as foreign loanwords or modern homographs by default web TTS
  [/\bsakes\b/gi, 'sayks'],
  [/\bsake\b/gi, 'sayk'],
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
  [/\bpate\b/gi, 'payt'],

  // Biblical Hebrew/Greek terms & proper names mangled by English ch/vowel rules
  [/\bNebuchadnezzar\b/gi, 'Nebukad-nezzar'],
  [/\bMelchizedek\b/gi, 'Melkiz-edek'],
  [/\bZechariah\b/gi, 'Zekariah'],
  [/\bIssachar\b/gi, 'Issakar'],
  [/\bShadrach\b/gi, 'Shadrak'],
  [/\bMeshach\b/gi, 'Meeshak'],
  [/\bAbednego\b/gi, 'Abed-nehgo'],
  [/\bSennacherib\b/gi, 'Sennakerib'],
  [/\bAchan\b/g, 'A-kan'],
  [/\bJochebed\b/gi, 'Jock-eh-bed'],
  [/\bElimelech\b/gi, 'Elim-elek'],
  [/\bAhimelech\b/gi, 'Ahim-elek'],
  [/\bAbimelech\b/gi, 'Abim-elek'],
  [/\bdrachmas\b/gi, 'drakmas'],
  [/\bdrachma\b/gi, 'drakma'],
  [/\bchalcedony\b/gi, 'kalsedony'],
  [/\bGethsemane\b/gi, 'Geth-sem-uh-nee'],
  [/\bLeah\b/g, 'Lee-uh'],
  [/\bBoaz\b/g, 'Bow-az'],
  [/\bEli\b/g, 'Ee-lie'],
  [/\bSelah\b/gi, 'See-lah'],
  [/\bSheol\b/gi, 'Shee-ole'],
  [/\bEphod\b/gi, 'Ee-fod'],
];

/**
 * Normalizes Scripture text for browser SpeechSynthesisUtterance (mobile & desktop)
 * without breaking contractions (I'll, don't, name's) or LSV/archaic orthography.
 */
export function sanitizeForSpeech(text) {
  if (!text) return '';

  let s = String(text)
    // 1. LSV plural-you diaeresis (yöu -> you) & archaic ligatures/macrons
    .replace(/ö/g, 'o')
    .replace(/Ö/g, 'O')
    .replace(/æ/g, 'ae')
    .replace(/Æ/g, 'Ae')
    .replace(/Ē/g, 'E')
    .replace(/ē/g, 'e')
    // 2. LSV poetry double-pipes & pilcrows/brackets
    .replace(/([,;:])?\s*\|\|\s*/g, ', ')
    .replace(/[\[\]¶]/g, '')
    // 3. Normalize curly apostrophes INSIDE words (I’ll -> I'll, don’t -> don't, name’s -> name's)
    //    before stripping surrounding quotation marks so contractions stay intact!
    .replace(/([A-Za-z])[\u2018\u2019']([A-Za-z])/g, "$1'$2")
    //    Keep trailing plural possessive apostrophe natural without stray quote reading
    .replace(/([A-Za-z])[\u2018\u2019'](?=\s|$|[.,;:!?—–-])/g, '$1')
    //    Strip all remaining outer double/single quotation marks
    .replace(/[\u201C\u201D\u2018\u2019"]/g, '')
    .replace(/(^|[\s(\u2014\u2013-])'+|'+($|[\s).,;:!?\u2014\u2013-])/g, '$1$2');

  // 4. Downcase ALL-CAPS English words (LSV Psalm superscriptions, cross inscriptions, LORD/GOD/AM)
  //    so TTS never spells short words (AM, US, IN, ON, BY, IT) as acronyms. Keep YHWH for lexicon step.
  s = s.replace(/\b[A-Z]{2,}\b/g, (word) => {
    if (word === 'YHWH') return word;
    return word.charAt(0) + word.slice(1).toLowerCase();
  });

  // 5. Apply Biblical & English homograph pronunciation fixes
  for (const [pattern, replacement] of SPEECH_LEXICON) {
    s = s.replace(pattern, replacement);
  }

  return s.replace(/\s+/g, ' ').trim();
}

const LOW_QUALITY_VOICE_RE = /espeak|festival|flite|mbrola|speechd/i;

/**
 * Selects the best available natural English browser voice, rejecting non-English
 * voices (never falling back to voices[0]!) and rejecting robotic formant engines
 * like Linux eSpeak-NG so the UI can cleanly hide Listen until a usable voice exists.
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

