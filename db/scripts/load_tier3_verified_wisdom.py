#!/usr/bin/env python3
"""Load db/data/tier3_verified_wisdom.tsv into tier3_verified_wisdom.

The load is idempotent. Slugs that are no longer in the TSV are deleted
before the upsert, in the same transaction, so a renamed slug does not
collide with url. Each slug is then inserted or updated. created_at is
left in place on conflict. referenced_verses may be empty; an empty cell
is stored as '{}' and is not checked against verses. Every non-empty verse
id is checked against verses before any write. content_sha256 is the
canonical digest from db/query/tier3.py, and the transaction rolls back
if the TSV digest or the stored row does not match that digest.

This table is Tier 3 Verified Wisdom. It stores metadata only. It is not
Tier 1 and it is not tier2_observable_reality.

Usage, from the monorepo root:
  python3 db/scripts/load_tier3_verified_wisdom.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.tier3 import TIER3_CONTENT_FIELDS, tier3_content_sha256  # noqa: E402

TSV_PATH = ROOT / "db" / "data" / "tier3_verified_wisdom.tsv"
TSV_FIELDS = (*TIER3_CONTENT_FIELDS, "content_sha256")

_VERSE_SQL: LiteralString = "SELECT id FROM verses WHERE id = ANY(%s)"
_DELETE_ABSENT: LiteralString = """
DELETE FROM tier3_verified_wisdom
WHERE NOT (slug = ANY(%s))
"""
_UPSERT: LiteralString = """
INSERT INTO tier3_verified_wisdom (
    slug,
    source_org,
    title,
    author,
    publish_date,
    url,
    summary_meta,
    topic_tags,
    referenced_verses,
    verification_status,
    content_sha256
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (slug) DO UPDATE SET
    source_org = EXCLUDED.source_org,
    title = EXCLUDED.title,
    author = EXCLUDED.author,
    publish_date = EXCLUDED.publish_date,
    url = EXCLUDED.url,
    summary_meta = EXCLUDED.summary_meta,
    topic_tags = EXCLUDED.topic_tags,
    referenced_verses = EXCLUDED.referenced_verses,
    verification_status = EXCLUDED.verification_status,
    content_sha256 = EXCLUDED.content_sha256,
    updated_at = NOW()
"""
_READ: LiteralString = """
SELECT
    slug,
    source_org,
    title,
    author,
    publish_date,
    url,
    summary_meta,
    topic_tags,
    referenced_verses,
    verification_status,
    content_sha256
FROM tier3_verified_wisdom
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
        print(f"[tier3] {exc}", file=sys.stderr)
        return 1
    print(f"[tier3] loaded {len(rows)} verified-wisdom rows; removed {removed} absent slug(s)")
    return 0


def read_tsv(path: Path) -> tuple[dict[str, Any], ...]:
    """Return parsed content rows whose file digest matches the canonical digest."""
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError("tier3 TSV must be LF-only")
    lines = raw.decode("utf-8").splitlines()
    if not lines or tuple(lines[0].split("\t")) != TSV_FIELDS:
        raise ValueError("tier3 TSV header does not match the Tier 3 fields")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    urls: set[str] = set()
    for line_no, line in enumerate(lines[1:], start=2):
        cells = line.split("\t")
        if len(cells) != len(TSV_FIELDS):
            raise ValueError(f"line {line_no} has {len(cells)} columns")
        raw_row = dict(zip(TSV_FIELDS, cells, strict=True))
        row = _parse_row(raw_row, line_no)
        slug = str(row["slug"])
        url = str(row["url"])
        if slug in seen:
            raise ValueError(f"line {line_no} repeats slug {slug}")
        if url in urls:
            raise ValueError(f"line {line_no} repeats url {url}")
        seen.add(slug)
        urls.add(url)
        rows.append(row)
    if not rows:
        raise ValueError("tier3 TSV has no rows")
    return tuple(rows)


def apply_rows(conn: Any, rows: tuple[dict[str, Any], ...]) -> int:
    """Delete absent slugs, upsert one TSV snapshot, and roll back on mismatch."""
    wanted = sorted({verse_id for row in rows for verse_id in row["referenced_verses"]})
    found: set[str] = set()
    if wanted:
        with conn.cursor() as cur:
            cur.execute(_VERSE_SQL, (wanted,))
            found = _id_set(cur.fetchall())
    missing = [verse_id for verse_id in wanted if verse_id not in found]
    if missing:
        raise ValueError("verse ids are not in verses: " + ", ".join(missing))
    with conn.cursor() as cur:
        slugs = [str(row["slug"]) for row in rows]
        cur.execute(_DELETE_ABSENT, (slugs,))
        removed = cur.rowcount
        for row in rows:
            cur.execute(
                _UPSERT,
                (
                    row["slug"],
                    row["source_org"],
                    row["title"],
                    row["author"],
                    row["publish_date"],
                    row["url"],
                    row["summary_meta"],
                    list(row["topic_tags"]),
                    list(row["referenced_verses"]),
                    row["verification_status"],
                    row["content_sha256"],
                ),
            )
        cur.execute(_READ, (slugs,))
        stored = cur.fetchall()
    _require_round_trip(rows, stored)
    return removed


def _parse_row(raw_row: dict[str, str], line_no: int) -> dict[str, Any]:
    values: dict[str, str | None] = {}
    for key in TIER3_CONTENT_FIELDS:
        cell = raw_row.get(key)
        if cell is None:
            raise ValueError(f"line {line_no} is missing {key}")
        text = cell.strip()
        if key in ("topic_tags", "referenced_verses"):
            continue
        if key in ("author", "publish_date"):
            values[key] = text or None
        else:
            values[key] = text
    tag_cell = (raw_row.get("topic_tags") or "").strip()
    tags = tuple(part.strip() for part in tag_cell.split("|")) if tag_cell else ()
    verse_cell = (raw_row.get("referenced_verses") or "").strip()
    verses = tuple(part.strip() for part in verse_cell.split("|")) if verse_cell else ()
    file_sha = (raw_row.get("content_sha256") or "").strip()
    try:
        digest = tier3_content_sha256(
            slug=values["slug"] or "",
            source_org=values["source_org"] or "",
            title=values["title"] or "",
            author=values["author"],
            publish_date=values["publish_date"],
            url=values["url"] or "",
            summary_meta=values["summary_meta"] or "",
            topic_tags=tags,
            referenced_verses=verses,
            verification_status=values["verification_status"] or "",
        )
    except ValueError as exc:
        raise ValueError(f"line {line_no}: {exc}") from exc
    if file_sha != digest:
        raise ValueError(f"line {line_no} content_sha256 does not match its content")
    if values["verification_status"] != "triaged":
        raise ValueError(f"line {line_no} verification_status is not triaged")
    return {
        "slug": values["slug"],
        "source_org": values["source_org"],
        "title": values["title"],
        "author": values["author"],
        "publish_date": values["publish_date"],
        "url": values["url"],
        "summary_meta": values["summary_meta"],
        "topic_tags": tags,
        "referenced_verses": verses,
        "verification_status": values["verification_status"],
        "content_sha256": digest,
    }


def _require_round_trip(rows: tuple[dict[str, Any], ...], stored: object) -> None:
    if not isinstance(stored, list) or len(stored) != len(rows):
        raise ValueError("stored Tier 3 row count does not match the TSV")
    by_slug = {str(row["slug"]): row for row in rows}
    seen: set[str] = set()
    for item in stored:
        if not isinstance(item, dict):
            raise ValueError("stored Tier 3 row is not a mapping")
        slug = item.get("slug")
        if not isinstance(slug, str) or slug not in by_slug:
            raise ValueError("stored Tier 3 slug was not in the TSV")
        seen.add(slug)
        expected = by_slug[slug]
        got_tags = _text_list(item.get("topic_tags"), slug, "topic_tags")
        got_verses = _text_list(item.get("referenced_verses"), slug, "referenced_verses")
        if got_tags != list(expected["topic_tags"]):
            raise ValueError(f"{slug} topic_tags did not round-trip")
        if got_verses != list(expected["referenced_verses"]):
            raise ValueError(f"{slug} referenced_verses did not round-trip")
        digest = tier3_content_sha256(
            slug=slug,
            source_org=_text(item.get("source_org"), slug),
            title=_text(item.get("title"), slug),
            author=_optional(item.get("author")),
            publish_date=_optional(item.get("publish_date")),
            url=_text(item.get("url"), slug),
            summary_meta=_text(item.get("summary_meta"), slug),
            topic_tags=tuple(got_tags),
            referenced_verses=tuple(got_verses),
            verification_status=_text(item.get("verification_status"), slug),
        )
        stored_sha = item.get("content_sha256")
        if not isinstance(stored_sha, str) or stored_sha.strip() != digest or digest != expected["content_sha256"]:
            raise ValueError(f"{slug} content_sha256 does not match its stored content")
    if seen != set(by_slug):
        raise ValueError("stored Tier 3 slugs do not match the TSV")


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
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{slug} {field} did not round-trip")
        items.append(item)
    return items


def _text(value: object, slug: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{slug} round-trip is missing text")
    return value.strip()


def _optional(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("optional Tier 3 field is not text")
    text = value.strip()
    return text or None


if __name__ == "__main__":
    sys.exit(main())
