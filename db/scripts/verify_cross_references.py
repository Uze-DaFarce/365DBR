#!/usr/bin/env python3
"""Fail-closed gate for the Cross-Testament bridge.

Tier 1 ``cross_references`` must match the SHA-256 locked Level 1A review
file. Expected pairs are copied here and are not imported from the loader.
No TSK or other external row may sit in that table. The separate external
table is read only when ``include_tier2_external`` is true, and those rows
come back tagged ``unverified_external``.

Date seed 20261228 spot-checks ROM.9, HEB.1, GAL.3, ACT.13, and ISA.53.
GAL.3 has Greek citation tokens whose King James wording does not lock a
Westminster verse, so this gate does not demand a GAL.3 bridge row.

Usage, from the monorepo root:
  python3 db/scripts/verify_cross_references.py
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.cross_references import CrossReference, list_cross_references  # noqa: E402

TSV_PATH = ROOT / "db" / "review" / "explicit-ot-nt-quotes.tsv"
SHA_PATH = ROOT / "db" / "review" / "explicit-ot-nt-quotes.sha256"
MANIFEST_NAME = "db/review/explicit-ot-nt-quotes.tsv"
EXPECTED_SHA = "3c1e9b928fc8490f1621ff96f317b64a310a124be3f13592e4c5c3181669342d"
EXPECTED_ROWS = 47
RECORD_SOURCE = "vault-level-1a"
REF_TYPE = "explicit_quote"
HEADER = (
    "source_start",
    "source_end",
    "target_start",
    "target_end",
    "ref_type",
    "citation_formula",
    "witness",
)
TRIVIAL = ("GEN.1.1", "MAT.1.1")
# (source_start, source_end, target_start, target_end)
REQUIRED: tuple[tuple[str, str, str, str], ...] = (
    ("ROM.9.17", "ROM.9.17", "EXO.9.16", "EXO.9.16"),
    ("ROM.9.27", "ROM.9.27", "ISA.10.22", "ISA.10.22"),
    ("HEB.1.5", "HEB.1.5", "PSA.2.7", "PSA.2.7"),
    ("HEB.1.13", "HEB.1.13", "PSA.110.1", "PSA.110.1"),
    ("ACT.13.33", "ACT.13.33", "PSA.2.7", "PSA.2.7"),
    ("JHN.12.38", "JHN.12.38", "ISA.53.1", "ISA.53.1"),
)
FORBIDDEN: tuple[tuple[str, str, str, str], ...] = (
    ("MRK.12.26", "MRK.12.26", "GEN.31.53", "GEN.31.53"),
    ("LUK.20.37", "LUK.20.37", "GEN.31.53", "GEN.31.53"),
    ("ACT.4.26", "ACT.4.26", "NUM.16.11", "NUM.16.11"),
    ("1CO.10.7", "1CO.10.7", "GEN.25.34", "GEN.25.34"),
    ("1CO.1.20", "1CO.1.20", "ISA.33.18", "ISA.33.18"),
)
SPOTS: tuple[tuple[str, int], ...] = (
    ("ROM", 9),
    ("HEB", 1),
    ("GAL", 3),
    ("ACT", 13),
    ("ISA", 53),
)
GAL_FORMULA_VERSES = ("GAL.3.8", "GAL.3.10", "GAL.3.13")
FIXTURE_SOURCE = "verifier-fixture"
FIXTURE = ("GAL.3.10", "GAL.3.10", "DEU.27.26", "DEU.27.26", FIXTURE_SOURCE, 1)

EXPLICIT_SQL: LiteralString = """
SELECT source_start, source_end, target_start, target_end, ref_type,
       citation_formula, note, source, sha256_lock
FROM cross_references
WHERE ref_type = %s
ORDER BY source_start, source_end, target_start, target_end, ref_type
"""
OTHER_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM cross_references
WHERE ref_type <> %s
"""
EXTERNAL_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM cross_references
WHERE lower(coalesce(source, '')) LIKE %s
   OR lower(coalesce(source, '')) LIKE %s
   OR lower(coalesce(note, '')) LIKE %s
   OR lower(coalesce(citation_formula, '')) LIKE %s
   OR ref_type NOT IN (%s, %s)
