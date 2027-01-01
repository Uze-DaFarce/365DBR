#!/usr/bin/env python3
"""Tier 4 frozen cache gate. Date seed 20261231.

Rejects beyond_vault_scope URLs before any network call. Checks the
read-only file lock, manifest SHA-256 stability, tamper detection, YouTube
caption tags, and the local cache API.

Usage, from the monorepo root:
  python3 db/scripts/test_si_tier4_cache.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

_SEED = 20261231
_USGS = "https://pubs.usgs.gov/publication/cir850A"
_USGS_HTTP = "http://pubs.usgs.gov/publication/cir850A"
_WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import Tier4CacheRecord as exported_record
    from query import search_tier4_cache as exported_search
    from query.tier4 import Tier4CacheRecord, classify_external_source, search_tier4_cache

    stage = _load(root, "stage_tier4_cache")
    failures = 0
    rng = random.Random(_SEED)

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI Tier 4 frozen cache ===")
    check("search_tier4_cache is exported", exported_search is search_tier4_cache)
    check("Tier4CacheRecord is exported", exported_record is Tier4CacheRecord)
    _reject(check, stage, root)
    _captions(check, stage)
    creation, abr = _frozen(check, root, classify_external_source)
    if creation is None or abr is None:
        print("=" * 40)
        print(f"=== FAIL ({failures}) ===")
        return 1
    _idempotent(check, root, creation, abr)
    _refuse(check, root, creation)
    _tamper(check, root)
    _http(check, root, rng, creation)
    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print("=== PASS ===")
    return 0


def _reject(check: Any, stage: Any, root: Path) -> None:
    calls: list[str] = []

    def hook(url: str) -> None:
        calls.append(url)

    usgs = stage.stage_urls([_USGS], on_network=hook)
    usgs_http = stage.stage_urls([_USGS_HTTP], on_network=hook)
    watch = stage.stage_urls([_WATCH], on_network=hook)
    unvetted = stage.stage_urls([_WATCH], channel_handle="@not-a-vetted-channel", on_network=hook)
    mixed = stage.stage_urls(
        ["https://creation.com/en/articles/age-of-the-earth", _USGS],
        on_network=hook,
    )
    check("pubs.usgs.gov is rejected", usgs == 1 and usgs_http == 1, f"https={usgs} http={usgs_http}")
    check("unvetted youtube.com URL is rejected", watch == 1 and unvetted == 1, f"watch={watch} handle={unvetted}")
    check("a bad URL blocks the batch before any socket", mixed == 1 and calls == [], str(calls))
    script = root / "db" / "scripts" / "stage_tier4_cache.py"
    completed = subprocess.run(
        [sys.executable, str(script), "--url", _USGS],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    combined = completed.stdout + completed.stderr
    check(
        "stage CLI rejects pubs.usgs.gov",
        completed.returncode != 0 and "beyond_vault_scope" in combined,
        combined[-240:],
    )
    watched = subprocess.run(
        [sys.executable, str(script), "--url", _WATCH],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    watch_text = watched.stdout + watched.stderr
    check(
        "stage CLI rejects an unvetted watch URL",
        watched.returncode != 0 and "beyond_vault_scope" in watch_text,
        watch_text[-240:],
    )


def _captions(check: Any, stage: Any) -> None:
    manual = _Track("en", False)
    auto = _Track("en-US", True)
    chosen, quality = stage.select_english_caption([auto, manual, _Track("es", False)])
    check(
        "manual English captions win over auto captions",
        chosen is manual and quality == "manual_captions" and manual.is_generated is False,
    )
    auto_only, auto_quality = stage.select_english_caption([_Track("de", False), auto])
    check(
        "generated English track is auto_captions",
        auto_only.is_generated is True and auto_quality == "auto_captions",
    )
    calls: list[str] = []
    try:
        stage._fetch_transcript("dQw4w9WgXcQ", calls.append, "https://www.youtube.com/@icrscience/video/dQw4w9WgXcQ")
        raised = False
        message = ""
    except RuntimeError as exc:
        raised = True
        message = str(exc)
    check(
        "missing youtube_transcript_api fails before a socket",
        raised and calls == [] and "pip install youtube-transcript-api" in message,
        message,
    )
    source = Path(stage.__file__).read_text(encoding="utf-8")
    check(
        "transcript fetch uses the v1 instance API",
        "YouTubeTranscriptApi" in source and "ytt_api.list(video_id)" in source,
    )


def _frozen(check: Any, root: Path, classify_external_source: Any) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    cache = root / "db" / "data" / "tier4_cache"
    manifest_path = root / "db" / "data" / "tier4_cache_manifest.json"
    if not manifest_path.is_file():
        check("frozen manifest exists", False, str(manifest_path))
        return None, None
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw.decode("utf-8"))
    files = manifest.get("files")
    check("manifest is LF-only and slug-sorted", b"\r" not in raw and raw.endswith(b"\n") and isinstance(files, list))
    if not isinstance(files, list):
        return None, None
    slugs = [slug for item in files if isinstance(item, dict) and isinstance((slug := item.get("slug")), str)]
    check("manifest count matches files", manifest.get("count") == len(files) and slugs == sorted(slugs))
    creation = None
    abr = None
    for item in files:
        if not isinstance(item, dict):
            check("manifest entry is an object", False)
            continue
        slug = item.get("slug")
        digest = item.get("sha256")
        if not isinstance(slug, str) or not isinstance(digest, str):
            check("manifest entry has slug and sha256", False)
            continue
        path = cache / f"{slug}.json"
        data = path.read_bytes()
        mode = path.stat().st_mode & 0o777
        check(
            f"{slug} is read-only 0444",
            mode == 0o444 and mode & 0o222 == 0,
            f"{mode:04o}",
        )
        check(f"{slug} file sha256 matches the manifest", hashlib.sha256(data).hexdigest() == digest and b"\r" not in data)
        doc = json.loads(data.decode("utf-8"))
        if not isinstance(doc, dict):
            check(f"{slug} snapshot is an object", False)
            continue
        body = doc.get("normalized_text")
        content = doc.get("content_sha256")
        text_ok = isinstance(body, str) and isinstance(content, str) and hashlib.sha256(body.encode("utf-8")).hexdigest() == content
        check(f"{slug} content_sha256 matches normalized_text", text_ok)
        url = doc.get("url")
        classified = classify_external_source(url) if isinstance(url, str) else None
        check(
            f"{slug} classifies as tier 4",
            classified is not None and classified.tier == 4 and classified.label == "tier4_trusted_source",
            str(url),
        )
        host = urlsplit(url).hostname if isinstance(url, str) else ""
        if host == "creation.com" or (isinstance(host, str) and host.endswith(".creation.com")):
            creation = doc
        if host == "biblearchaeology.org" or (isinstance(host, str) and host.endswith(".biblearchaeology.org")):
            abr = doc
    check("frozen creation.com page is present", creation is not None and creation.get("source_type") == "web_page")
    check(
        "frozen biblearchaeology.org page is present",
        abr is not None and abr.get("source_type") == "web_page" and abr.get("caption_quality") == "n/a",
    )
    return creation, abr


def _idempotent(check: Any, root: Path, creation: dict[str, Any], abr: dict[str, Any]) -> None:
    cache = root / "db" / "data" / "tier4_cache"
    manifest_path = root / "db" / "data" / "tier4_cache_manifest.json"
    before = manifest_path.read_bytes()
    before_hash = hashlib.sha256(before).hexdigest()
    files_before = {path.name: path.read_bytes() for path in cache.glob("*.json")}
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "staged"
        staged.mkdir()
        for doc in (creation, abr):
            slug = doc["slug"]
            data = (cache / f"{slug}.json").read_bytes()
            (staged / f"{slug}.json").write_bytes(data)
            completed = subprocess.run(
                [
                    sys.executable,
                    str(root / "db" / "scripts" / "freeze_tier4_cache.py"),
                    "--approve",
                    str(slug),
                    "--staged-dir",
                    str(staged),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            check(f"reload {slug} exits 0", completed.returncode == 0, _tail(completed))
    after = manifest_path.read_bytes()
    files_after = {path.name: path.read_bytes() for path in cache.glob("*.json")}
    check(
        "manifest SHA-256 is stable across reload",
        after == before and hashlib.sha256(after).hexdigest() == before_hash,
        hashlib.sha256(after).hexdigest(),
    )
    check("frozen file bytes are stable across reload", files_after == files_before)


def _refuse(check: Any, root: Path, creation: dict[str, Any]) -> None:
    cache = root / "db" / "data" / "tier4_cache"
    manifest_path = root / "db" / "data" / "tier4_cache_manifest.json"
    slug = str(creation["slug"])
    target = cache / f"{slug}.json"
    before = target.read_bytes()
    manifest_before = manifest_path.read_bytes()
    changed = dict(creation)
    changed["title"] = f"{creation['title']} edit"
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / "staged"
        staged.mkdir()
        payload = json.dumps(changed, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        (staged / f"{slug}.json").write_bytes(payload.encode("utf-8"))
        completed = subprocess.run(
            [
                sys.executable,
                str(root / "db" / "scripts" / "freeze_tier4_cache.py"),
                "--approve",
                slug,
                "--staged-dir",
                str(staged),
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    text = completed.stdout + completed.stderr
    check(
        "changed bytes are refused without --reverify-slug",
        completed.returncode != 0 and "refusing to overwrite" in text and target.read_bytes() == before,
        text[-240:],
    )
    check("refused reload leaves the manifest bytes in place", manifest_path.read_bytes() == manifest_before)


def _tamper(check: Any, root: Path) -> None:
    cache = root / "db" / "data" / "tier4_cache"
    manifest_path = root / "db" / "data" / "tier4_cache_manifest.json"
    script = root / "db" / "scripts" / "verify_tier4_cache.py"
    with tempfile.TemporaryDirectory() as tmp:
        copied = Path(tmp) / "cache"
        manifest = Path(tmp) / "tier4_cache_manifest.json"
        shutil.copytree(cache, copied)
        shutil.copy2(manifest_path, manifest)
        stray = copied / "stray-cache.json"
        stray.write_text('{"slug":"stray-cache"}\n', encoding="utf-8")
        stray.chmod(0o444)
        completed = subprocess.run(
            [sys.executable, str(script), "--cache-dir", str(copied), "--manifest", str(manifest)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        text = completed.stdout + completed.stderr
        check("stray json fails verification", completed.returncode != 0 and "stray" in text, text[-240:])
    with tempfile.TemporaryDirectory() as tmp:
        copied = Path(tmp) / "cache"
        manifest = Path(tmp) / "tier4_cache_manifest.json"
        shutil.copytree(cache, copied)
        shutil.copy2(manifest_path, manifest)
        target = next(copied.glob("*.json"))
        target.chmod(0o644)
        data = bytearray(target.read_bytes())
        data[-2] ^= 0x01
        target.write_bytes(data)
        target.chmod(0o444)
        completed = subprocess.run(
            [sys.executable, str(script), "--cache-dir", str(copied), "--manifest", str(manifest)],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        text = completed.stdout + completed.stderr
        check("one flipped byte fails verification", completed.returncode != 0 and "sha256" in text, text[-240:])


def _http(check: Any, root: Path, rng: random.Random, creation: dict[str, Any]) -> None:
    server = _load(root, "serve_query_api")
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        code, health = _get(f"{base}/api/v1/health")
        count = health.get("tier4_cached_sources")
        check(
            "GET /api/v1/health includes tier4_cached_sources",
            code == 200
            and health.get("ok") is True
            and isinstance(count, int)
            and count >= 2
            and isinstance(health.get("tier1_verses"), int)
            and isinstance(health.get("tier2_observable_reality"), int)
            and isinstance(health.get("tier3_verified_wisdom"), int),
            json.dumps(health, sort_keys=True),
        )
        words = [word for word in creation["title"].split() if word.isalpha() and len(word) >= 5]
        query = rng.choice(words)
        code, body = _get(f"{base}/api/v1/tier4-cache?{urlencode({'q': query, 'source_type': 'web_page', 'caption_quality': 'n/a'})}")
        slugs = [row.get("slug") for row in body.get("rows", []) if isinstance(row, dict)]
        check(
            "GET /api/v1/tier4-cache returns the frozen page",
            code == 200 and body.get("ok") is True and creation["slug"] in slugs and all(row.get("tier") == 4 for row in body.get("rows", []) if isinstance(row, dict)),
            f"q={query} code={code} slugs={slugs}",
        )
        missing, missing_body = _get(f"{base}/api/v1/tier4-cache")
        bad_type, bad_type_body = _get(f"{base}/api/v1/tier4-cache?{urlencode({'q': query, 'source_type': 'podcast'})}")
        bad_caption, bad_caption_body = _get(
            f"{base}/api/v1/tier4-cache?{urlencode({'q': query, 'caption_quality': 'manual'})}"
        )
        check("missing q is HTTP 400", missing == 400 and missing_body.get("ok") is False, str(missing))
        check("invalid source_type is HTTP 400", bad_type == 400 and bad_type_body.get("ok") is False, str(bad_type))
        check(
            "invalid caption_quality is HTTP 400",
            bad_caption == 400 and bad_caption_body.get("ok") is False,
            str(bad_caption),
        )
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-tier4-cache-test"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body: object = json.loads(response.read().decode("utf-8"))
            status = response.status
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        status = exc.code
    if not isinstance(body, dict):
        return status, {"ok": False, "error": "response was not an object"}
    return status, body


def _load(root: Path, name: str) -> Any:
    path = root / "db" / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"{name} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _tail(completed: subprocess.CompletedProcess[str]) -> str:
    text = (completed.stderr or completed.stdout or "").strip()
    if len(text) > 400:
        return text[-400:]
    return text or f"exit {completed.returncode}"


class _Track:
    def __init__(self, code: str, generated: bool) -> None:
        self.language_code = code
        self.is_generated = generated


if __name__ == "__main__":
    sys.exit(main())
