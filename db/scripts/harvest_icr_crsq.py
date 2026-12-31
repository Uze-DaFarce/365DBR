#!/usr/bin/env python3
"""Polite metadata index for ICR articles and CRSQ repository records.

Stores metadata only: source, category, title, author, publish_date, url,
and meta_description. Article body text and PDF files are never written.
robots.txt is read first. Requests use a descriptive User-Agent and wait at
least 1.5 seconds. A Crawl-delay in robots.txt raises that wait.

ICR articles come from the sitemap named in robots.txt, kept to /article/
paths. CRSQ records come from the repository sitemap on
crsq.creationresearch.org. Paths under /cgi/ are disallowed there and are
not fetched. www.creationresearch.org is checked for a sitemap; its commerce
paths stay disallowed.

The run is resumable. URLs already present in the TSV are not fetched again.
A permanent failure (HTTP 404 or 410, any other non-retryable HTTP status, or
a page that still will not parse) is appended to stage3a_failed.tsv or
stage3b_failed.tsv and is not fetched again. Transient HTTP and network
errors are retried with backoff. A .done marker is written only when every
discovered URL is either indexed or recorded in that sidecar, and the run
had no unresolved transient errors. --source crsq does not open the ICR file.

Usage, from the monorepo root:
  python3 db/scripts/harvest_icr_crsq.py --source all --limit 10 --seed 20261230
  python3 db/scripts/harvest_icr_crsq.py --source all --seed 20261230 --out-dir db/temp/tier2_harvest
"""

from __future__ import annotations

import argparse
import csv
import http.client
import random
import re
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = ROOT / "db" / "temp" / "tier2_harvest"
DEFAULT_SEED = 20261230
USER_AGENT = "MtSinai-SI-Tier2Harvester/1.0 (+https://mt-sin.ai/)"
MIN_DELAY_S = 1.5
DESCRIPTION_CAP = 500
HTML_CAP = 4_000_000
SITEMAP_CAP = 20_000_000
ROBOTS_CAP = 256_000
TIMEOUT_S = 45
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_S = (2.0, 5.0)
_TRANSIENT_HTTP = frozenset({408, 429, 500, 502, 503, 504})

SourceName = Literal["icr", "crsq"]
COLUMNS = ("source", "category", "title", "author", "publish_date", "url", "meta_description")
FAILED_COLUMNS = ("url", "status_or_error", "timestamp")
FILES = {"icr": "stage3a_icr.tsv", "crsq": "stage3b_crsq.tsv"}
FAILED_FILES = {"icr": "stage3a_failed.tsv", "crsq": "stage3b_failed.tsv"}

