#!/usr/bin/env python3
"""Fail-closed mechanical and manifest gate for db/review/speaker-names.tsv."""
import collections, csv, hashlib, sys

TSV = "db/review/speaker-names.tsv"
SHA = "db/review/speaker-names.sha256"
VALID_BASIS = {"explicit", "carried", "reply", "heading", "named", "nested", "not-quotation", "not-spoken"}
EMPTY_SPEAKER_BASIS = {"not-quotation", "not-spoken"}

def main():
    raw = open(TSV, "rb").read()
    assert b"\r" not in raw, "CR line ending found"
    assert raw.endswith(b"\n"), "Missing trailing LF"

    actual_sha = hashlib.sha256(raw).hexdigest()
    expected_sha = open(SHA, "r", encoding="utf-8").read().strip().split()[0]
    assert actual_sha == expected_sha, f"SHA-256 mismatch: {actual_sha} != {expected_sha}"

    text = raw.decode("utf-8-sig")
    data_lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert len(data_lines) - 1 == 11506, f"Expected 11506 rows, got {len(data_lines) - 1}"

    seen = set()
    counts = collections.Counter()
    for i, r in enumerate(csv.DictReader(data_lines, delimiter="\t"), start=1):
        assert len(r) == 8 and None not in r, f"Bad column count at row {i}"
        key = (r["verse_id"], r["word_order"])
        assert key not in seen, f"Duplicate key {key}"
        seen.add(key)
        b = r["basis"]
        assert b in VALID_BASIS, f"Invalid basis {b!r} at {key}"
        counts[b] += 1
        if b in EMPTY_SPEAKER_BASIS:
            assert r["speaker"] == "", f"Non-empty speaker on {b} at {key}"
        elif b in {"named", "nested"}:
            assert r["speaker"].strip() != "", f"Empty speaker on {b} at {key}"
            assert r["evidence"].strip() != "", f"Empty evidence on {b} at {key}"

    print(f"OK | SHA256={actual_sha[:16]}... | ROWS={len(seen)} | COUNTS={dict(counts)}")

if __name__ == "__main__":
    main()
