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
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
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
