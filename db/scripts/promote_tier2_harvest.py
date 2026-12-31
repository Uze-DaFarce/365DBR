#!/usr/bin/env python3
"""Append harvested Tier 2 catalog rows that are not already in the master TSV.

Reads the stage 1a, 1b, and 2 harvest files under db/temp/tier2_harvest/.
A row is a duplicate when its slug, its normalized title, or a catalog
identifier is already present. Catalog identifiers include Gregory-Aland
numbers (P52, P46), Dead Sea Scroll numbers (1QIsaa, 4Q112), and museum
numbers (BM 90920). The default run never rewrites an existing line.

--stage4 reads stage4a_museum_epigraphy.tsv and stage4b_usgs_geology.tsv.
A confirmed duplicate matches one canonical row by slug, Wikidata QID,
USGS report id, museum inventory or catalog id, normalized catalog URL,
or a distinctive normalized title. The duplicate is not added. When its
URL is not already in the canonical primary_source, the promoter appends
"; Also cataloged: <secondary citation and URL>" and logs the merge.
Every other field of an existing row stays as it was. A second run is a
no-op.

A corroborated verse list may be empty. An empty list is appended and the
loader stores it as '{}'. Every non-empty verse id is checked against verses.
A row with an id that is not in verses is not appended.

The write is LF-only and idempotent.

Usage, from the monorepo root:
  python3 db/scripts/promote_tier2_harvest.py
  python3 db/scripts/promote_tier2_harvest.py --stage4
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.tier2 import TIER2_CONTENT_FIELDS  # noqa: E402

MASTER_PATH = ROOT / "db" / "data" / "tier2_observable_reality.tsv"
HARVEST_DIR = ROOT / "db" / "temp" / "tier2_harvest"
STAGES: tuple[tuple[str, str], ...] = (
    ("stage1a", "stage1a_nt_manuscripts.tsv"),
    ("stage1b", "stage1b_dss.tsv"),
    ("stage2", "stage2_epigraphy.tsv"),
)
STAGE4: tuple[tuple[str, str, str], ...] = (
    ("stage4a", "stage4a_museum_epigraphy.tsv", "archaeology"),
    ("stage4b", "stage4b_usgs_geology.tsv", "observational_science"),
)
DEDUP_LOG = ROOT / "db" / "temp" / "tier2_dedup_log.tsv"
_LOG_HEADER = "canonical_slug\tremoved_slug\tsecondary_source\treason"
_SOURCE_I = TIER2_CONTENT_FIELDS.index("primary_source")
_CITATION_PREFIX = "; Also cataloged: "
_VERSE_SQL: LiteralString = "SELECT id FROM verses WHERE id = ANY(%s)"
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_VERSE_ID = re.compile(r"^[0-9A-Z]{2,4}\.[0-9]+\.[0-9]+$")
_FLAG = re.compile(r"^[a-z][a-z0-9_]*$")
_CATEGORIES = frozenset({"archaeology", "manuscript", "historical_record", "observational_science"})
_STATUSES = frozenset({"verified", "disputed", "retired"})
_SUPERSCRIPTS = str.maketrans({"ᵃ": "a", "ᵇ": "b", "ᶜ": "c", "ᵈ": "d", "ᵉ": "e"})
_GA_PAPYRUS = re.compile(r"\b(?:GA\s+)?P(\d{1,3})\b", re.IGNORECASE)
_GA_UNCIAL = re.compile(r"\bGregory-Aland\s+(0\d{3}[A-Za-z]?)\b")
_DSS_NUMBER = re.compile(r"\b(\d{1,2}Q\d+[A-Za-z]?)\b", re.IGNORECASE)
_DSS_ISA = re.compile(r"\b(\d{1,2}QIsa[a-z]+)\b", re.IGNORECASE)
_BM = re.compile(r"\bBM\s*(\d{4,6})\b", re.IGNORECASE)
_INVENTORY = re.compile(r"\bInventory number:\s*(\d{4,6})\b", re.IGNORECASE)
_AO = re.compile(r"\bAO\s*(\d{3,5})\b", re.IGNORECASE)
_IAA = re.compile(r"\bIAA\s*(\d{4}-\d+)\b", re.IGNORECASE)
_MOR = re.compile(r"\bMOR\s*(\d+)\b", re.IGNORECASE)
_KAI = re.compile(r"\bKAI\s*(\d+)\b", re.IGNORECASE)
_NT_SLUG = re.compile(r"^nt-p(\d{1,3})$")
_UNCIAL_SLUG = re.compile(r"^nt-(0\d{3}[a-z]?)$")
_DSS_SLUG = re.compile(r"^dss-(\d{1,2}q\d+[a-z]?)$")
_WD_SLUG = re.compile(r"^wd-q(\d+)$")
_WD_URL = re.compile(r"wikidata\.org/(?:wiki|entity)/(Q\d+)", re.IGNORECASE)
_USGS_SLUG = re.compile(r"^usgs-([a-z0-9]+)$")
_USGS_PUB = re.compile(r"pubs\.usgs\.gov/publication/([A-Za-z0-9]+)", re.IGNORECASE)
_USGS_DOI = re.compile(r"doi\.org/10\.3133/([A-Za-z0-9]+)", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s\"<>]+", re.IGNORECASE)
_MUSEUM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BM", re.compile(r"\bBM\s*(\d{4,6})\b", re.IGNORECASE)),
    ("AO", re.compile(r"\bAO\s*(\d{3,6})\b", re.IGNORECASE)),
    ("IAA", re.compile(r"\bIAA\s*(\d{4}-\d+)\b", re.IGNORECASE)),
    ("MOR", re.compile(r"\bMOR\s*(\d+)\b", re.IGNORECASE)),
    ("KAI", re.compile(r"\bKAI\s*(\d{1,4})\b", re.IGNORECASE)),
    ("ME", re.compile(r"\bME\s*(\d{5,7}[A-Za-z]?)\b", re.IGNORECASE)),
)


def main(argv: list[str] | None = None) -> int:
    stage4, merge = _options(argv)
    try:
        if merge:
            added, merged = _promote_with_citations(stage4)
        else:
            added, merged = _promote_new_rows()
    except ValueError as exc:
        print(f"[promote] {exc}", file=sys.stderr)
        return 1
    print(f"[promote] total added={added} citation_merged={merged}")
    return 0


def _options(argv: list[str] | None) -> tuple[bool, bool]:
    parser = argparse.ArgumentParser(description="Promote harvested Tier 2 rows into the master TSV.")
    parser.add_argument(
        "--stage4",
        action="store_true",
        help="Promote Stage 4a and Stage 4b and merge duplicate citations",
    )
    parser.add_argument(
        "--merge-citations",
        action="store_true",
        help="Append a secondary citation on a confirmed cross-source duplicate",
    )
    parsed = parser.parse_args(argv)
    stage4 = bool(parsed.stage4)
    merge = bool(parsed.merge_citations) or stage4
    return stage4, merge


def _promote_new_rows() -> tuple[int, int]:
    original = _master_bytes(MASTER_PATH)
    master_rows = _read_tsv(MASTER_PATH)
    known = _index(master_rows)
    conn = get_connection()
    try:
        accepted, reports = _merge(conn, known)
    finally:
        conn.close()
    _append_rows(MASTER_PATH, original, accepted)
    for report in reports:
        print(report)
    return len(accepted), 0


def _merge(conn: Any, known: _Index) -> tuple[list[dict[str, str]], tuple[str, ...]]:
    pending: list[dict[str, str]] = []
    staged: list[tuple[str, list[dict[str, str]]]] = []
    for label, filename in STAGES:
        rows = _read_tsv(HARVEST_DIR / filename)
        staged.append((label, rows))
        pending.extend(rows)
    found = _verse_ids(conn, pending)
    reports: list[str] = []
    accepted: list[dict[str, str]] = []
    for label, rows in staged:
        added, duplicate, empty, invalid = _take_stage(rows, known, found, accepted)
        reports.append(
            f"[promote] {label} added={added} skipped_duplicate={duplicate} "
            f"skipped_empty={empty} skipped_invalid={invalid}"
        )
    return accepted, tuple(reports)


def _take_stage(
    rows: list[dict[str, str]],
    known: _Index,
    found: set[str],
    accepted: list[dict[str, str]],
) -> tuple[int, int, int, int]:
    added = 0
    duplicate = 0
    empty = 0
    invalid = 0
    for row in rows:
        reason = _classify(row, known, found)
        if reason == "duplicate":
            duplicate += 1
            continue
        if reason == "empty":
            empty += 1
            continue
        if reason != "":
            invalid += 1
            print(f"[promote] skip {row['slug']}: {reason}", file=sys.stderr)
            continue
        cleaned = _cleaned_row(row)
        accepted.append(cleaned)
        _remember(known, cleaned)
        added += 1
    return added, duplicate, empty, invalid


def _classify(row: dict[str, str], known: _Index, found: set[str]) -> str:
    """Return duplicate, an invalid-row reason, or an empty string to keep."""
    slug = row["slug"]
    if not _SLUG.fullmatch(slug):
        return "slug is not a Tier 2 slug"
    if slug in known.slugs or _title_key(row["title"]) in known.titles:
        return "duplicate"
    identifiers = _catalog_ids(row)
    if identifiers & known.catalog_ids:
        return "duplicate"
    try:
        verses = _verse_list(row["corroborated_verses"])
        _flags(row["assumptions_flagged"])
        _required_text(row)
    except ValueError as exc:
        return str(exc)
    missing = [verse_id for verse_id in verses if verse_id not in found]
    if missing:
        return "verse ids are not in verses: " + ", ".join(missing)
    return ""


def _cleaned_row(row: dict[str, str]) -> dict[str, str]:
    verses = _verse_list(row["corroborated_verses"])
    flags = _flags(row["assumptions_flagged"])
    cleaned = dict(row)
    cleaned["corroborated_verses"] = "|".join(verses)
    cleaned["assumptions_flagged"] = "|".join(flags)
    return cleaned


class _Index:
    def __init__(self) -> None:
        self.slugs: set[str] = set()
        self.titles: set[str] = set()
        self.catalog_ids: set[str] = set()


def _index(rows: list[dict[str, str]]) -> _Index:
    known = _Index()
    for row in rows:
        _remember(known, row)
    return known


def _remember(known: _Index, row: dict[str, str]) -> None:
    known.slugs.add(row["slug"])
    title = _title_key(row["title"])
    if title:
        known.titles.add(title)
    known.catalog_ids.update(_catalog_ids(row))


def _catalog_ids(row: dict[str, str]) -> set[str]:
    """Normalized catalog tokens from the slug and the text fields."""
    slug = row["slug"].casefold()
    blob = " ".join(row[key] for key in ("title", "summary", "primary_source")).translate(_SUPERSCRIPTS)
    found: set[str] = set()
    papyrus = _NT_SLUG.fullmatch(slug)
    if papyrus is not None:
        found.add(f"GA:P{int(papyrus.group(1))}")
    uncial = _UNCIAL_SLUG.fullmatch(slug)
    if uncial is not None:
        found.add("GA:" + uncial.group(1).upper())
    dss_slug = _DSS_SLUG.fullmatch(slug)
    if dss_slug is not None:
        found.add("DSS:" + dss_slug.group(1).upper())
    for match in _GA_PAPYRUS.finditer(blob):
        found.add(f"GA:P{int(match.group(1))}")
    for match in _GA_UNCIAL.finditer(blob):
        found.add("GA:" + match.group(1).upper())
    for match in _DSS_NUMBER.finditer(blob):
        found.add("DSS:" + match.group(1).upper())
    for match in _DSS_ISA.finditer(blob):
        found.add("DSS:" + match.group(1).upper())
    for match in _BM.finditer(blob):
        found.add("BM:" + match.group(1))
    if re.search(r"British Museum", blob, re.IGNORECASE):
        for match in _INVENTORY.finditer(blob):
            found.add("BM:" + match.group(1))
    for match in _AO.finditer(blob):
        found.add("AO:" + match.group(1))
    for match in _IAA.finditer(blob):
        found.add("IAA:" + match.group(1))
    for match in _MOR.finditer(blob):
        found.add("MOR:" + match.group(1))
    for match in _KAI.finditer(blob):
        found.add("KAI:" + match.group(1))
    return found


def _title_key(title: str) -> str:
    words: list[str] = []
    current: list[str] = []
    for char in title.casefold():
        if char.isalnum():
            current.append(char)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return " ".join(words)


def _verse_list(cell: str) -> tuple[str, ...]:
    if cell.strip() == "":
        return ()
    found: list[str] = []
    seen: set[str] = set()
    for part in cell.split("|"):
        verse_id = part.strip()
        if verse_id == "" or _VERSE_ID.fullmatch(verse_id) is None:
            raise ValueError(f"verse id {verse_id or '(blank)'} is not book.chapter.verse")
        if verse_id in seen:
            continue
        seen.add(verse_id)
        found.append(verse_id)
    return tuple(found)


def _flags(cell: str) -> tuple[str, ...]:
    if cell.strip() == "":
        return ()
    found: list[str] = []
    seen: set[str] = set()
    for part in cell.split("|"):
        flag = part.strip()
        if _FLAG.fullmatch(flag) is None:
            raise ValueError(f"flag {flag or '(blank)'} is not a lowercase token")
        if flag in seen:
            raise ValueError(f"flag {flag} is repeated")
        seen.add(flag)
        found.append(flag)
    return tuple(found)


def _required_text(row: dict[str, str]) -> None:
    if row["category"] not in _CATEGORIES:
        raise ValueError("category is not a Tier 2 category")
    if row["verification_status"] not in _STATUSES:
        raise ValueError("verification_status is not a Tier 2 status")
    for key in ("title", "summary", "primary_source"):
        if row[key].strip() == "":
            raise ValueError(f"{key} is empty")
        if "\t" in row[key] or "\n" in row[key] or "\r" in row[key]:
            raise ValueError(f"{key} contains a tab or a line break")


def _verse_ids(conn: Any, rows: list[dict[str, str]]) -> set[str]:
    wanted: list[str] = []
    seen: set[str] = set()
    for row in rows:
        try:
            verses = _verse_list(row["corroborated_verses"])
        except ValueError:
            continue
        for verse_id in verses:
            if verse_id not in seen:
                seen.add(verse_id)
                wanted.append(verse_id)
    if not wanted:
        return set()
    with conn.cursor() as cur:
        cur.execute(_VERSE_SQL, (wanted,))
        fetched = cur.fetchall()
    return _id_set(fetched)


def _id_set(fetched: object) -> set[str]:
    if not isinstance(fetched, list):
        raise ValueError("Expected verse rows")
    found: set[str] = set()
    for item in fetched:
        if not isinstance(item, dict):
            raise ValueError("Expected a verse row")
        verse_id = item.get("id")
        if not isinstance(verse_id, str):
            raise ValueError("Expected a verse id")
        found.add(verse_id)
    return found


def _master_bytes(path: Path) -> bytes:
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError("tier2 TSV must be LF-only")
    if not raw.endswith(b"\n"):
        raise ValueError("tier2 TSV must end with a newline")
    return raw


def _read_tsv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path.name} must be LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != TIER2_CONTENT_FIELDS:
        raise ValueError(f"{path.name} header does not match TIER2_CONTENT_FIELDS")
    rows: list[dict[str, str]] = []
    for line_no, raw_row in enumerate(reader, start=2):
        row = {key: (raw_row.get(key) or "").strip() for key in TIER2_CONTENT_FIELDS}
        if row["slug"] == "":
            raise ValueError(f"{path.name} line {line_no} is missing a slug")
        rows.append(row)
    return rows


def _append_rows(path: Path, original: bytes, rows: list[dict[str, str]]) -> None:
    if not rows:
        if path.read_bytes() != original:
            raise ValueError("existing Tier 2 rows changed")
        return
    payload = "".join(_tsv_line(row) + "\n" for row in rows).encode("utf-8")
    with path.open("ab") as handle:
        handle.write(payload)
    updated = path.read_bytes()
    if not updated.startswith(original) or b"\r" in updated:
        raise ValueError("existing Tier 2 rows were not preserved")


def _tsv_line(row: dict[str, str]) -> str:
    cells: list[str] = []
    for key in TIER2_CONTENT_FIELDS:
        cell = row[key]
        if "\t" in cell or "\n" in cell or "\r" in cell:
            raise ValueError(f"{row['slug']} {key} contains a tab or a line break")
        cells.append(cell)
    return "\t".join(cells)


def _promote_with_citations(stage4: bool) -> tuple[int, int]:
    original = _master_bytes(MASTER_PATH)
    text = original.decode("utf-8")
    if "\u2028" in text or "\u2029" in text:
        raise ValueError("tier2 TSV has a unicode line break")
    original_lines = text.splitlines()
    if text.count("\n") != len(original_lines):
        raise ValueError("tier2 TSV has a blank line or a unicode line break")
    master_rows = _read_tsv(MASTER_PATH)
    if len(original_lines) != len(master_rows) + 1:
        raise ValueError("tier2 TSV line count does not match its rows")
    for line, row in zip(original_lines[1:], master_rows, strict=True):
        parsed = _parse_tsv_line(line)
        if parsed != [row[key] for key in TIER2_CONTENT_FIELDS]:
            raise ValueError(f"{row['slug']} does not match its TSV line")
    stages = _selected_stages(stage4)
    pending = [row for _label, rows in _stage_rows(stages) for row in rows]
    conn = get_connection()
    try:
        found = _verse_ids(conn, pending)
    finally:
        conn.close()
    catalog = _Ref()
    for pos, row in enumerate(master_rows):
        _remember_ref(catalog, row, pos, index_title=True)
    working = [dict(row) for row in master_rows]
    original_count = len(working)
    log_rows: list[tuple[str, str, str, str]] = []
    reports: list[str] = []
    added = 0
    merged = 0
    for label, rows, expected in stages:
        distinct = _distinct_title_keys(rows)
        tally = _Tally()
        for row in rows:
            kind = _take_citation_row(
                row,
                expected,
                distinct,
                catalog,
                working,
                found,
                log_rows,
            )
            if kind == "added":
                tally.added += 1
            elif kind == "merged":
                tally.merged += 1
            elif kind == "duplicate":
                tally.duplicate += 1
            elif kind == "ambiguous":
                tally.ambiguous += 1
            else:
                tally.invalid += 1
        added += tally.added
        merged += tally.merged
        reports.append(
            f"[promote] {label} added={tally.added} citation_merged={tally.merged} "
            f"skipped_duplicate={tally.duplicate} skipped_ambiguous={tally.ambiguous} "
            f"skipped_invalid={tally.invalid}"
        )
    _write_cited(MASTER_PATH, original, original_lines, working, original_count)
    _append_dedup_log(log_rows)
    for report in reports:
        print(report)
    return added, merged


def _selected_stages(stage4: bool) -> tuple[tuple[str, list[dict[str, str]], str | None], ...]:
    selected: list[tuple[str, list[dict[str, str]], str | None]] = []
    if stage4:
        for label, filename, category in STAGE4:
            selected.append((label, _read_tsv(HARVEST_DIR / filename), category))
        return tuple(selected)
    for label, filename in STAGES:
        selected.append((label, _read_tsv(HARVEST_DIR / filename), None))
    return tuple(selected)


def _stage_rows(
    stages: tuple[tuple[str, list[dict[str, str]], str | None], ...],
) -> tuple[tuple[str, list[dict[str, str]]], ...]:
    return tuple((label, rows) for label, rows, _expected in stages)


class _Tally:
    def __init__(self) -> None:
        self.added = 0
        self.merged = 0
        self.duplicate = 0
        self.ambiguous = 0
        self.invalid = 0


class _Ref:
    def __init__(self) -> None:
        self.slugs: dict[str, int] = {}
        self.titles: dict[str, list[int]] = {}
        self.qids: dict[str, list[int]] = {}
        self.usgs: dict[str, list[int]] = {}
        self.museums: dict[str, list[int]] = {}
        self.urls: dict[str, list[int]] = {}


def _take_citation_row(
    row: dict[str, str],
    expected: str | None,
    distinct: set[str],
    catalog: _Ref,
    working: list[dict[str, str]],
    found: set[str],
    log_rows: list[tuple[str, str, str, str]],
) -> str:
    reason = _screen(row, expected)
    if reason != "":
        print(f"[promote] skip {row['slug']}: {reason}", file=sys.stderr)
        return "invalid"
    pos, match_on = _locate(row, catalog, distinct)
    if match_on == "ambiguous":
        print(f"[promote] skip {row['slug']}: duplicate match is ambiguous", file=sys.stderr)
        return "ambiguous"
    if pos is not None:
        suffix = _citation_suffix(working[pos]["primary_source"], row)
        if suffix == "":
            return "duplicate"
        working[pos]["primary_source"] += suffix
        citation = suffix[len(_CITATION_PREFIX) :]
        log_rows.append((working[pos]["slug"], row["slug"], citation, match_on))
        for url in _raw_urls(citation):
            _add_key(catalog.urls, _norm_url(url), pos)
        return "merged"
    missing = [verse_id for verse_id in _verse_list(row["corroborated_verses"]) if verse_id not in found]
    if missing:
        print(
            f"[promote] skip {row['slug']}: verse ids are not in verses: " + ", ".join(missing),
            file=sys.stderr,
        )
        return "invalid"
    cleaned = _cleaned_row(row)
    working.append(cleaned)
    _remember_ref(catalog, cleaned, len(working) - 1, index_title=_title_key(cleaned["title"]) in distinct)
    return "added"


def _screen(row: dict[str, str], expected: str | None) -> str:
    if _SLUG.fullmatch(row["slug"]) is None:
        return "slug is not a Tier 2 slug"
    try:
        _verse_list(row["corroborated_verses"])
        _flags(row["assumptions_flagged"])
        _required_text(row)
    except ValueError as exc:
        return str(exc)
    if expected is not None and row["category"] != expected:
        return f"category is not {expected}"
    if expected is not None and row["verification_status"] != "verified":
        return "verification_status is not verified"
    return ""


def _locate(row: dict[str, str], catalog: _Ref, distinct: set[str]) -> tuple[int | None, str]:
    hits: list[tuple[int, str]] = []
    slug_pos = catalog.slugs.get(row["slug"])
    if slug_pos is not None:
        hits.append((slug_pos, "same slug"))
    for qid in _qids(row):
        found = _sole(catalog.qids, qid)
        if found is not None:
            hits.append((found, "same wikidata item"))
    for usgs_id in _usgs_ids(row):
        found = _sole(catalog.usgs, usgs_id)
        if found is not None:
            hits.append((found, "same usgs report"))
    for museum_id in _museum_ids(row):
        found = _sole(catalog.museums, museum_id)
        if found is not None:
            hits.append((found, "same museum catalog id"))
    for url in _raw_urls(row["primary_source"]):
        found = _sole(catalog.urls, _norm_url(url))
        if found is not None:
            hits.append((found, "same catalog url"))
    title_key = _title_key(row["title"])
    if title_key in distinct:
        found = _sole(catalog.titles, title_key)
        if found is not None:
            hits.append((found, "same normalized title"))
    if not hits:
        return None, ""
    positions = {item[0] for item in hits}
    if len(positions) != 1:
        return None, "ambiguous"
    reasons: list[str] = []
    for _pos, reason in hits:
        if reason not in reasons:
            reasons.append(reason)
    return next(iter(positions)), "; ".join(reasons)


def _citation_suffix(canonical: str, row: dict[str, str]) -> str:
    citation = _secondary_citation(row)
    if "\t" in citation or "\n" in citation or "\r" in citation or citation.strip() == "":
        raise ValueError(f"{row['slug']} secondary citation is empty or has a line break")
    incoming = {_norm_url(url) for url in _raw_urls(row["primary_source"])}
    have = {_norm_url(url) for url in _raw_urls(canonical)}
    if incoming:
        if incoming.issubset(have):
            return ""
    elif citation in canonical:
        return ""
    suffix = _CITATION_PREFIX + citation
    if suffix in canonical:
        return ""
    return suffix


def _secondary_citation(row: dict[str, str]) -> str:
    source = row["primary_source"].strip()
    urls = _raw_urls(source)
    if len(urls) == 1 and _norm_url(source) == _norm_url(urls[0]):
        qid = ""
        slug_qid = _WD_SLUG.fullmatch(row["slug"])
        if slug_qid is not None:
            qid = "Q" + slug_qid.group(1)
        else:
            url_qid = _WD_URL.search(urls[0])
            if url_qid is not None:
                qid = url_qid.group(1).upper()
        if qid:
            return f"Wikidata {qid}, {row['title'].strip()}, {urls[0]}"
        return f"{row['title'].strip()}, {urls[0]}"
    return source


def _remember_ref(catalog: _Ref, row: dict[str, str], pos: int, *, index_title: bool) -> None:
    previous = catalog.slugs.get(row["slug"])
    if previous is not None and previous != pos:
        raise ValueError(f"slug {row['slug']} is already cataloged")
    catalog.slugs[row["slug"]] = pos
    if index_title:
        title_key = _title_key(row["title"])
        if len(title_key.split()) >= 2:
            _add_key(catalog.titles, title_key, pos)
    for qid in _qids(row):
        _add_key(catalog.qids, qid, pos)
    for usgs_id in _usgs_ids(row):
        _add_key(catalog.usgs, usgs_id, pos)
    for museum_id in _museum_ids(row):
        _add_key(catalog.museums, museum_id, pos)
    for url in _raw_urls(row["primary_source"]):
        _add_key(catalog.urls, _norm_url(url), pos)


def _add_key(bucket: dict[str, list[int]], key: str, pos: int) -> None:
    if key == "":
        return
    found = bucket.get(key)
    if found is None:
        bucket[key] = [pos]
        return
    if pos not in found:
        found.append(pos)


def _sole(bucket: dict[str, list[int]], key: str) -> int | None:
    found = bucket.get(key)
    if found is None or len(found) != 1:
        return None
    return found[0]


def _qids(row: dict[str, str]) -> set[str]:
    found: set[str] = set()
    slug_match = _WD_SLUG.fullmatch(row["slug"])
    if slug_match is not None:
        found.add("Q" + slug_match.group(1))
    for match in _WD_URL.finditer(row["primary_source"] + " " + row["summary"]):
        found.add(match.group(1).upper())
    return found


def _usgs_ids(row: dict[str, str]) -> set[str]:
    found: set[str] = set()
    slug_match = _USGS_SLUG.fullmatch(row["slug"])
    if slug_match is not None:
        found.add(slug_match.group(1).casefold())
    blob = row["primary_source"] + " " + row["summary"] + " " + row["title"]
    for pattern in (_USGS_PUB, _USGS_DOI):
        for match in pattern.finditer(blob):
            found.add(match.group(1).casefold())
    return found


def _museum_ids(row: dict[str, str]) -> set[str]:
    blob = " ".join(row[key] for key in ("slug", "title", "summary", "primary_source"))
    found: set[str] = set()
    for prefix, pattern in _MUSEUM_PATTERNS:
        for match in pattern.finditer(blob):
            found.add(prefix + ":" + match.group(1).upper())
    return found


def _raw_urls(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _URL_RE.finditer(text):
        raw = match.group(0).rstrip(".,;)")
        key = _norm_url(raw)
        if key == "" or key in seen:
            continue
        seen.add(key)
        found.append(raw)
    return found


def _norm_url(raw: str) -> str:
    parts = urllib.parse.urlsplit(raw.strip().rstrip(".,;)").split("#", 1)[0])
    if parts.scheme not in ("http", "https") or parts.netloc == "":
        return ""
    path = parts.path.rstrip("/")
    if path == "":
        return ""
    return urllib.parse.urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), path, parts.query, ""))


def _distinct_title_keys(rows: list[dict[str, str]]) -> set[str]:
    counts: dict[str, int] = {}
    for row in rows:
        key = _title_key(row["title"])
        if len(key.split()) < 2:
            continue
        counts[key] = counts.get(key, 0) + 1
    return {key for key, count in counts.items() if count == 1}


def _write_cited(
    path: Path,
    original: bytes,
    original_lines: list[str],
    working: list[dict[str, str]],
    original_count: int,
) -> None:
    changed = False
    out_lines = [original_lines[0]]
    for index in range(original_count):
        line = original_lines[index + 1]
        new_source = working[index]["primary_source"]
        old_source = _parse_tsv_line(line)[_SOURCE_I]
        if new_source == old_source:
            out_lines.append(line)
            continue
        if not new_source.startswith(old_source) or not new_source[len(old_source) :].startswith(_CITATION_PREFIX):
            raise ValueError(f"{working[index]['slug']} primary_source was not citation-only")
        rebuilt = _splice_field(line, _SOURCE_I, new_source)
        old_cells = _parse_tsv_line(line)
        new_cells = _parse_tsv_line(rebuilt)
        for column, key in enumerate(TIER2_CONTENT_FIELDS):
            if column == _SOURCE_I:
                if new_cells[column] != new_source:
                    raise ValueError(f"{working[index]['slug']} primary_source did not round-trip")
                continue
            if new_cells[column] != old_cells[column]:
                raise ValueError(f"{working[index]['slug']} {key} changed")
        out_lines.append(rebuilt)
        changed = True
    for row in working[original_count:]:
        out_lines.append(_quoted_tsv_line(row))
        changed = True
    if not changed:
        if path.read_bytes() != original:
            raise ValueError("existing Tier 2 rows changed")
        return
    payload = ("\n".join(out_lines) + "\n").encode("utf-8")
    if b"\r" in payload or not payload.startswith(original_lines[0].encode("utf-8") + b"\n"):
        raise ValueError("tier2 TSV rewrite is not LF-only")
    temporary = path.with_name(path.name + ".promoting")
    try:
        temporary.write_bytes(payload)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _quoted_tsv_line(row: dict[str, str]) -> str:
    cells = [row[key] for key in TIER2_CONTENT_FIELDS]
    for key, cell in zip(TIER2_CONTENT_FIELDS, cells, strict=True):
        if "\t" in cell or "\n" in cell or "\r" in cell:
            raise ValueError(f"{row['slug']} {key} contains a tab or a line break")
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter="\t", lineterminator="", quoting=csv.QUOTE_MINIMAL)
    writer.writerow(cells)
    line = buffer.getvalue()
    if _parse_tsv_line(line) != cells:
        raise ValueError(f"{row['slug']} did not round-trip")
    return line


def _append_dedup_log(entries: list[tuple[str, str, str, str]]) -> None:
    if not entries:
        return
    DEDUP_LOG.parent.mkdir(parents=True, exist_ok=True)
    prefix = b""
    if DEDUP_LOG.is_file() and DEDUP_LOG.stat().st_size > 0:
        raw = DEDUP_LOG.read_bytes()
        if b"\r" in raw or not raw.endswith(b"\n"):
            raise ValueError("dedup log must be LF-only")
        header = raw.splitlines()[0].decode("utf-8")
        if header != _LOG_HEADER:
            raise ValueError("dedup log header does not match")
    else:
        prefix = (_LOG_HEADER + "\n").encode("utf-8")
    body: list[str] = []
    for canonical, incoming, citation, reason in entries:
        for cell in (canonical, incoming, citation, reason):
            if "\t" in cell or "\n" in cell or "\r" in cell:
                raise ValueError("dedup log cell contains a tab or a line break")
        body.append(f"{canonical}\t{incoming}\t{citation}\t{reason}\n")
    with DEDUP_LOG.open("ab") as handle:
        handle.write(prefix + "".join(body).encode("utf-8"))
    if b"\r" in DEDUP_LOG.read_bytes():
        raise ValueError("dedup log is not LF-only")


def _splice_field(line: str, index: int, new_value: str) -> str:
    spans = _field_spans(line)
    start, end, quoted = spans[index]
    if "\t" in new_value or "\n" in new_value or "\r" in new_value:
        raise ValueError("primary_source contains a tab or a line break")
    if quoted or '"' in new_value:
        encoded = '"' + new_value.replace('"', '""') + '"'
        return line[: start - 1] + encoded + line[end + 1 :]
    return line[:start] + new_value + line[end:]


def _parse_tsv_line(line: str) -> list[str]:
    spans = _field_spans(line)
    cells: list[str] = []
    for start, end, quoted in spans:
        cell = line[start:end]
        if quoted:
            cell = cell.replace('""', '"')
        cells.append(cell)
    if len(cells) != len(TIER2_CONTENT_FIELDS):
        raise ValueError("tier2 row does not have the Tier 2 columns")
    return cells


def _field_spans(line: str) -> list[tuple[int, int, bool]]:
    spans: list[tuple[int, int, bool]] = []
    index = 0
    length = len(line)
    while index <= length:
        if index < length and line[index] == '"':
            start = index + 1
            cursor = start
            while cursor < length:
                if line[cursor] == '"':
                    if cursor + 1 < length and line[cursor + 1] == '"':
                        cursor += 2
                        continue
                    break
                cursor += 1
            if cursor >= length or line[cursor] != '"':
                raise ValueError("tier2 TSV has an unterminated quote")
            spans.append((start, cursor, True))
            index = cursor + 1
            if index >= length:
                break
            if line[index] != "\t":
                raise ValueError("tier2 TSV quote is not followed by a tab")
            index += 1
            if index == length:
                spans.append((length, length, False))
                break
            continue
        start = index
        while index < length and line[index] != "\t":
            index += 1
        spans.append((start, index, False))
        if index >= length:
            break
        index += 1
        if index == length:
            spans.append((length, length, False))
            break
    if len(spans) != len(TIER2_CONTENT_FIELDS):
        raise ValueError("tier2 row does not have the Tier 2 columns")
    return spans


if __name__ == "__main__":
    sys.exit(main())
