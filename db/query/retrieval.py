"""Read-only verse retrieval with Tier 1 and Tier 2 veracity.

Scripture text is read from verses and verse_translations.
Attributions are read through veracity.py. Demo rows are not a source.

The result means the word is written. It does not mean God said it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import LiteralString

from .connection import get_connection
from .veracity import (
    SourceName,
    VeracityRecord,
    get_passage_attributions,
    get_verse_attributions,
    is_safe_divine_speech,
)

_COLUMNS = frozenset({"verse_id", "book", "chapter", "verse", "text"})

_SELECT: LiteralString = """
SELECT
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse,
    vt.text
FROM verses AS vs
JOIN books AS b ON b.code = vs.book_code
LEFT JOIN translations AS t ON t.code = %s
LEFT JOIN verse_translations AS vt
    ON vt.verse_id = vs.id AND vt.translation_id = t.id
"""
_ORDER: LiteralString = """
ORDER BY b.order_canonical, vs.chapter, vs.verse, vs.id
"""
_VERSE_SQL: LiteralString = _SELECT + "WHERE vs.id = %s\n" + _ORDER
_PASSAGE_SQL: LiteralString = (
    _SELECT
    + """WHERE vs.book_code = %s
  AND (vs.chapter, vs.verse) >= (%s, %s)
  AND (vs.chapter, vs.verse) <= (%s, %s)
"""
    + _ORDER
)


@dataclass(frozen=True, slots=True)
class _VerseText:
    verse_id: str
    book: str
    chapter: int
    verse: int
    text: str


@dataclass(frozen=True, slots=True)
class VerifiedVerse:
    """One canonical verse, its attributions, and the verse-level safety flags.

    Flags are fixed at retrieval. has_explicitly_refuted is true when any
    attribution is explicitly-refuted. has_nested_outer_frame is true when any
    attribution requires an outer frame. has_safe_divine_speech is true when
    any attribution word passes is_safe_divine_speech.
    """

    verse_id: str
    book: str
    chapter: int
    verse: int
    translation: str
    text: str
    attributions: list[VeracityRecord]
    has_explicitly_refuted: bool
    has_nested_outer_frame: bool
    has_safe_divine_speech: bool


def retrieve_verified_passage(
    book: str,
    start_chapter: int,
    start_verse: int,
    end_chapter: int,
    end_verse: int,
    translation: str = "KJV",
    veracity_source: SourceName = "static",
) -> list[VerifiedVerse]:
    """Inclusive passage text with attributions, in canonical order.

    Chapter and verse are compared as a pair, so the range continues across
    a chapter break. Each verse keeps its own attributions in word order.
    """
    code = _translation_code(translation)
    attributions = get_passage_attributions(
        book,
        start_chapter,
        start_verse,
        end_chapter,
        end_verse,
        source=veracity_source,
    )
    rows = _load_text(
        _PASSAGE_SQL,
        (code, book, start_chapter, start_verse, end_chapter, end_verse),
    )
    return _attach(rows, attributions, code, veracity_source)


def retrieve_verified_verse(
    verse_id: str,
    translation: str = "KJV",
    veracity_source: SourceName = "static",
) -> VerifiedVerse:
    """One verse, with the same text, attributions, and flags as the passage call."""
    code = _translation_code(translation)
    attributions = get_verse_attributions(verse_id, source=veracity_source)
    rows = _load_text(_VERSE_SQL, (code, verse_id))
    if len(rows) != 1 or rows[0].verse_id != verse_id:
        raise ValueError(f"No {code} text for verse {verse_id}")
    return _attach(rows, attributions, code, veracity_source)[0]


def _attach(
    rows: list[_VerseText],
    attributions: list[VeracityRecord],
    translation: str,
    source: SourceName,
) -> list[VerifiedVerse]:
    _require_canonical(rows)
    grouped: dict[str, list[VeracityRecord]] = {}
    for record in attributions:
        grouped.setdefault(record.verse_id, []).append(record)
    present = {row.verse_id for row in rows}
    for verse_id in grouped:
        if verse_id not in present:
            raise ValueError(f"Attribution has no verse text: {verse_id}")
    return [_verified(row, grouped.get(row.verse_id, []), translation, source) for row in rows]


def _verified(
    row: _VerseText,
    attributions: list[VeracityRecord],
    translation: str,
    source: SourceName,
) -> VerifiedVerse:
    if any(item.verse_id != row.verse_id for item in attributions):
        raise ValueError(f"Attribution verse_id does not match {row.verse_id}")
    owned = list(attributions)
    return VerifiedVerse(
        verse_id=row.verse_id,
        book=row.book,
        chapter=row.chapter,
        verse=row.verse,
        translation=translation,
        text=row.text,
        attributions=owned,
        has_explicitly_refuted=any(item.effective_veracity == "explicitly-refuted" for item in owned),
        has_nested_outer_frame=any(item.requires_outer_frame for item in owned),
        has_safe_divine_speech=any(
            is_safe_divine_speech(item.verse_id, item.word_order, source=source) for item in owned
        ),
    )


def _require_canonical(rows: list[_VerseText]) -> None:
    if not rows:
        raise ValueError("passage range returned no verses")
    previous = (0, -1)
    seen: set[str] = set()
    for row in rows:
        current = (row.chapter, row.verse)
        if row.verse_id in seen or current <= previous:
            raise ValueError(f"Passage order is not canonical at {row.verse_id}")
        seen.add(row.verse_id)
        previous = current


def _load_text(sql: LiteralString, params: tuple[object, ...]) -> list[_VerseText]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(sql, params)
            fetched = cur.fetchall()
    finally:
        conn.close()
    rows: list[_VerseText] = []
    for index, item in enumerate(fetched, start=1):
        rows.append(_verse_text(item, f"verse row {index}"))
    return rows


def _verse_text(item: object, where: str) -> _VerseText:
    if not isinstance(item, dict):
        raise ValueError(f"Expected object at {where}")
    mapping: dict[str, object] = {}
    for key, value in item.items():
        if not isinstance(key, str):
            raise ValueError(f"Expected string key at {where}")
        mapping[key] = value
    if set(mapping) != _COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    if mapping["text"] is None:
        raise ValueError(f"No translation text for {verse_id}")
    text = _scripture(mapping["text"], f"{where} text")
    parts = verse_id.split(".")
    if len(parts) != 3 or parts[0] != book or parts[1] != str(chapter) or parts[2] != str(verse):
        raise ValueError(f"Verse key mismatch at {verse_id}")
    return _VerseText(verse_id, book, chapter, verse, text)


def _translation_code(translation: str) -> str:
    if not isinstance(translation, str):
        raise ValueError("translation must be a translation code")
    code = translation.strip().upper()
    if code == "" or not code.isascii() or not code.isalnum():
        raise ValueError("translation must be a translation code")
    return code


def _label(value: object, where: str) -> str:
    if not isinstance(value, str) or value == "" or value != value.strip() or any(char in value for char in "\r\n\x00"):
        raise ValueError(f"Expected text at {where}")
    return value


def _scripture(value: object, where: str) -> str:
    if not isinstance(value, str) or value == "" or "\x00" in value:
        raise ValueError(f"Expected scripture text at {where}")
    return value


def _whole(value: object, where: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"Expected integer >= {minimum} at {where}")
    return value
