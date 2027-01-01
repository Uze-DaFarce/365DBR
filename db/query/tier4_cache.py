#!/usr/bin/env python3
"""Shared Tier 4 cache lock: canonical JSON, provenance checks, manifest, upsert.

Staging, freeze, and verify all use this module so the file bytes, the
manifest SHA-256, and the ``tier4_cached_sources`` row describe one snapshot.
The body stays in the frozen file. Postgres stores the index only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, LiteralString, cast
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
STAGED_DIR = ROOT / "db" / "temp" / "tier4_staged"
CACHE_DIR = ROOT / "db" / "data" / "tier4_cache"
MANIFEST_PATH = ROOT / "db" / "data" / "tier4_cache_manifest.json"
READONLY_MODE = 0o444
USER_AGENT = "MtSinai-SI-Tier4Cache/1.0 (+https://mt-sin.ai/)"
MIN_INTERVAL_SECONDS = 1.5

SourceType = Literal["web_page", "youtube_transcript"]
CaptionQuality = Literal["manual_captions", "auto_captions", "n/a"]

STAGED_KEYS = (
    "canonical_source",
    "caption_quality",
    "content_sha256",
    "fetched_at",
    "normalized_text",
    "referenced_verses",
    "slug",
    "source_org",
    "source_type",
    "summary_meta",
    "title",
    "url",
)
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_INSTANT = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_VERSE = re.compile(r"^[0-9A-Z]{2,4}\.[0-9]+\.[0-9]+$")
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
_SOURCE_TYPES = frozenset({"web_page", "youtube_transcript"})
_CAPTIONS = frozenset({"manual_captions", "auto_captions", "n/a"})

_UPSERT: LiteralString = """
INSERT INTO tier4_cached_sources (
    slug,
    source_type,
    source_org,
    url,
    canonical_source,
    title,
    caption_quality,
    verification_status,
    local_relpath,
    content_sha256,
    fetched_at,
    verified_at,
    summary_meta,
    referenced_verses
) VALUES (
    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
)
ON CONFLICT (slug) DO UPDATE SET
    source_type = EXCLUDED.source_type,
    source_org = EXCLUDED.source_org,
    url = EXCLUDED.url,
    canonical_source = EXCLUDED.canonical_source,
    title = EXCLUDED.title,
    caption_quality = EXCLUDED.caption_quality,
    verification_status = EXCLUDED.verification_status,
    local_relpath = EXCLUDED.local_relpath,
    content_sha256 = EXCLUDED.content_sha256,
    fetched_at = EXCLUDED.fetched_at,
    verified_at = EXCLUDED.verified_at,
    summary_meta = EXCLUDED.summary_meta,
    referenced_verses = EXCLUDED.referenced_verses,
    updated_at = NOW()
WHERE tier4_cached_sources.source_type IS DISTINCT FROM EXCLUDED.source_type
   OR tier4_cached_sources.source_org IS DISTINCT FROM EXCLUDED.source_org
   OR tier4_cached_sources.url IS DISTINCT FROM EXCLUDED.url
   OR tier4_cached_sources.canonical_source IS DISTINCT FROM EXCLUDED.canonical_source
   OR tier4_cached_sources.title IS DISTINCT FROM EXCLUDED.title
   OR tier4_cached_sources.caption_quality IS DISTINCT FROM EXCLUDED.caption_quality
   OR tier4_cached_sources.verification_status IS DISTINCT FROM EXCLUDED.verification_status
   OR tier4_cached_sources.local_relpath IS DISTINCT FROM EXCLUDED.local_relpath
   OR tier4_cached_sources.content_sha256 IS DISTINCT FROM EXCLUDED.content_sha256
   OR tier4_cached_sources.fetched_at IS DISTINCT FROM EXCLUDED.fetched_at
   OR tier4_cached_sources.verified_at IS DISTINCT FROM EXCLUDED.verified_at
   OR tier4_cached_sources.summary_meta IS DISTINCT FROM EXCLUDED.summary_meta
   OR tier4_cached_sources.referenced_verses IS DISTINCT FROM EXCLUDED.referenced_verses
"""

_BY_SLUG: LiteralString = """
SELECT
    slug,
    source_type,
    source_org,
    url,
    canonical_source,
    title,
    caption_quality,
    verification_status,
    local_relpath,
    content_sha256,
    fetched_at,
    verified_at,
    summary_meta,
    referenced_verses
