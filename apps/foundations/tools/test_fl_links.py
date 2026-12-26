#!/usr/bin/env python3
"""
Foundations Library — Permanent Citation, TTS & Formatting Regression Gate
Location: apps/foundations/tools/test_fl_links.py

Runs automatically at the end of build_fl.py (unless --skip-tests is passed),
or standalone:
    python3 tools/test_fl_links.py
    python3 tools/test_fl_links.py --self-test

Checks across all built Foundations Library books (including any newly added book):
  1. Broken </a>:\\d+ tails or bogus/out-of-range (book, ch, verse) links.
  2. Strict expanded (book, ch, verse) <= 3 linked hits per book (default across all books).
  3. Missing-space boundaries ([.!?)"][A-Z]) in raw/*_manuscript.md prose.
  4. Body `> ` blockquotes inside Book 3 (raw/government_manuscript.md).
  5. Adjacent quote + 365DBR link double-reads not covered by fl-tts.js,
     and raw -LSB©/-ESV© copyright leaks (body-wide, split at actual Attribution heading).
  6. Lab/Review bulk header/intro links duplicating per-question links below them.
  7. HTML Emphasis Gate: 100% stack-balanced <strong>/<em> tags, zero empty
     emphasis tags, and zero stray literal `*` or `***` nesting collisions.
  8. fl-tts.js Quote-Order Gate:
     - 8a. Hebrew/Greek gloss or prose between a closing quote and its tagged citation.
     - 8b. Unquoted verse placed before a tagged verse inside the same parentheses after a closing quote.
     - 8c. Short (<=5 word) untagged phrase in "..." immediately before an untagged link (silent TTS skip risk).
     - 8d. Separated verbatim quote + tagged link leaving an orphan spoken translation name.
"""

import argparse
import re
import sys
from collections import defaultdict
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent

# Canonical 66-book Protestant Bible chapter verse-counts (exact WLC/TR/KJV/LSB max per chapter)
BIBLE_VERSE_COUNTS = {
    "GEN": [31,25,24,26,32,22,24,22,29,32,32,20,18,24,21,16,27,33,38,18,34,24,20,67,34,35,46,22,35,43,55,32,20,31,29,43,36,30,23,23,57,38,34,34,28,34,31,22,33,26],
    "EXO": [22,25,22,31,23,30,25,32,35,29,10,51,22,31,27,36,16,27,25,26,36,31,33,18,40,37,21,43,46,38,18,35,23,35,35,38,29,31,43,38],
    "LEV": [17,16,17,35,19,30,38,36,24,20,47,8,59,57,33,34,16,30,37,27,24,33,44,23,55,46,34],
    "NUM": [54,34,51,49,31,27,89,26,23,36,35,16,33,45,41,50,13,32,22,29,35,41,30,25,18,65,23,31,40,16,54,42,56,29,34,13],
    "DEU": [46,37,29,49,33,25,26,20,29,22,32,32,18,29,23,22,20,22,21,20,23,30,25,22,19,19,26,68,29,20,30,52,29,12],
    "JOS": [18,24,17,24,15,27,26,35,27,43,23,24,33,15,63,10,18,28,51,9,45,34,16,33],
    "JDG": [36,23,31,24,31,40,25,35,57,18,40,15,25,20,20,31,13,31,30,48,25],
    "RUT": [22,23,18,22],
    "1SA": [28,36,21,22,12,21,17,22,27,27,15,25,23,52,35,23,58,30,24,42,15,23,29,22,44,25,12,25,11,31,13],
    "2SA": [27,32,39,12,25,23,29,18,13,19,27,31,39,33,37,23,29,33,43,26,22,51,39,25],
    "1KI": [53,46,28,34,18,38,51,66,28,29,43,33,34,31,34,34,24,46,21,43,29,53],
    "2KI": [18,25,27,44,27,33,20,29,37,36,21,21,25,29,38,20,41,37,37,21,26,20,37,20,30],
    "1CH": [54,55,24,43,26,81,40,40,44,14,47,40,14,17,29,43,27,17,19,8,30,19,32,31,31,32,34,21,30],
    "2CH": [17,18,17,22,14,42,22,18,31,19,23,16,22,15,19,14,19,34,11,37,20,12,21,27,28,23,9,27,36,27,21,33,25,33,27,23],
    "EZR": [11,70,13,24,17,22,28,36,15,44],
    "NEH": [11,20,32,23,19,19,73,18,38,39,36,47,31],
    "EST": [22,23,15,17,14,14,10,17,32,3],
    "JOB": [22,13,26,21,27,30,21,22,35,22,20,25,28,22,35,22,16,21,29,29,34,30,17,25,6,14,23,28,25,31,40,22,33,37,16,33,24,41,30,24,34,17],
    "PSA": [
        6,12,8,8,12,10,17,9,20,18,7,8,6,7,5,11,15,50,14,9,13,31,6,10,22,12,14,9,11,12,
        24,11,22,22,28,12,40,22,13,17,13,11,5,26,17,11,9,14,20,23,19,9,6,7,23,13,11,11,17,12,
        8,12,11,10,13,20,7,35,36,5,24,20,28,23,10,12,20,72,13,19,16,8,18,12,13,17,7,18,52,17,
        16,15,5,23,11,13,12,9,9,5,8,28,22,35,45,48,43,13,31,7,10,10,9,8,18,19,2,29,176,7,
        8,9,4,8,5,6,5,6,8,8,3,18,3,3,21,26,9,8,24,13,10,7,12,15,21,10,20,14,9,6
    ],
    "PRO": [33,22,35,27,23,35,27,36,18,32,31,28,25,35,33,33,28,24,29,30,31,29,35,34,28,28,27,28,27,33,31],
    "ECC": [18,26,22,16,20,12,29,17,18,20,10,14],
    "SNG": [17,17,11,16,16,13,13,14],
    "ISA": [
        31,22,26,6,30,13,25,22,21,34,16,6,22,32,9,14,14,7,25,6,17,25,18,23,12,21,13,29,24,33,
        9,20,24,17,10,22,38,22,8,31,29,25,28,28,25,13,15,22,26,11,23,15,12,17,13,12,21,14,21,22,
        11,12,19,12,25,24
    ],
    "JER": [
        19,37,25,31,31,30,34,22,26,25,23,17,27,22,21,21,27,23,15,18,14,30,40,10,38,24,22,17,32,24,
        40,44,26,22,19,32,21,28,18,16,18,22,13,30,5,28,7,47,39,46,64,34
    ],
    "LAM": [22,22,66,22,22],
    "EZK": [
        28,10,27,17,17,14,27,18,11,22,25,28,23,23,8,63,24,32,14,49,32,31,49,27,17,21,36,26,21,26,
        18,32,33,31,15,38,28,23,29,49,26,20,27,31,25,24,23,35
    ],
    "DAN": [21,49,30,37,31,28,28,27,27,21,45,13],
    "HOS": [11,23,5,19,15,11,16,14,17,15,12,14,16,9],
    "JOL": [20,32,21],
    "AMO": [15,16,15,13,27,14,17,14,15],
    "OBA": [21],
    "JON": [17,10,10,11],
    "MIC": [16,13,12,13,15,16,20],
    "NAM": [15,13,19],
    "HAB": [17,20,19],
    "ZEP": [18,15,20],
    "HAG": [15,23],
    "ZEC": [21,13,10,14,11,15,14,23,17,12,17,14,9,21],
    "MAL": [14,17,18,6],
    "MAT": [25,23,17,25,48,34,29,34,38,42,30,50,58,36,39,28,27,35,30,34,46,46,39,51,46,75,66,20],
    "MRK": [45,28,35,41,43,56,37,38,50,52,33,44,37,72,47,20],
    "LUK": [80,52,38,44,39,49,50,56,62,42,54,59,35,35,32,31,37,43,48,47,38,71,56,53],
    "JHN": [51,25,36,54,47,71,53,59,41,42,57,50,38,31,27,33,26,40,42,31,25],
    "ACT": [26,47,26,37,42,15,60,40,43,48,30,25,52,28,41,40,34,28,41,38,40,30,35,27,27,32,44,31],
    "ROM": [32,29,31,25,21,23,25,39,33,21,36,21,14,23,33,27],
    "1CO": [31,16,23,21,13,20,40,13,27,33,34,31,13,40,58,24],
    "2CO": [24,17,18,18,21,18,16,24,15,18,33,21,14],
    "GAL": [24,21,29,31,26,18],
    "EPH": [23,22,21,32,33,24],
    "PHP": [30,30,21,23],
    "COL": [29,23,25,18],
    "1TH": [10,20,13,18,28],
    "2TH": [12,17,18],
    "1TI": [20,15,16,16,25,21],
    "2TI": [18,26,17,22],
    "TIT": [16,15,15],
    "PHM": [25],
    "HEB": [14,18,19,16,14,20,28,13,28,39,40,29,25],
    "JAS": [27,26,18,17,20],
    "1PE": [25,25,22,19,14],
    "2PE": [21,22,18],
    "1JN": [10,29,24,21,21],
    "2JN": [13],
    "3JN": [14],
    "JUD": [25],
    "REV": [20,29,22,11,14,17,17,13,21,11,19,17,18,20,8,21,18,24,21,15,27,21],
}