ICR_ORIGIN = "https://www.icr.org"
CRS_ORIGIN = "https://www.creationresearch.org"
CRSQ_ORIGIN = "https://crsq.creationresearch.org"
_FILE_EXT = frozenset({"pdf", "jpg", "jpeg", "png", "gif", "zip", "xml", "mp3", "mp4", "css", "js"})
_EPRINT = re.compile(r"^/id/eprint/\d+/?$")
_ISO_PREFIX = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")
_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_CHARSET = re.compile(r"charset=([\w.-]+)", re.IGNORECASE)
_TITLE_TAG = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_TAG = re.compile(
    r"<meta\s+[^>]*(?:name|property)\s*=\s*['\"]([^'\"]+)['\"][^>]*content\s*=\s*['\"]([^'\"]*)['\"]"
    r"|<meta\s+[^>]*content\s*=\s*['\"]([^'\"]*)['\"][^>]*(?:name|property)\s*=\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)


class FetchError(Exception):
    """One page could not be read. The message is a status, not a body."""

    def __init__(self, url: str, status: int | None, message: str, *, transient: bool = False) -> None:
        super().__init__(f"{message} ({status}) {url}" if status is not None else f"{message} {url}")
        self.url = url
        self.status = status
        self.message = message
        self.transient = transient

    def sidecar_status(self) -> str:
        """One TSV cell: an HTTP status, or the transport message."""
        if self.status is not None:
            return f"HTTP {self.status}"
        return _one_line(self.message)[:300]


class ParseError(Exception):
    """The page was fetched, and neither the parser nor the salvage pass could read it."""


@dataclass(frozen=True, slots=True)
class RobotsRules:
    """The User-agent: * group, plus every Sitemap line."""

    delay_s: float
    disallow: tuple[str, ...]
    allow: tuple[str, ...]
    sitemaps: tuple[str, ...]


class IndexRow(dict[str, str]):
    """One TSV row. Keys are COLUMNS and values are single-line metadata."""


class PoliteClient:
    """Fetch text after robots.txt, with a per-host delay."""

    def __init__(self) -> None:
        self._rules: dict[str, RobotsRules] = {}
        self._last_end: dict[str, float] = {}

    def rules_for(self, origin: str) -> RobotsRules:
        key = _origin(origin)
        cached = self._rules.get(key)
        if cached is not None:
            return cached
        text = self.get_text(f"{key}/robots.txt", kind="robots")
        rules = parse_robots(text)
        self._rules[key] = rules
        disallow = ",".join(rules.disallow) if rules.disallow else "(none)"
        print(
            f"[harvest] robots {key} crawl-delay={rules.delay_s:.1f}s "
            f"disallow={disallow} sitemaps={len(rules.sitemaps)}"
        )
        return rules

    def _wait(self, host: str, delay: float) -> None:
        """Sleep so this host is not requested again before its crawl delay."""
        last = self._last_end.get(host)
        if last is None:
            return
        remain = max(MIN_DELAY_S, delay) - (time.monotonic() - last)
        if remain > 0:
            time.sleep(remain)

    def get_text(self, url: str, *, kind: str) -> str:
        """Fetch one URL. Transient errors are retried with backoff."""
        last: FetchError | None = None
        for attempt in range(1, RETRY_ATTEMPTS + 1):
            try:
                return self._get_once(url, kind=kind)
            except FetchError as exc:
                last = exc
                if not exc.transient or attempt == RETRY_ATTEMPTS:
                    raise
                wait = RETRY_BACKOFF_S[attempt - 1]
                print(
                    f"[harvest] retry {attempt}/{RETRY_ATTEMPTS - 1} in {wait:.0f}s after {exc}",
                    file=sys.stderr,
                )
                time.sleep(wait)
        if last is None:
            raise FetchError(url, None, "network error: no attempt", transient=True)
        raise last

    def _get_once(self, url: str, *, kind: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme not in ("https", "http") or parsed.netloc == "":
            raise FetchError(url, None, "refusing a non-http URL")
        host = parsed.netloc.lower()
        origin = f"{parsed.scheme}://{host}"
        delay = MIN_DELAY_S
        rules: RobotsRules | None = None
        if kind != "robots":
            rules = self.rules_for(origin)
            if not path_allowed(url, rules):
                raise FetchError(url, None, "disallowed by robots.txt")
            delay = rules.delay_s
        self._wait(host, delay)
        try:
            try:
                body, final_url, content_type = _request(url, _cap_for(kind))
            except FetchError as exc:
                if kind == "robots" and exc.status == 404:
                    return ""
                raise
        finally:
            self._last_end[host] = time.monotonic()
        if kind != "robots" and rules is not None and not path_allowed(final_url, rules):
            raise FetchError(final_url, None, "redirect target is disallowed")
        if kind == "html" and "html" not in content_type.lower() and not _looks_like_html(body):
            raise FetchError(url, None, "response is not HTML")
        return body


def main() -> int:
    _self_check()
    args = _args()
    if args.limit is not None and args.limit < 1:
        print("[harvest] --limit must be a positive integer", file=sys.stderr)
        return 2
    try:
        out_dir = _resolve_out_dir(args.out_dir)
    except ValueError as exc:
        print(f"[harvest] {exc}", file=sys.stderr)
        return 2

    print("[harvest] metadata only. Article bodies and PDFs are not stored.")
    print(f"[harvest] seed {args.seed} source {args.source} limit {args.limit if args.limit is not None else 'none'}")
    active = _active_sources(args.source)
    client = PoliteClient()
    icr: list[str] = []
    crsq: list[str] = []
    try:
        if "icr" in active:
            icr = discover_icr(client)
        if "crsq" in active:
            crsq = discover_crsq(client)
    except FetchError as exc:
        print(f"[harvest] discovery stopped: {exc}", file=sys.stderr)
        return 1

    print(f"[harvest] discovered icr={len(icr)} crsq={len(crsq)}")
    order = build_order(icr, crsq, args.seed, args.limit)
    paths = {name: out_dir / FILES[name] for name in active}
    fail_paths = {name: out_dir / FAILED_FILES[name] for name in active}
    existing = {name: _read_existing(paths[name]) for name in active}
    permanent = {name: _read_failed(fail_paths[name]) for name in active}
    pending = [
        url
        for url in order
        if url not in existing[_source_of(url)] and url not in permanent[_source_of(url)]
    ]
    chosen = pending if args.limit is None else pending[: args.limit]
    skipped = len(order) - len(pending)
    print(f"[harvest] resume skipped {skipped} already-fetched URL(s); fetching {len(chosen)}")

    transient_failures = 0
    written = {"icr": 0, "crsq": 0}
    for number, url in enumerate(chosen, start=1):
        source = _source_of(url)
        try:
            html = client.get_text(url, kind="html")
        except FetchError as exc:
            if exc.transient:
                transient_failures += 1
                print(f"[harvest] {number}/{len(chosen)} FAIL {exc}", file=sys.stderr)
                continue
            _record_failure(fail_paths[source], permanent[source], url, exc.sidecar_status())
            print(f"[harvest] {number}/{len(chosen)} PERMANENT {exc.sidecar_status()} {url}", file=sys.stderr)
            continue
        try:
            row = extract_metadata(html, url, source)
        except ParseError as exc:
            _record_failure(fail_paths[source], permanent[source], url, f"parse error: {_one_line(str(exc))[:240]}")
            print(f"[harvest] {number}/{len(chosen)} PERMANENT parse error {url}", file=sys.stderr)
            del html
            continue
        del html
        if row is None:
            _record_failure(fail_paths[source], permanent[source], url, "parse error: no title")
            print(f"[harvest] {number}/{len(chosen)} PERMANENT parse error: no title {url}", file=sys.stderr)
            continue
        path = paths[source]
        _append_row(path, row, write_header=not path.exists() or path.stat().st_size == 0)
        existing[source][row["url"]] = row
        written[source] += 1
        print(f"[harvest] {number}/{len(chosen)} {row['source']} {row['category']} {row['publish_date']} {_short(row['title'])}")

    catalogs = {"icr": icr, "crsq": crsq}
    for source in active:
        _mark_complete(
            paths[source],
            catalogs[source],
            existing[source],
            transient_failures,
            set(permanent[source]),
        )

    print(
        f"[harvest] wrote icr={written['icr']} crsq={written['crsq']} "
        f"files={written['icr'] + written['crsq']} transient_failures={transient_failures}"
    )
    if transient_failures:
        print(f"[harvest] FAIL {transient_failures} transient fetch(es)", file=sys.stderr)
        return 1
    return 0


def discover_icr(client: PoliteClient) -> list[str]:
    """ICR /article/ URLs from the sitemap named in robots.txt."""
    rules = client.rules_for(ICR_ORIGIN)
    sitemaps = list(rules.sitemaps) or [f"{ICR_ORIGIN}/sitemap.xml"]
    found: list[str] = []
    for sitemap in sitemaps:
        if _host(sitemap) not in ("icr.org", ""):
            continue
        body = client.get_text(sitemap, kind="sitemap")
        found.extend(_locs_from_sitemap(client, body, "icr.org"))
    urls = _accepted(found, is_icr_article)
    print(f"[harvest] icr /article/ URLs {len(urls)}")
    return urls


def discover_crsq(client: PoliteClient) -> list[str]:
    """CRSQ eprint URLs. /cgi/ stays disallowed. www is checked for a sitemap."""
    www_rules = client.rules_for(CRS_ORIGIN)
    if www_rules.sitemaps:
        print(f"[harvest] creationresearch.org sitemaps={len(www_rules.sitemaps)}")
    else:
        print("[harvest] creationresearch.org lists no sitemap; using the CRSQ repository sitemap")
    rules = client.rules_for(CRSQ_ORIGIN)
    sitemaps = list(rules.sitemaps) or [f"{CRSQ_ORIGIN}/sitemap.xml"]
    found: list[str] = []
    for sitemap in sitemaps:
        if _host(sitemap) not in ("crsq.creationresearch.org", ""):
            continue
        if not path_allowed(sitemap, rules):
            print(f"[harvest] crsq sitemap skipped by robots: {sitemap}")
            continue
        body = client.get_text(sitemap, kind="sitemap")
        found.extend(_locs_from_sitemap(client, body, "crsq.creationresearch.org"))
    urls = _accepted(found, is_crsq_article)
    print(f"[harvest] crsq eprint URLs {len(urls)}")
    return urls


def build_order(icr: Sequence[str], crsq: Sequence[str], seed: int, limit: int | None) -> list[str]:
    """Stable ICR-then-CRSQ order, or a seeded alternation when --limit is set."""
    icr_urls = sorted(set(icr))
    crsq_urls = sorted(set(crsq))
    if limit is None:
        return icr_urls + crsq_urls
    rng = random.Random(seed)
    icr_shuffled = list(icr_urls)
    crsq_shuffled = list(crsq_urls)
    rng.shuffle(icr_shuffled)
    rng.shuffle(crsq_shuffled)
    if not crsq_shuffled:
        return icr_shuffled
    if not icr_shuffled:
        return crsq_shuffled
    ordered: list[str] = []
    icr_at = 0
    crsq_at = 0
    while icr_at < len(icr_shuffled) or crsq_at < len(crsq_shuffled):
        if icr_at < len(icr_shuffled):
            ordered.append(icr_shuffled[icr_at])
            icr_at += 1
        if crsq_at < len(crsq_shuffled):
            ordered.append(crsq_shuffled[crsq_at])
            crsq_at += 1
    return ordered


def extract_metadata(html: str, fetched_url: str, source: SourceName) -> IndexRow | None:
    """Pull the seven metadata fields. The article body is not copied out."""
    parser = _read_markup(html)
    title = _clean(
        parser.field_title
        or _meta_first(parser.metas, "dc.title")
        or _meta_first(parser.metas, "citation_title")
        or _meta_first(parser.metas, "og:title")
        or parser.title
    )
    title = _strip_site_suffix(title)
    if title == "":
        return None
    authors = parser.authors or _meta_all(parser.metas, "dc.creator") or _meta_all(parser.metas, "citation_author")
    description = _clean(
        _meta_first(parser.metas, "description")
        or _meta_first(parser.metas, "og:description")
        or _meta_first(parser.metas, "dc.description")
    )
    if len(description) > DESCRIPTION_CAP:
        description = description[:DESCRIPTION_CAP].rstrip()
    published = _normalize_date(
        parser.article_date
        or _meta_first(parser.metas, "eprints.date")
        or _meta_first(parser.metas, "dc.date")
        or _meta_first(parser.metas, "citation_publication_date")
    )
    url = normalize_url(fetched_url)
    if source == "icr":
        category = _slug_piece(parser.article_type) or "article"
    else:
        category = _slug_piece(_meta_first(parser.metas, "dc.subject")) or "crsq"
    row = IndexRow(
        source=source,
        category=category,
        title=title,
        author=_clean("; ".join(authors)),
        publish_date=published,
        url=url,
        meta_description=description,
    )
    for key in COLUMNS:
        if "\n" in row[key] or "\r" in row[key] or "\t" in row[key]:
            return None
    return row


def parse_robots(text: str) -> RobotsRules:
    """Read the * group. Crawl-delay is at least 1.5 seconds."""
    agents: list[str] = []
    disallows: list[str] = []
    allows: list[str] = []
    delay: float | None = None
    groups: list[tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], float | None]] = []
    sitemaps: list[str] = []

    def flush() -> None:
        nonlocal agents, disallows, allows, delay
        if agents:
            groups.append((tuple(agents), tuple(disallows), tuple(allows), delay))
        agents = []
        disallows = []
        allows = []
        delay = None

    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if line == "" or ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if disallows or allows or delay is not None:
                flush()
            agents.append(value.lower())
        elif key == "disallow":
            disallows.append(value)
        elif key == "allow":
            allows.append(value)
        elif key == "crawl-delay":
            try:
                delay = float(value)
            except ValueError:
                delay = None
        elif key == "sitemap" and value:
            sitemaps.append(value)
    flush()

    chosen_disallow: tuple[str, ...] = ()
    chosen_allow: tuple[str, ...] = ()
    chosen_delay = MIN_DELAY_S
    for group_agents, group_disallow, group_allow, group_delay in groups:
        if "*" in group_agents:
            chosen_disallow = tuple(item for item in group_disallow if item)
            chosen_allow = tuple(item for item in group_allow if item)
            if group_delay is not None:
                chosen_delay = max(MIN_DELAY_S, group_delay)
    return RobotsRules(
        delay_s=chosen_delay,
        disallow=chosen_disallow,
        allow=chosen_allow,
        sitemaps=tuple(sitemaps),
    )


