#!/usr/bin/env python3
"""Load db/data/tier2_observable_reality.tsv into tier2_observable_reality.

The load is idempotent. Each slug is inserted or updated. created_at is
left in place on conflict. Slugs that are no longer in the TSV are deleted
in the same transaction, so a removed duplicate does not linger. corroborated_verses
may be empty; an empty cell is stored as '{}' and is not checked against verses.
Every non-empty verse id is checked against verses before any write.
assumptions_flagged is a pipe-separated list of lowercase tokens in the TSV
and a text array in Postgres. content_sha256 is the canonical digest from
db/query/tier2.py, and the transaction rolls back if the stored row does not
match that digest.

This table is Tier 2 Observable Reality. It is not tier2_statement_veracity.

Usage, from the monorepo root:
  python3 db/scripts/load_tier2_observable_reality.py
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.tier2 import TIER2_CONTENT_FIELDS, tier2_content_sha256  # noqa: E402

TSV_PATH = ROOT / "db" / "data" / "tier2_observable_reality.tsv"

_VERSE_SQL: LiteralString = "SELECT id FROM verses WHERE id = ANY(%s)"
_UPSERT: LiteralString = """
INSERT INTO tier2_observable_reality (
    slug,
    category,
    title,
    summary,
    date_discovered,
    historical_period,
    location,
    primary_source,
    corroborated_verses,
    verification_status,
    assumptions_flagged,
    content_sha256
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (slug) DO UPDATE SET
    category = EXCLUDED.category,
    title = EXCLUDED.title,
    summary = EXCLUDED.summary,
    date_discovered = EXCLUDED.date_discovered,
    historical_period = EXCLUDED.historical_period,
    location = EXCLUDED.location,
    primary_source = EXCLUDED.primary_source,
    corroborated_verses = EXCLUDED.corroborated_verses,
    verification_status = EXCLUDED.verification_status,
    assumptions_flagged = EXCLUDED.assumptions_flagged,
    content_sha256 = EXCLUDED.content_sha256
"""
_DELETE_ABSENT: LiteralString = """
DELETE FROM tier2_observable_reality
WHERE NOT (slug = ANY(%s))
"""
_READ: LiteralString = """
SELECT
    slug,
    category,
    title,
    summary,
    date_discovered,
    historical_period,
    location,
    primary_source,
    corroborated_verses,
    assumptions_flagged,
    verification_status,
    content_sha256
FROM tier2_observable_reality
WHERE slug = ANY(%s)
ORDER BY slug
"""


def main() -> int:
    removed = 0
    try:
        rows = read_tsv(TSV_PATH)
        conn = get_connection()
        try:
            with conn.transaction():
                removed = apply_rows(conn, rows)
        finally:
            conn.close()
    except ValueError as exc:
        print(f"[tier2] {exc}", file=sys.stderr)
        return 1
    print(f"[tier2] loaded {len(rows)} observable-reality rows; removed {removed} absent slug(s)")
    return 0


def read_tsv(path: Path) -> tuple[dict[str, Any], ...]:
    """Return parsed content rows with their canonical digests."""
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError("tier2 TSV must be LF-only")
    text = raw.decode("utf-8")
    reader = csv.DictReader(text.splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != TIER2_CONTENT_FIELDS:
        raise ValueError("tier2 TSV header does not match TIER2_CONTENT_FIELDS")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line_no, raw_row in enumerate(reader, start=2):
        row = _parse_row(raw_row, line_no)
        slug = str(row["slug"])
        if slug in seen:
            raise ValueError(f"line {line_no} repeats slug {slug}")
        seen.add(slug)
        rows.append(row)
    if not rows:
        raise ValueError("tier2 TSV has no rows")
    return tuple(rows)


def apply_rows(conn: Any, rows: tuple[dict[str, Any], ...]) -> int:
    """Upsert one TSV snapshot and delete absent slugs. Rolls back on mismatch."""
    wanted = sorted({verse_id for row in rows for verse_id in row["corroborated_verses"]})
    found: set[str] = set()
    if wanted:
        with conn.cursor() as cur:
            cur.execute(_VERSE_SQL, (wanted,))
            found = _id_set(cur.fetchall())
    missing = [verse_id for verse_id in wanted if verse_id not in found]
    if missing:
        raise ValueError("verse ids are not in verses: " + ", ".join(missing))
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                _UPSERT,
                (
                    row["slug"],
                    row["category"],
                    row["title"],
                    row["summary"],
                    row["date_discovered"],
                    row["historical_period"],
                    row["location"],
                    row["primary_source"],
                    list(row["corroborated_verses"]),
                    row["verification_status"],
                    list(row["assumptions_flagged"]),
                    row["content_sha256"],
                ),
            )
        slugs = [str(row["slug"]) for row in rows]
        cur.execute(_DELETE_ABSENT, (slugs,))
        removed = cur.rowcount
        cur.execute(_READ, (slugs,))
        stored = cur.fetchall()
    _require_round_trip(rows, stored)
    return removed


def _parse_row(raw_row: dict[str, str | None], line_no: int) -> dict[str, Any]:
    values: dict[str, str | None] = {}
    for key in TIER2_CONTENT_FIELDS:
        cell = raw_row.get(key)
        if cell is None:
            raise ValueError(f"line {line_no} is missing {key}")
        text = cell.strip()
        if key in ("corroborated_verses", "assumptions_flagged"):
            continue
        if key in ("date_discovered", "historical_period", "location"):
            values[key] = text or None
        else:
            values[key] = text
    verse_cell = (raw_row.get("corroborated_verses") or "").strip()
    verses = tuple(part.strip() for part in verse_cell.split("|")) if verse_cell else ()
    flag_cell = (raw_row.get("assumptions_flagged") or "").strip()
    flags = tuple(part.strip() for part in flag_cell.split("|")) if flag_cell else ()
    try:
        digest = tier2_content_sha256(
            slug=values["slug"] or "",
            category=values["category"] or "",
            title=values["title"] or "",
            summary=values["summary"] or "",
            date_discovered=values["date_discovered"],
            historical_period=values["historical_period"],
            location=values["location"],
            primary_source=values["primary_source"] or "",
            corroborated_verses=verses,
            verification_status=values["verification_status"] or "",
            assumptions_flagged=flags,
        )
    except ValueError as exc:
        raise ValueError(f"line {line_no}: {exc}") from exc
    return {
        "slug": values["slug"],
        "category": values["category"],
        "title": values["title"],
        "summary": values["summary"],
        "date_discovered": values["date_discovered"],
        "historical_period": values["historical_period"],
        "location": values["location"],
        "primary_source": values["primary_source"],
        "corroborated_verses": verses,
        "verification_status": values["verification_status"],
        "assumptions_flagged": flags,
        "content_sha256": digest,
    }


def _require_round_trip(rows: tuple[dict[str, Any], ...], stored: object) -> None:
    if not isinstance(stored, list) or len(stored) != len(rows):
        raise ValueError("stored Tier 2 row count does not match the TSV")
    by_slug = {str(row["slug"]): row for row in rows}
    seen: set[str] = set()
    for item in stored:
        if not isinstance(item, dict):
            raise ValueError("stored Tier 2 row is not a mapping")
        slug = item.get("slug")
        if not isinstance(slug, str) or slug not in by_slug:
            raise ValueError("stored Tier 2 slug was not in the TSV")
        seen.add(slug)
        expected = by_slug[slug]
        got_verses = item.get("corroborated_verses")
        if not isinstance(got_verses, list) or got_verses != list(expected["corroborated_verses"]):
            raise ValueError(f"{slug} corroborated_verses did not round-trip")
        got_flags = _text_list(item.get("assumptions_flagged"), slug, "assumptions_flagged")
        if got_flags != list(expected["assumptions_flagged"]):
            raise ValueError(f"{slug} assumptions_flagged did not round-trip")
        digest = tier2_content_sha256(
            slug=slug,
            category=_text(item.get("category"), slug),
            title=_text(item.get("title"), slug),
            summary=_text(item.get("summary"), slug),
            date_discovered=_optional(item.get("date_discovered")),
            historical_period=_optional(item.get("historical_period")),
            location=_optional(item.get("location")),
            primary_source=_text(item.get("primary_source"), slug),
            corroborated_verses=tuple(expected["corroborated_verses"]),
            verification_status=_text(item.get("verification_status"), slug),
            assumptions_flagged=tuple(got_flags),
        )
        stored_sha = item.get("content_sha256")
        if not isinstance(stored_sha, str) or stored_sha.strip() != digest or digest != expected["content_sha256"]:
            raise ValueError(f"{slug} content_sha256 does not match its stored content")
    if seen != set(by_slug):
        raise ValueError("stored Tier 2 slugs do not match the TSV")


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


def _text_list(value: object, slug: str, field: str) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{slug} {field} did not round-trip")
    flags: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{slug} {field} did not round-trip")
        flags.append(item)
    return flags


def _text(value: object, slug: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{slug} round-trip is missing text")
    return value.strip()


def _optional(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("optional Tier 2 field is not text")
    text = value.strip()
    return text or None


if __name__ == "__main__":
    sys.exit(main())
