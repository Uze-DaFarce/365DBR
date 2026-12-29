#!/usr/bin/env python3
"""
Foundations Library (FL) Compiler — build_fl.py
Mt. Sinai LLC Monorepo (/home/uze/projects/monorepo/apps/foundations/)

Outputs & Maintains:
1. apps/foundations/data/education.json (Canonical Structured Data Layer - 2 Parts, 8 Chapters, 8 Labs)
2. apps/foundations/what-does-the-bible-say-about-education.html (Canonical Book 2 Web/Print Guide)
3. apps/foundations/what-does-the-bible-say-about-god.html (Canonical Book 1 Metadata/Header Sync)
4. 1-Hop Redirect Stubs:
   - apps/foundations/education.html -> /foundations/what-does-the-bible-say-about-education.html
   - apps/foundations/god.html -> /foundations/what-does-the-bible-say-about-god.html
   - apps/foundations/what-we-know.html -> /foundations/what-does-the-bible-say-about-god.html
   - apps/foundations/what-we-know-about-god.html -> /foundations/what-does-the-bible-say-about-god.html
   - apps/365DBR/What_We_Know.html -> /foundations/what-does-the-bible-say-about-god.html
5. apps/foundations/.htaccess & apps/foundations/404-case-router.html (GoDaddy Case-Insensitive Routing)
"""

import argparse
import html
import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote as url_quote

# ==============================================================================
# 1. PATH & URL CONFIGURATION
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent
MONOREPO_APPS_DIR = BASE_DIR.parent
RAW_MD_PATH = BASE_DIR / "raw" / "education_manuscript.md"
JSON_OUT_PATH = BASE_DIR / "data" / "education.json"
FEEDBACK_EMAIL = "truth@mt-sin.ai"

# Open-book mark aligned to the 14px header icons (FL Hub / Bible). Replaces U+1F56E.
DBR_BOOK_SVG = (
    '<svg class="fl-icon-svg fl-dbr-book" viewBox="0 0 24 24" width="14" height="14" '
    'fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true">'
    '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/>'
    '<path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>'
    "</svg>"
)
DBR_DAILY_LINK = (
    '<a href="/365DBR/" target="_blank" rel="noopener" class="fl-dbr-link">'
    f"{DBR_BOOK_SVG}"
    '<span class="fl-lbl-full">365DBR Daily</span>'
    '<span class="fl-lbl-short">365DBR</span>'
    "</a>"
)

# Book 1: What Does the Bible Say About God? (What We Know About God)
GOD_CANONICAL_SLUG = "what-does-the-bible-say-about-god.html"
GOD_CANONICAL_URL = f"https://mt-sin.ai/foundations/{GOD_CANONICAL_SLUG}"
GOD_CANONICAL_PATH = BASE_DIR / GOD_CANONICAL_SLUG
GOD_RAW_MD_PATH = BASE_DIR / "raw" / "god_manuscript.md"
GOD_JSON_OUT_PATH = BASE_DIR / "data" / "god.json"

# Book 2: What Does the Bible Say About Education?
EDU_CANONICAL_SLUG = "what-does-the-bible-say-about-education.html"
EDU_CANONICAL_URL = f"https://mt-sin.ai/foundations/{EDU_CANONICAL_SLUG}"
EDU_CANONICAL_PATH = BASE_DIR / EDU_CANONICAL_SLUG

# Book 3: What Does the Bible Say About Government?
GOV_CANONICAL_SLUG = "what-does-the-bible-say-about-government.html"
GOV_CANONICAL_URL = f"https://mt-sin.ai/foundations/{GOV_CANONICAL_SLUG}"
GOV_CANONICAL_PATH = BASE_DIR / GOV_CANONICAL_SLUG
GOV_RAW_MD_PATH = BASE_DIR / "raw" / "government_manuscript.md"
GOV_JSON_OUT_PATH = BASE_DIR / "data" / "government.json"

# Book 4: What Does the Bible Say About Love?
LOVE_CANONICAL_SLUG = "what-does-the-bible-say-about-love.html"
LOVE_CANONICAL_URL = f"https://mt-sin.ai/foundations/{LOVE_CANONICAL_SLUG}"
LOVE_CANONICAL_PATH = BASE_DIR / LOVE_CANONICAL_SLUG
LOVE_RAW_MD_PATH = BASE_DIR / "raw" / "love_manuscript.md"
LOVE_JSON_OUT_PATH = BASE_DIR / "data" / "love.json"

# Book 5: What Does the Bible Say About the Church?
CHURCH_CANONICAL_SLUG = "what-does-the-bible-say-about-the-church.html"
CHURCH_CANONICAL_URL = f"https://mt-sin.ai/foundations/{CHURCH_CANONICAL_SLUG}"
CHURCH_CANONICAL_PATH = BASE_DIR / CHURCH_CANONICAL_SLUG
CHURCH_RAW_MD_PATH = BASE_DIR / "raw" / "church_manuscript.md"
CHURCH_JSON_OUT_PATH = BASE_DIR / "data" / "church.json"

# Book 6: What Does the Bible Say About Time?
TIME_CANONICAL_SLUG = "what-does-the-bible-say-about-time.html"
TIME_CANONICAL_URL = f"https://mt-sin.ai/foundations/{TIME_CANONICAL_SLUG}"
TIME_CANONICAL_PATH = BASE_DIR / TIME_CANONICAL_SLUG
TIME_RAW_MD_PATH = BASE_DIR / "raw" / "time_manuscript.md"
TIME_JSON_OUT_PATH = BASE_DIR / "data" / "time.json"

# Book 7: What Does the Bible Say About Words, Truth & Media?
WORDS_CANONICAL_SLUG = "what-does-the-bible-say-about-words.html"
WORDS_CANONICAL_URL = f"https://mt-sin.ai/foundations/{WORDS_CANONICAL_SLUG}"
WORDS_CANONICAL_PATH = BASE_DIR / WORDS_CANONICAL_SLUG
WORDS_RAW_MD_PATH = BASE_DIR / "raw" / "words_manuscript.md"
WORDS_JSON_OUT_PATH = BASE_DIR / "data" / "words.json"

# Redirect & Server Config Paths
REDIRECT_365DBR_PATH = MONOREPO_APPS_DIR / "365DBR" / "What_We_Know.html"
HTACCESS_PATH = BASE_DIR / ".htaccess"
CASE_ROUTER_PATH = BASE_DIR / "404-case-router.html"

# ==============================================================================
# 2. BIBLE BOOK REGISTRY & DETERMINISTIC 365DBR DEEP-LINKER (&fullverse=1)
# ==============================================================================
BIBLE_BOOKS = {
    "Genesis": "GEN", "Exodus": "EXO", "Leviticus": "LEV", "Numbers": "NUM", "Deuteronomy": "DEU",
    "Joshua": "JOS", "Judges": "JDG", "Ruth": "RUT", "1 Samuel": "1SA", "2 Samuel": "2SA",
    "1 Kings": "1KI", "2 Kings": "2KI", "1 Chronicles": "1CH", "2 Chronicles": "2CH",
    "Ezra": "EZR", "Nehemiah": "NEH", "Esther": "EST", "Job": "JOB", "Psalms": "PSA", "Psalm": "PSA",
    "Proverbs": "PRO", "Ecclesiastes": "ECC", "Song of Solomon": "SNG", "Isaiah": "ISA",
    "Jeremiah": "JER", "Lamentations": "LAM", "Ezekiel": "EZK", "Daniel": "DAN",
    "Hosea": "HOS", "Joel": "JOL", "Amos": "AMO", "Obadiah": "OBA", "Jonah": "JON",
    "Micah": "MIC", "Nahum": "NAM", "Habakkuk": "HAB", "Zephaniah": "ZEP", "Haggai": "HAG",
    "Zechariah": "ZEC", "Malachi": "MAL",
    "Matthew": "MAT", "Mark": "MRK", "Luke": "LUK", "John": "JHN", "Acts": "ACT",
    "Romans": "ROM", "1 Corinthians": "1CO", "2 Corinthians": "2CO", "Galatians": "GAL",
    "Ephesians": "EPH", "Philippians": "PHP", "Colossians": "COL",
    "1 Thessalonians": "1TH", "2 Thessalonians": "2TH", "1 Timothy": "1TI", "2 Timothy": "2TI",
    "Titus": "TIT", "Philemon": "PHM", "Hebrews": "HEB", "James": "JAS",
    "1 Peter": "1PE", "2 Peter": "2PE", "1 John": "1JN", "2 John": "2JN", "3 John": "3JN",
    "Jude": "JUD", "Revelation": "REV"
}

BOOK_NAMES_SORTED = sorted(BIBLE_BOOKS.keys(), key=len, reverse=True)
NUMBERED_BOOK_STEMS = "Samuel|Kings|Chronicles|Corinthians|Thessalonians|Timothy|Peter|John"
ONE_CHAPTER_BOOKS = {"Obadiah", "Philemon", "2 John", "3 John", "Jude"}
ONE_CHAPTER_CODES = {"OBA", "PHM", "2JN", "3JN", "JUD"}

MULTI_CH_BOOKS = [b for b in BOOK_NAMES_SORTED if b not in ONE_CHAPTER_BOOKS]
ONE_CH_BOOKS_SORTED = [b for b in BOOK_NAMES_SORTED if b in ONE_CHAPTER_BOOKS]
MULTI_BOOK_PATTERN = "|".join(re.escape(b) for b in MULTI_CH_BOOKS)
ONE_CH_BOOK_PATTERN = "|".join(re.escape(b) for b in ONE_CH_BOOKS_SORTED)

# Require explicit chapter:verse for multi-chapter books so prose mentions ("Genesis 1-11", "Luke 10") never link to verse=1
CH_VERSE_PART = (
    rf"\d+:\d+(?:[-–—]\d+)?"
    rf"(?:\s*,\s*\d+(?!\d*:)(?!\s+(?:{NUMBERED_BOOK_STEMS})\b)(?:[-–—]\d+(?!\d*:))?)*"
)
ONE_CH_REF_PART = (
    rf"(?:\d+:)?\d+(?!\d*:)(?:[-–—]\d+(?!\d*:))?"
    rf"(?:\s*,\s*\d+(?!\d*:)(?!\s+(?:{NUMBERED_BOOK_STEMS})\b)(?:[-–—]\d+(?!\d*:))?)*"
)

CITATION_REGEX = re.compile(
    rf"\b(?:"
    rf"(?P<mbook>{MULTI_BOOK_PATTERN})\s+(?P<mref>{CH_VERSE_PART})"
    rf"(?P<mtail>(?:\s*[;,]\s*(?!\d+\s+(?:{NUMBERED_BOOK_STEMS})\b){CH_VERSE_PART})*)"
    rf"|"
    rf"(?P<obook>{ONE_CH_BOOK_PATTERN})\s+(?P<oref>{ONE_CH_REF_PART})"
    rf"(?P<otail>(?:\s*(?:;|,(?=\s*\d+:))\s*(?!\d+\s+(?:{NUMBERED_BOOK_STEMS})\b){ONE_CH_REF_PART})*)"
    rf")"
)

def _normalize_verse_spec(v_str: str) -> str:
  clean = v_str.strip().replace("—", "-").replace("–", "-")
  first_chunk = re.split(r"[\s,]", clean)[0]
  m = re.match(r"^(\d+)(?:-(\d+))?$", first_chunk)
  if m:
    start, end = m.group(1), m.group(2)
    return f"{start}-{end}" if (end and end != start) else start
  digits = re.sub(r"\D", "", first_chunk)
  return digits or "1"


def build_365dbr_url(book_code: str, ch_verse_str: str) -> str:
  clean = ch_verse_str.strip().replace("—", "-").replace("–", "-")
  if book_code in ONE_CHAPTER_CODES and ":" not in clean:
    v_spec = _normalize_verse_spec(clean)
    return (
        f"/365DBR/bible.html?book={book_code}&chapter=1&verse={v_spec}&fullverse=1"
    )
  if ":" in clean:
    ch_part, v_part = clean.split(":", 1)
    ch = re.sub(r"\D", "", ch_part) or "1"
    v_spec = _normalize_verse_spec(v_part)
    return (
        f"/365DBR/bible.html?book={book_code}&chapter={ch}&verse={v_spec}&fullverse=1"
    )
  else:
    ch = re.split(r"[-\s,]", clean)[0]
    ch = re.sub(r"\D", "", ch) or "1"
    return f"/365DBR/bible.html?book={book_code}&chapter={ch}&verse=1&fullverse=1"


def _format_ref_group(book_name: str, book_code: str, ref_group: str, include_book: bool) -> str:
    s = ref_group.strip()
    if ":" not in s:
        url = build_365dbr_url(book_code, s)
        label = f"{book_name} {s}" if include_book else s
        return (
            f'<a href="{url}" class="fl-scripture-link" '
            f'title="Open {book_name} {s} in 365DBR Scripture Reader">{label}</a>'
        )

    ch_part, v_part = s.split(":", 1)
    ch = re.sub(r"\D", "", ch_part) or "1"
    v_tokens = re.split(r"(\s*,\s*)", v_part)
    out_parts = []
    first_seg = True
    for tok in v_tokens:
        if re.match(r"^\s*,\s*$", tok):
            out_parts.append(tok)
        elif tok.strip():
            seg = tok.strip()
            url = build_365dbr_url(book_code, f"{ch}:{seg}")
            if first_seg:
                label = f"{book_name} {ch_part.strip()}:{seg}" if include_book else f"{ch_part.strip()}:{seg}"
                title_ref = f"{book_name} {ch_part.strip()}:{seg}"
                first_seg = False
            else:
                label = seg
                title_ref = f"{book_name} {ch_part.strip()}:{seg}"
            out_parts.append(
                f'<a href="{url}" class="fl-scripture-link" '
                f'title="Open {title_ref} in 365DBR Scripture Reader">{label}</a>'
            )
    return "".join(out_parts)


def linkify_scripture_references(html_text: str) -> str:
    tokens = re.split(
        r"(<a\b[^>]*>.*?</a>)", html_text, flags=re.IGNORECASE | re.DOTALL
    )
    out = []
    for tok in tokens:
        if tok.lower().startswith("<a "):
            out.append(tok)
            continue

        def _replace_match(m: re.Match) -> str:
            book_name = m.group("mbook") or m.group("obook")
            ref = m.group("mref") or m.group("oref")
            tail = (m.group("mtail") if m.group("mbook") else m.group("otail")) or ""
            book_code = BIBLE_BOOKS[book_name]
            linked = _format_ref_group(book_name, book_code, ref, include_book=True)

            if tail:
                parts = re.split(r"(\s*;\s*|\s*,\s*(?=\d+:))", tail)
                for p in parts:
                    if re.match(r"^\s*[;,]\s*$", p):
                        linked += p
                    elif p.strip():
                        linked += _format_ref_group(book_name, book_code, p.strip(), include_book=False)
            return linked

        out.append(CITATION_REGEX.sub(_replace_match, tok))
    return "".join(out)


def write_if_changed(path: Path, new_content: str, dry_run: bool = False) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old_content = path.read_text(encoding="utf-8")
            if old_content == new_content:
                print(f" [UNCHANGED] {path}")
                return False
        except Exception:
            pass
    if dry_run:
        print(f" [DRY-RUN: WOULD UPDATE] {path}")
        return True
    path.write_text(new_content, encoding="utf-8")
    print(f" [UPDATED]   {path}")
    return True


def write_json_if_changed(path: Path, doc_data: dict, dry_run: bool = False) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    new_ts = doc_data.get("generated_at", "")
    ordered = {k: v for k, v in doc_data.items() if k != "generated_at"}
    if path.exists():
        try:
            existing_raw = path.read_text(encoding="utf-8")
            existing_json = json.loads(existing_raw)
            existing_cmp = {k: v for k, v in existing_json.items() if k != "generated_at"}
            if existing_cmp == ordered and "generated_at" in existing_json:
                ordered["generated_at"] = existing_json["generated_at"]
                candidate_str = json.dumps(ordered, indent=2, ensure_ascii=False)
                if existing_raw == candidate_str:
                    print(f" [UNCHANGED] {path}")
                    return False
                if not dry_run:
                    path.write_text(candidate_str, encoding="utf-8")
                    print(f" [UPDATED KEY ORDER] {path}")
                else:
                    print(f" [DRY-RUN: WOULD REORDER KEYS] {path}")
                return True
        except Exception:
            pass
    ordered["generated_at"] = new_ts
    new_str = json.dumps(ordered, indent=2, ensure_ascii=False)
    return write_if_changed(path, new_str, dry_run=dry_run)

# ==============================================================================
# 3. SURGICAL MANUSCRIPT CLEANUP RULES
# ==============================================================================
def clean_manuscript_text(raw_text: str) -> str:
  text = raw_text.replace("\r\n", "\n").replace("\u00a0", " ")
  for esc, char in [
      (r"\#", "#"),
      (r"\!", "!"),
      (r"\~", "~"),
      (r"\_", "_"),
      (r"\[", "["),
      (r"\]", "]"),
      (r"\&", "&"),
      (r"\.", "."),
      (r"\)", ")"),
      (r"\(", "("),
  ]:
    text = text.replace(esc, char)
  text = text.replace(
      "directed primary from Parent to Child",
      "directed primarily from Parent to Child",
  )
  text = re.sub(r"\(Genesis 39:9\)\.Notice", "(Genesis 39:9). Notice", text)
  text = re.sub(r"^(\s*\d+\.\s+)\*\*\d+\.\s+", r"\1**", text, flags=re.MULTILINE)
  text = re.sub(
      r"^(\s*[\-\*]\s+)\*\*(\d+\.)\s+", r"\1**", text, flags=re.MULTILINE
  )
  text = re.sub(
      r"^\s*1\.\s+\*\*Step 4:\s*Family Prayer\*\*",
      "**Step 4: Family Prayer**",
      text,
      flags=re.MULTILINE,
  )
  text = re.sub(r"^\s*<!--\s*end list\s*-->\s*$", "", text, flags=re.MULTILINE)
  return text

def strip_md_wrappers(line: str) -> str:
    s = re.sub(r"^#+\s*", "", line.strip())
    s = s.replace("**", "").strip()
    return s

# ==============================================================================
# 4. MARKDOWN TO STRUCTURED JSON AST PARSER
# ==============================================================================
def parse_manuscript_to_json(cleaned_md: str) -> dict:
    lines = cleaned_md.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_edu_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": EDU_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/foundations/education.html",
            "sibling_god_url": GOD_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-education",
            "slug": "what-does-the-bible-say-about-education",
            "short_slug": "edu",
            "title": "What Does the Bible Say About Education?",
            "subtitle": "Foundational Truths, Biblically Backed",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Ken Ham",
                "Patricia Engler",
                "Britt Beemer",
                "Answers in Genesis (AiG)",
                "Gemini"
            ],
            "anchor_scriptures": [
                "Psalm 11:3",
                "Proverbs 1:7",
                "1 Corinthians 3:11",
                "Genesis 1–11"
            ]
        },
        "intro": {
            "title": "About This Resource & Attribution",
            "blocks": []
        },
        "parts": [],
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
    }

    current_part = None
    current_chapter = None
    current_section = None
    current_lab = None
    input_counter = 0

    def add_block(target_list: list, text_line: str):
        nonlocal input_counter
        stripped = text_line.strip()
        if not stripped:
            return

        if "HTML BUILD NOTE:" in stripped:
            if "static visual comparison chart" in stripped:
                target_list.append({"type": "widget", "widget_id": "k12_hours_svg_chart"})
                return
            elif "interactive Lab #2 calculator" in stripped:
                target_list.append({"type": "widget", "widget_id": "lab2_hour_audit_calculator"})
                return

        if "_____" in stripped:
            input_counter += 1
            lab_num = current_lab["lab_number"] if current_lab else 0
            field_id = f"fl_edu_lab{lab_num}_input_{input_counter}"
            label_part = re.sub(r"_+", "", stripped).strip()
            label_clean = re.sub(r"^[\-\*\s]+", "", label_part).replace("*", "").strip()
            is_numeric_audit = "Weekly " in label_clean and ("hours:" in label_clean or "hours (" in label_clean)
            is_signature = any(k in label_clean for k in ["Signatures:", "Date Signed:"])
            target_list.append({
                "type": "lab_input",
                "input_id": field_id,
                "label": label_clean or "Our Family's Answer:",
                "input_kind": "number" if is_numeric_audit else ("signature" if is_signature else "textarea")
            })
            return

        if re.match(r"^(\-|\*)\s+", stripped):
            content = re.sub(r"^(\-|\*)\s+", "", stripped)
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", stripped):
            content = re.sub(r"^\d+\.\s+", "", stripped)
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": stripped})

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        bare = strip_md_wrappers(line)
        is_heading_line = line.startswith("#") or (line.startswith("**") and line.endswith("**"))

        if bare.startswith("What Does the Bible Say About Education?") or bare.startswith("Foundational Truths"):
            continue
        if bare.startswith("About This Resource & Attribution"):
            continue

        if re.match(r"^PART\s+(I|II|1|2)\b", bare, re.IGNORECASE):
            part_num = 1 if re.match(r"^PART\s+(I|1)\b", bare, re.IGNORECASE) and not bare.upper().startswith("PART II") else 2
            current_part = {
                "part_number": part_num,
                "id": f"part-{part_num}",
                "title": bare,
                "subtitle": "",
                "tagline": "",
                "direction": "Parent-to-Child" if part_num == 1 else "Student-to-Parent",
                "baton_callout": None,
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_lab = None
            continue

        m_ch = re.match(r"^Chapter\s+(\d+)\s*:\s*(.+)$", bare, re.IGNORECASE)
        if m_ch and is_heading_line:
            ch_num = int(m_ch.group(1))
            if current_part is None:
                current_part = {
                    "part_number": 1 if ch_num <= 4 else 2,
                    "id": f"part-{1 if ch_num <= 4 else 2}",
                    "title": "PART I: THE BIBLICAL MANDATE" if ch_num <= 4 else "PART II: THE BABYLON SURVIVAL GUIDE",
                    "subtitle": "",
                    "tagline": "",
                    "direction": "Parent-to-Child" if ch_num <= 4 else "Student-to-Parent",
                    "baton_callout": None,
                    "chapters": []
                }
                doc_data["parts"].append(current_part)

            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": bare,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "lab": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_lab = None
            continue

        if current_part is not None and current_chapter is None:
            if "Why the Baton Passes Here" in bare:
                current_part["baton_callout"] = {"title": bare, "blocks": []}
            elif current_part["baton_callout"] is not None:
                add_block(current_part["baton_callout"]["blocks"], line)
            elif is_heading_line:
                if not current_part["subtitle"]:
                    current_part["subtitle"] = bare
                else:
                    current_part["tagline"] = bare
            else:
                if not current_part["subtitle"]:
                    current_part["subtitle"] = bare
            continue

        m_lab = re.search(r"(?:Family Table|Student-to-Parent|Family\s*&\s*Student Commissioning)\s+Lab\s*#(\d+)", bare, re.IGNORECASE)
        if m_lab and current_chapter is not None and (is_heading_line or bare.startswith("6. Family")):
            lab_num = int(m_lab.group(1))
            lab_title_clean = re.sub(r"^6\.\s*", "", bare)
            lab_dir = (
                "Parent-to-Child" if lab_num <= 4
                else ("Student-to-Parent" if lab_num <= 7 else "Joint Family & Student Commissioning")
            )
            current_lab = {
                "lab_number": lab_num,
                "id": f"lab-{lab_num}",
                "direction": lab_dir,
                "title": lab_title_clean,
                "blocks": []
            }
            current_chapter["lab"] = current_lab
            current_section = None
            continue

        if current_chapter is not None and current_lab is None and line.startswith("#"):
            if not current_chapter["subtitle"] and not current_chapter["blocks"] and not current_chapter["sections"]:
                current_chapter["subtitle"] = bare
                continue
            sec_idx = len(current_chapter["sections"]) + 1
            current_section = {
                "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                "heading": bare,
                "blocks": []
            }
            current_chapter["sections"].append(current_section)
            continue

        if current_lab is not None:
            add_block(current_lab["blocks"], line)
        elif current_section is not None:
            add_block(current_section["blocks"], line)
        elif current_chapter is not None:
            add_block(current_chapter["blocks"], line)
        elif current_part is None:
            add_block(doc_data["intro"]["blocks"], line)

    return doc_data

# ==============================================================================
# 5. INLINE MARKDOWN FORMATTER & WIDGET RENDERERS
# ==============================================================================
SOCIAL_SVG_PATHS = {
    "x": (
        "X (Twitter)",
        '<svg class="fl-social-icon" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true" focusable="false"><path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/></svg>',
    ),
    "youtube": (
        "YouTube",
        '<svg class="fl-social-icon" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true" focusable="false"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>',
    ),
    "facebook": (
        "Facebook",
        '<svg class="fl-social-icon" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true" focusable="false"><path d="M24 12.073c0-6.627-5.373-12-12-12s-12 5.373-12 12c0 5.99 4.388 10.954 10.125 11.854v-8.385H7.078v-3.47h3.047V9.43c0-3.007 1.792-4.669 4.533-4.669 1.312 0 2.686.235 2.686.235v2.953H15.83c-1.491 0-1.956.925-1.956 1.874v2.25h3.328l-.532 3.47h-2.796v8.385C19.612 23.027 24 18.062 24 12.073z"/></svg>',
    ),
    "instagram": (
        "Instagram",
        '<svg class="fl-social-icon" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true" focusable="false"><path d="M12 2.163c3.204 0 3.584.012 4.85.07 3.252.148 4.771 1.691 4.919 4.919.058 1.265.069 1.645.069 4.849 0 3.205-.012 3.584-.069 4.849-.149 3.225-1.664 4.771-4.919 4.919-1.266.058-1.644.07-4.85.07-3.204 0-3.584-.012-4.849-.07-3.26-.149-4.771-1.699-4.919-4.92-.058-1.265-.07-1.644-.07-4.849 0-3.204.013-3.583.07-4.849.149-3.227 1.664-4.771 4.919-4.919 1.266-.057 1.645-.069 4.849-.069zm0-2.163c-3.259 0-3.667.014-4.947.072-4.358.2-6.78 2.618-6.98 6.98-.059 1.281-.073 1.689-.073 4.948 0 3.259.014 3.668.072 4.948.2 4.358 2.618 6.78 6.98 6.98 1.281.058 1.689.072 4.948.072 3.259 0 3.668-.014 4.948-.072 4.354-.2 6.782-2.618 6.979-6.98.059-1.28.073-1.689.073-4.948 0-3.259-.014-3.667-.072-4.947-.196-4.354-2.617-6.78-6.979-6.98-1.281-.059-1.69-.073-4.949-.073zm0 5.838c-3.403 0-6.162 2.759-6.162 6.162s2.759 6.163 6.162 6.163 6.162-2.759 6.162-6.163c0-3.403-2.759-6.162-6.162-6.162zm0 10.162c-2.209 0-4-1.79-4-4 0-2.209 1.791-4 4-4s4 1.791 4 4c0 2.21-1.791 4-4 4zm6.406-11.845c-.796 0-1.441.645-1.441 1.44s.645 1.44 1.441 1.44c.795 0 1.439-.645 1.439-1.44s-.644-1.44-1.439-1.44z"/></svg>',
    ),
    "rumble": (
        "Rumble",
        '<svg class="fl-social-icon" viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true" focusable="false"><path d="M13.39 2.22c-3.15-.63-6.52.27-8.79 2.37-2.31 2.13-3.23 5.48-2.42 8.53.79 2.98 3.19 5.48 6.13 6.42 3.12 1 6.69.34 9.21-1.72 2.47-2.02 3.69-5.32 3.14-8.47-.55-3.19-3.03-5.94-6.17-6.88-.36-.11-.73-.18-1.1-.25zM9.5 8.25c.28-.16.63-.15.91.02l5.25 3.25c.46.28.46.96 0 1.24l-5.25 3.25c-.28.17-.63.18-.91.02-.28-.16-.45-.46-.45-.79v-6.2c0-.33.17-.63.45-.79z"/></svg>',
    ),
}

def render_ext_or_social_link(label: str, url: str) -> str:
    u_low = url.lower()
    platform_key = None
    if "x.com/" in u_low or "twitter.com/" in u_low:
        platform_key = "x"
    elif "youtube.com/" in u_low or "youtu.be/" in u_low:
        platform_key = "youtube"
    elif "facebook.com/" in u_low:
        platform_key = "facebook"
    elif "instagram.com/" in u_low:
        platform_key = "instagram"
    elif "rumble.com/" in u_low:
        platform_key = "rumble"

    if not platform_key:
        return f'<a href="{url}" target="_blank" rel="noopener" class="fl-ext-link">{label}</a>'

    plat_name, svg_icon = SOCIAL_SVG_PATHS[platform_key]
    clean_label = label.strip()
    if clean_label.startswith("http://") or clean_label.startswith("https://"):
        m_handle = re.search(r"/(@[A-Za-z0-9_.-]+)", url)
        if m_handle:
            clean_label = m_handle.group(1)
        else:
            m_slug = re.search(r"/(?:c|user|channel)/([^/?#]+)", url)
            if m_slug:
                clean_label = m_slug.group(1)
            else:
                m_tail = re.search(r"https?://[^/]+/([^/?#]+)", url)
                if m_tail:
                    clean_label = "@" + m_tail.group(1).lstrip("@")

    title_attr = html.escape(f"{clean_label} on {plat_name}", quote=True)
    return (
        f'<a href="{url}" target="_blank" rel="noopener" '
        f'class="fl-ext-link fl-social-link fl-social-{platform_key}" '
        f'title="{title_attr}" aria-label="{title_attr}">'
        f'{svg_icon}<span>{clean_label}</span></a>'
    )

def format_inline_md(text: str) -> str:
  s = html.escape(text, quote=False)
  # Strip markdown backticks around URLs, bare domains (e.g. `x.com`), or @handles (including dots/hyphens)
  s = re.sub(r"`((?:https?://)?[A-Za-z0-9.-]+\.[a-z]{2,}[^`\s]*)`", r"\1", s)
  s = re.sub(r"`(@[A-Za-z0-9_.-]+)`", r"\1", s)
  s = re.sub(
      r"&lt;(https?://[^&>\s]+)&gt;",
      lambda m: render_ext_or_social_link(m.group(1), m.group(1)),
      s,
  )
  s = re.sub(
      r"\[([^\]]+)\]\((https?://[^\)]+)\)",
      lambda m: render_ext_or_social_link(m.group(1), m.group(2)),
      s,
  )
  s = re.sub(r"\*\*\*(.+?)\*\*\*", r"<strong><em>\1</em></strong>", s)
  s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
  s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
  s = re.sub(r"(?<![A-Za-z0-9])_(.+?)_(?![A-Za-z0-9])", r"<em>\1</em>", s)
  s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)

  # Swap web-only phrasing for natural print-table phrasing when printed
  web_to_print_swaps = [
      (
          "in your print Bible or by using the interactive verse links",
          (
              'in your Bible<span class="web-only"> (or click the interactive'
              " verse links)</span>"
          ),
      ),
      (
          "in your print Bible or the online text",
          'in your Bible<span class="web-only"> or the online text</span>',
      ),
      (
          "in your print Bible or the integrated 365DBR Scripture reader",
          (
              'in your Bible<span class="web-only"> or the integrated 365DBR'
              " Scripture reader</span>"
          ),
      ),
      (
          (
              "in your printed Bibles or by using <strong>the integrated 365DBR"
              " Scripture reader</strong>"
          ),
          (
              'in your Bible<span class="web-only"> or by using <strong>the'
              " integrated 365DBR Scripture reader</strong></span>"
          ),
      ),
      (
          "Open your Bibles using the interactive verse links and read",
          (
              'Open your Bible<span class="web-only"> (or use the interactive'
              " verse links)</span> and read"
          ),
      ),
      (
          "Gather around the table with a notebook, pen, and the integrated"
          " 365DBR Scripture reader.",
          (
              "Gather around the table with your Bible, a notebook, and a"
              ' pen<span class="web-only"> (or use the integrated 365DBR'
              " Scripture reader)</span>."
          ),
      ),
      (
          " — Print or Discuss at the Table",
          '<span class="web-only"> — Print or Discuss at the Table</span>',
      ),
  ]
  for old_str, new_str in web_to_print_swaps:
    s = s.replace(old_str, new_str)

  return linkify_scripture_references(s)

