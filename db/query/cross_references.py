"""Read-only Cross-Testament bridge.

The default read is Tier 1 ``cross_references`` only. That table holds
Vault-derived Level 1A explicit quotes (``source = 'vault-level-1a'``).
Level 1B LXX/root equivalents and TSK-1834 are Tier 3 study aids.
``tier2_external_cross_references`` holds TSK-1834; the legacy table name
stays. Pass ``include_tier2_external=True`` to attach those rows, each tagged
``unverified_external``. A Sola Scriptura query leaves the flag false.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, LiteralString

from .connection import get_connection as _get_connection

TierLabel = Literal["tier1", "unverified_external"]

_TIER1_FROM: LiteralString = """
SELECT
    cr.source_start,
    cr.source_end,
    cr.target_start,
    cr.target_end,
    cr.ref_type,
    cr.citation_formula,
    cr.note,
    sb.order_canonical AS source_order,
    ss.chapter AS source_chapter,
    ss.verse AS source_verse,
    tb.order_canonical AS target_order,
    ts.chapter AS target_chapter,
    ts.verse AS target_verse
FROM cross_references AS cr
JOIN verses AS ss ON ss.id = cr.source_start
JOIN books AS sb ON sb.code = ss.book_code
JOIN verses AS ts ON ts.id = cr.target_start
JOIN books AS tb ON tb.code = ts.book_code
"""

_TIER1_ORDER: LiteralString = """
ORDER BY sb.order_canonical, ss.chapter, ss.verse, ss.id,
         tb.order_canonical, ts.chapter, ts.verse, ts.id, cr.ref_type
"""

_TIER1_ALL: LiteralString = _TIER1_FROM + _TIER1_ORDER

_TIER1_BOOK: LiteralString = (
    _TIER1_FROM
    + """
WHERE EXISTS (
    SELECT 1
    FROM verses AS hit
    WHERE hit.book_code = %s
      AND (
          hit.id = cr.source_start
          OR hit.id = cr.source_end
          OR hit.id = cr.target_start
          OR hit.id = cr.target_end
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.source_start
                AND b.id = cr.source_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.target_start
                AND b.id = cr.target_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
      )
)
"""
    + _TIER1_ORDER
)

_TIER1_CHAPTER: LiteralString = (
    _TIER1_FROM
    + """
WHERE EXISTS (
    SELECT 1
    FROM verses AS hit
    WHERE hit.book_code = %s
      AND hit.chapter = %s
      AND (
          hit.id = cr.source_start
          OR hit.id = cr.source_end
          OR hit.id = cr.target_start
          OR hit.id = cr.target_end
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.source_start
                AND b.id = cr.source_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.target_start
                AND b.id = cr.target_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
      )
)
"""
    + _TIER1_ORDER
)

_TIER1_VERSE: LiteralString = (
    _TIER1_FROM
    + """
WHERE EXISTS (
    SELECT 1
    FROM verses AS hit
    WHERE hit.id = %s
      AND (
          hit.id = cr.source_start
          OR hit.id = cr.source_end
          OR hit.id = cr.target_start
          OR hit.id = cr.target_end
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.source_start
                AND b.id = cr.source_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
          OR EXISTS (
              SELECT 1
              FROM verses AS a
              JOIN verses AS b ON b.book_code = a.book_code
              WHERE a.id = cr.target_start
                AND b.id = cr.target_end
                AND hit.book_code = a.book_code
                AND hit.verse_order BETWEEN LEAST(a.verse_order, b.verse_order)
                                        AND GREATEST(a.verse_order, b.verse_order)
          )
      )
)
"""
    + _TIER1_ORDER
)

_TIER2_FROM: LiteralString = """
SELECT
    xr.source_start,
    xr.source_end,
    xr.target_start,
    xr.target_end,
    xr.external_source,
    xr.votes_or_weight,
    sb.order_canonical AS source_order,
    ss.chapter AS source_chapter,
    ss.verse AS source_verse,
    tb.order_canonical AS target_order,
    ts.chapter AS target_chapter,
    ts.verse AS target_verse
FROM tier2_external_cross_references AS xr
JOIN verses AS ss ON ss.id = xr.source_start
JOIN books AS sb ON sb.code = ss.book_code
JOIN verses AS ts ON ts.id = xr.target_start
JOIN books AS tb ON tb.code = ts.book_code
"""

_TIER2_ORDER: LiteralString = """
ORDER BY sb.order_canonical, ss.chapter, ss.verse, ss.id,
         tb.order_canonical, ts.chapter, ts.verse, ts.id, xr.external_source, xr.id
"""

_TIER2_BOOK: LiteralString = (
    _TIER2_FROM
    + """
WHERE xr.source_start IN (SELECT id FROM verses WHERE book_code = %s)
   OR xr.source_end IN (SELECT id FROM verses WHERE book_code = %s)
   OR xr.target_start IN (SELECT id FROM verses WHERE book_code = %s)
   OR xr.target_end IN (SELECT id FROM verses WHERE book_code = %s)
"""
    + _TIER2_ORDER
)

_TIER2_CHAPTER: LiteralString = (
    _TIER2_FROM
    + """
WHERE xr.source_start IN (SELECT id FROM verses WHERE book_code = %s AND chapter = %s)
   OR xr.source_end IN (SELECT id FROM verses WHERE book_code = %s AND chapter = %s)
   OR xr.target_start IN (SELECT id FROM verses WHERE book_code = %s AND chapter = %s)
   OR xr.target_end IN (SELECT id FROM verses WHERE book_code = %s AND chapter = %s)
