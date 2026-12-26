#!/usr/bin/env python3
"""Load the locked Tier 1 speaker snapshot into tier1_speaker_attributions.

Fails closed. Runs verify_speaker_tsv.py first and does not write unless that
gate exits 0. The replace is one transaction: delete the prior snapshot, insert
every TSV row, then require 11,506 rows, the TSV basis counts, and the manifest
sha256. A failed check rolls the transaction back.

Does not read or write the demo annotations table's meaning. It only counts
that table before and after the load and aborts if the count changes.

Usage, from the monorepo root:
  python3 db/scripts/load_speaker_tsv.py
"""

from __future__ import annotations

import collections
import csv
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

TSV_PATH = ROOT / "db" / "review" / "speaker-names.tsv"
SHA_PATH = ROOT / "db" / "review" / "speaker-names.sha256"
VERIFY_SCRIPT = ROOT / "db" / "scripts" / "verify_speaker_tsv.py"
EXPECTED_ROWS = 11506
BASIS_ORDER = (
    "explicit",
    "carried",
    "reply",
    "heading",
    "named",
    "nested",
    "not-quotation",
    "not-spoken",
)
VALID_BASIS = set(BASIS_ORDER)

INSERT_SQL = """
INSERT INTO tier1_speaker_attributions (
    verse_id, word_order, marker_class, speaker, basis, evidence, tsv_sha256
) VALUES (%s, %s, %s, %s, %s, %s, %s)
"""


def run_verify() -> None:
    proc = subprocess.run([sys.executable, str(VERIFY_SCRIPT)], cwd=ROOT)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode or 1)


def read_locked_snapshot() -> tuple[str, list[tuple], dict[str, int]]:
    """Return manifest sha256, insert tuples, and basis counts. Prints nothing from the file."""
    raw = TSV_PATH.read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise SystemExit(f"Rejected line endings in {TSV_PATH.name}")
    actual = hashlib.sha256(raw).hexdigest()
    expected = SHA_PATH.read_text(encoding="utf-8").strip().split()[0]
    if actual != expected:
        raise SystemExit("speaker-names.tsv sha256 does not match speaker-names.sha256")
    text = raw.decode("utf-8-sig")
    data_lines = [
        line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")
    ]
    got = len(data_lines) - 1
    if got != EXPECTED_ROWS:
        raise SystemExit(f"Expected {EXPECTED_ROWS} data rows, got {got}")

    counts: collections.Counter[str] = collections.Counter()
    rows: list[tuple] = []
    seen: set[tuple[str, str]] = set()
    for i, record in enumerate(csv.DictReader(data_lines, delimiter="\t"), start=1):
        if len(record) != 8 or None in record.values():
            raise SystemExit(f"Bad column count at data row {i}")
        key = (record["verse_id"], record["word_order"])
        if key in seen:
            raise SystemExit(f"Duplicate key at data row {i}")
        seen.add(key)
        basis = record["basis"]
        if basis not in VALID_BASIS:
            raise SystemExit(f"Invalid basis at data row {i}")
        try:
            word_order = int(record["word_order"])
        except (TypeError, ValueError) as exc:
            raise SystemExit(f"Non-integer word_order at data row {i}") from exc
        counts[basis] += 1
        rows.append(
            (
                record["verse_id"],
                word_order,
                record["marker_class"],
                record["speaker"],
                basis,
                record["evidence"],
                actual,
            )
        )
    if len(rows) != EXPECTED_ROWS:
        raise SystemExit(f"Expected {EXPECTED_ROWS} insert rows, got {len(rows)}")
    basis_counts = {basis: counts.get(basis, 0) for basis in BASIS_ORDER}
    if sum(basis_counts.values()) != EXPECTED_ROWS:
        raise SystemExit("Basis counts do not add up to 11506")
    return actual, rows, basis_counts


def _basis_counts(cur) -> dict[str, int]:
    cur.execute(
        """
        SELECT basis, COUNT(*)::int AS n
        FROM tier1_speaker_attributions
        GROUP BY basis
        """
    )
    found = {row["basis"]: row["n"] for row in cur.fetchall()}
    if any(basis not in VALID_BASIS for basis in found):
        raise SystemExit("Postgres returned a basis outside the locked set")
    return {basis: found.get(basis, 0) for basis in BASIS_ORDER}


def load_snapshot(sha: str, rows: list[tuple], basis_counts: dict[str, int]) -> None:
    conn = get_connection()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*)::int AS n FROM annotations")
                before = cur.fetchone()
                assert before is not None
                annotations_before = before["n"]

                cur.execute("DELETE FROM tier1_speaker_attributions")
                cur.executemany(INSERT_SQL, rows)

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
                    FROM tier1_speaker_attributions
                    """,
                    (sha,),
                )
                got = cur.fetchone()
                assert got is not None
                db_counts = _basis_counts(cur)
                cur.execute("SELECT COUNT(*)::int AS n FROM annotations")
                after = cur.fetchone()
                assert after is not None
                annotations_after = after["n"]

            if got["n"] != EXPECTED_ROWS or got["keys"] != EXPECTED_ROWS:
                raise SystemExit(
                    f"Row count mismatch after load: rows={got['n']} keys={got['keys']}"
                )
            if got["sha_n"] != 1 or got["sha"] != sha or got["sha_bad"] != 0:
                raise SystemExit("Stored tsv_sha256 does not match speaker-names.sha256")
            if got["null_loaded"] != 0 or got["loaded_n"] != 1:
                raise SystemExit("loaded_at was not set once for the snapshot")
            if db_counts != basis_counts:
                raise SystemExit(f"Basis count mismatch: db={db_counts} tsv={basis_counts}")
            if annotations_before != annotations_after:
                raise SystemExit(
                    f"annotations count changed: {annotations_before} -> {annotations_after}"
                )
    finally:
        conn.close()

    counts = " ".join(f"{basis}={basis_counts[basis]}" for basis in BASIS_ORDER)
    print(
        f"OK | ROWS={EXPECTED_ROWS} | SHA256={sha} | {counts} | "
        f"ANNOTATIONS_UNCHANGED={annotations_before}"
    )


def main() -> None:
    run_verify()
    sha, rows, basis_counts = read_locked_snapshot()
    load_snapshot(sha, rows, basis_counts)


if __name__ == "__main__":
    main()
