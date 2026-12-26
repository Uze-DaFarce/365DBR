#!/usr/bin/env python3
"""Fail-closed gate for db/review/statement-veracity.tsv.

Checks LF-only UTF-8, the SHA-256 manifest, unique (verse_id, word_order),
veracity_status, and non-empty refutation_verse_id and evidence.

Usage, from the monorepo root:
  python3 db/scripts/verify_veracity_tsv.py
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TSV_PATH = ROOT / "db" / "review" / "statement-veracity.tsv"
SHA_PATH = ROOT / "db" / "review" / "statement-veracity.sha256"
HEADER = (
    "verse_id",
    "word_order",
    "veracity_status",
    "refutation_verse_id",
    "evidence",
)
VALID_STATUS = frozenset({"explicitly-refuted"})
MANIFEST_NAME = "db/review/statement-veracity.tsv"
VeracityRow = tuple[str, int, str, str, str]


def parse_word_order(value: str, where: str) -> int:
    if not value.isascii() or not value.isdecimal():
        raise SystemExit(f"Non-integer word_order at {where}")
    word_order = int(value)
    if word_order < 1 or str(word_order) != value:
        raise SystemExit(f"Non-canonical word_order at {where}")
    return word_order


def require_text(value: str, where: str) -> str:
    if value.strip() == "" or value != value.strip():
        raise SystemExit(f"Empty or padded field at {where}")
    if any(char in value for char in "\r\n\t"):
        raise SystemExit(f"Field contains a line break or tab at {where}")
    return value


def parse_locked(raw: bytes, manifest: bytes) -> tuple[str, list[VeracityRow]]:
    """Return the manifest sha256 and data rows. Raises SystemExit on any defect."""
    if b"\r" in raw:
        raise SystemExit(f"CR line ending found in {TSV_PATH.name}")
    if not raw.endswith(b"\n"):
        raise SystemExit(f"Missing trailing LF in {TSV_PATH.name}")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit(f"UTF-8 BOM is not allowed in {TSV_PATH.name}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{TSV_PATH.name} is not UTF-8") from exc

    if b"\r" in manifest or not manifest.endswith(b"\n"):
        raise SystemExit(f"CR or missing LF in {SHA_PATH.name}")
    try:
        manifest_text = manifest.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SystemExit(f"{SHA_PATH.name} is not UTF-8") from exc

    actual = hashlib.sha256(raw).hexdigest()
    parts = manifest_text.strip().split()
    if len(parts) != 2 or parts[1] != MANIFEST_NAME:
        raise SystemExit(f"Malformed manifest {SHA_PATH.name}")
    if parts[0] != actual:
        raise SystemExit(f"SHA-256 mismatch for {TSV_PATH.name}: {actual} != {parts[0]}")
    if manifest_text != f"{actual}  {MANIFEST_NAME}\n":
        raise SystemExit(f"Manifest {SHA_PATH.name} is not one LF line")

    lines = text.splitlines()
    if not lines or any(line == "" for line in lines):
        raise SystemExit(f"Blank line in {TSV_PATH.name}")
    if tuple(lines[0].split("\t")) != HEADER:
        raise SystemExit(f"Unexpected header in {TSV_PATH.name}")

    rows: list[VeracityRow] = []
    seen: set[tuple[str, int]] = set()
    reader = csv.DictReader(lines, delimiter="\t")
    for i, record in enumerate(reader, start=1):
        if len(record) != len(HEADER):
            raise SystemExit(f"Bad column count at data row {i}")
        values: list[str] = []
        for name in HEADER:
            value = record.get(name)
            if not isinstance(value, str):
                raise SystemExit(f"Missing {name} at data row {i}")
            values.append(value)
        verse_id = require_text(values[0], f"data row {i} verse_id")
        word_order = parse_word_order(values[1], f"data row {i}")
        status = require_text(values[2], f"data row {i} veracity_status")
        refutation = require_text(values[3], f"data row {i} refutation_verse_id")
        evidence = require_text(values[4], f"data row {i} evidence")
        if status not in VALID_STATUS:
            raise SystemExit(f"Invalid veracity_status {status!r} at data row {i}")
        key = (verse_id, word_order)
        if key in seen:
            raise SystemExit(f"Duplicate key {key[0]} w{key[1]}")
        seen.add(key)
        rows.append((verse_id, word_order, status, refutation, evidence))
    if not rows:
        raise SystemExit(f"{TSV_PATH.name} has no data rows")
    return actual, rows


def read_locked_tsv() -> tuple[str, list[VeracityRow]]:
    return parse_locked(TSV_PATH.read_bytes(), SHA_PATH.read_bytes())


def main() -> None:
    sha, rows = read_locked_tsv()
    print(f"OK | TSV_SHA={sha} | ROWS={len(rows)}")


if __name__ == "__main__":
    main()
