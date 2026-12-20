/**
 * Self-hosted text normalizer, sentence splitter, and IPA post-processor
 * for Kokoro-82M v1.0 ONNX and Piper VITS ONNX.
 *
 * Kokoro normalization & sentence-splitting rules adapted from kokoro-js@1.2.1
 * (Apache-2.0, Joshua Lochner / Xenova). Zero external runtime imports.
 */

const PUNCT_CHARS = ';:,.!?¡¿—…"«»\u201C\u201D(){}[]';
const ESCAPED_PUNCT = PUNCT_CHARS.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const PUNCT_SPLIT_RE = new RegExp(`(\\s*[${ESCAPED_PUNCT}]+\\s*)+`, 'g');

const ABBREVIATIONS = new Set([
  'mr', 'mrs', 'ms', 'dr', 'prof', 'sr', 'jr', 'sgt', 'col', 'gen', 'rep',
  'sen', 'gov', 'lt', 'maj', 'capt', 'st', 'mt', 'etc', 'co', 'inc', 'ltd',
  'dept', 'vs', 'p', 'pg', 'jan', 'feb', 'mar', 'apr', 'jun', 'jul', 'aug',
  'sep', 'sept', 'oct', 'nov', 'dec', 'sun', 'mon', 'tu', 'tue', 'tues',
  'wed', 'th', 'thu', 'thur', 'thurs', 'fri', 'sat',
]);

function expandNumTimeYear(match) {
  if (match.includes('.')) return match;
  if (match.includes(':')) {
    const [h, m] = match.split(':').map(Number);
    if (m === 0) return `${h} o'clock`;
    if (m < 10) return `${h} oh ${m}`;
    return `${h} ${m}`;
  }
  const year = parseInt(match.slice(0, 4), 10);
  if (year < 1100 || year % 1000 < 10) return match;
  const hi = match.slice(0, 2);
  const lo = parseInt(match.slice(2, 4), 10);
  const plural = match.endsWith('s') ? 's' : '';
  if (year % 1000 >= 100 && year % 1000 <= 999) {
    if (lo === 0) return `${hi} hundred${plural}`;
    if (lo < 10) return `${hi} oh ${lo}${plural}`;
  }
  return `${hi} ${lo}${plural}`;
}

function expandMoney(match) {
  const unit = match[0] === '$' ? 'dollar' : 'pound';
  const body = match.slice(1);
  if (Number.isNaN(Number(body))) return `${body} ${unit}s`;
  if (!body.includes('.')) {
    const plural = body === '1' ? '' : 's';
    return `${body} ${unit}${plural}`;
  }
  const [whole, centsRaw] = body.split('.');
  const cents = parseInt(centsRaw.padEnd(2, '0'), 10);
  const subUnit =
    match[0] === '$'
      ? cents === 1 ? 'cent' : 'cents'
      : cents === 1 ? 'penny' : 'pence';
  return `${whole} ${unit}${whole === '1' ? '' : 's'} and ${cents} ${subUnit}`;
}

function expandDecimal(match) {
  const [a, b] = match.split('.');
  return `${a} point ${b.split('').join(' ')}`;
}

