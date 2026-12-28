"""Top-down 4-track reading plan.

Psalms and Proverbs are an even verse-cumulative split.
NT snaps to grctr_usx literary units (book within 100 words, else chapter
within 75, else the nearest unit).
OT keeps chapters of at most 1,200 KJV words whole, splits longer chapters
on literary-unit ends, and falls back to verses only for the long chapters
that have no internal unit. OT prefers a book end within 180 words, else a
chapter end within 120, and is capped so the four tracks stay at or under
2,699 KJV words.

KJV words are whitespace tokens in verse_translations. Run from anywhere:

    python apps/365DBR/generate_readings.py
"""

from __future__ import annotations

import datetime as dt
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from bible_common import ALL_BOOKS, BOOK_NAMES, atomic_write_json  # noqa: E402
from query.connection import get_connection  # noqa: E402

DAYS = 365
CEILING = 2700
NT_BOOK_TOL = 100
NT_CH_TOL = 75
OT_BOOK_TOL = 180
OT_CH_TOL = 120
SPLIT_CHAPTER_AT = 1200
EXPECTED_WORDS = {"OT": 554037, "NT": 180814, "PSA": 42682, "PRO": 15066}
TRACK_ORDER = ("OT", "NT", "PSA", "PRO")
COUNT_KEYS = {"OT": "ot_verse_count", "NT": "nt_verse_count", "PSA": "ps_verse_count", "PRO": "pr_verse_count"}
OUT_PATH = Path(__file__).resolve().parent / "data" / "readings.json"


@dataclass
class Verse:
    id: str
    book: str
    name: str
    testament: str
    chapter: int
    verse: int
    order: int
    words: int


@dataclass
class Atom:
    verses: list[Verse]
    words: int
    chapter_end: bool
    book_end: bool
    kind: str


@dataclass
class Track:
    name: str
    atoms: list[Atom]
    prefix: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        running = 0
        pref = [0]
        for atom in self.atoms:
            running += atom.words
            pref.append(running)
        self.prefix = pref

    @property
    def total(self) -> int:
        return self.prefix[-1]

    @property
    def n(self) -> int:
        return len(self.atoms)


