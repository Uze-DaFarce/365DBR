#!/usr/bin/env python3
"""Load deterministic Tier 1 literary units into the vault.

OT sections come from OSHB/WLC pe and samekh marks (x-pe / x-samekh).
An inline mark, a mark with a Hebrew word after it, keeps that verse in
both units. Psalms use KJV USFM blank-line stanzas. Obadiah uses KJV USFM
paragraphs. The New Testament uses GRCTR USX paragraph starts, and a
no-break paragraph may cross a chapter.

The replace is one transaction. A failed census check rolls it back.
kjv_confirmed is true only when the unit's first verse is the first verse
after a KJV USFM \\p or \\b.

Usage, from the monorepo root:
  python3 db/scripts/load_literary_units.py
"""

from __future__ import annotations

import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NoReturn
from xml.etree import ElementTree as ET

from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

OSIS_NS = "http://www.bibletechnologies.net/2003/OSIS/namespace"
WLC_DIR = ROOT / "apps" / "365DBR" / "RAW" / "OSHB" / "wlc"
USFM_DIR = ROOT / "apps" / "365DBR" / "RAW" / "KJV" / "eBible" / "usfm"
USX_DIR = ROOT / "apps" / "365DBR" / "RAW" / "GRCTR" / "release" / "USX_1"
SOURCE_SYSTEM = "api.bible-org"
KJV = "KJV"

WLC_FILES: dict[str, str] = {
    "GEN": "Gen.xml",
    "EXO": "Exod.xml",
    "LEV": "Lev.xml",
    "NUM": "Num.xml",
    "DEU": "Deut.xml",
    "JOS": "Josh.xml",
    "JDG": "Judg.xml",
    "RUT": "Ruth.xml",
    "1SA": "1Sam.xml",
    "2SA": "2Sam.xml",
    "1KI": "1Kgs.xml",
    "2KI": "2Kgs.xml",
    "1CH": "1Chr.xml",
    "2CH": "2Chr.xml",
    "EZR": "Ezra.xml",
    "NEH": "Neh.xml",
    "EST": "Esth.xml",
    "JOB": "Job.xml",
    "PRO": "Prov.xml",
    "ECC": "Eccl.xml",
    "SNG": "Song.xml",
    "ISA": "Isa.xml",
    "JER": "Jer.xml",
    "LAM": "Lam.xml",
    "EZK": "Ezek.xml",
    "DAN": "Dan.xml",
    "HOS": "Hos.xml",
    "JOL": "Joel.xml",
    "AMO": "Amos.xml",
    "JON": "Jonah.xml",
    "MIC": "Mic.xml",
    "NAM": "Nah.xml",
    "HAB": "Hab.xml",
    "ZEP": "Zeph.xml",
    "HAG": "Hag.xml",
    "ZEC": "Zech.xml",
    "MAL": "Mal.xml",
}
NT_BOOKS: tuple[str, ...] = (
    "MAT",
    "MRK",
    "LUK",
    "JHN",
    "ACT",
    "ROM",
    "1CO",
    "2CO",
    "GAL",
    "EPH",
    "PHP",
    "COL",
    "1TH",
    "2TH",
    "1TI",
    "2TI",
    "TIT",
    "PHM",
    "HEB",
    "JAS",
    "1PE",
    "2PE",
    "1JN",
    "2JN",
    "3JN",
    "JUD",
    "REV",
)
NT_CROSSES: tuple[tuple[str, str], ...] = (
    ("MRK.8.34", "MRK.9.1"),
    ("JHN.7.53", "JHN.8.11"),
    ("ACT.7.54", "ACT.8.1"),
    ("ACT.21.37", "ACT.22.5"),
    ("ACT.22.30", "ACT.23.5"),
    ("1CO.10.31", "1CO.11.1"),
    ("2CO.1.23", "2CO.2.4"),
    ("2CO.5.16", "2CO.6.10"),
    ("PHP.3.17", "PHP.4.1"),
    ("COL.3.18", "COL.4.1"),
    ("1JN.2.28", "1JN.3.3"),
)
EXPECTED_SOURCE: dict[str, int] = {
    "wlc_masoretic": 3196,
    "kjv_usfm_stanza": 359,
    "kjv_usfm_p": 4,
    "grctr_usx": 1486,
}
EXPECTED_CROSS: dict[str, int] = {
    "wlc_masoretic": 151,
    "kjv_usfm_stanza": 0,
    "kjv_usfm_p": 0,
    "grctr_usx": 11,
}
EXPECTED_KJV_VERSES = 31102
EXPECTED_MULTI = 89
EXPECTED_DOUBLE = 87
EXPECTED_TRIPLE = 2
# Unit starts whose first verse is the first KJV verse after \\p or \\b.
EXPECTED_KJV_CONFIRMED = 2811

