#!/usr/bin/env python3
"""Load db/review/statement-veracity.tsv into tier2_statement_veracity.

Fails closed. Runs verify_veracity_tsv.py first and does not write unless that
gate exits 0. The replace is one transaction: delete the prior veracity rows,
insert every TSV row, then require the TSV count, the view breakdown, and the
GEN.18.13 w9 nested check. A failed check rolls the transaction back.

Does not delete or update tier1_speaker_attributions. It only reads that table.
It counts annotations before and after and aborts if that count changes.

Canonical keys were queried from tier1_speaker_attributions.
The original three remain, and later batches append only clean speech-opening keys.
A false "saith the LORD" token is included so refuted wins over divine-speech.
GEN.18.13 w9 is Sarah/nested and must stay out of divine-speech.

Usage, from the monorepo root:
  python3 db/scripts/load_veracity_tsv.py
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

VERIFY_SCRIPT = ROOT / "db" / "scripts" / "verify_veracity_tsv.py"
TIER1_SHA_PATH = ROOT / "db" / "review" / "speaker-names.sha256"
EXPECTED_TIER1_ROWS = 11506
EXPECTED_ANNOTATIONS = 224
# (speaker, basis, refutation_verse_id) for keys that exist in Tier 1.
CANONICAL: dict[tuple[str, int], tuple[str, str, str]] = {
    ("GEN.3.4", 1): ("serpent", "explicit", "GEN.2.17"),
    ("GEN.18.15", 3): ("Sarah", "named", "GEN.18.15"),
    ("ACT.5.8", 15): ("Sapphira", "named", "ACT.5.9"),
    ("JOB.4.1", 1): ("Eliphaz", "explicit", "JOB.42.7"),
    ("JOB.4.1", 4): ("Eliphaz the Temanite", "named", "JOB.42.7"),
    ("JOB.8.1", 1): ("Bildad", "explicit", "JOB.42.7"),
    ("JOB.8.1", 4): ("Bildad the Shuhite", "named", "JOB.42.7"),
    ("JOB.11.1", 1): ("Zophar", "explicit", "JOB.42.7"),
    ("JOB.11.1", 4): ("Zophar the Naamathite", "named", "JOB.42.7"),
    ("JOB.15.1", 1): ("Eliphaz", "explicit", "JOB.42.7"),
    ("JOB.15.1", 4): ("Eliphaz the Temanite", "named", "JOB.42.7"),
    ("JOB.18.1", 1): ("Bildad", "explicit", "JOB.42.7"),
    ("JOB.18.1", 4): ("Bildad the Shuhite", "named", "JOB.42.7"),
    ("JOB.20.1", 1): ("Zophar", "explicit", "JOB.42.7"),
    ("JOB.20.1", 4): ("Zophar the Naamathite", "named", "JOB.42.7"),
    ("JOB.22.1", 1): ("Eliphaz", "explicit", "JOB.42.7"),
    ("JOB.22.1", 4): ("Eliphaz the Temanite", "named", "JOB.42.7"),
    ("JOB.25.1", 1): ("Bildad", "explicit", "JOB.42.7"),
    ("1KI.22.6", 18): ("the prophets", "named", "1KI.22.23"),
    ("1KI.22.11", 8): ("Zedekiah the son of Chenaanah", "named", "1KI.22.23"),
    ("1KI.22.11", 10): ("YHWH", "explicit", "1KI.22.23"),
    ("1KI.22.12", 5): ("all the prophets", "named", "1KI.22.23"),
    ("1KI.22.24", 10): ("Zedekiah the son of Chenaanah", "named", "1KI.22.23"),
    ("JER.28.2", 2): ("YHWH", "explicit", "JER.28.15"),
    ("JER.28.2", 7): ("YHWH", "named", "JER.28.15"),
    ("JER.28.4", 18): ("YHWH", "explicit", "JER.28.15"),
    ("JER.28.11", 1): ("Hananiah", "explicit", "JER.28.15"),
    ("JER.28.11", 6): ("Hananiah", "named", "JER.28.15"),
    ("JER.28.11", 8): ("YHWH", "explicit", "JER.28.15"),
    ("MAT.4.6", 2): ("the devil", "named", "MAT.4.7"),
    ("MAT.4.9", 2): ("the devil", "named", "MAT.4.10"),
    ("LUK.4.3", 2): ("the devil", "explicit", "LUK.4.4"),
    ("LUK.4.6", 2): ("the devil", "explicit", "LUK.4.8"),
    ("LUK.4.9", 15): ("the devil", "named", "LUK.4.12"),
    # 2KI.5.22 w1 stores speaker peace (the word after said). 2KI.5.25 w6 is Elisha's question.
    # MRK.14.58 w5 is carried. MAT.26.72 and MAT.26.74 have no speech row.
    ("2KI.5.22", 5): ("Gehazi", "named", "2KI.5.26"),
    ("2KI.5.25", 11): ("Gehazi", "named", "2KI.5.26"),
    ("MAT.26.70", 6): ("Peter", "named", "MAT.26.75"),
    ("MRK.14.57", 7): ("some", "explicit", "MRK.14.59"),
}
NESTED_KEY = ("GEN.18.13", 9)
DIVINE_SPEAKERS = frozenset(
    {
        "YHWH",
        "God",
        "Jesus",
        "the Lord",
        "the Lord Jesus",
        "the Son of God",
    }
)
EXCLUDED_BASIS = frozenset({"nested", "carried", "not-quotation", "not-spoken"})
COUNT_ORDER = ("divine-speech", "explicitly-refuted", "unrated")
VeracityRow = tuple[str, int, str, str, str]

INSERT_SQL = """
INSERT INTO tier2_statement_veracity (
    verse_id, word_order, veracity_status, refutation_verse_id, evidence, tsv_sha256
) VALUES (%s, %s, %s, %s, %s, %s)
"""


def run_verify() -> None:
    proc = subprocess.run([sys.executable, str(VERIFY_SCRIPT)], cwd=ROOT, check=False)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode or 1)


def read_through_gate() -> tuple[str, list[VeracityRow]]:
    """Re-read through the verifier module after the process gate has passed."""
    spec = importlib.util.spec_from_file_location("verify_veracity_tsv", VERIFY_SCRIPT)
    if spec is None or spec.loader is None:
        raise SystemExit("verify_veracity_tsv.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reader = getattr(module, "read_locked_tsv", None)
    if not callable(reader):
        raise SystemExit("verify_veracity_tsv.read_locked_tsv is missing")
    loaded: object = reader()
    if not isinstance(loaded, tuple) or len(loaded) != 2:
        raise SystemExit("verify_veracity_tsv.read_locked_tsv returned an unexpected value")
    sha: object
    raw_rows: object
    sha, raw_rows = loaded
    if not isinstance(sha, str) or len(sha) != 64 or any(char not in "0123456789abcdef" for char in sha):
        raise SystemExit("Verifier returned a bad sha256")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise SystemExit("Verifier returned no rows")
    parsed: list[VeracityRow] = []
    for raw in raw_rows:
        if not isinstance(raw, tuple) or len(raw) != 5:
            raise SystemExit("Verifier returned a bad row")
        verse_id, word_order, status, refutation, evidence = raw
        if not isinstance(verse_id, str) or verse_id.strip() == "":
            raise SystemExit("Verifier returned a bad verse_id")
        if isinstance(word_order, bool) or not isinstance(word_order, int) or word_order < 1:
            raise SystemExit("Verifier returned a bad word_order")
        if not isinstance(status, str) or status != "explicitly-refuted":
            raise SystemExit("Verifier returned a bad veracity_status")
        if not isinstance(refutation, str) or refutation.strip() == "":
            raise SystemExit("Verifier returned an empty refutation_verse_id")
        if not isinstance(evidence, str) or evidence.strip() == "":
            raise SystemExit("Verifier returned empty evidence")
        parsed.append((verse_id, word_order, status, refutation, evidence))
    found = {(row[0], row[1]): row for row in parsed}
    if set(found) != set(CANONICAL):
        raise SystemExit("statement-veracity.tsv keys are not the canonical Tier 1 seed")
    for key, (_speaker, _basis, refutation) in CANONICAL.items():
        if found[key][3] != refutation:
            raise SystemExit(f"Unexpected refutation_verse_id for {key[0]} w{key[1]}")
    return sha, parsed


def locked_tier1_sha() -> str:
    raw = TIER1_SHA_PATH.read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise SystemExit("speaker-names.sha256 line endings are not LF-only")
    token = raw.decode("utf-8").strip().split()[0]
    if len(token) != 64 or any(char not in "0123456789abcdef" for char in token):
        raise SystemExit("speaker-names.sha256 is malformed")
    return token


def effective_veracity(speaker: str, basis: str, refuted: bool) -> str:
    """Same rule as v_tier2_statement_veracity. Refuted wins. Otherwise fail closed."""
    if refuted:
        return "explicitly-refuted"
    if basis not in EXCLUDED_BASIS and speaker in DIVINE_SPEAKERS:
        return "divine-speech"
    return "unrated"


def _text(row: dict[str, Any], key: str) -> str:
    value = row[key]
    if not isinstance(value, str):
        raise SystemExit(f"Expected text in column {key}")
    return value


def _integer(row: dict[str, Any], key: str) -> int:
    value = row[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SystemExit(f"Expected integer in column {key}")
    return value


def _count(cur: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
    cur.execute(sql, params)
    row = cur.fetchone()
    if not isinstance(row, dict):
        raise SystemExit("Postgres returned no count row")
    return _integer(row, "n")


def load_snapshot(sha: str, rows: list[VeracityRow]) -> str:
    tier1_sha = locked_tier1_sha()
    refuted = {(row[0], row[1]) for row in rows}
    conn = get_connection()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                tier1_before = _count(cur, "SELECT COUNT(*)::int AS n FROM tier1_speaker_attributions")
                annotations_before = _count(cur, "SELECT COUNT(*)::int AS n FROM annotations")
                cur.execute(
                    """
                    SELECT
                        COUNT(DISTINCT tsv_sha256)::int AS sha_n,
                        MIN(tsv_sha256) AS sha,
                        COUNT(*) FILTER (WHERE tsv_sha256 IS DISTINCT FROM %s)::int AS sha_bad
                    FROM tier1_speaker_attributions
                    """,
                    (tier1_sha,),
                )
                tier1_hash = cur.fetchone()
                if not isinstance(tier1_hash, dict):
                    raise SystemExit("Postgres returned no Tier 1 hash row")
                if tier1_before != EXPECTED_TIER1_ROWS or annotations_before != EXPECTED_ANNOTATIONS:
                    raise SystemExit(
                        f"Refusing to load veracity onto tier1={tier1_before} annotations={annotations_before}"
                    )
                if (
                    _integer(tier1_hash, "sha_n") != 1
                    or tier1_hash["sha"] != tier1_sha
                    or _integer(tier1_hash, "sha_bad") != 0
                ):
                    raise SystemExit("Tier 1 snapshot sha256 does not match speaker-names.sha256")

                for key, (speaker, basis, _refutation) in CANONICAL.items():
                    cur.execute(
                        """
                        SELECT speaker, basis
                        FROM tier1_speaker_attributions
                        WHERE verse_id = %s AND word_order = %s
                        """,
                        (key[0], key[1]),
                    )
                    got = cur.fetchone()
                    if not isinstance(got, dict):
                        raise SystemExit(f"Tier 1 key missing: {key[0]} w{key[1]}")
                    if _text(got, "speaker") != speaker or _text(got, "basis") != basis:
                        raise SystemExit(f"Tier 1 speaker or basis changed for {key[0]} w{key[1]}")

                cur.execute("DELETE FROM tier2_statement_veracity")
                cur.executemany(INSERT_SQL, [(*row, sha) for row in rows])

                cur.execute(
                    """
                    SELECT
                        COUNT(*)::int AS n,
                        COUNT(DISTINCT (verse_id, word_order))::int AS keys,
                        COUNT(DISTINCT tsv_sha256)::int AS sha_n,
                        MIN(tsv_sha256) AS sha,
                        COUNT(*) FILTER (WHERE tsv_sha256 IS DISTINCT FROM %s)::int AS sha_bad,
                        COUNT(*) FILTER (WHERE loaded_at IS NULL)::int AS null_loaded,
                        COUNT(DISTINCT loaded_at)::int AS loaded_n
                    FROM tier2_statement_veracity
                    """,
                    (sha,),
                )
                stored = cur.fetchone()
                if not isinstance(stored, dict):
                    raise SystemExit("Postgres returned no Tier 2 summary")
                if _integer(stored, "n") != len(rows) or _integer(stored, "keys") != len(rows):
                    raise SystemExit(f"Row count mismatch after load: rows={stored['n']} keys={stored['keys']}")
                if _integer(stored, "sha_n") != 1 or stored["sha"] != sha or _integer(stored, "sha_bad") != 0:
                    raise SystemExit("Stored tsv_sha256 does not match statement-veracity.sha256")
                if _integer(stored, "null_loaded") != 0 or _integer(stored, "loaded_n") != 1:
                    raise SystemExit("loaded_at was not set once for the snapshot")

                tier1_after = _count(cur, "SELECT COUNT(*)::int AS n FROM tier1_speaker_attributions")
                annotations_after = _count(cur, "SELECT COUNT(*)::int AS n FROM annotations")
                if tier1_after != tier1_before or annotations_after != annotations_before:
                    raise SystemExit(
                        f"Locked rows changed: tier1 {tier1_before}->{tier1_after} "
                        f"annotations {annotations_before}->{annotations_after}"
                    )

                cur.execute(
                    """
                    SELECT verse_id, word_order, speaker, basis
                    FROM tier1_speaker_attributions
                    """
                )
                tier1_rows = cur.fetchall()
                cur.execute(
                    """
                    SELECT verse_id, word_order, speaker, basis, effective_veracity
                    FROM v_tier2_statement_veracity
                    """
                )
                view_rows = cur.fetchall()

            if len(tier1_rows) != EXPECTED_TIER1_ROWS or len(view_rows) != EXPECTED_TIER1_ROWS:
                raise SystemExit(f"View row count {len(view_rows)} does not match Tier 1 {len(tier1_rows)}")

            view_by_key: dict[tuple[str, int], tuple[str, str, str]] = {}
            view_counts = {name: 0 for name in COUNT_ORDER}
            for view_row in view_rows:
                key = (_text(view_row, "verse_id"), _integer(view_row, "word_order"))
                if key in view_by_key:
                    raise SystemExit(f"Duplicate view key {key[0]} w{key[1]}")
                status = _text(view_row, "effective_veracity")
                if status not in view_counts:
                    raise SystemExit(f"Unexpected effective_veracity {status!r}")
                view_counts[status] += 1
                view_by_key[key] = (_text(view_row, "speaker"), _text(view_row, "basis"), status)

            rule_counts = {name: 0 for name in COUNT_ORDER}
            for tier1_row in tier1_rows:
                key = (_text(tier1_row, "verse_id"), _integer(tier1_row, "word_order"))
                speaker = _text(tier1_row, "speaker")
                basis = _text(tier1_row, "basis")
                expected = effective_veracity(speaker, basis, key in refuted)
                rule_counts[expected] += 1
                found = view_by_key.get(key)
                if found != (speaker, basis, expected):
                    raise SystemExit(f"View mismatch at {key[0]} w{key[1]}")

            if rule_counts != view_counts:
                raise SystemExit(f"View breakdown {view_counts} does not match the rule {rule_counts}")
            if view_counts["explicitly-refuted"] != len(rows):
                raise SystemExit("explicitly-refuted count does not match the TSV")
            if sum(view_counts.values()) != EXPECTED_TIER1_ROWS:
                raise SystemExit("Veracity breakdown does not cover the Tier 1 snapshot")

            nested = view_by_key.get(NESTED_KEY)
            if nested is None:
                raise SystemExit("GEN.18.13 w9 is missing from the view")
            nested_speaker, nested_basis, nested_status = nested
            if nested_basis != "nested" or nested_speaker != "Sarah" or nested_status == "divine-speech" or nested_status != "unrated":
                raise SystemExit(
                    "GEN.18.13 w9 check failed: "
                    f"speaker={nested_speaker} basis={nested_basis} effective_veracity={nested_status}"
                )
    finally:
        conn.close()

    counts = " ".join(f"{name}={view_counts[name]}" for name in COUNT_ORDER)
    return (
        f"OK | ROWS={len(rows)} | SHA256={sha} | {counts} | "
        "GEN.18.13 w9 basis=nested effective_veracity=unrated | "
        f"ANNOTATIONS_UNCHANGED={annotations_before} | TIER1_UNCHANGED={tier1_before}"
    )


def main() -> None:
    run_verify()
    sha, rows = read_through_gate()
    print(load_snapshot(sha, rows))


if __name__ == "__main__":
    main()
