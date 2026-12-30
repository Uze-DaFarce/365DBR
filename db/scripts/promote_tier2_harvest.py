#!/usr/bin/env python3
"""Append harvested Tier 2 catalog rows that are not already in the master TSV.

Reads the stage 1a, 1b, and 2 harvest files under db/temp/tier2_harvest/.
A row is a duplicate when its slug, its normalized title, or a catalog
identifier is already present. Catalog identifiers include Gregory-Aland
numbers (P52, P46), Dead Sea Scroll numbers (1QIsaa, 4Q112), and museum
numbers (BM 90920). Existing lines in db/data/tier2_observable_reality.tsv
are never rewritten.

Every corroborated verse id is checked against verses. A row with no verse
ids, or with an id that is not in verses, is not appended. The reader treats
an empty verse list as an invalid verified row.

The append is LF-only and idempotent. A second run adds nothing.

Usage, from the monorepo root:
  python3 db/scripts/promote_tier2_harvest.py
"""

from __future__ import annotations

import csv
import re
import sys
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


def main() -> int:
    try:
        original = _master_bytes(MASTER_PATH)
        master_rows = _read_tsv(MASTER_PATH)
        known = _index(master_rows)
        conn = get_connection()
        try:
            accepted, reports = _merge(conn, known)
        finally:
            conn.close()
        _append_rows(MASTER_PATH, original, accepted)
    except ValueError as exc:
        print(f"[promote] {exc}", file=sys.stderr)
        return 1
    for report in reports:
        print(report)
    print(f"[promote] total added={len(accepted)}")
    return 0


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
    """Return duplicate, empty, an invalid-row reason, or an empty string to keep."""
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
    if not verses:
        return "empty"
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


if __name__ == "__main__":
    sys.exit(main())