def load() -> tuple[list[Verse], list[dict[str, Any]]]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT v.id, v.book_code, b.name AS book_name, b.testament,
                       b.order_canonical, v.chapter, v.verse, v.verse_order, vt.text
                FROM verses v
                JOIN books b ON b.code = v.book_code
                JOIN verse_translations vt ON vt.verse_id = v.id
                JOIN translations t ON t.id = vt.translation_id
                WHERE t.code = %s
                ORDER BY b.order_canonical, v.chapter, v.verse
                """,
                ("KJV",),
            )
            rows = cur.fetchall()
            cur.execute(
                """
                SELECT book_code, unit_index, start_verse_id, end_verse_id, primary_source
                FROM literary_units
                ORDER BY book_code, unit_index
                """
            )
            units = cur.fetchall()
    finally:
        conn.close()
    verses = [
        Verse(
            id=str(r["id"]),
            book=str(r["book_code"]),
            name=str(r["book_name"]),
            testament=str(r["testament"]),
            chapter=int(r["chapter"]),
            verse=int(r["verse"]),
            order=int(r["verse_order"]),
            words=len(str(r["text"]).split()),
        )
        for r in rows
    ]
    return verses, units


def source_for(book: str, testament: str, oba_code: str) -> str:
    if testament == "NT":
        return "grctr_usx"
    if book == "PSA":
        return "kjv_usfm_stanza"
    if book == oba_code:
        return "kjv_usfm_p"
    return "wlc_masoretic"


def build(verses: list[Verse], units: list[dict[str, Any]]) -> tuple[dict[str, Track], dict[str, Any]]:
    oba = next(v.book for v in verses if v.name == "Obadiah")
    by_book: dict[str, list[Verse]] = {}
    order: list[str] = []
    testament: dict[str, str] = {}
    for verse in verses:
        if verse.book not in by_book:
            by_book[verse.book] = []
            order.append(verse.book)
            testament[verse.book] = verse.testament
        by_book[verse.book].append(verse)
    if order != list(ALL_BOOKS):
        raise SystemExit("books.order_canonical does not match ALL_BOOKS")

    ends: dict[str, set[str]] = {book: set() for book in order}
    units_by_book: dict[str, list[dict[str, Any]]] = {book: [] for book in order}
    for unit in units:
        book = str(unit["book_code"])
        src = source_for(book, testament[book], oba)
        if unit["primary_source"] != src:
            continue
        ends[book].add(str(unit["end_verse_id"]))
        units_by_book[book].append(unit)

    book_last = {book: group[-1].id for book, group in by_book.items()}
    chapter_last: dict[tuple[str, int], str] = {}
    for book, group in by_book.items():
        for verse in group:
            chapter_last[(book, verse.chapter)] = verse.id

    notes: dict[str, Any] = {"oba": oba, "unitless": [], "nt_gaps": 0, "nt_overlaps": 0}

    def make_atom(group: list[Verse], kind: str) -> Atom:
        last = group[-1]
        return Atom(
            verses=group,
            words=sum(verse.words for verse in group),
            chapter_end=last.id == chapter_last[(last.book, last.chapter)],
            book_end=last.id == book_last[last.book],
            kind=kind,
        )

    ot_atoms: list[Atom] = []
    for book in order:
        if testament[book] != "OT" or book in ("PSA", "PRO"):
            continue
        chapters: list[list[Verse]] = []
        for verse in by_book[book]:
            if not chapters or chapters[-1][0].chapter != verse.chapter:
                chapters.append([])
            chapters[-1].append(verse)
        for group in chapters:
            words = sum(verse.words for verse in group)
            if words <= SPLIT_CHAPTER_AT:
                ot_atoms.append(make_atom(group, "chapter"))
                continue
            internal = [verse.id for verse in group[:-1] if verse.id in ends[book]]
            if not internal:
                notes["unitless"].append((group[0].book, group[0].chapter, words, len(group)))
                for verse in group:
                    ot_atoms.append(make_atom([verse], "verse"))
                continue
            buf: list[Verse] = []
            for verse in group:
                buf.append(verse)
                if verse.id in ends[book] or verse is group[-1]:
                    ot_atoms.append(make_atom(buf, "unit"))
                    buf = []

    nt_atoms: list[Atom] = []
    for book in order:
        if testament[book] != "NT":
            continue
        group = by_book[book]
        index = {verse.id: i for i, verse in enumerate(group)}
        cursor = 0
        book_units = units_by_book[book]
        if not book_units:
            raise SystemExit(f"NT book {book} has no grctr_usx units")
        for unit in book_units:
            start = index[str(unit["start_verse_id"])]
            end = index[str(unit["end_verse_id"])]
            if start > cursor:
                notes["nt_gaps"] += start - cursor
                nt_atoms.append(make_atom(group[cursor:start], "gap"))
            elif start < cursor:
                notes["nt_overlaps"] += cursor - start
                start = cursor
            if end < start:
                continue
            nt_atoms.append(make_atom(group[start : end + 1], "unit"))
            cursor = end + 1
        if cursor < len(group):
            notes["nt_gaps"] += len(group) - cursor
            nt_atoms.append(make_atom(group[cursor:], "gap"))

    def verse_atoms(book: str) -> list[Atom]:
        return [
            Atom(verses=[verse], words=verse.words, chapter_end=False, book_end=False, kind="verse")
            for verse in by_book[book]
        ]

    tracks = {
        "OT": Track("OT", ot_atoms),
        "NT": Track("NT", nt_atoms),
        "PSA": Track("PSA", verse_atoms("PSA")),
        "PRO": Track("PRO", verse_atoms("PRO")),
    }
    return tracks, notes


def pick(
    track: Track,
    prev: int,
    day: int,
    target_cum: float,
    book_tol: int,
    ch_tol: int,
    max_today: int | None,
) -> int:
    """Exclusive atom index where this day ends. day is 1-based."""
    n = track.n
    if day == DAYS:
        return n
    days_after = DAYS - day
    lo = prev + 1
    hi = n - days_after
    if hi < lo:
        raise SystemExit(f"{track.name} day {day}: no feasible cut (lo {lo} hi {hi})")
    candidates = list(range(lo, hi + 1))
    if max_today is not None:
        base = track.prefix[prev]
        fitting = [end for end in candidates if track.prefix[end] - base <= max_today]
        if fitting:
            candidates = fitting
        else:
            return lo

    def key(end: int) -> tuple[int, float, int, int]:
        dist = abs(track.prefix[end] - target_cum)
        atom = track.atoms[end - 1]
        if atom.book_end and dist <= book_tol:
            cls = 0
        elif atom.chapter_end and dist <= ch_tol:
            cls = 1
        else:
            cls = 2
        under = 0 if track.prefix[end] <= target_cum else 1
        return (cls, dist, under, end)

    return min(candidates, key=key)


def assign_even(track: Track) -> list[int]:
    cuts: list[int] = []
    prev = 0
    for day in range(1, DAYS + 1):
        target = day * track.total / DAYS
        prev = pick(track, prev, day, target, 0, 0, None)
        cuts.append(prev)
    return cuts


def assign_structural(track: Track, book_tol: int, ch_tol: int) -> list[int]:
    cuts: list[int] = []
    prev = 0
    for day in range(1, DAYS + 1):
        target = day * track.total / DAYS
        prev = pick(track, prev, day, target, book_tol, ch_tol, None)
        cuts.append(prev)
    return cuts


def assign_ot(track: Track, nt_w: list[int], psa_w: list[int], pro_w: list[int]) -> list[int]:
    cuts: list[int] = []
    prev = 0
    for day in range(1, DAYS + 1):
        target = day * track.total / DAYS
        used = nt_w[day - 1] + psa_w[day - 1] + pro_w[day - 1]
        max_today = (CEILING - 1) - used
        prev = pick(track, prev, day, target, OT_BOOK_TOL, OT_CH_TOL, max_today)
        cuts.append(prev)
    return cuts


def slice_words(track: Track, cuts: list[int]) -> list[int]:
    words: list[int] = []
    prev = 0
    for end in cuts:
        words.append(track.prefix[end] - track.prefix[prev])
        prev = end
    return words


def combined(ot_w: list[int], nt_w: list[int], psa_w: list[int], pro_w: list[int]) -> list[int]:
    return [ot_w[i] + nt_w[i] + psa_w[i] + pro_w[i] for i in range(DAYS)]


def overflow(totals: list[int]) -> int:
    return sum(max(0, words - (CEILING - 1)) for words in totals)


def repair(tracks: dict[str, Track], cuts: dict[str, list[int]]) -> int:
    """Move whole atoms onto a neighbor when a day is over the ceiling.

    A move is kept only when the total words over the ceiling falls.
    """
    order = ("PRO", "PSA", "NT", "OT")
    moves = 0

    def totals() -> list[int]:
        parts = [slice_words(tracks[name], cuts[name]) for name in TRACK_ORDER]
        return combined(*parts)

    def start(name: str, day: int) -> int:
        return 0 if day == 0 else cuts[name][day - 1]

    for _pass in range(40):
        if overflow(totals()) == 0:
            return moves
        progressed = False
        for day in range(DAYS - 1):
            while totals()[day] >= CEILING:
                moved = False
                for name in order:
                    if cuts[name][day] - start(name, day) < 2:
                        continue
                    before = overflow(totals())
                    cuts[name][day] -= 1
                    after = overflow(totals())
                    if after < before:
                        moves += 1
                        moved = True
                        progressed = True
                        break
                    cuts[name][day] += 1
                if not moved:
                    break
        for day in range(DAYS - 1, 0, -1):
            while totals()[day] >= CEILING:
                moved = False
                for name in order:
                    if cuts[name][day] - start(name, day) < 2:
                        continue
                    gain = tracks[name].atoms[start(name, day)].words
                    if totals()[day - 1] + gain >= CEILING:
                        continue
                    before = overflow(totals())
                    cuts[name][day - 1] += 1
                    after = overflow(totals())
                    if after < before:
                        moves += 1
                        moved = True
                        progressed = True
                        break
                    cuts[name][day - 1] -= 1
                if not moved:
                    break
        if not progressed:
            return moves
    return moves


def day_verses(track: Track, cuts: list[int], day: int) -> list[Verse]:
    start = 0 if day == 0 else cuts[day - 1]
    end = cuts[day]
    out: list[Verse] = []
    for atom in track.atoms[start:end]:
        out.extend(atom.verses)
    return out


def contiguous_spans(verses: list[Verse]) -> list[tuple[Verse, Verse]]:
    if not verses:
        raise SystemExit("reading section is empty")
    spans: list[tuple[Verse, Verse]] = []
    start_i = 0
    for i in range(len(verses) - 1):
        curr = verses[i]
        nxt = verses[i + 1]
        if curr.book == nxt.book:
            continue
        if ALL_BOOKS.index(nxt.book) == ALL_BOOKS.index(curr.book) + 1:
            continue
        spans.append((verses[start_i], verses[i]))
        start_i = i + 1
    spans.append((verses[start_i], verses[-1]))
    return spans


def format_friendly_range(start: Verse, end: Verse) -> str:
    if start.book == end.book and start.chapter == end.chapter and start.verse == end.verse:
        return f"{BOOK_NAMES[start.book]} {start.chapter}:{start.verse}"
    if start.book == end.book:
        if start.chapter == end.chapter:
            return f"{BOOK_NAMES[start.book]} {start.chapter}:{start.verse}\u2013{end.verse}"
        return f"{BOOK_NAMES[start.book]} {start.chapter}:{start.verse} \u2013 {end.chapter}:{end.verse}"
    return (
        f"{BOOK_NAMES[start.book]} {start.chapter}:{start.verse} \u2013 "
        f"{BOOK_NAMES[end.book]} {end.chapter}:{end.verse}"
    )


def section_api(verses: list[Verse]) -> str:
    spans = contiguous_spans(verses)
    return ";".join(f"{start.id}-{end.id}" for start, end in spans)


def section_friendly(verses: list[Verse]) -> str:
    spans = contiguous_spans(verses)
    return ", ".join(format_friendly_range(start, end) for start, end in spans)


def make_entry(date_str: str, groups: dict[str, list[Verse]]) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "day": date_str,
        "api_format": ",".join(section_api(groups[name]) for name in TRACK_ORDER),
        "text_friendly": ", ".join(section_friendly(groups[name]) for name in TRACK_ORDER),
    }
    for name in TRACK_ORDER:
        entry[COUNT_KEYS[name]] = len(groups[name])
    return entry


def expand_api_section(section: str, position: dict[str, int], ordered: list[str]) -> list[str]:
    """Expand one readings.json section into canonical verse ids, honoring ';' gaps."""
    found: list[str] = []
    for part in section.split(";"):
        piece = part.strip()
        if not piece:
            continue
        if "-" in piece:
            start, end = piece.split("-", 1)
        else:
            start = end = piece
        start_at = position[start.strip()]
        end_at = position[end.strip()]
        if end_at < start_at:
            raise SystemExit(f"range walks backward: {piece}")
        found.extend(ordered[start_at : end_at + 1])
    return found


def assert_cover(tracks: dict[str, Track], cuts: dict[str, list[int]], verses: list[Verse]) -> None:
    seen: list[str] = []
    for name in TRACK_ORDER:
        track = tracks[name]
        prev = 0
        for end in cuts[name]:
            if end <= prev:
                raise SystemExit(f"{name} cut did not advance")
            prev = end
        if prev != track.n:
            raise SystemExit(f"{name} ended at atom {prev} of {track.n}")
        ids = [verse.id for atom in track.atoms for verse in atom.verses]
        if len(ids) != len(set(ids)):
            raise SystemExit(f"{name} repeats a verse inside the track")
        seen.extend(ids)
    if len(seen) != len(set(seen)):
        raise SystemExit("verse repeated across tracks")
    if set(seen) != {verse.id for verse in verses}:
        raise SystemExit("verse coverage is not the KJV canon")


def plan_tracks(
    tracks: dict[str, Track],
) -> tuple[dict[str, list[int]], list[int], list[int], list[int], list[int], int]:
    psa_cuts = assign_even(tracks["PSA"])
    pro_cuts = assign_even(tracks["PRO"])
    nt_cuts = assign_structural(tracks["NT"], NT_BOOK_TOL, NT_CH_TOL)
    psa_w = slice_words(tracks["PSA"], psa_cuts)
    pro_w = slice_words(tracks["PRO"], pro_cuts)
    nt_w = slice_words(tracks["NT"], nt_cuts)
    ot_cuts = assign_ot(tracks["OT"], nt_w, psa_w, pro_w)
    cuts = {"OT": ot_cuts, "NT": nt_cuts, "PSA": psa_cuts, "PRO": pro_cuts}
    moves = repair(tracks, cuts)
    ot_w = slice_words(tracks["OT"], cuts["OT"])
    nt_w = slice_words(tracks["NT"], cuts["NT"])
    psa_w = slice_words(tracks["PSA"], cuts["PSA"])
    pro_w = slice_words(tracks["PRO"], cuts["PRO"])
    return cuts, ot_w, nt_w, psa_w, pro_w, moves


def build_readings() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    verses, units = load()
    tracks, notes = build(verses, units)
    for name, total in EXPECTED_WORDS.items():
        if tracks[name].total != total:
            raise SystemExit(f"{name} words {tracks[name].total} != {total}")
    if len(verses) != 31102:
        raise SystemExit(f"verse count {len(verses)}")

    cuts, ot_w, nt_w, psa_w, pro_w, moves = plan_tracks(tracks)
    assert_cover(tracks, cuts, verses)
    totals = combined(ot_w, nt_w, psa_w, pro_w)
    if any(words <= 0 for words in ot_w + nt_w + psa_w + pro_w):
        raise SystemExit("empty track slot")
    if any(words >= CEILING for words in totals):
        raise SystemExit("a day is still at or over 2,700 KJV words")

    base = dt.date(2026, 1, 1)
    readings: list[dict[str, Any]] = []
    for i in range(DAYS):
        label = (base + dt.timedelta(days=i)).strftime("%m%d")
        groups = {name: day_verses(tracks[name], cuts[name], i) for name in TRACK_ORDER}
        readings.append(make_entry(label, groups))

    heavy = max(range(DAYS), key=lambda i: totals[i])
    report = {
        "moves": moves,
        "totals": totals,
        "ot_w": ot_w,
        "nt_w": nt_w,
        "psa_w": psa_w,
        "pro_w": pro_w,
        "notes": notes,
        "atoms": {name: tracks[name].n for name in TRACK_ORDER},
        "heavy_day": readings[heavy]["day"],
        "heavy_words": totals[heavy],
    }
    return readings, report


def main() -> None:
    readings, report = build_readings()
    atomic_write_json(str(OUT_PATH), readings)
    totals: list[int] = report["totals"]
    ordered = sorted(totals)
    print(f"Wrote {len(readings)} days to {OUT_PATH}")
    print(
        f"words min/median/max {ordered[0]}/{ordered[len(ordered) // 2]}/{ordered[-1]} "
        f"heavy {report['heavy_day']}={report['heavy_words']} repair={report['moves']} "
        f"unitless={report['notes']['unitless']}"
    )
    print("First Day:", readings[0])
    print("Last Day:", readings[-1])


if __name__ == "__main__":
    main()