def path_allowed(url: str, rules: RobotsRules) -> bool:
    """Longest robots match wins. An equal length lets Allow win."""
    parsed = urlparse(url)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    best = -1
    allowed = True
    for rule in rules.disallow:
        if target.startswith(rule) and len(rule) > best:
            best = len(rule)
            allowed = False
    for rule in rules.allow:
        if target.startswith(rule) and len(rule) >= best:
            best = len(rule)
            allowed = True
    return allowed


class _MetaParser(HTMLParser):
    """Collect title, meta, byline, and date. Ignore the article body."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.metas: list[tuple[str, str]] = []
        self.authors: list[str] = []
        self.article_date = ""
        self.article_type = ""
        self.field_title = ""
        self._in_title = False
        self._in_body = False
        self._title_parts: list[str] = []
        self._author_depth = 0
        self._author_parts: list[str] = []
        self._date_depth = 0
        self._date_parts: list[str] = []
        self._type_depth = 0
        self._type_parts: list[str] = []
        self._field_title_depth = 0
        self._field_title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key.lower(): value or "" for key, value in attrs}
        name = tag.lower()
        classes = set(attr.get("class", "").split())
        if self._author_depth:
            self._author_depth += 1
        if self._date_depth:
            self._date_depth += 1
        if self._type_depth:
            self._type_depth += 1
        if self._field_title_depth:
            self._field_title_depth += 1
        if "article-body" in classes:
            self._in_body = True
        if name == "title":
            self._in_title = True
            self._title_parts = []
        elif name == "meta":
            content = " ".join(attr.get("content", "").split())
            key = attr.get("name", "").lower() or attr.get("property", "").lower()
            if key and content:
                self.metas.append((key, content))
        elif self._in_body:
            return
        elif "article-author" in classes and self._author_depth == 0:
            self._author_depth = 1
            self._author_parts = []
        elif "article-date" in classes and self._date_depth == 0:
            self._date_depth = 1
            self._date_parts = []
        elif "field-article-type" in classes and self._type_depth == 0:
            self._type_depth = 1
            self._type_parts = []
        elif "field-name-field-pelago-title" in classes and self._field_title_depth == 0:
            self._field_title_depth = 1
            self._field_title_parts = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "title" and self._in_title:
            self.title = " ".join("".join(self._title_parts).split())
            self._in_title = False
        if self._author_depth:
            self._author_depth -= 1
            if self._author_depth == 0:
                author = " ".join("".join(self._author_parts).split())
                if author and author.casefold() != "by":
                    self.authors.append(author)
                self._author_parts = []
        if self._date_depth:
            self._date_depth -= 1
            if self._date_depth == 0:
                self.article_date = " ".join("".join(self._date_parts).split())
                self._date_parts = []
        if self._type_depth:
            self._type_depth -= 1
            if self._type_depth == 0:
                self.article_type = " ".join("".join(self._type_parts).split())
                self._type_parts = []
        if self._field_title_depth:
            self._field_title_depth -= 1
            if self._field_title_depth == 0:
                self.field_title = " ".join("".join(self._field_title_parts).split())
                self._field_title_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._in_body:
            return
        if self._author_depth:
            self._author_parts.append(data)
        if self._date_depth:
            self._date_parts.append(data)
        if self._type_depth:
            self._type_parts.append(data)
        if self._field_title_depth:
            self._field_title_parts.append(data)


def _self_check() -> None:
    rules = parse_robots(
        "User-agent: *\nCrawl-delay: 10\nDisallow: /cgi/\nDisallow: /search/\nDisallow: /i/pdf/\n"
        "Sitemap: https://www.icr.org/sitemap.xml\n"
    )
    if rules.delay_s != 10.0 or len(rules.sitemaps) != 1:
        raise RuntimeError("robots self-check failed on crawl-delay")
    if path_allowed("https://crsq.creationresearch.org/cgi/export/eprint/1", rules):
        raise RuntimeError("robots self-check allowed /cgi/")
    if path_allowed("https://www.icr.org/i/pdf/imp/imp-376.pdf", rules):
        raise RuntimeError("robots self-check allowed a PDF")
    if path_allowed("https://www.icr.org/search/", rules):
        raise RuntimeError("robots self-check allowed search")
    if not path_allowed("https://www.icr.org/article/example/", rules):
        raise RuntimeError("robots self-check blocked an article")
    if not path_allowed("https://crsq.creationresearch.org/id/eprint/110/", rules):
        raise RuntimeError("robots self-check blocked an eprint")
    slow = parse_robots("User-agent: *\nCrawl-delay: 0.2\n")
    if slow.delay_s != MIN_DELAY_S:
        raise RuntimeError("robots self-check dropped the 1.5s floor")
    icr_html = """
    <html><head>
    <title>Sample Measurement | The Institute for Creation Research</title>
    <meta property="og:title" content="Sample Measurement | The Institute for Creation Research" />
    </head><body>
    <span class="field-article-type"><a href="/article-type/impact">IMPACT</a></span>
    <div class="field-name-field-pelago-title"><div class="field-item">Sample Measurement</div></div>
    <span class="byline">BY</span>
    <span class="article-author"><a href="/author/sample">SAMPLE AUTHOR</a></span>
    <div class="article-date">FRIDAY, OCTOBER 01, 2004</div>
    <div class="article-body"><p>THIS BODY MUST NOT BE STORED</p></div>
    </body></html>
    """
    icr = extract_metadata(icr_html, f"{ICR_ORIGIN}/article/sample-measurement/", "icr")
    if (
        icr is None
        or icr["title"] != "Sample Measurement"
        or icr["author"] != "SAMPLE AUTHOR"
        or icr["publish_date"] != "2004-10-01"
        or icr["category"] != "impact"
        or icr["source"] != "icr"
        or icr["meta_description"] != ""
        or "MUST NOT BE STORED" in " ".join(icr.values())
    ):
        raise RuntimeError("ICR metadata self-check failed")
    crsq_html = """
    <html><head>
    <title>Classic Trees - Creation Research Society Quarterly</title>
    <meta name="DC.title" content="Classic Trees" />
    <meta name="DC.creator" content="Coffin, Harold G." />
    <meta name="DC.creator" content="Sample, Second" />
    <meta name="eprints.date" content="1969-07" />
    <meta name="eprints.datestamp" content="2025-03-18 21:39:21" />
    <meta name="DC.subject" content="QE760.7 Polystrate Fossils" />
    <meta name="DC.description" content="A short repository description." />
    </head><body><p>THIS BODY MUST NOT BE STORED</p></body></html>
    """
    crsq = extract_metadata(crsq_html, f"{CRSQ_ORIGIN}/id/eprint/110/", "crsq")
    if (
        crsq is None
        or crsq["title"] != "Classic Trees"
        or crsq["author"] != "Coffin, Harold G.; Sample, Second"
        or crsq["publish_date"] != "1969-07"
        or crsq["category"] != "qe760-7-polystrate-fossils"
        or crsq["meta_description"] != "A short repository description."
        or "MUST NOT BE STORED" in " ".join(crsq.values())
        or "2025-03-18" in crsq["publish_date"]
    ):
        raise RuntimeError("CRSQ metadata self-check failed")
    if not is_icr_article(normalize_url("http://www.icr.org/article/Example//")):
        raise RuntimeError("ICR article URL self-check failed")
    if is_crsq_article(f"{CRSQ_ORIGIN}/cgi/export/eprint/110/"):
        raise RuntimeError("CRSQ cgi URL was treated as an article")
    dash = "Star Wars \u2013 title"
    if _decode(dash.encode("utf-8"), "text/html; charset=iso-8859-1") != dash:
        raise RuntimeError("UTF-8 body labeled Latin-1 was not decoded as UTF-8")
    latin = "Star Wars \u2013 title"
    if _decode(latin.encode("cp1252"), "text/html; charset=windows-1252") != latin:
        raise RuntimeError("Windows-1252 body was not decoded from its declared charset")
    garbled = "Star Wars \u2013 Far".encode("utf-8").decode("cp1252")
    if _clean(garbled) != "Star Wars \u2013 Far":
        raise RuntimeError("mojibake title was not repaired")
    if _clean("Research\u2014Part") != "Research\u2014Part":
        raise RuntimeError("a real em dash was rewritten")
    if _http_is_transient(404) or _http_is_transient(410) or not _http_is_transient(503) or not _http_is_transient(429):
        raise RuntimeError("HTTP retry self-check failed")
    if _active_sources("crsq") != ("crsq",) or _active_sources("icr") != ("icr",):
        raise RuntimeError("active source self-check failed")
    dead = FetchError("https://crsq.creationresearch.org/id/eprint/1/", 404, "HTTP error")
    if dead.transient or dead.sidecar_status() != "HTTP 404":
        raise RuntimeError("permanent HTTP sidecar self-check failed")
    flaky = FetchError("https://crsq.creationresearch.org/id/eprint/1/", None, "network error: TimeoutError: timed out", transient=True)
    if not flaky.transient or "\n" in flaky.sidecar_status():
        raise RuntimeError("transient network sidecar self-check failed")

    def _boom(_parser: _MetaParser, _html: str) -> None:
        raise ValueError("bad tag\nsecond line")

    salvaged = _read_markup(
        "<title>Salvage &amp; Title</title><meta name=\"DC.creator\" content=\"Salvage, A.\">",
        _boom,
    )
    if salvaged.title != "Salvage & Title" or salvaged.metas != [("dc.creator", "Salvage, A.")]:
        raise RuntimeError("parser salvage self-check failed")
    try:
        _read_markup("<div>no title and no meta", _boom)
    except ParseError as exc:
        if "\n" in str(exc) or "bad tag" not in str(exc):
            raise RuntimeError("parse error was not a single line") from exc
    else:
        raise RuntimeError("a page with no title or meta did not raise ParseError")
    try:
        _xml_locs("<html>not xml", "https://crsq.creationresearch.org/sitemap.xml")
    except FetchError as exc:
        if exc.transient or "sitemap XML parse error" not in exc.message:
            raise RuntimeError("sitemap parse self-check failed") from exc
    else:
        raise RuntimeError("broken sitemap XML did not fail")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "stage3a_icr.tsv"
        path.write_bytes(b"header\n")
        indexed = {"https://www.icr.org/article/a/": IndexRow(url="https://www.icr.org/article/a/")}
        _mark_complete(path, ["https://www.icr.org/article/a/"], indexed, 0)
        done = Path(str(path) + ".done")
        if done.read_bytes() != b"complete rows=1\n":
            raise RuntimeError("done marker self-check failed")
        _mark_complete(path, ["https://www.icr.org/article/a/", "https://www.icr.org/article/b/"], indexed, 0)
        if done.exists():
            raise RuntimeError("done marker remained while URLs were still pending")
        failed_url = "https://www.icr.org/article/b/"
        _mark_complete(path, ["https://www.icr.org/article/a/", failed_url], indexed, 0, {failed_url})
        if done.read_bytes() != b"complete rows=1 failed=1\n":
            raise RuntimeError("done marker did not accept a permanent failure")
        _mark_complete(path, ["https://www.icr.org/article/a/"], indexed, 1)
        if done.exists():
            raise RuntimeError("done marker remained after a transient failure")
        fail_path = Path(tmp) / "stage3b_failed.tsv"
        known: dict[str, str] = {}
        sample = "https://crsq.creationresearch.org/id/eprint/1/"
        _record_failure(fail_path, known, sample, "HTTP 410")
        _record_failure(fail_path, known, sample, "HTTP 404")
        reread = _read_failed(fail_path)
        if reread != {sample: "HTTP 410"} or fail_path.read_bytes().count(b"\n") != 2:
            raise RuntimeError("failure sidecar self-check failed")


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Polite ICR and CRSQ metadata index.")
    parser.add_argument("--source", choices=("icr", "crsq", "all"), required=True)
    parser.add_argument("--limit", type=int, default=None, help="New pages to fetch this run.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sample order seed. Default 20261230.")
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Directory under db/temp/ for stage3a_icr.tsv and stage3b_crsq.tsv.",
    )
    return parser.parse_args()


def _resolve_out_dir(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    temp = (ROOT / "db" / "temp").resolve()
    resolved = path.resolve()
    if resolved != temp and temp not in resolved.parents:
        raise ValueError(f"out-dir must stay under {temp}")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _locs_from_sitemap(client: PoliteClient, body: str, host: str) -> list[str]:
    if _looks_like_html(body):
        raise FetchError(f"https://{host}/sitemap.xml", None, "sitemap returned HTML")
    kind, locs = _xml_locs(body, f"https://{host}/sitemap.xml")
    if kind != "index":
        return locs
    found: list[str] = []
    for child in locs:
        if _host(child) != host:
            continue
        child_body = client.get_text(child, kind="sitemap")
        _kind, child_locs = _xml_locs(child_body, child)
        found.extend(child_locs)
    return found


def _mark_complete(
    path: Path,
    discovered: Sequence[str],
    indexed: dict[str, IndexRow],
    transient_failures: int,
    failed: set[str] | None = None,
) -> None:
    """Write path.done when every discovered URL is indexed or permanently failed."""
    failed_urls = failed or set()
    done = Path(str(path) + ".done")
    pending = [url for url in discovered if url not in indexed and url not in failed_urls]
    if transient_failures == 0 and discovered and not pending:
        extra = f" failed={len(failed_urls)}" if failed_urls else ""
        done.write_bytes(f"complete rows={len(indexed)}{extra}\n".encode())
        print(f"[harvest] wrote {done.name}")
        return
    if done.exists():
        done.unlink()


def _read_existing(path: Path) -> dict[str, IndexRow]:
    if not path.exists() or path.stat().st_size == 0:
        return {}
    raw = path.read_bytes()
    if b"\r" in raw:
        raise SystemExit(f"[harvest] {path.name} must be LF-only")
    found: dict[str, IndexRow] = {}
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise SystemExit(f"[harvest] {path.name} header does not match the metadata columns")
    for raw_row in reader:
        url = (raw_row.get("url") or "").strip()
        if url == "":
            continue
        row = IndexRow()
        for key in COLUMNS:
            row[key] = _clean(raw_row.get(key) or "")
        found[row["url"]] = row
    return found


def _active_sources(source: str) -> tuple[SourceName, ...]:
    """The files this run may open. A CRSQ run does not touch the ICR TSV."""
    if source == "all":
        return ("icr", "crsq")
    if source == "icr":
        return ("icr",)
    return ("crsq",)


def _read_failed(path: Path) -> dict[str, str]:
    """Permanent failures already recorded. The key is the URL."""
    if not path.exists() or path.stat().st_size == 0:
        return {}
    raw = path.read_bytes()
    if b"\r" in raw:
        raise SystemExit(f"[harvest] {path.name} must be LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != FAILED_COLUMNS:
        raise SystemExit(f"[harvest] {path.name} header does not match the failure columns")
    found: dict[str, str] = {}
    for raw_row in reader:
        url = (raw_row.get("url") or "").strip()
        if url == "":
            continue
        found[url] = _one_line(raw_row.get("status_or_error") or "")
    return found


def _record_failure(path: Path, known: dict[str, str], url: str, status: str) -> None:
    """Append one permanent failure. A URL already in the sidecar is left as it is."""
    status_cell = _one_line(status)[:300]
    if url in known:
        return
    _append_failure(path, url, status_cell, write_header=not path.exists() or path.stat().st_size == 0)
    known[url] = status_cell


def _append_failure(path: Path, url: str, status: str, *, write_header: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        if write_header:
            writer.writerow(FAILED_COLUMNS)
        writer.writerow([url, status, stamp])
        handle.flush()


def _read_markup(html: str, feed: Callable[[_MetaParser, str], None] | None = None) -> _MetaParser:
    """Parse metadata. A parser exception falls back to title and meta tags."""
    parser = _MetaParser()
    try:
        if feed is None:
            parser.feed(html)
            parser.close()
        else:
            feed(parser, html)
    except Exception as exc:
        salvaged = _salvage_meta(html)
        if salvaged is None:
            detail = _one_line(str(exc)) or type(exc).__name__
            raise ParseError(detail) from exc
        return salvaged
    return parser


def _salvage_meta(html: str) -> _MetaParser | None:
    """Read a title and meta tags when the HTML parser cannot finish the page."""
    parser = _MetaParser()
    title_match = _TITLE_TAG.search(html)
    if title_match is not None:
        parser.title = " ".join(unescape(title_match.group(1)).split())
    for match in _META_TAG.finditer(html):
        if match.group(1):
            key, content = match.group(1), match.group(2)
        else:
            content, key = match.group(3) or "", match.group(4) or ""
        key = key.strip().lower()
        content = " ".join(unescape(content).split())
        if key and content:
            parser.metas.append((key, content))
    if parser.title == "" and not parser.metas:
        return None
    return parser


def _http_is_transient(status: int) -> bool:
    """404 and 410 stay failed. 408, 429, and 5xx are retried."""
    if status in _TRANSIENT_HTTP:
        return True
    return status >= 500


def _reason_text(reason: object) -> str:
    if reason is None:
        return "unknown"
    text = _one_line(str(reason))
    name = type(reason).__name__
    if text == "":
        return name
    return f"{name}: {text}"[:180]


def _one_line(value: str) -> str:
    return " ".join(value.replace("\x00", " ").split())


def _append_row(path: Path, row: IndexRow, *, write_header: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        if write_header:
            writer.writerow(COLUMNS)
        writer.writerow([row[key] for key in COLUMNS])
        handle.flush()


def _request(url: str, limit: int) -> tuple[str, str, str]:
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xml,text/plain;q=0.9"})
    try:
        with urlopen(request, timeout=TIMEOUT_S) as resp:
            status = getattr(resp, "status", 200)
            if isinstance(status, int) and status >= 400:
                raise FetchError(url, status, "HTTP error", transient=_http_is_transient(status))
            content_type = resp.headers.get("Content-Type", "")
            if not isinstance(content_type, str):
                content_type = ""
            final = resp.geturl()
            final_url = final if isinstance(final, str) else url
            raw = _read_capped(resp, limit, url)
    except HTTPError as exc:
        code = exc.code if isinstance(exc.code, int) else 0
        exc.close()
        raise FetchError(url, code, "HTTP error", transient=_http_is_transient(code)) from exc
    except URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            raise FetchError(url, None, "timeout", transient=True) from exc
        raise FetchError(url, None, f"network error: {_reason_text(reason)}", transient=True) from exc
    except TimeoutError as exc:
        raise FetchError(url, None, "timeout", transient=True) from exc
    except (http.client.HTTPException, OSError) as exc:
        detail = _reason_text(exc)
        raise FetchError(url, None, f"network error: {detail}", transient=True) from exc
    return _decode(raw, content_type), final_url, content_type


def _read_capped(resp: object, limit: int, url: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    read = getattr(resp, "read", None)
    if not callable(read):
        raise FetchError(url, None, "response was not readable")
    while True:
        block = read(65536)
        if not isinstance(block, bytes):
            raise FetchError(url, None, "response was not bytes")
        if block == b"":
            break
        total += len(block)
        if total > limit:
            raise FetchError(url, None, "response exceeds the metadata size cap")
        chunks.append(block)
    return b"".join(chunks)


def _decode(raw: bytes, content_type: str) -> str:
    """Prefer UTF-8 when the bytes are valid UTF-8.

    Some pages label a UTF-8 body as ISO-8859-1. Decoding those bytes as
    Latin-1 stores a mojibake title. A body that is not valid UTF-8 still
    uses the charset declared by the response.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    match = _CHARSET.search(content_type)
    charset = match.group(1) if match else "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _xml_locs(text: str, url: str) -> tuple[str, list[str]]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        detail = _one_line(str(exc))[:180]
        raise FetchError(url, None, f"sitemap XML parse error: {detail}") from exc
    kind = "index" if root.tag.endswith("sitemapindex") else "urlset"
    locs = [element.text.strip() for element in root.iter() if element.tag.endswith("loc") and element.text]
    return kind, locs


