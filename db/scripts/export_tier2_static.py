#!/usr/bin/env python3
"""Fail-closed static export of v_tier2_statement_veracity.

Runs the Tier 1 and Tier 2 TSV gates first. Aborts without writing if either
gate fails, the vault snapshot does not match those manifests, or the view
breaks the locked counts. The JSON payload has no timestamps. Two successful
runs write identical bytes.

books.order_canonical is the canonical book order. verse_id text order is not.

Usage, from the monorepo root:
  python3 db/scripts/export_tier2_static.py
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
JSON_PATH = ROOT / "db" / "exports" / "tier2-veracity.json"
SHA_PATH = ROOT / "db" / "exports" / "tier2-veracity.sha256"
EXPORT_NAME = "db/exports/tier2-veracity.json"
SPEAKER_VERIFY = ROOT / "db" / "scripts" / "verify_speaker_tsv.py"
VERACITY_VERIFY = ROOT / "db" / "scripts" / "verify_veracity_tsv.py"
TIER1_SHA_PATH = ROOT / "db" / "review" / "speaker-names.sha256"
TIER1_NAME = "db/review/speaker-names.tsv"
TIER2_SHA_PATH = ROOT / "db" / "review" / "statement-veracity.sha256"
TIER2_NAME = "db/review/statement-veracity.tsv"
EXPECTED_ROWS = 11506
EXPECTED_ANNOTATIONS = 224
EXPECTED_VERACITY = {
    "divine-speech": 2930,
    "explicitly-refuted": 38,
    "unrated": 8538,
}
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
VERACITY_ORDER = ("divine-speech", "explicitly-refuted", "unrated")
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
NESTED_KEY = ("GEN.18.13", 9)
ROW_KEYS = (
    "verse_id",
    "word_order",
    "marker_class",
    "speaker",
    "basis",
    "veracity_status",
    "refutation_verse_id",
    "veracity_evidence",
    "effective_veracity",
)

# books.order_canonical, then chapter, verse, and word. verse_id is the tie-break.
FETCH_SQL = """
SELECT
    v.verse_id,
    v.word_order,
    v.marker_class,
    v.speaker,
    v.basis,
    v.veracity_status,
    v.refutation_verse_id,
    v.veracity_evidence,
    v.effective_veracity,
    b.order_canonical,
    vs.chapter,
    vs.verse
