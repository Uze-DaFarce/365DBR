"""Read-only retrieval over the locked Tier 2 veracity snapshot.

The default source is db/exports/tier2-veracity.json. Its SHA-256 sidecar is
checked before the file is parsed. A missing file or a digest mismatch raises
ValueError and nothing is cached. Postgres reads v_tier2_statement_veracity
and does not write.

The result means the word is written. It does not mean God said it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, LiteralString

from .connection import get_connection

ROOT = Path(__file__).resolve().parents[2]
JSON_PATH = ROOT / "db" / "exports" / "tier2-veracity.json"
SHA_PATH = ROOT / "db" / "exports" / "tier2-veracity.sha256"
EXPORT_NAME = "db/exports/tier2-veracity.json"
SourceName = Literal["static", "postgres"]

_BASIS = (
    "explicit",
    "carried",
    "reply",
    "heading",
    "named",
    "nested",
    "not-quotation",
    "not-spoken",
)
_EFFECTIVE = ("divine-speech", "explicitly-refuted", "unrated")
_EXCLUDED_BASIS = frozenset({"nested", "carried", "not-quotation", "not-spoken"})
_DIVINE_SPEAKERS = frozenset(
    {
        "YHWH",
        "God",
        "Jesus",
        "the Lord",
        "the Lord Jesus",
        "the Son of God",
    }
)
_ROW_KEYS = frozenset(
    {
        "verse_id",
        "word_order",
        "marker_class",
        "speaker",
        "basis",
        "veracity_status",
        "refutation_verse_id",
        "veracity_evidence",
        "effective_veracity",
    }
)

_FROM: LiteralString = """
SELECT
    v.verse_id,
    v.word_order,
    v.marker_class,
    v.speaker,
    v.basis,
    v.veracity_status,
    v.refutation_verse_id,
    v.veracity_evidence,
    v.effective_veracity
FROM v_tier2_statement_veracity AS v
JOIN verses AS vs ON vs.id = v.verse_id
JOIN books AS b ON b.code = vs.book_code
"""
_ORDER: LiteralString = """
ORDER BY b.order_canonical, vs.chapter, vs.verse, v.word_order, v.verse_id
"""
_VERSE_SQL: LiteralString = _FROM + "WHERE v.verse_id = %s" + _ORDER
_PASSAGE_SQL: LiteralString = (
    _FROM
    + """WHERE vs.book_code = %s
  AND (vs.chapter, vs.verse) >= (%s, %s)
  AND (vs.chapter, vs.verse) <= (%s, %s)