def _meta_all(pairs: Sequence[tuple[str, str]], key: str) -> list[str]:
    return [content for name, content in pairs if name == key and content.strip()]


def _meta_first(pairs: Sequence[tuple[str, str]], key: str) -> str:
    found = _meta_all(pairs, key)
    return found[0] if found else ""


def _normalize_date(raw: str) -> str:
    text = " ".join(raw.split())
    if text == "":
        return ""
    iso = _ISO_PREFIX.fullmatch(text)
    if iso is not None:
        year, month, day = iso.group(1), iso.group(2), iso.group(3)
        if day:
            return f"{year}-{month}-{day}"
        if month:
            return f"{year}-{month}"
        return year
    written = re.fullmatch(r"(?:[A-Za-z]+,\s+)?([A-Za-z]+)\.?\s+(\d{1,2}),\s+(\d{4})", text)
    if written is None:
        return ""
    month_no = _MONTHS.get(written.group(1).casefold())
    if month_no is None:
        return ""
    day_no = int(written.group(2))
    if day_no < 1 or day_no > 31:
        return ""
    return f"{written.group(3)}-{month_no:02d}-{day_no:02d}"


def _slug_piece(value: str) -> str:
    parts: list[str] = []
    current: list[str] = []
    for char in value.casefold():
        if char.isalnum():
            current.append(char)
        elif current:
            parts.append("".join(current))
            current = []
    if current:
        parts.append("".join(current))
    slug = "-".join(parts)
    return slug[:60].strip("-")


