#!/usr/bin/env python3
"""Fail-closed gate for Tier 1 literary units.

Reads the vault only. Expected counts are copied here and are not imported
from the loader. Every canonical KJV verse must belong to at least one unit.
Psalms stay at 359 stanza units. GEN.2.4–3.15, EXO.3.1–4.17, and
JHN.7.53–8.11 stay one unit each.

Usage, from the monorepo root:
  python3 db/scripts/verify_literary_units.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

EXPECTED_KJV_VERSES = 31102
EXPECTED_UNITS = 5045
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
# Unit starts whose first verse is the first KJV verse after \p or \b.
EXPECTED_KJV_CONFIRMED = 2811
EXPECTED_GAPPED = 11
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

COUNT_SQL = """
SELECT primary_source, count(*)::int AS n
FROM literary_units
GROUP BY primary_source
ORDER BY primary_source
"""
CROSS_SQL = """
SELECT primary_source, count(*)::int AS n
FROM literary_units
WHERE crosses_chapter
GROUP BY primary_source
ORDER BY primary_source
"""
CONFIRMED_SQL = """
SELECT
    count(*)::int AS units,
    count(*) FILTER (WHERE kjv_confirmed)::int AS confirmed
FROM literary_units
"""
MISSING_SQL = """
SELECT vs.id AS verse_id
FROM verses AS vs
JOIN verse_translations AS vt ON vt.verse_id = vs.id
JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
WHERE NOT EXISTS (
    SELECT 1
    FROM literary_unit_verses AS luv
    WHERE luv.verse_id = vs.id
)
ORDER BY vs.verse_order, vs.id
LIMIT 8
"""
EXTRA_SQL = """
SELECT luv.verse_id
FROM literary_unit_verses AS luv
WHERE NOT EXISTS (
    SELECT 1
    FROM verse_translations AS vt
    JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
    WHERE vt.verse_id = luv.verse_id
)
ORDER BY luv.verse_id
LIMIT 8
"""
DISTINCT_SQL = """
SELECT count(DISTINCT verse_id)::int AS n
FROM literary_unit_verses
"""
SPAN_SQL = """
SELECT
    lu.unit_id,
    lu.primary_source,
    lu.crosses_chapter,
    lu.kjv_confirmed,
    lu.metadata,
    count(luv.verse_id)::int AS members
FROM literary_units AS lu
JOIN literary_unit_verses AS luv ON luv.unit_id = lu.unit_id
WHERE lu.start_verse_id = %s
  AND lu.end_verse_id = %s
GROUP BY lu.unit_id, lu.primary_source, lu.crosses_chapter, lu.kjv_confirmed, lu.metadata
"""
NT_SQL = """
SELECT lu.start_verse_id, lu.end_verse_id
FROM literary_units AS lu
JOIN books AS b ON b.code = lu.book_code
WHERE lu.primary_source = 'grctr_usx'
  AND lu.crosses_chapter
ORDER BY b.order_canonical, lu.unit_index, lu.unit_id
"""
MULTI_SQL = """
SELECT verse_id, count(*)::int AS n
FROM literary_unit_verses
GROUP BY verse_id
HAVING count(*) > 1
ORDER BY verse_id
"""
BOUND_SQL = """
SELECT lu.unit_id
FROM literary_units AS lu
JOIN LATERAL (
    SELECT vs.id AS verse_id
    FROM literary_unit_verses AS luv
    JOIN verses AS vs ON vs.id = luv.verse_id
    WHERE luv.unit_id = lu.unit_id
    ORDER BY vs.chapter, vs.verse, vs.id
    LIMIT 1
) AS first_verse ON TRUE
JOIN LATERAL (
    SELECT vs.id AS verse_id
    FROM literary_unit_verses AS luv
    JOIN verses AS vs ON vs.id = luv.verse_id
    WHERE luv.unit_id = lu.unit_id
    ORDER BY vs.chapter DESC, vs.verse DESC, vs.id DESC
    LIMIT 1
) AS last_verse ON TRUE
JOIN verses AS start_verse ON start_verse.id = lu.start_verse_id
JOIN verses AS end_verse ON end_verse.id = lu.end_verse_id
WHERE first_verse.verse_id <> lu.start_verse_id
   OR last_verse.verse_id <> lu.end_verse_id
   OR start_verse.book_code <> lu.book_code
   OR end_verse.book_code <> lu.book_code
   OR lu.crosses_chapter <> (start_verse.chapter <> end_verse.chapter)
   OR lu.unit_id <> lu.book_code || '.' || lpad(lu.unit_index::text, 4, '0')
