#!/usr/bin/env python3
"""Fail-closed mechanical and manifest gate for db/review/speaker-names.tsv and carried-freeze-list.tsv."""
import collections, csv, hashlib

TSV = "db/review/speaker-names.tsv"
SHA = "db/review/speaker-names.sha256"
FREEZE = "db/review/carried-freeze-list.tsv"
FREEZE_SHA = "db/review/carried-freeze-list.sha256"
VALID_BASIS = {"explicit", "carried", "reply", "heading", "named", "nested", "not-quotation", "not-spoken"}
EMPTY_SPEAKER_BASIS = {"not-quotation", "not-spoken"}

def check_sha(path, sha_path):
    raw = open(path, "rb").read()
    assert b"\r" not in raw, f"CR line ending found in {path}"
    assert raw.endswith(b"\n"), f"Missing trailing LF in {path}"
    actual = hashlib.sha256(raw).hexdigest()
    expected = open(sha_path, "r", encoding="utf-8").read().strip().split()[0]
    assert actual == expected, f"SHA-256 mismatch for {path}: {actual} != {expected}"
    return raw, actual

def main():
    raw, actual_sha = check_sha(TSV, SHA)
    text = raw.decode("utf-8-sig")
    data_lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    assert len(data_lines) - 1 == 11506, f"Expected 11506 rows, got {len(data_lines) - 1}"

    seen = set()
    carried_keys = set()
    counts = collections.Counter()
    for i, r in enumerate(csv.DictReader(data_lines, delimiter="\t"), start=1):
        assert len(r) == 8 and None not in r, f"Bad column count at row {i}"
        key = (r["verse_id"], r["word_order"])
        assert key not in seen, f"Duplicate key {key}"
        seen.add(key)
        b = r["basis"]
        assert b in VALID_BASIS, f"Invalid basis {b!r} at {key}"
        counts[b] += 1
        if b == "carried":
            carried_keys.add(key)
        if b in EMPTY_SPEAKER_BASIS:
            assert r["speaker"] == "", f"Non-empty speaker on {b} at {key}"
        elif b in {"named", "nested"}:
            assert r["speaker"].strip() != "", f"Empty speaker on {b} at {key}"
            assert r["evidence"].strip() != "", f"Empty evidence on {b} at {key}"

    f_raw, f_sha = check_sha(FREEZE, FREEZE_SHA)
    f_lines = [l for l in f_raw.decode("utf-8").splitlines() if l.strip() and not l.lstrip().startswith("#")]
    freeze_keys = {(r["verse_id"], r["word_order"]) for r in csv.DictReader(f_lines, delimiter="\t")}
    assert freeze_keys == carried_keys, f"Freeze list drift: {len(freeze_keys)} vs {len(carried_keys)} carried"

    print(f"OK | TSV_SHA={actual_sha[:16]}... | FREEZE_SHA={f_sha[:16]}... | ROWS={len(seen)} | CARRIED_FROZEN={len(freeze_keys)}")

if __name__ == "__main__":
    main()