export function normalizeKokoroText(raw) {
  return String(raw || '')
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/«/g, '\u201C')
    .replace(/»/g, '\u201D')
    .replace(/[\u201C\u201D]/g, '"')
    .replace(/\(/g, '«')
    .replace(/\)/g, '»')
    .replace(/[^\S \n]/g, ' ')
    .replace(/  +/g, ' ')
    .replace(/\bD[Rr]\.(?= [A-Z])/g, 'Doctor')
    .replace(/\b(?:Mr\.|MR\.(?= [A-Z]))/g, 'Mister')
    .replace(/\b(?:Ms\.|MS\.(?= [A-Z]))/g, 'Miss')
    .replace(/\b(?:Mrs\.|MRS\.(?= [A-Z]))/g, 'Mrs')
    .replace(/\betc\.(?! [A-Z])/gi, 'etc')
    .replace(/\b(y)eah?\b/gi, "$1e'a")
    .replace(/\d*\.\d+|\b\d{4}s?\b|(?<!:)\b(?:[1-9]|1[0-2]):[0-5]\d\b(?!:)/g, expandNumTimeYear)
    .replace(/(?<=\d),(?=\d)/g, '')
    .replace(/[$£]\d+(?:\.\d+)?(?: hundred| thousand| (?:[bm]|tr)illion)*\b|[$£]\d+\.\d\d?\b/gi, expandMoney)
    .replace(/\d*\.\d+/g, expandDecimal)
    .replace(/(?<=\d)-(?=\d)/g, ' to ')
    .replace(/(?<=\d)S/g, ' S')
    .replace(/(?<=[BCDFGHJ-NP-TV-Z])'?s\b/g, "'S")
    .replace(/(?<=X')S\b/g, 's')
    .replace(/(?:[A-Za-z]\.){2,} [a-z]/g, (m) => m.replace(/\./g, '-'))
    .replace(/(?<=[A-Z])\.(?=[A-Z])/gi, '-')
    .trim();
}

export function splitAroundPunctuation(text) {
  const segments = [];
  let cursor = 0;
  for (const m of text.matchAll(PUNCT_SPLIT_RE)) {
    const tok = m[0];
    if (cursor < m.index) {
      segments.push({ isPunct: false, text: text.slice(cursor, m.index) });
    }
    if (tok.length > 0) {
      segments.push({ isPunct: true, text: tok });
    }
    cursor = m.index + tok.length;
  }
  if (cursor < text.length) {
    segments.push({ isPunct: false, text: text.slice(cursor) });
  }
  return segments;
}

async function safePhonemize(phonemizeFn, chunk, voiceId) {
  const trimmed = chunk.trim();
  if (!trimmed) return '';
  const candidates = [voiceId];
  if (voiceId.includes('-')) {
    const twoPart = voiceId.split('-').slice(0, 2).join('-');
    if (!candidates.includes(twoPart)) candidates.push(twoPart);
  }
  if (!candidates.includes('en-us')) candidates.push('en-us');
  if (!candidates.includes('en')) candidates.push('en');

  let lastErr = null;
  for (const lang of candidates) {
    try {
      const lines = await phonemizeFn(trimmed, lang);
      return Array.isArray(lines) ? lines.join(' ') : String(lines || '');
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr || new Error('Phonemization failed');
}

/**
 * Converts text into Kokoro-82M IPA phoneme string while preserving punctuation tokens.
 * @param {(text: string, lang: string) => Promise<string[]>} phonemizeFn
 * @param {string} text
 * @param {'a'|'b'} accentCode - 'a' for American ('en-us'), 'b' for British ('en')
 */
export async function kokoroPhonemize(phonemizeFn, text, accentCode = 'a') {
  const normalized = normalizeKokoroText(text);
  if (!normalized) return '';
  const segments = splitAroundPunctuation(normalized);
  const lang = accentCode === 'a' ? 'en-us' : 'en';

  const parts = [];
  for (const seg of segments) {
    if (seg.isPunct) {
      parts.push(seg.text);
    } else {
      const ipa = await safePhonemize(phonemizeFn, seg.text, lang);
      parts.push(ipa);
    }
  }

  let ipa = parts
    .join('')
    .replace(/kəkˈoːɹoʊ/g, 'kˈoʊkəɹoʊ')
    .replace(/kəkˈɔːɹəʊ/g, 'kˈəʊkəɹəʊ')
    .replace(/ʲ/g, 'j')
    .replace(/r/g, 'ɹ')
    .replace(/x/g, 'k')
    .replace(/ɬ/g, 'l')
    .replace(/(?<=[a-zɹː])(?=hˈʌndɹɪd)/g, ' ')
    .replace(/ z(?=[;:,.!?¡¿—…"«»\u201C\u201D ]|$)/g, 'z');

  if (accentCode === 'a') {
    ipa = ipa.replace(/(?<=nˈaɪn)ti(?!ː)/g, 'di');
  }
  return ipa.trim();
}

/**
 * Converts text into Piper IPA phoneme string while preserving punctuation tokens
 * present in Piper's phoneme_id_map (commas, periods, semicolons, colons, ?, !).
 */
export async function piperPhonemize(phonemizeFn, text, espeakVoice = 'en-us') {
  const clean = String(text || '').replace(/\s+/g, ' ').trim();
  if (!clean) return '';
  const segments = splitAroundPunctuation(clean);
  const parts = [];
  for (const seg of segments) {
    if (seg.isPunct) {
      parts.push(seg.text);
    } else {
      const ipa = await safePhonemize(phonemizeFn, seg.text, espeakVoice);
      parts.push(ipa);
    }
  }
  return parts.join('').replace(/\s+/g, ' ').trim();
}

/**
 * Maps a Piper IPA string into padded phoneme IDs using greedy 2-char -> 1-char
 * lookup so Piper 1.5 diphthong keys ('aɪ', 'aʊ', 'ɔɪ', 'eɪ', 'oʊ') map cleanly.
 */
export function piperPhonemesToIds(ipa, phonemeIdMap) {
  const pad = phonemeIdMap['_'] || [0];
  const bos = phonemeIdMap['^'] || [1];
  const eos = phonemeIdMap['$'] || [2];
  const ids = [...bos, ...pad];

  const cps = [...String(ipa || '')];
  for (let i = 0; i < cps.length; ) {
    if (i + 1 < cps.length) {
      const two = cps[i] + cps[i + 1];
      if (phonemeIdMap[two]) {
        for (const id of phonemeIdMap[two]) {
          ids.push(id, ...pad);
        }
        i += 2;
        continue;
      }
    }
    const one = cps[i];
    if (phonemeIdMap[one]) {
      for (const id of phonemeIdMap[one]) {
        ids.push(id, ...pad);
      }
      i += 1;
      continue;
    }
    // NFD fallback for precomposed characters with combining marks
    const nfd = [...one.normalize('NFD')];
    if (nfd.length > 1) {
      for (const sub of nfd) {
        if (phonemeIdMap[sub]) {
          for (const id of phonemeIdMap[sub]) {
            ids.push(id, ...pad);
          }
        }
      }
    }
    i += 1;
  }

  ids.push(...eos);
  return ids;
}

/**
 * Maps a Kokoro IPA string to vocabulary IDs (excluding BOS/EOS 0s).
 */
export function kokoroPhonemesToTokenIds(ipa, vocab) {
  const ids = [];
  for (const ch of [...String(ipa || '')]) {
    const id = vocab[ch];
    if (typeof id === 'number') {
      ids.push(id);
    }
  }
  return ids;
}

/**
 * Splits prose / verse text into natural sentence chunks while respecting
 * common abbreviations ("Mr.", "Dr.", "Mt.", etc.) and max character targets.
 */
export function splitIntoSentences(text, maxChars = 340) {
  const src = String(text || '').replace(/\s+/g, ' ').trim();
  if (!src) return [];

  const rawSentences = [];
  let start = 0;
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (ch === '.' || ch === '!' || ch === '?') {
      // Advance past repeated terminal punctuation / closing quotes
      let end = i;
      while (end + 1 < src.length && '.!?'.includes(src[end + 1])) end++;
      while (end + 1 < src.length && '"\')]}'.includes(src[end + 1])) end++;

      const nextSpace = end + 1;
      const atEnd = nextSpace >= src.length;
      if (!atEnd && !/\s/.test(src[nextSpace])) continue;

      // Check preceding word against abbreviation list
      let wStart = i - 1;
      while (wStart >= start && /\S/.test(src[wStart])) wStart--;
      const word = src
        .slice(wStart + 1, i)
        .replace(/^["'([{]+/, '')
        .replace(/['’]s$/i, '')
        .toLowerCase();
      if (ch === '.' && (ABBREVIATIONS.has(word) || /^\d+$/.test(word) || /^[a-z]$/i.test(word))) {
        continue;
      }

      const chunk = src.slice(start, end + 1).trim();
      if (chunk) rawSentences.push(chunk);
      i = end + 1;
      while (i < src.length && /\s/.test(src[i])) i++;
      start = i;
      i = start - 1;
    }
  }
  if (start < src.length) {
    const tail = src.slice(start).trim();
    if (tail) rawSentences.push(tail);
  }

  // Sub-split any extra-long sentence on clause boundaries (; : — ,) so Kokoro stays <= 510 tokens
  const out = [];
  for (const s of rawSentences) {
    if (s.length <= maxChars) {
      out.push(s);
      continue;
    }
    const clauses = s.split(/(?<=[;:—,])\s+/);
    let acc = '';
    for (const cl of clauses) {
      if (acc && acc.length + 1 + cl.length > maxChars) {
        out.push(acc.trim());
        acc = cl;
      } else {
        acc = acc ? `${acc} ${cl}` : cl;
      }
    }
    if (acc.trim()) {
      // Final hard fallback by words if a single punctuation-free clause exceeds maxChars
      if (acc.length <= maxChars) {
        out.push(acc.trim());
      } else {
        const words = acc.trim().split(/\s+/);
        let wAcc = '';
        for (const w of words) {
          if (wAcc && wAcc.length + 1 + w.length > maxChars) {
            out.push(wAcc);
            wAcc = w;
          } else {
            wAcc = wAcc ? `${wAcc} ${w}` : w;
          }
        }
        if (wAcc) out.push(wAcc);
      }
    }
  }
  return out;
}
