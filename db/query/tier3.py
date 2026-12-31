"""Tier 3 Verified Wisdom. Read-only. Metadata, not Scripture.

Rows come from ``tier3_verified_wisdom``. The table stores title, author,
date, source, url, summary metadata, topic tags, and verse ids. It does
not store an article body. These functions return only
``verification_status`` of ``triaged`` or ``verified``. Every row is tagged
``tier = 3`` and ``kind = verified_wisdom``.

A Tier 3 row is not a Tier 1 hit and not a Tier 2 hit. Bleed does not let
it corroborate. Silence does not let it answer. A claim that conflicts
with Tier 1 stays blocked. ``get_tier3_for_verses`` returns metadata for
verses Tier 1 has already spoken. It does not answer a silent search.

``tier3_content_sha256`` is the canonical digest the loader stores.
The digest covers the content fields. It does not cover ``id``,
``created_at``, ``updated_at``, or itself. An empty tag list and an empty
verse list are part of the digest.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, LiteralString

import psycopg

SourceOrg = Literal["AiG", "ARJ", "CRSQ", "ICR"]
VisibleStatus = Literal["triaged", "verified"]
SearchMode = Literal["phrase", "keyword"]

TIER3_CONTENT_FIELDS: tuple[str, ...] = (
    "slug",
    "source_org",
    "title",
    "author",
    "publish_date",
    "url",
    "summary_meta",
    "topic_tags",
    "referenced_verses",
    "verification_status",
)
_ORGS = frozenset({"AiG", "ARJ", "CRSQ", "ICR"})
_STATUSES = frozenset({"triaged", "verified", "disputed", "retired"})
_VISIBLE = frozenset({"triaged", "verified"})
_OPTIONAL = frozenset({"author", "publish_date"})
_VERSE_ID = re.compile(r"^[0-9A-Z]{2,4}\.[0-9]+\.[0-9]+$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TAG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_URL = re.compile(r"^https://\S+$")

_SEARCH_PHRASE: LiteralString = """
SELECT
    id,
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
WHERE verification_status IN ('triaged', 'verified')
  AND (
        (
            phraseto_tsquery('english', %s) <> ''::tsquery
            AND to_tsvector('english', title || ' ' || summary_meta) @@ phraseto_tsquery('english', %s)
        )
        OR (
            phraseto_tsquery('english', %s) = ''::tsquery
            AND (
                strpos(lower(title), lower(%s)) > 0
                OR strpos(lower(summary_meta), lower(%s)) > 0
            )
        )
      )
  AND (%s::text IS NULL OR source_org = %s)
  AND (%s::text IS NULL OR %s = ANY(referenced_verses))
ORDER BY
    CASE
        WHEN phraseto_tsquery('english', %s) = ''::tsquery THEN 1
        ELSE ts_rank_cd(
            to_tsvector('english', title || ' ' || summary_meta),
            phraseto_tsquery('english', %s)
        )
    END DESC,
    slug ASC
LIMIT %s
"""

_SEARCH_KEYWORD: LiteralString = """
SELECT
    id,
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
WHERE verification_status IN ('triaged', 'verified')
  AND (
        (
            plainto_tsquery('english', %s) <> ''::tsquery
            AND to_tsvector('english', title || ' ' || summary_meta) @@ plainto_tsquery('english', %s)
        )
        OR (
            plainto_tsquery('english', %s) = ''::tsquery
            AND (
                strpos(lower(title), lower(%s)) > 0
                OR strpos(lower(summary_meta), lower(%s)) > 0
            )
        )
      )
  AND (%s::text IS NULL OR source_org = %s)
  AND (%s::text IS NULL OR %s = ANY(referenced_verses))
ORDER BY
    CASE
        WHEN plainto_tsquery('english', %s) = ''::tsquery THEN 1
        ELSE ts_rank_cd(
            to_tsvector('english', title || ' ' || summary_meta),
            plainto_tsquery('english', %s)
        )
    END DESC,
    slug ASC
LIMIT %s
"""

_BY_VERSES: LiteralString = """
SELECT
    id,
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
WHERE verification_status IN ('triaged', 'verified')
  AND referenced_verses && %s
  AND (%s::text IS NULL OR source_org = %s)