def render_k12_static_svg_chart() -> str:
    return """
    <figure class="fl-chart-card" id="k12-hours-comparison-chart" aria-label="K through 12 Hours Comparison Chart">
      <div class="fl-chart-header">
        <h4>K–12 Cumulative Worldview Shaping: 13-Year Hour Comparison</h4>
        <p class="fl-chart-sub">Comparing 13 years (Kindergarten through 12th Grade) of secular classroom immersion vs. Sunday-only attendance vs. the Biblical Partnership of Daily Personal Study (Psalm 1:2; Joshua 1:8; Acts 17:11) &amp; Family Table Discipleship (Deuteronomy 6:6–9).</p>
      </div>
      <svg viewBox="0 0 820 310" class="fl-svg-chart" role="img" aria-labelledby="svg-k12-title">
        <title id="svg-k12-title">K-12 Secular Classroom Hours vs Time in God's Word</title>
        <rect x="0" y="0" width="820" height="310" rx="8" fill="#faf8f5" stroke="#d6cfc2" stroke-width="1.5"/>
        <line x1="230" y1="35" x2="230" y2="255" stroke="#bfb6a5" stroke-width="1.5"/>
        <line x1="410" y1="35" x2="410" y2="255" stroke="#e5dec9" stroke-dasharray="4,4"/>
        <line x1="590" y1="35" x2="590" y2="255" stroke="#e5dec9" stroke-dasharray="4,4"/>
        <line x1="770" y1="35" x2="770" y2="255" stroke="#e5dec9" stroke-dasharray="4,4"/>

        <text x="218" y="72" text-anchor="end" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#2c2520">Secular K–12 Classroom</text>
        <text x="218" y="90" text-anchor="end" font-family="Merriweather, serif" font-size="11" fill="#6b5e53">(35 hrs/wk × 36 wks × 13 yrs)</text>
        <rect x="230" y="52" width="520" height="44" rx="4" fill="#9e2a2b"/>
        <text x="758" y="79" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#9e2a2b">16,380 hrs (12,000–14,000+ core)</text>

        <text x="218" y="147" text-anchor="end" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#2c2520">Sunday School / Youth Only</text>
        <text x="218" y="165" text-anchor="end" font-family="Merriweather, serif" font-size="11" fill="#6b5e53">(~40 min/wk × 52 wks × 13 yrs)</text>
        <rect x="230" y="127" width="18" height="44" rx="3" fill="#d97706"/>
        <text x="256" y="154" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#b45309">~450 hrs (30:1 Ratio Deficit)</text>

        <text x="218" y="222" text-anchor="end" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#1e3a5f">Daily Personal + Family + Church</text>
        <text x="218" y="240" text-anchor="end" font-family="Merriweather, serif" font-size="11" fill="#6b5e53">(Ps 1:2; Josh 1:8; Deut 6:6–9)</text>
        <rect x="230" y="202" width="185" height="44" rx="4" fill="#1e3a5f"/>
        <text x="425" y="229" font-family="Merriweather, serif" font-size="13" font-weight="bold" fill="#1e3a5f">3,500–5,000+ hrs (+ Christ-Centered Ed)</text>

        <text x="410" y="288" text-anchor="middle" font-family="Merriweather, serif" font-size="11.5" font-style="italic" fill="#4a4036">
          "Everyone, after he has been fully trained (katērtismenos — κατηρτισμένος), will be like his teacher." — Luke 6:40
        </text>
      </svg>
    </figure>
    """

def render_lab2_interactive_calculator() -> str:
    return """
    <div class="fl-calculator-card" id="fl-lab2-calculator">
      <h4>Interactive Lab #2: 12-Year (K–12) Worldview Hour Audit Calculator</h4>
      <p class="fl-calc-desc">Enter your household's estimated <strong>weekly hours</strong> below. Your values save automatically to your browser (<code>fl_edu_calc_...</code>) and render your personalized 12-year cumulative worldview trajectory.</p>
      <div class="fl-calc-grid">
        <div class="fl-calc-field">
          <label for="fl_edu_calc_school">1. Weekly Secular School &amp; Homework Hours:</label>
          <input type="number" id="fl_edu_calc_school" class="fl-persist-input fl-calc-input" data-storage-key="fl_edu_calc_school" min="0" max="100" step="0.5" value="35" />
          <span class="fl-calc-print-line">_______ hrs/wk</span>
        </div>
        <div class="fl-calc-field">
          <label for="fl_edu_calc_media">2. Weekly Secular Media, Gaming &amp; Screen Hours:</label>
          <input type="number" id="fl_edu_calc_media" class="fl-persist-input fl-calc-input" data-storage-key="fl_edu_calc_media" min="0" max="100" step="0.5" value="20" />
          <span class="fl-calc-print-line">_______ hrs/wk</span>
        </div>
        <div class="fl-calc-field">
          <label for="fl_edu_calc_personal">3. Weekly Personal / Private Bible Study Hours (Psalm 1:2; Joshua 1:8; Acts 17:11):</label>
          <input type="number" id="fl_edu_calc_personal" class="fl-persist-input fl-calc-input" data-storage-key="fl_edu_calc_personal" min="0" max="100" step="0.25" value="1.75" />
          <span class="fl-calc-print-line">_______ hrs/wk</span>
        </div>
        <div class="fl-calc-field">
          <label for="fl_edu_calc_family">4. Weekly Family Table Study &amp; Church Hours (Deuteronomy 6:6–9):</label>
          <input type="number" id="fl_edu_calc_family" class="fl-persist-input fl-calc-input" data-storage-key="fl_edu_calc_family" min="0" max="100" step="0.25" value="3.5" />
          <span class="fl-calc-print-line">_______ hrs/wk</span>
        </div>
      </div>
      <div class="fl-calc-results" id="fl-calc-results-box">
        <div class="fl-calc-bars">
          <div class="fl-bar-row">
            <div class="fl-bar-label">
              <strong>12-Year Secular Stream (School + Media):</strong>
              <span id="fl-12yr-secular-val">0 hrs</span>
            </div>
            <div class="fl-bar-track"><div id="fl-12yr-secular-bar" class="fl-bar-fill fl-bar-secular" style="width: 85%;"></div></div>
          </div>
          <div class="fl-bar-row">
            <div class="fl-bar-label">
              <strong>12-Year Word of God Stream (Personal + Family/Church):</strong>
              <span id="fl-12yr-biblical-val">0 hrs</span>
            </div>
            <div class="fl-bar-track"><div id="fl-12yr-biblical-bar" class="fl-bar-fill fl-bar-biblical" style="width: 15%;"></div></div>
          </div>
        </div>
        <p id="fl-calc-summary-verdict" class="fl-calc-verdict"></p>
      </div>
      <div class="fl-calc-print-worksheet print-only">
        <strong>Paper Worksheet 12-Year (K–12) Worldview Audit Formula:</strong><br/>
        &bull; <strong>12-Yr Secular Stream:</strong> (Line 1 School Hrs × 432 wks) + (Line 2 Media Hrs × 624 wks) = <strong>_____________ Secular Hours</strong><br/>
        &bull; <strong>12-Yr Word of God Stream:</strong> (Line 3 Personal Hrs + Line 4 Family/Church Hrs) × 624 wks = <strong>_____________ Biblical Hours</strong><br/>
        &bull; <strong>Our Household Ratio:</strong> Secular Hours &divide; Biblical Hours = <strong>________ to 1</strong>
      </div>
    </div>
    """

def render_blocks_html(blocks: list, pid_prefix: str = "") -> str:
    html_out = []
    in_ul = False
    in_ol = False
    in_audit = False
    p_idx = 0
    c_idx = 0

    def close_lists():
        nonlocal in_ul, in_ol, in_audit
        if in_ul:
            html_out.append("</ul>")
            in_ul = False
        if in_ol:
            html_out.append("</ol>")
            in_ol = False
        if in_audit:
            html_out.append("</ul>")
            in_audit = False

    for b in blocks:
        btype = b["type"]
        if btype == "ul_item":
          if in_ol:
            html_out.append("</ol>")
            in_ol = False
          if in_audit:
            html_out.append("</ul>")
            in_audit = False
          if not in_ul:
            html_out.append('<ul class="fl-list">')
            in_ul = True
          rendered_item = format_inline_md(b["text"]).strip()
          if re.match(r"^<strong>.+?:</strong>$", rendered_item):
            html_out.append(f'<li class="fl-list-lead">{rendered_item}</li>')
          else:
            html_out.append(f"<li>{rendered_item}</li>")
        elif btype == "ol_item":
            if in_ul:
                html_out.append("</ul>")
                in_ul = False
            if in_audit:
                html_out.append("</ul>")
                in_audit = False
            if not in_ol:
                html_out.append('<ol class="fl-list">')
                in_ol = True
            html_out.append(f"<li>{format_inline_md(b['text'])}</li>")
        elif btype == "audit_checkbox":
            if in_ul:
                html_out.append("</ul>")
                in_ul = False
            if in_ol:
                html_out.append("</ol>")
                in_ol = False
            if not in_audit:
                html_out.append('<ul class="fl-audit-checklist">')
                in_audit = True
            fid = b["input_id"]
            lbl = format_inline_md(b["label"])
            html_out.append(
                f'<li class="fl-audit-item" data-audit-item="{fid}">'
                f'<label class="fl-audit-label" for="{fid}">'
                f'<input type="checkbox" id="{fid}" class="fl-persist-checkbox" data-storage-key="{fid}" />'
                f'<span class="fl-print-check-box" data-print-check="{fid}">☐</span>'
                f'<span>{lbl}</span>'
                f'</label></li>'
            )
        else:
            close_lists()
            if btype == "paragraph":
                if pid_prefix:
                    p_idx += 1
                    pid_attr = f' data-pid="{pid_prefix}-p{p_idx}"'
                else:
                    pid_attr = ""
                html_out.append(f"<p{pid_attr}>{format_inline_md(b['text'])}</p>")
            elif btype in ("callout", "blockquote"):
                if pid_prefix:
                    c_idx += 1
                    pid_attr = f' data-pid="{pid_prefix}-callout{c_idx}"'
                else:
                    pid_attr = ""
                c_title = f'<h4>{format_inline_md(b["title"])}</h4>' if b.get("title") else ""
                c_body = render_blocks_html(b["blocks"]) if b.get("blocks") else f'<p>{format_inline_md(b.get("text", ""))}</p>'
                html_out.append(f'<aside class="fl-callout"{pid_attr}>{c_title}{c_body}</aside>')
            elif btype == "h4":
                html_out.append(f'<h4 class="fl-h4-subheading">{format_inline_md(b["text"])}</h4>')
            elif btype == "widget":
                if b["widget_id"] == "k12_hours_svg_chart":
                    html_out.append(render_k12_static_svg_chart())
                elif b["widget_id"] == "lab2_hour_audit_calculator":
                    html_out.append(render_lab2_interactive_calculator())
            elif btype == "lab_input":
                if b["input_kind"] == "number":
                    continue
                fid = b["input_id"]
                lbl = format_inline_md(b["label"])
                if b["input_kind"] == "signature":
                    html_out.append(f"""
                    <div class="fl-lab-response-block fl-signature-field">
                      <label for="{fid}" class="fl-response-label">{lbl}</label>
                      <input type="text" id="{fid}" class="fl-persist-input fl-sig-input" data-storage-key="{fid}" placeholder="Type full name(s) or print to sign by hand..." />
                      <div class="fl-print-blank-line fl-print-sig-line" data-print-for="{fid}">________________________________________________________</div>
                    </div>
                    """)
                else:
                    extra_items_html = ""
                    if b.get("prompt_items"):
                        li_str = "".join(f"<li>{format_inline_md(it)}</li>" for it in b["prompt_items"])
                        extra_items_html = f'<ol class="fl-list" style="margin: 6px 0 10px;">{li_str}</ol>'
                    html_out.append(f"""
                    <div class="fl-lab-response-block">
                      <label for="{fid}" class="fl-response-label">{lbl}</label>
                      {extra_items_html}
                      <textarea id="{fid}" class="fl-persist-input fl-textarea" data-storage-key="{fid}" rows="3" placeholder="Type your household's biblical response here (saved automatically in this browser)..."></textarea>
                      <div class="fl-print-blank-line" data-print-for="{fid}">
                        <div>__________________________________________________________________________________________</div>
                        <div>__________________________________________________________________________________________</div>
                        <div>__________________________________________________________________________________________</div>
                      </div>
                    </div>
                    """)
    close_lists()
    return "\n".join(html_out)

# ==============================================================================
# 5B. CENTRAL BOOK REGISTRY, PREVIEW MODE, FEEDBACK & READER CHALLENGES HELPERS
# ==============================================================================
FL_BOOK_REGISTRY = [
    {
        "num": 1,
        "key": "god",
        "status": "published",
        "fl_short_slug": "god",
        "json_path": GOD_JSON_OUT_PATH,
        "canonical_slug": GOD_CANONICAL_SLUG,
        "canonical_url": GOD_CANONICAL_URL,
        "canonical_path": GOD_CANONICAL_PATH,
        "css_asset": "/foundations/fl-god.css",
        "sibling_full": "1: What About God? ↗",
        "sibling_short": "1: God ↗",
        "hub_full": "📖 1: What About God? ↗",
        "hub_short": "📖 1: God ↗",
        "active_full": "📖 Book 1: What We Know About God",
        "active_short": "📖 #1: God",
        "router_label": "1: What Does the Bible Say About God? (What We Know About God — Foundational Facts, Biblically Backed)",
        "htaccess_comment": "# 2. Case-Insensitive [NC] 301 Redirects for Book 1 (What Does the Bible Say About God?)",
        "htaccess_aliases": "what-does-the-bible-say-about-god|what-we-know-about-god|what-we-know|what_we_know|what_do_we_know|god",
    },
    {
        "num": 2,
        "key": "edu",
        "status": "published",
        "fl_short_slug": "edu",
        "json_path": JSON_OUT_PATH,
        "canonical_slug": EDU_CANONICAL_SLUG,
        "canonical_url": EDU_CANONICAL_URL,
        "canonical_path": EDU_CANONICAL_PATH,
        "css_asset": "/foundations/fl-education.css",
        "sibling_full": "2: Biblical Education ↗",
        "sibling_short": "2: Edu ↗",
        "hub_full": "📖 2: Biblical Education ↗",
        "hub_short": "📖 2: Edu ↗",
        "active_full": "📖 Book 2: What Does the Bible Say About Education?",
        "active_short": "📖 #2: Education",
        "router_label": "2: What Does the Bible Say About Education? (Foundational Truths for Parents &amp; Students)",
        "htaccess_comment": "# 3. Case-Insensitive [NC] 301 Redirects for Book 2 (What Does the Bible Say About Education?)",
        "htaccess_aliases": "what-does-the-bible-say-about-education|biblical-education|education",
    },
    {
        "num": 3,
        "key": "gov",
        "status": "published",
        "fl_short_slug": "gov",
        "json_path": GOV_JSON_OUT_PATH,
        "canonical_slug": GOV_CANONICAL_SLUG,
        "canonical_url": GOV_CANONICAL_URL,
        "canonical_path": GOV_CANONICAL_PATH,
        "css_asset": "/foundations/fl-government.css",
        "sibling_full": "3: Biblical Government ↗",
        "sibling_short": "3: Gov ↗",
        "hub_full": "📖 3: Biblical Government ↗",
        "hub_short": "📖 3: Gov ↗",
        "active_full": "📖 Book 3: What Does the Bible Say About Government?",
        "active_short": "📖 #3: Government",
        "router_label": "3: What Does the Bible Say About Government? (Law, Liberty &amp; God's Word)",
        "htaccess_comment": "# 3B. Case-Insensitive [NC] 301 Redirects for Book 3 (What Does the Bible Say About Government?)",
        "htaccess_aliases": "what-does-the-bible-say-about-government|biblical-government|government|gov",
    },
    {
        "num": 4,
        "key": "love",
        "status": "published",
        "fl_short_slug": "love",
        "json_path": LOVE_JSON_OUT_PATH,
        "canonical_slug": LOVE_CANONICAL_SLUG,
        "canonical_url": LOVE_CANONICAL_URL,
        "canonical_path": LOVE_CANONICAL_PATH,
        "css_asset": "/foundations/fl-love.css",
        "sibling_full": "4: Biblical Love ↗",
        "sibling_short": "4: Love ↗",
        "hub_full": "📖 4: Biblical Love ↗",
        "hub_short": "📖 4: Love ↗",
        "active_full": "📖 Book 4: What Does the Bible Say About Love?",
        "active_short": "📖 #4: Love",
        "router_label": "4: What Does the Bible Say About Love? (Foundational Truths on True Devotion, Relationships &amp; Testing Counterfeits)",
        "htaccess_comment": "# 3C. Case-Insensitive [NC] 301 Redirects for Book 4 (What Does the Bible Say About Love?)",
        "htaccess_aliases": "what-does-the-bible-say-about-love|biblical-love|love",
    },
    {
        "num": 5,
        "key": "church",
        "status": "published",
        "fl_short_slug": "church",
        "json_path": CHURCH_JSON_OUT_PATH,
        "canonical_slug": CHURCH_CANONICAL_SLUG,
        "canonical_url": CHURCH_CANONICAL_URL,
        "canonical_path": CHURCH_CANONICAL_PATH,
        "css_asset": "/foundations/fl-church.css",
        "sibling_full": "5: The Church ↗",
        "sibling_short": "5: Church ↗",
        "hub_full": "📖 5: The Church ↗",
        "hub_short": "📖 5: Church ↗",
        "active_full": "📖 Book 5: What Does the Bible Say About the Church?",
        "active_short": "📖 #5: Church",
        "router_label": "5: What Does the Bible Say About the Church? (Foundational Facts, Biblically Backed)",
        "htaccess_comment": "# 3D. Case-Insensitive [NC] 301 Redirects for Book 5 (What Does the Bible Say About the Church?)",
        "htaccess_aliases": "what-does-the-bible-say-about-the-church|biblical-church|the-church|church",
    },
    {
        "num": 6,
        "key": "time",
        "status": "published",
        "fl_short_slug": "time",
        "json_path": TIME_JSON_OUT_PATH,
        "canonical_slug": TIME_CANONICAL_SLUG,
        "canonical_url": TIME_CANONICAL_URL,
        "canonical_path": TIME_CANONICAL_PATH,
        "css_asset": "/foundations/fl-time.css",
        "sibling_full": "6: Biblical Time ↗",
        "sibling_short": "6: Time ↗",
        "hub_full": "📖 6: Biblical Time ↗",
        "hub_short": "📖 6: Time ↗",
        "active_full": "📖 Book 6: What Does the Bible Say About Time?",
        "active_short": "📖 #6: Time",
        "router_label": "6: What Does the Bible Say About Time? (Work, Play &amp; Eternity)",
        "htaccess_comment": "# 3E. Case-Insensitive [NC] 301 Redirects for Book 6 (What Does the Bible Say About Time?)",
        "htaccess_aliases": "what-does-the-bible-say-about-time|biblical-time|time",
    },
    {
        "num": 7,
        "key": "words",
        "status": "published",
        "fl_short_slug": "words",
        "json_path": WORDS_JSON_OUT_PATH,
        "canonical_slug": WORDS_CANONICAL_SLUG,
        "canonical_url": WORDS_CANONICAL_URL,
        "canonical_path": WORDS_CANONICAL_PATH,
        "css_asset": "/foundations/fl-words.css",
        "sibling_full": "7: Words & Media ↗",
        "sibling_short": "7: Words ↗",
        "hub_full": "📖 7: Words & Media ↗",
        "hub_short": "📖 7: Words ↗",
        "active_full": "📖 Book 7: What Does the Bible Say About Words, Truth & Media?",
        "active_short": "📖 #7: Words",
        "router_label": "7: What Does the Bible Say About Words, Truth &amp; Media? (The Tongue, Discernment &amp; the Digital Age)",
        "htaccess_comment": "# 3F. Case-Insensitive [NC] 301 Redirects for Book 7 (What Does the Bible Say About Words, Truth & Media?)",
        "htaccess_aliases": "what-does-the-bible-say-about-words-truth-and-media|what-does-the-bible-say-about-words|biblical-words|words-truth-media|words",
    },
]


def normalize_book_status(raw_status) -> str:
    if isinstance(raw_status, str) and raw_status.strip().lower() == "preview":
        return "preview"
    return "published"


def resolve_book_entry(identifier: str) -> dict:
    """Resolves a book key or alias (e.g. 'bk-7', '7', 'words', 'edu', 'education') to its FL_BOOK_REGISTRY entry."""
    norm = identifier.strip().lower()
    aliases = {
        "education": "edu",
        "government": "gov",
        "the-church": "church",
        "words-truth-media": "words",
    }
    norm = aliases.get(norm, norm)
    m_bk = re.fullmatch(r"(?:bk-?)?(\d+)", norm)
    if m_bk:
        target_num = int(m_bk.group(1))
        for bk in FL_BOOK_REGISTRY:
            if bk["num"] == target_num:
                return bk
    for bk in FL_BOOK_REGISTRY:
        if bk["key"] == norm or bk.get("fl_short_slug") == norm:
            return bk
    valid = ", ".join(f"bk-{bk['num']}/{bk['key']}" for bk in FL_BOOK_REGISTRY)
    raise ValueError(f"Unknown book identifier {identifier!r}. Valid options: {valid}")


def update_registry_status_in_source(
    script_path: Path, book_key: str, new_status: str, dry_run: bool = False
) -> bool:
    """Atomically updates the single `"status"` field for `book_key` inside `FL_BOOK_REGISTRY` in `build_fl.py`."""
    import ast

    norm_status = normalize_book_status(new_status)
    src = script_path.read_text(encoding="utf-8")

    reg_start = src.find("FL_BOOK_REGISTRY = [")
    reg_end = src.find("\n]\n", reg_start)
    if reg_start == -1 or reg_end == -1:
        raise RuntimeError("Could not locate FL_BOOK_REGISTRY block in build_fl.py")
    reg_end += len("\n]\n")

    reg_block = src[reg_start:reg_end]
    pattern = re.compile(
        rf'("key":\s*"{re.escape(book_key)}",\s*\n\s*"status":\s*")((?:preview|published))(")'
    )
    m = pattern.search(reg_block)
    if not m:
        raise RuntimeError(f"Could not locate status field for key {book_key!r} inside FL_BOOK_REGISTRY")

    old_status = m.group(2)
    new_reg_block = pattern.sub(rf"\g<1>{norm_status}\g<3>", reg_block, count=1)
    new_src = src[:reg_start] + new_reg_block + src[reg_end:]

    # Validate Python syntax before writing back to build_fl.py
    ast.parse(new_src)

    # Always update in-memory registry so the immediate rebuild uses the new status
    for bk in FL_BOOK_REGISTRY:
        if bk["key"] == book_key:
            bk["status"] = norm_status

    if old_status == norm_status:
        print(f" [UNCHANGED] FL_BOOK_REGISTRY[{book_key!r}].status is already {norm_status!r}")
        return False
    if dry_run:
        print(f" [DRY-RUN: WOULD UPDATE] FL_BOOK_REGISTRY[{book_key!r}].status: {old_status!r} -> {norm_status!r}")
        return True
    script_path.write_text(new_src, encoding="utf-8")
    print(f" [UPDATED]   FL_BOOK_REGISTRY[{book_key!r}].status: {old_status!r} -> {norm_status!r} ({script_path})")
    return True


def get_registry_status_for_json_path(json_path: Path, fallback: str = "published") -> str:
    """Returns the authoritative status from FL_BOOK_REGISTRY for a given book JSON path."""
    resolved = json_path.resolve()
    for bk in FL_BOOK_REGISTRY:
        if bk["json_path"].resolve() == resolved:
            return normalize_book_status(bk.get("status", fallback))
    return normalize_book_status(fallback)


def preserve_book_json_fields(
    json_path: Path, doc_data: dict, status_override: str | None = None
) -> dict:
    """Inherits `status` directly from FL_BOOK_REGISTRY (single source of truth) and preserves `reader_challenges` across builds."""
    status_val = (
        normalize_book_status(status_override)
        if status_override is not None
        else get_registry_status_for_json_path(json_path, doc_data.get("status", "published"))
    )
    challenges_val = doc_data.get("reader_challenges")
    if not isinstance(challenges_val, list):
        challenges_val = []

    if json_path.exists():
        try:
            existing = json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(existing.get("reader_challenges"), list):
                challenges_val = existing["reader_challenges"]
        except Exception:
            pass

    ordered = {
        "schema_version": doc_data.get("schema_version", "1.2.0"),
        "status": status_val,
    }
    for k, v in doc_data.items():
        if k in ("schema_version", "status", "reader_challenges", "generated_at"):
            continue
        ordered[k] = v
    ordered["reader_challenges"] = challenges_val
    ordered["generated_at"] = doc_data.get(
        "generated_at",
        datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    )
    return ordered


def load_book_statuses(overrides: dict | None = None) -> dict:
    """Returns authoritative `status` for every book directly from FL_BOOK_REGISTRY."""
    statuses = {
        bk["key"]: normalize_book_status(bk.get("status", "published"))
        for bk in FL_BOOK_REGISTRY
    }
    if overrides:
        for k, v in overrides.items():
            statuses[k] = normalize_book_status(v)
    return statuses


def render_book_topbar_row2(active_key: str, statuses: dict | None = None) -> str:
    """Renders `.fl-topbar-row2` inner links, hiding sibling books whose status is 'preview'."""
    st_map = statuses or load_book_statuses()
    items = [
        '      <button type="button" class="fl-btn fl-toc-toggle" data-fl-action="toggle-toc" aria-expanded="true" title="Toggle Table of Contents"><span class="fl-lbl-full">☰ Contents</span><span class="fl-lbl-short">☰ TOC</span></button>'
    ]
    for bk in FL_BOOK_REGISTRY:
        bkey = bk["key"]
        if bkey == active_key:
            items.append('      <span class="fl-topbar-sep">|</span>')
            items.append(
                f'      <a href="#" class="fl-active-book" aria-current="page"><span class="fl-lbl-full">{bk["active_full"]}</span><span class="fl-lbl-short">{bk["active_short"]}</span></a>'
            )
        elif st_map.get(bkey, "published") != "preview":
            items.append('      <span class="fl-topbar-sep">|</span>')
            items.append(
                f'      <a href="/foundations/{bk["canonical_slug"]}" class="fl-nav-link"><span class="fl-lbl-full">{bk["sibling_full"]}</span><span class="fl-lbl-short">{bk["sibling_short"]}</span></a>'
            )
    return "\n".join(items)


