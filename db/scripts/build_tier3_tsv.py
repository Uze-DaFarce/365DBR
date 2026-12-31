#!/usr/bin/env python3
"""Compile db/data/tier3_verified_wisdom.tsv from triaged commentary metadata.

Sources, read only:
  db/temp/aig_arj_index.tsv classified by triage_aig_arj (tier3_4_commentary)
  db/temp/tier2_harvest/stage3b_crsq.tsv classified by triage_crsq
      (the tier3_4_commentary rows)
  db/temp/crsq_skipped_commentary.tsv
  db/temp/icr_skipped_commentary.tsv

Article bodies are never fetched and never written. summary_meta is the
harvested meta description, a harvest skip note, or a one-line metadata
stub. Rows are deduplicated by normalized URL and slug. referenced_verses
are verse ids found in the title or summary and present in verses.
An empty list is allowed.

This script does not open db/temp/tier2_harvest/stage3a_icr.tsv.

Usage, from the monorepo root:
  python3 db/scripts/build_tier3_tsv.py
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import re
import sys
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import LiteralString, cast

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.tier3 import tier3_content_sha256  # noqa: E402

OUT_PATH = ROOT / "db" / "data" / "tier3_verified_wisdom.tsv"
AIG_INDEX = ROOT / "db" / "temp" / "aig_arj_index.tsv"
CRSQ_HARVEST = ROOT / "db" / "temp" / "tier2_harvest" / "stage3b_crsq.tsv"
CRSQ_SKIPPED = ROOT / "db" / "temp" / "crsq_skipped_commentary.tsv"
ICR_SKIPPED = ROOT / "db" / "temp" / "icr_skipped_commentary.tsv"
TIER3 = "tier3_4_commentary"
CRSQ_TIER3_COUNT = 1209
_ORG = {"aig": "AiG", "arj": "ARJ", "crsq": "CRSQ", "icr": "ICR"}
_PREFIX = {"AiG": "aig", "ARJ": "arj", "CRSQ": "crsq", "ICR": "icr"}
_HOST_ORG = {
    "answersingenesis.org": "AiG",
    "answersresearchjournal.org": "ARJ",
    "crsq.creationresearch.org": "CRSQ",
    "icr.org": "ICR",
}
_TSV_FIELDS = (
    "slug",
    "source_org",
    "title",
    "author",
    "publish_date",
    "url",
    "summary_meta",
    "topic_tags",
    "referenced_verses",
    "verification_status",
    "content_sha256",
)
_BOOKS_SQL: LiteralString = "SELECT code, order_canonical FROM books"
_VERSES_SQL: LiteralString = "SELECT id FROM verses WHERE id = ANY(%s)"
_OSIS = re.compile(r"\b([1-3][A-Z]{2}|[A-Z]{3})\.(\d+)\.(\d+)\b")
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_TAG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

_PAIRS: tuple[tuple[str, str], ...] = (
    ("genesis", "GEN"),
    ("gen", "GEN"),
    ("exodus", "EXO"),
    ("exod", "EXO"),
    ("exo", "EXO"),
    ("ex", "EXO"),
    ("leviticus", "LEV"),
    ("lev", "LEV"),
    ("numbers", "NUM"),
    ("num", "NUM"),
    ("deuteronomy", "DEU"),
    ("deut", "DEU"),
    ("deu", "DEU"),
    ("joshua", "JOS"),
    ("josh", "JOS"),
    ("jos", "JOS"),
    ("judges", "JDG"),
    ("judg", "JDG"),
    ("jdg", "JDG"),
    ("ruth", "RUT"),
    ("1 samuel", "1SA"),
    ("1 sam", "1SA"),
    ("1sam", "1SA"),
    ("2 samuel", "2SA"),
    ("2 sam", "2SA"),
    ("2sam", "2SA"),
    ("1 kings", "1KI"),
    ("1 kgs", "1KI"),
    ("1 ki", "1KI"),
    ("2 kings", "2KI"),
    ("2 kgs", "2KI"),
    ("2 ki", "2KI"),
    ("1 chronicles", "1CH"),
    ("1 chron", "1CH"),
    ("1 chr", "1CH"),
    ("2 chronicles", "2CH"),
    ("2 chron", "2CH"),
    ("2 chr", "2CH"),
    ("ezra", "EZR"),
    ("nehemiah", "NEH"),
    ("neh", "NEH"),
    ("esther", "EST"),
    ("esth", "EST"),
    ("est", "EST"),
    ("job", "JOB"),
    ("psalms", "PSA"),
    ("psalm", "PSA"),
    ("psa", "PSA"),
    ("ps", "PSA"),
    ("proverbs", "PRO"),
    ("proverb", "PRO"),
    ("prov", "PRO"),
    ("ecclesiastes", "ECC"),
    ("eccl", "ECC"),
    ("ecc", "ECC"),
    ("song of solomon", "SNG"),
    ("song of songs", "SNG"),
    ("isaiah", "ISA"),
    ("isa", "ISA"),
    ("jeremiah", "JER"),
    ("jer", "JER"),
    ("lamentations", "LAM"),
    ("lam", "LAM"),
    ("ezekiel", "EZK"),
    ("ezek", "EZK"),
    ("ezk", "EZK"),
    ("daniel", "DAN"),
    ("dan", "DAN"),
    ("hosea", "HOS"),
    ("hos", "HOS"),
    ("joel", "JOL"),
    ("amos", "AMO"),
    ("obadiah", "OBA"),
    ("obad", "OBA"),
    ("jonah", "JON"),
    ("jon", "JON"),
    ("micah", "MIC"),
    ("mic", "MIC"),
    ("nahum", "NAM"),
    ("nah", "NAM"),
    ("habakkuk", "HAB"),
    ("hab", "HAB"),
    ("zephaniah", "ZEP"),
    ("zeph", "ZEP"),
    ("zep", "ZEP"),
    ("haggai", "HAG"),
    ("hag", "HAG"),
    ("zechariah", "ZEC"),
    ("zech", "ZEC"),
    ("zec", "ZEC"),
    ("malachi", "MAL"),
    ("mal", "MAL"),
    ("matthew", "MAT"),
    ("matt", "MAT"),
    ("mt", "MAT"),
    ("mark", "MRK"),
    ("mrk", "MRK"),
    ("mk", "MRK"),
    ("luke", "LUK"),
    ("luk", "LUK"),
    ("lk", "LUK"),
    ("john", "JHN"),
    ("jhn", "JHN"),
    ("jn", "JHN"),
    ("acts", "ACT"),
    ("romans", "ROM"),
    ("rom", "ROM"),
    ("1 corinthians", "1CO"),
    ("1 cor", "1CO"),
    ("2 corinthians", "2CO"),
    ("2 cor", "2CO"),
    ("galatians", "GAL"),
    ("gal", "GAL"),
    ("ephesians", "EPH"),
    ("eph", "EPH"),
    ("philippians", "PHP"),
    ("phil", "PHP"),
    ("php", "PHP"),
    ("colossians", "COL"),
    ("col", "COL"),
    ("1 thessalonians", "1TH"),
    ("1 thess", "1TH"),
    ("2 thessalonians", "2TH"),
    ("2 thess", "2TH"),
    ("1 timothy", "1TI"),
    ("1 tim", "1TI"),
    ("2 timothy", "2TI"),
    ("2 tim", "2TI"),
    ("titus", "TIT"),
    ("tit", "TIT"),
    ("philemon", "PHM"),
    ("phlm", "PHM"),
    ("phm", "PHM"),
    ("hebrews", "HEB"),
    ("heb", "HEB"),
    ("james", "JAS"),
    ("jas", "JAS"),
    ("1 peter", "1PE"),
    ("1 pet", "1PE"),
    ("2 peter", "2PE"),
    ("2 pet", "2PE"),
    ("1 john", "1JN"),
    ("1 jn", "1JN"),
    ("2 john", "2JN"),
    ("2 jn", "2JN"),
    ("3 john", "3JN"),
    ("3 jn", "3JN"),
    ("jude", "JUD"),
    ("revelation", "REV"),
    ("rev", "REV"),
)
_ALIASES = {name: code for name, code in _PAIRS}
_PROSE = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(re.escape(name) for name in sorted(_ALIASES, key=len, reverse=True))
    + r")\.?\s+(\d+)\s*:\s*(\d+)(?:\s*[-\u2013\u2014]\s*(\d+)(?!\s*:))?",
    re.IGNORECASE,
)


@dataclass
class _Draft:
    source_org: str
    title: str
    author: str | None
    publish_date: str | None
    url: str
    summary_meta: str
    topic_tags: tuple[str, ...]
    summary_is_meta: bool
    referenced_verses: tuple[str, ...] = ()
    slug: str = ""
    verification_status: str = "triaged"
    content_sha256: str = ""


def main() -> int:
    try:
        _self_check()
        rows = compile_rows()
        _write(OUT_PATH, rows)
    except ValueError as exc:
        print(f"[tier3] {exc}", file=sys.stderr)
        return 1
    anchored = sum(1 for row in rows if row.referenced_verses)
    print(f"[tier3] wrote {len(rows)} rows to {OUT_PATH.relative_to(ROOT)}")
    print(f"[tier3] anchored {anchored} unanchored {len(rows) - anchored}")
    for org in ("AiG", "ARJ", "CRSQ", "ICR"):
        pool = [row for row in rows if row.source_org == org]
        org_anchored = sum(1 for row in pool if row.referenced_verses)
        print(f"[tier3] {org} {len(pool)} anchored {org_anchored} unanchored {len(pool) - org_anchored}")
    return 0


def compile_rows() -> tuple[_Draft, ...]:
    """Return deduplicated, verse-checked, hashed rows sorted by slug."""
    aig = _aig_rows()
    crsq = _crsq_tier3_rows()
    skipped = _crsq_skipped_rows()
    icr = _icr_rows()
    if len(crsq) != CRSQ_TIER3_COUNT:
        raise ValueError(f"expected {CRSQ_TIER3_COUNT} CRSQ tier3 rows, found {len(crsq)}")
    merged, dropped = _dedupe((*aig, *crsq, *skipped, *icr))
    print(
        "[tier3] sources "
        f"AiG/ARJ {len(aig)} CRSQ-tier3 {len(crsq)} CRSQ-skipped {len(skipped)} "
        f"ICR {len(icr)} deduped {dropped}"
    )
    _attach_verses(merged)
    _assign_slugs(merged)
    for row in merged:
        row.content_sha256 = tier3_content_sha256(
            slug=row.slug,
            source_org=row.source_org,
            title=row.title,
            author=row.author,
            publish_date=row.publish_date,
            url=row.url,
            summary_meta=row.summary_meta,
            topic_tags=row.topic_tags,
            referenced_verses=row.referenced_verses,
            verification_status=row.verification_status,
        )
    merged.sort(key=lambda item: item.slug)
    slugs = [row.slug for row in merged]
    if len(slugs) != len(set(slugs)):
        raise ValueError("slug collision survived assignment")
    urls = [row.url for row in merged]
    if len(urls) != len(set(urls)):
        raise ValueError("url collision survived dedupe")
    return tuple(merged)


def extract_verse_ids(text: str) -> tuple[str, ...]:
    """Verse ids named in text, in order. Ranges stay inside one chapter."""
    folded = " ".join(text.split())
    found: list[str] = []
    seen: set[str] = set()

    def add(verse_id: str) -> None:
        if verse_id in seen:
            return
        seen.add(verse_id)
        found.append(verse_id)

    for match in _OSIS.finditer(folded):
        add(f"{match.group(1)}.{int(match.group(2))}.{int(match.group(3))}")
    for match in _PROSE.finditer(folded):
        name = match.group(1).lower()
        book = _ALIASES.get(name)
        if book is None:
            continue
        chapter = int(match.group(2))
        start = int(match.group(3))
        end_raw = match.group(4)
        if end_raw is None:
            verses: tuple[int, ...] = (start,)
        else:
            end = int(end_raw)
            if end < start or end - start > 30:
                verses = (start,)
            else:
                verses = tuple(range(start, end + 1))
        for verse in verses:
            add(f"{book}.{chapter}.{verse}")
    return tuple(found)


def _aig_rows() -> tuple[_Draft, ...]:
    classify = _function("triage_aig_arj", "classify")
    rows: list[_Draft] = []
    for raw in _read_tsv(AIG_INDEX, ("source", "category", "title", "author", "publish_date", "url", "meta_description")):
        kind, signal = _pair(classify(raw["source"], raw["category"], raw["title"]))
        if kind != TIER3:
            continue
        org = _org_from(raw["source"], raw["url"])
        rows.append(_from_index(org, raw, signal, summary_is_meta=True))
    if not rows:
        raise ValueError("AiG/ARJ commentary produced no rows")
    return tuple(rows)


def _crsq_tier3_rows() -> tuple[_Draft, ...]:
    classify = _function("triage_crsq", "classify")
    rows: list[_Draft] = []
    fields = ("source", "category", "title", "author", "publish_date", "url", "meta_description")
    for raw in _read_tsv(CRSQ_HARVEST, fields):
        kind, signal = _pair(classify(raw["source"], raw["category"], raw["title"], raw["meta_description"]))
        if kind != TIER3:
            continue
        rows.append(_from_index("CRSQ", raw, signal, summary_is_meta=True))
    return tuple(rows)


def _crsq_skipped_rows() -> tuple[_Draft, ...]:
    rows: list[_Draft] = []
    for raw in _read_tsv(CRSQ_SKIPPED, ("url", "title", "skip_reason")):
        url = _normalize_url(raw["url"])
        title = _one_line(raw["title"], 300, f"{url} title")
        summary = _summary("CRSQ", "", None, None, "", raw["skip_reason"])
        rows.append(
            _Draft(
                source_org="CRSQ",
                title=title,
                author=None,
                publish_date=None,
                url=url,
                summary_meta=summary,
                topic_tags=("commentary",),
                summary_is_meta=False,
            )
        )
    if not rows:
        raise ValueError("CRSQ skipped commentary produced no rows")
    return tuple(rows)


def _icr_rows() -> tuple[_Draft, ...]:
    fields = (
        "reason",
        "triage_class",
        "signal",
        "source",
        "category",
        "title",
        "author",
        "publish_date",
        "url",
        "meta_description",
    )
    rows: list[_Draft] = []
    for raw in _read_tsv(ICR_SKIPPED, fields):
        org = _org_from(raw["source"], raw["url"])
        if org != "ICR":
            raise ValueError(f"{raw['url']} is not an ICR row")
        signal = raw["signal"] if _tag(raw["signal"]) else raw["triage_class"]
        rows.append(_from_index(org, raw, signal, summary_is_meta=bool(raw["meta_description"].strip())))
    if not rows:
        raise ValueError("ICR skipped commentary produced no rows")
    return tuple(rows)


def _from_index(org: str, raw: dict[str, str], signal: str, *, summary_is_meta: bool) -> _Draft:
    url = _normalize_url(raw["url"])
    title = _one_line(raw["title"], 300, f"{url} title")
    author = _optional_line(raw.get("author", ""), 200, f"{url} author")
    publish_date = _optional_line(raw.get("publish_date", ""), 80, f"{url} publish_date")
    meta = raw.get("meta_description", "")
    summary = _summary(org, raw.get("category", ""), author, publish_date, meta, "")
    tags = _tags(raw.get("category", ""), signal, "commentary")
    return _Draft(
        source_org=org,
        title=title,
        author=author,
        publish_date=publish_date,
        url=url,
        summary_meta=summary,
        topic_tags=tags,
        summary_is_meta=summary_is_meta and bool(meta.strip()),
    )


def _summary(
    org: str,
    category: str,
    author: str | None,
    publish_date: str | None,
    meta: str,
    skip_reason: str,
) -> str:
    text = _optional_line(meta, 500, "summary_meta")
    if text:
        return text
    reason = _optional_line(skip_reason, 500, "summary_meta")
    if reason:
        return reason
    parts = [f"{org} metadata record"]
    label = _optional_line(category, 80, "category")
    if label:
        parts.append(f"category {label}")
    if author:
        parts.append(f"author {author}")
    if publish_date:
        parts.append(f"published {publish_date}")
    parts.append("article body not stored")
    stub = ". ".join(parts)
    if not stub.endswith("."):
        stub = stub + "."
    return _one_line(stub, 500, "summary_meta")


def _dedupe(rows: Sequence[_Draft]) -> tuple[list[_Draft], int]:
    kept: dict[str, _Draft] = {}
    dropped = 0
    for row in rows:
        current = kept.get(row.url)
        if current is None or _score(row) > _score(current):
            if current is not None:
                dropped += 1
            kept[row.url] = row
        else:
            dropped += 1
    return list(kept.values()), dropped


def _score(row: _Draft) -> tuple[int, int, int, int]:
    return (
        1 if row.summary_is_meta else 0,
        1 if row.author else 0,
        1 if row.publish_date else 0,
        len(row.summary_meta),
    )


def _attach_verses(rows: Sequence[_Draft]) -> None:
    pending: dict[int, tuple[str, ...]] = {}
    wanted: list[str] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        extracted = extract_verse_ids(f"{row.title} {row.summary_meta}")
        pending[index] = extracted
        for verse_id in extracted:
            if verse_id not in seen:
                seen.add(verse_id)
                wanted.append(verse_id)
    found = _verses_in_table(wanted)
    order = _book_order()
    dropped: list[str] = []
    for index, row in enumerate(rows):
        valid = [verse_id for verse_id in pending[index] if verse_id in found and verse_id.split(".", 1)[0] in order]
        for verse_id in pending[index]:
            if verse_id not in found and verse_id not in dropped:
                dropped.append(verse_id)
        valid.sort(key=lambda verse_id: _verse_key(verse_id, order))
        row.referenced_verses = tuple(valid)
    if dropped:
        sample = ", ".join(dropped[:8])
        print(f"[tier3] dropped {len(dropped)} verse id(s) not in verses: {sample}")


def _assign_slugs(rows: Sequence[_Draft]) -> None:
    used: dict[str, str] = {}
    ordered = sorted(rows, key=lambda item: (item.source_org, item.url))
    for row in ordered:
        base = _slug(row.source_org, row.url)
        slug = base
        if slug in used and used[slug] != row.url:
            digest = hashlib.sha256(row.url.encode("utf-8")).hexdigest()[:8]
            slug = f"{base}-{digest}"
        if slug in used and used[slug] != row.url:
            raise ValueError(f"slug collision on {slug}")
        if _SLUG.fullmatch(slug) is None:
            raise ValueError(f"slug {slug} is not a Tier 3 slug")
        used[slug] = row.url
        row.slug = slug


def _slug(source_org: str, url: str) -> str:
    prefix = _PREFIX[source_org]
    path = urllib.parse.urlsplit(url).path.strip("/")
    segment = path.split("/")[-1] if path else "record"
    body = re.sub(r"[^a-z0-9]+", "-", segment.lower()).strip("-")
    body = re.sub(r"-{2,}", "-", body)
    if body == "":
        body = "record"
    return f"{prefix}-{body}"


def _verses_in_table(verse_ids: Sequence[str]) -> set[str]:
    if not verse_ids:
        return set()
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(_VERSES_SQL, (list(verse_ids),))
            fetched = cur.fetchall()
    finally:
        conn.close()
    found: set[str] = set()
    if not isinstance(fetched, list):
        raise ValueError("Expected verse rows")
    for item in fetched:
        if not isinstance(item, dict):
            raise ValueError("Expected a verse row")
        verse_id = item.get("id")
        if not isinstance(verse_id, str):
            raise ValueError("Expected a verse id")
        found.add(verse_id)
    return found


def _book_order() -> dict[str, int]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(_BOOKS_SQL)
            fetched = cur.fetchall()
    finally:
        conn.close()
    if not isinstance(fetched, list):
        raise ValueError("Expected book rows")
    order: dict[str, int] = {}
    for item in fetched:
        if not isinstance(item, dict):
            raise ValueError("Expected a book row")
        code = item.get("code")
        position = item.get("order_canonical")
        if not isinstance(code, str) or type(position) is not int:
            raise ValueError("Expected a book code and order")
        order[code] = position
    if len(order) != 66:
        raise ValueError("books table does not have 66 books")
    return order


def _verse_key(verse_id: str, order: dict[str, int]) -> tuple[int, int, int]:
    book, chapter, verse = verse_id.split(".")
    return (order[book], int(chapter), int(verse))


def _write(path: Path, rows: Sequence[_Draft]) -> None:
    lines = ["\t".join(_TSV_FIELDS)]
    for row in rows:
        cells = (
            row.slug,
            row.source_org,
            row.title,
            row.author or "",
            row.publish_date or "",
            row.url,
            row.summary_meta,
            "|".join(row.topic_tags),
            "|".join(row.referenced_verses),
            row.verification_status,
            row.content_sha256,
        )
        for cell in cells:
            if "\t" in cell or "\n" in cell or "\r" in cell or "\x00" in cell:
                raise ValueError(f"{row.url} has a broken cell")
        lines.append("\t".join(cells))
    text = "\n".join(lines) + "\n"
    if "\r" in text:
        raise ValueError("tier3 TSV must be LF-only")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _read_tsv(path: Path, fields: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path.name} must be LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != fields:
        raise ValueError(f"{path.name} header does not match {fields[0]}...")
    rows: list[dict[str, str]] = []
    for line_no, raw_row in enumerate(reader, start=2):
        item: dict[str, str] = {}
        for key in fields:
            cell = raw_row.get(key)
            if cell is None:
                raise ValueError(f"{path.name} line {line_no} is missing {key}")
            item[key] = cell
        rows.append(item)
    if not rows:
        raise ValueError(f"{path.name} has no rows")
    return tuple(rows)


def _normalize_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if parts.scheme not in ("http", "https") or host == "":
        raise ValueError(f"url is not http(s): {url}")
    if host not in _HOST_ORG:
        raise ValueError(f"url host is not a Tier 3 source: {url}")
    path = parts.path.rstrip("/").lower()
    if path == "":
        raise ValueError(f"url has no path: {url}")
    return f"https://{host}{path}"


def _org_from(source: str, url: str) -> str:
    normalized = _normalize_url(url)
    host = urllib.parse.urlsplit(normalized).hostname or ""
    by_host = _HOST_ORG.get(host)
    by_source = _ORG.get(source.strip().lower())
    if by_host is None:
        raise ValueError(f"url host is not a Tier 3 source: {url}")
    if by_source is not None and by_source != by_host:
        raise ValueError(f"{url} source {source} does not match {by_host}")
    return by_host


def _tags(*values: str) -> tuple[str, ...]:
    found: list[str] = []
    seen: set[str] = set()
    for value in values:
        for part in value.split("|"):
            tag = _tag(part)
            if tag is None or tag in seen:
                continue
            seen.add(tag)
            found.append(tag)
    found.sort()
    return tuple(found)


def _tag(value: str) -> str | None:
    text = value.strip().lower().replace("_", "-")
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    if text == "" or len(text) > 80 or _TAG.fullmatch(text) is None:
        return None
    return text


def _one_line(value: str, limit: int, where: str) -> str:
    text = " ".join(value.replace("\x00", " ").split())
    if text == "":
        raise ValueError(f"Expected a single line at {where}")
    if len(text) > limit:
        text = text[:limit].rstrip()
    if text == "":
        raise ValueError(f"Expected a single line at {where}")
    return text


def _optional_line(value: str, limit: int, where: str) -> str | None:
    text = " ".join(value.replace("\x00", " ").split())
    if text == "":
        return None
    if len(text) > limit:
        text = text[:limit].rstrip()
    if text == "":
        raise ValueError(f"Expected a single line at {where}")
    return text


def _function(module_name: str, name: str) -> Callable[..., object]:
    path = ROOT / "db" / "scripts" / f"{module_name}.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"missing {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    fn = getattr(module, name, None)
    if not callable(fn):
        raise ValueError(f"{module_name}.{name} is missing")
    return cast(Callable[..., object], fn)


def _pair(value: object) -> tuple[str, str]:
    if not isinstance(value, tuple) or len(value) != 2:
        raise ValueError("classify did not return a pair")
    kind, signal = value
    if not isinstance(kind, str) or not isinstance(signal, str):
        raise ValueError("classify did not return strings")
    return kind, signal


def _self_check() -> None:
    one = extract_verse_ids("Christmas reminds us (John 1:14) of the Word.")
    span = extract_verse_ids("See GEN.1.1 and Psalm 23:1-2.")
    numbered = extract_verse_ids("1 John 1:1 and 1 Corinthians 13:4-5")
    cross = extract_verse_ids("John 1:1-2:3")
    if one != ("JHN.1.14",):
        raise ValueError(f"verse self-check failed: {one}")
    if span != ("GEN.1.1", "PSA.23.1", "PSA.23.2"):
        raise ValueError(f"verse self-check failed: {span}")
    if numbered != ("1JN.1.1", "1CO.13.4", "1CO.13.5"):
        raise ValueError(f"verse self-check failed: {numbered}")
    if cross != ("JHN.1.1",):
        raise ValueError(f"verse self-check failed: {cross}")


if __name__ == "__main__":
    sys.exit(main())