def _strip_site_suffix(title: str) -> str:
    for suffix in (" | The Institute for Creation Research", " - Creation Research Society Quarterly"):
        if title.endswith(suffix):
            return title[: -len(suffix)].strip()
    return title.strip()


def is_icr_article(url: str) -> bool:
    if _host(url) != "icr.org":
        return False
    parts = [part for part in urlparse(url).path.split("/") if part]
    if len(parts) != 2 or parts[0].casefold() != "article":
        return False
    return not _has_file_ext(urlparse(url).path)


def is_crsq_article(url: str) -> bool:
    if _host(url) != "crsq.creationresearch.org":
        return False
    return _EPRINT.fullmatch(urlparse(url).path or "") is not None


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower()
    if parsed.scheme not in ("https", "http") or host == "":
        raise ValueError(f"not an article URL: {url}")
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if not path.startswith("/"):
        path = "/" + path
    leaf = path.rstrip("/").rsplit("/", 1)[-1]
    if path != "/" and not path.endswith("/") and "." not in leaf:
        path += "/"
    return f"https://{host}{path}"


def _source_of(url: str) -> SourceName:
    if _host(url) == "icr.org":
        return "icr"
    return "crsq"


def _host(url: str) -> str:
    return urlparse(url.strip()).netloc.lower().removeprefix("www.")


