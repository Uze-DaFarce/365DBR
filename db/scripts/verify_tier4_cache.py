#!/usr/bin/env python3
"""Tamper gate for the frozen Tier 4 cache.

Every manifest entry must exist, be LF-only, mode 0o444, and match its
recorded SHA-256. The URL must classify as Tier 4. The Postgres row must
match the snapshot. A json file in the cache directory that the manifest
does not name is a failure.

Usage, from the monorepo root:
  python3 db/scripts/verify_tier4_cache.py
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.tier4 import classify_external_source  # noqa: E402
from query.tier4_cache import (  # noqa: E402
    CACHE_DIR,
    MANIFEST_PATH,
    READONLY_MODE,
    cache_relpath,
    file_sha256,
    load_cached_row,
    load_json,
    mode_bits,
    read_manifest,
    row_matches_snapshot,
    text_sha256,
)


def verify_cache(
    *,
    cache_dir: Path | None = None,
    manifest_path: Path | None = None,
    use_db: bool = True,
) -> int:
    """Return 0 when the frozen cache matches the manifest and Postgres."""
    cache_root = cache_dir or CACHE_DIR
    manifest = manifest_path or MANIFEST_PATH
    failures: list[str] = []
    if not manifest.is_file():
        print("manifest is missing", file=sys.stderr)
        return 1
    try:
        raw = manifest.read_bytes()
        if b"\r" in raw or not raw.endswith(b"\n"):
            failures.append("manifest is not LF-only")
        if mode_bits(manifest) != READONLY_MODE:
            failures.append(f"manifest mode is {mode_bits(manifest):04o}, expected 0444")
        doc = read_manifest(manifest)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    files = doc["files"]
    if not isinstance(files, list):
        print("manifest files is missing", file=sys.stderr)
        return 1
    slugs: list[str] = []
    for item in files:
        if not isinstance(item, dict) or not isinstance(item.get("slug"), str):
            failures.append("manifest entry is missing a slug")
            continue
        slug = str(item["slug"])
        slugs.append(slug)
        expected = item.get("sha256")
        path = cache_root / f"{slug}.json"
        if not path.is_file():
            failures.append(f"{slug}: frozen file is missing")
            continue
        data = path.read_bytes()
        bits = mode_bits(path)
        if bits != READONLY_MODE or bits & 0o222:
            failures.append(f"{slug}: mode is {bits:04o}, expected 0444")
        if b"\r" in data or not data.endswith(b"\n"):
            failures.append(f"{slug}: file is not LF-only")
        digest = file_sha256(data)
        if digest != expected:
            failures.append(f"{slug}: sha256 mismatch")
            continue
        try:
            snapshot = load_json(path)
        except ValueError as exc:
            failures.append(f"{slug}: {exc}")
            continue
        failures.extend(_check_snapshot(slug, snapshot, use_db=use_db))
    disk = {path.stem for path in cache_root.glob("*.json")}
    extra = sorted(disk - set(slugs))
    for slug in extra:
        failures.append(f"{slug}: stray json file is not in the manifest")
    if failures:
        for failure in failures:
            print(failure, file=sys.stderr)
        return 1
    print(f"verified {len(slugs)} frozen cache files")
    return 0


def _check_snapshot(slug: str, snapshot: dict[str, object], *, use_db: bool) -> list[str]:
    failures: list[str] = []
    if snapshot.get("slug") != slug:
        failures.append(f"{slug}: snapshot slug does not match the file name")
    url = snapshot.get("url")
    if not isinstance(url, str):
        failures.append(f"{slug}: url is missing")
        return failures
    try:
        classified = classify_external_source(url)
    except ValueError:
        failures.append(f"{slug}: url is not an http(s) URL")
        return failures
    if classified.tier != 4:
        failures.append(f"{slug}: url is beyond_vault_scope")
    body = snapshot.get("normalized_text")
    digest = snapshot.get("content_sha256")
    if not isinstance(body, str) or not isinstance(digest, str) or text_sha256(body) != digest:
        failures.append(f"{slug}: content_sha256 does not match normalized_text")
    if snapshot.get("local_relpath") != cache_relpath(slug):
        failures.append(f"{slug}: local_relpath does not match the frozen path")
    if snapshot.get("verification_status") != "verified":
        failures.append(f"{slug}: verification_status is not verified")
    if not use_db:
        return failures
    row = load_cached_row(slug)
    if row is None:
        failures.append(f"{slug}: postgres row is missing")
        return failures
    for field in row_matches_snapshot(row, snapshot):
        failures.append(f"{slug}: postgres {field} does not match the frozen file")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify the frozen Tier 4 cache lock")
    parser.add_argument("--cache-dir", type=Path, help="Override the frozen cache directory")
    parser.add_argument("--manifest", type=Path, help="Override the manifest path")
    parser.add_argument("--skip-db", action="store_true", help="Check files only")
    args = parser.parse_args(argv)
    return verify_cache(cache_dir=args.cache_dir, manifest_path=args.manifest, use_db=not args.skip_db)


if __name__ == "__main__":
    sys.exit(main())