"""
TRIVIAL_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM cross_references
WHERE source_start IN (%s, %s)
   OR source_end IN (%s, %s)
   OR target_start IN (%s, %s)
   OR target_end IN (%s, %s)
"""
FORMULA_SQL: LiteralString = """
SELECT DISTINCT verse_id
FROM original_tokens
WHERE language = %s
  AND verse_id = ANY(%s)
  AND (
      surface_text LIKE %s
      OR surface_text LIKE %s
      OR surface_text LIKE %s
      OR surface_text LIKE %s
  )
ORDER BY verse_id
"""
SEPARATION_SQL: LiteralString = """
SELECT table_name, column_name
FROM information_schema.columns
WHERE table_schema = %s
  AND table_name IN (%s, %s)
  AND column_name = %s
"""
TIER2_COUNT_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM tier2_external_cross_references
WHERE external_source = %s
"""
INSERT_FIXTURE_SQL: LiteralString = """
INSERT INTO tier2_external_cross_references (
    source_start, source_end, target_start, target_end, external_source, votes_or_weight
) VALUES (%s, %s, %s, %s, %s, %s)
"""


class _Rollback(Exception):
    """Abort the fixture transaction without treating the test as a crash."""


def _int_of(row: dict[str, Any] | None) -> int:
    if row is None:
        raise SystemExit("Expected a count row")
    value = row["n"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SystemExit("Expected an integer count")
    return value


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise SystemExit(f"Expected text in {label}")
    return value


def read_locked_rows() -> list[tuple[str, str, str, str, str, str, str]]:
    if not TSV_PATH.is_file() or not SHA_PATH.is_file():
        raise SystemExit("Level 1A review file is missing")
    raw = TSV_PATH.read_bytes()
    manifest = SHA_PATH.read_bytes()
    if b"\r" in raw or b"\r" in manifest:
        raise SystemExit("CR line ending in the Level 1A review file")
    if not raw.endswith(b"\n") or not manifest.endswith(b"\n"):
        raise SystemExit("Level 1A review file is missing a trailing LF")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("UTF-8 BOM is not allowed in the Level 1A review file")
    digest = hashlib.sha256(raw).hexdigest()
    expected_manifest = f"{EXPECTED_SHA}  {MANIFEST_NAME}\n".encode()
    if digest != EXPECTED_SHA or manifest != expected_manifest:
        raise SystemExit("SHA-256 manifest does not match the locked Level 1A digest")
    lines = raw.decode("utf-8").splitlines()
    if not lines or lines[0] != "\t".join(HEADER):
        raise SystemExit("Level 1A header mismatch")
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    for line_number, line in enumerate(lines[1:], start=2):
        fields = line.split("\t")
        if len(fields) != len(HEADER):
            raise SystemExit(f"Bad column count at line {line_number}")
        if any(field.strip() == "" or field != field.strip() for field in fields):
            raise SystemExit(f"Empty or padded field at line {line_number}")
        if fields[4] != REF_TYPE:
            raise SystemExit(f"ref_type is not {REF_TYPE} at line {line_number}")
        rows.append((fields[0], fields[1], fields[2], fields[3], fields[4], fields[5], fields[6]))
    if len(rows) != EXPECTED_ROWS:
        raise SystemExit(f"Level 1A review file has {len(rows)} rows, expected {EXPECTED_ROWS}")
    return rows


def db_explicit_rows(conn: Any) -> tuple[list[tuple[str, str, str, str, str, str, str]], int]:
    """Return locked-field tuples and how many rows break source or sha256_lock."""
    with conn.cursor() as cur:
        cur.execute(EXPLICIT_SQL, (REF_TYPE,))
        found = cur.fetchall()
    rows: list[tuple[str, str, str, str, str, str, str]] = []
    broken = 0
    for row in found:
        if not isinstance(row, dict):
            raise SystemExit("Postgres row was not a dict")
        rows.append(
            (
                _text(row.get("source_start"), "source_start"),
                _text(row.get("source_end"), "source_end"),
                _text(row.get("target_start"), "target_start"),
                _text(row.get("target_end"), "target_end"),
                _text(row.get("ref_type"), "ref_type"),
                _text(row.get("citation_formula"), "citation_formula"),
                _text(row.get("note"), "note"),
            )
        )
        if row.get("source") != RECORD_SOURCE or row.get("sha256_lock") != EXPECTED_SHA:
            broken += 1
    return rows, broken


def formula_verses(conn: Any) -> list[str]:
    with conn.cursor() as cur:
        cur.execute(
            FORMULA_SQL,
            (
                "greek",
                list(GAL_FORMULA_VERSES),
                "%γέγραπται%",
                "%γεγραμμέν%",
                "%γραφὴ%",
                "%γραφή%",
            ),
        )
        found = cur.fetchall()
    verses: list[str] = []
    for row in found:
        if not isinstance(row, dict):
            raise SystemExit("Postgres row was not a dict")
        verses.append(_text(row.get("verse_id"), "verse_id"))
    return verses


def check_isolation() -> list[str]:
    failures: list[str] = []
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(TIER2_COUNT_SQL, (FIXTURE_SOURCE,))
            before = _int_of(cur.fetchone())
        conn.rollback()
        try:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(INSERT_FIXTURE_SQL, FIXTURE)
                default_rows = list_cross_references(conn, book="GAL", chapter=3)
                opted = list_cross_references(conn, book="GAL", chapter=3, include_tier2_external=True)
                entire = list_cross_references(conn)
                try:
                    list_cross_references(conn, include_tier2_external=True)
                    failures.append("opt-in without a book or verse filter did not raise")
                except ValueError:
                    pass
                if _has_external(default_rows) or _has_external(entire):
                    failures.append("default read returned an external row")
                fixture_rows = [
                    row
                    for row in opted
                    if row.source_start == FIXTURE[0]
                    and row.target_start == FIXTURE[2]
                    and row.tier == "unverified_external"
                    and row.external_source == FIXTURE_SOURCE
                    and row.ref_type is None
                ]
                if len(fixture_rows) != 1:
                    failures.append("opt-in read did not tag the fixture unverified_external")
                raise _Rollback()
        except _Rollback:
            pass
        with conn.cursor() as cur:
            cur.execute(TIER2_COUNT_SQL, (FIXTURE_SOURCE,))
            after = _int_of(cur.fetchone())
        conn.rollback()
        if after != before:
            failures.append("verifier fixture stayed in tier2_external_cross_references")
    finally:
        conn.close()
    return failures


def _has_external(rows: list[CrossReference]) -> bool:
    return any(row.tier != "tier1" or row.external_source is not None for row in rows)


def rescan_matches() -> bool:
    completed = subprocess.run(
        [sys.executable, str(ROOT / "db" / "scripts" / "build_explicit_quotes.py"), "--verify"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if completed.returncode != 0 or "verify ok" not in completed.stdout:
        sys.stderr.write(completed.stderr)
        return False
    return True


def main() -> int:
    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    locked = read_locked_rows()
    locked_pairs = {(row[0], row[1], row[2], row[3]) for row in locked}
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            print("Postgres connection is not read-only")
            return 1
        stored, broken_lock = db_explicit_rows(conn)
        with conn.cursor() as cur:
            cur.execute(OTHER_SQL, (REF_TYPE,))
            other = _int_of(cur.fetchone())
            cur.execute(
                EXTERNAL_SQL,
                ("%tsk%", "%openbible%", "%tsk%", "%tsk%", "explicit_quote", "lxx_root_equivalent"),
            )
            external = _int_of(cur.fetchone())
            cur.execute(TRIVIAL_SQL, TRIVIAL * 4)
            trivial = _int_of(cur.fetchone())
            cur.execute(
                SEPARATION_SQL,
                ("public", "cross_references", "tier2_external_cross_references", "external_source"),
            )
            separation = cur.fetchall()
        formulas = formula_verses(conn)
        spots = [(book, chapter, list_cross_references(conn, book=book, chapter=chapter)) for book, chapter in SPOTS]
    finally:
        conn.close()

    stored_pairs = {(row[0], row[1], row[2], row[3]) for row in stored}
    external_tables = set()
    for row in separation:
        if isinstance(row, dict):
            external_tables.add((row.get("table_name"), row.get("column_name")))

    print("=== cross references ===")
    print(f"  Level 1B rows: {other}")
    check("locked row count", len(locked) == EXPECTED_ROWS, str(len(locked)))
    check("vault explicit_quote rows match the lock", sorted(stored) == sorted(locked), str(len(stored)))
    check("every explicit_quote row keeps vault source and sha256_lock", broken_lock == 0, str(broken_lock))
    check("no TSK or OpenBible provenance in Tier 1", external == 0, str(external))
    check("no trivial GEN.1.1 or MAT.1.1 endpoint", trivial == 0, str(trivial))
    check(
        "external_source column is only on the Tier 2 table",
        external_tables == {("tier2_external_cross_references", "external_source")},
    )
    for pair in REQUIRED:
        check(f"required {pair[0]} -> {pair[2]}", pair in stored_pairs)
    for pair in FORBIDDEN:
        check(f"absent {pair[0]} -> {pair[2]}", pair not in stored_pairs and pair not in locked_pairs)
    check("GAL.3 citation tokens", set(formulas) == set(GAL_FORMULA_VERSES), str(formulas))
    for book, chapter, rows in spots:
        external_here = [row for row in rows if row.tier != "tier1"]
        print(f"  spot {book}.{chapter}: {len(rows)} tier1")
        check(f"spot {book}.{chapter} is Tier 1 only", external_here == [])
    rom = next(rows for book, chapter, rows in spots if book == "ROM" and chapter == 9)
    heb = next(rows for book, chapter, rows in spots if book == "HEB" and chapter == 1)
    act = next(rows for book, chapter, rows in spots if book == "ACT" and chapter == 13)
    isa = next(rows for book, chapter, rows in spots if book == "ISA" and chapter == 53)
    check("ROM.9 helper returns EXO.9.16", any(row.target_start == "EXO.9.16" for row in rom))
    check("ROM.9 helper returns ISA.10.22", any(row.target_start == "ISA.10.22" for row in rom))
    check(
        "HEB.1 helper returns PSA.2.7 and PSA.110.1",
        {row.target_start for row in heb} >= {"PSA.2.7", "PSA.110.1"},
    )
    check(
        "ACT.13 helper returns PSA.2.7",
        any(row.source_start == "ACT.13.33" and row.target_start == "PSA.2.7" for row in act),
    )
    check(
        "ISA.53 helper returns JHN.12.38",
        any(row.source_start == "JHN.12.38" and row.target_start == "ISA.53.1" for row in isa),
    )
    for message in check_isolation():
        check(message, False)
    try:
        scanned_ok = rescan_matches()
    except subprocess.TimeoutExpired:
        scanned_ok = False
    check("rescan matches the locked review file", scanned_ok)
    if failures:
        print(f"FAIL {failures}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