def _origin(origin: str) -> str:
    parsed = urlparse(origin)
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def _accepted(raw_urls: Iterable[str], keep: Callable[[str], bool]) -> list[str]:
    """Normalize sitemap locs and keep the ones the predicate accepts."""
    found: list[str] = []
    for raw in raw_urls:
        try:
            url = normalize_url(raw)
        except ValueError:
            continue
        if keep(url):
            found.append(url)
    return _dedupe(found)


def _dedupe(urls: Iterable[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        found.append(url)
    return found


def _has_file_ext(path: str) -> bool:
    parts = [part for part in path.split("/") if part]
    if not parts or "." not in parts[-1]:
        return False
    return parts[-1].rsplit(".", 1)[-1].lower() in _FILE_EXT


def _looks_like_html(text: str) -> bool:
    head = text.lstrip()[:20].lower()
    return head.startswith("<!doctype html") or head.startswith("<html")


def _cap_for(kind: str) -> int:
    if kind == "html":
        return HTML_CAP
    if kind == "robots":
        return ROBOTS_CAP
    return SITEMAP_CAP


def _clean(value: str) -> str:
    return " ".join(_repair_mojibake(value).replace("\x00", " ").split())


def _repair_mojibake(value: str) -> str:
    """Undo a UTF-8 punctuation sequence that was stored as Windows-1252.

    A title that is already Unicode, including an em dash, does not contain
    the â/Ã pattern and is left unchanged. A mixed string that is not a
    clean round-trip is also left unchanged.
    """
    if "â" not in value and "Ã" not in value:
        return value
    try:
        repaired = value.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    return repaired


def _short(title: str) -> str:
    if len(title) <= 80:
        return title
    return title[:79] + "…"


if __name__ == "__main__":
    sys.exit(main())
