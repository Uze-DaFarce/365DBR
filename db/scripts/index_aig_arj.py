#!/usr/bin/env python3
"""Polite metadata index for Answers Research Journal and Answers in Genesis.

Stores metadata only: source, category, title, author, publish_date, url,
and meta_description. Article body text is never written. robots.txt is
read first. Requests use a descriptive User-Agent and wait at least 1.0
second. A Crawl-delay in robots.txt raises that wait.

Discovery prefers answersresearchjournal.org, then
answersingenesis.org/answers/. ARJ uses its sitemap when that file is
XML. When the sitemap is unavailable, ARJ uses the /volumes/ archives.
AiG uses the sitemap named in robots.txt and keeps paths under /answers/
that have a category and a slug.

The run is resumable. Rows already present in the TSV are not fetched
again. --limit walks a 20261229-seeded order (override with --seed) and
fetches that many new pages. With --source all, that order alternates
ARJ then AiG so both parsers are exercised.

Usage, from the monorepo root:
  python3 db/scripts/index_aig_arj.py --source all --limit 25
  python3 db/scripts/index_aig_arj.py --source arj --out db/temp/aig_arj_index.tsv
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = ROOT / "db" / "temp" / "aig_arj_index.tsv"
DEFAULT_SEED = 20261229
USER_AGENT = "MtSinai-SI-MetadataIndexer/1.0 (metadata-only; +https://mt-sin.ai/; Scriptural Intelligence vault)"
MIN_DELAY_S = 1.0
DESCRIPTION_CAP = 500
HTML_CAP = 4_000_000
SITEMAP_CAP = 12_000_000
ROBOTS_CAP = 256_000
TIMEOUT_S = 45

SourceName = Literal["arj", "aig"]
COLUMNS = ("source", "category", "title", "author", "publish_date", "url", "meta_description")

ARJ_ORIGIN = "https://answersresearchjournal.org"
AIG_ORIGIN = "https://answersingenesis.org"
_ARJ_SKIP = (
    "/volumes",
    "/about",
    "/topics",
    "/search",
    "/donate",
    "/store",
    "/call-for-papers",
    "/cdn-cgi",
    "/feeds",
)
_FILE_EXT = frozenset({"pdf", "jpg", "jpeg", "png", "gif", "zip", "xml", "mp3", "mp4", "css", "js"})
_PAPER_CARD = re.compile(
    r"""<article\b[^>]*class=["'][^"']*\bpaper-card\b[^"']*["'][^>]*>(.*?)</article>""",
    re.IGNORECASE | re.DOTALL,
)
_HREF = re.compile(r"""href=["']([^"']+)["']""", re.IGNORECASE)
_VOLUME = re.compile(r"""href=["'](/volumes/v\d+/)["']""", re.IGNORECASE)
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SLASH_DATE = re.compile(r"^(\d{4})[/-](\d{2})[/-](\d{2})$")
_CHARSET = re.compile(r"charset=([\w.-]+)", re.IGNORECASE)


class FetchError(Exception):
    """One page could not be read. The message is a status, not a body."""

    def __init__(self, url: str, status: int | None, message: str) -> None:
        super().__init__(f"{message} ({status}) {url}" if status is not None else f"{message} {url}")
        self.url = url
        self.status = status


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
            f"[index] robots {key} crawl-delay={rules.delay_s:.1f}s "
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
        print("[index] --limit must be a positive integer", file=sys.stderr)
        return 2
    try:
        out = _resolve_out(args.out)
    except ValueError as exc:
        print(f"[index] {exc}", file=sys.stderr)
        return 2

    print("[index] metadata only. Article bodies are not stored.")
    print(f"[index] seed {args.seed} source {args.source} limit {args.limit if args.limit is not None else 'none'}")
    client = PoliteClient()
    arj: list[str] = []
    aig: list[str] = []
    try:
        if args.source in ("arj", "all"):
            arj = discover_arj(client)
        if args.source in ("aig", "all"):
            aig = discover_aig(client)
    except FetchError as exc:
        print(f"[index] discovery stopped: {exc}", file=sys.stderr)
        return 1

    _print_discovered(arj, aig)
    order = build_order(arj, aig, args.seed, args.limit)
    existing = _read_existing(out)
    pending = [url for url in order if url not in existing]
    chosen = pending if args.limit is None else pending[: args.limit]
    print(f"[index] already indexed {len(existing)}; fetching {len(chosen)}")

    failures = 0
    written: list[IndexRow] = []
    for number, url in enumerate(chosen, start=1):
        source: SourceName = "arj" if urlparse(url).netloc == "answersresearchjournal.org" else "aig"
        try:
            html = client.get_text(url, kind="html")
        except FetchError as exc:
            failures += 1
            print(f"[index] {number}/{len(chosen)} FAIL {exc}", file=sys.stderr)
            continue
        row = extract_metadata(html, url, source)
        del html
        if row is None:
            print(f"[index] {number}/{len(chosen)} skip {url} (no title)")
            continue
        _append_row(out, row, write_header=not out.exists() or out.stat().st_size == 0)
        existing[row["url"]] = row
        written.append(row)
        print(f"[index] {number}/{len(chosen)} {row['source']} {row['category']} {row['publish_date']} {_short(row['title'])}")

    _print_breakdown("sample", written)
    _print_breakdown("file", list(existing.values()))
    if failures:
        print(f"[index] FAIL {failures} fetch(es); wrote {len(written)}", file=sys.stderr)
        return 1
    print(f"[index] wrote {len(written)} row(s) to {out.relative_to(ROOT)}")
    return 0