"""
    + _TIER2_ORDER
)

_TIER2_VERSE: LiteralString = (
    _TIER2_FROM
    + """
WHERE xr.source_start = %s
   OR xr.source_end = %s
   OR xr.target_start = %s
   OR xr.target_end = %s
"""
    + _TIER2_ORDER
)


@dataclass(frozen=True, slots=True)
class CrossReference:
    """One bridge row.

    ``tier`` is ``tier1`` for Vault ``cross_references`` and
    ``unverified_external`` for the separate external table.
    """

    source_start: str
    source_end: str
    target_start: str
    target_end: str
    ref_type: str | None
    citation_formula: str | None
    note: str | None
    tier: TierLabel
    external_source: str | None = None
    votes_or_weight: int | None = None


def _text(row: dict[str, Any], key: str) -> str:
    value = row[key]
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"Expected text in column {key}")
    return value


def _optional_text(row: dict[str, Any], key: str) -> str | None:
    value = row[key]
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Expected text in column {key}")
    return value


def _optional_int(row: dict[str, Any], key: str) -> int | None:
    value = row[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"Expected integer in column {key}")
    return value


def _tier1_row(row: dict[str, Any]) -> CrossReference:
    return CrossReference(
        source_start=_text(row, "source_start"),
        source_end=_text(row, "source_end"),
        target_start=_text(row, "target_start"),
        target_end=_text(row, "target_end"),
        ref_type=_text(row, "ref_type"),
        citation_formula=_optional_text(row, "citation_formula"),
        note=_optional_text(row, "note"),
        tier="tier1",
        external_source=None,
        votes_or_weight=None,
    )


def _tier2_row(row: dict[str, Any]) -> CrossReference:
    return CrossReference(
        source_start=_text(row, "source_start"),
        source_end=_text(row, "source_end"),
        target_start=_text(row, "target_start"),
        target_end=_text(row, "target_end"),
        ref_type=None,
        citation_formula=None,
        note=None,
        tier="unverified_external",
        external_source=_text(row, "external_source"),
        votes_or_weight=_optional_int(row, "votes_or_weight"),
    )


def _fetch(conn: Any, sql: LiteralString, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        found = cur.fetchall()
    rows: list[dict[str, Any]] = []
    for row in found:
        if not isinstance(row, dict):
            raise ValueError("Postgres row was not a dict")
        rows.append(row)
    return rows


def _require_book(book: str) -> str:
    if not isinstance(book, str) or book.strip() == "" or book != book.strip():
        raise ValueError("book must be a vault book code")
    return book


def _require_chapter(chapter: int) -> int:
    if isinstance(chapter, bool) or not isinstance(chapter, int) or chapter < 1:
        raise ValueError("chapter must be a positive integer")
    return chapter


def _require_verse(verse_id: str) -> str:
    if not isinstance(verse_id, str) or verse_id.strip() == "" or verse_id != verse_id.strip():
        raise ValueError("verse_id must be a vault verse id")
    if "." not in verse_id:
        raise ValueError("verse_id must be a vault verse id")
    return verse_id


def list_cross_references(
    conn: Any | None = None,
    *,
    book: str | None = None,
    chapter: int | None = None,
    verse_id: str | None = None,
    include_tier2_external: bool = False,
) -> list[CrossReference]:
    """Return Vault cross-references.

    ``include_tier2_external`` defaults to false and does not read
    ``tier2_external_cross_references``. When true, a book or verse filter
    is required, and each external row is tagged ``unverified_external``.
    """
    if chapter is not None and book is None:
        raise ValueError("chapter requires book")
    if verse_id is not None and (book is not None or chapter is not None):
        raise ValueError("pass verse_id or book, not both")
    if include_tier2_external and book is None and verse_id is None:
        raise ValueError("include_tier2_external requires a book or verse_id filter")

    own_conn = conn is None
    if own_conn:
        conn = _get_connection()
    try:
        tier1_sql: LiteralString
        tier1_params: tuple[Any, ...]
        if verse_id is not None:
            verse = _require_verse(verse_id)
            tier1_sql = _TIER1_VERSE
            tier1_params = (verse,)
        elif book is not None and chapter is not None:
            tier1_sql = _TIER1_CHAPTER
            tier1_params = (_require_book(book), _require_chapter(chapter))
        elif book is not None:
            tier1_sql = _TIER1_BOOK
            tier1_params = (_require_book(book),)
        else:
            tier1_sql = _TIER1_ALL
            tier1_params = ()
        found = [_tier1_row(row) for row in _fetch(conn, tier1_sql, tier1_params)]
        if not include_tier2_external:
            return found
        tier2_sql: LiteralString
        tier2_params: tuple[Any, ...]
        if verse_id is not None:
            verse = _require_verse(verse_id)
            tier2_sql = _TIER2_VERSE
            tier2_params = (verse, verse, verse, verse)
        elif book is not None and chapter is not None:
            code = _require_book(book)
            number = _require_chapter(chapter)
            tier2_sql = _TIER2_CHAPTER
            tier2_params = (code, number, code, number, code, number, code, number)
        else:
            code = _require_book(book or "")
            tier2_sql = _TIER2_BOOK
            tier2_params = (code, code, code, code)
        found.extend(_tier2_row(row) for row in _fetch(conn, tier2_sql, tier2_params))
        return found
    finally:
        if own_conn and conn is not None:
            conn.close()