# Known books (all strictly enforced at <=3 expanded hits; any newly added
# what-does-the-bible-say-about-*.html is auto-discovered and strictly gated too).
BOOKS = [
    ("bk-1", "Book 1 (God)",        "raw/god_manuscript.md",        "what-does-the-bible-say-about-god.html"),
    ("bk-2", "Book 2 (Education)",  "raw/education_manuscript.md",  "what-does-the-bible-say-about-education.html"),
    ("bk-3", "Book 3 (Government)", "raw/government_manuscript.md", "what-does-the-bible-say-about-government.html"),
    ("bk-4", "Book 4 (Love)",       "raw/love_manuscript.md",       "what-does-the-bible-say-about-love.html"),
    ("bk-5", "Book 5 (Church)",     "raw/church_manuscript.md",     "what-does-the-bible-say-about-the-church.html"),
    ("bk-6", "Book 6 (Time)",       "raw/time_manuscript.md",       "what-does-the-bible-say-about-time.html"),
    ("bk-7", "Book 7 (Words)",      "raw/words_manuscript.md",      "what-does-the-bible-say-about-words.html"),
]

LINK_RE = re.compile(
    r'<a\b[^>]*href="/365DBR/bible\.html\?book=([A-Z0-9]+)&(?:amp;)?chapter=(\d+)&(?:amp;)?verse=([0-9-]+)&(?:amp;)?fullverse=1"[^>]*>([^<]*)</a>'
)

