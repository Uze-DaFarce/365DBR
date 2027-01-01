#!/usr/bin/env python3
"""Verify staged Tier 4 snapshots and lock them read-only.

Promoted files land in db/data/tier4_cache/<slug>.json with mode 0o444.
The manifest is slug-sorted and records each file's SHA-256. An existing
frozen file is left untouched unless its staged bytes match, or
--reverify-slug names that slug. Postgres receives an idempotent upsert.

Usage, from the monorepo root:
  python3 db/scripts/freeze_tier4_cache.py --approve-all-staged
  python3 db/scripts/freeze_tier4_cache.py --approve creation-com-en-articles-age-of-the-earth
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.tier4_cache import (  # noqa: E402
    CACHE_DIR,
    MANIFEST_PATH,
    READONLY_MODE,
    STAGED_DIR,
    dump_json,
    file_entry,
    file_sha256,
    frozen_document,
    load_json,
    manifest_document,
    mode_bits,
    read_manifest,
    staged_fingerprint,
    upsert_cached_sources,
    utc_now_text,
    validate_staged_document,
    write_readonly,
)


def freeze_staged(
    slugs: list[str],
    *,
    reverify: set[str],
    staged_dir: Path | None = None,
    cache_dir: Path | None = None,
    manifest_path: Path | None = None,
    use_db: bool = True,
) -> int:
    """Freeze the named staged slugs. Return 0 when the lock is unchanged or written."""
    if not slugs:
        print("name --approve <slug> or pass --approve-all-staged", file=sys.stderr)
        return 2
    staged_root = staged_dir or STAGED_DIR
    cache_root = cache_dir or CACHE_DIR
    manifest = manifest_path or MANIFEST_PATH
    docs: list[dict[str, object]] = []
    seen_slugs: set[str] = set()
    seen_urls: set[str] = set()
    for slug in slugs:
        path = staged_root / f"{slug}.json"
        if not path.is_file():
            print(f"staged file is missing: {slug}", file=sys.stderr)
            return 1
        try:
            doc = load_json(path)
        except ValueError as exc:
            print(f"{slug}: {exc}", file=sys.stderr)
            return 1
        if doc.get("slug") != slug:
            print(f"{slug}: staged slug does not match the file name", file=sys.stderr)
            return 1
        errors = validate_staged_document(doc)
        if errors:
            for error in errors:
                print(f"{slug}: {error}", file=sys.stderr)
            return 1
        url = str(doc["url"])
        if slug in seen_slugs or url in seen_urls:
            print(f"{slug}: duplicate slug or url in this batch", file=sys.stderr)
            return 1
        seen_slugs.add(slug)
        seen_urls.add(url)
        docs.append(doc)
    previous = _previous_slugs(manifest)
    known_urls = _known_urls(cache_root, previous)
    for doc in docs:
        slug = str(doc["slug"])
        url = str(doc["url"])
        owner = known_urls.get(url)
        if owner is not None and owner != slug:
            print(f"{slug}: url is already frozen as {owner}", file=sys.stderr)
            return 1
    planned: list[tuple[dict[str, object], str | None]] = []
    for doc in docs:
        slug = str(doc["slug"])
        target = cache_root / f"{slug}.json"
        if target.is_file():
            current = load_json(target)
            if staged_fingerprint(current) == staged_fingerprint(doc):
                verified_at = current.get("verified_at")
                if not isinstance(verified_at, str):
                    print(f"{slug}: frozen file has no verified_at", file=sys.stderr)
                    return 1
                planned.append((doc, verified_at))
                continue
            if slug not in reverify:
                print(f"refusing to overwrite frozen {slug} without --reverify-slug", file=sys.stderr)
                return 1
        planned.append((doc, None))
    written: list[dict[str, object]] = []
    for doc, verified_at in planned:
        slug = str(doc["slug"])
        stamp = verified_at or utc_now_text()
        frozen = frozen_document(doc, verified_at=stamp)
        data = dump_json(frozen)
        target = cache_root / f"{slug}.json"
        if verified_at is None or not target.is_file() or target.read_bytes() != data:
            write_readonly(target, data)
            print(f"frozen {slug} file_sha256={file_sha256(data)} mode=0444")
        else:
            if mode_bits(target) != READONLY_MODE:
                target.chmod(READONLY_MODE)
            print(f"unchanged {slug} file_sha256={file_sha256(target.read_bytes())} mode=0444")
        written.append(frozen)
    entries = []
    locked_slugs = sorted(set(previous) | {str(doc["slug"]) for doc in written})
    for slug in locked_slugs:
        path = cache_root / f"{slug}.json"
        if not path.is_file():
            print(f"manifest slug is missing on disk: {slug}", file=sys.stderr)
            return 1
        entries.append(file_entry(slug, path.read_bytes()))
    payload = dump_json(manifest_document(entries))
    write_readonly(manifest, payload)
    print(f"manifest count={len(entries)} manifest_sha256={file_sha256(payload)}")
    if use_db:
        upsert_cached_sources(written)
        print(f"upserted {len(written)} tier4_cached_sources rows")
    return 0


def _previous_slugs(manifest: Path) -> list[str]:
    if not manifest.is_file():
        return []
    doc = read_manifest(manifest)
    files = doc["files"]
    if not isinstance(files, list):
        raise ValueError("manifest files is missing")
    slugs: list[str] = []
    for item in files:
        if isinstance(item, dict) and isinstance(item.get("slug"), str):
            slugs.append(str(item["slug"]))
    return slugs


def _known_urls(cache_dir: Path, slugs: list[str]) -> dict[str, str]:
    found: dict[str, str] = {}
    for slug in slugs:
        path = cache_dir / f"{slug}.json"
        if not path.is_file():
            continue
        doc = load_json(path)
        url = doc.get("url")
        if isinstance(url, str):
            found[url] = slug
    return found


def _staged_slugs(staged_dir: Path) -> list[str]:
    if not staged_dir.is_dir():
        raise ValueError(f"staged directory is missing: {staged_dir}")
    return sorted(path.stem for path in staged_dir.glob("*.json"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Freeze approved Tier 4 staged snapshots")
    parser.add_argument("--approve", action="append", default=[], help="Staged slug to freeze. Repeatable.")
    parser.add_argument("--approve-all-staged", action="store_true", help="Freeze every staged json file")
    parser.add_argument("--reverify-slug", action="append", default=[], help="Allow a byte change for this slug")
    parser.add_argument("--staged-dir", type=Path, help="Override the staged directory")
    parser.add_argument("--cache-dir", type=Path, help="Override the frozen cache directory")
    parser.add_argument("--manifest", type=Path, help="Override the manifest path")
    parser.add_argument("--skip-db", action="store_true", help="Write the file lock without Postgres")
    args = parser.parse_args(argv)
    slugs = list(args.approve)
    try:
        if args.approve_all_staged:
            slugs.extend(_staged_slugs(args.staged_dir or STAGED_DIR))
        return freeze_staged(
            slugs,
            reverify=set(args.reverify_slug),
            staged_dir=args.staged_dir,
            cache_dir=args.cache_dir,
            manifest_path=args.manifest,
            use_db=not args.skip_db,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