FROM v_tier2_statement_veracity AS v
JOIN verses AS vs ON vs.id = v.verse_id
JOIN books AS b ON b.code = vs.book_code
ORDER BY b.order_canonical, vs.chapter, vs.verse, v.word_order, v.verse_id
"""


def run_gate(script: Path) -> None:
    completed = subprocess.run([sys.executable, str(script)], cwd=ROOT, check=False)
    if completed.returncode != 0:
        raise SystemExit(f"{script.name} failed with status {completed.returncode}")


def read_sha256_manifest(path: Path, filename: str) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit(f"UTF-8 BOM is not allowed in {path.name}")
    if b"\r" in raw or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise SystemExit(f"{path.name} is not one LF-terminated line")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{path.name} is not UTF-8") from exc
    digest, separator, name = text[:-1].partition("  ")
    if separator != "  " or name != filename:
        raise SystemExit(f"Malformed manifest {path.name}")
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise SystemExit(f"Malformed digest in {path.name}")
    return digest


def canonical_json(document: object) -> bytes:
    try:
        text = json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise SystemExit("Export payload is not JSON-serializable") from exc
    try:
        raw = (text + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise SystemExit("Export payload is not UTF-8") from exc
    if b"\r" in raw or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise SystemExit("Export payload is not LF-only")
    return raw


def require_int(value: object, where: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise SystemExit(f"Expected integer >= {minimum} at {where}")
    return value


def require_text(value: object, where: str) -> str:
    if not isinstance(value, str) or any(char in value for char in "\r\n\x00"):
        raise SystemExit(f"Expected text at {where}")
    return value


def optional_text(value: object, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value == "" or value != value.strip():
        raise SystemExit(f"Expected non-empty text at {where}")
    if any(char in value for char in "\r\n\x00"):
        raise SystemExit(f"Control character at {where}")
    return value


def rule_veracity(speaker: str, basis: str, refuted: bool) -> str:
    """Same rule as v_tier2_statement_veracity. Refuted wins. Otherwise fail closed."""
    if refuted:
        return "explicitly-refuted"
    if basis not in EXCLUDED_BASIS and speaker in DIVINE_SPEAKERS:
        return "divine-speech"
    return "unrated"


def scalar_int(cur: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
    cur.execute(sql, params)
    row: object = cur.fetchone()
    if not isinstance(row, dict):
        raise SystemExit("Postgres returned no count row")
    return require_int(row.get("n"), "count", minimum=0)


def assert_table_sha(cur: Any, table: str, expected_sha: str, expected_rows: int) -> None:
    cur.execute(
        f"""
        SELECT
            COUNT(*)::int AS n,
            COUNT(DISTINCT tsv_sha256)::int AS sha_n,
            MIN(tsv_sha256) AS sha,
            COUNT(*) FILTER (WHERE tsv_sha256 IS DISTINCT FROM %s)::int AS sha_bad
        FROM {table}
        """,
        (expected_sha,),
    )
    row: object = cur.fetchone()
    if not isinstance(row, dict):
        raise SystemExit(f"Postgres returned no {table} hash row")
    if require_int(row.get("n"), f"{table} n", minimum=0) != expected_rows:
        raise SystemExit(f"{table} row count is not {expected_rows}")
    sha = row.get("sha")
    if (
        require_int(row.get("sha_n"), f"{table} sha_n", minimum=0) != 1
        or sha != expected_sha
        or require_int(row.get("sha_bad"), f"{table} sha_bad", minimum=0) != 0
    ):
        raise SystemExit(f"{table} tsv_sha256 does not match its locked manifest")


def open_read_only() -> Any:
    db_path = str(ROOT / "db")
    if db_path not in sys.path:
        sys.path.insert(0, db_path)
    from query.connection import get_connection

    connection = get_connection()
    connection.read_only = True
    if connection.read_only is not True:
        connection.close()
        raise SystemExit("Export connection is not read-only")
    return connection


def export_rows(cur: Any) -> list[dict[str, object]]:
    missing = scalar_int(
        cur,
        """
        SELECT COUNT(*)::int AS n
        FROM v_tier2_statement_veracity AS v
        LEFT JOIN verses AS vs ON vs.id = v.verse_id
        WHERE vs.id IS NULL
        """,
    )
    if missing != 0:
        raise SystemExit(f"{missing} veracity rows do not join verses")
    if scalar_int(cur, "SELECT COUNT(*)::int AS n FROM v_tier2_statement_veracity") != EXPECTED_ROWS:
        raise SystemExit(f"View row count is not {EXPECTED_ROWS}")

    cur.execute(FETCH_SQL)
    fetched: object = cur.fetchall()
    if not isinstance(fetched, list):
        raise SystemExit("Postgres returned no veracity rows")

    rows: list[dict[str, object]] = []
    seen: set[tuple[str, int]] = set()
    previous: tuple[int, int, int, int, str] | None = None
    for index, item in enumerate(fetched, start=1):
        if not isinstance(item, dict):
            raise SystemExit(f"Bad row at position {index}")
        where = f"row {index}"
        verse_id = require_text(item.get("verse_id"), f"{where} verse_id")
        word_order = require_int(item.get("word_order"), f"{where} word_order", minimum=1)
        marker_class = require_text(item.get("marker_class"), f"{where} marker_class")
        speaker = require_text(item.get("speaker"), f"{where} speaker")
        basis = require_text(item.get("basis"), f"{where} basis")
        veracity_status = optional_text(item.get("veracity_status"), f"{where} veracity_status")
        refutation_verse_id = optional_text(item.get("refutation_verse_id"), f"{where} refutation_verse_id")
        veracity_evidence = optional_text(item.get("veracity_evidence"), f"{where} veracity_evidence")
        effective = require_text(item.get("effective_veracity"), f"{where} effective_veracity")
        order_canonical = require_int(item.get("order_canonical"), f"{where} order_canonical", minimum=1)
        chapter = require_int(item.get("chapter"), f"{where} chapter", minimum=1)
        verse = require_int(item.get("verse"), f"{where} verse", minimum=0)
        if verse_id == "" or marker_class == "" or basis not in BASIS_ORDER or effective not in VERACITY_ORDER:
            raise SystemExit(f"Unexpected classification at {verse_id or where} w{word_order}")

        refuted = veracity_status is not None
        if refuted:
            if (
                veracity_status != "explicitly-refuted"
                or refutation_verse_id is None
                or veracity_evidence is None
                or effective != "explicitly-refuted"
            ):
                raise SystemExit(f"Refuted row is incomplete at {verse_id} w{word_order}")
        elif refutation_verse_id is not None or veracity_evidence is not None or effective == "explicitly-refuted":
            raise SystemExit(f"Unrefuted row carries Tier 2 fields at {verse_id} w{word_order}")

        if effective != rule_veracity(speaker, basis, refuted):
            raise SystemExit(f"View rule mismatch at {verse_id} w{word_order}")

        key = (verse_id, word_order)
        order_key = (order_canonical, chapter, verse, word_order, verse_id)
        if key in seen or (previous is not None and order_key <= previous):
            raise SystemExit(f"Sort or key collision at {verse_id} w{word_order}")
        seen.add(key)
        previous = order_key
        rows.append(
            {
                "verse_id": verse_id,
                "word_order": word_order,
                "marker_class": marker_class,
                "speaker": speaker,
                "basis": basis,
                "veracity_status": veracity_status,
                "refutation_verse_id": refutation_verse_id,
                "veracity_evidence": veracity_evidence,
                "effective_veracity": effective,
            }
        )
    if len(rows) != EXPECTED_ROWS:
        raise SystemExit(f"Exported {len(rows)} rows, expected {EXPECTED_ROWS}")
    return rows


def locked_counts(rows: list[dict[str, object]]) -> tuple[dict[str, int], dict[str, int]]:
    basis_counts = {name: 0 for name in BASIS_ORDER}
    veracity_counts = {name: 0 for name in VERACITY_ORDER}
    nested_ok = False
    for row in rows:
        basis = row["basis"]
        effective = row["effective_veracity"]
        if not isinstance(basis, str) or basis not in basis_counts:
            raise SystemExit("Unexpected basis in export rows")
        if not isinstance(effective, str) or effective not in veracity_counts:
            raise SystemExit("Unexpected effective_veracity in export rows")
        basis_counts[basis] += 1
        veracity_counts[effective] += 1
        if row["verse_id"] == NESTED_KEY[0] and row["word_order"] == NESTED_KEY[1]:
            if (
                row["speaker"] != "Sarah"
                or row["basis"] != "nested"
                or row["effective_veracity"] != "unrated"
                or row["veracity_status"] is not None
                or row["refutation_verse_id"] is not None
                or row["veracity_evidence"] is not None
            ):
                raise SystemExit("GEN.18.13 w9 check failed")
            nested_ok = True
    if not nested_ok:
        raise SystemExit("GEN.18.13 w9 is missing")
    if veracity_counts != EXPECTED_VERACITY or sum(basis_counts.values()) != EXPECTED_ROWS:
        raise SystemExit(f"Veracity breakdown {veracity_counts} does not match the locked counts")
    return basis_counts, veracity_counts


def publish(payload: bytes, manifest: bytes) -> None:
    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    json_tmp = JSON_PATH.with_name(JSON_PATH.name + ".tmp")
    sha_tmp = SHA_PATH.with_name(SHA_PATH.name + ".tmp")
    json_tmp.write_bytes(payload)
    sha_tmp.write_bytes(manifest)
    json_tmp.replace(JSON_PATH)
    sha_tmp.replace(SHA_PATH)
    if JSON_PATH.read_bytes() != payload or SHA_PATH.read_bytes() != manifest:
        raise SystemExit("Export read-back mismatch")


def main() -> None:
    run_gate(SPEAKER_VERIFY)
    run_gate(VERACITY_VERIFY)
    tier1_sha = read_sha256_manifest(TIER1_SHA_PATH, TIER1_NAME)
    tier2_sha = read_sha256_manifest(TIER2_SHA_PATH, TIER2_NAME)

    connection = open_read_only()
    try:
        with connection.cursor() as cur:
            if scalar_int(cur, "SELECT COUNT(*)::int AS n FROM annotations") != EXPECTED_ANNOTATIONS:
                raise SystemExit(f"Refusing to export while annotations is not {EXPECTED_ANNOTATIONS}")
            assert_table_sha(cur, "tier1_speaker_attributions", tier1_sha, EXPECTED_ROWS)
            assert_table_sha(cur, "tier2_statement_veracity", tier2_sha, EXPECTED_VERACITY["explicitly-refuted"])
            rows = export_rows(cur)
            if scalar_int(cur, "SELECT COUNT(*)::int AS n FROM annotations") != EXPECTED_ANNOTATIONS:
                raise SystemExit("Annotation count changed during export")
    finally:
        connection.close()

    basis_counts, veracity_counts = locked_counts(rows)
    for row in rows:
        if tuple(row) != ROW_KEYS:
            raise SystemExit("Export row key order drifted")
    document: dict[str, object] = {
        "metadata": {
            "row_count": len(rows),
            "basis_counts": basis_counts,
            "veracity_counts": veracity_counts,
            "tier1_tsv_sha256": tier1_sha,
            "tier2_tsv_sha256": tier2_sha,
        },
        "rows": rows,
    }
    payload = canonical_json(document)
    digest = hashlib.sha256(payload).hexdigest()
    manifest = f"{digest}  {EXPORT_NAME}\n".encode("ascii")
    publish(payload, manifest)
    counts = " ".join(f"{name}={veracity_counts[name]}" for name in VERACITY_ORDER)
    print(
        f"OK | SHA256={digest} | BYTES={len(payload)} | ROWS={len(rows)} | {counts} | "
        "GEN.18.13 w9 effective_veracity=unrated | "
        f"ANNOTATIONS_UNCHANGED={EXPECTED_ANNOTATIONS}"
    )


if __name__ == "__main__":
    main()