def discover_arj(client: PoliteClient) -> list[str]:
    """ARJ article URLs from the sitemap, or from /volumes/ when the sitemap is down."""
    rules = client.rules_for(ARJ_ORIGIN)
    sitemaps = [item for item in rules.sitemaps if _host(item) == "answersresearchjournal.org"]
    if not sitemaps:
        sitemaps = [f"{ARJ_ORIGIN}/sitemap.xml"]
    for sitemap in sitemaps:
        try:
            body = client.get_text(sitemap, kind="sitemap")
            found = _arj_from_sitemap(client, body)
        except FetchError as exc:
            print(f"[index] arj sitemap failed: {exc}; using /volumes/ archives")
            continue
        if found:
            print(f"[index] arj sitemap yielded {len(found)} article URLs")
            return found
        print(f"[index] arj sitemap {sitemap} had no article URLs; using /volumes/ archives")
    return _arj_from_archives(client)


def discover_aig(client: PoliteClient) -> list[str]:
    """AiG article URLs under /answers/, from the sitemap chain or urllist.txt."""
    rules = client.rules_for(AIG_ORIGIN)
    xml_maps = [item for item in rules.sitemaps if item.rstrip("/").endswith("sitemap.xml")]
    lists = [item for item in rules.sitemaps if item.rstrip("/").endswith("urllist.txt")]
    articles: list[str] = []
    raw = 0
    for sitemap in xml_maps:
        try:
            body = client.get_text(sitemap, kind="sitemap")
            kind, locs = _xml_locs(body)
        except (FetchError, ET.ParseError) as exc:
            print(f"[index] aig sitemap failed: {exc}")
            continue
        targets = locs
        if kind == "index":
            targets = []
            for child in locs:
                if _host(child) == "":
                    continue
                try:
                    child_body = client.get_text(child, kind="sitemap")
                    _kind, child_locs = _xml_locs(child_body)
                except (FetchError, ET.ParseError) as exc:
                    print(f"[index] aig child sitemap failed: {exc}")
                    continue
                targets.extend(child_locs)
        raw, articles = _collect_aig(targets)
        if articles:
            print(f"[index] aig sitemap /answers/ locs {raw}; article URLs {len(articles)}")
            return _dedupe(articles)
    for listing in lists:
        try:
            body = client.get_text(listing, kind="sitemap")
        except FetchError as exc:
            print(f"[index] aig urllist failed: {exc}")
            continue
        raw, articles = _collect_aig(body.splitlines())
        print(f"[index] aig urllist /answers/ locs {raw}; article URLs {len(articles)}")
        return _dedupe(articles)
    if not articles:
        raise FetchError(AIG_ORIGIN, None, "no permitted /answers/ article URLs")
    return _dedupe(articles)