# Exact parity with fl-tts.js spoken translation cleanup & closing-quote detection regexes
TTS_TAG_DIGIT_RE = re.compile(
    r'(\d)\s*[\-\u2013\u2014]\s*(KJV|WEB|YLT|LSV|LSB|ESV)\s*©?(?=$|[\s),.;:!?\]"\'\u201D])'
)
TTS_TAG_LEAD_RE = re.compile(
    r'(^|[\s(\["\'\u201D,;:])[\-\u2013\u2014]\s*(KJV|WEB|YLT|LSV|LSB|ESV)\s*©?(?=$|[\s),.;:!?\]"\'\u201D])'
)
CLOSING_QUOTE_BEFORE_LINK_RE = re.compile(
    r'["\u201D][\s.,;:!?\u2014\u2013\-]*\(?\s*$'
)
TRANSLATION_TAG_RE = re.compile(
    r'[\-\u2013\u2014]\s*(KJV|WEB|YLT|LSV|LSB|ESV)\s*©?(?=$|[\s),.;:!?\]"\'\u201D<])'
)
BLOCK_SPLIT_RE = re.compile(
    r"</?(?:p|li|blockquote|div|section|article|h[1-6]|label|tr|td|th|aside|header|footer)\b[^>]*>",
    re.I,
)
SHORT_UNQUOTED_WORD_LIMIT = 5


def discover_books(base_dir: Path = BASE_DIR) -> list[tuple[str, str, Optional[str], str]]:
    """Return known BOOKS plus any newly built what-does-the-bible-say-about-*.html files."""
    entries: list[tuple[str, str, Optional[str], str]] = list(BOOKS)
    known_html = {html_rel for _, _, _, html_rel in entries}
    next_num = len(entries) + 1
    for p in sorted(base_dir.glob("what-does-the-bible-say-about-*.html")):
        if p.name in known_html:
            continue
        slug = p.stem.removeprefix("what-does-the-bible-say-about-")
        candidates = [
            f"raw/{slug}_manuscript.md",
            f"raw/{slug.removeprefix('the-')}_manuscript.md",
            f"raw/{slug.replace('-', '_')}_manuscript.md",
            f"raw/{slug.removeprefix('the-').replace('-', '_')}_manuscript.md",
        ]
        md_rel: Optional[str] = None
        for cand in candidates:
            if (base_dir / cand).exists():
                md_rel = cand
                break
        title = slug.replace("-", " ").title()
        entries.append((f"bk-{next_num}", f"Book {next_num} ({title}) [auto]", md_rel, p.name))
        next_num += 1
    return entries


def _strip_attribution_section(html_text: str) -> str:
    """Strip only the end-of-book Scripture & Attribution Notes section (not TOC links or chapter footers)."""
    m = re.search(
        r"<h[23]\b[^>]*>\s*Scripture\s*(?:&amp;|&)\s*Attribution\s*Notes\s*</h[23]>",
        html_text,
        re.I,
    )
    body = html_text[: m.start()] if m else html_text
    return re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", body, flags=re.S | re.I)


def expand_link_verses(book: str, ch_str: str, v_spec: str) -> list[tuple[str, int, int]]:
    ch = int(ch_str)
    if "-" in v_spec:
        a_s, b_s = v_spec.split("-", 1)
        a, b = int(a_s), int(b_s)
        if a > b:
            return []
        return [(book, ch, n) for n in range(a, b + 1)]
    return [(book, ch, int(v_spec))]


def check_broken_and_bogus_links(html_text: str) -> list[str]:
    errs = []
    # 1a. Broken </a>:\d+ tails
    for m in re.finditer(r"</a>:\d+", html_text):
        s = max(0, m.start() - 55)
        e = min(len(html_text), m.end() + 25)
        errs.append(f"Broken tail </a>:N -> {html_text[s:e].replace(chr(10), ' ')}")

    # 1b. Bogus / out-of-range (book, ch, verse) links
    for m in LINK_RE.finditer(html_text):
        book, ch_s, v_spec, label = m.groups()
        ch = int(ch_s)
        if book not in BIBLE_VERSE_COUNTS:
            errs.append(f"Unknown book code in link: {book} {ch}:{v_spec} ({label})")
            continue
        chapters = BIBLE_VERSE_COUNTS[book]
        if ch < 1 or ch > len(chapters):
            errs.append(f"Out-of-range chapter: {book} {ch}:{v_spec} (max ch={len(chapters)}, label={label!r})")
            continue
        max_v = chapters[ch - 1]
        if "-" in v_spec:
            a, b = map(int, v_spec.split("-", 1))
            if a < 1 or b < a or b > max_v:
                errs.append(f"Out-of-range verse range: {book} {ch}:{v_spec} (max v={max_v}, label={label!r})")
        else:
            v = int(v_spec)
            if v < 1 or v > max_v:
                errs.append(f"Out-of-range verse: {book} {ch}:{v_spec} (max v={max_v}, label={label!r})")
    return errs


def check_verse_hit_cap(html_text: str, cap: int = 3) -> tuple[int, list[tuple[str, int, list[str]]]]:
    hits: dict[tuple[str, int, int], list[str]] = defaultdict(list)
    for m in LINK_RE.finditer(html_text):
        book, ch_s, v_spec, label = m.groups()
        for key in expand_link_verses(book, ch_s, v_spec):
            hits[key].append(label)
    max_hit = max((len(v) for v in hits.values()), default=0)
    over = [
        (f"{b}.{c}.{v}", len(labels), labels)
        for (b, c, v), labels in sorted(hits.items(), key=lambda x: (-len(x[1]), x[0]))
        if len(labels) > cap
    ]
    return max_hit, over


def _strip_urls_and_handles(line: str) -> str:
    # Remove markdown link targets [label](url) -> label
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
    # Remove bare URLs
    s = re.sub(r"https?://\S+", "", s)
    # Remove @handles or domain-like dotted handles (e.g. @Answers.TV, mt-sin.ai)
    s = re.sub(r"@[\w.\-]+", "", s)
    return s