LIMIT 8
"""
INDEX_SQL = """
SELECT book_code, count(*)::int AS n, min(unit_index)::int AS low, max(unit_index)::int AS high
FROM literary_units
GROUP BY book_code
HAVING min(unit_index) <> 1 OR max(unit_index) <> count(*)
"""
PSA_SQL = """
SELECT count(*)::int AS n
FROM literary_units
WHERE book_code = 'PSA'
  AND primary_source = 'kjv_usfm_stanza'
  AND crosses_chapter = FALSE
"""
GAPPED_SQL = """
SELECT count(*)::int AS n
FROM literary_units
WHERE metadata->>'english_contiguous' = 'false'
"""


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            print("Postgres connection is not read-only")
            return 1
        with conn.cursor() as cur:
            sources = count_map(cur, COUNT_SQL)
            crosses = count_map(cur, CROSS_SQL)
            confirmed_row = one_mapping(cur, CONFIRMED_SQL)
            cur.execute(MISSING_SQL, ("KJV",))
            missing = [text_of(row.get("verse_id")) for row in cur.fetchall()]
            cur.execute(EXTRA_SQL, ("KJV",))
            extra = [text_of(row.get("verse_id")) for row in cur.fetchall()]
            distinct = one_int(cur, DISTINCT_SQL)
            cur.execute(NT_SQL)
            nt_crosses = [
                (text_of(row.get("start_verse_id")), text_of(row.get("end_verse_id"))) for row in cur.fetchall()
            ]
            cur.execute(MULTI_SQL)
            multi_rows = [(text_of(row.get("verse_id")), int_of(row.get("n"))) for row in cur.fetchall()]
            cur.execute(BOUND_SQL)
            bad_bounds = [text_of(row.get("unit_id")) for row in cur.fetchall()]
            cur.execute(INDEX_SQL)
            bad_index = [text_of(row.get("book_code")) for row in cur.fetchall()]
            psa = one_int(cur, PSA_SQL)
            gapped = one_int(cur, GAPPED_SQL)
            spans = {
                "GEN.2.4": span(cur, "GEN.2.4", "GEN.3.15"),
                "EXO.3.1": span(cur, "EXO.3.1", "EXO.4.17"),
                "JHN.7.53": span(cur, "JHN.7.53", "JHN.8.11"),
                "PSA.1.1": span(cur, "PSA.1.1", "PSA.1.3"),
                "PSA.1.4": span(cur, "PSA.1.4", "PSA.1.6"),
            }
    finally:
        conn.close()

    print("=== literary units ===")
    check("primary_source counts", sources == EXPECTED_SOURCE, str(sources))
    check(
        "crosses_chapter counts",
        all(crosses.get(source, 0) == expected for source, expected in EXPECTED_CROSS.items())
        and set(crosses) <= set(EXPECTED_CROSS),
        str(crosses),
    )
    check("unit total", sum(sources.values()) == EXPECTED_UNITS, str(sum(sources.values())))
    check("KJV verses missing from every unit", missing == [], str(missing))
    check("junction verses outside the KJV spine", extra == [], str(extra))
    check("distinct KJV verses", distinct == EXPECTED_KJV_VERSES, str(distinct))
    check("NT cross-chapter seams", tuple(nt_crosses) == NT_CROSSES, str(nt_crosses))
    check("Psalms stanza units", psa == 359, str(psa))
    check("ranges that are not one chapter-verse span", gapped == EXPECTED_GAPPED, str(gapped))
    check("bounds, chapter flag, and unit id", bad_bounds == [], str(bad_bounds))
    check("unit index is 1..n inside each book", bad_index == [], str(bad_index))
    doubles = [verse_id for verse_id, count in multi_rows if count == 2]
    triples = [(verse_id, count) for verse_id, count in multi_rows if count == 3]
    higher = [verse_id for verse_id, count in multi_rows if count > 3]
    check("English verses in two units", len(doubles) == 87, str(len(doubles)))
    check(
        "EZR.8.2 and NEH.3.4 are in three units",
        triples == [("EZR.8.2", 3), ("NEH.3.4", 3)] and higher == [],
        str(triples),
    )
    check_span(check, spans["GEN.2.4"], "wlc_masoretic", True, "samekh", 37, None)
    check_span(check, spans["EXO.3.1"], "wlc_masoretic", True, "pe", 39, None)
    check_span(check, spans["JHN.7.53"], "grctr_usx", True, None, 12, None)
    check_span(check, spans["PSA.1.1"], "kjv_usfm_stanza", False, None, 3, False)
    check_span(check, spans["PSA.1.4"], "kjv_usfm_stanza", False, None, 3, True)
    units = int_of(confirmed_row.get("units"))
    confirmed = int_of(confirmed_row.get("confirmed"))
    rate = (confirmed / units) if units else 0.0
    check(
        "kjv_confirmed count",
        confirmed == EXPECTED_KJV_CONFIRMED and units == EXPECTED_UNITS,
        f"{confirmed}/{units} = {rate:.6f}",
    )

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === "
        f"units={EXPECTED_UNITS} kjv={EXPECTED_KJV_VERSES} "
        f"ot_cross=151 nt_cross=11 psalms=359 "
        f"kjv_confirmed={confirmed}/{units}"
    )
    return 0


def check_span(
    check: Any,
    row: dict[str, Any] | None,
    source: str,
    crosses: bool,
    mark: str | None,
    members: int,
    confirmed: bool | None,
) -> None:
    if row is None:
        check(f"span {source}", False, "missing unit")
        return
    metadata = row.get("metadata")
    closing = metadata.get("closing_mark") if isinstance(metadata, dict) else None
    name = f"{row.get('unit_id')} {source}"
    ok = (
        row.get("primary_source") == source
        and row.get("crosses_chapter") is crosses
        and int_of(row.get("members")) == members
        and (mark is None or closing == mark)
        and (confirmed is None or row.get("kjv_confirmed") is confirmed)
    )
    check(name, ok, f"members={row.get('members')} mark={closing} confirmed={row.get('kjv_confirmed')}")


def count_map(cur: Any, sql: str) -> dict[str, int]:
    cur.execute(sql)
    found: dict[str, int] = {}
    for row in cur.fetchall():
        if isinstance(row, dict):
            found[text_of(row.get("primary_source"))] = int_of(row.get("n"))
    return found


def one_mapping(cur: Any, sql: str) -> dict[str, Any]:
    cur.execute(sql)
    row: object = cur.fetchone()
    if not isinstance(row, dict):
        return {}
    return row


def one_int(cur: Any, sql: str) -> int:
    row = one_mapping(cur, sql)
    return int_of(row.get("n"))


def span(cur: Any, start: str, end: str) -> dict[str, Any] | None:
    cur.execute(SPAN_SQL, (start, end))
    rows = [row for row in cur.fetchall() if isinstance(row, dict)]
    if len(rows) != 1:
        return None
    return rows[0]


def text_of(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value


def int_of(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return -1
    return value


if __name__ == "__main__":
    sys.exit(main())