SourceName = Literal["wlc_masoretic", "grctr_usx", "kjv_usfm_stanza", "kjv_usfm_p"]

INSERT_UNIT = """
INSERT INTO literary_units (
    unit_id, book_code, unit_index, start_verse_id, end_verse_id,
    primary_source, crosses_chapter, kjv_confirmed, metadata
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
INSERT_MEMBER = """
INSERT INTO literary_unit_verses (unit_id, verse_id) VALUES (%s, %s)
"""
SPINE_SQL = """
SELECT
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse,
    vs.verse_order,
    EXISTS (
        SELECT 1
        FROM verse_translations AS vt
        JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
        WHERE vt.verse_id = vs.id
    ) AS in_kjv
FROM verses AS vs
ORDER BY vs.book_code, vs.chapter, vs.verse, vs.id
"""
ALIGN_SQL = """
SELECT va.source_verse_id AS source_id, va.english_verse_id AS verse_id, vs.verse_order
FROM verse_alignments AS va
JOIN verses AS vs ON vs.id = va.english_verse_id
JOIN verse_translations AS vt ON vt.verse_id = vs.id
JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
WHERE va.source_system = %s
ORDER BY va.source_verse_id, vs.verse_order, va.english_verse_id
"""
BOOK_SQL = """
SELECT code
FROM books
ORDER BY order_canonical, code
"""


@dataclass(frozen=True, slots=True)
class VerseRef:
    verse_id: str
    book: str
    chapter: int
    verse: int
    verse_order: int


@dataclass(frozen=True, slots=True)
class HebrewSection:
    verse_ids: tuple[str, ...]
    closing_mark: str | None
    inline_end: bool
    inline_start: bool


@dataclass(frozen=True, slots=True)
class Unit:
    book: str
    unit_index: int
    unit_id: str
    start_verse_id: str
    end_verse_id: str
    primary_source: SourceName
    crosses_chapter: bool
    kjv_confirmed: bool
    metadata: dict[str, object]
    verse_ids: tuple[str, ...]


def fail(message: str) -> NoReturn:
    raise SystemExit(message)


def first_marker(line: str) -> tuple[str, str] | None:
    if not line.startswith("\\"):
        return None
    body = line[1:]
    index = 0
    while index < len(body) and (body[index].isalnum() or body[index] == "+"):
        index += 1
    marker = body[:index]
    if marker.startswith("+"):
        marker = marker[1:]
    if marker == "":
        return None
    return marker, body[index:].lstrip()


def leading_int(rest: str, where: str) -> int:
    token = rest.split(None, 1)[0] if rest else ""
    if not token.isdigit():
        fail(f"Expected a verse or chapter number at {where}")
    return int(token)


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def text_cell(value: object, where: str) -> str:
    if not isinstance(value, str) or value == "" or value != value.strip():
        fail(f"Expected text at {where}")
    return value


def whole_cell(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        fail(f"Expected an integer at {where}")
    return value


def flag_cell(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        fail(f"Expected a boolean at {where}")
    return value


def load_verses() -> tuple[dict[str, VerseRef], dict[str, list[VerseRef]], set[str]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(SPINE_SQL, (KJV,))
            rows = cur.fetchall()
    finally:
        conn.close()
    by_id: dict[str, VerseRef] = {}
    by_book: dict[str, list[VerseRef]] = {}
    kjv: set[str] = set()
    for index, row in enumerate(rows, start=1):
        verse_id = text_cell(row["verse_id"], f"spine {index} verse_id")
        book = text_cell(row["book"], f"spine {index} book")
        chapter = whole_cell(row["chapter"], f"spine {index} chapter")
        verse = whole_cell(row["verse"], f"spine {index} verse")
        order = whole_cell(row["verse_order"], f"spine {index} verse_order")
        in_kjv = flag_cell(row["in_kjv"], f"spine {index} in_kjv")
        ref = VerseRef(verse_id, book, chapter, verse, order)
        if verse_id in by_id:
            fail(f"Duplicate verse id {verse_id}")
        by_id[verse_id] = ref
        by_book.setdefault(book, []).append(ref)
        if in_kjv:
            kjv.add(verse_id)
    if len(kjv) != EXPECTED_KJV_VERSES:
        fail(f"KJV spine is {len(kjv)}, expected {EXPECTED_KJV_VERSES}")
    return by_id, by_book, kjv


def load_alignment(kjv: set[str]) -> dict[str, tuple[str, ...]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(ALIGN_SQL, (KJV, SOURCE_SYSTEM))
            rows = cur.fetchall()
    finally:
        conn.close()
    grouped: dict[str, list[str]] = {}
    for index, row in enumerate(rows, start=1):
        source_id = text_cell(row["source_id"], f"alignment {index} source")
        verse_id = text_cell(row["verse_id"], f"alignment {index} verse")
        if verse_id not in kjv:
            fail(f"Alignment {source_id} points outside the KJV spine at {verse_id}")
        grouped.setdefault(source_id, []).append(verse_id)
    return {key: tuple(value) for key, value in grouped.items()}


def load_books() -> list[str]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(BOOK_SQL)
            rows = cur.fetchall()
    finally:
        conn.close()
    books = [text_cell(row["code"], "book code") for row in rows]
    expected = set(WLC_FILES) | {"PSA", "OBA"} | set(NT_BOOKS)
    if set(books) != expected or len(books) != len(expected):
        fail(f"Vault books {sorted(books)} do not match the 66 literary-unit books")
    return books


def parse_wlc_book(book: str, filename: str) -> list[HebrewSection]:
    path = WLC_DIR / filename
    if not path.is_file():
        fail(f"Missing OSHB file {path}")
    root = ET.parse(path).getroot()
    sections: list[HebrewSection] = []
    current: list[str] = []
    inline_start = False
    seen: set[str] = set()

    def close(mark: str | None, inline_end: bool) -> None:
        nonlocal current, inline_start
        if not current:
            fail(f"Empty WLC section close in {book}")
        sections.append(HebrewSection(tuple(current), mark, inline_end, inline_start))
        current = []
        inline_start = False

    for element in root.iter(f"{{{OSIS_NS}}}verse"):
        osis_id = element.get("osisID")
        if not osis_id:
            continue
        parts = osis_id.split(".")
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            fail(f"Bad osisID {osis_id} in {filename}")
        verse_id = f"{book}.{int(parts[1])}.{int(parts[2])}"
        if verse_id in seen:
            fail(f"Duplicate OSHB verse {verse_id}")
        seen.add(verse_id)
        tokens: list[tuple[str, str]] = []
        for child in element.iter():
            name = local_name(child.tag)
            if name == "w":
                tokens.append(("w", ""))
            elif name == "seg" and child.get("type") in ("x-pe", "x-samekh"):
                kind = "pe" if child.get("type") == "x-pe" else "samekh"
                tokens.append(("mark", kind))
        inline_marks: list[str] = []
        trailing: list[str] = []
        for index, token in enumerate(tokens):
            if token[0] != "mark":
                continue
            if any(later[0] == "w" for later in tokens[index + 1 :]):
                inline_marks.append(token[1])
            else:
                trailing.append(token[1])
        current.append(verse_id)
        for kind in inline_marks:
            close(kind, True)
            current = [verse_id]
            inline_start = True
        if trailing:
            close(trailing[-1], False)
    if current:
        close(None, False)
    if not sections:
        fail(f"No WLC sections in {book}")
    return sections


def project_sections(
    book: str,
    sections: list[HebrewSection],
    alignment: dict[str, tuple[str, ...]],
    by_id: dict[str, VerseRef],
    by_book: dict[str, list[VerseRef]],
    kjv: set[str],
    confirmed: set[str],
) -> list[Unit]:
    units: list[Unit] = []
    for section in sections:
        members: list[VerseRef] = []
        seen: set[str] = set()
        for hebrew_id in section.verse_ids:
            for english_id in alignment.get(hebrew_id, ()):
                if english_id in seen:
                    continue
                ref = by_id.get(english_id)
                if ref is None or ref.book != book or english_id not in kjv:
                    fail(f"Hebrew {hebrew_id} projected outside {book} KJV at {english_id}")
                seen.add(english_id)
                members.append(ref)
        if not members:
            continue
        members.sort(key=lambda item: (item.chapter, item.verse, item.verse_id))
        units.append(
            make_unit(
                book,
                len(units) + 1,
                members,
                "wlc_masoretic",
                confirmed,
                by_book,
                kjv,
                section.closing_mark,
                section.inline_end,
                section.inline_start,
            )
        )
    return units


def make_unit(
    book: str,
    index: int,
    members: list[VerseRef],
    source: SourceName,
    confirmed: set[str],
    by_book: dict[str, list[VerseRef]],
    kjv: set[str],
    closing_mark: str | None,
    inline_end: bool,
    inline_start: bool,
) -> Unit:
    if not members:
        fail(f"Empty unit in {book}")
    if any(item.book != book for item in members):
        fail(f"Unit in {book} contains another book")
    if len({item.verse_id for item in members}) != len(members):
        fail(f"Duplicate verse inside a {book} unit")
    start = members[0]
    end = members[-1]
    in_range = [
        item
        for item in by_book[book]
        if (start.chapter, start.verse) <= (item.chapter, item.verse) <= (end.chapter, end.verse)
    ]
    contiguous = [item.verse_id for item in in_range] == [item.verse_id for item in members] and all(
        item.verse_id in kjv for item in in_range
    )
    metadata: dict[str, object] = {
        "closing_mark": closing_mark,
        "inline_end": inline_end,
        "inline_start": inline_start,
        "english_contiguous": contiguous,
    }
    return Unit(
        book=book,
        unit_index=index,
        unit_id=f"{book}.{index:04d}",
        start_verse_id=start.verse_id,
        end_verse_id=end.verse_id,
        primary_source=source,
        crosses_chapter=start.chapter != end.chapter,
        kjv_confirmed=start.verse_id in confirmed,
        metadata=metadata,
        verse_ids=tuple(item.verse_id for item in members),
    )


def units_from_verses(
    book: str,
    groups: list[list[str]],
    source: SourceName,
    by_id: dict[str, VerseRef],
    by_book: dict[str, list[VerseRef]],
    kjv: set[str],
    confirmed: set[str],
) -> list[Unit]:
    units: list[Unit] = []
    for group in groups:
        members = [by_id[verse_id] for verse_id in group]
        units.append(make_unit(book, len(units) + 1, members, source, confirmed, by_book, kjv, None, False, False))
    return units


def usfm_path(name: str) -> Path:
    path = USFM_DIR / name
    if not path.is_file():
        fail(f"Missing KJV USFM {path}")
    return path


def usfm_book_id(path: Path) -> str:
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parsed = first_marker(line.strip())
        if parsed is not None and parsed[0] == "id":
            token = parsed[1].split(None, 1)[0] if parsed[1] else ""
            if token == "":
                fail(f"Missing \\id book in {path.name}")
            return token
    fail(f"No \\id in {path.name}")
    return ""


def parse_usfm_units(path: Path, book: str, break_markers: frozenset[str], spine: set[str]) -> list[list[str]]:
    if usfm_book_id(path) != book:
        fail(f"{path.name} is not {book}")
    chapter: int | None = None
    pending = True
    current: list[str] = []
    units: list[list[str]] = []
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        parsed = first_marker(line.strip())
        if parsed is None:
            continue
        marker, rest = parsed
        if marker == "c":
            chapter = leading_int(rest, path.name)
            pending = True
        elif marker == "v":
            if chapter is None:
                fail(f"Verse before chapter in {path.name}")
            verse_id = f"{book}.{chapter}.{leading_int(rest, path.name)}"
            if verse_id not in spine:
                fail(f"USFM verse {verse_id} is not in the KJV spine")
            if verse_id in seen:
                fail(f"Duplicate USFM verse {verse_id}")
            seen.add(verse_id)
            if pending:
                if current:
                    units.append(current)
                current = [verse_id]
                pending = False
            else:
                current.append(verse_id)
        elif marker in break_markers:
            pending = True
    if current:
        units.append(current)
    if not units:
        fail(f"No units in {path.name}")
    return units


def kjv_paragraph_starts(books: set[str]) -> set[str]:
    paths = sorted(USFM_DIR.glob("*eng-kjv2006.usfm"))
    if len(paths) != 66:
        fail(f"Expected 66 KJV USFM files, found {len(paths)}")
    starts: set[str] = set()
    seen_books: set[str] = set()
    for path in paths:
        book: str | None = None
        chapter: int | None = None
        armed = False
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            parsed = first_marker(line.strip())
            if parsed is None:
                continue
            marker, rest = parsed
            if marker == "id":
                book = rest.split(None, 1)[0] if rest else ""
                if book not in books:
                    fail(f"USFM id {book} in {path.name} is not a vault book")
                seen_books.add(book)
            elif marker == "c":
                chapter = leading_int(rest, path.name)
            elif marker in ("p", "b"):
                armed = True
            elif marker == "v":
                if book is None or chapter is None:
                    fail(f"Verse before id or chapter in {path.name}")
                verse_id = f"{book}.{chapter}.{leading_int(rest, path.name)}"
                if armed:
                    starts.add(verse_id)
                armed = False
    if seen_books != books:
        fail(f"KJV USFM books {sorted(seen_books)} do not match the vault")
    return starts


def parse_usx_book(book: str, spine: set[str]) -> list[list[str]]:
    path = USX_DIR / f"{book}.usx"
    if not path.is_file():
        fail(f"Missing GRCTR USX {path}")
    root = ET.parse(path).getroot()
    units: list[list[str]] = []
    current: list[str] = []
    chapter: int | None = None
    allow_cross = False
    seen: set[str] = set()

    def close() -> None:
        nonlocal current
        if current:
            units.append(current)
            current = []

    def walk(element: ET.Element) -> None:
        nonlocal chapter, allow_cross
        name = local_name(element.tag)
        if name == "note":
            return
        if name == "chapter" and element.get("number") and element.get("eid") is None:
            number = element.get("number")
            if number is None or not number.isdigit():
                fail(f"Bad chapter in {book}.usx")
            chapter = int(number)
            allow_cross = False
        elif name == "para":
            style = element.get("style") or ""
            if style == "p":
                close()
                allow_cross = False
            elif style == "nb":
                allow_cross = True
        elif name == "verse" and element.get("eid") is None and element.get("number"):
            number = element.get("number")
            if chapter is None or number is None or not number.isdigit():
                fail(f"Bad verse number in {book}.usx")
            verse_id = f"{book}.{chapter}.{int(number)}"
            if verse_id not in spine:
                fail(f"GRCTR verse {verse_id} is not in the KJV spine")
            if verse_id in seen:
                fail(f"Duplicate GRCTR verse {verse_id}")
            seen.add(verse_id)
            if current:
                previous = int(current[-1].split(".")[1])
                if chapter != previous and not allow_cross:
                    close()
            current.append(verse_id)
        for child in list(element):
            walk(child)

    walk(root)
    close()
    if not units:
        fail(f"No GRCTR units in {book}")
    return units


def cover_book(book: str, units: list[Unit], spine_for_book: set[str]) -> None:
    found: list[str] = []
    for unit in units:
        found.extend(unit.verse_ids)
    if set(found) != spine_for_book:
        missing = sorted(spine_for_book - set(found))[:8]
        extra = sorted(set(found) - spine_for_book)[:8]
        fail(f"{book} coverage missing={missing} extra={extra}")


def census(units: list[Unit], kjv: set[str]) -> int:
    by_source = Counter(unit.primary_source for unit in units)
    if dict(by_source) != EXPECTED_SOURCE:
        fail(f"primary_source counts {dict(by_source)}")
    by_cross = Counter(unit.primary_source for unit in units if unit.crosses_chapter)
    for source, expected in EXPECTED_CROSS.items():
        if by_cross[source] != expected:
            fail(f"{source} crosses_chapter {by_cross[source]}, expected {expected}")
    covered: set[str] = set()
    membership: Counter[str] = Counter()
    for unit in units:
        if unit.verse_ids[0] != unit.start_verse_id or unit.verse_ids[-1] != unit.end_verse_id:
            fail(f"Bounds do not match members at {unit.unit_id}")
        if unit.crosses_chapter != (unit.start_verse_id.split(".")[1] != unit.end_verse_id.split(".")[1]):
            fail(f"crosses_chapter mismatch at {unit.unit_id}")
        covered.update(unit.verse_ids)
        membership.update(unit.verse_ids)
    if covered != kjv:
        missing = sorted(kjv - covered)[:8]
        extra = sorted(covered - kjv)[:8]
        fail(f"KJV coverage missing={missing} extra={extra}")
    multi = [verse_id for verse_id, count in membership.items() if count > 1]
    if len(multi) != EXPECTED_MULTI:
        fail(f"English verses in more than one unit: {len(multi)}")
    if sum(1 for count in membership.values() if count == 2) != EXPECTED_DOUBLE:
        fail("Expected 87 English verses in exactly two units")
    if sum(1 for count in membership.values() if count == 3) != EXPECTED_TRIPLE:
        fail("Expected 2 English verses in exactly three units")
    if membership["EZR.8.2"] != 3 or membership["NEH.3.4"] != 3:
        fail("EZR.8.2 and NEH.3.4 must each sit in three units")
    nt = [(unit.start_verse_id, unit.end_verse_id) for unit in units if unit.primary_source == "grctr_usx" and unit.crosses_chapter]
    if tuple(nt) != NT_CROSSES:
        fail(f"NT cross-chapter units {nt}")
    require_span(units, "GEN.2.4", "GEN.3.15", "wlc_masoretic", "samekh", 37)
    require_span(units, "EXO.3.1", "EXO.4.17", "wlc_masoretic", "pe", 39)
    require_span(units, "JHN.7.53", "JHN.8.11", "grctr_usx", None, 12)
    require_span(units, "PSA.1.1", "PSA.1.3", "kjv_usfm_stanza", None, 3, confirmed=False)
    require_span(units, "PSA.1.4", "PSA.1.6", "kjv_usfm_stanza", None, 3, confirmed=True)
    oba = [unit for unit in units if unit.book == "OBA"]
    oba_bounds = [(unit.start_verse_id, unit.end_verse_id) for unit in oba]
    if oba_bounds != [
        ("OBA.1.1", "OBA.1.2"),
        ("OBA.1.3", "OBA.1.9"),
        ("OBA.1.10", "OBA.1.16"),
        ("OBA.1.17", "OBA.1.21"),
    ]:
        fail(f"Obadiah units {oba_bounds}")
    if any(not unit.kjv_confirmed for unit in oba):
        fail("Every Obadiah unit starts on a KJV paragraph")
    psalms = [unit for unit in units if unit.book == "PSA"]
    if len(psalms) != 359 or any(unit.crosses_chapter for unit in psalms):
        fail("Psalms must be 359 units and must stay inside one psalm")
    confirmed = sum(1 for unit in units if unit.kjv_confirmed)
    if EXPECTED_KJV_CONFIRMED and confirmed != EXPECTED_KJV_CONFIRMED:
        fail(f"kjv_confirmed {confirmed}, expected {EXPECTED_KJV_CONFIRMED}")
    gapped = sum(1 for unit in units if unit.metadata.get("english_contiguous") is not True)
    print(
        "census "
        f"units={len(units)} kjv={len(covered)} "
        f"kjv_confirmed={confirmed} gapped={gapped} multi={len(multi)}"
    )
    return confirmed


def require_span(
    units: list[Unit],
    start: str,
    end: str,
    source: SourceName,
    mark: str | None,
    count: int,
    *,
    confirmed: bool | None = None,
) -> None:
    found = [unit for unit in units if unit.start_verse_id == start and unit.end_verse_id == end]
    if len(found) != 1:
        fail(f"Expected one unit {start}–{end}, found {len(found)}")
    unit = found[0]
    if unit.primary_source != source or not unit.crosses_chapter and start.split(".")[1] != end.split(".")[1]:
        if unit.primary_source != source:
            fail(f"{start} source is {unit.primary_source}")
    if start.split(".")[1] != end.split(".")[1] and not unit.crosses_chapter:
        fail(f"{start}–{end} must cross chapters")
    if len(unit.verse_ids) != count:
        fail(f"{start}–{end} has {len(unit.verse_ids)} verses, expected {count}")
    if mark is not None and unit.metadata.get("closing_mark") != mark:
        fail(f"{start}–{end} closes with {unit.metadata.get('closing_mark')}, expected {mark}")
    if confirmed is not None and unit.kjv_confirmed is not confirmed:
        fail(f"{start} kjv_confirmed is {unit.kjv_confirmed}")


def build_units() -> list[Unit]:
    by_id, by_book, kjv = load_verses()
    alignment = load_alignment(kjv)
    books = load_books()
    confirmed = kjv_paragraph_starts(set(books))
    parsed: dict[str, list[Unit]] = {}
    inline_hebrew: Counter[str] = Counter()
    for book, filename in WLC_FILES.items():
        sections = parse_wlc_book(book, filename)
        for section in sections:
            inline_hebrew.update(section.verse_ids)
        parsed[book] = project_sections(book, sections, alignment, by_id, by_book, kjv, confirmed)
        cover_book(book, parsed[book], {verse_id for verse_id in kjv if verse_id.startswith(f"{book}.")})
    inline_count = sum(1 for _verse_id, count in inline_hebrew.items() if count > 1)
    if inline_count != 88:
        fail(f"Inline Hebrew verses {inline_count}, expected 88")
    psalm_groups = parse_usfm_units(usfm_path("20-PSAeng-kjv2006.usfm"), "PSA", frozenset({"b"}), kjv)
    parsed["PSA"] = units_from_verses("PSA", psalm_groups, "kjv_usfm_stanza", by_id, by_book, kjv, confirmed)
    cover_book("PSA", parsed["PSA"], {verse_id for verse_id in kjv if verse_id.startswith("PSA.")})
    oba_groups = parse_usfm_units(usfm_path("32-OBAeng-kjv2006.usfm"), "OBA", frozenset({"p"}), kjv)
    parsed["OBA"] = units_from_verses("OBA", oba_groups, "kjv_usfm_p", by_id, by_book, kjv, confirmed)
    cover_book("OBA", parsed["OBA"], {verse_id for verse_id in kjv if verse_id.startswith("OBA.")})
    for book in NT_BOOKS:
        groups = parse_usx_book(book, kjv)
        parsed[book] = units_from_verses(book, groups, "grctr_usx", by_id, by_book, kjv, confirmed)
        cover_book(book, parsed[book], {verse_id for verse_id in kjv if verse_id.startswith(f"{book}.")})
    units: list[Unit] = []
    for book in books:
        book_units = parsed.get(book)
        if not book_units:
            fail(f"No literary units for {book}")
        units.extend(book_units)
    census(units, kjv)
    return units


def scalar_count(cur: Any, sql: str) -> int:
    cur.execute(sql)
    row: object = cur.fetchone()
    if not isinstance(row, dict):
        fail("missing count")
    return whole_cell(row.get("n"), "count")


def insert_units(units: list[Unit]) -> None:
    unit_rows = [
        (
            unit.unit_id,
            unit.book,
            unit.unit_index,
            unit.start_verse_id,
            unit.end_verse_id,
            unit.primary_source,
            unit.crosses_chapter,
            unit.kjv_confirmed,
            Jsonb(unit.metadata),
        )
        for unit in units
    ]
    member_rows = [(unit.unit_id, verse_id) for unit in units for verse_id in unit.verse_ids]
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE literary_units CASCADE")
            cur.executemany(INSERT_UNIT, unit_rows)
            cur.executemany(INSERT_MEMBER, member_rows)
            stored_units = scalar_count(cur, "SELECT count(*)::int AS n FROM literary_units")
            stored_members = scalar_count(cur, "SELECT count(*)::int AS n FROM literary_unit_verses")
            stored_verses = scalar_count(
                cur,
                "SELECT count(DISTINCT verse_id)::int AS n FROM literary_unit_verses",
            )
        if stored_units != len(units) or stored_members != len(member_rows) or stored_verses != EXPECTED_KJV_VERSES:
            conn.rollback()
            fail(f"Stored units={stored_units} members={stored_members} verses={stored_verses}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"loaded units={len(units)} members={len(member_rows)}")


def main() -> int:
    units = build_units()
    insert_units(units)
    return 0


if __name__ == "__main__":
    sys.exit(main())