FROM tier4_cached_sources
WHERE slug = %s
"""


def cache_relpath(slug: str) -> str:
    """Repo-relative path of one frozen snapshot."""
    return f"db/data/tier4_cache/{slug}.json"


def is_youtube_host(host: str) -> bool:
    """True for the YouTube hosts the Tier 4 classifier understands."""
    return host in _YOUTUBE_HOSTS


def youtube_video_id(url: str) -> str | None:
    """Return an 11-character video id from a YouTube URL, or None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if host not in _YOUTUBE_HOSTS:
        return None
    query = parse_qs(parts.query)
    candidates = query.get("v", [])
    if candidates and _VIDEO_ID.fullmatch(candidates[0]) is not None:
        return candidates[0]
    segments = [segment for segment in parts.path.split("/") if segment != ""]
    for marker in ("embed", "shorts", "live", "video", "v"):
        if marker not in segments:
            continue
        index = segments.index(marker)
        if index + 1 < len(segments) and _VIDEO_ID.fullmatch(segments[index + 1]) is not None:
            return segments[index + 1]
    return None


def youtube_cache_url(handle: str, video_id: str) -> str:
    """Channel-scoped video URL. The first path segment is the allowlisted handle."""
    return f"https://www.youtube.com/{handle}/video/{video_id}"


def slug_from_web_url(url: str) -> str:
    """Stable lowercase slug for an https page on an allowlisted host."""
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.strip("/")
    raw = host if path == "" else f"{host}/{path}"
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    if parts.query:
        slug = f"{slug}-{hashlib.sha256(url.encode('utf-8')).hexdigest()[:10]}"
    if len(slug) > 96:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
        slug = slug[:83].rstrip("-") + "-" + digest
    if _SLUG.fullmatch(slug) is None:
        raise ValueError("url did not produce a slug")
    return slug


def slug_from_youtube(handle: str, video_id: str) -> str:
    """Slug from the allowlisted handle plus a case-stable digest of the video id."""
    body = handle[1:].lower()
    digest = hashlib.sha256(video_id.encode("utf-8")).hexdigest()[:12]
    slug = re.sub(r"[^a-z0-9]+", "-", f"yt-{body}-{digest}").strip("-")
    if _SLUG.fullmatch(slug) is None:
        raise ValueError("youtube url did not produce a slug")
    return slug


def text_sha256(text: str) -> str:
    """SHA-256 hex of normalized UTF-8 text. CR and NUL are rejected."""
    if "\r" in text or "\x00" in text:
        raise ValueError("normalized text is not LF-only")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_sha256(data: bytes) -> str:
    """SHA-256 hex of exact file bytes."""
    return hashlib.sha256(data).hexdigest()


def normalize_text(value: str) -> str:
    """Collapse horizontal whitespace and CR into an LF-only snapshot body."""
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ")
    if "\x00" in text:
        raise ValueError("page text contains NUL")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if collapsed == "" or "\r" in collapsed or "\x00" in collapsed:
        raise ValueError("normalized text is empty")
    return collapsed


def summary_from_text(text: str) -> str:
    """Single-line summary, at most 500 characters, taken from the snapshot body."""
    one = " ".join(text.split())
    if len(one) > 500:
        one = one[:500].rstrip()
    if one == "":
        raise ValueError("summary_meta is empty")
    return one


def clean_title(value: str) -> str:
    """Single-line title, at most 300 characters."""
    title = " ".join(value.split())
    if len(title) > 300:
        title = title[:300].rstrip()
    if title == "" or "\r" in title or "\x00" in title:
        raise ValueError("title is empty")
    return title


