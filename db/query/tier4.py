"""Tier 4 trusted sources. Read-only allowlist.

The vault answers from Tier 1, then Tier 2, then Tier 3. This module does
not read those tables. It classifies a URL against
``db/data/tier4_trusted_domains.tsv`` and, for a ``youtube.com/@handle``
channel URL, ``db/data/tier4_trusted_channels.tsv``.

An allowlisted host or channel is tier 4, label ``tier4_trusted_source``.
Any other http(s) URL is outside Tiers 1–4: ``tier`` is None, ``label`` is
``beyond_vault_scope``, and ``message`` is the stop sentence. That result
is not promoted into Tier 1, Tier 2, Tier 3, or Tier 4. A generic
``youtube.com`` watch URL is not a channel allowlist hit.

``search_tier4_cache`` reads verified rows from ``tier4_cached_sources``.
It does not open a web URL. The snapshot body stays in the frozen file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, LiteralString
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST_PATH = ROOT / "db" / "data" / "tier4_trusted_domains.tsv"
CHANNELS_PATH = ROOT / "db" / "data" / "tier4_trusted_channels.tsv"
BEYOND_VAULT_MESSAGE = (
    "Not confirmed within Tiers 1\u20134. Scriptural Intelligence cannot verify this source; "
    "seek the consensus of man elsewhere."
)
_DOMAIN_COLUMNS = ("domain", "org_name", "scope", "tier_rank", "notes")
_CHANNEL_COLUMNS = ("handle", "org_name", "scope", "notes")
_DOMAIN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
_HANDLE = re.compile(r"^@[a-z0-9](?:[a-z0-9._-]{1,28}[a-z0-9])$")
_SCOPE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
TrustedLabel = Literal["tier4_trusted_source", "beyond_vault_scope"]


@dataclass(frozen=True, slots=True)
class TrustedDomain:
    """One allowlisted registrable host. ``tier_rank`` is 4 on every row."""

    domain: str
    org_name: str
    scope: str
    tier_rank: Literal[4]
    notes: str


@dataclass(frozen=True, slots=True)
class TrustedChannel:
    """One allowlisted YouTube channel handle, including the leading @."""

    handle: str
    org_name: str
    scope: str
    notes: str


@dataclass(frozen=True, slots=True)
class SourceClassification:
    """Source class for one URL. ``tier`` is 4 or None, never 1–3."""

    url: str
    host: str
    tier: Literal[4] | None
    label: TrustedLabel
    matched_domain: str | None
    matched_channel: str | None
    org_name: str | None
    scope: str | None
    message: str | None

    def as_dict(self) -> dict[str, object]:
        return {
            "url": self.url,
            "host": self.host,
            "tier": self.tier,
            "label": self.label,
            "matched_domain": self.matched_domain,
            "matched_channel": self.matched_channel,
            "org_name": self.org_name,
            "scope": self.scope,
            "message": self.message,
        }


def classify_external_source(url: str) -> SourceClassification:
    """Classify ``url`` by allowlisted domain or YouTube channel.

    Allowlisted hosts, including a subdomain of an allowlisted host, return
    tier 4 and ``tier4_trusted_source``. The longest matching domain wins,
    so ``crsq.creationresearch.org`` stays the quarterly host and not the
    parent society host. A ``youtube.com``, ``www.youtube.com``, or
    ``m.youtube.com`` URL whose first path segment is ``@handle`` is
    classified from the channel allowlist. Every other http(s) URL,
    including a generic YouTube watch URL, returns ``tier`` None and
    ``beyond_vault_scope``. A missing or non-http(s) URL raises
    ``ValueError``.
    """
    text, host = _http_host(url)
    handle = _youtube_handle(text, host)
    if handle is not None:
        matched_channel = None if handle == "" else _channel_match(handle, load_trusted_channels())
        if matched_channel is None:
            return _beyond(text, host)
        return SourceClassification(
            url=text,
            host=host,
            tier=4,
            label="tier4_trusted_source",
            matched_domain=None,
            matched_channel=matched_channel.handle,
            org_name=matched_channel.org_name,
            scope=matched_channel.scope,
            message=None,
        )
    matched = _longest_match(host, load_trusted_domains())
    if matched is None:
        return _beyond(text, host)
    return SourceClassification(
        url=text,
        host=host,
        tier=4,
        label="tier4_trusted_source",
        matched_domain=matched.domain,
        matched_channel=None,
        org_name=matched.org_name,
        scope=matched.scope,
        message=None,
    )


def load_trusted_domains() -> tuple[TrustedDomain, ...]:
    """Read the domain allowlist in file order. The loader rejects a malformed TSV."""
    rows: list[TrustedDomain] = []
    seen: set[str] = set()
    previous = ""
    for index, cells in enumerate(_read_tsv(ALLOWLIST_PATH, _DOMAIN_COLUMNS), start=2):
        domain, org_name, scope, tier_rank, notes = cells
        if _DOMAIN.fullmatch(domain) is None:
            raise RuntimeError(f"{ALLOWLIST_PATH.name} line {index} has a bad domain")
        if domain in seen or domain <= previous:
            raise RuntimeError(f"{ALLOWLIST_PATH.name} domains are not unique and sorted")
        if _field(org_name) is None or _SCOPE.fullmatch(scope) is None or tier_rank != "4" or _field(notes) is None:
            raise RuntimeError(f"{ALLOWLIST_PATH.name} line {index} has an empty or bad cell")
        seen.add(domain)
        previous = domain
        rows.append(
            TrustedDomain(
                domain=domain,
                org_name=org_name,
                scope=scope,
                tier_rank=4,
                notes=notes,
            )
        )
    return tuple(rows)


def load_trusted_channels() -> tuple[TrustedChannel, ...]:
    """Read the YouTube channel allowlist in file order. The loader rejects a malformed TSV."""
    rows: list[TrustedChannel] = []
    seen: set[str] = set()
    previous = ""
    for index, cells in enumerate(_read_tsv(CHANNELS_PATH, _CHANNEL_COLUMNS), start=2):
        handle, org_name, scope, notes = cells
        if _HANDLE.fullmatch(handle) is None:
            raise RuntimeError(f"{CHANNELS_PATH.name} line {index} has a bad handle")
        if handle in seen or handle <= previous:
            raise RuntimeError(f"{CHANNELS_PATH.name} handles are not unique and sorted")
        if _field(org_name) is None or _SCOPE.fullmatch(scope) is None or _field(notes) is None:
            raise RuntimeError(f"{CHANNELS_PATH.name} line {index} has an empty or bad cell")
        seen.add(handle)
        previous = handle
        rows.append(TrustedChannel(handle=handle, org_name=org_name, scope=scope, notes=notes))
    return tuple(rows)


def _beyond(url: str, host: str) -> SourceClassification:
    return SourceClassification(
        url=url,
        host=host,
        tier=None,
        label="beyond_vault_scope",
        matched_domain=None,
        matched_channel=None,
        org_name=None,
        scope=None,
        message=BEYOND_VAULT_MESSAGE,
    )


def _read_tsv(path: Path, columns: tuple[str, ...]) -> list[list[str]]:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raise RuntimeError(f"UTF-8 BOM is not allowed in {path.name}")
    if b"\r" in raw or not raw.endswith(b"\n"):
        raise RuntimeError(f"{path.name} is not LF-only")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError(f"{path.name} is not UTF-8") from exc
    lines = text.split("\n")
    if lines[-1] != "":
        raise RuntimeError(f"{path.name} is not LF-terminated")
    body = lines[:-1]
    if len(body) < 2:
        raise RuntimeError(f"{path.name} has no data rows")
    header = body[0].split("\t")
    if tuple(header) != columns:
        raise RuntimeError(f"{path.name} header does not match the Tier 4 columns")
    rows: list[list[str]] = []
    for index, line in enumerate(body[1:], start=2):
        if line == "":
            raise RuntimeError(f"{path.name} has a blank line at {index}")
        cells = line.split("\t")
        if len(cells) != len(columns):
            raise RuntimeError(f"{path.name} line {index} does not have {len(columns)} columns")
        rows.append(cells)
    return rows


def _field(value: str) -> str | None:
    if value == "" or value != value.strip() or any(char in value for char in "\r\n\t\x00"):
        return None
    return value


def _http_host(url: str) -> tuple[str, str]:
    if not isinstance(url, str):
        raise ValueError("url is not an http(s) URL")
    text = url.strip()
    if text == "":
        raise ValueError("url is required")
    if any(char.isspace() or ord(char) < 32 or char == "\x7f" or char == "\\" for char in text):
        raise ValueError("url is not an http(s) URL")
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or parts.hostname is None:
        raise ValueError("url is not an http(s) URL")
    host = parts.hostname.rstrip(".").lower()
    if host == "" or host.startswith(".") or ".." in host or "/" in host or "\\" in host:
        raise ValueError("url is not an http(s) URL")
    return text, host


def _youtube_handle(url: str, host: str) -> str | None:
    """Return ``@handle``, ``""`` for any other YouTube URL, or None for a non-YouTube host."""
    if host not in _YOUTUBE_HOSTS:
        return None
    segments = [segment for segment in urlsplit(url).path.split("/") if segment != ""]
    if len(segments) >= 1 and _HANDLE.fullmatch(segments[0].casefold()) is not None:
        return segments[0].casefold()
    return ""


def _channel_match(handle: str, rows: tuple[TrustedChannel, ...]) -> TrustedChannel | None:
    for row in rows:
        if row.handle == handle:
            return row
    return None


def _longest_match(host: str, rows: tuple[TrustedDomain, ...]) -> TrustedDomain | None:
    matched: TrustedDomain | None = None
    for row in rows:
        if host != row.domain and not host.endswith("." + row.domain):
            continue
        if matched is None or len(row.domain) > len(matched.domain):
            matched = row
    return matched


CacheSourceType = Literal["web_page", "youtube_transcript"]
CacheCaption = Literal["manual_captions", "auto_captions", "n/a"]
_CACHE_SOURCE_TYPES = frozenset({"web_page", "youtube_transcript"})
_CACHE_CAPTIONS = frozenset({"manual_captions", "auto_captions", "n/a"})
_CACHE_SHA = re.compile(r"^[0-9a-f]{64}$")

_CACHE_COUNT: LiteralString = """
SELECT COUNT(*)::int AS n
FROM tier4_cached_sources
WHERE verification_status = 'verified'
"""

_CACHE_SEARCH: LiteralString = """
SELECT
    id,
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
WHERE verification_status = 'verified'
  AND (
        (
            phraseto_tsquery('english', %s) <> ''::tsquery
            AND to_tsvector('english', title || ' ' || summary_meta) @@ phraseto_tsquery('english', %s)
        )
        OR (
            phraseto_tsquery('english', %s) = ''::tsquery
            AND (
                strpos(lower(title), lower(%s)) > 0
                OR strpos(lower(summary_meta), lower(%s)) > 0
            )
        )
      )
  AND (%s::text IS NULL OR source_type = %s)
  AND (%s::text IS NULL OR caption_quality = %s)