def check_missing_space_boundaries(md_text: str) -> list[str]:
    errs = []
    for idx, raw_line in enumerate(md_text.splitlines(), 1):
        line = _strip_urls_and_handles(raw_line)
        # Sentence-ending . ! ? ) followed immediately by [A-Z], excluding single-letter initialisms like U.S.
        for m in re.finditer(r"(?<![A-Z])[.!?\)][A-Z]", line):
            s = max(0, m.start() - 15)
            e = min(len(line), m.end() + 15)
            errs.append(f"L{idx}: ...{line[s:e]}...")
        # Closing quote immediately followed by [A-Z] without space (excludes opening quotes like "The or *"The)
        for m in re.finditer(r'[A-Za-z.,!?]"[A-Z]', line):
            s = max(0, m.start() - 15)
            e = min(len(line), m.end() + 15)
            errs.append(f"L{idx}: ...{line[s:e]}...")
    return errs


def check_book3_body_blockquotes(md_text: str) -> list[str]:
    errs = []
    lines = md_text.splitlines()
    for idx, line in enumerate(lines, 1):
        if line.lstrip().startswith(">"):
            prev = lines[idx - 2].strip() if idx >= 2 else ""
            if not re.match(r"^#{1,2}\s+", prev):
                errs.append(f"L{idx}: body blockquote not after H1/H2 -> {line[:90]}")
    return errs