def utc_now_text() -> str:
    """Current UTC time at one-second resolution, Zulu form."""
    return datetime.now(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_instant(value: str) -> datetime:
    """Parse a Zulu timestamp from a snapshot into an aware UTC datetime."""
    if _INSTANT.fullmatch(value) is None:
        raise ValueError("timestamp is not YYYY-MM-DDTHH:MM:SSZ")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def same_instant(stored: object, text: str) -> bool:
    """True when a Postgres timestamptz and a Zulu snapshot string are the same second."""
    if not isinstance(stored, datetime):
        return False
    left = stored.astimezone(UTC).replace(microsecond=0)
    return left == parse_instant(text)


def dump_json(doc: dict[str, object]) -> bytes:
    """Deterministic UTF-8 JSON: sorted keys, two-space indent, one trailing LF, no CR."""
    payload = json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    data = payload.encode("utf-8")
    if b"\r" in data or not data.endswith(b"\n"):
        raise ValueError("snapshot json is not LF-only")
    return data


def load_json(path: Path) -> dict[str, object]:
    """Read one LF-only JSON object. CR bytes and a missing trailing LF fail."""
    raw = path.read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise ValueError(f"{path.name} is not LF-only")
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    return cast(dict[str, object], value)


def write_readonly(path: Path, data: bytes) -> None:
    """Write LF-only bytes and leave the file mode at 0o444."""
    if b"\r" in data or not data.endswith(b"\n"):
        raise ValueError(f"{path.name} is not LF-only")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.chmod(0o644)
    path.write_bytes(data)
    os.chmod(path, READONLY_MODE)


def mode_bits(path: Path) -> int:
    """Permission bits only, for example 0o444."""
    return path.stat().st_mode & 0o777


def staged_fingerprint(doc: dict[str, object]) -> bytes:
    """Canonical bytes of the staged fields. Ignores freeze-only keys."""
    payload = {key: doc[key] for key in STAGED_KEYS}
    return dump_json(payload)


def validate_staged_document(doc: dict[str, object]) -> list[str]:
    """Return provenance errors. An empty list means the snapshot may be frozen.

    The URL must classify as Tier 4. A web page must name the allowlisted
    domain. A transcript must name the allowlisted channel handle. The text
    hash must match ``normalized_text``. No field may contain a CR.
    """
    from .tier4 import classify_external_source

    errors: list[str] = []
    for key in STAGED_KEYS:
        if key not in doc:
            errors.append(f"missing {key}")
    if errors:
        return errors
    slug = _text_field(doc, "slug", errors)
    source_type = _text_field(doc, "source_type", errors)
    source_org = _text_field(doc, "source_org", errors)
    url = _text_field(doc, "url", errors)
    canonical = _text_field(doc, "canonical_source", errors)
    title = _text_field(doc, "title", errors)
    caption = _text_field(doc, "caption_quality", errors)
    digest = _text_field(doc, "content_sha256", errors)
    fetched_at = _text_field(doc, "fetched_at", errors)
    summary = _text_field(doc, "summary_meta", errors)
    body = _text_field(doc, "normalized_text", errors)
    verses = doc.get("referenced_verses")
    if not isinstance(verses, list) or any(not isinstance(item, str) for item in verses):
        errors.append("referenced_verses must be a list of strings")
        verse_list: list[str] = []
    else:
        verse_list = [item for item in verses if isinstance(item, str)]
    if slug is None or _SLUG.fullmatch(slug) is None:
        errors.append("slug is not a lowercase token")
    if source_type not in _SOURCE_TYPES:
        errors.append("source_type must be web_page or youtube_transcript")
    if caption not in _CAPTIONS:
        errors.append("caption_quality must be manual_captions, auto_captions, or n/a")
    if source_type == "web_page" and caption not in (None, "n/a"):
        errors.append("web_page caption_quality must be n/a")
    if source_type == "youtube_transcript" and caption not in ("manual_captions", "auto_captions"):
        errors.append("youtube_transcript caption_quality must be manual_captions or auto_captions")
    if title is not None and (title.strip() == "" or len(title) > 300 or "\r" in title or "\x00" in title):
        errors.append("title is empty or too long")
    if summary is not None and (summary.strip() == "" or len(summary) > 500 or "\r" in summary or "\x00" in summary):
        errors.append("summary_meta is empty or too long")
    if body is not None and (body.strip() == "" or "\r" in body or "\x00" in body):
        errors.append("normalized_text is empty or contains CR")
    if digest is not None and _SHA.fullmatch(digest) is None:
        errors.append("content_sha256 is not 64 hex characters")
    if body is not None and digest is not None and _SHA.fullmatch(digest) is not None:
        if text_sha256(body) != digest:
            errors.append("content_sha256 does not match normalized_text")
    if fetched_at is not None and _INSTANT.fullmatch(fetched_at) is None:
        errors.append("fetched_at is not YYYY-MM-DDTHH:MM:SSZ")
    if source_org is not None and (source_org.strip() == "" or len(source_org) > 200 or "\r" in source_org or "\x00" in source_org):
        errors.append("source_org is empty")
    for verse in verse_list:
        if _VERSE.fullmatch(verse) is None:
            errors.append(f"referenced verse is not a verse id: {verse}")
    if url is None or not url.startswith("https://") or any(ch.isspace() for ch in url):
        errors.append("url must be https")
        return errors
    try:
        classified = classify_external_source(url)
    except ValueError:
        errors.append("url is not an http(s) URL")
        return errors
    if classified.tier != 4:
        errors.append("url is beyond_vault_scope")
        return errors
    if source_type == "web_page":
        if classified.matched_domain is None:
            errors.append("web_page url is not an allowlisted domain")
        elif canonical != classified.matched_domain:
            errors.append("canonical_source does not match the allowlisted domain")
        elif source_org != classified.org_name:
            errors.append("source_org does not match the allowlist")
    elif source_type == "youtube_transcript":
        if classified.matched_channel is None:
            errors.append("youtube url is not an allowlisted channel")
        elif canonical != classified.matched_channel:
            errors.append("canonical_source does not match the allowlisted channel")
        elif source_org != classified.org_name:
            errors.append("source_org does not match the allowlist")
        elif youtube_video_id(url) is None:
            errors.append("youtube transcript url has no video id")
    return errors


def frozen_document(staged: dict[str, object], *, verified_at: str) -> dict[str, object]:
    """Build the canonical frozen object from staged fields plus the lock columns."""
    slug = staged["slug"]
    if not isinstance(slug, str):
        raise ValueError("slug is missing")
    doc: dict[str, object] = {key: staged[key] for key in STAGED_KEYS}
    doc["local_relpath"] = cache_relpath(slug)
    doc["verification_status"] = "verified"
    doc["verified_at"] = verified_at
    return doc


def manifest_document(entries: list[dict[str, object]]) -> dict[str, object]:
    """Slug-sorted manifest. ``count`` is the number of frozen files."""
    ordered = sorted(entries, key=lambda item: str(item["slug"]))
    return {"count": len(ordered), "files": ordered}


def file_entry(slug: str, data: bytes) -> dict[str, object]:
    """One manifest row: slug, byte length, and SHA-256 of those bytes."""
    return {"bytes": len(data), "sha256": file_sha256(data), "slug": slug}


def read_manifest(path: Path) -> dict[str, object]:
    """Load a manifest and reject a count, order, or digest that does not match the entries."""
    doc = load_json(path)
    files = doc.get("files")
    count = doc.get("count")
    if type(count) is not int or not isinstance(files, list):
        raise ValueError("manifest count or files is missing")
    if count != len(files):
        raise ValueError("manifest count does not match files")
    slugs: list[str] = []
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("manifest file entry is not an object")
        entry = cast(dict[str, object], item)
        slug = entry.get("slug")
        digest = entry.get("sha256")
        size = entry.get("bytes")
        if not isinstance(slug, str) or _SLUG.fullmatch(slug) is None:
            raise ValueError("manifest slug is bad")
        if not isinstance(digest, str) or _SHA.fullmatch(digest) is None:
            raise ValueError("manifest sha256 is bad")
        if type(size) is not int or size < 1:
            raise ValueError("manifest bytes is bad")
        slugs.append(slug)
    if slugs != sorted(slugs) or len(slugs) != len(set(slugs)):
        raise ValueError("manifest slugs are not unique and sorted")
    return doc


def upsert_cached_sources(docs: list[dict[str, object]]) -> None:
    """Insert or update verified rows. Identical rows do not bump ``updated_at``."""
    from .connection import get_connection

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            for doc in docs:
                cur.execute(_UPSERT, _upsert_params(doc))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def load_cached_row(slug: str) -> dict[str, object] | None:
    """Read one verified cache row. This opens no network connection except Postgres."""
    from .connection import get_connection

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_BY_SLUG, (slug,))
            row = cur.fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    if not isinstance(row, dict):
        raise ValueError("cache row is missing")
    return cast(dict[str, object], row)