"""
    + _ORDER
)
_REFUTED_SQL: LiteralString = _FROM + "WHERE v.effective_veracity = 'explicitly-refuted'" + _ORDER
_REFUTED_VERSE_SQL: LiteralString = (
    _FROM + "WHERE v.effective_veracity = 'explicitly-refuted' AND v.verse_id = %s" + _ORDER
)
_ONE_SQL: LiteralString = _FROM + "WHERE v.verse_id = %s AND v.word_order = %s" + _ORDER


@dataclass(frozen=True, slots=True)
class VeracityRecord:
    """One locked attribution.

    requires_outer_frame is True exactly when basis is nested.
    evidence is the Tier 2 veracity evidence (null when the row is not refuted).
    """

    verse_id: str
    word_order: int
    marker_class: str
    speaker: str
    basis: str
    effective_veracity: str
    refutation_verse_id: str | None
    evidence: str | None
    requires_outer_frame: bool


@dataclass(frozen=True, slots=True)
class _Located:
    record: VeracityRecord
    book: str
    chapter: int
    verse: int


@dataclass(frozen=True, slots=True)
class _Snapshot:
    located: tuple[_Located, ...]
    by_verse: Mapping[str, tuple[VeracityRecord, ...]]
    by_key: Mapping[tuple[str, int], VeracityRecord]


_CACHE: _Snapshot | None = None


def load_static_snapshot(
    json_path: str | Path | None = None,
    sha_path: str | Path | None = None,
) -> tuple[VeracityRecord, ...]:
    """Verify the SHA-256 sidecar, then parse.

    Raises ValueError when either file is missing or the digest does not match.
    The default export is cached after that check. Any other path is not cached.
    """
    if json_path is None and sha_path is None:
        return tuple(item.record for item in _default_snapshot().located)
    snapshot = _load_snapshot(
        JSON_PATH if json_path is None else Path(json_path),
        SHA_PATH if sha_path is None else Path(sha_path),
    )
    return tuple(item.record for item in snapshot.located)


def get_verse_attributions(verse_id: str, source: SourceName = "static") -> list[VeracityRecord]:
    """Attributions for one verse, in word order."""
    verse_id = _require_verse_id(verse_id)
    if source == "static":
        found = _default_snapshot().by_verse.get(verse_id)
        return list(found) if found is not None else []
    if source == "postgres":
        return _postgres(_VERSE_SQL, (verse_id,))
    raise ValueError("source must be 'static' or 'postgres'")


def get_passage_attributions(
    book: str,
    start_chapter: int,
    start_verse: int,
    end_chapter: int,
    end_verse: int,
    source: SourceName = "static",
) -> list[VeracityRecord]:
    """Attributions from the start verse through the end verse, inclusive.

    Chapter numbers are numeric, so the range continues across a chapter break.
    """
    book, start_chapter, start_verse, end_chapter, end_verse = _passage_bounds(
        book, start_chapter, start_verse, end_chapter, end_verse
    )
    if source == "static":
        start = (start_chapter, start_verse)
        end = (end_chapter, end_verse)
        return [
            item.record
            for item in _default_snapshot().located
            if item.book == book and start <= (item.chapter, item.verse) <= end
        ]
    if source == "postgres":
        return _postgres(
            _PASSAGE_SQL,
            (book, start_chapter, start_verse, end_chapter, end_verse),
        )
    raise ValueError("source must be 'static' or 'postgres'")


def get_explicitly_refuted(
    verse_id: str | None = None,
    source: SourceName = "static",
) -> list[VeracityRecord]:
    """Explicitly refuted rows in canonical order. verse_id limits them to one verse."""
    if verse_id is not None:
        verse_id = _require_verse_id(verse_id)
    if source == "static":
        rows = [
            item.record
            for item in _default_snapshot().located
            if item.record.effective_veracity == "explicitly-refuted"
            and (verse_id is None or item.record.verse_id == verse_id)
        ]
        return rows
    if source == "postgres":
        if verse_id is None:
            return _postgres(_REFUTED_SQL, ())
        return _postgres(_REFUTED_VERSE_SQL, (verse_id,))
    raise ValueError("source must be 'static' or 'postgres'")


def is_safe_divine_speech(verse_id: str, word_order: int, source: SourceName = "static") -> bool:
    """True only when this word is divine-speech and its basis is direct.

    Nested, carried, not-quotation, and not-spoken never qualify.
    A missing row, a bad key, or any other veracity is False.
    A missing or mismatched export still raises ValueError.
    """
    if (
        not isinstance(verse_id, str)
        or verse_id == ""
        or isinstance(word_order, bool)
        or not isinstance(word_order, int)
    ):
        return False
    if source == "static":
        record = _default_snapshot().by_key.get((verse_id, word_order))
    elif source == "postgres":
        found = _postgres(_ONE_SQL, (verse_id, word_order))
        record = found[0] if len(found) == 1 else None
    else:
        raise ValueError("source must be 'static' or 'postgres'")
    if record is None:
        return False
    return record.effective_veracity == "divine-speech" and record.basis not in _EXCLUDED_BASIS


def _default_snapshot() -> _Snapshot:
    global _CACHE
    if _CACHE is None:
        _CACHE = _load_snapshot(JSON_PATH, SHA_PATH)
    return _CACHE


def _load_snapshot(json_path: Path, sha_path: Path) -> _Snapshot:
    if not json_path.is_file():
        raise ValueError(f"Missing veracity export: {json_path}")
    if not sha_path.is_file():
        raise ValueError(f"Missing SHA-256 sidecar: {sha_path}")
    expected = _read_sha256(sha_path)
    payload = json_path.read_bytes()
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {json_path.name}: {actual} != {expected}")
    return _index(_parse_records(payload))


def _read_sha256(path: Path) -> str:
    if path.stat().st_size > 512:
        raise ValueError(f"Malformed SHA-256 sidecar: {path}")
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise ValueError(f"Malformed SHA-256 sidecar: {path}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"SHA-256 sidecar is not UTF-8: {path}") from exc
    digest, separator, name = text[:-1].partition("  ")
    if separator != "  " or name != EXPORT_NAME:
        raise ValueError(f"Malformed SHA-256 sidecar: {path}")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise ValueError(f"Malformed SHA-256 digest: {path}")
    return digest


def _parse_records(payload: bytes) -> list[VeracityRecord]:
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Veracity export is not UTF-8") from exc
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("Veracity export is not JSON") from exc
    document = _as_mapping(parsed, "export")
    raw_rows = document.get("rows")
    if not isinstance(raw_rows, list):
        raise ValueError("Veracity export has no rows")
    records: list[VeracityRecord] = []
    for index, item in enumerate(raw_rows, start=1):
        records.append(_record_from_mapping(_as_mapping(item, f"rows[{index}]"), f"rows[{index}]"))
    return records


def _index(records: list[VeracityRecord]) -> _Snapshot:
    located: list[_Located] = []
    by_verse: dict[str, list[VeracityRecord]] = {}
    by_key: dict[tuple[str, int], VeracityRecord] = {}
    seen_verses: set[str] = set()
    current: str | None = None
    last_word = 0
    for record in records:
        book, chapter, verse = _parse_verse_id(record.verse_id)
        if record.verse_id != current:
            if record.verse_id in seen_verses:
                raise ValueError(f"Verse {record.verse_id} is split in the export")
            if current is not None:
                seen_verses.add(current)
            current = record.verse_id
            last_word = 0
        if record.word_order <= last_word:
            raise ValueError(f"Word order is not increasing at {record.verse_id} w{record.word_order}")
        last_word = record.word_order
        key = (record.verse_id, record.word_order)
        if key in by_key:
            raise ValueError(f"Duplicate attribution {record.verse_id} w{record.word_order}")
        by_key[key] = record
        by_verse.setdefault(record.verse_id, []).append(record)
        located.append(_Located(record, book, chapter, verse))
    frozen = {verse_id: tuple(items) for verse_id, items in by_verse.items()}
    return _Snapshot(
        located=tuple(located),
        by_verse=MappingProxyType(frozen),
        by_key=MappingProxyType(by_key),
    )


def _postgres(sql: LiteralString, params: tuple[object, ...]) -> list[VeracityRecord]:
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
    records: list[VeracityRecord] = []
    for index, item in enumerate(fetched, start=1):
        records.append(_record_from_mapping(_as_mapping(item, f"postgres row {index}"), f"postgres row {index}"))
    return records


def _record_from_mapping(mapping: Mapping[str, object], where: str) -> VeracityRecord:
    if set(mapping) != _ROW_KEYS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _text(mapping["verse_id"], f"{where} verse_id")
    _parse_verse_id(verse_id)
    word_order = _whole(mapping["word_order"], f"{where} word_order", minimum=1)
    marker_class = _text(mapping["marker_class"], f"{where} marker_class")
    speaker = _text(mapping["speaker"], f"{where} speaker", allow_empty=True)
    basis = _choice(mapping["basis"], f"{where} basis", _BASIS)
    effective = _choice(mapping["effective_veracity"], f"{where} effective_veracity", _EFFECTIVE)
    status = mapping["veracity_status"]
    if status is None:
        refuted = False
    else:
        if _text(status, f"{where} veracity_status") != "explicitly-refuted":
            raise ValueError(f"Bad veracity_status at {where}")
        refuted = True
    refutation = _optional_text(mapping["refutation_verse_id"], f"{where} refutation_verse_id")
    # The view names Tier 2 evidence veracity_evidence. The record field is evidence.
    evidence = _optional_text(mapping["veracity_evidence"], f"{where} veracity_evidence")
    if refuted:
        if refutation is None or evidence is None or effective != "explicitly-refuted":
            raise ValueError(f"Refuted row is incomplete at {where}")
    elif refutation is not None or evidence is not None or effective == "explicitly-refuted":
        raise ValueError(f"Unrefuted row carries Tier 2 fields at {where}")
    if effective != _expected_effective(speaker, basis, refuted):
        raise ValueError(f"Veracity rule mismatch at {verse_id} w{word_order}")
    return VeracityRecord(
        verse_id=verse_id,
        word_order=word_order,
        marker_class=marker_class,
        speaker=speaker,
        basis=basis,
        effective_veracity=effective,
        refutation_verse_id=refutation,
        evidence=evidence,
        requires_outer_frame=basis == "nested",
    )


def _expected_effective(speaker: str, basis: str, refuted: bool) -> str:
    """Same rule as v_tier2_statement_veracity. Refuted wins. Otherwise fail closed."""
    if refuted:
        return "explicitly-refuted"
    if basis not in _EXCLUDED_BASIS and speaker in _DIVINE_SPEAKERS:
        return "divine-speech"
    return "unrated"


def _as_mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"Expected object at {where}")
    mapped: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ValueError(f"Expected string key at {where}")
        mapped[key] = item
    return mapped


def _text(value: object, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or any(char in value for char in "\r\n\x00"):
        raise ValueError(f"Expected text at {where}")
    if not allow_empty and value == "":
        raise ValueError(f"Empty text at {where}")
    return value


def _optional_text(value: object, where: str) -> str | None:
    if value is None:
        return None
    text = _text(value, where)
    if text != text.strip():
        raise ValueError(f"Padded text at {where}")
    return text


def _whole(value: object, where: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"Expected integer >= {minimum} at {where}")
    return value


def _choice(value: object, where: str, allowed: tuple[str, ...]) -> str:
    text = _text(value, where)
    if text not in allowed:
        raise ValueError(f"Unexpected value {text!r} at {where}")
    return text


def _parse_verse_id(verse_id: str) -> tuple[str, int, int]:
    parts = verse_id.split(".")
    if len(parts) != 3:
        raise ValueError(f"Invalid verse_id {verse_id!r}")
    book, chapter_text, verse_text = parts
    if book == "" or not book.isascii() or not book.isalnum() or not book.isupper():
        raise ValueError(f"Invalid verse_id {verse_id!r}")
    if not chapter_text.isdecimal() or not verse_text.isdecimal():
        raise ValueError(f"Invalid verse_id {verse_id!r}")
    chapter = int(chapter_text)
    verse = int(verse_text)
    if chapter < 1 or verse < 0 or str(chapter) != chapter_text or str(verse) != verse_text:
        raise ValueError(f"Invalid verse_id {verse_id!r}")
    return book, chapter, verse


def _require_verse_id(verse_id: str) -> str:
    if not isinstance(verse_id, str) or verse_id == "" or verse_id != verse_id.strip():
        raise ValueError("verse_id is required")
    _parse_verse_id(verse_id)
    return verse_id


def _passage_bounds(
    book: str,
    start_chapter: int,
    start_verse: int,
    end_chapter: int,
    end_verse: int,
) -> tuple[str, int, int, int, int]:
    if not isinstance(book, str) or book == "" or book != book.strip() or not book.isascii() or not book.isalnum():
        raise ValueError("book must be a canonical book code")
    start_chapter = _whole(start_chapter, "start_chapter", minimum=1)
    start_verse = _whole(start_verse, "start_verse", minimum=0)
    end_chapter = _whole(end_chapter, "end_chapter", minimum=1)
    end_verse = _whole(end_verse, "end_verse", minimum=0)
    if (start_chapter, start_verse) > (end_chapter, end_verse):
        raise ValueError("passage range is reversed")
    return book, start_chapter, start_verse, end_chapter, end_verse