def build_order(arj: Sequence[str], aig: Sequence[str], seed: int, limit: int | None) -> list[str]:
    """Stable ARJ-then-AiG order, or a seeded alternation when --limit is set."""
    arj_urls = sorted(set(arj))
    aig_urls = sorted(set(aig))
    if limit is None:
        return arj_urls + aig_urls
    rng = random.Random(seed)
    arj_shuffled = list(arj_urls)
    aig_shuffled = list(aig_urls)
    rng.shuffle(arj_shuffled)
    rng.shuffle(aig_shuffled)
    if not aig_shuffled:
        return arj_shuffled
    if not arj_shuffled:
        return aig_shuffled
    ordered: list[str] = []
    arj_at = 0
    aig_at = 0
    while arj_at < len(arj_shuffled) or aig_at < len(aig_shuffled):
        if arj_at < len(arj_shuffled):
            ordered.append(arj_shuffled[arj_at])
            arj_at += 1
        if aig_at < len(aig_shuffled):
            ordered.append(aig_shuffled[aig_at])
            aig_at += 1
    return ordered


def extract_metadata(html: str, fetched_url: str, source: SourceName) -> IndexRow | None:
    """Pull the seven metadata fields. The article body is not copied out."""
    parser = _MetaParser()
    parser.feed(html)
    parser.close()
    articles = _json_articles(parser.json_blobs)
    article = articles[0] if articles else {}
    title = _clean(
        _meta_first(parser.metas, "citation_title")
        or _meta_first(parser.metas, "og:title")
        or _json_str(article.get("headline"))
        or _strip_site_suffix(parser.title)
    )
    if title == "":
        return None
    authors = _meta_all(parser.metas, "citation_author") or parser.authors or _json_authors(article.get("author"))
    description = _clean(
        _meta_first(parser.metas, "description")
        or _meta_first(parser.metas, "og:description")
        or _json_str(article.get("description"))
    )
    if len(description) > DESCRIPTION_CAP:
        description = description[:DESCRIPTION_CAP].rstrip()
    published = _normalize_date(
        _meta_first(parser.metas, "citation_publication_date")
        or (parser.iso_dates[0] if parser.iso_dates else "")
        or _json_str(article.get("datePublished"))
    )
    url = _choose_url(fetched_url, parser.canonical, source)
    row = IndexRow(
        source=source,
        category=_category(url, source),
        title=title,
        author=_clean("; ".join(authors)),
        publish_date=published,
        url=url,
        meta_description=description,
    )
    for key in COLUMNS:
        if key not in row:
            return None
    return row


