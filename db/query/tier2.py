"""Tier 2 Observable Reality. Read-only. Corroboration, not Scripture.

Rows come from ``tier2_observable_reality``. That table is not
``tier2_statement_veracity``. These functions return only
``verification_status = 'verified'`` rows, and every row is tagged
``tier = 2``. A verified row may sit beside a Tier 1 result that has
spoken. It does not answer a search when Tier 1 is silent, and it is
not a Tier 1 hit.

``tier2_content_sha256`` is the canonical digest the loader stores.
The digest covers the content fields, including ``assumptions_flagged``.
It does not cover ``id``, ``created_at``, or itself. An empty flag list
is part of the digest, so adding a flag changes the hash.

``corroborated_verses`` may be empty. An empty tuple is an unanchored row:
``search_tier2`` can return it, and ``get_tier2_for_verses`` does not,
because an empty array does not overlap a verse id. An unanchored row is
still Tier 2 corroboration. It is not a Tier 1 hit.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, LiteralString

import psycopg

Category = Literal["archaeology", "manuscript", "historical_record", "observational_science"]
VerificationStatus = Literal["verified", "disputed", "retired"]

TIER2_CONTENT_FIELDS: tuple[str, ...] = (
    "slug",
    "category",
    "title",
    "summary",
    "date_discovered",
    "historical_period",
    "location",
    "primary_source",
    "corroborated_verses",
    "verification_status",
    "assumptions_flagged",
)
_CATEGORIES = frozenset({"archaeology", "manuscript", "historical_record", "observational_science"})
_STATUSES = frozenset({"verified", "disputed", "retired"})
_VERSE_ID = re.compile(r"^[0-9A-Z]{2,4}\.[0-9]+\.[0-9]+$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_ASSUMPTION = re.compile(r"^[a-z][a-z0-9_]*$")
_OPTIONAL = frozenset({"date_discovered", "historical_period", "location"})

_SEARCH: LiteralString = """
SELECT
    id,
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
WHERE verification_status = 'verified'
  AND to_tsvector('english', title || ' ' || summary) @@ phraseto_tsquery('english', %s)
  AND (%s::text IS NULL OR category = %s)
  AND (%s::text IS NULL OR %s = ANY(corroborated_verses))
ORDER BY ts_rank_cd(
        to_tsvector('english', title || ' ' || summary),
        phraseto_tsquery('english', %s)
    ) DESC,
    slug ASC
LIMIT %s
"""

_BY_VERSES: LiteralString = """
SELECT
    id,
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
WHERE verification_status = 'verified'
  AND corroborated_verses && %s