def row_matches_snapshot(row: dict[str, object], doc: dict[str, object]) -> list[str]:
    """Return field names whose Postgres values differ from the frozen snapshot."""
    mismatches: list[str] = []
    for key in (
        "slug",
        "source_type",
        "source_org",
        "url",
        "canonical_source",
        "title",
        "caption_quality",
        "verification_status",
        "local_relpath",
        "content_sha256",
        "summary_meta",
    ):
        if row.get(key) != doc.get(key):
            mismatches.append(key)
    verses = row.get("referenced_verses")
    expected = doc.get("referenced_verses")
    left = list(verses) if isinstance(verses, (list, tuple)) else None
    right = list(expected) if isinstance(expected, (list, tuple)) else None
    if left is None or right is None or left != right:
        mismatches.append("referenced_verses")
    for key in ("fetched_at", "verified_at"):
        text = doc.get(key)
        if not isinstance(text, str) or not same_instant(row.get(key), text):
            mismatches.append(key)
    if row.get("verification_status") != "verified":
        mismatches.append("verification_status")
    return mismatches


def _upsert_params(doc: dict[str, object]) -> tuple[object, ...]:
    verses = doc["referenced_verses"]
    if not isinstance(verses, list):
        raise ValueError("referenced_verses must be a list")
    return (
        doc["slug"],
        doc["source_type"],
        doc["source_org"],
        doc["url"],
        doc["canonical_source"],
        doc["title"],
        doc["caption_quality"],
        doc["verification_status"],
        doc["local_relpath"],
        doc["content_sha256"],
        parse_instant(str(doc["fetched_at"])),
        parse_instant(str(doc["verified_at"])),
        doc["summary_meta"],
        [item for item in verses if isinstance(item, str)],
    )


def _text_field(doc: dict[str, object], key: str, errors: list[str]) -> str | None:
    value = doc.get(key)
    if not isinstance(value, str):
        errors.append(f"{key} must be text")
        return None
    return value