ORDER BY slug ASC
"""


@dataclass(frozen=True, slots=True)
class Tier3Record:
    """One triaged or verified wisdom row. ``tier`` is 3 on every record."""

    id: int
    slug: str
    source_org: SourceOrg
    title: str
    author: str | None
    publish_date: str | None
    url: str
    summary_meta: str
    topic_tags: tuple[str, ...]
    referenced_verses: tuple[str, ...]
    verification_status: VisibleStatus
    content_sha256: str
    tier: Literal[3] = 3
    kind: Literal["verified_wisdom"] = "verified_wisdom"


def tier3_content_sha256(
    *,
    slug: str,
    source_org: str,
    title: str,
    author: str | None,
    publish_date: str | None,
    url: str,
    summary_meta: str,
    topic_tags: Sequence[str],
    referenced_verses: Sequence[str],
    verification_status: str,
) -> str:
    """SHA-256 hex of the canonical field lines.

    Lines are ``key=value`` in ``TIER3_CONTENT_FIELDS`` order, UTF-8, with
    one trailing newline. None is an empty value. Tags and verse ids stay
    in the given order and are joined with a comma. An empty list is an
    empty value, and it still occupies its line.
    """
    values: dict[str, object] = {
        "slug": slug,
        "source_org": source_org,
        "title": title,
        "author": author,
        "publish_date": publish_date,
        "url": url,
        "summary_meta": summary_meta,
        "topic_tags": tuple(topic_tags),
        "referenced_verses": tuple(referenced_verses),
        "verification_status": verification_status,
    }
    lines: list[str] = []
    for key in TIER3_CONTENT_FIELDS:
        if key == "topic_tags":
            text = ",".join(_tag_tuple(values[key], key))
        elif key == "referenced_verses":
            text = ",".join(_verse_tuple(values[key], key))
        else:
            text = _field_text(values[key], key)
        lines.append(f"{key}={text}")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def search_tier3(
    conn: psycopg.Connection[dict[str, Any]],
    query: str,
    limit: int = 10,
    *,
    source_org: str | None = None,
    verse_id: str | None = None,
    mode: SearchMode = "phrase",
) -> tuple[Tier3Record, ...]:
    """Triaged or verified rows whose title or summary matches.

    ``mode="phrase"`` uses an English phrase query, the same shape as
    ``search_tier2``. ``mode="keyword"`` requires each lexeme (English AND).
    A query whose words are all English stopwords is matched as a literal
    substring of the title or summary.
    ``source_org`` limits the row to AiG, ARJ, CRSQ, or ICR.
    ``verse_id`` limits the row to that referenced verse.
    ``limit`` is an integer from 1 to 100. Each row is tagged ``tier = 3``.
    Disputed and retired rows are not returned.
    """
    text = _query(query)
    bounded = _limit(limit)
    org = _org_filter(source_org)
    verse = _verse_filter(verse_id)
    sql = _search_sql(mode)
    with conn.cursor() as cur:
        cur.execute(sql, (text, text, text, text, text, org, org, verse, verse, text, text, bounded))
        fetched = cur.fetchall()
    return tuple(_record(row) for row in fetched)


def get_tier3_for_verses(
    conn: psycopg.Connection[dict[str, Any]],
    verse_ids: Sequence[str],
    *,
    source_org: str | None = None,
) -> tuple[Tier3Record, ...]:
    """Triaged or verified rows whose ``referenced_verses`` overlap ``verse_ids``.

    An unknown verse id matches nothing. Duplicate ids are read once.
    ``source_org`` limits the row to AiG, ARJ, CRSQ, or ICR.
    Each row is tagged ``tier = 3`` and ``kind = verified_wisdom``.
    These rows are metadata. They are not a Tier 1 answer.
    """
    ids = _query_verse_ids(verse_ids)
    if not ids:
        return ()
    org = _org_filter(source_org)
    with conn.cursor() as cur:
        cur.execute(_BY_VERSES, (list(ids), org, org))
        fetched = cur.fetchall()
    return tuple(_record(row) for row in fetched)


def _search_sql(mode: str) -> LiteralString:
    if mode == "phrase":
        return _SEARCH_PHRASE
    if mode == "keyword":
        return _SEARCH_KEYWORD
    raise ValueError("mode must be phrase or keyword")


def _record(row: object) -> Tier3Record:
    mapping = _mapping(row)
    slug = _slug(mapping.get("slug"), "slug")
    source_org = _source_org(mapping.get("source_org"), slug)
    title = _required(mapping.get("title"), f"{slug} title")
    summary = _required(mapping.get("summary_meta"), f"{slug} summary_meta")
    url = _url(mapping.get("url"), slug)
    tags = _tag_tuple(mapping.get("topic_tags"), f"{slug} topic_tags")
    verses = _verse_tuple(mapping.get("referenced_verses"), f"{slug} referenced_verses")
    status = _visible_status(mapping.get("verification_status"), slug)
    digest = _required(mapping.get("content_sha256"), f"{slug} content_sha256")
    if _SHA.fullmatch(digest) is None:
        raise ValueError(f"{slug} content_sha256 is not 64 hex characters")
    record_id = mapping.get("id")
    if type(record_id) is not int:
        raise ValueError(f"{slug} id is missing")
    record = Tier3Record(
        id=record_id,
        slug=slug,
        source_org=source_org,
        title=title,
        author=_optional(mapping.get("author"), f"{slug} author"),
        publish_date=_optional(mapping.get("publish_date"), f"{slug} publish_date"),
        url=url,
        summary_meta=summary,
        topic_tags=tags,
        referenced_verses=verses,
        verification_status=status,
        content_sha256=digest,
        tier=3,
        kind="verified_wisdom",
    )
    expected = tier3_content_sha256(
        slug=record.slug,
        source_org=record.source_org,
        title=record.title,
        author=record.author,
        publish_date=record.publish_date,
        url=record.url,
        summary_meta=record.summary_meta,
        topic_tags=record.topic_tags,
        referenced_verses=record.referenced_verses,
        verification_status=record.verification_status,
    )
    if expected != record.content_sha256:
        raise ValueError(f"{slug} content_sha256 does not match its stored content")
    return record


def _field_text(value: object, key: str) -> str:
    if key in _OPTIONAL:
        return _optional(value, key) or ""
    if key == "source_org":
        return _source_org(value, key)
    if key == "verification_status":
        text = _required(value, key)
        if text not in _STATUSES:
            raise ValueError(f"{key} is not a Tier 3 verification status")
        return text
    if key == "slug":
        return _slug(value, key)
    if key == "url":
        return _url(value, key)
    return _required(value, key)


def _source_org(value: object, where: str) -> SourceOrg:
    text = _required(value, where)
    if text not in _ORGS:
        raise ValueError(f"{where} is not a Tier 3 source org")
    if text == "AiG":
        return "AiG"
    if text == "ARJ":
        return "ARJ"
    if text == "CRSQ":
        return "CRSQ"
    return "ICR"


def _visible_status(value: object, where: str) -> VisibleStatus:
    text = _required(value, where)
    if text not in _VISIBLE:
        raise ValueError(f"{where} is not a visible Tier 3 status")
    if text == "triaged":
        return "triaged"
    return "verified"


def _slug(value: object, where: str) -> str:
    text = _required(value, where)
    if _SLUG.fullmatch(text) is None:
        raise ValueError(f"{where} is not a Tier 3 slug")
    return text


def _url(value: object, where: str) -> str:
    text = _required(value, where)
    if _URL.fullmatch(text) is None:
        raise ValueError(f"{where} is not an https url")
    return text


def _tag_tuple(value: object, where: str) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError(f"{where} must be topic tags")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{where} must be topic tags")
        tag = item.strip()
        if _TAG.fullmatch(tag) is None:
            raise ValueError(f"{where} has a tag that is not a lowercase token")
        if tag in seen:
            raise ValueError(f"{where} repeats {tag}")
        seen.add(tag)
        found.append(tag)
    return tuple(found)


def _verse_tuple(value: object, where: str) -> tuple[str, ...]:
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
            raise ValueError(f"{where} repeats {verse_id}")
        seen.add(verse_id)
        found.append(verse_id)
    return tuple(found)


def _query_verse_ids(value: Sequence[str]) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError("verse_ids must be verse ids")
    found: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ValueError("verse_ids must be verse ids")
        verse_id = item.strip()
        if verse_id == "" or "\x00" in verse_id or _VERSE_ID.fullmatch(verse_id) is None:
            raise ValueError("verse_ids has a verse id that is not a book.chapter.verse id")
        if verse_id in seen:
            continue
        seen.add(verse_id)
        found.append(verse_id)
    return tuple(found)


def _org_filter(value: str | None) -> str | None:
    if value is None:
        return None
    return _source_org(value, "source_org")


def _verse_filter(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("verse_id must be a verse id")
    verse_id = value.strip()
    if _VERSE_ID.fullmatch(verse_id) is None:
        raise ValueError("verse_id is not a book.chapter.verse id")
    return verse_id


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
        raise ValueError("Expected a Tier 3 row")
    return row