ORDER BY
    CASE
        WHEN phraseto_tsquery('english', %s) = ''::tsquery THEN 1
        ELSE ts_rank_cd(
            to_tsvector('english', title || ' ' || summary_meta),
            phraseto_tsquery('english', %s)
        )
    END DESC,
    slug ASC
LIMIT %s
"""


@dataclass(frozen=True, slots=True)
class Tier4CacheRecord:
    """One verified frozen cache row. ``tier`` is 4. The body is not in the row."""

    id: int
    slug: str
    source_type: CacheSourceType
    source_org: str
    url: str
    canonical_source: str
    title: str
    caption_quality: CacheCaption
    verification_status: Literal["verified"]
    local_relpath: str
    content_sha256: str
    fetched_at: str
    verified_at: str
    summary_meta: str
    referenced_verses: tuple[str, ...]
    tier: Literal[4] = 4


def search_tier4_cache(
    query: str,
    *,
    source_type: str | None = None,
    caption_quality: str | None = None,
    limit: int = 10,
) -> tuple[Tier4CacheRecord, ...]:
    """Search verified frozen cache rows. This never requests the live URL.

    ``source_type`` is ``web_page`` or ``youtube_transcript``.
    ``caption_quality`` is ``manual_captions``, ``auto_captions``, or ``n/a``.
    ``limit`` is an integer from 1 to 100. A missing filter is not applied.
    """
    text = _cache_query(query)
    kind = _cache_choice(source_type, _CACHE_SOURCE_TYPES, "source_type must be web_page or youtube_transcript")
    caption = _cache_choice(
        caption_quality,
        _CACHE_CAPTIONS,
        "caption_quality must be manual_captions, auto_captions, or n/a",
    )
    bounded = _cache_limit(limit)
    from .connection import get_connection

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(
                _CACHE_SEARCH,
                (text, text, text, text, text, kind, kind, caption, caption, text, text, bounded),
            )
            fetched = cur.fetchall()
    finally:
        conn.close()
    return tuple(_cache_record(row) for row in fetched)


def count_tier4_cached_sources() -> int:
    """Count verified frozen cache rows. This never requests the live URL."""
    from .connection import get_connection

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_CACHE_COUNT)
            row = cur.fetchone()
    finally:
        conn.close()
    if not isinstance(row, dict) or type(row.get("n")) is not int:
        raise ValueError("tier4_cached_sources count is missing")
    counted = row["n"]
    if type(counted) is not int or counted < 0:
        raise ValueError("tier4_cached_sources count is missing")
    return counted


def tier4_cache_record_dict(row: Tier4CacheRecord) -> dict[str, object]:
    """JSON object for one cache row. The snapshot body stays on disk."""
    return {
        "tier": row.tier,
        "id": row.id,
        "slug": row.slug,
        "source_type": row.source_type,
        "source_org": row.source_org,
        "url": row.url,
        "canonical_source": row.canonical_source,
        "title": row.title,
        "caption_quality": row.caption_quality,
        "verification_status": row.verification_status,
        "local_relpath": row.local_relpath,
        "content_sha256": row.content_sha256,
        "fetched_at": row.fetched_at,
        "verified_at": row.verified_at,
        "summary_meta": row.summary_meta,
        "referenced_verses": list(row.referenced_verses),
    }


def _cache_query(value: object) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("query must be text")
    text = value.strip()
    if text == "" or len(text) > 500:
        raise ValueError("query must be text")
    return text


def _cache_limit(value: object) -> int:
    if type(value) is not int or value < 1 or value > 100:
        raise ValueError("limit must be an integer from 1 to 100")
    return value


def _cache_choice(value: str | None, allowed: frozenset[str], message: str) -> str | None:
    if value is None:
        return None
    if value not in allowed:
        raise ValueError(message)
    return value


def _cache_record(row: object) -> Tier4CacheRecord:
    if not isinstance(row, dict):
        raise ValueError("cache row is missing")
    mapping: dict[str, Any] = row
    slug = _cache_text(mapping.get("slug"), "slug")
    source_type = _cache_source_type(mapping.get("source_type"), slug)
    caption = _cache_caption(mapping.get("caption_quality"), slug)
    record_id = mapping.get("id")
    if type(record_id) is not int:
        raise ValueError(f"{slug} id is missing")
    if mapping.get("verification_status") != "verified":
        raise ValueError(f"{slug} verification_status is not verified")
    verses = mapping.get("referenced_verses")
    if isinstance(verses, tuple):
        verses = list(verses)
    if not isinstance(verses, list) or any(not isinstance(item, str) for item in verses):
        raise ValueError(f"{slug} referenced_verses is missing")
    digest = _cache_text(mapping.get("content_sha256"), f"{slug} content_sha256")
    if _CACHE_SHA.fullmatch(digest) is None:
        raise ValueError(f"{slug} content_sha256 is not 64 hex characters")
    return Tier4CacheRecord(
        id=record_id,
        slug=slug,
        source_type=source_type,
        source_org=_cache_text(mapping.get("source_org"), f"{slug} source_org"),
        url=_cache_text(mapping.get("url"), f"{slug} url"),
        canonical_source=_cache_text(mapping.get("canonical_source"), f"{slug} canonical_source"),
        title=_cache_text(mapping.get("title"), f"{slug} title"),
        caption_quality=caption,
        verification_status="verified",
        local_relpath=_cache_text(mapping.get("local_relpath"), f"{slug} local_relpath"),
        content_sha256=digest,
        fetched_at=_cache_instant(mapping.get("fetched_at"), f"{slug} fetched_at"),
        verified_at=_cache_instant(mapping.get("verified_at"), f"{slug} verified_at"),
        summary_meta=_cache_text(mapping.get("summary_meta"), f"{slug} summary_meta"),
        referenced_verses=tuple(item for item in verses if isinstance(item, str)),
        tier=4,
    )


def _cache_text(value: object, where: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise ValueError(f"{where} is missing")
    return value


def _cache_source_type(value: object, where: str) -> CacheSourceType:
    if value == "web_page":
        return "web_page"
    if value == "youtube_transcript":
        return "youtube_transcript"
    raise ValueError(f"{where} source_type is missing")


def _cache_caption(value: object, where: str) -> CacheCaption:
    if value == "manual_captions":
        return "manual_captions"
    if value == "auto_captions":
        return "auto_captions"
    if value == "n/a":
        return "n/a"
    raise ValueError(f"{where} caption_quality is missing")


def _cache_instant(value: object, where: str) -> str:
    if not isinstance(value, datetime):
        raise ValueError(f"{where} is missing")
    return value.astimezone(UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
