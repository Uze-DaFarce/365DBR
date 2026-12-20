#!/usr/bin/env python3
"""
Deterministic fetcher & offline SHA-256 + Zero-CDN auditor for shared TTS assets
under apps/mtsinai/tts/ (deployed to https://mt-sin.ai/tts/).

Usage:
  python3 scripts/fetch_tts_assets.py                 # fetch missing + verify all
  python3 scripts/fetch_tts_assets.py --skip-fp32     # skip 325 MB WebGPU fp32 model
  python3 scripts/fetch_tts_assets.py --verify        # 100% offline SHA-256 & CDN audit
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
TTS_DIR = REPO_ROOT / "apps" / "mtsinai" / "tts"
MANIFEST_PATH = TTS_DIR / "manifest.json"
USER_AGENT = "mtsinai-tts-fetcher/1.0"

# Static doc URLs inside minified vendor console warnings (never fetched at runtime)
ALLOWED_DOC_URLS = {
    "https://web.dev/cross-origin-isolation-guide/",
}

FORBIDDEN_LICENSE_PATTERNS = re.compile(r"all\s+rights\s+reserved", re.IGNORECASE)


def sha256_file(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    total = 0
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            total += len(chunk)
    return h.hexdigest(), total


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def collect_manifest_entries(manifest: dict[str, Any], skip_fp32: bool = False) -> list[dict[str, Any]]:
    seen_paths: dict[str, dict[str, Any]] = {}

    for rt in manifest.get("runtimes", {}).values():
        for item in rt.get("files", []):
            seen_paths.setdefault(item["path"], item)

    for tier in manifest.get("tiers", {}).values():
        for item in tier.get("sharedFiles", []):
            if skip_fp32 and item.get("optionalFp32"):
                continue
            seen_paths.setdefault(item["path"], item)
        for voice in tier.get("voices", {}).values():
            for item in voice.get("files", []):
                if skip_fp32 and item.get("optionalFp32"):
                    continue
                seen_paths.setdefault(item["path"], item)

    return list(seen_paths.values())


def file_matches(entry: dict[str, Any]) -> bool:
    target = TTS_DIR / entry["path"]
    if not target.is_file():
        return False
    if target.stat().st_size != entry["bytes"]:
        return False
    digest, sz = sha256_file(target)
    return sz == entry["bytes"] and digest == entry["sha256"]


def download_bytes(url: str, expected_bytes: int, expected_sha256: str, label: str) -> bytes:
    print(f"  ↓ Fetching {label} ({expected_bytes / (1024 * 1024):.1f} MB)...")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    buf = io.BytesIO()
    h = hashlib.sha256()
    read_so_far = 0
    with urllib.request.urlopen(req, timeout=180) as resp:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            buf.write(chunk)
            h.update(chunk)
            read_so_far += len(chunk)
    digest = h.hexdigest()
    if read_so_far != expected_bytes or digest != expected_sha256:
        raise RuntimeError(
            f"Integrity check FAILED for {label}:\n"
            f"  expected bytes={expected_bytes} sha256={expected_sha256}\n"
            f"  got      bytes={read_so_far} sha256={digest}"
        )
    return buf.getvalue()


def download_to_file(url: str, dest: Path, expected_bytes: int, expected_sha256: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    print(f"  ↓ Fetching {dest.relative_to(TTS_DIR)} ({expected_bytes / (1024 * 1024):.1f} MB)...")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=300) as resp, part.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                total += len(chunk)
        digest = h.hexdigest()
        if total != expected_bytes or digest != expected_sha256:
            part.unlink(missing_ok=True)
            raise RuntimeError(
                f"SHA-256 / size mismatch for {dest.relative_to(TTS_DIR)}:\n"
                f"  expected bytes={expected_bytes} sha256={expected_sha256}\n"
                f"  got      bytes={total} sha256={digest}"
            )
        part.replace(dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise


def fetch_missing_assets(manifest: dict[str, Any], skip_fp32: bool = False) -> None:
    entries = collect_manifest_entries(manifest, skip_fp32=skip_fp32)
    missing = [e for e in entries if not file_matches(e)]
    if not missing:
        print("✅ All pinned TTS assets are already present and SHA-256 verified.")
        return

    # 1. Group missing npm tarball extractions so each tarball is fetched at most once
    tarball_groups: dict[str, list[dict[str, Any]]] = {}
    url_entries: list[dict[str, Any]] = []
    for e in missing:
        if "tarball" in e:
            tarball_groups.setdefault(e["tarball"], []).append(e)
        else:
            url_entries.append(e)

    tarballs_meta = manifest.get("npmTarballs", {})
    for tb_key, items in tarball_groups.items():
        tb_info = tarballs_meta[tb_key]
        raw_tgz = download_bytes(
            tb_info["url"],
            tb_info["bytes"],
            tb_info["sha256"],
            tb_info["package"],
        )
        with tarfile.open(fileobj=io.BytesIO(raw_tgz), mode="r:gz") as tf:
            for item in items:
                extracted = tf.extractfile(item["member"])
                if extracted is None:
                    raise RuntimeError(f"Missing member {item['member']} inside {tb_info['package']}")
                data = extracted.read()
                digest = sha256_bytes(data)
                if len(data) != item["bytes"] or digest != item["sha256"]:
                    raise RuntimeError(
                        f"Extracted member hash mismatch for {item['path']}: "
                        f"expected {item['sha256']}, got {digest}"
                    )
                dest = TTS_DIR / item["path"]
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                print(f"  ✓ Extracted {item['path']} ({len(data):,} B)")

    # 2. Download missing Hugging Face commit-pinned files
    for item in url_entries:
        if "/resolve/main/" in item["url"]:
            raise RuntimeError(f"Refusing mutable '/resolve/main/' URL in manifest: {item['url']}")
        dest = TTS_DIR / item["path"]
        download_to_file(item["url"], dest, item["bytes"], item["sha256"])
        print(f"  ✓ Verified {item['path']} ({item['bytes']:,} B)")


def audit_vendor_and_licenses(manifest: dict[str, Any], skip_fp32: bool = False) -> None:
    entries = collect_manifest_entries(manifest, skip_fp32=skip_fp32)
    errors: list[str] = []

    # 1. Verify every pinned file on disk matches exact bytes + SHA-256
    for item in entries:
        url = item.get("url", "")
        if url and "/resolve/main/" in url:
            errors.append(f"Mutable branch URL forbidden: {url}")
        target = TTS_DIR / item["path"]
        if not target.is_file():
            errors.append(f"Missing asset: {item['path']}")
            continue
        digest, sz = sha256_file(target)
        if sz != item["bytes"] or digest != item["sha256"]:
            errors.append(
                f"Corrupt asset {item['path']}: expected ({item['bytes']} B, {item['sha256']}), "
                f"got ({sz} B, {digest})"
            )

    # 2. License gate on every MODEL_CARD
    for mc_path in sorted(TTS_DIR.glob("voices/**/MODEL_CARD")):
        mc_text = mc_path.read_text(encoding="utf-8")
        if FORBIDDEN_LICENSE_PATTERNS.search(mc_text):
            errors.append(f"Forbidden license ('All rights reserved') in {mc_path.relative_to(TTS_DIR)}")

    # 3. Zero-CDN audit on all JS / MJS files under apps/mtsinai/tts/
    url_re = re.compile(r"https?://[^\s\"'`<>)]+")
    for js_path in sorted(list(TTS_DIR.rglob("*.js")) + list(TTS_DIR.rglob("*.mjs"))):
        txt = js_path.read_text(encoding="utf-8")
        found = set(url_re.findall(txt))
        disallowed = sorted(u for u in found if u not in ALLOWED_DOC_URLS)
        if disallowed:
            errors.append(
                f"External URL(s) found in {js_path.relative_to(TTS_DIR)}: {disallowed}"
            )

    if errors:
        print("❌ TTS asset verification FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    total_mb = sum(e["bytes"] for e in entries) / (1024 * 1024)
    print(f"✅ Verified {len(entries)} pinned TTS files ({total_mb:.1f} MB), MODEL_CARD licenses, and zero-CDN JS/MJS audit.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch and verify self-hosted Mt. Sinai TTS assets.")
    parser.add_argument("--verify", action="store_true", help="Offline SHA-256, license, and zero-CDN verification only.")
    parser.add_argument("--skip-fp32", action="store_true", help="Skip optional 325 MB WebGPU fp32 Kokoro model.")
    args = parser.parse_args()

    if not MANIFEST_PATH.is_file():
        print(f"❌ Missing manifest: {MANIFEST_PATH}", file=sys.stderr)
        sys.exit(1)

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if not args.verify:
        fetch_missing_assets(manifest, skip_fp32=args.skip_fp32)
    audit_vendor_and_licenses(manifest, skip_fp32=args.skip_fp32)


if __name__ == "__main__":
    main()