def check_tts_double_reads_and_copyright(html_text: str) -> list[str]:
    errs = []

    # 5a. Adjacent closing quote + comma-chained same-chapter link whose 2nd+ label has 'ch:'
    #     (fl-tts.js only suppresses comma-chained same-chapter continuations matching ^\d+(?:[–—-]\d+)?$)
    quote_chain_re = re.compile(
        r'["\u201D]\s*(?:</em>|</strong>)?\s*\(?\s*'
        r'(<a\b[^>]*class="fl-scripture-link"[^>]*>[^<]+</a>'
        r'(?:\s*,\s*<a\b[^>]*class="fl-scripture-link"[^>]*>[^<]+</a>)+)'
    )
    for m in quote_chain_re.finditer(html_text):
        links = LINK_RE.findall(m.group(1))
        if len(links) > 1:
            b0, c0, _, _ = links[0]
            for b, c, v, lbl in links[1:]:
                if b == b0 and c == c0 and not re.match(r"^\d+(?:[–—-]\d+)?$", lbl.strip()):
                    errs.append(
                        f"Uncovered TTS quote-chain double-read ({b} {c}:{v} label={lbl!r}): "
                        f"{m.group(0)[:140]}"
                    )

    # 5b. Linked lead-in immediately before a verbatim -LSB©/-ESV©/-KJV/-LSV/-WEB/-YLT quote
    #     for the exact same (book, ch, verse) inside adjacent <p>/<li> blocks
    blocks = re.findall(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>", html_text, re.S)
    for i in range(1, len(blocks)):
        cur = blocks[i]
        if not re.search(r"-(?:LSB©|ESV©|KJV\b|WEB\b|YLT\b|LSV\b)", cur):
            continue
        cur_verses = set()
        for b, c, v, _ in LINK_RE.findall(cur):
            cur_verses.update(expand_link_verses(b, c, v))
        if not cur_verses:
            continue
        prev = blocks[i - 1]
        prev_verses = set()
        for b, c, v, _ in LINK_RE.findall(prev):
            prev_verses.update(expand_link_verses(b, c, v))
        overlap = cur_verses & prev_verses
        if overlap:
            sample = sorted(overlap)[:3]
            errs.append(f"Lead-in block duplicates verbatim quote link(s) {sample}")

    # 5c. Raw -LSB©/-ESV© copyright leaks:
    #     - Unhandled malformed -LSB©/-ESV© tag that fl-tts.js won't clean, or
    #     - Inline copyright boilerplate ("Lockman Foundation" / "Crossway" / "All rights reserved")
    #       outside the end-of-book Scripture & Attribution Notes section.
    body_without_attribution = _strip_attribution_section(html_text)
    for m in re.finditer(
        r"(?:Lockman Foundation|Crossway Bibles|All rights reserved|Good News Publishers)",
        body_without_attribution,
        re.I,
    ):
        s = max(0, m.start() - 40)
        e = min(len(body_without_attribution), m.end() + 40)
        errs.append(
            f"Inline copyright boilerplate leak in body: ...{body_without_attribution[s:e].replace(chr(10), ' ')}..."
        )

    # Ensure every -LSB© / -ESV© in rendered text (stripped of HTML tags) is cleanly matched by fl-tts.js rules
    plain_body = unescape(re.sub(r"<[^>]+>", " ", body_without_attribution))
    for m in re.finditer(r"[^\s]{0,12}-(?:LSB|ESV)©?[^\s]{0,6}", plain_body):
        tok = m.group(0)
        if not re.search(r"-(?:LSB|ESV)(?:©|$|[^A-Za-z])", tok):
            continue
        cleaned = TTS_TAG_DIGIT_RE.sub(r"\1, T", tok)
        cleaned = TTS_TAG_LEAD_RE.sub(r"\1T", cleaned)
        if re.search(r"-(?:LSB|ESV)|©", cleaned):
            errs.append(f"Raw -LSB©/-ESV© tag not stripped by fl-tts.js: {tok!r}")

    return errs


def check_lab_header_duplication(html_text: str) -> list[str]:
    errs = []
    for m in re.finditer(r'<section\b[^>]*class="[^"]*fl-lab-card[^"]*"[^>]*>(.*?)</section>', html_text, re.S):
        card_html = m.group(1)
        id_m = re.search(r'id="([^"]+)"', m.group(0))
        card_id = id_m.group(1) if id_m else "fl-lab-card"
        split_idx = card_html.find('class="fl-lab-response-block"')
        if split_idx == -1:
            continue
        header_intro = card_html[:split_idx]
        questions_part = card_html[split_idx:]
        header_verses = set()
        for b, c, v, _ in LINK_RE.findall(header_intro):
            header_verses.update(expand_link_verses(b, c, v))
        if not header_verses:
            continue
        q_verses = set()
        for b, c, v, _ in LINK_RE.findall(questions_part):
            q_verses.update(expand_link_verses(b, c, v))
        dup = sorted(header_verses & q_verses)
        if dup:
            errs.append(f"Lab {card_id}: header/intro duplicates question verse(s): {dup[:5]}")
    return errs


class _HtmlEmphasisChecker(HTMLParser):
    BLOCK_TAGS = {
        "p", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6",
        "div", "section", "article", "td", "th", "label", "aside", "header", "footer",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.stack: list[tuple[str, int, bool]] = []  # (tag, line, has_content)
        self.in_raw: Optional[str] = None
        self.errs: list[str] = []

    def _mark_content(self) -> None:
        if self.stack:
            t, ln, _ = self.stack[-1]
            self.stack[-1] = (t, ln, True)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("script", "style"):
            self.in_raw = t
            return
        if self.in_raw:
            return
        if t in ("strong", "em"):
            self._mark_content()
            self.stack.append((t, self.getpos()[0], False))
        else:
            self._mark_content()

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if self.in_raw:
            if t == self.in_raw:
                self.in_raw = None
            return
        line = self.getpos()[0]
        if t in ("strong", "em"):
            if not self.stack:
                self.errs.append(f"L{line}: stray </{t}> with no matching opening tag")
            elif self.stack[-1][0] != t:
                top_tag, top_line, _ = self.stack[-1]
                self.errs.append(
                    f"L{line}: misnested </{t}> (expected </{top_tag}> opened at L{top_line} — likely *** collision)"
                )
                for idx in range(len(self.stack) - 1, -1, -1):
                    if self.stack[idx][0] == t:
                        self.stack.pop(idx)
                        break
            else:
                _, open_line, has_content = self.stack.pop()
                if not has_content:
                    self.errs.append(f"L{open_line}: empty <{t}></{t}> tag pair")
        elif t in self.BLOCK_TAGS and self.stack:
            unclosed = ", ".join(f"<{tg}>@L{ln}" for tg, ln, _ in self.stack)
            self.errs.append(f"L{line}: unclosed emphasis tag(s) [{unclosed}] before </{t}>")
            self.stack.clear()

    def handle_data(self, data: str) -> None:
        if self.in_raw:
            return
        if data.strip():
            self._mark_content()
        if "*" in data:
            line = self.getpos()[0]
            snippet = " ".join(data.split())[:90]
            self.errs.append(f"L{line}: stray literal '*' in rendered HTML text -> {snippet!r}")


def check_html_emphasis(html_text: str) -> list[str]:
    """Assert 100% balanced <strong>/<em> tags, zero empty pairs, and zero stray literal '*'."""
    parser = _HtmlEmphasisChecker()
    parser.feed(html_text)
    parser.close()
    if parser.stack:
        unclosed = ", ".join(f"<{tg}>@L{ln}" for tg, ln, _ in parser.stack)
        parser.errs.append(f"EOF: unclosed emphasis tag(s) [{unclosed}]")
    return parser.errs


def _plain(html_fragment: str) -> str:
    return unescape(re.sub(r"<[^>]+>", "", html_fragment))


def _is_valid_comma_continuation(prev_match: re.Match, cur_match: re.Match, between_html: str) -> bool:
    """True when cur_match is a comma-chained same-chapter digit-only continuation (matches fl-tts.js)."""
    if not re.fullmatch(r"\s*,\s*", _plain(between_html)):
        return False
    b0, c0, _, _ = prev_match.groups()
    b1, c1, _, lbl1 = cur_match.groups()
    return b0 == b1 and c0 == c1 and bool(re.fullmatch(r"\d+(?:[–—-]\d+)?", lbl1.strip()))


def check_tts_quote_order(html_text: str) -> list[str]:
    """
    fl-tts.js Quote-Order Gate across all readable HTML body segments:
      a) Hebrew/Greek gloss or text between a closing quote and its tagged citation.
      b) Unquoted verse placed before a tagged verse inside the same parentheses after a closing quote.
      c) Short (<=5 word) untagged phrase in "..." immediately before an untagged link (silent TTS skip risk).
      d) Separated verbatim quote + tagged link leaving an orphan spoken translation name.
    """
    errs: list[str] = []
    body = _strip_attribution_section(html_text)

    for seg in BLOCK_SPLIT_RE.split(body):
        if "/365DBR/bible.html?" not in seg:
            continue

        links = list(LINK_RE.finditer(seg))
        if not links:
            continue

        # Precompute for each link:
        #   - after_quote[i]: True if fl-tts.js treats link i as immediately after a closing quote
        #                     (either directly or via comma-chained same-chapter digit-only continuation)
        #   - has_tag[i]: True if link i (or the tail of its comma-chained continuation) is followed by a translation tag
        after_quote: list[bool] = [False] * len(links)
        direct_after_quote: list[bool] = [False] * len(links)
        has_direct_tag: list[bool] = [False] * len(links)
        chain_tail_idx: list[int] = list(range(len(links)))

        for i, m in enumerate(links):
            pre_plain = _plain(seg[: m.start()])
            if CLOSING_QUOTE_BEFORE_LINK_RE.search(pre_plain):
                direct_after_quote[i] = True
                after_quote[i] = True
            elif i > 0 and after_quote[i - 1] and _is_valid_comma_continuation(
                links[i - 1], m, seg[links[i - 1].end() : m.start()]
            ):
                after_quote[i] = True

            # Check if translation tag immediately follows this link (allowing optional </strong>/</em>/<code>)
            after_slice = seg[m.end() : m.end() + 80]
            after_plain = _plain(after_slice)
            if re.match(r"^\s*" + TRANSLATION_TAG_RE.pattern, after_plain):
                has_direct_tag[i] = True

        # Propagate chain_tail_idx so Romans 13:1 knows its chain ends at 3-4 (which carries -LSB©)
        for i in range(len(links) - 2, -1, -1):
            if _is_valid_comma_continuation(links[i], links[i + 1], seg[links[i].end() : links[i + 1].start()]):
                chain_tail_idx[i] = chain_tail_idx[i + 1]

        # Track tagged link indices already reported under 8a or 8b to avoid duplicate 8d alerts
        reported_tagged: set[int] = set()

        # 8a & 8b: Inspect parenthetical groups immediately after a closing quote
        paren_after_quote_re = re.compile(
            r'["\u201D](?:</(?:em|strong|span)>)*[\s.,;:!?\u2014\u2013\-]*\('
        )
        for pm in paren_after_quote_re.finditer(seg):
            open_pos = pm.end() - 1
            # Walk to matching ')' accounting for nested parens like (חֶסֶד)
            depth = 0
            close_pos = -1
            for pos in range(open_pos, len(seg)):
                ch = seg[pos]
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        close_pos = pos
                        break
            if close_pos == -1:
                continue

            inner_links = [
                (idx, links[idx])
                for idx in range(len(links))
                if open_pos < links[idx].start() and links[idx].end() <= close_pos
            ]
            if not inner_links:
                continue

            tagged_inner = [(idx, lk) for idx, lk in inner_links if has_direct_tag[idx]]
            if not tagged_inner:
                continue

            first_idx, first_lk = inner_links[0]
            between_open_and_first = _plain(seg[open_pos + 1 : first_lk.start()])
            # 8a: Gloss or prose placed between closing quote + '(' and its tagged citation
            if between_open_and_first.strip() and not CLOSING_QUOTE_BEFORE_LINK_RE.search(between_open_and_first):
                first_tagged_idx = tagged_inner[0][0]
                reported_tagged.add(first_tagged_idx)
                snippet = _plain(seg[open_pos : min(close_pos + 1, open_pos + 140)])
                errs.append(
                    f"Gloss/text between closing quote and tagged citation (breaks fl-tts.js suppression): {snippet!r}"
                )
                continue

            # 8b: Unquoted verse placed before a tagged verse inside the same parentheses after a closing quote
            first_group_tail = chain_tail_idx[first_idx]
            first_group_tagged = any(has_direct_tag[k] for k in range(first_idx, first_group_tail + 1))
            if not first_group_tagged:
                for t_idx, _ in tagged_inner:
                    if t_idx > first_group_tail:
                        reported_tagged.add(t_idx)
                        snippet = _plain(seg[open_pos : min(close_pos + 1, open_pos + 140)])
                        errs.append(
                            f"Unquoted verse before tagged verse in same parens after quote: {snippet!r}"
                        )
                        break

        # 8c: Short (<=5 word) untagged phrase in "..." sitting immediately before an untagged link
        for i, m in enumerate(links):
            if not direct_after_quote[i]:
                continue
            tail_idx = chain_tail_idx[i]
            if any(has_direct_tag[k] for k in range(i, tail_idx + 1)):
                continue
            pre_plain = _plain(seg[: m.start()])
            qm = re.search(
                r'["\u201C]([^"\u201C\u201D]{1,120})["\u201D][\s.,;:!?\u2014\u2013\-]*\(?\s*$',
                pre_plain,
            )
            if not qm:
                continue
            phrase = qm.group(1).strip()
            word_count = len(re.findall(r"[A-Za-z0-9'\u2019]+", phrase))
            if 1 <= word_count <= SHORT_UNQUOTED_WORD_LIMIT:
                errs.append(
                    f"Short untagged quote {phrase!r} before untagged link {m.group(4)!r} (silent TTS skip risk)"
                )

        # 8d: Separated verbatim quote + tagged link leaving an orphan spoken translation name
        for i, m in enumerate(links):
            if not has_direct_tag[i] or i in reported_tagged:
                continue
            if not after_quote[i]:
                pre_ctx = _plain(seg[max(0, m.start() - 60) : m.start()])
                post_ctx = _plain(seg[m.start() : min(len(seg), m.end() + 25)])
                errs.append(
                    f"Separated tagged link leaves orphan spoken translation name: ...{pre_ctx}{post_ctx}..."
                )

    return errs


def run_self_tests() -> list[str]:
    """Negative and positive self-tests for every regression gate assertion."""
    failures: list[str] = []

    def _mk_link(book: str, ch: int, v: str, label: str) -> str:
        return (
            f'<a href="/365DBR/bible.html?book={book}&chapter={ch}&verse={v}&fullverse=1" '
            f'class="fl-scripture-link">{label}</a>'
        )

    def _expect_fail(name: str, errs: list[str], substr: str = "") -> None:
        if not errs:
            failures.append(f"SELF-TEST [{name}]: expected failure, got 0 errors")
        elif substr and not any(substr.lower() in e.lower() for e in errs):
            failures.append(f"SELF-TEST [{name}]: expected substring {substr!r}, got {errs}")

    def _expect_pass(name: str, errs: list[str]) -> None:
        if errs:
            failures.append(f"SELF-TEST [{name}]: expected pass, got {errs}")

    # 1. Strict verse-hit cap (>3 fails, <=3 passes)
    lk_pro = _mk_link("PRO", 14, "25", "Proverbs 14:25")
    _, over_fail = check_verse_hit_cap(f"<p>{lk_pro} {lk_pro} {lk_pro} {lk_pro}</p>", cap=3)
    _expect_fail("verse-cap >3", [str(x) for x in over_fail], "PRO.14.25")
    _, over_pass = check_verse_hit_cap(f"<p>{lk_pro} {lk_pro} {lk_pro}</p>", cap=3)
    _expect_pass("verse-cap ==3", [str(x) for x in over_pass])

    # 2. HTML Emphasis Gate negative + positive tests
    _expect_fail(
        "emph misnested *** collision",
        check_html_emphasis("<p><strong>David (<em>WallBuilders</strong></em>)</p>"),
        "misnested",
    )
    _expect_fail(
        "emph unclosed before block end",
        check_html_emphasis("<p><strong>Unclosed bold text</p>"),
        "unclosed",
    )
    _expect_fail(
        "emph stray closing tag",
        check_html_emphasis("<p>Plain text</em></p>"),
        "stray",
    )
    _expect_fail(
        "emph stray literal *",
        check_html_emphasis("<p>Broken ***markdown*** survived build.</p>"),
        "literal '*'",
    )
    _expect_fail(
        "emph empty tag pair",
        check_html_emphasis("<p>Empty <em></em> emphasis.</p>"),
        "empty",
    )
    _expect_pass(
        "emph balanced nested + script *",
        check_html_emphasis(
            "<p><strong><em>The Battle for the Beginning</em></strong></p><script>const x = 6 * 7;</script>"
        ),
    )

    # 3a. Gloss placed between closing quote and tagged citation
    lk_psa = _mk_link("PSA", 136, "1", "Psalm 136:1")
    _expect_fail(
        "quote-order 3a gloss before tagged citation",
        check_tts_quote_order(
            f'<p>He sang, "His lovingkindness endures forever" (<em>chesed</em> (חֶסֶד); {lk_psa} -KJV).</p>'
        ),
        "gloss/text between closing quote",
    )
    _expect_pass(
        "quote-order 3a valid gloss after tagged citation",
        check_tts_quote_order(
            f'<p>He sang, "His lovingkindness endures forever" ({lk_psa} -KJV; <em>chesed</em> (חֶסֶד)).</p>'
        ),
    )

    # 3b. Unquoted verse placed before tagged verse in same parens after closing quote
    lk_jos7 = _mk_link("JOS", 1, "7", "Joshua 1:7")
    lk_jos9 = _mk_link("JOS", 1, "9", "Joshua 1:9")
    _expect_fail(
        "quote-order 3b unquoted before tagged in same parens",
        check_tts_quote_order(f'<p>God commanded, "Be strong and courageous" ({lk_jos7}; {lk_jos9} -LSB©).</p>'),
        "unquoted verse before tagged verse",
    )
    _expect_pass(
        "quote-order 3b valid tagged before unquoted",
        check_tts_quote_order(f'<p>God commanded, "Be strong and courageous" ({lk_jos9} -LSB©; {lk_jos7}).</p>'),
    )
    lk_rom1 = _mk_link("ROM", 13, "1", "Romans 13:1")
    lk_rom34 = _mk_link("ROM", 13, "3-4", "3–4")
    _expect_pass(
        "quote-order 3b valid comma-chained same-chapter tagged continuation",
        check_tts_quote_order(f'<p>Paul wrote, "Every person is to be in subjection" ({lk_rom1}, {lk_rom34} -LSB©).</p>'),
    )

    # 3c. Short non-quote phrase in "..." immediately before untagged link
    lk_exo = _mk_link("EXO", 22, "5-6", "Exodus 22:5–6")
    lk_lev = _mk_link("LEV", 19, "33-34", "Leviticus 19:33–34")
    _expect_fail(
        "quote-order 3c 1-word scare quote before untagged link",
        check_tts_quote_order(f'<p>Burn down a shop while calling it a "protest" ({lk_exo}).</p>'),
        "silent tts skip risk",
    )
    _expect_fail(
        "quote-order 3c 3-word gloss quote before untagged link",
        check_tts_quote_order(f'<p>Hospitality, literally "love of strangers" ({lk_lev}).</p>'),
        "silent tts skip risk",
    )
    _expect_pass(
        "quote-order 3c italicized non-quote before untagged link",
        check_tts_quote_order(f"<p>Burn down a shop while calling it a <em>protest</em> ({lk_exo}).</p>"),
    )
    lk_1jn = _mk_link("1JN", 4, "8", "1 John 4:8")
    _expect_pass(
        "quote-order 3c tagged short Scripture quote",
        check_tts_quote_order(f'<p>Yes, <em>"God is love"</em> ({lk_1jn} -KJV).</p>'),
    )

    # 3d. Separated verbatim quote + tagged link leaving orphan spoken translation name
    lk_1co = _mk_link("1CO", 15, "58", "1 Corinthians 15:58")
    lk_rom8 = _mk_link("ROM", 8, "28", "Romans 8:28")
    _expect_fail(
        "quote-order 3d prose separating quote and tagged link",
        check_tts_quote_order(f'<p>Paul wrote, "Be steadfast" as a charge to believers ({lk_1co} -KJV).</p>'),
        "orphan spoken translation name",
    )
    _expect_fail(
        "quote-order 3d inline tagged link before quote",
        check_tts_quote_order(f'<p>In {lk_rom8} -ESV©, Paul writes, "All things work together."</p>'),
        "orphan spoken translation name",
    )
    lk_pro24 = _mk_link("PRO", 24, "29", "Proverbs 24:29")
    _expect_pass(
        "quote-order 3d valid quote inside parens before tagged link",
        check_tts_quote_order(
            f'<p>Scripture forbids payback ("I will do to him as he has done to me," {lk_pro24} -WEB).</p>'
        ),
    )

    # 4. Attribution-heading split fix (check 5c must not stop at TOC link or chapter feedback footer)
    fake_book_leak = (
        '<aside><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></aside>'
        '<section><footer class="fl-chapter-feedback">Feedback</footer>'
        "<p>Body leak from Lockman Foundation here.</p></section>"
        "<h2>Scripture &amp; Attribution Notes</h2><p>Lockman Foundation attribution.</p>"
    )
    _expect_fail(
        "copyright leak after TOC link and chapter footer",
        check_tts_double_reads_and_copyright(fake_book_leak),
        "boilerplate leak",
    )
    fake_book_clean = (
        '<aside><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></aside>'
        '<section><footer class="fl-chapter-feedback">Feedback</footer>'
        "<p>Clean body prose.</p></section>"
        "<h2>Scripture &amp; Attribution Notes</h2><p>Lockman Foundation attribution.</p>"
    )
    _expect_pass("copyright notice only inside attribution section", check_tts_double_reads_and_copyright(fake_book_clean))

    return failures


def run_all_checks(strict_all: bool = True, run_tests: bool = True) -> int:
    total_failures = 0
    total_warnings = 0
    print("[FL Regression Gate — tools/test_fl_links.py]")

    if run_tests:
        st_fails = run_self_tests()
        if st_fails:
            print(f"  [FAIL] Gate Self-Tests: {len(st_fails)} failure(s)")
            for f in st_fails:
                print(f"         FAIL: {f}")
            total_failures += len(st_fails)
        else:
            print("  [PASS] Gate Self-Tests: all negative & positive assertions passed")

    for bid, label, md_rel, html_rel in discover_books(BASE_DIR):
        html_path = BASE_DIR / html_rel
        md_path = (BASE_DIR / md_rel) if md_rel else None
        if not html_path.exists() or (md_path is not None and not md_path.exists()):
            print(f"  [FAIL] {label}: missing source or HTML ({md_rel} / {html_rel})")
            total_failures += 1
            continue

        md_text = md_path.read_text(encoding="utf-8") if md_path is not None else ""
        html_text = html_path.read_text(encoding="utf-8")

        book_fails: list[str] = []
        book_warns: list[str] = []

        # 1. Broken tails & bogus/out-of-range links
        for e in check_broken_and_bogus_links(html_text):
            book_fails.append(f"[link] {e}")

        # 2. Expanded (book, ch, verse) > 3 hits (strict by default across all books)
        max_hit, over3 = check_verse_hit_cap(html_text, cap=3)
        if over3:
            summary = ", ".join(f"{ref}({cnt})" for ref, cnt, _ in over3[:8])
            if len(over3) > 8:
                summary += f" ... (+{len(over3) - 8} more)"
            msg = f"[verse-cap] {len(over3)} expanded verses >3 hits (max={max_hit}): {summary}"
            if strict_all:
                book_fails.append(msg)
            else:
                book_warns.append(msg)

        # 3. Missing-space boundaries in raw manuscript
        if md_text:
            for e in check_missing_space_boundaries(md_text):
                book_fails.append(f"[spacing] {e}")

        # 4. Body > blockquotes in Book 3
        if bid == "bk-3" and md_text:
            for e in check_book3_body_blockquotes(md_text):
                book_fails.append(f"[blockquote] {e}")

        # 5. TTS double-reads & copyright leaks
        for e in check_tts_double_reads_and_copyright(html_text):
            book_fails.append(f"[tts/copyright] {e}")

        # 6. Lab/Review bulk header link duplication
        for e in check_lab_header_duplication(html_text):
            book_fails.append(f"[lab-dup] {e}")

        # 7. HTML Emphasis Gate (balanced <strong>/<em>, zero stray literal '*', zero *** collisions)
        for e in check_html_emphasis(html_text):
            book_fails.append(f"[emphasis] {e}")

        # 8. fl-tts.js Quote-Order Gate
        for e in check_tts_quote_order(html_text):
            book_fails.append(f"[tts-quote-order] {e}")

        total_failures += len(book_fails)
        total_warnings += len(book_warns)

        status = "FAIL" if book_fails else ("WARN" if book_warns else "PASS")
        print(f"  [{status}] {label}: max_hits={max_hit}, fails={len(book_fails)}, warns={len(book_warns)}")
        for f in book_fails:
            print(f"         FAIL: {f}")
        for w in book_warns:
            print(f"         WARN: {w}")

    if total_failures > 0:
        print(f"[FL Regression Gate FAILED — {total_failures} failure(s), {total_warnings} warning(s)]")
        return 1
    print(f"[FL Regression Gate PASSED — 0 failures, {total_warnings} warning(s)]")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Foundations Library permanent citation & TTS regression gate.")
    parser.add_argument(
        "--strict-all",
        action="store_true",
        default=True,
        help="Enforce strict <=3 expanded hits across all books (now the default).",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run only the gate's negative & positive self-tests and exit.",
    )
    args = parser.parse_args()
    if args.self_test:
        st_fails = run_self_tests()
        if st_fails:
            for f in st_fails:
                print(f"FAIL: {f}", file=sys.stderr)
            sys.exit(1)
        print("[FL Regression Gate Self-Tests PASSED — 0 failures]")
        sys.exit(0)
    sys.exit(run_all_checks(strict_all=args.strict_all))


if __name__ == "__main__":
    main()
