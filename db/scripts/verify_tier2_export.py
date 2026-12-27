#!/usr/bin/env python3
"""Fail-closed check of the static Tier 2 veracity export.

Confirms LF-only UTF-8, the SHA-256 sidecar, the locked row and veracity
counts, and GEN.18.13 w9 (nested Sarah, effective_veracity unrated).

Usage, from the monorepo root:
  python3 db/scripts/verify_tier2_export.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JSON_PATH = ROOT / "db" / "exports" / "tier2-veracity.json"
SHA_PATH = ROOT / "db" / "exports" / "tier2-veracity.sha256"
EXPORT_NAME = "db/exports/tier2-veracity.json"
TIER1_SHA_PATH = ROOT / "db" / "review" / "speaker-names.sha256"
TIER1_NAME = "db/review/speaker-names.tsv"
TIER2_SHA_PATH = ROOT / "db" / "review" / "statement-veracity.sha256"
TIER2_NAME = "db/review/statement-veracity.tsv"
EXPECTED_ROWS = 11506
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
NESTED_KEY = ("GEN.18.13", 9)
TOP_KEYS = frozenset({"metadata", "rows"})
META_KEYS = frozenset(
    {
        "row_count",
        "basis_counts",
        "veracity_counts",
        "tier1_tsv_sha256",
        "tier2_tsv_sha256",
    }
)
ROW_KEYS = frozenset(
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


def read_lf_file(path: Path) -> bytes:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit(f"UTF-8 BOM is not allowed in {path.name}")
    if b"\r" in raw or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise SystemExit(f"{path.name} is not one LF-terminated line")
    return raw


def read_sha256_manifest(path: Path, filename: str) -> str:
    raw = read_lf_file(path)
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
        raise SystemExit("Export JSON is not canonical") from exc
    try:
        raw = (text + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise SystemExit("Export JSON is not UTF-8") from exc
    return raw


def require_object(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise SystemExit(f"Expected object at {where}")
    return value


def require_int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SystemExit(f"Expected integer at {where}")
    return value


def count_map(value: object, where: str, allowed: tuple[str, ...]) -> dict[str, int]:
    raw = require_object(value, where)
    if set(raw) != set(allowed):
        raise SystemExit(f"Unexpected keys at {where}")
    counts: dict[str, int] = {}
    for name in allowed:
        number = require_int(raw[name], f"{where}.{name}")
        if number < 0:
            raise SystemExit(f"Negative count at {where}.{name}")
        counts[name] = number
    return counts


def check_row(row: object, index: int, basis_counts: dict[str, int], veracity_counts: dict[str, int]) -> bool:
    item = require_object(row, f"rows[{index}]")
    if set(item) != ROW_KEYS:
        raise SystemExit(f"Unexpected keys at rows[{index}]")
    verse_id = item["verse_id"]
    speaker = item["speaker"]
    basis = item["basis"]
    marker_class = item["marker_class"]
    effective = item["effective_veracity"]
    word_order = require_int(item["word_order"], f"rows[{index}].word_order")
    if (
        not isinstance(verse_id, str)
        or verse_id == ""
        or not isinstance(speaker, str)
        or not isinstance(marker_class, str)
        or marker_class == ""
        or not isinstance(basis, str)
        or basis not in basis_counts
        or not isinstance(effective, str)
        or effective not in veracity_counts
        or word_order < 1
    ):
        raise SystemExit(f"Bad classification at rows[{index}]")
    status = item["veracity_status"]
    refutation = item["refutation_verse_id"]
    evidence = item["veracity_evidence"]
    if effective == "explicitly-refuted":
        if not isinstance(status, str) or status != "explicitly-refuted":
            raise SystemExit(f"Bad veracity_status at rows[{index}]")
        if not isinstance(refutation, str) or refutation.strip() == "":
            raise SystemExit(f"Bad refutation_verse_id at rows[{index}]")
        if not isinstance(evidence, str) or evidence.strip() == "":
            raise SystemExit(f"Bad veracity_evidence at rows[{index}]")
    elif status is not None or refutation is not None or evidence is not None:
        raise SystemExit(f"Tier 2 fields set on {effective} at rows[{index}]")
    basis_counts[basis] += 1
    veracity_counts[effective] += 1
    if verse_id == NESTED_KEY[0] and word_order == NESTED_KEY[1]:
        if speaker != "Sarah" or basis != "nested" or effective != "unrated":
            raise SystemExit("GEN.18.13 w9 check failed")
        return True
    return False


def main() -> None:
    payload = read_lf_file(JSON_PATH)
    digest = hashlib.sha256(payload).hexdigest()
    manifest_digest = read_sha256_manifest(SHA_PATH, EXPORT_NAME)
    if manifest_digest != digest:
        raise SystemExit(f"SHA-256 mismatch for {EXPORT_NAME}: {digest} != {manifest_digest}")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{JSON_PATH.name} is not UTF-8") from exc
    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{JSON_PATH.name} is not JSON") from exc
    if canonical_json(parsed) != payload:
        raise SystemExit(f"{JSON_PATH.name} is not canonical LF JSON")

    document = require_object(parsed, "export")
    if set(document) != TOP_KEYS:
        raise SystemExit("Unexpected top-level keys")
    metadata = require_object(document["metadata"], "metadata")
    if set(metadata) != META_KEYS:
        raise SystemExit("Unexpected metadata keys")
    if require_int(metadata["row_count"], "metadata.row_count") != EXPECTED_ROWS:
        raise SystemExit(f"metadata.row_count is not {EXPECTED_ROWS}")
    metadata_basis = count_map(metadata["basis_counts"], "metadata.basis_counts", BASIS_ORDER)
    metadata_veracity = count_map(metadata["veracity_counts"], "metadata.veracity_counts", VERACITY_ORDER)
    if metadata_veracity != EXPECTED_VERACITY:
        raise SystemExit(f"metadata.veracity_counts is not {EXPECTED_VERACITY}")
    tier1_sha = metadata["tier1_tsv_sha256"]
    tier2_sha = metadata["tier2_tsv_sha256"]
    if tier1_sha != read_sha256_manifest(TIER1_SHA_PATH, TIER1_NAME):
        raise SystemExit("metadata.tier1_tsv_sha256 does not match speaker-names.sha256")
    if tier2_sha != read_sha256_manifest(TIER2_SHA_PATH, TIER2_NAME):
        raise SystemExit("metadata.tier2_tsv_sha256 does not match statement-veracity.sha256")

    rows = document["rows"]
    if not isinstance(rows, list) or len(rows) != EXPECTED_ROWS:
        raise SystemExit(f"Expected {EXPECTED_ROWS} rows")
    basis_counts = {name: 0 for name in BASIS_ORDER}
    veracity_counts = {name: 0 for name in VERACITY_ORDER}
    nested_ok = False
    seen: set[tuple[str, int]] = set()
    for index, row in enumerate(rows):
        if check_row(row, index, basis_counts, veracity_counts):
            if nested_ok:
                raise SystemExit("Duplicate GEN.18.13 w9")
            nested_ok = True
        item = require_object(row, f"rows[{index}]")
        verse_id = item["verse_id"]
        word_order = item["word_order"]
        if isinstance(verse_id, str) and isinstance(word_order, int) and not isinstance(word_order, bool):
            key = (verse_id, word_order)
            if key in seen:
                raise SystemExit(f"Duplicate key {verse_id} w{word_order}")
            seen.add(key)
    if not nested_ok:
        raise SystemExit("GEN.18.13 w9 is missing")
    if len(seen) != EXPECTED_ROWS:
        raise SystemExit("Row keys are not unique")
    if basis_counts != metadata_basis or sum(basis_counts.values()) != EXPECTED_ROWS:
        raise SystemExit("basis_counts does not match rows")
    if veracity_counts != metadata_veracity:
        raise SystemExit("veracity_counts does not match rows")

    counts = " ".join(f"{name}={veracity_counts[name]}" for name in VERACITY_ORDER)
    print(
        f"OK | SHA256={digest} | BYTES={len(payload)} | ROWS={len(rows)} | {counts} | "
        "GEN.18.13 w9 basis=nested speaker=Sarah effective_veracity=unrated"
    )


if __name__ == "__main__":
    main()