def render_preview_robots_meta(doc_data: dict) -> str:
    if normalize_book_status(doc_data.get("status")) == "preview":
        return '\n  <meta name="robots" content="noindex, nofollow" />'
    return ""


def render_book_seo_head_tags(
    doc_data: dict,
    canonical_url: str,
    og_title: str,
    og_desc: str,
    og_type: str = "book",
    extra_tags: list[str] | None = None,
) -> str:
    """In 'preview' mode injects noindex/nofollow and omits canonical/crawler tags; in 'published' restores full SEO tags."""
    if normalize_book_status(doc_data.get("status")) == "preview":
        return '  <meta name="robots" content="noindex, nofollow" />'
    lines = [
        f'  <link rel="canonical" href="{canonical_url}" />',
        f'  <meta property="og:title" content="{og_title}" />',
        f'  <meta property="og:description" content="{og_desc}" />',
        f'  <meta property="og:url" content="{canonical_url}" />',
        f'  <meta property="og:type" content="{og_type}" />',
    ]
    if extra_tags:
        lines.extend(extra_tags)
    return "\n".join(lines)


def render_book_jsonld_tag(doc_data: dict, schema_ld: dict) -> str:
    """Emits structured JSON-LD crawler data only when the book is 'published'."""
    if normalize_book_status(doc_data.get("status")) == "preview":
        return ""
    return f'\n  <script type="application/ld+json">\n{json.dumps(schema_ld, indent=2)}\n  </script>'


def render_preview_banner_html(doc_data: dict) -> str:
    if normalize_book_status(doc_data.get("status")) == "preview":
        return (
            '      <div class="fl-preview-banner no-print" role="status" aria-label="Author Review Preview Notice">\n'
            '        <strong>📋 Author Review Preview:</strong> This Foundations Library guide is currently in live preview mode—unlisted from the public bookshelf and search engines while Scripture cross-references and study exercises are finalized.\n'
            '      </div>\n'
        )
    return ""


def render_unit_feedback_html(
    book_num: int,
    unit_title: str,
    canonical_url: str,
    unit_id: str,
    unit_kind: str = "chapter",
) -> str:
    clean_title = re.sub(r"\s+", " ", re.sub(r"\*+", "", unit_title)).strip()
    section_url = f"{canonical_url}#{unit_id}"
    subject = f"[FL Feedback] Book {book_num} — {clean_title}"
    body = (
        f"Section URL: {section_url}\n"
        f"Book {book_num} — {clean_title}\n\n"
        f"Question, Scripture check, or pushback:\n"
    )
    mailto_href = (
        f"mailto:{FEEDBACK_EMAIL}"
        f"?subject={url_quote(subject, safe='')}"
        f"&body={url_quote(body, safe='')}"
    )
    return (
        f'<footer class="fl-chapter-feedback no-print" aria-label="{html.escape(clean_title, quote=True)} Feedback">'
        f'<span class="fl-feedback-prompt">Berean check — spot a Scripture question or pushback in this {html.escape(unit_kind)}?</span>'
        f'<a href="{html.escape(mailto_href, quote=True)}" class="fl-btn fl-btn-light fl-feedback-btn">✉️ Questions or Pushback?</a>'
        f"</footer>"
    )


def render_reader_challenges_html(doc_data: dict, book_key: str) -> tuple:
    """Renders static, offline-ready, print-friendly Reader Challenges & Q&A appendix when non-empty."""
    challenges = doc_data.get("reader_challenges")
    if not isinstance(challenges, list) or not challenges:
        return "", ""

    cards = []
    for idx, ch_item in enumerate(challenges, 1):
        if not isinstance(ch_item, dict):
            continue
        raw_id = str(ch_item.get("id") or f"rc-{idx}").strip()
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "-", raw_id).strip("-") or f"rc-{idx}"
        ch_ref = str(ch_item.get("chapter_ref") or "").strip()
        question_raw = str(ch_item.get("question") or "").strip()
        response_raw = str(ch_item.get("response") or "").strip()
        if not question_raw and not response_raw:
            continue

        ref_badge_html = ""
        if ch_ref:
            anchor = ""
            m_slug = re.match(r"^#?(ch-\d+|day-\d+)$", ch_ref, re.IGNORECASE)
            m_word = re.search(r"\b(Chapter|Day)\s+(\d+)\b", ch_ref, re.IGNORECASE)
            if m_slug:
                anchor = "#" + m_slug.group(1).lower()
            elif m_word:
                prefix = "ch" if m_word.group(1).lower() == "chapter" else "day"
                anchor = f"#{prefix}-{m_word.group(2)}"
            if anchor:
                ref_badge_html = f'<div class="fl-challenge-meta"><a href="{anchor}">{html.escape(ch_ref)}</a></div>'
            else:
                ref_badge_html = f'<div class="fl-challenge-meta">{html.escape(ch_ref)}</div>'

        verses_raw = ch_item.get("verses") or []
        if isinstance(verses_raw, list):
            verses_joined = "; ".join(str(v).strip() for v in verses_raw if str(v).strip())
        else:
            verses_joined = str(verses_raw).strip()
        verses_html = ""
        if verses_joined:
            linked_verses = linkify_scripture_references(html.escape(verses_joined, quote=False))
            verses_html = f'<p class="fl-challenge-verses"><strong>Scripture Anchors:</strong> {linked_verses}</p>'

        resp_paras = [p.strip() for p in re.split(r"\n\s*\n", response_raw) if p.strip()]
        if len(resp_paras) <= 1:
            resp_html = f'  <p class="fl-challenge-a" data-pid="{book_key}-rc{idx}">{format_inline_md(response_raw)}</p>'
        else:
            resp_html = "\n".join(
                f'  <p class="fl-challenge-a" data-pid="{book_key}-rc{idx}-p{p_idx}">{format_inline_md(p_txt)}</p>'
                for p_idx, p_txt in enumerate(resp_paras, 1)
            )

        cards.append(
            f'<article id="{safe_id}" class="fl-challenge-item">\n'
            f"  {ref_badge_html}\n"
            f'  <h3 class="fl-challenge-q">{format_inline_md(question_raw)}</h3>\n'
            f"{resp_html}\n"
            f"  {verses_html}\n"
            f"</article>"
        )

    if not cards:
        return "", ""

    toc_li = '<li><a href="#reader-challenges">Reader Challenges &amp; Q&amp;A</a></li>'
    section_html = (
        '\n    <section id="reader-challenges" class="fl-challenges-appendix fl-page-break-before">\n'
        "      <h2>Reader Challenges &amp; Q&amp;A</h2>\n"
        '      <p class="fl-challenges-lead">Candid reader questions and pushback tested directly against the plain text of Scripture (Acts 17:11).</p>\n'
        f'      {chr(10).join(cards)}\n'
        "    </section>\n"
    )
    return toc_li, section_html

