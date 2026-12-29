#!/usr/bin/env python3
"""Load an external cross-reference list into Tier 2 only.

The vault key is ``tsk-1834``. Rows go to ``tier2_external_cross_references``
and never into Tier 1 ``cross_references``. When no local file is present this
script fetches the OpenBible cross-reference list (a Votes-weighted public
file in the same unverified class) into ``apps/365DBR/RAW/TSK/``. A blocked
download stops this step and leaves ``--path`` ready for a local TSV.

Accepted TSV columns, with or without a header:
  From, To, Votes
Verse ids may be OpenBible abbreviations (``Gen.1.1``) or vault ids (``GEN.1.1``).
A hyphenated range (``Prov.8.22-Prov.8.30``) fills the start and end columns.
Unresolved ids and negative votes are skipped. A file that resolves nothing,
or a large file that misses more than ten percent of its rows, is not loaded.

Usage, from the monorepo root:
  python3 db/scripts/load_tier2_tsk.py --dry-run
  python3 db/scripts/load_tier2_tsk.py
  python3 db/scripts/load_tier2_tsk.py --verify
  python3 db/scripts/load_tier2_tsk.py --path apps/365DBR/RAW/TSK/cross-references.txt
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

EXTERNAL_SOURCE = "tsk-1834"
OPENBIBLE_URL = "https://a.openbible.info/data/cross-references.zip"
RAW_DIR = ROOT / "apps" / "365DBR" / "RAW" / "TSK"
EXTRACTED_NAME = "cross-references.txt"
LOCAL_NAMES = (EXTRACTED_NAME, "cross_references.txt", "tskxref.txt")
BATCH = 5000
# A file this large is the OpenBible list. A broken book map must not load.
LARGE_FILE_ROWS = 100_000
MIN_RESOLVED_RATIO = 0.90

OPENBIBLE_BOOKS: dict[str, str] = {
    "Gen": "GEN",
    "Exod": "EXO",
    "Lev": "LEV",
    "Num": "NUM",
    "Deut": "DEU",
    "Josh": "JOS",
    "Judg": "JDG",
    "Ruth": "RUT",
    "1Sam": "1SA",
    "2Sam": "2SA",
    "1Kgs": "1KI",
    "2Kgs": "2KI",
    "1Chr": "1CH",
    "2Chr": "2CH",
    "Ezra": "EZR",
    "Neh": "NEH",
    "Esth": "EST",
    "Job": "JOB",
    "Ps": "PSA",
    "Prov": "PRO",
    "Eccl": "ECC",
    "Song": "SNG",
    "Isa": "ISA",
    "Jer": "JER",
    "Lam": "LAM",
    "Ezek": "EZK",
    "Dan": "DAN",
    "Hos": "HOS",
    "Joel": "JOL",
    "Amos": "AMO",
    "Obad": "OBA",
    "Jonah": "JON",
    "Mic": "MIC",
    "Nah": "NAM",
    "Hab": "HAB",
    "Zeph": "ZEP",
    "Hag": "HAG",
    "Zech": "ZEC",
    "Mal": "MAL",
    "Matt": "MAT",
    "Mark": "MRK",
    "Luke": "LUK",
    "John": "JHN",
    "Acts": "ACT",
    "Rom": "ROM",
    "1Cor": "1CO",
    "2Cor": "2CO",
    "Gal": "GAL",
    "Eph": "EPH",
    "Phil": "PHP",
    "Col": "COL",
    "1Thess": "1TH",
    "2Thess": "2TH",
    "1Tim": "1TI",
    "2Tim": "2TI",
    "Titus": "TIT",
    "Phlm": "PHM",
    "Heb": "HEB",
    "Jas": "JAS",
    "1Pet": "1PE",
    "2Pet": "2PE",
    "1John": "1JN",
    "2John": "2JN",
    "3John": "3JN",
    "Jude": "JUD",
    "Rev": "REV",
}
VAULT_BOOKS = frozenset(OPENBIBLE_BOOKS.values())

VERSE_SQL: LiteralString = "SELECT id FROM verses"
TIER1_COUNT_SQL: LiteralString = "SELECT count(*)::int AS n FROM cross_references"
TIER1_EXTERNAL_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM cross_references
WHERE lower(coalesce(source, '')) LIKE %s
   OR lower(coalesce(note, '')) LIKE %s
   OR lower(coalesce(citation_formula, '')) LIKE %s
"""
OTHER_SOURCES_SQL: LiteralString = """
SELECT external_source, count(*)::int AS n
FROM tier2_external_cross_references
WHERE external_source <> %s
GROUP BY external_source
ORDER BY external_source
"""
DELETE_SQL: LiteralString = """
DELETE FROM tier2_external_cross_references
WHERE external_source = %s
"""
INSERT_SQL: LiteralString = """
INSERT INTO tier2_external_cross_references (
    source_start, source_end, target_start, target_end, external_source, votes_or_weight
) VALUES (%s, %s, %s, %s, %s, %s)
"""
COUNT_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM tier2_external_cross_references
WHERE external_source = %s
"""
READ_SQL: LiteralString = """
SELECT source_start, source_end, target_start, target_end, votes_or_weight
FROM tier2_external_cross_references
WHERE external_source = %s
ORDER BY source_start, source_end, target_start, target_end
"""

# source_start, source_end, target_start, target_end, votes
Row = tuple[str, str, str, str, int | None]


def _int_of(row: dict[str, Any] | None) -> int:
    if row is None:
        raise SystemExit("Expected a count row")
    value = row["n"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SystemExit("Expected an integer count")
    return value


def known_verse_ids(conn: Any) -> set[str]:
    with conn.cursor() as cur:
        cur.execute(VERSE_SQL)
        found = cur.fetchall()
    ids: set[str] = set()
    for row in found:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise SystemExit("Verse id was not text")
        ids.add(row["id"])
    if len(ids) < 30000:
        raise SystemExit("Verse catalog is too small to resolve cross-references")
    return ids


def to_verse_id(ref: str, known: set[str]) -> tuple[str | None, str | None]:
    """Return ``(verse_id, unknown_book)``. ``unknown_book`` is set when the book token is new."""
    text = ref.strip()
    if text in known:
        return text, None
    parts = text.split(".")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        return None, None
    book = OPENBIBLE_BOOKS.get(parts[0])
    if book is None and parts[0] in VAULT_BOOKS:
        book = parts[0]
    if book is None:
        return None, parts[0]
    verse_id = f"{book}.{int(parts[1])}.{int(parts[2])}"
    if verse_id not in known:
        return None, None
    return verse_id, None


def parse_votes(field: str) -> int | None:
    text = field.strip()
    if text == "":
        return None
    sign = ""
    if text[0] in "+-":
        sign = text[0]
        text = text[1:]
    if not text.isdigit():
        raise ValueError(field)
    return int(f"{sign}{text}")


def endpoints(ref: str, known: set[str]) -> tuple[str | None, str | None, str | None]:
    """Return start id, end id, and an unknown book token when the name is new."""
    parts = ref.strip().split("-")
    if len(parts) > 2:
        return None, None, None
    start, start_book = to_verse_id(parts[0], known)
    if len(parts) == 1:
        return start, start, start_book
    end, end_book = to_verse_id(parts[1], known)
    unknown = start_book or end_book
    if unknown is not None or start is None or end is None:
        return None, None, unknown
    if start.rsplit(".", 2)[0] != end.rsplit(".", 2)[0]:
        return None, None, None
    return start, end, None


def parse_file(path: Path, known: set[str]) -> tuple[list[Row], Counter[str]]:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8")
    best: dict[tuple[str, str, str, str], int | None] = {}
    stats: Counter[str] = Counter()
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if line == "":
            continue
        fields = line.split("\t")
        if line_number == 1 and fields[0].strip().lower() in {"from", "from verse"}:
            continue
        if len(fields) < 2:
            stats["bad_columns"] += 1
            continue
        stats["data"] += 1
        try:
            votes = parse_votes(fields[2]) if len(fields) >= 3 else None
        except ValueError:
            stats["bad_votes"] += 1
            continue
        if votes is not None and votes < 0:
            stats["negative_votes"] += 1
            continue
        if "-" in fields[0] or "-" in fields[1]:
            stats["ranges"] += 1
        source_start, source_end, source_book = endpoints(fields[0], known)
        target_start, target_end, target_book = endpoints(fields[1], known)
        if source_book is not None:
            stats[f"book:{source_book}"] += 1
        if target_book is not None:
            stats[f"book:{target_book}"] += 1
        if source_start is None or source_end is None or target_start is None or target_end is None:
            stats["unresolved"] += 1
            continue
        key = (source_start, source_end, target_start, target_end)
        previous = best.get(key)
        if key not in best or (votes is not None and (previous is None or votes > previous)):
            best[key] = votes
        else:
            stats["duplicate"] += 1
    rows = [(*key, votes) for key, votes in best.items()]
    rows.sort()
    return rows, stats


def digest_rows(rows: list[Row]) -> str:
    hasher = hashlib.sha256()
    for source_start, source_end, target_start, target_end, votes in rows:
        vote_text = "" if votes is None else str(votes)
        hasher.update(f"{source_start}\t{source_end}\t{target_start}\t{target_end}\t{vote_text}\n".encode())
    return hasher.hexdigest()


def reject_reason(rows: list[Row], stats: Counter[str]) -> str | None:
    data = stats["data"]
    if not rows:
        return "resolved no verse pairs"
    lost = stats["unresolved"] + stats["bad_votes"] + stats["negative_votes"]
    if data >= LARGE_FILE_ROWS and lost / data > (1 - MIN_RESOLVED_RATIO):
        unknown = {key.removeprefix("book:"): count for key, count in stats.items() if key.startswith("book:")}
        return f"resolved {len(rows)} of {data} rows; unknown books {unknown}"
    return None


def locate_local(path: Path | None) -> Path | None:
    if path is not None:
        return path if path.is_file() else None
    for name in LOCAL_NAMES:
        candidate = RAW_DIR / name
        if candidate.is_file():
            return candidate
    return None


def fetch_openbible() -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = RAW_DIR / "cross-references.zip"
    completed = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "--max-time", "90", "-o", str(zip_path), OPENBIBLE_URL],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0 or not zip_path.is_file():
        raise SystemExit(halt_message(completed.stderr.strip()))
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [name for name in archive.namelist() if name.lower().endswith(".txt") and not name.endswith("/")]
            preferred = [name for name in names if "cross" in name.lower()]
            chosen = preferred[0] if len(preferred) == 1 else (names[0] if len(names) == 1 else "")
            if chosen == "":
                raise SystemExit(halt_message(f"zip contained {names}"))
            target = RAW_DIR / EXTRACTED_NAME
            with archive.open(chosen) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)
    except zipfile.BadZipFile as exc:
        raise SystemExit(halt_message(f"download was not a zip ({exc})")) from exc
    return target


def halt_message(detail: str) -> str:
    lines = [
        "HALT Step 3: no local TSK-1834 / OpenBible file, and the download was blocked.",
        f"Detail: {detail}" if detail else "Detail: download failed",
        "Place a TSV at apps/365DBR/RAW/TSK/cross-references.txt and re-run:",
        "  python3 db/scripts/load_tier2_tsk.py --path apps/365DBR/RAW/TSK/cross-references.txt",
        "Columns: From, To, Votes. Verse ids may be OpenBible abbreviations or vault ids.",
    ]
    return "\n".join(lines)


def resolve_source(path: Path | None, fetch: bool) -> Path:
    if len(OPENBIBLE_BOOKS) != 66:
        raise SystemExit("OpenBible book map is not 66 books")
    local = locate_local(path)
    if local is not None and not fetch:
        return local
    if path is not None and local is None:
        raise SystemExit(halt_message(f"path does not exist: {path}"))
    print(f"fetch {OPENBIBLE_URL}")
    return fetch_openbible()


def source_map(conn: Any) -> list[tuple[str, int]]:
    with conn.cursor() as cur:
        cur.execute(OTHER_SOURCES_SQL, (EXTERNAL_SOURCE,))
        found = cur.fetchall()
    rows: list[tuple[str, int]] = []
    for row in found:
        if not isinstance(row, dict) or not isinstance(row.get("external_source"), str):
            raise SystemExit("external_source was not text")
        count = row["n"]
        if isinstance(count, bool) or not isinstance(count, int):
            raise SystemExit("Expected an integer count")
        rows.append((row["external_source"], count))
    return rows


def db_rows(conn: Any) -> list[Row]:
    with conn.cursor() as cur:
        cur.execute(READ_SQL, (EXTERNAL_SOURCE,))
        found = cur.fetchall()
    rows: list[Row] = []
    for row in found:
        if not isinstance(row, dict):
            raise SystemExit("Postgres row was not a dict")
        votes = row["votes_or_weight"]
        if votes is not None and (isinstance(votes, bool) or not isinstance(votes, int)):
            raise SystemExit("votes_or_weight was not an integer")
        rows.append(
            (
                str(row["source_start"]),
                str(row["source_end"]),
                str(row["target_start"]),
                str(row["target_end"]),
                votes,
            )
        )
    return rows


def tier1_external_count(conn: Any) -> int:
    with conn.cursor() as cur:
        cur.execute(TIER1_EXTERNAL_SQL, ("%tsk%", "%tsk%", "%tsk%"))
        return _int_of(cur.fetchone())


def load_rows(conn: Any, rows: list[Row]) -> None:
    payload = [
        (source_start, source_end, target_start, target_end, EXTERNAL_SOURCE, votes)
        for source_start, source_end, target_start, target_end, votes in rows
    ]
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(TIER1_COUNT_SQL)
            tier1_before = _int_of(cur.fetchone())
            others_before = source_map(conn)
            cur.execute(DELETE_SQL, (EXTERNAL_SOURCE,))
            for offset in range(0, len(payload), BATCH):
                cur.executemany(INSERT_SQL, payload[offset : offset + BATCH])
            cur.execute(COUNT_SQL, (EXTERNAL_SOURCE,))
            stored = _int_of(cur.fetchone())
            cur.execute(TIER1_COUNT_SQL)
            tier1_after = _int_of(cur.fetchone())
            others_after = source_map(conn)
        if stored != len(rows):
            raise SystemExit("Tier 2 load count does not match the resolved file")
        if tier1_before != tier1_after or others_before != others_after:
            raise SystemExit("Tier 2 load touched Tier 1 or another external source")
        if tier1_external_count(conn) != 0:
            raise SystemExit("Tier 1 cross_references contains TSK provenance")


def print_report(path: Path, rows: list[Row], stats: Counter[str]) -> None:
    print(f"source {path}")
    print(f"data {stats['data']}")
    print(f"resolved {len(rows)}")
    print(f"unresolved {stats['unresolved']}")
    print(f"ranges {stats['ranges']}")
    print(f"duplicate {stats['duplicate']}")
    print(f"negative_votes {stats['negative_votes']}")
    print(f"bad_votes {stats['bad_votes']}")
    print(f"sha256 {digest_rows(rows)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load TSK-1834 / OpenBible rows into Tier 2 only.")
    parser.add_argument("--dry-run", action="store_true", help="Resolve and print. Do not write.")
    parser.add_argument("--verify", action="store_true", help="Require the vault rows to match the file. Read-only.")
    parser.add_argument("--fetch", action="store_true", help="Download the OpenBible list even when a local file exists.")
    parser.add_argument("--path", type=Path, help="Local TSV. Skips the download when the file exists.")
    args = parser.parse_args(argv)
    if args.dry_run and args.verify:
        print("Pass only one of --dry-run and --verify", file=sys.stderr)
        return 2
    try:
        path = resolve_source(args.path, args.fetch)
    except SystemExit as exc:
        if exc.code == 0:
            raise
        message = exc.args[0] if exc.args else "HALT Step 3"
        print(message, file=sys.stderr)
        return 2
    conn = get_connection()
    try:
        known = known_verse_ids(conn)
        conn.rollback()
        rows, stats = parse_file(path, known)
        print_report(path, rows, stats)
        reason = reject_reason(rows, stats)
        if reason is not None:
            print(reason, file=sys.stderr)
            return 1
        if args.dry_run:
            print("dry-run")
            return 0
        if args.verify:
            conn.rollback()
            stored = db_rows(conn)
            conn.rollback()
            same = stored == rows and tier1_external_count(conn) == 0
            conn.rollback()
            if not same:
                print("Tier 2 tsk-1834 rows do not match the file, or Tier 1 has TSK provenance", file=sys.stderr)
                return 1
            print("verify ok")
            return 0
        load_rows(conn, rows)
        print(f"loaded {EXTERNAL_SOURCE} {len(rows)}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