def parse_robots(text: str) -> RobotsRules:
    """Read the * group. Crawl-delay is at least 1.0 second."""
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
    """Collect title, meta, canonical, byline, and JSON-LD. Ignore other text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.metas: list[tuple[str, str]] = []
        self.canonical = ""
        self.authors: list[str] = []
        self.iso_dates: list[str] = []
        self.json_blobs: list[str] = []
        self._in_title = False
        self._title_parts: list[str] = []
        self._author_depth = 0
        self._author_parts: list[str] = []
        self._in_json = False
        self._json_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key.lower(): value or "" for key, value in attrs}
        name = tag.lower()
        if self._author_depth:
            self._author_depth += 1
        if name == "title":
            self._in_title = True
            self._title_parts = []
        elif name == "meta":
            content = " ".join(attr.get("content", "").split())
            key = attr.get("name", "").lower() or attr.get("property", "").lower()
            if key and content:
                self.metas.append((key, content))
        elif name == "link" and attr.get("rel", "").lower() == "canonical":
            self.canonical = attr.get("href", "").strip()
        elif name == "span" and "contribName" in attr.get("class", "").split():
            if self._author_depth == 0:
                self._author_depth = 1
                self._author_parts = []
        elif name == "span" and _ISO_DATE.fullmatch(attr.get("content", "")):
            self.iso_dates.append(attr["content"])
        elif name == "script" and attr.get("type", "").lower() == "application/ld+json":
            self._in_json = True
            self._json_parts = []

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "title" and self._in_title:
            self.title = " ".join("".join(self._title_parts).split())
            self._in_title = False
        if name == "script" and self._in_json:
            self.json_blobs.append("".join(self._json_parts))
            self._in_json = False
            self._json_parts = []
        if self._author_depth:
            self._author_depth -= 1
            if self._author_depth == 0:
                author = " ".join("".join(self._author_parts).split())
                if author:
                    self.authors.append(author)
                self._author_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        if self._author_depth:
            self._author_parts.append(data)
        if self._in_json:
            self._json_parts.append(data)


def _self_check() -> None:
    rules = parse_robots("User-agent: *\nCrawl-delay: 5\nDisallow: /search/?\nSitemap: https://example.test/sitemap.xml\n")
    if rules.delay_s != 5.0 or not path_allowed("https://answersresearchjournal.org/volumes/v1/", rules):
        raise RuntimeError("robots self-check failed on an allowed archive")
    if path_allowed("https://answersresearchjournal.org/search/?q=noah", rules):
        raise RuntimeError("robots self-check allowed a disallowed search")
    arj_html = """
    <html><head>
    <title>Sample Title | Answers Research Journal</title>
    <meta name="citation_title" content="Sample Title" />
    <meta name="citation_author" content="Jordan, Marshall" />
    <meta name="citation_author" content="Snelling, Andrew A." />
    <meta name="citation_publication_date" content="2026/05/13" />
    <meta name="description" content="A short meta description." />
    </head><body><p>This article body must not be stored.</p></body></html>
    """
    arj = extract_metadata(arj_html, f"{ARJ_ORIGIN}/noahs-flood/sample-paper/", "arj")
    if (
        arj is None
        or arj["title"] != "Sample Title"
        or arj["author"] != "Jordan, Marshall; Snelling, Andrew A."
        or arj["publish_date"] != "2026-05-13"
        or arj["category"] != "noahs-flood"
        or arj["meta_description"] != "A short meta description."
        or "must not be stored" in " ".join(arj.values())
    ):
        raise RuntimeError("ARJ metadata self-check failed")
    aig_html = """
    <html><head>
    <title>How Much of Scripture Is Inspired? | Answers in Genesis</title>
    <meta name="description" content="It is never up to us to say what the Bible contains.">
    <link rel="canonical" href="https://answersingenesis.org/answers/biblical-authority-devotional/how-much-of-scripture-is-inspired/" />
    </head><body>
    <span class="contribName">Steve Ham</span>
    <span content="2010-06-01">June 1, 2010</span>
    <p>This paragraph is the article body and must not be stored.</p>
    </body></html>
    """
    aig = extract_metadata(
        aig_html,
        f"{AIG_ORIGIN}/answers/biblical-authority-devotional/how-much-of-scripture-is-inspired/",
        "aig",
    )
    if (
        aig is None
        or aig["author"] != "Steve Ham"
        or aig["publish_date"] != "2010-06-01"
        or aig["category"] != "biblical-authority-devotional"
        or aig["source"] != "aig"
        or "article body" in " ".join(aig.values())
    ):
        raise RuntimeError("AiG metadata self-check failed")


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Polite ARJ and AiG /answers/ metadata index.")
    parser.add_argument("--source", choices=("arj", "aig", "all"), required=True)
    parser.add_argument("--limit", type=int, default=None, help="New pages to fetch this run.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="TSV path under db/temp/.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sample order seed. Default 20261229.")
    return parser.parse_args()


def _resolve_out(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    temp = (ROOT / "db" / "temp").resolve()
    resolved = path.resolve()
    if resolved != temp and temp not in resolved.parents:
        raise ValueError(f"out must stay under {temp}")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return resolved


def _arj_from_sitemap(client: PoliteClient, body: str) -> list[str]:
    if _looks_like_html(body):
        raise FetchError(f"{ARJ_ORIGIN}/sitemap.xml", None, "sitemap returned HTML")
    kind, locs = _xml_locs(body)
    targets = locs
    if kind == "index":
        targets = []
        for child in locs:
            if _host(child) != "answersresearchjournal.org":
                continue
            child_body = client.get_text(child, kind="sitemap")
            _kind, child_locs = _xml_locs(child_body)
            targets.extend(child_locs)
    found = [normalize_url(item) for item in targets if is_arj_article(normalize_url(item))]
    return _dedupe(found)


def _arj_from_archives(client: PoliteClient) -> list[str]:
    index = client.get_text(f"{ARJ_ORIGIN}/volumes/", kind="html")
    volumes = sorted(set(_VOLUME.findall(index)))
    del index
    if not volumes:
        raise FetchError(f"{ARJ_ORIGIN}/volumes/", None, "volume archive listed no volumes")
    found: list[str] = []
    for path in volumes:
        page = client.get_text(f"{ARJ_ORIGIN}{path}", kind="html")
        for card in _PAPER_CARD.findall(page):
            match = _HREF.search(card)
            if match is None:
                continue
            absolute = _abs_arj(match.group(1))
            if absolute is not None and is_arj_article(absolute):
                found.append(absolute)
        del page
    articles = _dedupe(found)
    print(f"[index] arj volume archives {len(volumes)}; article URLs {len(articles)}")
    if not articles:
        raise FetchError(f"{ARJ_ORIGIN}/volumes/", None, "volume archives listed no articles")
    return articles


def _collect_aig(urls: Iterable[str]) -> tuple[int, list[str]]:
    raw = 0
    articles: list[str] = []
    for item in urls:
        text = item.strip()
        if text == "" or not text.startswith("http"):
            continue
        if not _is_answers_prefix(text):
            continue
        raw += 1
        if is_aig_article(text):
            articles.append(normalize_url(text))
    return raw, articles


def _print_discovered(arj: Sequence[str], aig: Sequence[str]) -> None:
    print(f"[index] discovered arj={len(arj)} aig_answers_articles={len(aig)}")
    _print_breakdown("discovered-arj", [_stub("arj", url) for url in arj])
    _print_breakdown("discovered-aig", [_stub("aig", url) for url in aig])


def _stub(source: SourceName, url: str) -> IndexRow:
    return IndexRow(
        source=source,
        category=_category(url, source),
        title="",
        author="",
        publish_date="",
        url=url,
        meta_description="",
    )


def _print_breakdown(label: str, rows: Sequence[IndexRow]) -> None:
    counts: Counter[tuple[str, str]] = Counter((row["source"], row["category"]) for row in rows)
    print(f"[index] {label} rows {len(rows)}")
    for (source, category), count in sorted(counts.items()):
        print(f"[index] {label} {source} {category} {count}")


def _read_existing(path: Path) -> dict[str, IndexRow]:
    if not path.exists() or path.stat().st_size == 0:
        return {}
    found: dict[str, IndexRow] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise SystemExit(f"[index] {path} header does not match the metadata columns")
        for raw in reader:
            url = (raw.get("url") or "").strip()
            if url == "":
                continue
            row = IndexRow()
            for key in COLUMNS:
                row[key] = _clean(raw.get(key) or "")
            found[row["url"]] = row
    return found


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
                raise FetchError(url, status, "HTTP error")
            content_type = resp.headers.get("Content-Type", "")
            if not isinstance(content_type, str):
                content_type = ""
            final = resp.geturl()
            final_url = final if isinstance(final, str) else url
            raw = _read_capped(resp, limit, url)
    except HTTPError as exc:
        exc.close()
        raise FetchError(url, exc.code, "HTTP error") from exc
    except URLError as exc:
        raise FetchError(url, None, "network error") from exc
    except TimeoutError as exc:
        raise FetchError(url, None, "timeout") from exc
    return _decode(raw, content_type), final_url, content_type


def _read_capped(resp: Any, limit: int, url: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        block = resp.read(65536)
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
    match = _CHARSET.search(content_type)
    charset = match.group(1) if match else "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _xml_locs(text: str) -> tuple[str, list[str]]:
    root = ET.fromstring(text)
    kind = "index" if root.tag.endswith("sitemapindex") else "urlset"
    locs = [element.text.strip() for element in root.iter() if element.tag.endswith("loc") and element.text]
    return kind, locs


def _json_articles(blobs: Sequence[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for blob in blobs:
        try:
            parsed = json.loads(blob)
        except json.JSONDecodeError:
            continue
        found.extend(_walk_articles(parsed))
    return found


def _walk_articles(value: object) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(value, list):
        for item in value:
            found.extend(_walk_articles(item))
        return found
    if not isinstance(value, dict):
        return found
    types = value.get("@type", "")
    type_list = types if isinstance(types, list) else [types]
    names = {str(item).lower() for item in type_list}
    if names & {"article", "newsarticle", "scholarlyarticle", "blogposting"}:
        found.append(value)
    graph = value.get("@graph")
    if isinstance(graph, list):
        found.extend(_walk_articles(graph))
    return found


def _json_authors(value: object) -> list[str]:
    if isinstance(value, str):
        text = _clean(value)
        return [text] if text else []
    if isinstance(value, dict):
        return _json_authors(value.get("name"))
    if isinstance(value, list):
        names: list[str] = []
        for item in value:
            names.extend(_json_authors(item))
        return names
    return []


def _json_str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _meta_all(pairs: Sequence[tuple[str, str]], key: str) -> list[str]:
    return [content for name, content in pairs if name == key and content.strip()]


def _meta_first(pairs: Sequence[tuple[str, str]], key: str) -> str:
    found = _meta_all(pairs, key)
    return found[0] if found else ""


def _normalize_date(raw: str) -> str:
    text = " ".join(raw.split())
    if text == "":
        return ""
    match = _SLASH_DATE.fullmatch(text)
    if match is not None:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    iso = _ISO_DATE.search(text)
    if iso is not None and (text == iso.group(0) or text.startswith(iso.group(0))):
        return iso.group(0)
    head = ",".join(text.split(",")[:2]).strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return time.strftime("%Y-%m-%d", time.strptime(head, fmt))
        except ValueError:
            continue
    return ""


def _choose_url(fetched: str, canonical: str, source: SourceName) -> str:
    fetched_url = normalize_url(fetched)
    if canonical.strip() == "":
        return fetched_url
    try:
        canon = normalize_url(canonical)
    except ValueError:
        return fetched_url
    if _host(canon) != _host(fetched_url):
        return fetched_url
    if source == "aig" and not urlparse(canon).path.startswith("/answers/"):
        return fetched_url
    if source == "arj" and not is_arj_article(canon):
        return fetched_url
    return canon


def _category(url: str, source: SourceName) -> str:
    parts = [part for part in urlparse(url).path.split("/") if part]
    if source == "aig":
        if len(parts) >= 2 and parts[0] == "answers":
            return parts[1]
        return "answers"
    if len(parts) >= 2:
        return parts[0]
    return "general"


def is_arj_article(url: str) -> bool:
    parsed = urlparse(url)
    if _host(url) != "answersresearchjournal.org":
        return False
    path = parsed.path or "/"
    if path in ("", "/"):
        return False
    for prefix in _ARJ_SKIP:
        if path == prefix or path.startswith(prefix + "/"):
            return False
    return not _has_file_ext(path)


def is_aig_article(url: str) -> bool:
    if not _is_answers_prefix(url):
        return False
    parts = [part for part in urlparse(url).path.split("/") if part]
    if len(parts) < 3:
        return False
    return not _has_file_ext(urlparse(url).path)


def _is_answers_prefix(url: str) -> bool:
    parsed = urlparse(url.strip())
    return _host(url) == "answersingenesis.org" and (parsed.path == "/answers" or parsed.path.startswith("/answers/"))


def _has_file_ext(path: str) -> bool:
    parts = [part for part in path.split("/") if part]
    if not parts or "." not in parts[-1]:
        return False
    return parts[-1].rsplit(".", 1)[-1].lower() in _FILE_EXT


def normalize_url(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.netloc.lower().removeprefix("www.")
    if parsed.scheme not in ("https", "http") or host == "":
        raise ValueError(f"not an article URL: {url}")
    path = parsed.path or "/"
    if not path.startswith("/"):
        path = "/" + path
    leaf = path.rstrip("/").rsplit("/", 1)[-1]
    if path != "/" and not path.endswith("/") and "." not in leaf:
        path += "/"
    return f"https://{host}{path}"


def _abs_arj(href: str) -> str | None:
    if href.startswith("/"):
        return normalize_url(ARJ_ORIGIN + href)
    host = _host(href)
    if host == "answersresearchjournal.org":
        return normalize_url(href)
    return None


def _host(url: str) -> str:
    return urlparse(url.strip()).netloc.lower().removeprefix("www.")


def _origin(origin: str) -> str:
    parsed = urlparse(origin)
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def _dedupe(urls: Iterable[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        found.append(url)
    return found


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
    return " ".join(value.replace("\x00", " ").split())


def _strip_site_suffix(title: str) -> str:
    for suffix in (" | Answers Research Journal", " | Answers in Genesis"):
        if title.endswith(suffix):
            return title[: -len(suffix)].strip()
    return title.strip()


def _short(title: str) -> str:
    if len(title) <= 80:
        return title
    return title[:79] + "…"


if __name__ == "__main__":
    sys.exit(main())