# ==============================================================================
# 6. HTML COMPILER (BOOK 2: WHAT DOES THE BIBLE SAY ABOUT EDUCATION?)
# ==============================================================================
def build_education_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{html.escape(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="edu-intro")}
    </section>
    """
    body_sections.append(intro_html)

    for part in doc_data["parts"]:
        pid = part["id"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        baton_html = ""
        if part.get("baton_callout"):
            bc = part["baton_callout"]
            baton_html = f"""
            <aside class="fl-baton-callout" id="baton-pass-diabetes-principle" data-pid="edu-part{part['part_number']}-callout">
              <h3>{format_inline_md(bc['title'])}</h3>
              {render_blocks_html(bc['blocks'])}
            </aside>
            """

        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(part['direction'])} Mandate</span>
            <h1>{html.escape(part['title'])}</h1>
            <h2 class="fl-part-subtitle">{html.escape(part['subtitle'])}</h2>
            {f'<p class="fl-part-tagline">{html.escape(part["tagline"])}</p>' if part.get("tagline") else ''}
          </div>
          {baton_html}
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
              extra_print_card = ""
              if sec["id"] == "ch-8-sec-5":
                extra_print_card = """
                    <div class="fl-ch8-print-card print-only">
                      <img src="https://quickchart.io/qr?format=svg&margin=1&size=140&text=https%3A%2F%2Fmt-sin.ai%2Ffoundations%2Feducation.html%23ch-8-sec-5" alt="Chapter 8 Resource Directory QR" />
                      <div>
                        <strong>Scan to Open the Live Clickable Ministry &amp; Scientist Directory on Your Phone</strong><br/>
                        To keep this printed page uncluttered by 45+ raw web URLs and social handles, scan this QR code with your phone camera (or visit <strong>mt-sin.ai/foundations/education.html#ch-8-sec-5</strong>) for direct one-tap links to Answers in Genesis, PhD Scientist profiles, Turning Point USA, Living Waters, Grace to You, Hillsdale College, HSLDA, Master Books, and Apologia.
                      </div>
                    </div>
                    """
              sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"edu-c{cnum}-s{s_idx}")}
                  {extra_print_card}
                </div>
                """)

            lab_html = ""
            if ch.get("lab"):
                lab = ch["lab"]
                lid = lab["id"]
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{lid}">↳ Lab #{lab["lab_number"]} ({html.escape(lab["direction"])})</a></li>')
                lab_html = f"""
                <section id="{lid}" class="fl-lab-card fl-page-break-before" data-lab-num="{lab['lab_number']}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(lab['direction'])} Lab #{lab['lab_number']}</span>
                    <h3>{format_inline_md(lab['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(lab['blocks'], pid_prefix=f"edu-lab{lab['lab_number']}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{lid}">🖨️ Print / Save Completed Lab #{lab['lab_number']}</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/edu#{lid}" data-share-title="Lab #{lab['lab_number']}: {html.escape(lab['title'])} | What Does the Bible Say About Education?" data-share-desc="Interactive &amp; printable Sola Scriptura family/student lab worksheet from Foundations Library — 100% free to use, print, and share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Lab #{lab['lab_number']}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{lid}">Clear Lab #{lab['lab_number']} Inputs</button>
                  </div>
                </section>
                """

            feedback_html = render_unit_feedback_html(2, ch["title"], EDU_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              <div class="fl-chapter-intro">
                {render_blocks_html(ch['blocks'], pid_prefix=f"edu-c{cnum}")}
              </div>
              {"".join(sec_html_list)}
              {lab_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "edu")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{EDU_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About Education?: Foundational Truths, Biblically Backed",
                "headline": "What Does the Bible Say About Education?",
                "alternativeHeadline": "Foundational Truths, Biblically Backed",
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Person", "name": "Ken Ham"},
                    {"@type": "Person", "name": "Patricia Engler"},
                    {"@type": "Organization", "name": "Answers in Genesis"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": EDU_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/education.html",
                "educationalUse": ["Discipleship", "Worldview Training", "Homeschooling", "Student Apologetics"],
                "about": ["Biblical Education", "Sola Scriptura", "Creation Apologetics", "Deuteronomy 6", "Proverbs 19:27–29"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{EDU_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "Does the Bible speak about secular public education even though the words 'public school' are not in an English concordance?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Yes. God's Word addresses actions and mechanisms rather than 21st-century English buzzwords. Proverbs 19:27–29 issues a direct imperative command to cease listening (chadal) to formal instruction (musar) that causes one to stray from the words of knowledge—warning that judgments are prepared for scoffers (letsim)—and Proverbs 1:7 establishes that the fear of Yahweh is the beginning (reshith) of knowledge."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "When do most young people from Christian homes begin doubting the Bible?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "According to the national Already Gone study by Ken Ham and Britt Beemer (Answers in Genesis), over 83% of churchgoing youth who walk away began doubting the Bible in middle school (~40%) and high school (~44%), primarily triggered by evolutionary millions-of-years teaching in secular classrooms."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "How can a Christian student answer secular biology or geology test questions on evolution and millions of years without lying?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "By using the Attribution Frame (Daniel 1:17-20; 1 Peter 3:15-16): preface written test answers with 'According to the textbook's model...' or 'Secular uniformitarian geologists interpret...' This truthfully demonstrates mastery of the assigned course material while keeping a clear conscience before God."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About Education?: Foundational Truths for Parents &amp; Students | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About Education?: Foundational Truths for Parents and Students Survival Guide by Rowley and Patty Shaw (Mt. Sinai LLC), attributing Ken Ham, Patricia Engler, and Answers in Genesis." />
{render_book_seo_head_tags(doc_data, EDU_CANONICAL_URL, "What Does the Bible Say About Education?: Foundational Truths for Parents &amp; Students", "A Sola Scriptura survival guide for parents and students by Rowley and Patty Shaw (Mt. Sinai LLC), attributing Ken Ham, Patricia Engler, and Answers in Genesis.")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-education.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="edu" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book"><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 8 Family &amp; Student Lab Worksheets"><span class="fl-lbl-full">🖨️ Print All 8 Labs</span><span class="fl-lbl-short">🖨️ 8 Labs</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and worksheets"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("edu", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Book Table of Contents">
      <h3>Contents &amp; Labs</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">About &amp; Attribution</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Attributing <strong>Ken Ham</strong>, <strong>Patricia Engler</strong>, and <strong>Answers in Genesis (AiG)</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
            <div class="print-qr-title">Foundations Library</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
            <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
            <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
            <div class="print-qr-title">Book 2 Online</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fedu" alt="Book 2 Online QR"/>
            <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
            <div class="print-qr-url">mt-sin.ai/fl/edu</div>
        </div>
        <div class="print-qr-item">
            <div class="print-qr-title">365 Daily Bible Plan</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
            <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
            <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
            <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
            <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
            <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
    </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""

# ==============================================================================
# 7. MODULAR SINGLE-SOURCE SUPPORT FOOTER & ZERO-DUPLICATION SYNC
# ==============================================================================
SUPPORT_PARTIAL_PATH = BASE_DIR / "partials" / "support-footer.html"
HUB_INDEX_PATH = BASE_DIR / "index.html"

SHARE_BTN_SVG = '<svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>'

def load_support_footer_partial() -> str:
    if SUPPORT_PARTIAL_PATH.exists():
        return SUPPORT_PARTIAL_PATH.read_text(encoding="utf-8").strip()
    raise FileNotFoundError(f"Missing required partial: {SUPPORT_PARTIAL_PATH}")

def sync_support_footer_in_html(html_text: str) -> str:
    """Idempotently ensures exactly ONE #support-fl block exists using pure string slicing (zero regex)."""
    canonical_aside = load_support_footer_partial()
    html_text = html_text.replace("support-coffee", "support-fl")
    html_text = html_text.replace("fl-btn-coffee", "fl-btn-support")
    html_text = html_text.replace("data-coffee-link=", "data-support-link=")

    tag_Token = '<aside id="support-fl"'
    close_Token = "</aside>"

    first_pos = html_text.find(tag_Token)
    if first_pos != -1:
        # Strip ALL existing <aside id="support-fl"...>...</aside> blocks and insert exactly ONE at first_pos
        cleaned_parts = []
        cursor = 0
        inserted = False
        while True:
            pos = html_text.find(tag_Token, cursor)
            if pos == -1:
                cleaned_parts.append(html_text[cursor:])
                break
            # Back up over leading horizontal spaces on the same line so indentation stays identical
            line_start = pos
            while line_start > cursor and html_text[line_start - 1] in (" ", "\t"):
                line_start -= 1
            cleaned_parts.append(html_text[cursor:line_start])
            end_pos = html_text.find(close_Token, pos)
            if end_pos == -1:
                break
            after_close = end_pos + len(close_Token)
            if not inserted:
                cleaned_parts.append(canonical_aside)
                inserted = True
            else:
                # Also strip trailing newline from duplicate blocks
                if after_close < len(html_text) and html_text[after_close:after_close+2] == "\r\n":
                    after_close += 2
                elif after_close < len(html_text) and html_text[after_close] == "\n":
                    after_close += 1
            cursor = after_close
        return "".join(cleaned_parts)
    else:
        if "</main>" in html_text:
            return html_text.replace("</main>", canonical_aside + "\n  </main>", 1)
        elif '<aside id="bible-drawer"' in html_text:
            return html_text.replace('<aside id="bible-drawer"', canonical_aside + '\n\n<aside id="bible-drawer"', 1)
        return html_text

OT_BOOK_CODES = {
    "GEN", "EXO", "LEV", "NUM", "DEU", "JOS", "JDG", "RUT", "1SA", "2SA",
    "1KI", "2KI", "1CH", "2CH", "EZR", "NEH", "EST", "JOB", "PSA", "PRO",
    "ECC", "SNG", "ISA", "JER", "LAM", "EZK", "DAN", "HOS", "JOL", "AMO",
    "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL"
}

def _make_point_short_label(pt_num: int, text: str) -> str:
    clean = re.sub(r"\*+", "", text).strip()
    first_clause = re.split(r"[.;:—–]", clean)[0].strip()
    words = first_clause.split()
    if len(words) > 7:
        first_clause = " ".join(words[:7]) + "…"
    return f"{pt_num}: {first_clause}"

def _render_god_refs_html(refs_md: str) -> tuple:
    """Converts markdown [Label](url) refs into HTML .refs links and extracts (ot_refs, nt_refs)."""
    s = refs_md.strip()
    if s.startswith("(") and s.endswith(")"):
        s = s[1:-1].strip()
    s = s.replace("http://localhost:8080/365DBR/", "/365DBR/")
    s = re.sub(r";\s*\|\s*", "; ", s)

    ot_refs = []
    nt_refs = []
    for m in re.finditer(r"\[([^\]]+)\]\(([^\)]+)\)", s):
        lbl, url = m.group(1).strip(), m.group(2).strip()
        m_bk = re.search(r"book=([A-Z0-9]+)", url)
        bk_code = m_bk.group(1) if m_bk else ""
        entry = {"label": lbl, "url": url, "book": bk_code}
        if bk_code in OT_BOOK_CODES:
            ot_refs.append(entry)
        else:
            nt_refs.append(entry)

    html_links = re.sub(
        r"\[([^\]]+)\]\(([^\)]+)\)",
        lambda m: f'<a href="{m.group(2).strip()}">{html.escape(m.group(1).strip())}</a>',
        s
    )
    return f"({html_links})", ot_refs, nt_refs

def parse_god_manuscript_to_json(raw_md: str) -> dict:
    lines = [line.strip() for line in raw_md.replace("\r\n", "\n").split("\n")]
    doc_data = {
        "schema_version": "1.2.0",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_god_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": GOD_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/god",
            "sibling_education_url": EDU_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-god",
            "slug": "what-does-the-bible-say-about-god",
            "short_slug": "god",
            "title": "What We Know About God",
            "full_title": "What Does the Bible Say About God?",
            "subtitle": "Foundational Facts, Biblically Backed",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "total_days": 8,
            "total_points": 40
        },
        "parts": [],
        "days": [],
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
    }

    current_part = None
    current_day = None
    current_review = None
    pt_counter = 0
    input_counter = 0
    pending_pt_lines = []

    def ensure_part(title_str: str):
        nonlocal current_part
        p_num = len(doc_data["parts"]) + 1
        current_part = {
            "part_number": p_num,
            "id": f"part-{p_num}",
            "title": title_str,
            "day_ids": []
        }
        doc_data["parts"].append(current_part)

    for line in lines:
        if not line:
            continue
        if line.startswith("# ") and "What We Know" in line:
            continue
        if line.startswith("## ") and "Foundational Facts" in line:
            continue

        # Check for Day heading: ### Day N: ...
        m_day = re.match(r"^#{2,3}\s+Day\s+(\d+)\s*:\s*(.+)$", line, re.IGNORECASE)
        if m_day:
            day_num = int(m_day.group(1))
            day_title = f"Day {day_num}: {m_day.group(2).strip()}"
            if current_part is None:
                ensure_part("About God")
                assert current_part is not None
            current_day = {
                "day_number": day_num,
                "id": f"day-{day_num}",
                "part_id": current_part["id"],
                "part_title": current_part["title"],
                "title": day_title,
                "subtitle": "",
                "points": [],
                "review": None
            }
            current_part["day_ids"].append(current_day["id"])
            doc_data["days"].append(current_day)
            current_review = None
            continue

        # Check for Review heading: #### Day N Personal & Family Bible Study Review...
        m_rev = re.match(r"^#{3,4}\s+(.+Review.*)$", line, re.IGNORECASE)
        if m_rev and current_day is not None:
            d_num = current_day["day_number"]
            current_review = {
                "review_number": d_num,
                "id": f"review-{d_num}",
                "title": m_rev.group(1).strip(),
                "blocks": []
            }
            current_day["review"] = current_review
            continue

        # Check for Part heading (## About Us, ### About God, ### About the Bible..., ## About Redemption...)
        if re.match(r"^#{2,3}\s+About\s+", line, re.IGNORECASE):
            part_title = re.sub(r"^#+\s*", "", line).strip()
            ensure_part(part_title)
            current_review = None
            continue

        # Inside a Review block
        if current_review is not None:
            if line == "_____":
                assert current_day is not None
                input_counter += 1
                d_num = current_day["day_number"]
                q_idx = sum(1 for b in current_review["blocks"] if b["type"] == "review_input") + 1
                fid = f"fl_god_day{d_num}_q{q_idx}"
                prev_label = "Reflection Response:"
                if current_review["blocks"] and current_review["blocks"][-1]["type"] == "paragraph":
                    prev_label = current_review["blocks"].pop()["text"]
                current_review["blocks"].append({
                    "type": "review_input",
                    "input_id": fid,
                    "label": prev_label
                })
            else:
                current_review["blocks"].append({
                    "type": "paragraph",
                    "text": line
                })
            continue

        # Day subtitle line right after Day heading
        if current_day is not None and not current_day["points"] and not pending_pt_lines and line.startswith("**") and line.endswith("**"):
            current_day["subtitle"] = line.strip("*").strip()
            continue

        # Doctrinal Point & Scripture line
        if line.startswith("--"):
            pt_counter += 1
            if current_day is None:
                day_num = ((pt_counter - 1) // 5) + 1
                if current_part is None:
                    ensure_part("About God")
                assert current_part is not None
                current_day = {
                    "day_number": day_num,
                    "id": f"day-{day_num}",
                    "part_id": current_part["id"],
                    "part_title": current_part["title"],
                    "title": f"Day {day_num}",
                    "subtitle": "",
                    "points": [],
                    "review": None
                }
                current_part["day_ids"].append(current_day["id"])
                doc_data["days"].append(current_day)

            pt_text = " ".join(pending_pt_lines).strip()
            pending_pt_lines = []
            refs_raw = re.sub(r"^--\s*", "", line).strip()
            refs_html, ot_refs, nt_refs = _render_god_refs_html(refs_raw)
            current_day["points"].append({
                "point_number": pt_counter,
                "id": f"pt-{pt_counter}",
                "short_label": _make_point_short_label(pt_counter, pt_text),
                "text": pt_text,
                "refs_md": refs_raw,
                "refs_html": refs_html,
                "ot_refs": ot_refs,
                "nt_refs": nt_refs,
                "has_dual_witness": bool(ot_refs and nt_refs)
            })
        elif line.startswith("-"):
            pending_pt_lines = [re.sub(r"^-\s*", "", line).strip()]
        elif pending_pt_lines:
            pending_pt_lines.append(line)

    return doc_data

def build_god_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_parts = []
    rendered_parts = set()
    total_days = len(doc_data["days"])

    for day in doc_data["days"]:
        d_num = day["day_number"]
        d_id = day["id"]
        p_id = day["part_id"]
        p_title = day["part_title"]

        if p_id not in rendered_parts:
            rendered_parts.add(p_id)
            toc_items.append(f'<li class="fl-toc-part"><a href="#{p_id}">{html.escape(p_title)}</a></li>')
            body_parts.append(f'  <h2 id="{p_id}">{html.escape(p_title)}</h2>')

        toc_items.append(f'<li class="fl-toc-day" data-toc-unit="{d_id}"><a href="#{d_id}">{html.escape(day["title"])}</a></li>')

        pts_html = []
        for pt in day["points"]:
            pt_id = pt["id"]
            pt_num = pt["point_number"]
            toc_items.append(
                f'<li class="fl-toc-pt"><a href="#{pt_id}">{html.escape(pt["short_label"])}</a></li>'
            )
            pts_html.append(
                f'    <div id="{pt_id}" class="point" data-pid="god-d{d_num}-pt{pt_num}">'
                f'<span class="pt-num">{pt_num}.</span> { html.escape(pt["text"], quote=False) } '
                f'<span class="refs">{pt["refs_html"]}</span></div>'
            )

        rev_html = ""
        if day.get("review"):
            rev = day["review"]
            r_id = rev["id"]
            toc_items.append(
                f'<li class="fl-toc-lab"><a href="#{r_id}">↳ Day {d_num} Personal &amp; Family Review</a></li>'
            )
            rev_blocks_html = []
            r_p_idx = 0
            for b in rev["blocks"]:
                if b["type"] == "paragraph":
                    r_p_idx += 1
                    rev_blocks_html.append(f'<p data-pid="god-r{d_num}-p{r_p_idx}">{format_inline_md(b["text"])}</p>')
                elif b["type"] == "review_input":
                    fid = b["input_id"]
                    lbl = format_inline_md(b["label"])
                    rev_blocks_html.append(f"""
                    <div class="fl-lab-response-block">
                      <label for="{fid}" class="fl-response-label">{lbl}</label>
                      <textarea id="{fid}" class="fl-persist-input fl-textarea" data-storage-key="{fid}" rows="3" placeholder="Type your personal or family reflection here (saved automatically in this browser)..."></textarea>
                      <div class="fl-print-blank-line" data-print-for="{fid}">
                        <div>__________________________________________________________________________________________</div>
                        <div>__________________________________________________________________________________________</div>
                      </div>
                    </div>""")

            rev_html = f"""
    <section id="{r_id}" class="fl-lab-card" data-lab-num="{d_num}">
      <div class="fl-lab-header">
        <span class="fl-lab-badge">Day {d_num} Personal &amp; Family Review (Points {(d_num-1)*5+1}–{d_num*5})</span>
        <h4>{html.escape(rev["title"])}</h4>
      </div>
      <div class="fl-lab-body">
        {"".join(rev_blocks_html)}
      </div>
      <div class="fl-lab-actions no-print">
        <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{r_id}">🖨️ Print / Save Day {d_num} Review</button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/god#{r_id}" data-share-title="Day {d_num} Review: {html.escape(day['title'])} | What We Know About God" data-share-desc="Interactive &amp; printable Sola Scriptura Daily Personal &amp; Family Bible Study Review from Foundations Library — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Day {d_num} Review</span></button>
        <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{r_id}">Clear Day {d_num} Inputs</button>
      </div>
    </section>"""

        sub_html = f'<p class="fl-day-sub">{html.escape(day["subtitle"])}</p>' if day.get("subtitle") else ""
        feedback_html = render_unit_feedback_html(1, day["title"], GOD_CANONICAL_URL, d_id, "day's study")
        day_section_html = f"""
  <section id="{d_id}" class="fl-day-section" data-fl-unit="{d_id}" data-fl-unit-num="{d_num}" data-fl-unit-title="{html.escape(day['title'], quote=True)}">
    <header class="fl-day-header">
      <h3 class="fl-day-title">{html.escape(day["title"])}</h3>
      {sub_html}
    </header>
{chr(10).join(pts_html)}
{rev_html}
    {feedback_html}
  </section>"""
        body_parts.append(day_section_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "god")
    if rc_toc:
        toc_items.append(rc_toc)
        body_parts.append(rc_html)

    support_html = load_support_footer_partial()

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>What Does the Bible Say About God? — Foundational Facts, Biblically Backed | Foundations Library</title>
  <meta name="description" content="A 40-point, 8-day foundational framework of Biblical truth and observational science, cross-referenced directly to the Legacy Standard Bible (LSB), KJV, and Original Hebrew/Greek.">
{render_book_seo_head_tags(doc_data, GOD_CANONICAL_URL, "What We Know About God — Sola Scriptura Foundations", "40 foundational truths of God, Creation, Mankind, and Salvation anchored directly in Scripture (LSB) with 8 Daily Personal &amp; Family Reviews.", og_type="article", extra_tags=['  <meta name="twitter:card" content="summary" />'])}
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Cinzel+Decorative:wght@700&family=Cinzel:wght@400;600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;1,300;1,400&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14">
  <link rel="stylesheet" href="/foundations/fl-god.css">
</head>
<body data-fl-book="god" data-fl-unit-label="Day" data-fl-units="{total_days}">
  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 8 Daily Personal &amp; Family Review Worksheets"><span class="fl-lbl-full">🖨️ Print All 8 Reviews</span><span class="fl-lbl-short">🖨️ 8 Reviews</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and reviews"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("god", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Book 1 Table of Contents">
      <h3>8-Day Study &amp; 40 Truths</h3>
      <ul class="fl-toc-list">
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
      <div class="container">
{render_preview_banner_html(doc_data)}        <div class="page-hero">
          <h1>What We Know About God</h1>
          <p class="subtitle">Foundational Facts, Biblically Backed</p>
        </div>

{chr(10).join(body_parts)}

        {support_html}
      </div>

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">Free Sola Scriptura books &amp; family equipping guides</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 1 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fgod" alt="Book Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/god</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""

def sync_book1_god_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/god_manuscript.md -> data/god.json and what-does-the-bible-say-about-god.html."""
    if not GOD_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 1 source manuscript not found at: {GOD_RAW_MD_PATH}")
    raw_md = GOD_RAW_MD_PATH.read_text(encoding="utf-8")
    god_data = preserve_book_json_fields(GOD_JSON_OUT_PATH, parse_god_manuscript_to_json(raw_md))
    write_json_if_changed(GOD_JSON_OUT_PATH, god_data, dry_run=dry_run)

    html_out = build_god_html(god_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(GOD_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 7B. BOOK 3 COMPILER (WHAT DOES THE BIBLE SAY ABOUT GOVERNMENT?)
# ==============================================================================
def parse_government_manuscript_to_json(raw_md: str) -> dict:
    cleaned = raw_md.lstrip("\ufeff").replace("\r\n", "\n").replace("\u00a0", " ")
    lines = cleaned.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_gov_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": GOV_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/gov",
            "sibling_god_url": GOD_CANONICAL_URL,
            "sibling_education_url": EDU_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-government",
            "slug": "what-does-the-bible-say-about-government",
            "short_slug": "gov",
            "title": "What Does the Bible Say About Government?",
            "subtitle": "Law, Liberty & God's Word",
            "series_label": "Foundations Library — Book 3 — Law, Liberty &amp; God's Word",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Nick Freitas",
                "Ken Ham",
                "Patricia Engler",
                "Dr. Nathaniel Jeanson",
                "Answers in Genesis (AiG)",
                "Hillsdale College",
                "Gemini"
            ],
            "anchor_scriptures": [
                "Genesis 9:5–6",
                "Romans 13:1–4",
                "Acts 5:29",
                "Isaiah 33:22",
                "Psalm 146:3"
            ]
        },
        "intro": {
            "title": "Introduction: Why Christians Must Study Government from Scripture Alone",
            "blocks": [],
            "sections": []
        },
        "parts": [],
        "attribution_notes": {
            "title": "Scripture & Attribution Notes",
            "blocks": []
        },
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
    }

    mode = "frontmatter"
    current_part = None
    current_chapter = None
    current_section = None
    current_lab = None
    last_Header_obj = None

    def add_gov_block(target_list: list, raw_line: str, in_lab: bool = False):
        s = raw_line.strip()
        if not s or s == "---":
            return

        if in_lab:
            # Check for Lab Question / Exercise item with (`fl_gov_...`)
            m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_gov_[a-zA-Z0-9_]+)`\)\s*:\*\*\s*(.+)$", s)
            if not m_q:
                m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_gov_[a-zA-Z0-9_]+)`\)\*\*\s*:?\s*(.+)$", s)
            if m_q:
                q_heading = m_q.group(1).strip().rstrip(":")
                fid = m_q.group(2).strip()
                q_prompt = m_q.group(3).strip()
                target_list.append({
                    "type": "lab_input",
                    "input_id": fid,
                    "label": f"**{q_heading}:** {q_prompt}",
                    "input_kind": "textarea",
                    "prompt_items": []
                })
                return

            # Numbered sub-items inside a lab prompt (e.g. fl_gov_p4_lab items 1..4)
            m_sub_ol = re.match(r"^\d+\.\s+(.+)$", s)
            if m_sub_ol and target_list and target_list[-1].get("type") == "lab_input":
                target_list[-1].setdefault("prompt_items", []).append(m_sub_ol.group(1).strip())
                return

        if s.startswith("#### "):
            target_list.append({"type": "h4", "text": s[5:].strip()})
            return
        if re.match(r"^[\*\-]\s+", s):
            content = re.sub(r"^[\*\-]\s+", "", s).strip()
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", s):
            content = re.sub(r"^\d+\.\s+", "", s).strip()
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": s})

    for raw_line in lines:
        s = raw_line.strip()
        if not s or s == "---":
            continue

        # Book H1 & subtitle in frontmatter
        if s.startswith("# What Does the Bible Say About Government?"):
            last_Header_obj = doc_data["metadata"]
            continue
        if mode == "frontmatter" and s.startswith(">"):
            doc_data["metadata"]["subtitle"] = s.lstrip(">").strip()
            continue
        if mode == "frontmatter" and (s.startswith("**Authors:**") or s.startswith("**Series:**") or s.startswith("**Scripture Standard:**")):
            continue

        # Intro H2
        if s.startswith("## Introduction:"):
            mode = "intro"
            doc_data["intro"]["title"] = s[3:].strip()
            current_section = None
            last_Header_obj = None
            continue

        # Attribution Notes H2 at end of book
        if s.startswith("## Scripture & Attribution Notes"):
            mode = "attribution"
            doc_data["attribution_notes"]["title"] = s[3:].strip()
            current_section = None
            current_lab = None
            last_Header_obj = None
            continue

        # Part H1: # Part I: ...
        m_part = re.match(r"^#\s+(Part\s+(?:I|II|III|IV)\s*:\s*.+)$", s, re.IGNORECASE)
        if m_part:
            mode = "body"
            p_num = len(doc_data["parts"]) + 1
            current_part = {
                "part_number": p_num,
                "id": f"part-{p_num}",
                "title": m_part.group(1).strip(),
                "subtitle": "",
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_lab = None
            last_Header_obj = current_part
            continue

        # Lab H2: ## Chapter N ... Lab (`fl_gov_...`)
        m_lab = re.match(r"^##\s+(.+?Lab)\s*(?:\(`(fl_gov_[a-zA-Z0-9_]+)`\))?\s*$", s)
        if m_lab and current_chapter is not None:
            assert current_part is not None
            mode = "lab"
            lab_title_raw = m_lab.group(1).strip()
            lab_id = m_lab.group(2).strip() if m_lab.group(2) else f"fl_gov_ch{current_chapter['chapter_number']}"
            ch_num = current_chapter["chapter_number"]
            is_master = "Master Study Lab" in lab_title_raw
            badge_str = f"Part {current_part['part_number']} & Chapter {ch_num} Master Lab" if is_master else f"Chapter {ch_num} Study Lab"
            current_lab = {
                "lab_number": ch_num,
                "id": lab_id,
                "badge": badge_str,
                "title": lab_title_raw,
                "blocks": []
            }
            current_chapter["lab"] = current_lab
            current_section = None
            last_Header_obj = current_lab
            continue

        # Chapter H2: ## Chapter N: ...
        m_ch = re.match(r"^##\s+Chapter\s+(\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
        if m_ch:
            assert current_part is not None
            mode = "body"
            ch_num = int(m_ch.group(1))
            ch_title = f"Chapter {ch_num}: {m_ch.group(2).strip()}"
            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": ch_title,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "lab": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_lab = None
            last_Header_obj = current_chapter
            continue

        # Blockquote > Subtitle right after Part or Chapter heading
        if s.startswith(">") and last_Header_obj is not None and "subtitle" in last_Header_obj and not last_Header_obj["subtitle"]:
            last_Header_obj["subtitle"] = s.lstrip(">").strip()
            last_Header_obj = None
            continue

        # H3 Section inside Intro or Chapter
        if s.startswith("### "):
            sec_heading = s[4:].strip()
            if mode == "intro":
                sec_idx = len(doc_data["intro"]["sections"]) + 1
                current_section = {
                    "id": f"intro-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                doc_data["intro"]["sections"].append(current_section)
            elif current_chapter is not None:
                sec_idx = len(current_chapter["sections"]) + 1
                current_section = {
                    "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                current_chapter["sections"].append(current_section)
            last_Header_obj = None
            continue

        # Content lines
        last_Header_obj = None
        if mode == "intro":
            if current_section is not None:
                add_gov_block(current_section["blocks"], raw_line)
            else:
                add_gov_block(doc_data["intro"]["blocks"], raw_line)
        elif mode == "lab" and current_lab is not None:
            add_gov_block(current_lab["blocks"], raw_line, in_lab=True)
        elif mode == "attribution":
            # Replace developer (`#bible-drawer`) note with reader-friendly wording
            clean_attr_line = raw_line.replace("(`#bible-drawer`)", "")
            add_gov_block(doc_data["attribution_notes"]["blocks"], clean_attr_line)
        elif current_section is not None:
            add_gov_block(current_section["blocks"], raw_line)
        elif current_chapter is not None:
            add_gov_block(current_chapter["blocks"], raw_line)

    return doc_data


def build_government_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_sub_html = []
    for isec_idx, isec in enumerate(doc_data["intro"].get("sections", []), 1):
        intro_sub_html.append(f"""
        <div id="{isec['id']}" class="fl-chapter-subsection">
          <h3>{format_inline_md(isec['heading'])}</h3>
          {render_blocks_html(isec['blocks'], pid_prefix=f"gov-intro-s{isec_idx}")}
        </div>
        """)

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{format_inline_md(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="gov-intro")}
      {"".join(intro_sub_html)}
    </section>
    """
    body_sections.append(intro_html)

    part_badges = {
        1: "Part I • Ordained Institution, Law & Order",
        2: "Part II • Stewardship, Submission & Defiance",
        3: "Part III • Our Constitutional Republic",
        4: "Part IV • World Ideologies & The Coming King"
    }

    for part in doc_data["parts"]:
        pid = part["id"]
        pnum = part["part_number"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        p_badge = part_badges.get(pnum, f"Part {pnum}")
        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(p_badge)}</span>
            <h1>{format_inline_md(part['title'])}</h1>
            {f'<h2 class="fl-part-subtitle">{format_inline_md(part["subtitle"])}</h2>' if part.get("subtitle") else ''}
          </div>
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
                sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"gov-c{cnum}-s{s_idx}")}
                </div>
                """)

            lab_html = ""
            if ch.get("lab"):
                lab = ch["lab"]
                lid = lab["id"]
                lnum = lab["lab_number"]
                toc_label = f"↳ Ch {lnum} & Part {pnum} Master Lab" if "Master" in lab["title"] else f"↳ Ch {lnum} Study Lab"
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{lid}">{html.escape(toc_label)}</a></li>')
                lab_html = f"""
                <section id="{lid}" class="fl-lab-card fl-page-break-before" data-lab-num="{lnum}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(lab['badge'])}</span>
                    <h3>{format_inline_md(lab['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(lab['blocks'], pid_prefix=f"gov-lab{lnum}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{lid}">🖨️ Print / Save Ch {lnum} Lab</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/gov#{lid}" data-share-title="{html.escape(lab['title'])} | What Does the Bible Say About Government?" data-share-desc="Interactive &amp; printable Sola Scriptura family study lab worksheet from Foundations Library Book 3 — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Lab #{lnum}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{lid}">Clear Lab #{lnum} Inputs</button>
                  </div>
                </section>
                """

            feedback_html = render_unit_feedback_html(3, ch["title"], GOV_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              <div class="fl-chapter-intro">
                {render_blocks_html(ch['blocks'], pid_prefix=f"gov-c{cnum}")}
              </div>
              {"".join(sec_html_list)}
              {lab_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    if doc_data.get("attribution_notes") and doc_data["attribution_notes"].get("blocks"):
        toc_items.append('<li><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></li>')
        attr_html = f"""
        <section id="scripture-attribution-notes" class="fl-attribution-card">
          <h2>{html.escape(doc_data['attribution_notes']['title'])}</h2>
          {render_blocks_html(doc_data['attribution_notes']['blocks'], pid_prefix="gov-attr")}
        </section>
        """
        body_sections.append(attr_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "gov")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{GOV_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About Government?: Law, Liberty & God's Word",
                "headline": "What Does the Bible Say About Government?",
                "alternativeHeadline": doc_data["metadata"]["subtitle"],
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Person", "name": "Nick Freitas"},
                    {"@type": "Person", "name": "Ken Ham"},
                    {"@type": "Person", "name": "Patricia Engler"},
                    {"@type": "Person", "name": "Dr. Nathaniel Jeanson"},
                    {"@type": "Organization", "name": "Answers in Genesis"},
                    {"@type": "Organization", "name": "Hillsdale College"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": GOV_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/government.html",
                "educationalUse": ["Discipleship", "Civics & Constitutional Study", "Family Bible Study", "Worldview Training"],
                "about": ["Biblical Government", "Three Jurisdictions", "Constitutional Republic", "Romans 13", "Acts 5:29", "Isaiah 33:22"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{GOV_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "Why did God institute human civil government after the Flood of Noah?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Before the Flood, the earth became filled with unrestrained violence (chamas, Genesis 6:11–13). Immediately after the Flood, God instituted the covenantal sword of civil justice in Genesis 9:5–6 to restrain evil and execute murderers because man is made in the very image of God (Imago Dei)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "What are the three divine jurisdictions ordained in Scripture?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Scripture divides human authority under God into three covenantal jurisdictions: the Family (entrusted with the Rod of instruction and welfare, Deuteronomy 6:6–7; 1 Timothy 5:8), the Church (entrusted with the Keys of the Kingdom and the Word of God, Matthew 16:19), and the State (entrusted strictly with the Sword of civil justice against violent crime, fraud, and invasion, Romans 13:1–4)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Where did America's Founders get the blueprint for three separated branches of government?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Recognizing total human depravity (Jeremiah 17:9), the Founders divided power across the Legislative, Executive, and Judicial branches modeled directly on Deuteronomy 1:13–17, Deuteronomy 17:14–20, and Isaiah 33:22 ('For the LORD is our judge, the LORD is our lawgiver, the LORD is our king; He will save us')."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About Government?: Law, Order, Politics &amp; Our Constitutional Republic | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About Government?: Law, Liberty &amp; God's Word — Foundational Facts on Law, Order, Politics, and Our Constitutional Republic by Rowley and Patty Shaw (Mt. Sinai LLC), attributing Nick Freitas, Ken Ham, Patricia Engler, Answers in Genesis, and Hillsdale College." />
{render_book_seo_head_tags(doc_data, GOV_CANONICAL_URL, "What Does the Bible Say About Government?: Law, Order, Politics &amp; Our Constitutional Republic", "A 4-Part, 14-Chapter Sola Scriptura guide on Civil Authority, the Three Jurisdictions, True Law, and America's Constitutional Republic by Rowley and Patty Shaw (Mt. Sinai LLC).")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-government.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="gov" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 14 Personal &amp; Family Study Lab Worksheets"><span class="fl-lbl-full">🖨️ Print All 14 Labs</span><span class="fl-lbl-short">🖨️ 14 Labs</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and worksheets"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("gov", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Book 3 Table of Contents">
      <h3>Contents &amp; 14 Labs</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">Introduction &amp; Stewardship</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Attributing <strong>Nick Freitas</strong>, <strong>Ken Ham</strong>, <strong>Patricia Engler</strong>, <strong>Dr. Nathaniel Jeanson</strong> &amp; <strong>Answers in Genesis (AiG)</strong>, and <strong>Hillsdale College</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 3 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fgov" alt="Book 3 Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/gov</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""

def sync_book3_government_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/government_manuscript.md -> data/government.json and what-does-the-bible-say-about-government.html."""
    if not GOV_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 3 source manuscript not found at: {GOV_RAW_MD_PATH}")
    raw_md = GOV_RAW_MD_PATH.read_text(encoding="utf-8")
    gov_data = preserve_book_json_fields(GOV_JSON_OUT_PATH, parse_government_manuscript_to_json(raw_md))
    write_json_if_changed(GOV_JSON_OUT_PATH, gov_data, dry_run=dry_run)

    html_out = build_government_html(gov_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(GOV_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 7C. BOOK 4 COMPILER (WHAT DOES THE BIBLE SAY ABOUT LOVE?)
# ==============================================================================
def parse_love_manuscript_to_json(raw_md: str) -> dict:
    cleaned = raw_md.lstrip("\ufeff").replace("\r\n", "\n").replace("\u00a0", " ")
    lines = cleaned.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_love_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": LOVE_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/love",
            "sibling_god_url": GOD_CANONICAL_URL,
            "sibling_education_url": EDU_CANONICAL_URL,
            "sibling_government_url": GOV_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-love",
            "slug": "what-does-the-bible-say-about-love",
            "short_slug": "love",
            "title": "What Does the Bible Say About Love?",
            "subtitle": "Foundational Truths, Biblically Backed",
            "series_label": "Foundations Library — Book 4 — Foundational Truths, Biblically Backed",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Dr. Voddie Baucham Jr.",
                "Ken Ham",
                "Patricia Engler",
                "Dr. Nathaniel Jeanson",
                "Answers in Genesis (AiG)",
                "Ray Comfort",
                "Living Waters",
                "Dr. John MacArthur",
                "Rosaria Butterfield",
                "Allie Beth Stuckey",
                "Paul Washer",
                "Nick Freitas",
                "Gemini"
            ],
            "anchor_scriptures": [
                "1 John 4:8–10",
                "John 14:15",
                "1 Corinthians 13:4–7",
                "Ephesians 5:25",
                "Romans 8:38–39"
            ]
        },
        "intro": {
            "title": "Introduction: Reclaiming Love Under the Authority of Scripture",
            "blocks": [],
            "sections": []
        },
        "parts": [],
        "attribution_notes": {
            "title": "Scripture & Attribution Notes",
            "blocks": []
        },
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
    }

    mode = "frontmatter"
    current_part = None
    current_chapter = None
    current_section = None
    current_hc = None
    last_header_obj = None

    def add_love_block(target_list: list, raw_line: str, in_hc: bool = False):
        s = raw_line.strip()
        if not s or s == "---":
            return

        if in_hc:
            m_chk = re.match(r"^[\*\-]\s+\[\s*\]\s*\(`(fl_love_[a-zA-Z0-9_]+)`\)\s*(.+)$", s)
            if m_chk:
                target_list.append({
                    "type": "audit_checkbox",
                    "input_id": m_chk.group(1).strip(),
                    "label": m_chk.group(2).strip()
                })
                return

            m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_love_[a-zA-Z0-9_]+)`\)\s*:\*\*\s*(.+)$", s)
            if not m_q:
                m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_love_[a-zA-Z0-9_]+)`\)\*\*\s*:?\s*(.+)$", s)
            if m_q:
                q_heading = m_q.group(1).strip().rstrip(":")
                fid = m_q.group(2).strip()
                q_prompt = m_q.group(3).strip()
                target_list.append({
                    "type": "lab_input",
                    "input_id": fid,
                    "label": f"**{q_heading}:** {q_prompt}",
                    "input_kind": "textarea",
                    "prompt_items": []
                })
                return

        if s.startswith(">"):
            target_list.append({"type": "callout", "text": s.lstrip(">").strip()})
            return
        if s.startswith("#### "):
            target_list.append({"type": "h4", "text": s[5:].strip()})
            return
        if re.match(r"^[\*\-]\s+", s):
            content = re.sub(r"^[\*\-]\s+", "", s).strip()
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", s):
            content = re.sub(r"^\d+\.\s+", "", s).strip()
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": s})

    for raw_line in lines:
        s = raw_line.strip()
        if not s or s == "---":
            continue

        if s.startswith("# What Does the Bible Say About Love?"):
            last_header_obj = doc_data["metadata"]
            continue
        if mode == "frontmatter" and s.startswith(">"):
            doc_data["metadata"]["subtitle"] = s.lstrip(">").strip()
            continue
        if mode == "frontmatter" and (s.startswith("**Authors:**") or s.startswith("**Series:**") or s.startswith("**Scripture Standard:**")):
            continue

        if s.startswith("## Introduction:"):
            mode = "intro"
            doc_data["intro"]["title"] = s[3:].strip()
            current_section = None
            last_header_obj = None
            continue

        if s.startswith("## Scripture & Attribution Notes"):
            mode = "attribution"
            doc_data["attribution_notes"]["title"] = s[3:].strip()
            current_section = None
            current_hc = None
            last_header_obj = None
            continue

        m_part = re.match(r"^#\s+(Part\s+(?:I|II|III|IV)\s*:\s*.+)$", s, re.IGNORECASE)
        if m_part:
            mode = "body"
            p_num = len(doc_data["parts"]) + 1
            current_part = {
                "part_number": p_num,
                "id": f"part-{p_num}",
                "title": m_part.group(1).strip(),
                "subtitle": "",
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_hc = None
            last_header_obj = current_part
            continue

        m_hc = re.match(r"^##\s+(.+?(?:Heart Check|Love Audit).*?)\s*(?:\(`(fl_love_[a-zA-Z0-9_]+)`\))?\s*$", s)
        if m_hc and current_chapter is not None:
            mode = "hc"
            hc_title_raw = m_hc.group(1).strip()
            ch_num = current_chapter["chapter_number"]
            hc_id = m_hc.group(2).strip() if m_hc.group(2) else f"fl_love_hc{ch_num}"
            is_capstone = "Love Audit" in hc_title_raw or "Capstone" in hc_title_raw
            badge_str = f"Chapter {ch_num} Capstone Heart Check & Love Audit" if is_capstone else f"Chapter {ch_num} Personal & Family Heart Check"
            current_hc = {
                "hc_number": ch_num,
                "id": hc_id,
                "badge": badge_str,
                "title": hc_title_raw,
                "blocks": []
            }
            current_chapter["heart_check"] = current_hc
            current_section = None
            last_header_obj = current_hc
            continue

        m_ch = re.match(r"^##\s+Chapter\s+(\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
        if m_ch:
            assert current_part is not None
            mode = "body"
            ch_num = int(m_ch.group(1))
            ch_title = f"Chapter {ch_num}: {m_ch.group(2).strip()}"
            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": ch_title,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "heart_check": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_hc = None
            last_header_obj = current_chapter
            continue

        if s.startswith(">") and last_header_obj is not None and "subtitle" in last_header_obj and not last_header_obj["subtitle"]:
            last_header_obj["subtitle"] = s.lstrip(">").strip()
            last_header_obj = None
            continue

        if s.startswith("### "):
            sec_heading = s[4:].strip()
            if mode == "intro":
                sec_idx = len(doc_data["intro"]["sections"]) + 1
                current_section = {
                    "id": f"intro-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                doc_data["intro"]["sections"].append(current_section)
            elif current_chapter is not None:
                sec_idx = len(current_chapter["sections"]) + 1
                current_section = {
                    "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                current_chapter["sections"].append(current_section)
            last_header_obj = None
            continue

        last_header_obj = None
        if mode == "intro":
            if current_section is not None:
                add_love_block(current_section["blocks"], raw_line)
            else:
                add_love_block(doc_data["intro"]["blocks"], raw_line)
        elif mode == "hc" and current_hc is not None:
            add_love_block(current_hc["blocks"], raw_line, in_hc=True)
        elif mode == "attribution":
            add_love_block(doc_data["attribution_notes"]["blocks"], raw_line)
        elif current_section is not None:
            add_love_block(current_section["blocks"], raw_line)
        elif current_chapter is not None:
            add_love_block(current_chapter["blocks"], raw_line)

    return doc_data


def build_love_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_sub_html = []
    for isec_idx, isec in enumerate(doc_data["intro"].get("sections", []), 1):
        intro_sub_html.append(f"""
        <div id="{isec['id']}" class="fl-chapter-subsection">
          <h3>{format_inline_md(isec['heading'])}</h3>
          {render_blocks_html(isec['blocks'], pid_prefix=f"love-intro-s{isec_idx}")}
        </div>
        """)

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{format_inline_md(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="love-intro")}
      {"".join(intro_sub_html)}
    </section>
    """
    body_sections.append(intro_html)

    part_badges = {
        1: "Part I • The Creator & Authority of Love",
        2: "Part II • Loving God, Truth & The Cross",
        3: "Part III • God's Designed Relationships",
        4: "Part IV • Neighbor, Enemies & Testing Love"
    }

    for part in doc_data["parts"]:
        pid = part["id"]
        pnum = part["part_number"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        p_badge = part_badges.get(pnum, f"Part {pnum}")
        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(p_badge)}</span>
            <h1>{format_inline_md(part['title'])}</h1>
            {f'<h2 class="fl-part-subtitle">{format_inline_md(part["subtitle"])}</h2>' if part.get("subtitle") else ''}
          </div>
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
                sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"love-c{cnum}-s{s_idx}")}
                </div>
                """)

            hc_html = ""
            if ch.get("heart_check"):
                hc = ch["heart_check"]
                hid = hc["id"]
                hnum = hc["hc_number"]
                toc_label = f"↳ Ch {hnum} Heart Check & Love Audit" if "Love Audit" in hc["title"] else f"↳ Ch {hnum} Heart Check"
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{hid}">{html.escape(toc_label)}</a></li>')
                hc_html = f"""
                <section id="{hid}" class="fl-lab-card fl-page-break-before" data-lab-num="{hnum}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(hc['badge'])}</span>
                    <h3>{format_inline_md(hc['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(hc['blocks'], pid_prefix=f"love-hc{hnum}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{hid}">🖨️ Print / Save Heart Check #{hnum}</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/love#{hid}" data-share-title="{html.escape(hc['title'])} | What Does the Bible Say About Love?" data-share-desc="Interactive &amp; printable Sola Scriptura personal &amp; family Heart Check from Foundations Library Book 4 — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Heart Check #{hnum}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{hid}">Clear Heart Check #{hnum}</button>
                  </div>
                </section>
                """

            feedback_html = render_unit_feedback_html(4, ch["title"], LOVE_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              <div class="fl-chapter-intro">
                {render_blocks_html(ch['blocks'], pid_prefix=f"love-c{cnum}")}
              </div>
              {"".join(sec_html_list)}
              {hc_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    if doc_data.get("attribution_notes") and doc_data["attribution_notes"].get("blocks"):
        toc_items.append('<li><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></li>')
        attr_html = f"""
        <section id="scripture-attribution-notes" class="fl-attribution-card">
          <h2>{html.escape(doc_data['attribution_notes']['title'])}</h2>
          {render_blocks_html(doc_data['attribution_notes']['blocks'], pid_prefix="love-attr")}
        </section>
        """
        body_sections.append(attr_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "love")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{LOVE_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About Love?: Foundational Truths on True Devotion, Relationships, and Testing Counterfeits",
                "headline": "What Does the Bible Say About Love?",
                "alternativeHeadline": doc_data["metadata"]["subtitle"],
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Person", "name": "Dr. Voddie Baucham Jr."},
                    {"@type": "Person", "name": "Ken Ham"},
                    {"@type": "Person", "name": "Ray Comfort"},
                    {"@type": "Person", "name": "Dr. John MacArthur"},
                    {"@type": "Person", "name": "Rosaria Butterfield"},
                    {"@type": "Person", "name": "Allie Beth Stuckey"},
                    {"@type": "Person", "name": "Paul Washer"},
                    {"@type": "Person", "name": "Nick Freitas"},
                    {"@type": "Organization", "name": "Answers in Genesis"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": LOVE_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/love.html",
                "educationalUse": ["Discipleship", "Marriage & Family Study", "Youth Apologetics", "Personal Bible Study"],
                "about": ["Biblical Love", "Agape", "Covenant Marriage", "1 Corinthians 13", "Sola Scriptura"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{LOVE_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "Why does sacrificial love require the biblical Creator rather than Darwinian evolution?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Darwinian evolution runs on survival of the fittest and selfish gene preservation, whereas most animal species reproduce without covenant love. Sacrificial love (1 John 3:16; 1 John 4:8) exists only because the eternal Triune Creator—Father, Son, and Holy Spirit—loved from eternity past (John 17:24) and created mankind in His image with genuine free will."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Does the Bible teach that you must love yourself first before you can love others?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "No. In 2 Timothy 3:1–2, Scripture explicitly condemns self-love (philautos) as the leading sin of perilous last days, while Jesus commands believers to deny themselves daily (Luke 9:23). Matthew 22:39 and Ephesians 5:29 assume humans naturally care for their own survival and command redirecting that practical care outward to neighbors and spouses while stewarding our bodies as God's temple (1 Corinthians 6:19–20)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Why do husbands and wives struggle over marital roles, and how does Ephesians 5 resolve that tension?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "God created husband and wife on Day 6 as one united team with distinct, complementary roles (Genesis 2:18–24). At the Fall (Genesis 3:16), sin fractured that teamwork into a tug-of-war between usurping leadership and harsh or passive rule. Ephesians 5:22–33 restores the team by commanding husbands to lay down their lives sacrificially like Christ and wives to respect and partner with their husbands under God (Acts 5:29)."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About Love?: True Devotion, Relationships &amp; Testing Counterfeits | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About Love?: Foundational Truths on True Devotion, Relationships, and Testing Counterfeits by Rowley and Patty Shaw (Mt. Sinai LLC), with 12 Personal &amp; Family Heart Checks and the 1 Corinthians 13 Love Audit." />
{render_book_seo_head_tags(doc_data, LOVE_CANONICAL_URL, "What Does the Bible Say About Love?: True Devotion, Relationships &amp; Testing Counterfeits", "A 4-Part, 12-Chapter Sola Scriptura guide on Agape, Truth vs. Flattery, the Cross, Self-Denial, Courtship, Covenant Marriage, Family Mercy, and the 1 Corinthians 13 Love Audit.")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-love.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="love" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 12 Personal &amp; Family Heart Checks &amp; Love Audit"><span class="fl-lbl-full">🖨️ Print All 12 Heart Checks</span><span class="fl-lbl-short">🖨️ 12 Checks</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and Heart Checks"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("love", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Table of Contents">
      <h3>Contents &amp; 12 Heart Checks</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">Introduction &amp; Authority</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Attributing <strong>Dr. Voddie Baucham Jr.</strong>, <strong>Ken Ham &amp; Answers in Genesis (AiG)</strong>, <strong>Ray Comfort (Living Waters)</strong>, <strong>Dr. John MacArthur</strong>, <strong>Rosaria Butterfield</strong>, <strong>Allie Beth Stuckey</strong>, <strong>Paul Washer</strong>, and <strong>Nick Freitas</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 4 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Flove" alt="Book 4 Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/love</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""


def sync_book4_love_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/love_manuscript.md -> data/love.json and what-does-the-bible-say-about-love.html."""
    if not LOVE_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 4 source manuscript not found at: {LOVE_RAW_MD_PATH}")
    raw_md = LOVE_RAW_MD_PATH.read_text(encoding="utf-8")
    love_data = preserve_book_json_fields(LOVE_JSON_OUT_PATH, parse_love_manuscript_to_json(raw_md))
    write_json_if_changed(LOVE_JSON_OUT_PATH, love_data, dry_run=dry_run)

    html_out = build_love_html(love_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(LOVE_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 7D. BOOK 5 COMPILER (WHAT DOES THE BIBLE SAY ABOUT THE CHURCH?)
# ==============================================================================
def parse_church_manuscript_to_json(raw_md: str) -> dict:
    cleaned = raw_md.lstrip("\ufeff").replace("\r\n", "\n").replace("\u00a0", " ")
    lines = cleaned.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_church_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": CHURCH_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/church",
            "sibling_god_url": GOD_CANONICAL_URL,
            "sibling_education_url": EDU_CANONICAL_URL,
            "sibling_government_url": GOV_CANONICAL_URL,
            "sibling_love_url": LOVE_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-church",
            "slug": "what-does-the-bible-say-about-the-church",
            "short_slug": "church",
            "title": "What Does the Bible Say About the Church?",
            "subtitle": "Foundational Facts, Biblically Backed",
            "series_label": "Foundations Library — Book 5 — Foundational Facts, Biblically Backed",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Ken Ham",
                "Patricia Engler",
                "Dr. Nathaniel Jeanson",
                "Answers in Genesis (AiG)",
                "Dr. John MacArthur",
                "Dr. Voddie Baucham Jr.",
                "Paul Washer",
                "Ray Comfort",
                "Living Waters",
                "Justin Peters",
                "Rosaria Butterfield",
                "Nick Freitas",
                "Gemini"
            ],
            "anchor_scriptures": [
                "Matthew 16:18",
                "Matthew 27:51",
                "1 Timothy 3:15",
                "Acts 2:42",
                "Acts 20:28–31"
            ]
        },
        "intro": {
            "title": "Introduction: Measuring Every Church by the Maker's Blueprint",
            "blocks": [],
            "sections": []
        },
        "parts": [],
        "attribution_notes": {
            "title": "Scripture & Attribution Notes",
            "blocks": []
        },
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z")
    }

    mode = "frontmatter"
    current_part = None
    current_chapter = None
    current_section = None
    current_sc = None
    last_header_obj = None

    def add_church_block(target_list: list, raw_line: str, in_sc: bool = False):
        s = raw_line.strip()
        if not s or s == "---":
            return

        if in_sc:
            m_chk = re.match(r"^[\*\-]\s+\[\s*\]\s*\(`(fl_church_[a-zA-Z0-9_]+)`\)\s*(.+)$", s)
            if m_chk:
                target_list.append({
                    "type": "audit_checkbox",
                    "input_id": m_chk.group(1).strip(),
                    "label": m_chk.group(2).strip()
                })
                return

            m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_church_[a-zA-Z0-9_]+)`\)\s*:\*\*\s*(.+)$", s)
            if not m_q:
                m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_church_[a-zA-Z0-9_]+)`\)\*\*\s*:?\s*(.+)$", s)
            if m_q:
                q_heading = m_q.group(1).strip().rstrip(":")
                fid = m_q.group(2).strip()
                q_prompt = m_q.group(3).strip()
                target_list.append({
                    "type": "lab_input",
                    "input_id": fid,
                    "label": f"**{q_heading}:** {q_prompt}",
                    "input_kind": "textarea",
                    "prompt_items": []
                })
                return

        if s.startswith(">"):
            target_list.append({"type": "callout", "text": s.lstrip(">").strip()})
            return
        if s.startswith("#### "):
            target_list.append({"type": "h4", "text": s[5:].strip()})
            return
        if re.match(r"^[\*\-]\s+", s):
            content = re.sub(r"^[\*\-]\s+", "", s).strip()
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", s):
            content = re.sub(r"^\d+\.\s+", "", s).strip()
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": s})

    for raw_line in lines:
        s = raw_line.strip()
        if not s or s == "---":
            continue

        if s.startswith("# What Does the Bible Say About the Church?"):
            last_header_obj = doc_data["metadata"]
            continue
        if mode == "frontmatter" and s.startswith(">"):
            doc_data["metadata"]["subtitle"] = s.lstrip(">").strip()
            continue
        if mode == "frontmatter" and (s.startswith("**Authors:**") or s.startswith("**Series:**") or s.startswith("**Scripture Standard:**")):
            continue

        if s.startswith("## Introduction:"):
            mode = "intro"
            doc_data["intro"]["title"] = s[3:].strip()
            current_section = None
            last_header_obj = None
            continue

        if s.startswith("## Scripture & Attribution Notes"):
            mode = "attribution"
            doc_data["attribution_notes"]["title"] = s[3:].strip()
            current_section = None
            current_sc = None
            last_header_obj = None
            continue

        m_part = re.match(r"^#\s+(Part\s+(?:I|II|III|IV)\s*:\s*.+)$", s, re.IGNORECASE)
        if m_part:
            mode = "body"
            p_num = len(doc_data["parts"]) + 1
            current_part = {
                "part_number": p_num,
                "id": f"part-{p_num}",
                "title": m_part.group(1).strip(),
                "subtitle": "",
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_sc = None
            last_header_obj = current_part
            continue

        m_sc = re.match(r"^##\s+(.+?(?:Study Check|Church Health Audit).*?)\s*(?:\(`(fl_church_[a-zA-Z0-9_]+)`\))?\s*$", s)
        if m_sc and current_chapter is not None:
            mode = "sc"
            sc_title_raw = m_sc.group(1).strip()
            ch_num = current_chapter["chapter_number"]
            sc_id = m_sc.group(2).strip() if m_sc.group(2) else f"fl_church_sc{ch_num}"
            is_capstone = "Audit" in sc_title_raw or "Capstone" in sc_title_raw
            badge_str = f"Chapter {ch_num} Capstone Study Check & Church Health Audit" if is_capstone else f"Chapter {ch_num} Personal & Family Study Check"
            current_sc = {
                "sc_number": ch_num,
                "id": sc_id,
                "badge": badge_str,
                "title": sc_title_raw,
                "blocks": []
            }
            current_chapter["study_check"] = current_sc
            current_section = None
            last_header_obj = current_sc
            continue

        m_ch = re.match(r"^##\s+Chapter\s+(\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
        if m_ch:
            assert current_part is not None
            mode = "body"
            ch_num = int(m_ch.group(1))
            ch_title = f"Chapter {ch_num}: {m_ch.group(2).strip()}"
            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": ch_title,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "study_check": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_sc = None
            last_header_obj = current_chapter
            continue

        if s.startswith(">") and last_header_obj is not None and "subtitle" in last_header_obj and not last_header_obj["subtitle"]:
            last_header_obj["subtitle"] = s.lstrip(">").strip()
            last_header_obj = None
            continue

        if s.startswith("### "):
            sec_heading = s[4:].strip()
            if mode == "intro":
                sec_idx = len(doc_data["intro"]["sections"]) + 1
                current_section = {
                    "id": f"intro-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                doc_data["intro"]["sections"].append(current_section)
            elif current_chapter is not None:
                sec_idx = len(current_chapter["sections"]) + 1
                current_section = {
                    "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                current_chapter["sections"].append(current_section)
            last_header_obj = None
            continue

        last_header_obj = None
        if mode == "intro":
            if current_section is not None:
                add_church_block(current_section["blocks"], raw_line)
            else:
                add_church_block(doc_data["intro"]["blocks"], raw_line)
        elif mode == "sc" and current_sc is not None:
            add_church_block(current_sc["blocks"], raw_line, in_sc=True)
        elif mode == "attribution":
            add_church_block(doc_data["attribution_notes"]["blocks"], raw_line)
        elif current_section is not None:
            add_church_block(current_section["blocks"], raw_line)
        elif current_chapter is not None:
            add_church_block(current_chapter["blocks"], raw_line)

    return doc_data


def build_church_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_sub_html = []
    for isec_idx, isec in enumerate(doc_data["intro"].get("sections", []), 1):
        intro_sub_html.append(f"""
        <div id="{isec['id']}" class="fl-chapter-subsection">
          <h3>{format_inline_md(isec['heading'])}</h3>
          {render_blocks_html(isec['blocks'], pid_prefix=f"church-intro-s{isec_idx}")}
        </div>
        """)

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{format_inline_md(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="church-intro")}
      {"".join(intro_sub_html)}
    </section>
    """
    body_sections.append(intro_html)

    part_badges = {
        1: "Part I • Identity & Foundation",
        2: "Part II • Biblical Offices & Ordinances",
        3: "Part III • Corporate Worship & Gathering",
        4: "Part IV • Body Life, Discernment & Mission"
    }

    for part in doc_data["parts"]:
        pid = part["id"]
        pnum = part["part_number"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        p_badge = part_badges.get(pnum, f"Part {pnum}")
        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(p_badge)}</span>
            <h1>{format_inline_md(part['title'])}</h1>
            {f'<h2 class="fl-part-subtitle">{format_inline_md(part["subtitle"])}</h2>' if part.get("subtitle") else ''}
          </div>
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
                sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"church-c{cnum}-s{s_idx}")}
                </div>
                """)

            sc_html = ""
            if ch.get("study_check"):
                sc = ch["study_check"]
                sid = sc["id"]
                snum = sc["sc_number"]
                toc_label = f"↳ Ch {snum} Study Check & Church Audit" if "Audit" in sc["title"] else f"↳ Ch {snum} Study Check"
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{sid}">{html.escape(toc_label)}</a></li>')
                sc_html = f"""
                <section id="{sid}" class="fl-lab-card fl-page-break-before" data-lab-num="{snum}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(sc['badge'])}</span>
                    <h3>{format_inline_md(sc['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(sc['blocks'], pid_prefix=f"church-sc{snum}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{sid}">🖨️ Print / Save Study Check #{snum}</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/church#{sid}" data-share-title="{html.escape(sc['title'])} | What Does the Bible Say About the Church?" data-share-desc="Interactive &amp; printable Sola Scriptura personal, family &amp; elder Study Check from Foundations Library Book 5 — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Study Check #{snum}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{sid}">Clear Study Check #{snum}</button>
                  </div>
                </section>
                """

            ch_intro_html = ""
            if ch.get("blocks"):
                ch_intro_html = f'<div class="fl-chapter-intro">{render_blocks_html(ch["blocks"], pid_prefix=f"church-c{cnum}")}</div>'

            feedback_html = render_unit_feedback_html(5, ch["title"], CHURCH_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              {ch_intro_html}
              {"".join(sec_html_list)}
              {sc_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    if doc_data.get("attribution_notes") and doc_data["attribution_notes"].get("blocks"):
        toc_items.append('<li><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></li>')
        attr_html = f"""
        <section id="scripture-attribution-notes" class="fl-attribution-card">
          <h2>{html.escape(doc_data['attribution_notes']['title'])}</h2>
          {render_blocks_html(doc_data['attribution_notes']['blocks'], pid_prefix="church-attr")}
        </section>
        """
        body_sections.append(attr_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "church")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{CHURCH_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About the Church?: Foundational Facts, Biblically Backed",
                "headline": "What Does the Bible Say About the Church?",
                "alternativeHeadline": doc_data["metadata"]["subtitle"],
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Person", "name": "Ken Ham"},
                    {"@type": "Person", "name": "Dr. John MacArthur"},
                    {"@type": "Person", "name": "Dr. Voddie Baucham Jr."},
                    {"@type": "Person", "name": "Paul Washer"},
                    {"@type": "Person", "name": "Ray Comfort"},
                    {"@type": "Person", "name": "Justin Peters"},
                    {"@type": "Person", "name": "Rosaria Butterfield"},
                    {"@type": "Person", "name": "Nick Freitas"},
                    {"@type": "Organization", "name": "Answers in Genesis"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": CHURCH_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/church.html",
                "educationalUse": ["Discipleship", "Local Church Equipping", "Elder & Family Study", "Biblical Discernment"],
                "about": ["Biblical Church", "Ekklesia", "Elders and Deacons", "Baptism and Lord's Supper", "Testing False Teachers", "Sola Scriptura"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{CHURCH_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "What does the Greek word ekklesia mean, and why did God tear the temple curtain from top to bottom?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Ekklesia means a called-out assembly of born-again believers—never a physical building or state institution (Acts 17:24; 1 Corinthians 1:2). When Jesus finished our redemption on the cross, God tore the temple curtain (katapetasma) from top to bottom (Matthew 27:50–51), confirming Jesus Christ as our sole Mediator and High Priest so every believer has direct access to God without an earthly priesthood (1 Timothy 2:5; Hebrews 10:19–22)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Are elders, overseers, and pastors separate church hierarchies in the New Testament?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "No. Acts 20:17, 28, Titus 1:5–7, and 1 Peter 5:1–2 use presbyteros (elder), episkopos (overseer), and poimen (shepherd/pastor) interchangeably for one local-church office held by a plurality of biblically qualified men, served alongside tested deacons (1 Timothy 3:1–13)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "What is the fastest biblical way to identify a religious cult?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "A cult exposes itself immediately whenever it places any human leader, governing board, or extra book between ordinary people and the plain text of the Bible. Scripture commands reading God's Word directly to all men, women, and children (Deuteronomy 31:11–13) and commends the Bereans for testing even the Apostle Paul daily against open Scripture (Acts 17:11; Galatians 1:8–9)."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About the Church?: Foundational Facts, Biblically Backed | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About the Church?: Foundational Facts, Biblically Backed by Rowley and Patty Shaw (Mt. Sinai LLC), with 11 Study Checks and the 10-Point Biblical Church Health Audit." />
{render_book_seo_head_tags(doc_data, CHURCH_CANONICAL_URL, "What Does the Bible Say About the Church?: Foundational Facts, Biblically Backed", "A 4-Part, 11-Chapter Sola Scriptura guide on Christ's Called-Out Assembly, the Torn Temple Curtain, Elders &amp; Deacons, Baptism &amp; the Lord's Supper, Reverent Worship, Exposing Cults, and the 10-Point Church Health Audit.")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-church.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="church" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 11 Study Checks &amp; Biblical Church Health Audit"><span class="fl-lbl-full">🖨️ Print All 11 Study Checks</span><span class="fl-lbl-short">🖨️ 11 Checks</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and Study Checks"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("church", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Table of Contents">
      <h3>Contents &amp; 11 Study Checks</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">Introduction &amp; Blueprint</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Attributing <strong>Ken Ham &amp; Answers in Genesis (AiG)</strong>, <strong>Dr. John MacArthur</strong>, <strong>Dr. Voddie Baucham Jr.</strong>, <strong>Paul Washer</strong>, <strong>Ray Comfort (Living Waters)</strong>, <strong>Justin Peters</strong>, <strong>Rosaria Butterfield</strong>, and <strong>Nick Freitas</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 5 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fchurch" alt="Book 5 Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/church</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""


def sync_book5_church_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/church_manuscript.md -> data/church.json and what-does-the-bible-say-about-the-church.html."""
    if not CHURCH_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 5 source manuscript not found at: {CHURCH_RAW_MD_PATH}")
    raw_md = CHURCH_RAW_MD_PATH.read_text(encoding="utf-8")
    church_data = preserve_book_json_fields(CHURCH_JSON_OUT_PATH, parse_church_manuscript_to_json(raw_md))
    write_json_if_changed(CHURCH_JSON_OUT_PATH, church_data, dry_run=dry_run)

    html_out = build_church_html(church_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(CHURCH_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 7E. BOOK 6 COMPILER (WHAT DOES THE BIBLE SAY ABOUT TIME?)
# ==============================================================================
def parse_time_manuscript_to_json(raw_md: str) -> dict:
    from datetime import UTC as _tz
    cleaned = raw_md.lstrip("\ufeff").replace("\r\n", "\n").replace("\u00a0", " ")
    lines = cleaned.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "status": "preview",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_time_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": TIME_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/time",
            "sibling_god_url": GOD_CANONICAL_URL,
            "sibling_education_url": EDU_CANONICAL_URL,
            "sibling_government_url": GOV_CANONICAL_URL,
            "sibling_love_url": LOVE_CANONICAL_URL,
            "sibling_church_url": CHURCH_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-time",
            "slug": "what-does-the-bible-say-about-time",
            "short_slug": "time",
            "title": "What Does the Bible Say About Time?",
            "subtitle": "Work, Play & Eternity",
            "series_label": "Foundations Library — Book 6 — Work, Play &amp; Eternity",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Dr. Terry Mortenson",
                "Dr. Steven Boyd",
                "Ken Ham",
                "Answers in Genesis (AiG)",
                "Charlie Kirk",
                "Gemini"
            ],
            "anchor_scriptures": [
                "Psalm 90:2",
                "Genesis 1:1–5",
                "Ephesians 5:15–16",
                "Colossians 3:23",
                "Galatians 4:4"
            ]
        },
        "intro": {
            "title": "Introduction: Whose Clock Are We Living On?",
            "blocks": [],
            "sections": []
        },
        "parts": [],
        "attribution_notes": {
            "title": "Scripture & Attribution Notes",
            "blocks": []
        },
        "generated_at": datetime.now(_tz).isoformat().replace("+00:00", "Z")
    }

    mode = "frontmatter"
    current_part = None
    current_chapter = None
    current_section = None
    current_sc = None
    last_header_obj = None

    def add_time_block(target_list: list, raw_line: str, in_sc: bool = False):
        s = raw_line.strip()
        if not s or s == "---":
            return

        if in_sc:
            m_chk = re.match(r"^[\*\-]\s+\[\s*\]\s*\(`(fl_time_[a-zA-Z0-9_]+)`\)\s*(.+)$", s)
            if m_chk:
                target_list.append({
                    "type": "audit_checkbox",
                    "input_id": m_chk.group(1).strip(),
                    "label": m_chk.group(2).strip()
                })
                return

            m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_time_[a-zA-Z0-9_]+)`\)\s*:\*\*\s*(.+)$", s)
            if not m_q:
                m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_time_[a-zA-Z0-9_]+)`\)\*\*\s*:?\s*(.+)$", s)
            if m_q:
                q_heading = m_q.group(1).strip().rstrip(":")
                fid = m_q.group(2).strip()
                q_prompt = m_q.group(3).strip()
                target_list.append({
                    "type": "lab_input",
                    "input_id": fid,
                    "label": f"**{q_heading}:** {q_prompt}",
                    "input_kind": "textarea",
                    "prompt_items": []
                })
                return

        if s.startswith(">"):
            target_list.append({"type": "callout", "text": s.lstrip(">").strip()})
            return
        if s.startswith("#### "):
            target_list.append({"type": "h4", "text": s[5:].strip()})
            return
        if re.match(r"^[\*\-]\s+", s):
            content = re.sub(r"^[\*\-]\s+", "", s).strip()
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", s):
            content = re.sub(r"^\d+\.\s+", "", s).strip()
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": s})

    for raw_line in lines:
        s = raw_line.strip()
        if not s or s == "---":
            continue

        if s.startswith("# What Does the Bible Say About Time?"):
            last_header_obj = doc_data["metadata"]
            continue
        if mode == "frontmatter" and s.startswith(">"):
            doc_data["metadata"]["subtitle"] = s.lstrip(">").strip()
            continue
        if mode == "frontmatter" and (s.startswith("**Authors:**") or s.startswith("**Series:**") or s.startswith("**Scripture Standard:**")):
            continue

        if s.startswith("## Introduction:"):
            mode = "intro"
            doc_data["intro"]["title"] = s[3:].strip()
            current_section = None
            last_header_obj = None
            continue

        if s.startswith("## Scripture & Attribution Notes"):
            mode = "attribution"
            doc_data["attribution_notes"]["title"] = s[3:].strip()
            current_section = None
            current_sc = None
            last_header_obj = None
            continue

        m_part = re.match(r"^#\s+(Part\s+(?:I|II|III|IV)\s*:\s*.+)$", s, re.IGNORECASE)
        if m_part:
            mode = "body"
            p_num = len(doc_data["parts"]) + 1
            current_part = {
                "part_number": p_num,
                "id": f"part-{p_num}",
                "title": m_part.group(1).strip(),
                "subtitle": "",
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_sc = None
            last_header_obj = current_part
            continue

        m_sc = re.match(r"^##\s+(.+?(?:Study Check|Rhythm Audit|Time Audit).*?)\s*(?:\(`(fl_time_[a-zA-Z0-9_]+)`\))?\s*$", s)
        if m_sc and current_chapter is not None:
            mode = "sc"
            sc_title_raw = m_sc.group(1).strip()
            ch_num = current_chapter["chapter_number"]
            sc_id = m_sc.group(2).strip() if m_sc.group(2) else f"fl_time_sc{ch_num}"
            is_capstone = "Audit" in sc_title_raw or "Capstone" in sc_title_raw
            badge_str = f"Chapter {ch_num} Capstone Study Check & Weekly Time Audit" if is_capstone else f"Chapter {ch_num} Personal & Family Study Check"
            current_sc = {
                "sc_number": ch_num,
                "id": sc_id,
                "badge": badge_str,
                "title": sc_title_raw,
                "blocks": []
            }
            current_chapter["study_check"] = current_sc
            current_section = None
            last_header_obj = current_sc
            continue

        m_ch = re.match(r"^##\s+Chapter\s+(\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
        if m_ch:
            assert current_part is not None
            mode = "body"
            ch_num = int(m_ch.group(1))
            ch_title = f"Chapter {ch_num}: {m_ch.group(2).strip()}"
            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": ch_title,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "study_check": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_sc = None
            last_header_obj = current_chapter
            continue

        if s.startswith(">") and last_header_obj is not None and "subtitle" in last_header_obj and not last_header_obj["subtitle"]:
            last_header_obj["subtitle"] = s.lstrip(">").strip()
            last_header_obj = None
            continue

        if s.startswith("### "):
            sec_heading = s[4:].strip()
            if mode == "intro":
                sec_idx = len(doc_data["intro"]["sections"]) + 1
                current_section = {
                    "id": f"intro-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                doc_data["intro"]["sections"].append(current_section)
            elif current_chapter is not None:
                sec_idx = len(current_chapter["sections"]) + 1
                current_section = {
                    "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                current_chapter["sections"].append(current_section)
            last_header_obj = None
            continue

        last_header_obj = None
        if mode == "intro":
            if current_section is not None:
                add_time_block(current_section["blocks"], raw_line)
            else:
                add_time_block(doc_data["intro"]["blocks"], raw_line)
        elif mode == "sc" and current_sc is not None:
            add_time_block(current_sc["blocks"], raw_line, in_sc=True)
        elif mode == "attribution":
            add_time_block(doc_data["attribution_notes"]["blocks"], raw_line)
        elif current_section is not None:
            add_time_block(current_section["blocks"], raw_line)
        elif current_chapter is not None:
            add_time_block(current_chapter["blocks"], raw_line)

    return doc_data


def build_time_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_sub_html = []
    for isec_idx, isec in enumerate(doc_data["intro"].get("sections", []), 1):
        intro_sub_html.append(f"""
        <div id="{isec['id']}" class="fl-chapter-subsection">
          <h3>{format_inline_md(isec['heading'])}</h3>
          {render_blocks_html(isec['blocks'], pid_prefix=f"time-intro-s{isec_idx}")}
        </div>
        """)

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{format_inline_md(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="time-intro")}
      {"".join(intro_sub_html)}
    </section>
    """
    body_sections.append(intro_html)

    part_badges = {
        1: "Part I • God's Eternity & Creation Time",
        2: "Part II • The Present & Brevity of Life",
        3: "Part III • Work, Rest & Wholesome Play",
        4: "Part IV • Appointed Times & Eternity"
    }

    for part in doc_data["parts"]:
        pid = part["id"]
        pnum = part["part_number"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        p_badge = part_badges.get(pnum, f"Part {pnum}")
        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(p_badge)}</span>
            <h1>{format_inline_md(part['title'])}</h1>
            {f'<h2 class="fl-part-subtitle">{format_inline_md(part["subtitle"])}</h2>' if part.get("subtitle") else ''}
          </div>
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
                sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"time-c{cnum}-s{s_idx}")}
                </div>
                """)

            sc_html = ""
            if ch.get("study_check"):
                sc = ch["study_check"]
                sid = sc["id"]
                snum = sc["sc_number"]
                toc_label = f"↳ Ch {snum} Study Check & Weekly Audit" if "Audit" in sc["title"] else f"↳ Ch {snum} Study Check"
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{sid}">{html.escape(toc_label)}</a></li>')
                sc_html = f"""
                <section id="{sid}" class="fl-lab-card fl-page-break-before" data-lab-num="{snum}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(sc['badge'])}</span>
                    <h3>{format_inline_md(sc['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(sc['blocks'], pid_prefix=f"time-sc{snum}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{sid}">🖨️ Print / Save Study Check #{snum}</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/time#{sid}" data-share-title="{html.escape(sc['title'])} | What Does the Bible Say About Time?" data-share-desc="Interactive &amp; printable Sola Scriptura personal &amp; family Study Check from Foundations Library Book 6 — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Study Check #{snum}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{sid}">Clear Study Check #{snum}</button>
                  </div>
                </section>
                """

            ch_intro_html = ""
            if ch.get("blocks"):
                ch_intro_html = f'<div class="fl-chapter-intro">{render_blocks_html(ch["blocks"], pid_prefix=f"time-c{cnum}")}</div>'

            feedback_html = render_unit_feedback_html(6, ch["title"], TIME_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              {ch_intro_html}
              {"".join(sec_html_list)}
              {sc_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    if doc_data.get("attribution_notes") and doc_data["attribution_notes"].get("blocks"):
        toc_items.append('<li><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></li>')
        attr_html = f"""
        <section id="scripture-attribution-notes" class="fl-attribution-card">
          <h2>{html.escape(doc_data['attribution_notes']['title'])}</h2>
          {render_blocks_html(doc_data['attribution_notes']['blocks'], pid_prefix="time-attr")}
        </section>
        """
        body_sections.append(attr_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "time")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{TIME_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About Time?: Work, Play & Eternity",
                "headline": "What Does the Bible Say About Time?",
                "alternativeHeadline": doc_data["metadata"]["subtitle"],
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Person", "name": "Dr. Terry Mortenson"},
                    {"@type": "Person", "name": "Dr. Steven Boyd"},
                    {"@type": "Person", "name": "Ken Ham"},
                    {"@type": "Person", "name": "Charlie Kirk"},
                    {"@type": "Organization", "name": "Answers in Genesis"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": TIME_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/time.html",
                "educationalUse": ["Discipleship", "Family Table Study", "Biblical Stewardship", "Creation Apologetics"],
                "about": ["Biblical View of Time", "Literal Six-Day Creation", "Redeeming the Time", "Biblical Work Rest and Play", "Eternity", "Sola Scriptura"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{TIME_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "Does 2 Peter 3:8 ('one day is with the Lord as a thousand years') teach that the six days of Genesis 1 were geological ages?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "No. In 2 Peter 3:3–9, Peter uses a simile ('as') to contrast God's eternal perspective and patient longsuffering toward sinners against scoffers who deny literal Creation and Noah's global Flood. In Old Testament historical narrative, whenever Hebrew yom (day) is paired with a number or 'evening and morning,' it refers to an ordinary 24-hour day (Genesis 1:5; Exodus 20:11)."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "What does 'redeeming the time' mean in Ephesians 5:16?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "In Ephesians 5:15–16, Paul combines exagorazo ('to buy up out of the marketplace') with kairos ('a strategic, God-appointed window of opportunity'), commanding believers to walk carefully and actively ransom present opportunities for obedience, family discipleship, and gospel witness out of an evil age."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Are New Testament Christians bound by Saturday Sabbath legalism, or how should believers practice work, rest, and play?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Colossians 2:16–17 and Romans 14:5–6 teach that Mosaic ceremonial Sabbath shadows are fulfilled in Jesus Christ our true Rest (Matthew 11:28–29; Hebrews 4:9–10). Freed from Pharisaic loopholes, Christians gather on the Lord's Day (Acts 20:7), labor heartily unto Christ (Colossians 3:23), set apart regular phone-free rest to know God (Psalm 46:10), and enjoy wholesome celebration without being enslaved by digital time-thieves (1 Corinthians 6:12)."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About Time?: Work, Play &amp; Eternity | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About Time?: Work, Play &amp; Eternity by Rowley and Patty Shaw (Mt. Sinai LLC), with 11 Study Checks and the 10-Point Weekly Time &amp; Household Rhythm Audit." />
{render_book_seo_head_tags(doc_data, TIME_CANONICAL_URL, "What Does the Bible Say About Time?: Work, Play &amp; Eternity", "A 4-Part, 11-Chapter Sola Scriptura guide on God's Eternity, Literal Creation Days, Redeeming Present Opportunities, Diligent Work, Rest &amp; Wholesome Play, and the 10-Point Weekly Time &amp; Household Rhythm Audit.")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-time.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="time" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 11 Study Checks &amp; Weekly Time &amp; Household Rhythm Audit"><span class="fl-lbl-full">🖨️ Print All 11 Study Checks</span><span class="fl-lbl-short">🖨️ 11 Checks</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and Study Checks"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("time", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Table of Contents">
      <h3>Contents &amp; 11 Study Checks</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">Introduction &amp; Authority</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Attributing <strong>Dr. Terry Mortenson</strong>, <strong>Dr. Steven Boyd</strong>, <strong>Ken Ham &amp; Answers in Genesis (AiG)</strong>, and <strong>Charlie Kirk</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 6 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Ftime" alt="Book 6 Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/time</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""


def sync_book6_time_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/time_manuscript.md -> data/time.json and what-does-the-bible-say-about-time.html."""
    if not TIME_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 6 source manuscript not found at: {TIME_RAW_MD_PATH}")
    raw_md = TIME_RAW_MD_PATH.read_text(encoding="utf-8")
    time_data = preserve_book_json_fields(TIME_JSON_OUT_PATH, parse_time_manuscript_to_json(raw_md))
    write_json_if_changed(TIME_JSON_OUT_PATH, time_data, dry_run=dry_run)

    html_out = build_time_html(time_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(TIME_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 7F. BOOK 7 COMPILER (WHAT DOES THE BIBLE SAY ABOUT WORDS, TRUTH & MEDIA?)
# ==============================================================================
def parse_words_manuscript_to_json(raw_md: str) -> dict:
    from datetime import UTC as _tz
    cleaned = raw_md.lstrip("\ufeff").replace("\r\n", "\n").replace("\u00a0", " ")
    lines = cleaned.split("\n")

    doc_data = {
        "schema_version": "1.2.0",
        "status": "published",
        "app": {
            "name": "Foundations Library",
            "abbr": "FL",
            "slug": "foundations",
            "storage_prefix": "fl_words_",
            "base_url": "https://mt-sin.ai/foundations/",
            "canonical_url": WORDS_CANONICAL_URL,
            "short_url": "https://mt-sin.ai/fl/words",
            "sibling_god_url": GOD_CANONICAL_URL,
            "sibling_education_url": EDU_CANONICAL_URL,
            "sibling_government_url": GOV_CANONICAL_URL,
            "sibling_love_url": LOVE_CANONICAL_URL,
            "sibling_church_url": CHURCH_CANONICAL_URL,
            "sibling_time_url": TIME_CANONICAL_URL,
            "scripture_engine_url": "https://mt-sin.ai/365DBR/"
        },
        "metadata": {
            "id": "fl-book-words",
            "slug": "what-does-the-bible-say-about-words",
            "short_slug": "words",
            "title": "What Does the Bible Say About Words, Truth & Media?",
            "subtitle": "The Tongue, Discernment & the Digital Age",
            "series_label": "Foundations Library — Book 7 — The Tongue, Discernment &amp; the Digital Age",
            "authors": ["Rowley Shaw", "Patty Shaw"],
            "publisher": "Mt. Sinai LLC",
            "attributions": [
                "Answers in Genesis (Ken Ham, Patricia Engler)",
                "Dr. Jason Lisle (Biblical Science Institute)",
                "Living Waters (Ray Comfort)",
                "Hillsdale College",
                "Turning Point USA",
                "Nick Freitas",
                "Charles H. Spurgeon",
                "John MacArthur",
                "C.S. Lewis",
                "Billy Graham Evangelistic Association",
                "Gemini"
            ],
            "anchor_scriptures": [
                "John 1:1–3",
                "Proverbs 18:21",
                "James 3:5–10",
                "Acts 17:11",
                "Ephesians 4:15"
            ]
        },
        "intro": {
            "title": "Introduction: Every Word Leaves a Mark",
            "blocks": [],
            "sections": []
        },
        "parts": [],
        "further_study": {
            "title": "Further Study & Trusted Resources",
            "blocks": []
        },
        "attribution_notes": {
            "title": "Scripture & Attribution Notes",
            "blocks": []
        },
        "generated_at": datetime.now(_tz).isoformat().replace("+00:00", "Z")
    }

    mode = "frontmatter"
    current_part = None
    current_chapter = None
    current_section = None
    current_sc = None
    last_header_obj = None

    def add_words_block(target_list: list, raw_line: str, in_sc: bool = False):
        s = raw_line.strip()
        if not s or s == "---":
            return

        if in_sc:
            m_chk = re.match(r"^[\*\-]\s+\[\s*\]\s*\(`(fl_words_[a-zA-Z0-9_]+)`\)\s*(.+)$", s)
            if m_chk:
                target_list.append({
                    "type": "audit_checkbox",
                    "input_id": m_chk.group(1).strip(),
                    "label": m_chk.group(2).strip()
                })
                return

            m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_words_[a-zA-Z0-9_]+)`\)\s*:\*\*\s*(.+)$", s)
            if not m_q:
                m_q = re.match(r"^[\*\-]\s+\*\*(.+?)\s*\(`(fl_words_[a-zA-Z0-9_]+)`\)\*\*\s*:?\s*(.+)$", s)
            if m_q:
                q_heading = m_q.group(1).strip().rstrip(":")
                fid = m_q.group(2).strip()
                q_prompt = m_q.group(3).strip()
                target_list.append({
                    "type": "lab_input",
                    "input_id": fid,
                    "label": f"**{q_heading}:** {q_prompt}",
                    "input_kind": "textarea",
                    "prompt_items": []
                })
                return

        if s.startswith(">"):
            target_list.append({"type": "callout", "text": s.lstrip(">").strip()})
            return
        if s.startswith("#### "):
            target_list.append({"type": "h4", "text": s[5:].strip()})
            return
        if re.match(r"^[\*\-]\s+", s):
            content = re.sub(r"^[\*\-]\s+", "", s).strip()
            target_list.append({"type": "ul_item", "text": content})
            return
        if re.match(r"^\d+\.\s+", s):
            content = re.sub(r"^\d+\.\s+", "", s).strip()
            target_list.append({"type": "ol_item", "text": content})
            return

        target_list.append({"type": "paragraph", "text": s})

    for raw_line in lines:
        s = raw_line.strip()
        if not s or s == "---":
            continue

        if s.startswith("# What Does the Bible Say About Words"):
            last_header_obj = doc_data["metadata"]
            continue
        if mode == "frontmatter" and s.startswith(">"):
            doc_data["metadata"]["subtitle"] = s.lstrip(">").strip()
            continue
        if mode == "frontmatter" and (s.startswith("**Authors:**") or s.startswith("**Series:**") or s.startswith("**Scripture Standard:**")):
            continue

        if s.startswith("## Introduction:"):
            mode = "intro"
            doc_data["intro"]["title"] = s[3:].strip()
            current_section = None
            last_header_obj = None
            continue

        if s.startswith("## Further Study & Trusted Resources"):
            mode = "further_study"
            doc_data["further_study"]["title"] = s[3:].strip()
            current_section = None
            current_sc = None
            last_header_obj = None
            continue

        if s.startswith("## Scripture & Attribution Notes"):
            mode = "attribution"
            doc_data["attribution_notes"]["title"] = s[3:].strip()
            current_section = None
            current_sc = None
            last_header_obj = None
            continue

        m_part = re.match(r"^#\s+(Part\s+(?:I|II|III|IV)\s*:\s*.+)$", s, re.IGNORECASE)
        if m_part:
            mode = "body"
            p_num = len(doc_data["parts"]) + 1
            current_part = {
                "part_number": p_num,
                "id": f"part-{p_num}",
                "title": m_part.group(1).strip(),
                "subtitle": "",
                "chapters": []
            }
            doc_data["parts"].append(current_part)
            current_chapter = None
            current_section = None
            current_sc = None
            last_header_obj = current_part
            continue

        m_sc = re.match(r"^##\s+(.+?(?:Study Check|Media Audit|Words Audit).*?)\s*(?:\(`(fl_words_[a-zA-Z0-9_]+)`\))?\s*$", s)
        if m_sc and current_chapter is not None:
            mode = "sc"
            sc_title_raw = m_sc.group(1).strip()
            ch_num = current_chapter["chapter_number"]
            sc_id = m_sc.group(2).strip() if m_sc.group(2) else f"fl_words_sc{ch_num}"
            is_capstone = "Audit" in sc_title_raw or "Capstone" in sc_title_raw
            badge_str = f"Chapter {ch_num} Capstone Study Check & Media Audit" if is_capstone else f"Chapter {ch_num} Personal & Family Study Check"
            current_sc = {
                "sc_number": ch_num,
                "id": sc_id,
                "badge": badge_str,
                "title": sc_title_raw,
                "blocks": []
            }
            current_chapter["study_check"] = current_sc
            current_section = None
            last_header_obj = current_sc
            continue

        m_ch = re.match(r"^##\s+Chapter\s+(\d+)\s*:\s*(.+)$", s, re.IGNORECASE)
        if m_ch:
            assert current_part is not None
            mode = "body"
            ch_num = int(m_ch.group(1))
            ch_title = f"Chapter {ch_num}: {m_ch.group(2).strip()}"
            current_chapter = {
                "chapter_number": ch_num,
                "id": f"ch-{ch_num}",
                "title": ch_title,
                "subtitle": "",
                "blocks": [],
                "sections": [],
                "study_check": None
            }
            current_part["chapters"].append(current_chapter)
            current_section = None
            current_sc = None
            last_header_obj = current_chapter
            continue

        if s.startswith(">") and last_header_obj is not None and "subtitle" in last_header_obj and not last_header_obj["subtitle"]:
            last_header_obj["subtitle"] = s.lstrip(">").strip()
            last_header_obj = None
            continue

        if s.startswith("### "):
            sec_heading = s[4:].strip()
            if mode == "intro":
                sec_idx = len(doc_data["intro"]["sections"]) + 1
                current_section = {
                    "id": f"intro-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                doc_data["intro"]["sections"].append(current_section)
            elif current_chapter is not None:
                sec_idx = len(current_chapter["sections"]) + 1
                current_section = {
                    "id": f"ch-{current_chapter['chapter_number']}-sec-{sec_idx}",
                    "heading": sec_heading,
                    "blocks": []
                }
                current_chapter["sections"].append(current_section)
            last_header_obj = None
            continue

        last_header_obj = None
        if mode == "intro":
            if current_section is not None:
                add_words_block(current_section["blocks"], raw_line)
            else:
                add_words_block(doc_data["intro"]["blocks"], raw_line)
        elif mode == "sc" and current_sc is not None:
            add_words_block(current_sc["blocks"], raw_line, in_sc=True)
        elif mode == "further_study":
            add_words_block(doc_data["further_study"]["blocks"], raw_line)
        elif mode == "attribution":
            add_words_block(doc_data["attribution_notes"]["blocks"], raw_line)
        elif current_section is not None:
            add_words_block(current_section["blocks"], raw_line)
        elif current_chapter is not None:
            add_words_block(current_chapter["blocks"], raw_line)

    return doc_data


def build_words_html(doc_data: dict, book_statuses: dict | None = None) -> str:
    toc_items = []
    body_sections = []
    total_chapters = sum(len(p["chapters"]) for p in doc_data["parts"])

    intro_sub_html = []
    for isec_idx, isec in enumerate(doc_data["intro"].get("sections", []), 1):
        intro_sub_html.append(f"""
        <div id="{isec['id']}" class="fl-chapter-subsection">
          <h3>{format_inline_md(isec['heading'])}</h3>
          {render_blocks_html(isec['blocks'], pid_prefix=f"words-intro-s{isec_idx}")}
        </div>
        """)

    intro_html = f"""
    <section id="about-resource" class="fl-intro-card">
      <h2>{format_inline_md(doc_data['intro']['title'])}</h2>
      {render_blocks_html(doc_data['intro']['blocks'], pid_prefix="words-intro")}
      {"".join(intro_sub_html)}
    </section>
    """
    body_sections.append(intro_html)

    part_badges = {
        1: "Part I • Power & Corruption of Words",
        2: "Part II • Truth, Discernment & Digital Age",
        3: "Part III • Courage, AI & Redeeming Speech"
    }

    for part in doc_data["parts"]:
        pid = part["id"]
        pnum = part["part_number"]
        toc_items.append(f'<li class="fl-toc-part"><a href="#{pid}">{html.escape(part["title"])}</a></li>')

        p_badge = part_badges.get(pnum, f"Part {pnum}")
        part_header_html = f"""
        <section id="{pid}" class="fl-part-section fl-page-break-before">
          <div class="fl-part-banner">
            <span class="fl-part-badge">{html.escape(p_badge)}</span>
            <h1>{format_inline_md(part['title'])}</h1>
            {f'<h2 class="fl-part-subtitle">{format_inline_md(part["subtitle"])}</h2>' if part.get("subtitle") else ''}
          </div>
        </section>
        """
        body_sections.append(part_header_html)

        for ch in part["chapters"]:
            cid = ch["id"]
            cnum = ch["chapter_number"]
            toc_items.append(f'<li class="fl-toc-ch" data-toc-unit="{cid}"><a href="#{cid}">{html.escape(ch["title"])}</a></li>')

            sec_html_list = []
            for s_idx, sec in enumerate(ch["sections"], 1):
                sec_html_list.append(f"""
                <div id="{sec['id']}" class="fl-chapter-subsection">
                  <h3>{format_inline_md(sec['heading'])}</h3>
                  {render_blocks_html(sec['blocks'], pid_prefix=f"words-c{cnum}-s{s_idx}")}
                </div>
                """)

            sc_html = ""
            if ch.get("study_check"):
                sc = ch["study_check"]
                sid = sc["id"]
                snum = sc["sc_number"]
                toc_label = f"↳ Ch {snum} Study Check & Media Audit" if "Audit" in sc["title"] else f"↳ Ch {snum} Study Check"
                toc_items.append(f'<li class="fl-toc-lab"><a href="#{sid}">{html.escape(toc_label)}</a></li>')
                sc_html = f"""
                <section id="{sid}" class="fl-lab-card fl-page-break-before" data-lab-num="{snum}">
                  <div class="fl-lab-header">
                    <span class="fl-lab-badge">{html.escape(sc['badge'])}</span>
                    <h3>{format_inline_md(sc['title'])}</h3>
                  </div>
                  <div class="fl-lab-body">
                    {render_blocks_html(sc['blocks'], pid_prefix=f"words-sc{snum}")}
                  </div>
                  <div class="fl-lab-actions no-print">
                    <button type="button" class="fl-btn fl-btn-primary" data-fl-print-lab="{sid}">🖨️ Print / Save Study Check #{snum}</button>
                    <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/words#{sid}" data-share-title="{html.escape(sc['title'])} | What Does the Bible Say About Words, Truth &amp; Media?" data-share-desc="Interactive &amp; printable Sola Scriptura personal &amp; family Study Check from Foundations Library Book 7 — 100% free to use, print, and share.">{SHARE_BTN_SVG} <span>Share Study Check #{snum}</span></button>
                    <button type="button" class="fl-btn fl-btn-outline" data-fl-clear-lab="{sid}">Clear Study Check #{snum}</button>
                  </div>
                </section>
                """

            ch_intro_html = ""
            if ch.get("blocks"):
                ch_intro_html = f'<div class="fl-chapter-intro">{render_blocks_html(ch["blocks"], pid_prefix=f"words-c{cnum}")}</div>'

            feedback_html = render_unit_feedback_html(7, ch["title"], WORDS_CANONICAL_URL, cid, "chapter")
            ch_html = f"""
            <article id="{cid}" class="fl-chapter-article fl-page-break-before" data-fl-unit="{cid}" data-fl-unit-num="{cnum}" data-fl-unit-title="{html.escape(ch['title'], quote=True)}">
              <header class="fl-chapter-header">
                <h2>{format_inline_md(ch['title'])}</h2>
                {f'<p class="fl-chapter-subtitle">{format_inline_md(ch["subtitle"])}</p>' if ch.get("subtitle") else ''}
              </header>
              {ch_intro_html}
              {"".join(sec_html_list)}
              {sc_html}
              {feedback_html}
            </article>
            """
            body_sections.append(ch_html)

    if doc_data.get("further_study") and doc_data["further_study"].get("blocks"):
        toc_items.append('<li><a href="#further-study-resources">Further Study &amp; Trusted Resources</a></li>')
        fs_html = f"""
        <section id="further-study-resources" class="fl-attribution-card fl-resources-card">
          <h2>{html.escape(doc_data['further_study']['title'])}</h2>
          {render_blocks_html(doc_data['further_study']['blocks'], pid_prefix="words-fs")}
        </section>
        """
        body_sections.append(fs_html)

    if doc_data.get("attribution_notes") and doc_data["attribution_notes"].get("blocks"):
        toc_items.append('<li><a href="#scripture-attribution-notes">Scripture &amp; Attribution Notes</a></li>')
        attr_html = f"""
        <section id="scripture-attribution-notes" class="fl-attribution-card">
          <h2>{html.escape(doc_data['attribution_notes']['title'])}</h2>
          {render_blocks_html(doc_data['attribution_notes']['blocks'], pid_prefix="words-attr")}
        </section>
        """
        body_sections.append(attr_html)

    rc_toc, rc_html = render_reader_challenges_html(doc_data, "words")
    if rc_toc:
        toc_items.append(rc_toc)
        body_sections.append(rc_html)

    schema_ld = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": ["Book", "LearningResource"],
                "@id": f"{WORDS_CANONICAL_URL}#book",
                "name": "What Does the Bible Say About Words, Truth & Media?: The Tongue, Discernment & the Digital Age",
                "headline": "What Does the Bible Say About Words, Truth & Media?",
                "alternativeHeadline": doc_data["metadata"]["subtitle"],
                "author": [
                    {"@type": "Person", "name": "Rowley Shaw"},
                    {"@type": "Person", "name": "Patty Shaw"}
                ],
                "publisher": {
                    "@type": "Organization",
                    "name": "Mt. Sinai LLC",
                    "url": "https://mt-sin.ai/"
                },
                "contributor": [
                    {"@type": "Organization", "name": "Answers in Genesis"},
                    {"@type": "Person", "name": "Dr. Jason Lisle"},
                    {"@type": "Organization", "name": "Living Waters"},
                    {"@type": "Organization", "name": "Hillsdale College"},
                    {"@type": "Organization", "name": "Turning Point USA"},
                    {"@type": "Person", "name": "Nick Freitas"},
                    {"@type": "Person", "name": "Charles H. Spurgeon"},
                    {"@type": "Person", "name": "John MacArthur"},
                    {"@type": "Person", "name": "C.S. Lewis"},
                    {"@type": "Organization", "name": "Billy Graham Evangelistic Association"}
                ],
                "inLanguage": "en-US",
                "isAccessibleForFree": True,
                "url": WORDS_CANONICAL_URL,
                "sameAs": "https://mt-sin.ai/foundations/words.html",
                "educationalUse": ["Discipleship", "Family Table Study", "Biblical Discernment", "Media & AI Literacy"],
                "about": ["Biblical View of Words", "Taming the Tongue", "Gossip and Slander", "Berean Discernment", "Guarding Eyes and Screens", "AI Discernment", "Speaking Truth in Love", "Sola Scriptura"]
            },
            {
                "@type": "FAQPage",
                "@id": f"{WORDS_CANONICAL_URL}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": "Why does the Bible treat everyday words as serious moral acts?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "God spoke the universe into existence by His Word (Genesis 1:3; Psalm 33:6; John 1:1–3). Because humans bear His image, Proverbs 18:21 declares that death and life are in the power of the tongue, and Jesus warns in Matthew 12:36–37 that we will give account for every idle word on the day of judgment."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "How should Christians test breaking news, social-media outrage, and AI-generated content?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "Scripture commands believers to hear both sides before answering (Proverbs 18:13, 17), require verified witnesses (Deuteronomy 19:15), test every claim against the written Word of God like the Bereans (Acts 17:11; Isaiah 8:20; 1 John 4:1), and refuse to outsource personal conscience or Bible reading to algorithms."
                        }
                    },
                    {
                        "@type": "Question",
                        "name": "Does 'speaking the truth in love' (Ephesians 4:15) mean Christians should soften hard biblical truths?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "No. Proverbs 27:5–6 teaches that open rebuke and faithful wounds from a friend are true love, whereas flattery is deceit. Ephesians 4:15 and 1 Peter 3:15 unite unvarnished biblical truth with strength under control (meekness), pairing Proverbs 26:4–5 wisdom to refute public lies without brawling with hardened scoffers."
                        }
                    }
                ]
            }
        ]
    }

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>What Does the Bible Say About Words, Truth &amp; Media?: The Tongue, Discernment &amp; the Digital Age | Foundations Library</title>
  <meta name="description" content="What Does the Bible Say About Words, Truth &amp; Media?: The Tongue, Discernment &amp; the Digital Age by Rowley and Patty Shaw (Mt. Sinai LLC), with 9 Study Checks and the 10-Point Household Words, Truth &amp; Media Audit." />
{render_book_seo_head_tags(doc_data, WORDS_CANONICAL_URL, "What Does the Bible Say About Words, Truth &amp; Media?: The Tongue, Discernment &amp; the Digital Age", "A 3-Part, 9-Chapter Sola Scriptura guide on the Power of Words, Taming the Tongue, Rejecting Gossip and Propaganda, Guarding Screens, AI Discernment, Courageous Truth in Love, and Redeeming Speech for the Gospel.")}
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Cinzel:wght@600;700&family=Merriweather:ital,wght@0,300;0,400;0,700;0,900;1,300;1,400;1,700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
  <link rel="stylesheet" href="/foundations/fl-words.css" />{render_book_jsonld_tag(doc_data, schema_ld)}
</head>
<body data-fl-book="words" data-fl-unit-label="Chapter" data-fl-units="{total_chapters}">

  <header class="fl-topbar no-print">
    <div class="fl-topbar-row1">
      <div class="fl-brand-group">
        <a href="/foundations/" class="fl-brand-title"><span class="fl-lbl-full">🏛️ Foundations Library</span><span class="fl-lbl-short">🏛️ FL</span></a>
        <span class="fl-topbar-sep">|</span>
        {DBR_DAILY_LINK}
        <span class="fl-topbar-sep">|</span>
        <a href="/365DBR/bible.html" target="_blank" rel="noopener" class="fl-nav-link"><span class="fl-lbl-full">✝️ Multi-Translation Bible</span><span class="fl-lbl-short">✝️ Bible</span></a>
        <div id="fl-cobrand-box" class="fl-cobrand-banner"></div>
      </div>
      <div class="fl-top-actions">
        <a href="#support-fl" class="fl-btn fl-btn-support" title="Support Rowley &amp; Patty Shaw's independent writing"><span class="fl-lbl-full">❤️ Support FL 🏛️</span><span class="fl-lbl-short">❤️ FL</span></a>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" title="Freely share or co-brand this book">{SHARE_BTN_SVG} <span class="fl-lbl-full">Share</span><span class="fl-lbl-short">Share</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-all-labs" title="Print only the 9 Study Checks &amp; Household Words, Truth &amp; Media Audit"><span class="fl-lbl-full">🖨️ Print All 9 Study Checks</span><span class="fl-lbl-short">🖨️ 9 Checks</span></button>
        <button type="button" class="fl-btn fl-btn-light" data-fl-action="print-page" title="Print full book and Study Checks"><span class="fl-lbl-full">🖨️ Print</span><span class="fl-lbl-short">🖨️ Print</span></button>
      </div>
    </div>
    <div class="fl-topbar-row2">
{render_book_topbar_row2("words", book_statuses)}
    </div>
  </header>

  <div class="fl-layout">
    <aside id="toc-drawer" class="fl-sidebar no-print" aria-label="Table of Contents">
      <h3>Contents &amp; 9 Study Checks</h3>
      <ul class="fl-toc-list">
        <li><a href="#about-resource">Introduction &amp; Authority</a></li>
        {"".join(toc_items)}
      </ul>
    </aside>

    <main class="fl-main">
{render_preview_banner_html(doc_data)}      <div class="fl-hero-header">
        <h1>{html.escape(doc_data['metadata']['title'])}</h1>
        <p class="fl-hero-subtitle">{html.escape(doc_data['metadata']['subtitle'])}</p>
        <p class="fl-hero-meta">
          By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>) &bull;
          Supporting Tier 2 Witnesses: <strong>Answers in Genesis</strong>, <strong>Dr. Jason Lisle</strong>, <strong>Living Waters</strong>, <strong>Hillsdale College</strong>, <strong>Turning Point USA</strong>, <strong>Nick Freitas</strong>, <strong>C.H. Spurgeon</strong>, <strong>John MacArthur</strong>, <strong>C.S. Lewis</strong>, &amp; <strong>BGEA</strong>, with <strong>Gemini</strong>
        </p>
      </div>

      {"".join(body_sections)}

      {load_support_footer_partial()}

      <div class="print-qr">
        <div class="print-qr-item">
          <div class="print-qr-title">Foundations Library</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2F" alt="Foundations Library QR"/>
          <div class="print-qr-desc">100% free to read, print, duplicate &amp; share</div>
          <div class="print-qr-url">mt-sin.ai/fl/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Book 7 Online</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fwords" alt="Book 7 Online QR"/>
          <div class="print-qr-desc">Tap any verse online for live Hebrew/Greek interlinear</div>
          <div class="print-qr-url">mt-sin.ai/fl/words</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">365 Daily Bible Plan</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2F" alt="365DBR Daily QR"/>
          <div class="print-qr-desc">OT, NT, Psalms &amp; Proverbs (~15 min/day)</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/</div>
        </div>
        <div class="print-qr-item">
          <div class="print-qr-title">Bible &amp; Interlinear Lookup</div>
          <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2F365DBR%2Fbible.html" alt="Multi-Translation Lookup QR"/>
          <div class="print-qr-desc">Hebrew/Greek + LSB &amp; KJV side-by-side</div>
          <div class="print-qr-url">mt-sin.ai/365DBR/bible.html</div>
        </div>
      </div>
    </main>
  </div>

  <!-- Live 365DBR Scripture Reader (100% Free & Non-Commercial) -->
  <aside id="bible-drawer" aria-hidden="true" inert>
    <div class="drawer-header">
      <span id="drawer-title">Scripture Reader</span>
      <div class="drawer-actions">
        <a id="drawer-ext" href="/365DBR/bible.html" target="_blank" rel="noopener">Open Full Tab ↗</a>
        <button class="drawer-close" id="drawer-close-btn" type="button">✕ Close</button>
      </div>
    </div>
    <iframe
      id="bible-frame"
      src="about:blank"
      title="365DBR Multi-Translation Bible">
    </iframe>
  </aside>

  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""


def sync_book7_words_html(dry_run: bool = False, book_statuses: dict | None = None):
    """Compiles raw/words_manuscript.md -> data/words.json and what-does-the-bible-say-about-words.html."""
    if not WORDS_RAW_MD_PATH.exists():
        raise FileNotFoundError(f"Book 7 source manuscript not found at: {WORDS_RAW_MD_PATH}")
    raw_md = WORDS_RAW_MD_PATH.read_text(encoding="utf-8")
    words_data = preserve_book_json_fields(WORDS_JSON_OUT_PATH, parse_words_manuscript_to_json(raw_md))
    write_json_if_changed(WORDS_JSON_OUT_PATH, words_data, dry_run=dry_run)

    html_out = build_words_html(words_data, book_statuses=book_statuses)
    html_out = inject_pwa_tags(sync_support_footer_in_html(html_out))
    write_if_changed(WORDS_CANONICAL_PATH, html_out, dry_run=dry_run)


# ==============================================================================
# 8. REDIRECT STUBS, GODADDY .HTACCESS & CASE-INSENSITIVE ROUTER (CSP-SAFE)
# ==============================================================================
def make_redirect_stub(target_path: str, title_label: str) -> str:
  canonical_full = f"https://mt-sin.ai{target_path}"
  return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Redirecting to {title_label} | Foundations Library (Mt. Sinai LLC)</title>
  <link rel="canonical" href="{canonical_full}" />
  <meta name="robots" content="noindex, follow" />
  <meta http-equiv="refresh" content="0; url={target_path}" />
</head>
<body style="font-family: Georgia, serif; padding: 40px; color: #1f1b18; background: #fdfbf7;">
  <p>Redirecting to <strong>{title_label}</strong> in the Mt. Sinai LLC Foundations Library...</p>
  <p><a href="{target_path}">Click here if you are not redirected automatically.</a></p>
</body>
</html>
"""


def make_htaccess_content(book_statuses: dict | None = None) -> str:
    """Generates apps/foundations/.htaccess dynamically, excluding books in 'preview' mode."""
    st_map = book_statuses or load_book_statuses()
    book_rules = []
    for bk in FL_BOOK_REGISTRY:
        if st_map.get(bk["key"], "published") == "preview":
            continue
        slug = bk["canonical_slug"]
        slug_esc = slug.replace(".", r"\\.")
        aliases = bk["htaccess_aliases"]
        comment = bk["htaccess_comment"]
        book_rules.append(
            f"{comment}\n"
            f"RewriteCond %{{REQUEST_URI}} !^/foundations/{slug_esc}$\n"
            f"RewriteRule ^({aliases})(\\\\.html)?$ /foundations/{slug} [R=301,L,NC,QSA]\n"
        )
    rules_block = "\n".join(book_rules).rstrip()
    return (
        "# ==============================================================================\n"
        "# Foundations Library (apps/foundations/.htaccess) — Mt. Sinai LLC\n"
        "# GoDaddy / Apache Case-Insensitive Router & CSP Header Override\n"
        "# ==============================================================================\n"
        "Options -MultiViews +FollowSymLinks\n"
        "RewriteEngine On\n"
        "RewriteBase /foundations/\n\n"
        "# 0. Override Root CSP so 365DBR Iframe ('self') & Print QR Codes Load Cleanly\n"
        "<IfModule mod_headers.c>\n"
        "  Header set Content-Security-Policy \"default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: https: https://quickchart.io; frame-src 'self'; frame-ancestors 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self';\"\n"
        "</IfModule>\n\n"
        "# 0B. Never browser-cache sw.js so PWA updates propagate immediately\n"
        "<IfModule mod_headers.c>\n"
        "  <Files \"sw.js\">\n"
        "    Header set Cache-Control \"no-cache, no-store, must-revalidate\"\n"
        "    Header set Pragma \"no-cache\"\n"
        "    Header set Expires \"0\"\n"
        "  </Files>\n"
        "</IfModule>\n\n"
        "# 1. Enable Apache mod_speling if available on GoDaddy server (auto-fixes mixed case)\n"
        "<IfModule mod_speling.c>\n"
        "  CheckSpelling On\n"
        "  CheckCaseOnly On\n"
        "</IfModule>\n\n"
        f"{rules_block}\n\n"
        "# 4. Fallback Case-Normalizer for any other future Foundations Library guide\n"
        r"RewriteRule ^support(\.html)?/?$ /foundations/#support-fl [R=302,L,NC,NE]" + "\n"
        r"RewriteRule ^(coffee|support5)(\.html)?/?$ https://connect.intuit.com/portal/app/CommerceNetwork/view/scs-v1-455b9660e2924c238018ff5e2d3b67933b548fe02d4945ed9ccdb365515b6a6f28ed8416a246409d93f611b3a965160d-1?locale=EN_US&cta [R=302,L,NC,NE]" + "\n"
        r"RewriteRule ^support3(\.html)?/?$ https://connect.intuit.com/pay/PattyShaw/scs-v1-c1c2a59720144473a27aee64ff2d9701e09df4cb5801458fb017d7b16833e957f51b78ed6ca2491c8fd5923d577d212f-0?locale=EN_US&cta=saveandcopylink [R=302,L,NC,NE]" + "\n"
        r"RewriteRule ^support10(\.html)?/?$ https://connect.intuit.com/pay/PattyShaw/scs-v1-02fd4483942540d0a9766b7279d6912e6f9fcef4710e4c28a72b95be583e33f6a97dd9f96bd4431fa5640ebfc369d7bd-1?locale=EN_US&cta=saveandcopylink [R=302,L,NC,NE]" + "\n"
        r"RewriteRule ^support25(\.html)?/?$ https://connect.intuit.com/pay/PattyShaw/scs-v1-dc9f5b03e1b24c53a659e8e409a0b2e66698a1f75d024e7f88de8b15c83afbee92e8ce95daff4bbcb59c12de14a4385a-0?locale=EN_US&cta=saveandcopylink [R=302,L,NC,NE]" + "\n"
        r"RewriteRule ^support50(\.html)?/?$ https://connect.intuit.com/pay/PattyShaw/scs-v1-cc97092ddbce45b7a7bf9cdb0e07e11cb6f52f0dd12d40ae89554617e1e4a4f393af842986d94db0b6401b68127bbbeb-0?locale=EN_US&cta=saveandcopylink [R=302,L,NC,NE]" + "\n\n"
        "ErrorDocument 404 /foundations/404-case-router.html\n"
    )

def make_case_router_html(book_statuses: dict | None = None) -> str:
    st_map = book_statuses or load_book_statuses()
    li_items = [
        f'    <li><a href="/foundations/{bk["canonical_slug"]}">{bk["router_label"]}</a></li>'
        for bk in FL_BOOK_REGISTRY
        if st_map.get(bk["key"], "published") != "preview"
    ]
    li_block = "\n".join(li_items)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Routing | Foundations Library (Mt. Sinai LLC)</title>
  <meta name="robots" content="noindex, follow" />
  <link rel="stylesheet" href="/foundations/fl-core.css?v=14" />
</head>
<body data-fl-case-router="true" style="font-family: Georgia, serif; padding: 40px;">
  <h2>Mt. Sinai LLC — Foundations Library</h2>
  <p>Select a resource below:</p>
  <ul>
{li_block}
  </ul>
  <script src="/foundations/fl-core.js?v=8"></script>
</body>
</html>
"""


HUB_CARD_TEMPLATES = {
    "god": """      <!-- Book 1 Card -->
      <article class="book-card" data-fl-book-card="god" data-fl-units="8" data-fl-unit-label="Day">
        <div>
          <span class="book-badge">Foundations Book 1</span>
          <h2>What Does the Bible Say About God?</h2>
          <p class="book-card-sub">What We Know About God — Foundational Facts, Biblically Backed</p>
          <p>
            A concise, bedrock reference establishing who God is, why He created us with free will, how our rebellion at the Fall placed creation under entropy and decay, and how Jesus Christ—the Eternal Living Word and Last Adam—accomplished our redemption.
          </p>
          <ul class="book-features">
            <li><strong>4 Core Sections:</strong> About God, About Us, About the Bible &amp; Our History, and About Redemption.</li>
            <li><strong>Observational Science &amp; Genesis:</strong> Literal 6-day creation, genetic entropy, the global Flood, and one human race from Adam and Noah.</li>
            <li><strong>Instant Interlinear Verification:</strong> Every foundational fact is backed by direct, clickable Scripture citations.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=GEN&chapter=1&verse=1&fullverse=1">Gen 1:1</a>
            <a href="/365DBR/bible.html?book=JHN&chapter=1&verse=1&fullverse=1">John 1:1–3</a>
            <a href="/365DBR/bible.html?book=2TI&chapter=3&verse=16&fullverse=1">2 Tim 3:16–17</a>
            <a href="/365DBR/bible.html?book=ROM&chapter=5&verse=12&fullverse=1">Rom 5:12</a>
            <a href="/365DBR/bible.html?book=EPH&chapter=2&verse=8&fullverse=1">Eph 2:8–9</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-god.html" class="fl-btn fl-btn-primary">📖 Read Book 1: What We Know About God</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/god" data-share-title="Book 1: What Does the Bible Say About God? (What We Know About God)" data-share-desc="A concise Sola Scriptura reference establishing who God is, why He created us, and how Jesus Christ accomplished our redemption — 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 1</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 1</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fgod" alt="Book 1 Online QR"/>
            <div class="print-qr-desc">Scan to read online &amp; tap any verse for live Hebrew/Greek interlinear</div>
            <div class="print-qr-url">mt-sin.ai/fl/god</div>
          </div>
        </div>
      </article>""",
    "edu": """      <!-- Book 2 Card -->
      <article class="book-card" data-fl-book-card="edu" data-fl-units="8" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 2</span>
          <h2>What Does the Bible Say About Education?</h2>
          <p class="book-card-sub">Foundational Truths, Biblically Backed</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), attributing <strong>Ken Ham</strong>, <strong>Patricia Engler</strong>, and <strong>Answers in Genesis (AiG)</strong>. Exposes the "Concordance Trap" and the myth of secular neutrality while passing the baton from Parent-Led mandate (Part I) to Student-Owned tactical survival (Part II).
          </p>
          <ul class="book-features">
            <li><strong>2 Parts, 8 Chapters &amp; 8 Printable Labs:</strong> Includes interactive browser-saved family worksheets and single-lab printing.</li>
            <li><strong>K–12 Worldview Hour Audit Calculator:</strong> Compare 12,000+ secular classroom hours against daily personal &amp; family Bible study.</li>
            <li><strong>Babylon Survival Toolkit:</strong> Daniel &amp; Joseph blueprint, the 3 E's, 7 Checks of Critical Thinking, and answering exams without lying.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=PRO&chapter=19&verse=27&fullverse=1">Prov 19:27</a>
            <a href="/365DBR/bible.html?book=PRO&chapter=1&verse=7&fullverse=1">Prov 1:7</a>
            <a href="/365DBR/bible.html?book=DEU&chapter=6&verse=6&fullverse=1">Deut 6:6–9</a>
            <a href="/365DBR/bible.html?book=LUK&chapter=6&verse=40&fullverse=1">Luke 6:40</a>
            <a href="/365DBR/bible.html?book=DAN&chapter=1&verse=8&fullverse=1">Dan 1:8</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-education.html" class="fl-btn fl-btn-primary">📖 Read Book 2: Biblical Education Guide</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/edu" data-share-title="Book 2: What Does the Bible Say About Education? (Foundational Truths for Parents &amp; Students)" data-share-desc="Exposes the Concordance Trap and secular neutrality myth with 8 printable family &amp; student labs and the K–12 Worldview Hour Calculator — 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 2</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 2</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fedu" alt="Book 2 Online QR"/>
            <div class="print-qr-desc">Scan for interactive family labs, K–12 hour calculator &amp; directory</div>
            <div class="print-qr-url">mt-sin.ai/fl/edu</div>
          </div>
        </div>
      </article>""",
    "gov": """      <!-- Book 3 Card -->
      <article class="book-card" data-fl-book-card="gov" data-fl-units="14" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 3</span>
          <h2>What Does the Bible Say About Government?</h2>
          <p class="book-card-sub">Law, Liberty &amp; God's Word</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), attributing <strong>Nick Freitas</strong>, <strong>Ken Ham</strong>, <strong>Patricia Engler</strong>, <strong>Dr. Nathaniel Jeanson</strong> &amp; <strong>Answers in Genesis (AiG)</strong>, and <strong>Hillsdale College</strong>. Establishes God's ordained boundaries for Family, Church, and State while contrasting Biblical &amp; Constitutional Law against Marxism, Socialism, and Sharia Law.
          </p>
          <ul class="book-features">
            <li><strong>4 Parts, 14 Chapters &amp; 14 Printable Labs:</strong> Covers the Noahic Sword, Three Jurisdictions, Righteous Defiance, Honest Money, and America's Founding.</li>
            <li><strong>Constitutional Republic vs. Mob Rule:</strong> Traces the three branches of government and Bill of Rights directly to Isaiah 33:22, Deuteronomy 1 &amp; 17, and Genesis 1:27.</li>
            <li><strong>Platforms vs. People Audit:</strong> Evaluates globalism from Babel to modern political platforms under the uncompromising standard of Scripture.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=GEN&chapter=9&verse=6&fullverse=1">Gen 9:6</a>
            <a href="/365DBR/bible.html?book=ROM&chapter=13&verse=1&fullverse=1">Rom 13:1–4</a>
            <a href="/365DBR/bible.html?book=ACT&chapter=5&verse=29&fullverse=1">Acts 5:29</a>
            <a href="/365DBR/bible.html?book=ISA&chapter=33&verse=22&fullverse=1">Isa 33:22</a>
            <a href="/365DBR/bible.html?book=PSA&chapter=146&verse=3&fullverse=1">Ps 146:3</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-government.html" class="fl-btn fl-btn-primary">📖 Read Book 3: Biblical Government Guide</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/gov" data-share-title="Book 3: What Does the Bible Say About Government? (Law, Liberty &amp; God's Word)" data-share-desc="4 Parts, 14 Chapters &amp; 14 printable family study labs on Civil Authority, the Three Jurisdictions, True Law, and America's Constitutional Republic — 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 3</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 3</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fgov" alt="Book 3 Online QR"/>
            <div class="print-qr-desc">Scan for 14 chapters &amp; printable family study labs on Biblical Government</div>
            <div class="print-qr-url">mt-sin.ai/fl/gov</div>
          </div>
        </div>
      </article>""",
    "love": """      <!-- Book 4 Card -->
      <article class="book-card" data-fl-book-card="love" data-fl-units="12" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 4</span>
          <h2>What Does the Bible Say About Love?</h2>
          <p class="book-card-sub">Foundational Truths on True Devotion, Relationships &amp; Testing Counterfeits</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), attributing <strong>Dr. Voddie Baucham Jr.</strong>, <strong>Ken Ham &amp; Answers in Genesis</strong>, <strong>Ray Comfort</strong>, <strong>Dr. John MacArthur</strong>, <strong>Rosaria Butterfield</strong>, <strong>Allie Beth Stuckey</strong>, <strong>Paul Washer</strong>, and <strong>Nick Freitas</strong>. Reclaims God's definition of love from cultural counterfeits, flattery, and spineless niceness.
          </p>
          <ul class="book-features">
            <li><strong>4 Parts, 12 Chapters &amp; 12 Printable Heart Checks:</strong> Grounds love in the Triune Creator, the Cross, daily self-denial, and unvarnished truth.</li>
            <li><strong>Designed Relationships &amp; Protecting the Vulnerable:</strong> Covers biblical courtship, one-team covenant marriage, life in the womb, family mercy, and church accountability.</li>
            <li><strong>Interactive 1 Corinthians 13 Love Audit:</strong> Browser-saved and printable 7-point diagnostic testing patience, truth over flattery, and holy hatred of evil.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=1JN&chapter=4&verse=8&fullverse=1">1 John 4:8–10</a>
            <a href="/365DBR/bible.html?book=JHN&chapter=14&verse=15&fullverse=1">John 14:15</a>
            <a href="/365DBR/bible.html?book=1CO&chapter=13&verse=4&fullverse=1">1 Cor 13:4–7</a>
            <a href="/365DBR/bible.html?book=EPH&chapter=5&verse=25&fullverse=1">Eph 5:25</a>
            <a href="/365DBR/bible.html?book=ROM&chapter=8&verse=38&fullverse=1">Rom 8:38–39</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-love.html" class="fl-btn fl-btn-primary">📖 Read Book 4: Biblical Love Guide</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/love" data-share-title="Book 4: What Does the Bible Say About Love? (Foundational Truths, Biblically Backed)" data-share-desc="4 Parts, 12 Chapters, 12 Personal &amp; Family Heart Checks &amp; the 1 Corinthians 13 Love Audit — testing cultural counterfeits against the infallible Word of God. 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 4</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 4</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Flove" alt="Book 4 Online QR"/>
            <div class="print-qr-desc">Scan for 12 Heart Checks &amp; the interactive 1 Corinthians 13 Love Audit</div>
            <div class="print-qr-url">mt-sin.ai/fl/love</div>
          </div>
        </div>
      </article>""",
    "church": """      <!-- Book 5 Card -->
      <article class="book-card" data-fl-book-card="church" data-fl-units="11" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 5</span>
          <h2>What Does the Bible Say About the Church?</h2>
          <p class="book-card-sub">Foundational Facts, Biblically Backed</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), attributing <strong>Ken Ham &amp; Answers in Genesis</strong>, <strong>Dr. John MacArthur</strong>, <strong>Dr. Voddie Baucham Jr.</strong>, <strong>Paul Washer</strong>, <strong>Ray Comfort</strong>, <strong>Justin Peters</strong>, <strong>Rosaria Butterfield</strong>, and <strong>Nick Freitas</strong>. Measures modern church traditions, offices, worship, and cults directly against the Maker's blueprint.
          </p>
          <ul class="book-features">
            <li><strong>4 Parts, 11 Chapters &amp; 11 Printable Study Checks:</strong> Unpacks Christ's called-out assembly, the top-to-bottom torn temple curtain, and local covenant commitment.</li>
            <li><strong>Biblical Leadership, Ordinances &amp; Reverent Worship:</strong> Covers qualified male elders, tested deacons, believer's immersion, the Lord's Supper, and Word-regulated worship over stage gimmicks.</li>
            <li><strong>Instant Cult Diagnostic &amp; 10-Point Church Health Audit:</strong> Exposes any group placing a human gatekeeper between you and the Bible, paired with an interactive checklist for families and elders.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=MAT&chapter=16&verse=18&fullverse=1">Matt 16:18</a>
            <a href="/365DBR/bible.html?book=MAT&chapter=27&verse=51&fullverse=1">Matt 27:51</a>
            <a href="/365DBR/bible.html?book=1TI&chapter=3&verse=15&fullverse=1">1 Tim 3:15</a>
            <a href="/365DBR/bible.html?book=ACT&chapter=2&verse=42&fullverse=1">Acts 2:42</a>
            <a href="/365DBR/bible.html?book=ACT&chapter=20&verse=28&fullverse=1">Acts 20:28–31</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-the-church.html" class="fl-btn fl-btn-primary">📖 Read Book 5: Biblical Church Guide</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/church" data-share-title="Book 5: What Does the Bible Say About the Church? (Foundational Facts, Biblically Backed)" data-share-desc="4 Parts, 11 Chapters, 11 Study Checks &amp; the 10-Point Biblical Church Health Audit — testing local churches, offices, ordinances, worship, and cults against the infallible Word of God. 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 5</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 5</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fchurch" alt="Book 5 Online QR"/>
            <div class="print-qr-desc">Scan for 11 Study Checks &amp; the 10-Point Biblical Church Health Audit</div>
            <div class="print-qr-url">mt-sin.ai/fl/church</div>
          </div>
        </div>
      </article>""",
    "time": """      <!-- Book 6 Card -->
      <article class="book-card" data-fl-book-card="time" data-fl-units="11" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 6</span>
          <h2>What Does the Bible Say About Time?</h2>
          <p class="book-card-sub">Work, Play &amp; Eternity</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), attributing <strong>Dr. Terry Mortenson</strong>, <strong>Dr. Steven Boyd</strong>, <strong>Ken Ham &amp; Answers in Genesis</strong>, and <strong>Charlie Kirk</strong>. Anchors our daily clock in the Eternal Creator, literal six-day Creation, redeeming present opportunities, diligent work, true rest in Christ, wholesome celebration, and eternity.
          </p>
          <ul class="book-features">
            <li><strong>4 Parts, 11 Chapters &amp; 11 Printable Study Checks:</strong> Exposes secular deep-time myths (2 Peter 3:8 in context) while teaching households to number their days and redeem every open window.</li>
            <li><strong>Work, Rest &amp; Wholesome Play:</strong> Covers Edenic diligence unto Christ, freeing rest from Pharisaic loopholes and phone addiction, and joyful celebration without digital slavery.</li>
            <li><strong>10-Point Weekly Time &amp; Household Rhythm Audit:</strong> Interactive, browser-saved checklist aligning weekly schedules with Christ's Bema seat and the New Creation.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=PSA&chapter=90&verse=2&fullverse=1">Ps 90:2</a>
            <a href="/365DBR/bible.html?book=GEN&chapter=1&verse=1&fullverse=1">Gen 1:1–5</a>
            <a href="/365DBR/bible.html?book=EPH&chapter=5&verse=15&fullverse=1">Eph 5:15–16</a>
            <a href="/365DBR/bible.html?book=COL&chapter=3&verse=23&fullverse=1">Col 3:23</a>
            <a href="/365DBR/bible.html?book=GAL&chapter=4&verse=4&fullverse=1">Gal 4:4</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-time.html" class="fl-btn fl-btn-primary">📖 Read Book 6: Biblical Time Guide</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/time" data-share-title="Book 6: What Does the Bible Say About Time? (Work, Play &amp; Eternity)" data-share-desc="4 Parts, 11 Chapters, 11 Study Checks &amp; the 10-Point Weekly Time &amp; Household Rhythm Audit — covering God's Eternity, Redeeming Today, Work, Rest &amp; Play, and Our Eternal Future. 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 6</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 6</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Ftime" alt="Book 6 Online QR"/>
            <div class="print-qr-desc">Scan for 11 Study Checks &amp; the 10-Point Weekly Time &amp; Rhythm Audit</div>
            <div class="print-qr-url">mt-sin.ai/fl/time</div>
          </div>
        </div>
      </article>""",
    "words": """      <!-- Book 7 Card -->
      <article class="book-card" data-fl-book-card="words" data-fl-units="9" data-fl-unit-label="Chapter">
        <div>
          <span class="book-badge">Foundations Book 7</span>
          <h2>What Does the Bible Say About Words, Truth &amp; Media?</h2>
          <p class="book-card-sub">The Tongue, Discernment &amp; the Digital Age</p>
          <p>
            By <strong>Rowley and Patty Shaw</strong> (<em>Mt. Sinai LLC</em>), with Tier 2 supporting resources including <strong>Answers in Genesis</strong>, <strong>Dr. Jason Lisle</strong>, <strong>Living Waters</strong>, <strong>Hillsdale College</strong>, <strong>Turning Point USA</strong>, and <strong>C.H. Spurgeon</strong>. Equips families to master the tongue, reject gossip and propaganda, guard eyes and screens, test AI claims, and redeem modern media for the Gospel.
          </p>
          <ul class="book-features">
            <li><strong>3 Parts, 9 Chapters &amp; 9 Printable Study Checks:</strong> Grounds speech in Genesis 1 and John 1, exposes Satan's Eden disinformation playbook, and applies the Ninth Commandment to rumors and online mobs.</li>
            <li><strong>Berean News Filter, Screen Guardrails &amp; AI Discernment:</strong> Tests breaking headlines, outrage algorithms, deepfakes, and chatbots under sole biblical authority without outsourcing conscience.</li>
            <li><strong>10-Point Household Words, Truth &amp; Media Audit:</strong> Interactive, browser-saved checklist aligning family speech, screens, and courage in love with the unstoppable Gospel of Christ.</li>
          </ul>
          <div class="book-refs refs">
            <strong class="web-only">Key Anchors (Click to Preview):</strong><strong class="print-only">Key Scripture Anchors:</strong>
            <a href="/365DBR/bible.html?book=JHN&chapter=1&verse=1-3&fullverse=1">John 1:1–3</a>
            <a href="/365DBR/bible.html?book=PRO&chapter=18&verse=21&fullverse=1">Prov 18:21</a>
            <a href="/365DBR/bible.html?book=JAS&chapter=3&verse=5-10&fullverse=1">Jas 3:5–10</a>
            <a href="/365DBR/bible.html?book=ACT&chapter=17&verse=11&fullverse=1">Acts 17:11</a>
            <a href="/365DBR/bible.html?book=EPH&chapter=4&verse=15&fullverse=1">Eph 4:15</a>
          </div>
        </div>
        <div class="book-actions no-print" style="display:flex;gap:8px;flex-wrap:wrap;">
          <a href="/foundations/what-does-the-bible-say-about-words.html" class="fl-btn fl-btn-primary">📖 Read Book 7: Words, Truth &amp; Media</a>
          <button type="button" class="fl-btn fl-btn-light" data-fl-action="share-page" data-share-url="https://mt-sin.ai/fl/words" data-share-title="Book 7: What Does the Bible Say About Words, Truth &amp; Media? (The Tongue, Discernment &amp; the Digital Age)" data-share-desc="3 Parts, 9 Chapters, 9 Study Checks &amp; the 10-Point Household Words, Truth &amp; Media Audit — covering taming the tongue, rejecting gossip and propaganda, guarding screens, AI discernment, and proclaiming the Gospel. 100% free to read, print &amp; share."><svg class="fl-icon-svg" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg> <span>Share Book 7</span></button>
        </div>
        <div class="card-print-qr print-only">
          <div class="print-qr-item">
            <div class="print-qr-title">Read Book 7</div>
            <img src="https://quickchart.io/qr?format=svg&margin=1&size=120&text=https%3A%2F%2Fmt-sin.ai%2Ffl%2Fwords" alt="Book 7 Online QR"/>
            <div class="print-qr-desc">Scan for 9 Study Checks &amp; the 10-Point Household Words &amp; Media Audit</div>
            <div class="print-qr-url">mt-sin.ai/fl/words</div>
          </div>
        </div>
      </article>""",
}


def sync_sibling_book_topbars(
    dry_run: bool = False,
    book_statuses: dict | None = None,
    skip_keys: set | None = None,
):
    """Idempotently syncs `.fl-topbar-row2` on existing canonical book HTMLs not recompiled in this run."""
    st_map = book_statuses or load_book_statuses()
    skipped = skip_keys or set()
    row2_open = '<div class="fl-topbar-row2">'
    after_row2 = "</header>"
    for bk in FL_BOOK_REGISTRY:
        bkey = bk["key"]
        if bkey in skipped:
            continue
        cpath = bk["canonical_path"]
        if not cpath.exists():
            continue
        content = cpath.read_text(encoding="utf-8")
        r2_idx = content.find(row2_open)
        hdr_end = content.find(after_row2, r2_idx) if r2_idx != -1 else -1
        if r2_idx != -1 and hdr_end != -1:
            new_row2 = f'{row2_open}\n{render_book_topbar_row2(bkey, st_map)}\n    </div>\n  '
            updated = content[:r2_idx] + new_row2 + content[hdr_end:]
            write_if_changed(cpath, updated, dry_run=dry_run)


def sync_hub_index(dry_run: bool = False, book_statuses: dict | None = None):
    """Idempotently syncs `apps/foundations/index.html` cards and topbar links, excluding 'preview' books."""
    if not HUB_INDEX_PATH.exists():
        return
    st_map = book_statuses or load_book_statuses()
    hub_content = HUB_INDEX_PATH.read_text(encoding="utf-8")
    hub_content = re.sub(
        r'<a href="/365DBR/" target="_blank" rel="noopener" class="fl-dbr-link">.*?</a>',
        DBR_DAILY_LINK,
        hub_content,
        count=1,
        flags=re.S,
    )

    # 1. Sync .fl-topbar-row2 published links
    row2_open = '<div class="fl-topbar-row2">'
    after_row2 = "</header>"
    r2_idx = hub_content.find(row2_open)
    hdr_end = hub_content.find(after_row2, r2_idx) if r2_idx != -1 else -1
    if r2_idx != -1 and hdr_end != -1:
        nav_parts = []
        for bk in FL_BOOK_REGISTRY:
            if st_map.get(bk["key"], "published") == "preview":
                continue
            if nav_parts:
                nav_parts.append('      <span class="fl-topbar-sep">|</span>')
            nav_parts.append(
                f'      <a href="/foundations/{bk["canonical_slug"]}" class="fl-nav-link"><span class="fl-lbl-full">{bk["hub_full"]}</span><span class="fl-lbl-short">{bk["hub_short"]}</span></a>'
            )
        new_row2 = f'{row2_open}\n{chr(10).join(nav_parts)}\n    </div>\n  '
        hub_content = hub_content[:r2_idx] + new_row2 + hub_content[hdr_end:]

    # 2. Sync .hub-grid published book cards (round-trip safe)
    grid_open = '<div class="hub-grid">'
    after_grid = '<section id="fl-study-backup"'
    g_idx = hub_content.find(grid_open)
    backup_idx = hub_content.find(after_grid, g_idx) if g_idx != -1 else -1
    if g_idx != -1 and backup_idx != -1:
        published_cards = [
            HUB_CARD_TEMPLATES[bk["key"]]
            for bk in FL_BOOK_REGISTRY
            if st_map.get(bk["key"], "published") != "preview" and bk["key"] in HUB_CARD_TEMPLATES
        ]
        cards_joined = "\n\n".join(published_cards)
        new_grid = f"{grid_open}\n{cards_joined}\n    </div>\n\n    "
        hub_content = hub_content[:g_idx] + new_grid + hub_content[backup_idx:]

    hub_content = re.sub(r"/foundations/fl-core\.css\?v=\d+", "/foundations/fl-core.css?v=14", hub_content)
    hub_content = re.sub(r"/foundations/fl-core\.js\?v=\d+", "/foundations/fl-core.js?v=8", hub_content)
    hub_content = inject_pwa_tags(sync_support_footer_in_html(hub_content))
    write_if_changed(HUB_INDEX_PATH, hub_content, dry_run=dry_run)


# ==============================================================================
# 8B. PWA MANIFEST, SERVICE WORKER & HTML TAG INJECTION
# ==============================================================================
PWA_HEAD_TAGS = """  <meta name="theme-color" content="#7a2020" />
  <meta name="apple-mobile-web-app-title" content="Foundations" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <link rel="manifest" href="/foundations/manifest.webmanifest" />
  <link rel="icon" type="image/svg+xml" href="/foundations/icons/favicon.svg" />
  <link rel="icon" type="image/png" sizes="32x32" href="/foundations/icons/favicon-32.png" />
  <link rel="icon" type="image/png" sizes="16x16" href="/foundations/icons/favicon-16.png" />
  <link rel="apple-touch-icon" sizes="180x180" href="/foundations/icons/apple-touch-icon.png" />"""

PWA_SCRIPT_TAG = '  <script src="/foundations/fl-pwa.js"></script>'
TTS_SCRIPT_TAG = '  <script type="module" src="/foundations/fl-tts.js?v=11"></script>'

def inject_pwa_tags(html_text: str) -> str:
    """Idempotently injects PWA manifest, icons, CSP-safe SW loader, and book TTS module into HTML."""
    if 'rel="manifest"' not in html_text and "</head>" in html_text:
        html_text = html_text.replace("</head>", PWA_HEAD_TAGS + "\n</head>", 1)
    if 'data-fl-book="' in html_text and "</body>" in html_text:
        if '/foundations/fl-tts.js' in html_text:
            html_text = re.sub(r"/foundations/fl-tts\.js(?:\?v=\d+)?", "/foundations/fl-tts.js?v=11", html_text)
        else:
            html_text = html_text.replace("</body>", TTS_SCRIPT_TAG + "\n</body>", 1)
    if '/foundations/fl-pwa.js' not in html_text and "</body>" in html_text:
        html_text = html_text.replace("</body>", PWA_SCRIPT_TAG + "\n</body>", 1)
    return html_text

# Lie-fi helper plus Foundations fetch routes. CACHE_NAME, DATA_CACHE, and CORE_ASSETS
# are declared by render_fl_sw_js before this body is concatenated.
FL_SW_BODY = r"""function canonicalHtmlKey(pathname) {
  if (pathname === "/foundations/" || pathname === "/foundations/index.html") return "/foundations/index.html";
  if (pathname === "/365DBR/bible.html") return "/365DBR/bible.html";
  if (pathname === "/365DBR/" || pathname === "/365DBR/index.html") return "/365DBR/index.html";
  return pathname;
}

function canonicalRequestKey(request) {
  const url = new URL(request.url);
  if (url.pathname.startsWith("/365DBR/data/")) return url.origin + url.pathname;
  return url.origin + canonicalHtmlKey(url.pathname);
}

function offlineFallbackResponse() {
  return new Response("Offline", {
    status: 503,
    statusText: "Offline",
    headers: { "Content-Type": "text/plain" }
  });
}

async function matchStored(request, cacheName, cacheKey) {
  const direct = await caches.match(request);
  if (direct) return direct;
  const cache = await caches.open(cacheName);
  const exact = await cache.match(cacheKey);
  if (exact) return exact;
  const byReq = await cache.match(request);
  if (byReq) return byReq;
  return (await cache.match(cacheKey, { ignoreSearch: true })) || null;
}

function requestBypassesDataCache(request) {
  if (request.cache === "reload") return true;
  try {
    return request.headers.get("X-Force-Refresh") === "1";
  } catch (_) {
    return false;
  }
}

async function storeNetworkResponse(cacheName, request, cacheKey, res) {
  const cache = await caches.open(cacheName);
  await cache.put(cacheKey, res.clone());
  const reqUrl = new URL(request.url);
  const bare = reqUrl.origin + reqUrl.pathname;
  if (bare !== cacheKey && !reqUrl.pathname.startsWith("/365DBR/data/")) {
    await cache.put(bare, res.clone());
  }
}

// Lie-fi: a cached copy is served at 2.5s while a slow 200 still updates cacheName.
// A cold miss is never aborted; the caller waits for the network or the 503 fallback.
// A /365DBR/data/ retry (cache "reload" or X-Force-Refresh: 1) skips Cache Storage
// and the timeout race, then overwrites that one dbr-data-v1 entry on HTTP 200.
function networkFirstWithTimeout(event, request, cacheName, timeoutMs = 2500) {
  const cacheKey = canonicalRequestKey(request);
  if (cacheName === DATA_CACHE && requestBypassesDataCache(request)) {
    event.respondWith((async () => {
      try {
        const res = await fetch(request, { cache: "reload" });
        if (res && res.ok) {
          await storeNetworkResponse(cacheName, request, cacheKey, res);
          return res;
        }
        if (res && res.status === 304) {
          const cached304 = await matchStored(request, cacheName, cacheKey);
          if (cached304) return cached304;
        }
        return res;
      } catch (_) {
        return offlineFallbackResponse();
      }
    })());
    return;
  }

  const networkPromise = fetch(request, {
    cache: request.cache === "reload" ? "reload" : "no-cache"
  }).then(async (res) => {
    if (res && res.ok) {
      await storeNetworkResponse(cacheName, request, cacheKey, res);
      return res;
    }
    // 304 has an empty body. Never store it over the permanent entry.
    if (res && res.status === 304) {
      const cached304 = await matchStored(request, cacheName, cacheKey);
      if (cached304) return cached304;
    }
    return res;
  });
  networkPromise.catch(() => {});

  event.respondWith((async () => {
    const cached = await matchStored(request, cacheName, cacheKey);
    if (!cached) {
      try {
        return await networkPromise;
      } catch (_) {
        return offlineFallbackResponse();
      }
    }

    let timer = 0;
    const timeoutPromise = new Promise((resolve) => {
      timer = setTimeout(() => resolve({ timedOut: true }), timeoutMs);
    });
    let raced;
    try {
      raced = await Promise.race([
        networkPromise.then(
          (res) => ({ timedOut: false, res }),
          (err) => ({ timedOut: false, err })
        ),
        timeoutPromise
      ]);
    } finally {
      clearTimeout(timer);
    }

    if (raced.timedOut) {
      event.waitUntil(networkPromise.catch(() => {}));
      const headers = new Headers();
      const type = cached.headers.get("Content-Type");
      if (type) headers.set("Content-Type", type);
      headers.set("X-SW-Fallback", "timeout");
      return new Response(cached.clone().body, {
        status: cached.status,
        statusText: cached.statusText,
        headers
      });
    }
    if (raced.err) return cached;
    return raced.res;
  })());
}

self.addEventListener('install', (event) => {
  const manifestUrl = '/foundations/manifest.webmanifest';
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => {
      const precache = CORE_ASSETS.filter((path) => path !== manifestUrl);
      return cache.addAll(precache.map((path) => new Request(path, { cache: 'reload' }))).then(() =>
        fetch(manifestUrl, { cache: 'reload' }).then((res) => {
          if (!res.ok) throw new Error('manifest fetch failed');
          return cache.put(manifestUrl, res);
        })
      );
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k.startsWith('fl-v-') && k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET') return;
  if (url.origin !== self.location.origin) return;

  // mts-tts-v1 manages its own CacheStorage. Do not intercept voice files.
  if (url.pathname.startsWith('/tts/') || url.pathname.startsWith('/mtsinai/tts/')) return;

  // Lie-fi failover for /365DBR/data/ only.
  // dbr-data-v1 stays permanent: one entry is replaced in place, never the whole cache.
  // cache:"no-cache" sends If-None-Match / If-Modified-Since. A page retry with
  // cache:"reload" stays reload so a stale Cache API entry cannot answer it.
  if (url.pathname.startsWith('/365DBR/data/')) {
    networkFirstWithTimeout(event, event.request, DATA_CACHE, 2500);
    return;
  }

  // Reader shell and other 365DBR routes stay pass-through.
  if (url.pathname.startsWith('/365DBR/')) return;

  const isHtml = event.request.mode === 'navigate' || url.pathname.endsWith('.html') || url.pathname === '/foundations/';
  // Chrome bakes manifest orientation into the installed app. Apache caches this
  // file for an hour, and a normal addAll/cache-first fetch can keep portrait-primary.
  const isManifest = url.pathname === '/foundations/manifest.webmanifest';

  if (isManifest) {
    event.respondWith(
      fetch(event.request, { cache: 'reload' })
        .then((res) => {
          if (!res.ok) return res;
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          return res;
        })
        .catch(() => caches.match('/foundations/manifest.webmanifest'))
    );
    return;
  }

  if (isHtml) {
    networkFirstWithTimeout(event, event.request, CACHE_NAME, 2500);
    return;
  }

  // Query-stamped shell files. A normal cache-first hit would keep the previous
  // fl-tts.js / fl-core.css after an upload until the ?v= stamp changes.
  const isStampedCore = url.pathname === '/foundations/fl-core.css' || url.pathname === '/foundations/fl-tts.js';
  if (isStampedCore) {
    event.respondWith(
      fetch(event.request, { cache: 'reload' })
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
          }
          return res;
        })
        .catch(() => caches.match(event.request).then((hit) => hit || offlineFallbackResponse()))
    );
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      if (cached) return cached;
      return fetch(event.request).then((res) => {
        const copy = res.clone();
        caches.open(CACHE_NAME).then((cache) => cache.put(event.request, copy));
        return res;
      });
    })
  );
});
"""


def render_fl_pwa_js(html_assets: list[str]) -> str:
    """Copy the shared offline-pack engine from dbr-pwa.js and list published FL pages."""
    src_path = BASE_DIR.parent / "365DBR" / "dbr-pwa.js"
    src = src_path.read_text(encoding="utf-8")
    marker = "const MTS_PROMPT_KEY"
    start = src.find(marker)
    if start < 0:
        raise RuntimeError(f"offline pack engine missing from {src_path}")
    engine = src[start:]
    pages = ",\n".join(f"  '{asset}'" for asset in html_assets)
    old_call = "mountOfflinePack({ pages: [] });"
    new_call = "mountOfflinePack({ pages: [\n" + pages + "\n] });"
    if old_call not in engine:
        raise RuntimeError("offline pack mount call missing from dbr-pwa.js")
    engine = engine.replace(old_call, new_call, 1)
    return (
        "if ('serviceWorker' in navigator) {\n"
        "  window.addEventListener('load', () => {\n"
        "    navigator.serviceWorker.register('/foundations/sw.js', { scope: '/foundations/' });\n"
        "  });\n"
        "}\n\n"
        + engine
    )


def sync_pwa_assets(dry_run: bool = False, book_statuses: dict | None = None):
    """Generates manifest.webmanifest, fl-pwa.js, and dynamic date-time-seeded sw.js (excluding preview books)."""
    st_map = book_statuses or load_book_statuses()
    manifest_obj = {
        "name": "Foundations Library",
        "short_name": "Foundations",
        "start_url": "/foundations/index.html",
        "scope": "/foundations/",
        "display": "standalone",
        "orientation": "any",
        "background_color": "#7a2020",
        "theme_color": "#7a2020",
        "icons": [
            {"src": "/foundations/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "/foundations/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    write_if_changed(BASE_DIR / "manifest.webmanifest", json.dumps(manifest_obj, indent=2) + "\n", dry_run=dry_run)

    published_html_assets = [
        f"/foundations/{bk['canonical_slug']}"
        for bk in FL_BOOK_REGISTRY
        if st_map.get(bk["key"], "published") != "preview"
    ]
    published_css_assets = [
        bk["css_asset"]
        for bk in FL_BOOK_REGISTRY
        if st_map.get(bk["key"], "published") != "preview"
    ]
    core_assets_list = (
        ["/foundations/index.html"]
        + published_html_assets
        + ["/foundations/fl-core.css?v=14"]
        + published_css_assets
        + [
            "/foundations/fl-core.js?v=8",
            "/foundations/fl-tts.js?v=11",
            "/foundations/fl-pwa.js",
            "/foundations/manifest.webmanifest",
            "/foundations/icons/icon-192.png",
            "/foundations/icons/icon-512.png",
            "/foundations/icons/apple-touch-icon.png",
            "/foundations/icons/favicon.svg",
        ]
    )
    core_assets_formatted = ",\n".join(f"  '{asset}'" for asset in core_assets_list)

    pwa_js = render_fl_pwa_js(["/foundations/index.html", *published_html_assets])
    write_if_changed(BASE_DIR / "fl-pwa.js", pwa_js, dry_run=dry_run)

    build_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed_ns = time.time_ns()
    cache_name = f"fl-v-{build_ts}"
    sw_js = (
        f"const CACHE_NAME = '{cache_name}'; // seed_ns={seed_ns}\n"
        "const DATA_CACHE = 'dbr-data-v1';\n"
        "const CORE_ASSETS = [\n"
        f"{core_assets_formatted}\n"
        "];\n\n"
        + FL_SW_BODY
    )
    write_if_changed(BASE_DIR / "sw.js", sw_js, dry_run=dry_run)

# ==============================================================================
# 9. MAIN EXECUTION PIPELINE
# ==============================================================================

MTSINAI_HTACCESS_PATH = BASE_DIR.parent / "mtsinai" / ".htaccess"
MONOREPO_HTACCESS_PATH = BASE_DIR.parent.parent / ".htaccess"
MTSINAI_SITEMAP_PATH = BASE_DIR.parent / "mtsinai" / "sitemap.xml"
MONOREPO_SITEMAP_PATH = BASE_DIR.parent.parent / "sitemap.xml"

SITEMAP_EXCLUDED_LOCS = {
    "https://mt-sin.ai/fl",
    "https://mt-sin.ai/fl/",
    "https://mt-sin.ai/fl/god",
    "https://mt-sin.ai/fl/edu",
    "https://mt-sin.ai/fl/gov",
    "https://mt-sin.ai/fl/love",
    "https://mt-sin.ai/fl/church",
    "https://mt-sin.ai/fl/time",
    "https://mt-sin.ai/fl/words",
    "https://mt-sin.ai/foundations/index.html",
    "https://mt-sin.ai/foundations/god.html",
    "https://mt-sin.ai/foundations/education.html",
    "https://mt-sin.ai/foundations/government.html",
    "https://mt-sin.ai/foundations/love.html",
    "https://mt-sin.ai/foundations/church.html",
    "https://mt-sin.ai/foundations/time.html",
    "https://mt-sin.ai/foundations/words.html",
    "https://mt-sin.ai/foundations/what-we-know.html",
    "https://mt-sin.ai/foundations/what-we-know-about-god.html",
    "https://mt-sin.ai/foundations/404-case-router.html",
    "https://mt-sin.ai/365DBR/index.html",
    "https://mt-sin.ai/365DBR/What_We_Know.html",
}


def _file_lastmod_ymd(path: Path, fallback: str) -> str:
    if path.exists():
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    return fallback


def sync_sitemap(dry_run: bool = False, book_statuses: dict | None = None):
    """Idempotently syncs canonical sitemap.xml to apps/mtsinai/sitemap.xml and monorepo root (excluding preview books)."""
    import xml.etree.ElementTree as ET

    st_map = book_statuses or load_book_statuses()
    preview_locs = {
        bk["canonical_url"]
        for bk in FL_BOOK_REGISTRY
        if st_map.get(bk["key"], "published") == "preview"
    }
    excluded_locs = SITEMAP_EXCLUDED_LOCS | preview_locs

    today_ymd = datetime.now().strftime("%Y-%m-%d")
    existing_entries = {}
    existing_order = []

    # Prefer whichever sitemap already holds the full 365DBR corpus, then merge any other valid entries
    source_paths = []
    for p in (MTSINAI_SITEMAP_PATH, MONOREPO_SITEMAP_PATH):
        if p.exists():
            source_paths.append(p)
    if not source_paths:
        print(f" [!] Skipping sitemap sync: {MTSINAI_SITEMAP_PATH} not found.")
        return
    source_paths.sort(key=lambda p: p.stat().st_size, reverse=True)

    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    for src_path in source_paths:
        raw_xml = src_path.read_text(encoding="utf-8")
        root_el = ET.fromstring(raw_xml)
        for url_el in root_el.findall("sm:url", ns):
            loc_el = url_el.find("sm:loc", ns)
            if loc_el is None:
                continue
            loc = (loc_el.text or "").strip()
            if not loc or "#" in loc or loc in excluded_locs:
                continue
            lastmod_el = url_el.find("sm:lastmod", ns)
            freq_el = url_el.find("sm:changefreq", ns)
            prio_el = url_el.find("sm:priority", ns)
            if loc not in existing_entries:
                existing_entries[loc] = {
                    "loc": loc,
                    "lastmod": (lastmod_el.text.strip() if lastmod_el is not None and lastmod_el.text else today_ymd),
                    "changefreq": (freq_el.text.strip() if freq_el is not None and freq_el.text else "monthly"),
                    "priority": (prio_el.text.strip() if prio_el is not None and prio_el.text else "0.8"),
                }
                existing_order.append(loc)

    root_prev_lastmod = existing_entries.get("https://mt-sin.ai/", {}).get("lastmod", today_ymd)
    published_book_entries = [
        {
            "loc": bk["canonical_url"],
            "lastmod": _file_lastmod_ymd(bk["canonical_path"], today_ymd),
            "changefreq": "monthly",
            "priority": "0.9",
        }
        for bk in FL_BOOK_REGISTRY
        if st_map.get(bk["key"], "published") != "preview"
    ]
    canonical_head = [
        {
            "loc": "https://mt-sin.ai/",
            "lastmod": _file_lastmod_ymd(BASE_DIR.parent / "mtsinai" / "index.html", root_prev_lastmod),
            "changefreq": "daily",
            "priority": "1.0",
        },
        {
            "loc": "https://mt-sin.ai/foundations/",
            "lastmod": _file_lastmod_ymd(BASE_DIR / "index.html", today_ymd),
            "changefreq": "weekly",
            "priority": "0.9",
        },
        *published_book_entries,
        {
            "loc": "https://mt-sin.ai/365DBR/",
            "lastmod": _file_lastmod_ymd(MONOREPO_APPS_DIR / "365DBR" / "index.html", today_ymd),
            "changefreq": "daily",
            "priority": "0.9",
        },
        {
            "loc": "https://mt-sin.ai/365DBR/bible.html",
            "lastmod": _file_lastmod_ymd(MONOREPO_APPS_DIR / "365DBR" / "bible.html", today_ymd),
            "changefreq": "monthly",
            "priority": "0.9",
        },
    ]

    final_entries = []
    seen_locs = set()
    for item in canonical_head:
        final_entries.append(item)
        seen_locs.add(item["loc"])

    for loc in existing_order:
        if loc not in seen_locs:
            final_entries.append(existing_entries[loc])
            seen_locs.add(loc)

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for entry in final_entries:
        xml_lines.append("  <url>")
        xml_lines.append(f"    <loc>{html.escape(entry['loc'])}</loc>")
        xml_lines.append(f"    <lastmod>{html.escape(entry['lastmod'])}</lastmod>")
        xml_lines.append(f"    <changefreq>{html.escape(entry['changefreq'])}</changefreq>")
        xml_lines.append(f"    <priority>{html.escape(entry['priority'])}</priority>")
        xml_lines.append("  </url>")
    xml_lines.append("</urlset>\n")
    xml_output = "\n".join(xml_lines)

    # Validate XML well-formedness prior to disk write
    ET.fromstring(xml_output)

    write_if_changed(MTSINAI_SITEMAP_PATH, xml_output, dry_run=dry_run)
    write_if_changed(MONOREPO_SITEMAP_PATH, xml_output, dry_run=dry_run)

def make_root_fl_rewrite_block(book_statuses: dict | None = None) -> str:
    """Generates the root /fl/* RewriteRule block strictly for published books."""
    st_map = book_statuses or load_book_statuses()
    rule_lines = [
        "  RewriteRule ^fl/?$ /foundations/ [R=301,L,NC,QSA]",
    ]
    for bk in FL_BOOK_REGISTRY:
        if st_map.get(bk["key"], "published") == "preview":
            continue
        short_slug = bk["fl_short_slug"]
        canon_slug = bk["canonical_slug"]
        rule_lines.append(
            f"  RewriteRule ^fl/{short_slug}(\\.html)?/?$ /foundations/{canon_slug} [R=301,L,NC,QSA]"
        )
    joined = "\n".join(rule_lines)
    return (
        "<IfModule mod_rewrite.c>\n"
        "  # ?? Foundations Library Ultra-Short Print & QR Redirects (/fl/*)\n"
        "  RewriteEngine On\n"
        f"{joined}\n"
        "</IfModule>"
    )


def apply_root_fl_rewrite_block(root_content: str, book_statuses: dict | None = None) -> str:
    """Idempotently updates (or appends) the /fl/* block in root .htaccess based strictly on published books."""
    updated = root_content.replace("/foundations/#support-coffee", "/foundations/#support-fl")
    new_block = make_root_fl_rewrite_block(book_statuses=book_statuses)
    fl_block_re = re.compile(
        r"<IfModule\s+mod_rewrite\.c>(?:(?!</IfModule>).)*?RewriteRule\s+\^fl/(?:god|\?\$)(?:(?!</IfModule>).)*?</IfModule>",
        re.S | re.I,
    )
    if fl_block_re.search(updated):
        return fl_block_re.sub(lambda _m: new_block, updated, count=1)
    return updated.rstrip() + "\n\n" + new_block + "\n"


def sync_root_htaccess(dry_run: bool = False, book_statuses: dict | None = None):
    if not MTSINAI_HTACCESS_PATH.exists():
        print(f" [!] Skipping root .htaccess sync: {MTSINAI_HTACCESS_PATH} not found.")
        return
    root_content = MTSINAI_HTACCESS_PATH.read_text(encoding="utf-8")
    updated = apply_root_fl_rewrite_block(root_content, book_statuses=book_statuses)
    write_if_changed(MTSINAI_HTACCESS_PATH, updated, dry_run=dry_run)
    write_if_changed(MONOREPO_HTACCESS_PATH, updated, dry_run=dry_run)


def main():
    parser = argparse.ArgumentParser(
        description="Foundations Library (FL) Compiler — Idempotent Builder"
    )
    parser.add_argument(
        "--target",
        choices=["all", "bks", "bk-1", "bk-2", "bk-3", "bk-4", "bk-5", "bk-6", "bk-7", "hub", "stubs", "htaccess", "pwa", "sitemap"],
        default=None,
        help="Build scope: all, bks (all books), bk-1..bk-7, hub, stubs, htaccess, pwa, or sitemap."
    )
    parser.add_argument(
        "--set-status",
        nargs=2,
        metavar=("BOOK", "STATUS"),
        default=None,
        help="Update a book's single-source status in build_fl.py (e.g. --set-status bk-7 published) and run a full --target all rebuild + tests."
    )
    parser.add_argument(
        "--bk-1",
        action="store_true",
        help="Compile/sync Foundations Book 1 (What Does the Bible Say About God?)"
    )
    parser.add_argument(
        "--bk-2",
        action="store_true",
        help="Compile Foundations Book 2 (What Does the Bible Say About Education?)"
    )
    parser.add_argument(
        "--bk-3",
        action="store_true",
        help="Compile Foundations Book 3 (What Does the Bible Say About Government?)"
    )
    parser.add_argument(
        "--bk-4",
        action="store_true",
        help="Compile Foundations Book 4 (What Does the Bible Say About Love?)"
    )
    parser.add_argument(
        "--bk-5",
        action="store_true",
        help="Compile Foundations Book 5 (What Does the Bible Say About the Church?)"
    )
    parser.add_argument(
        "--bk-6",
        action="store_true",
        help="Compile Foundations Book 6 (What Does the Bible Say About Time?)"
    )
    parser.add_argument(
        "--bk-7",
        action="store_true",
        help="Compile Foundations Book 7 (What Does the Bible Say About Words, Truth & Media?)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report which files would be modified vs. unchanged without writing to disk."
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Skip running tools/test_fl_links.py regression gate at the end of the build."
    )
    args = parser.parse_args()

    if args.set_status:
        raw_book, raw_status = args.set_status
        st_lower = raw_status.strip().lower()
        if st_lower not in ("preview", "published"):
            parser.error(f"--set-status STATUS must be 'preview' or 'published' (got {raw_status!r})")
        try:
            bk_entry = resolve_book_entry(raw_book)
        except ValueError as exc:
            parser.error(str(exc))
        update_registry_status_in_source(
            Path(__file__).resolve(), bk_entry["key"], st_lower, dry_run=args.dry_run
        )
        args.target = "all"

    target = args.target
    if target is None and not (args.bk_1 or args.bk_2 or args.bk_3 or args.bk_4 or args.bk_5 or args.bk_6 or args.bk_7):
        target = "bks"

    do_bk1 = args.bk_1 or (target in ("all", "bks", "bk-1"))
    do_bk2 = args.bk_2 or (target in ("all", "bks", "bk-2"))
    do_bk3 = args.bk_3 or (target in ("all", "bks", "bk-3"))
    do_bk4 = args.bk_4 or (target in ("all", "bks", "bk-4"))
    do_bk5 = args.bk_5 or (target in ("all", "bks", "bk-5"))
    do_bk6 = args.bk_6 or (target in ("all", "bks", "bk-6"))
    do_bk7 = args.bk_7 or (target in ("all", "bks", "bk-7"))
    any_bk = do_bk1 or do_bk2 or do_bk3 or do_bk4 or do_bk5 or do_bk6 or do_bk7
    do_hub = target in ("all", "bks", "hub") or any_bk
    do_stubs = target in ("all", "stubs")
    do_htaccess = target in ("all", "bks", "htaccess") or any_bk
    do_pwa = target in ("all", "bks", "pwa") or any_bk
    do_sitemap = target in ("all", "bks", "sitemap") or any_bk

    book_statuses = load_book_statuses()

    mode_label = "DRY-RUN" if args.dry_run else "WRITE"
    print(f"[FL Build Start — Mode: {mode_label} | bk1={do_bk1}, bk2={do_bk2}, bk3={do_bk3}, bk4={do_bk4}, bk5={do_bk5}, bk6={do_bk6}, bk7={do_bk7}, hub={do_hub}, stubs={do_stubs}, htaccess={do_htaccess}, pwa={do_pwa}, sitemap={do_sitemap}]")

    if do_bk2:
        if not RAW_MD_PATH.exists():
            raise FileNotFoundError(f"Source manuscript not found at: {RAW_MD_PATH}")
        raw_text = RAW_MD_PATH.read_text(encoding="utf-8")
        cleaned_md = clean_manuscript_text(raw_text)
        doc_data = preserve_book_json_fields(JSON_OUT_PATH, parse_manuscript_to_json(cleaned_md))

        write_json_if_changed(JSON_OUT_PATH, doc_data, dry_run=args.dry_run)
        html_output = inject_pwa_tags(sync_support_footer_in_html(build_education_html(doc_data, book_statuses=book_statuses)))
        write_if_changed(EDU_CANONICAL_PATH, html_output, dry_run=args.dry_run)

    if do_bk3:
        sync_book3_government_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_bk4:
        sync_book4_love_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_bk5:
        sync_book5_church_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_bk6:
        sync_book6_time_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_bk7:
        sync_book7_words_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_bk1:
        sync_book1_god_html(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_hub:
        compiled_keys = set()
        if do_bk1:
            compiled_keys.add("god")
        if do_bk2:
            compiled_keys.add("edu")
        if do_bk3:
            compiled_keys.add("gov")
        if do_bk4:
            compiled_keys.add("love")
        if do_bk5:
            compiled_keys.add("church")
        if do_bk6:
            compiled_keys.add("time")
        if do_bk7:
            compiled_keys.add("words")
        sync_sibling_book_topbars(dry_run=args.dry_run, book_statuses=book_statuses, skip_keys=compiled_keys)
        sync_hub_index(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_stubs:
        stubs = [
            ("words", BASE_DIR / "words.html", f"/foundations/{WORDS_CANONICAL_SLUG}", "What Does the Bible Say About Words, Truth & Media?"),
            ("time", BASE_DIR / "time.html", f"/foundations/{TIME_CANONICAL_SLUG}", "What Does the Bible Say About Time?"),
            ("church", BASE_DIR / "church.html", f"/foundations/{CHURCH_CANONICAL_SLUG}", "What Does the Bible Say About the Church?"),
            ("love", BASE_DIR / "love.html", f"/foundations/{LOVE_CANONICAL_SLUG}", "What Does the Bible Say About Love?"),
            ("gov", BASE_DIR / "government.html", f"/foundations/{GOV_CANONICAL_SLUG}", "What Does the Bible Say About Government?"),
            ("edu", BASE_DIR / "education.html", f"/foundations/{EDU_CANONICAL_SLUG}", "What Does the Bible Say About Education?"),
            ("god", BASE_DIR / "god.html", f"/foundations/{GOD_CANONICAL_SLUG}", "What Does the Bible Say About God? (What We Know About God)"),
            ("god", BASE_DIR / "what-we-know.html", f"/foundations/{GOD_CANONICAL_SLUG}", "What Does the Bible Say About God? (What We Know About God)"),
            ("god", BASE_DIR / "what-we-know-about-god.html", f"/foundations/{GOD_CANONICAL_SLUG}", "What Does the Bible Say About God? (What We Know About God)"),
        ]
        for bkey, stub_path, target_url, label in stubs:
            if book_statuses.get(bkey, "published") == "preview":
                if stub_path.exists():
                    if args.dry_run:
                        print(f" [DRY-RUN: WOULD REMOVE PREVIEW STUB] {stub_path}")
                    else:
                        stub_path.unlink()
                        print(f" [REMOVED PREVIEW STUB] {stub_path}")
                continue
            write_if_changed(stub_path, make_redirect_stub(target_url, label), dry_run=args.dry_run)

        if REDIRECT_365DBR_PATH.parent.exists() and book_statuses.get("god", "published") != "preview":
            write_if_changed(
                REDIRECT_365DBR_PATH,
                make_redirect_stub(f"/foundations/{GOD_CANONICAL_SLUG}", "What Does the Bible Say About God? (Foundations Library)"),
                dry_run=args.dry_run
            )

    if do_htaccess:
        write_if_changed(HTACCESS_PATH, make_htaccess_content(book_statuses=book_statuses), dry_run=args.dry_run)
        write_if_changed(CASE_ROUTER_PATH, make_case_router_html(book_statuses=book_statuses), dry_run=args.dry_run)
        sync_root_htaccess(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_pwa:
        sync_pwa_assets(dry_run=args.dry_run, book_statuses=book_statuses)

    if do_sitemap:
        sync_sitemap(dry_run=args.dry_run, book_statuses=book_statuses)

    print("[FL Build Complete]")

    if not args.skip_tests:
        gate_script = BASE_DIR / "tools" / "test_fl_links.py"
        if not gate_script.exists():
            print(f"[FL Regression Gate ERROR] Missing {gate_script}", file=sys.stderr)
            sys.exit(1)
        res = subprocess.run([sys.executable, str(gate_script)], cwd=str(BASE_DIR))
        if res.returncode != 0:
            sys.exit(res.returncode)


if __name__ == "__main__":
    main()