ORDER BY slug ASC
"""


@dataclass(frozen=True, slots=True)
class Tier2Record:
    """One verified Observable Reality row. ``tier`` is 2 on every record."""

    id: int
    slug: str
    category: Category
    title: str
    summary: str
    date_discovered: str | None
    historical_period: str | None
    location: str | None
    primary_source: str
    corroborated_verses: tuple[str, ...]
    assumptions_flagged: tuple[str, ...]
    verification_status: Literal["verified"]
    content_sha256: str
    tier: Literal[2] = 2


def tier2_content_sha256(
    *,
    slug: str,
    category: str,
    title: str,
    summary: str,
    date_discovered: str | None,
    historical_period: str | None,
    location: str | None,
    primary_source: str,
    corroborated_verses: Sequence[str],
    verification_status: str,
    assumptions_flagged: Sequence[str],
) -> str:
    """SHA-256 hex of the canonical field lines.

    Lines are ``key=value`` in ``TIER2_CONTENT_FIELDS`` order, UTF-8, with
    one trailing newline. None is an empty value. Verse ids stay in the
    given order and are joined with a comma. Assumption flags stay in the
    given order and are joined with a comma. An empty flag list is an
    empty value, and it still occupies its line.
    """
    values = {
        "slug": slug,
        "category": category,
        "title": title,
        "summary": summary,
        "date_discovered": date_discovered,
        "historical_period": historical_period,
        "location": location,
        "primary_source": primary_source,
        "corroborated_verses": tuple(corroborated_verses),
        "verification_status": verification_status,
        "assumptions_flagged": tuple(assumptions_flagged),
    }
    lines: list[str] = []
    for key in TIER2_CONTENT_FIELDS:
        if key == "corroborated_verses":
            text = ",".join(_verse_tuple(values[key], key))
        elif key == "assumptions_flagged":
            text = ",".join(_assumption_tuple(values[key], key))
        else:
            text = _field_text(values[key], key)
        lines.append(f"{key}={text}")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def search_tier2(
    conn: psycopg.Connection[dict[str, Any]],
    query: str,
    limit: int = 10,
    *,
    category: str | None = None,
    verse_id: str | None = None,
) -> tuple[Tier2Record, ...]:
    """Verified rows whose title or summary matches the English phrase.

    ``limit`` is an integer from 1 to 100. Each row is tagged ``tier = 2``.
    ``category`` limits the row to one Observable Reality category.
    ``verse_id`` limits the row to that corroborated verse.
    Omitted filters do not change the phrase match. Disputed and retired
    rows are not returned.
    """
    text = _query(query)
    bounded = _limit(limit)
    category_filter = _category_filter(category)
    verse_filter = _verse_filter(verse_id)
    with conn.cursor() as cur:
        cur.execute(
            _SEARCH,
            (text, category_filter, category_filter, verse_filter, verse_filter, text, bounded),
        )
        fetched = cur.fetchall()
    return tuple(_record(row) for row in fetched)


def get_tier2_for_verses(
    conn: psycopg.Connection[dict[str, Any]],
    verse_ids: Sequence[str],
) -> tuple[Tier2Record, ...]:
    """Verified rows whose ``corroborated_verses`` overlap ``verse_ids``.

    An unknown verse id matches nothing. Duplicate ids are read once.
    Each row is tagged ``tier = 2``.
    """
    ids = _query_verse_ids(verse_ids)
    if not ids:
        return ()
    with conn.cursor() as cur:
        cur.execute(_BY_VERSES, (list(ids),))
        fetched = cur.fetchall()
    return tuple(_record(row) for row in fetched)


def _record(row: object) -> Tier2Record:
    mapping = _mapping(row)
    slug = _required(mapping.get("slug"), "slug")
    category = _category(mapping.get("category"), slug)
    title = _required(mapping.get("title"), f"{slug} title")
    summary = _required(mapping.get("summary"), f"{slug} summary")
    primary_source = _required(mapping.get("primary_source"), f"{slug} primary_source")
    verses = _verse_tuple(mapping.get("corroborated_verses"), f"{slug} corroborated_verses")
    assumptions = _assumption_tuple(mapping.get("assumptions_flagged"), f"{slug} assumptions_flagged")
    status = _required(mapping.get("verification_status"), f"{slug} verification_status")
    if status != "verified":
        raise ValueError(f"{slug} is not a verified Tier 2 row")
    digest = _required(mapping.get("content_sha256"), f"{slug} content_sha256")
    if _SHA.fullmatch(digest) is None:
        raise ValueError(f"{slug} content_sha256 is not 64 hex characters")
    record_id = mapping.get("id")
    if type(record_id) is not int:
        raise ValueError(f"{slug} id is missing")
    record = Tier2Record(
        id=record_id,
        slug=slug,
        category=category,
        title=title,
        summary=summary,
        date_discovered=_optional(mapping.get("date_discovered"), f"{slug} date_discovered"),
        historical_period=_optional(mapping.get("historical_period"), f"{slug} historical_period"),
        location=_optional(mapping.get("location"), f"{slug} location"),
        primary_source=primary_source,
        corroborated_verses=verses,
        assumptions_flagged=assumptions,
        verification_status="verified",
        content_sha256=digest,
        tier=2,
    )
    expected = tier2_content_sha256(
        slug=record.slug,
        category=record.category,
        title=record.title,
        summary=record.summary,
        date_discovered=record.date_discovered,
        historical_period=record.historical_period,
        location=record.location,
        primary_source=record.primary_source,
        corroborated_verses=record.corroborated_verses,
        verification_status=record.verification_status,
        assumptions_flagged=record.assumptions_flagged,
    )
    if expected != record.content_sha256:
        raise ValueError(f"{slug} content_sha256 does not match its stored content")
    return record


def _field_text(value: object, key: str) -> str:
    if key in _OPTIONAL:
        return _optional(value, key) or ""
    if key == "category":
        return _category(value, key)
    if key == "verification_status":
        text = _required(value, key)
        if text not in _STATUSES:
            raise ValueError(f"{key} is not a Tier 2 verification status")
        return text
    if key == "slug":
        text = _required(value, key)
        if re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", text) is None:
            raise ValueError(f"slug {text} is not a Tier 2 slug")
        return text
    return _required(value, key)


def _category_filter(value: str | None) -> str | None:
    if value is None:
        return None
    return _category(value, "category")


def _verse_filter(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("verse_id must be a verse id")
    verse_id = value.strip()
    if _VERSE_ID.fullmatch(verse_id) is None:
        raise ValueError("verse_id is not a book.chapter.verse id")
    return verse_id


def _category(value: object, where: str) -> Category:
    text = _required(value, where)
    if text not in _CATEGORIES:
        raise ValueError(f"{where} is not a Tier 2 category")
    if text == "archaeology":
        return "archaeology"
    if text == "manuscript":
        return "manuscript"
    if text == "historical_record":
        return "historical_record"
    return "observational_science"


def _verse_tuple(value: object, where: str) -> tuple[str, ...]:
    return _collect_verse_ids(value, where, reject_duplicates=True)


def _assumption_tuple(value: object, where: str) -> tuple[str, ...]:
    """Lowercase tokens, in the given order. Duplicates are rejected."""
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError(f"{where} must be assumption flags")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{where} must be assumption flags")
        flag = item.strip()
        if _ASSUMPTION.fullmatch(flag) is None:
            raise ValueError(f"{where} has a flag that is not a lowercase token")
        if flag in seen:
            raise ValueError(f"{where} repeats {flag}")
        seen.add(flag)
        found.append(flag)
    return tuple(found)


def _query_verse_ids(value: Sequence[str]) -> tuple[str, ...]:
    return _collect_verse_ids(value, "verse_ids", reject_duplicates=False)


def _collect_verse_ids(value: object, where: str, *, reject_duplicates: bool) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError(f"{where} must be verse ids")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{where} must be verse ids")
        verse_id = item.strip()
        if verse_id == "" or "\x00" in verse_id or _VERSE_ID.fullmatch(verse_id) is None:
            raise ValueError(f"{where} has a verse id that is not a book.chapter.verse id")
        if verse_id in seen:
            if reject_duplicates:
                raise ValueError(f"{where} repeats {verse_id}")
            continue
        seen.add(verse_id)
        found.append(verse_id)
    return tuple(found)


def _query(value: object) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("query must be text")
    text = " ".join(value.split())
    if text == "":
        raise ValueError("query must be text")
    return text


def _limit(value: object) -> int:
    if type(value) is not int or value < 1 or value > 100:
        raise ValueError("limit must be an integer from 1 to 100")
    return value


def _required(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Expected text at {where}")
    text = value.strip()
    if text == "" or "\n" in text or "\t" in text or "\x00" in text:
        raise ValueError(f"Expected a single line at {where}")
    return text


def _optional(value: object, where: str) -> str | None:
    if value is None:
        return None
    text = _required(value, where)
    return text


def _mapping(row: object) -> dict[str, object]:
    if not isinstance(row, dict):
        raise ValueError("Expected a Tier 2 row")
    return row
