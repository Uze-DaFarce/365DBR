#!/usr/bin/env python3
"""Resumable, staged harvester for Tier 2 catalog metadata.

Metadata and catalog records only. No transcriptions, page images, or
inscription texts are requested or stored.

Stages
  1a  Greek NT papyri and uncials that carry an INTF Gregory-Aland number.
      The NTVMR service API is disallowed by that host's robots.txt, so this
      stage does not call it. Rows come from Wikidata statements of
      Gregory-Aland-Number (P1577), the public identifier whose source
      website is the Kurzgefasste Liste.
  1b  Biblical manuscripts from Qumran Caves 1-11 in the Leon Levy Dead Sea
      Scrolls Digital Library catalog API.
  2   Levantine, Mesopotamian, and biblical inscriptions and steles held by
      the British Museum, the Israel Museum, the Louvre (including a
      department of that museum), or the Istanbul Archaeology Museums.
      Rows come from the Wikidata Query Service.

Each stage writes an LF-only TSV with the same columns as
db/data/tier2_observable_reality.tsv, plus a fetched-id list and a catalog
cache under the output directory. A .done marker is written only when every
discovered candidate has been saved. A later run skips ids already fetched.
--limit samples that catalog with --seed; the same seed selects the same ids.

Usage, from the monorepo root:
  python3 db/scripts/harvest_tier2_sources.py --stage all --limit 10 --seed 20261230
  python3 db/scripts/harvest_tier2_sources.py --stage all
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))
sys.path.insert(0, str(ROOT / "apps" / "365DBR"))

import bible_common  # noqa: E402
from query.connection import get_connection  # noqa: E402
from query.tier2 import TIER2_CONTENT_FIELDS  # noqa: E402

USER_AGENT = "MtSinai-SI-Tier2Harvester/1.0 (+https://mt-sin.ai/)"
MIN_INTERVAL_S = 1.5
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
DSS_SEARCH = "https://www.deadseascrolls.org.il/api/search"
NTVMR_ORIGIN = "https://ntvmr.uni-muenster.de"
NTVMR_API_PREFIX = "/community/vmr/api/"

# Documented machine endpoints. query.wikidata.org robots.txt disallows
# /sparql for crawlers; Wikidata:Data access tells API clients to use that
# path with a descriptive User-Agent. The NTVMR API is not in this set.
_DOCUMENTED_API = {"query.wikidata.org": ("/sparql",)}

_VERSE_SQL: LiteralString = "SELECT id FROM verses WHERE id = ANY(%s)"
_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_GA = re.compile(r"^(P[0-9]+|0[0-9]{2,})$")
_QID = re.compile(r"^Q[0-9]+$")
_TIME = re.compile(r"^(-?[0-9]+)-[0-9]{2}-[0-9]{2}")
_DISCOVERED = re.compile(r"\b(?:discovered|found|excavated)\s+in\s+([0-9]{4})\b", re.IGNORECASE)
_CHAPTER_LABEL = re.compile(r"^(?P<book>.+?) (?P<chapter>[0-9]+)$")

_NOT_BIBLICAL = (
    "apocryphon",
    "pesher",
    "commentary",
    "targum",
    "pseudo",
    "rewritten",
    "enoch",
    "jubilee",
    "tobit",
    "sirach",
    "ben sira",
    "giants",
    "phylacter",
    "mezuz",
    "new jerusalem",
)

_TWELVE = ("HOS", "JOL", "AMO", "OBA", "JON", "MIC", "NAM", "HAB", "ZEP", "HAG", "ZEC", "MAL")
_GOSPELS = ("MAT", "MRK", "LUK", "JHN")
_PAUL = ("ROM", "1CO", "2CO", "GAL", "EPH", "PHP", "COL", "1TH", "2TH", "1TI", "2TI", "TIT", "PHM")
_CATHOLIC = ("JAS", "1PE", "2PE", "1JN", "2JN", "3JN", "JUD")
_NT = ("MAT", "MRK", "LUK", "JHN", "ACT", *_PAUL, "HEB", *_CATHOLIC, "REV")

# Longer names first so "1 samuel" is claimed before "samuel".
_CANON_NAMES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("song of songs", ("SNG",)),
    ("song of solomon", ("SNG",)),
    ("1 chronicles", ("1CH",)),
    ("2 chronicles", ("2CH",)),
    ("1 corinthians", ("1CO",)),
    ("2 corinthians", ("2CO",)),
    ("1 thessalonians", ("1TH",)),
    ("2 thessalonians", ("2TH",)),
    ("1 timothy", ("1TI",)),
    ("2 timothy", ("2TI",)),
    ("1 samuel", ("1SA",)),
    ("2 samuel", ("2SA",)),
    ("1 kings", ("1KI",)),
    ("2 kings", ("2KI",)),
    ("1 peter", ("1PE",)),
    ("2 peter", ("2PE",)),
    ("1 john", ("1JN",)),
    ("2 john", ("2JN",)),
    ("3 john", ("3JN",)),
    ("minor prophets", _TWELVE),
    ("twelve prophets", _TWELVE),
    ("the twelve", _TWELVE),
    ("lamentations", ("LAM",)),
    ("ecclesiastes", ("ECC",)),
    ("deuteronomy", ("DEU",)),
    ("chronicles", ("1CH", "2CH")),
    ("revelation", ("REV",)),
    ("philemon", ("PHM",)),
    ("philippians", ("PHP",)),
    ("colossians", ("COL",)),
    ("galatians", ("GAL",)),
    ("ephesians", ("EPH",)),
    ("hebrews", ("HEB",)),
    ("matthew", ("MAT",)),
    ("mark", ("MRK",)),
    ("luke", ("LUK",)),
    ("john", ("JHN",)),
    ("acts", ("ACT",)),
    ("romans", ("ROM",)),
    ("corinthians", ("1CO", "2CO")),
    ("thessalonians", ("1TH", "2TH")),
    ("timothy", ("1TI", "2TI")),
    ("james", ("JAS",)),
    ("peter", ("1PE", "2PE")),
    ("jude", ("JUD",)),
    ("genesis", ("GEN",)),
    ("exodus", ("EXO",)),
    ("leviticus", ("LEV",)),
    ("numbers", ("NUM",)),
    ("joshua", ("JOS",)),
    ("judges", ("JDG",)),
    ("ruth", ("RUT",)),
    ("samuel", ("1SA", "2SA")),
    ("kings", ("1KI", "2KI")),
    ("isaiah", ("ISA",)),
    ("jeremiah", ("JER",)),
    ("ezekiel", ("EZK",)),
    ("daniel", ("DAN",)),
    ("hosea", ("HOS",)),
    ("joel", ("JOL",)),
    ("amos", ("AMO",)),
    ("obadiah", ("OBA",)),
    ("jonah", ("JON",)),
    ("micah", ("MIC",)),
    ("nahum", ("NAM",)),
    ("habakkuk", ("HAB",)),
    ("zephaniah", ("ZEP",)),
    ("haggai", ("HAG",)),
    ("zechariah", ("ZEC",)),
    ("malachi", ("MAL",)),
    ("psalms", ("PSA",)),
    ("psalm", ("PSA",)),
    ("job", ("JOB",)),
    ("proverbs", ("PRO",)),
    ("esther", ("EST",)),
    ("ezra", ("EZR",)),
    ("nehemiah", ("NEH",)),
    ("qohelet", ("ECC",)),
    ("canticles", ("SNG",)),
)

_NT_LABELS: dict[str, tuple[str, ...]] = {
    "new testament": _NT,
    "canonical gospels": _GOSPELS,
    "gospels": _GOSPELS,
    "gospel": _GOSPELS,
    "pauline epistles": _PAUL,
    "pauline letters": _PAUL,
    "catholic epistles": _CATHOLIC,
    "general epistles": _CATHOLIC,
    "gospel of matthew": ("MAT",),
    "gospel of mark": ("MRK",),
    "gospel of luke": ("LUK",),
    "gospel of john": ("JHN",),
    "acts of the apostles": ("ACT",),
    "epistle to the romans": ("ROM",),
    "first epistle to the corinthians": ("1CO",),
    "second epistle to the corinthians": ("2CO",),
    "epistle to the galatians": ("GAL",),
    "epistle to the ephesians": ("EPH",),
    "epistle to the philippians": ("PHP",),
    "epistle to the colossians": ("COL",),
    "first epistle to the thessalonians": ("1TH",),
    "second epistle to the thessalonians": ("2TH",),
    "first epistle to timothy": ("1TI",),
    "second epistle to timothy": ("2TI",),
    "epistle to titus": ("TIT",),
    "epistle to philemon": ("PHM",),
    "epistle to the hebrews": ("HEB",),
    "epistle of james": ("JAS",),
    "first epistle of peter": ("1PE",),
    "second epistle of peter": ("2PE",),
    "first epistle of john": ("1JN",),
    "second epistle of john": ("2JN",),
    "third epistle of john": ("3JN",),
    "epistle of jude": ("JUD",),
    "book of revelation": ("REV",),
    "apocalypse": ("REV",),
    "matthew": ("MAT",),
    "mark": ("MRK",),
    "luke": ("LUK",),
    "john": ("JHN",),
    "acts": ("ACT",),
    "romans": ("ROM",),
    "1 corinthians": ("1CO",),
    "2 corinthians": ("2CO",),
    "galatians": ("GAL",),
    "ephesians": ("EPH",),
    "philippians": ("PHP",),
    "colossians": ("COL",),
    "1 thessalonians": ("1TH",),
    "2 thessalonians": ("2TH",),
    "1 timothy": ("1TI",),
    "2 timothy": ("2TI",),
    "titus": ("TIT",),
    "philemon": ("PHM",),
    "hebrews": ("HEB",),
    "james": ("JAS",),
    "1 peter": ("1PE",),
    "2 peter": ("2PE",),
    "1 john": ("1JN",),
    "2 john": ("2JN",),
    "3 john": ("3JN",),
    "jude": ("JUD",),
    "revelation": ("REV",),
}

_NT_GA_QUERY = """
SELECT ?item ?ga (SAMPLE(?label) AS ?itemLabel)
  (GROUP_CONCAT(DISTINCT ?bookLabel; SEPARATOR="|") AS ?books)
  (GROUP_CONCAT(DISTINCT ?holderLabel; SEPARATOR="; ") AS ?holders)
  (GROUP_CONCAT(DISTINCT STR(?inception); SEPARATOR="|") AS ?inceptions)
  (GROUP_CONCAT(DISTINCT ?materialLabel; SEPARATOR="; ") AS ?materials)
  (SAMPLE(?desc) AS ?description)
WHERE {
  ?item wdt:P1577 ?ga .
  FILTER(REGEX(STR(?ga), "^(P[0-9]+|0[0-9]{2,})$"))
  OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL {
    ?item wdt:P1574 ?book .
    ?book rdfs:label ?bookLabel . FILTER(LANG(?bookLabel) = "en")
  }
  OPTIONAL {
    ?item wdt:P195 ?holder .
    ?holder rdfs:label ?holderLabel . FILTER(LANG(?holderLabel) = "en")
  }
  OPTIONAL { ?item wdt:P571 ?inception }
  OPTIONAL {
    ?item wdt:P186 ?material .
    ?material rdfs:label ?materialLabel . FILTER(LANG(?materialLabel) = "en")
  }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
}
GROUP BY ?item ?ga
""".strip()

# Museums: British Museum Q6373, Israel Museum Q46815, Louvre Q19675,
# Istanbul Archaeology Museums Q636978. Departments are one P361/P749 step.
_EPIGRAPHY_QUERY = """
SELECT ?item (SAMPLE(?itemLabel) AS ?label)
  (GROUP_CONCAT(DISTINCT ?museumLabel; SEPARATOR="; ") AS ?museums)
  (GROUP_CONCAT(DISTINCT ?inventory; SEPARATOR="; ") AS ?inventories)
  (GROUP_CONCAT(DISTINCT ?materialLabel; SEPARATOR="; ") AS ?materials)
  (GROUP_CONCAT(DISTINCT STR(?inception); SEPARATOR="|") AS ?inceptions)
  (GROUP_CONCAT(DISTINCT ?spotLabel; SEPARATOR="; ") AS ?spots)
  (GROUP_CONCAT(DISTINCT ?langLabel; SEPARATOR="; ") AS ?langs)
  (SAMPLE(?desc) AS ?description)
  (GROUP_CONCAT(DISTINCT STR(?url); SEPARATOR="|") AS ?urls)
WHERE {
  {
    VALUES ?museum { wd:Q6373 wd:Q46815 wd:Q19675 wd:Q636978 }
    ?item wdt:P195 ?museum .
  } UNION {
    VALUES ?root { wd:Q6373 wd:Q46815 wd:Q19675 wd:Q636978 }
    ?item wdt:P195 ?part .
    { ?part wdt:P361 ?root } UNION { ?part wdt:P749 ?root }
  }
  ?item wdt:P31/wdt:P279* ?kind .
  VALUES ?kind { wd:Q1640824 wd:Q178743 }
  OPTIONAL { ?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "en") }
  OPTIONAL {
    ?item wdt:P195 ?held .
    ?held rdfs:label ?museumLabel . FILTER(LANG(?museumLabel) = "en")
  }
  OPTIONAL { ?item wdt:P217 ?inventory }
  OPTIONAL {
    ?item wdt:P186 ?material .
    ?material rdfs:label ?materialLabel . FILTER(LANG(?materialLabel) = "en")
  }
  OPTIONAL { ?item wdt:P571 ?inception }
  OPTIONAL {
    ?item wdt:P189 ?spot .
    ?spot rdfs:label ?spotLabel . FILTER(LANG(?spotLabel) = "en")
  }
  OPTIONAL {
    ?item wdt:P407 ?lang .
    ?lang rdfs:label ?langLabel . FILTER(LANG(?langLabel) = "en")
  }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
  OPTIONAL { ?item wdt:P973 ?url }
  BIND(CONCAT(COALESCE(?itemLabel, ""), " ", COALESCE(?langLabel, ""), " ", COALESCE(?desc, ""), " ", COALESCE(?spotLabel, "")) AS ?blob)
  FILTER(
    REGEX(COALESCE(?langLabel, ""), "^(Biblical Hebrew|Hebrew|Mishnaic Hebrew|Aramaic|Imperial Aramaic|Akkadian|Assyrian|Sumerian|Moabite|Phoenician|Ugaritic|Ammonite|Edomite|Babylonian|Old Persian)$")
    || REGEX(?blob, "(Hebrew|Aramaic|Akkadian|cuneiform|Assyrian|Babylon|Mesopotam|Moabite|Phoenician|Philistine|Judah|Jerusalem|Tel Dan|Ekron|Sennacherib|Hezekiah|Uzziah|Nineveh|Nimrud|Samaria|Qumran)", "i")
  )
}
GROUP BY ?item
ORDER BY ?item
""".strip()

_DSS_FIELDS = (
    "manuscript_number",
    "manuscript_id",
    "short_name",
    "name",
    "composition_name",
    "composition_type",
    "manuscript_type",
    "material",
    "period",
    "site",
    "site_parent",
    "script_language",
    "script_type",
    "copy",
)


def main(argv: Sequence[str] | None = None) -> int:
    """Harvest the requested stages. Returns 0 when every stage finishes."""
    args = _parse_args(argv)
    out_dir = _resolve_out(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    client = PoliteHttp()
    stages = ("1a", "1b", "2") if args.stage == "all" else (args.stage,)
    failures = 0
    for stage in stages:
        try:
            if stage == "1a":
                _stage_nt(client, out_dir, args.limit, args.seed)
            elif stage == "1b":
                _stage_dss(client, out_dir, args.limit, args.seed)
            else:
                _stage_epigraphy(client, out_dir, args.limit, args.seed)
        except (OSError, RuntimeError, ValueError, urllib.error.URLError) as exc:
            failures += 1
            print(f"[stage{stage}] {exc}", file=sys.stderr)
    return 1 if failures else 0


class PoliteHttp:
    """One request at a time per host, with robots.txt and a 1.5s floor."""

    def __init__(self) -> None:
        self._next_at: dict[str, float] = {}
        self._delay: dict[str, float] = {}
        self._disallow: dict[str, tuple[str, ...]] = {}
        self._ready: set[str] = set()

    def prepare(self, origin: str) -> None:
        """Read robots.txt once. A missing file leaves the 1.5s floor in place."""
        if origin in self._ready:
            return
        url = origin.rstrip("/") + "/robots.txt"
        status, body, _headers = self._read(url, enforce=False)
        text = body.decode("utf-8", errors="replace")
        if status == 200 and _looks_like_robots(text):
            rules, delay = _parse_robots(text)
            self._disallow[origin] = rules
            self._delay[origin] = max(MIN_INTERVAL_S, delay)
            shown = ", ".join(rules) if rules else "(none)"
            print(f"[robots] {origin} crawl-delay={self._delay[origin]:.1f}s disallow={shown}")
            host = urllib.parse.urlsplit(origin).netloc.split(":", 1)[0]
            for allowed in _DOCUMENTED_API.get(host, ()):
                if any(_rule_matches(allowed, rule) for rule in rules):
                    print(
                        f"[robots] {host} disallows {allowed} for crawlers; "
                        "the harvester calls it as the documented data API"
                    )
        else:
            self._disallow[origin] = ()
            self._delay[origin] = MIN_INTERVAL_S
            print(f"[robots] {origin} has no robots.txt; interval={MIN_INTERVAL_S:.1f}s")
        self._ready.add(origin)
        self._mark_used(origin)

    def get_json(self, url: str) -> dict[str, Any]:
        """GET a JSON document. Raises RuntimeError on a blocked or bad response."""
        status, body, _headers = self._read(url, enforce=True)
        if status != 200:
            raise RuntimeError(f"HTTP {status} for {url}")
        payload: Any = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise RuntimeError(f"JSON object expected from {url}")
        return payload

    def _read(self, url: str, *, enforce: bool) -> tuple[int, bytes, Mapping[str, str]]:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("https", "http") or not parts.netloc:
            raise RuntimeError(f"refusing URL {url}")
        origin = f"{parts.scheme}://{parts.netloc}"
        host = parts.netloc.split(":", 1)[0]
        path = parts.path or "/"
        if path.startswith(NTVMR_API_PREFIX) or (enforce and self._blocked(origin, host, path)):
            raise RuntimeError(f"robots.txt disallows {url}")
        self._wait(origin)
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                status = int(response.status)
                payload = response.read()
                headers = {key.lower(): value for key, value in response.headers.items()}
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            payload = exc.read()
            headers = {key.lower(): value for key, value in exc.headers.items()}
        self._mark_used(origin)
        if status in (429, 503):
            pause = _retry_after(headers.get("retry-after"))
            print(f"[robots] {host} returned {status}; waiting {pause:.0f}s")
            time.sleep(pause)
            self._mark_used(origin)
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    status = int(response.status)
                    payload = response.read()
                    headers = {key.lower(): value for key, value in response.headers.items()}
            except urllib.error.HTTPError as exc:
                raise RuntimeError(f"HTTP {exc.code} for {url}") from exc
            self._mark_used(origin)
        return status, payload, headers

    def _blocked(self, origin: str, host: str, path: str) -> bool:
        if origin not in self._ready:
            self.prepare(origin)
        for rule in self._disallow.get(origin, ()):
            if not _rule_matches(path, rule):
                continue
            for allowed in _DOCUMENTED_API.get(host, ()):
                if path == allowed or path.startswith(allowed + "/") or path.startswith(allowed + "?"):
                    return False
            return True
        return False

    def _wait(self, origin: str) -> None:
        delay = self._delay.get(origin, MIN_INTERVAL_S)
        remaining = self._next_at.get(origin, 0.0) - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        # The next caller waits at least the host delay after this return,
        # even when the request itself is still in flight.
        self._next_at[origin] = time.monotonic() + delay

    def _mark_used(self, origin: str) -> None:
        delay = self._delay.get(origin, MIN_INTERVAL_S)
        self._next_at[origin] = time.monotonic() + delay


def _stage_nt(client: PoliteHttp, out_dir: Path, limit: int | None, seed: int) -> None:
    """Stage 1a. Greek NT papyri and majuscules with a Gregory-Aland number."""
    client.prepare(NTVMR_ORIGIN)
    client.prepare("https://query.wikidata.org")
    print(
        "[stage1a] NTVMR robots.txt disallows "
        f"{NTVMR_API_PREFIX}; the Kurzgefasste Liste API is not called. "
        "Gregory-Aland numbers are read from Wikidata P1577."
    )
    records = _cached_records(out_dir, "stage1a_nt_manuscripts", lambda: _discover_nt(client))
    _write_stage(
        out_dir,
        "stage1a_nt_manuscripts",
        "1a",
        records,
        lambda record: str(record["ga"]),
        _nt_row,
        limit,
        seed,
    )


def _stage_dss(client: PoliteHttp, out_dir: Path, limit: int | None, seed: int) -> None:
    """Stage 1b. Biblical manuscripts from Qumran Caves 1-11."""
    records = _cached_records(out_dir, "stage1b_dss", lambda: _discover_dss(client))
    _write_stage(
        out_dir,
        "stage1b_dss",
        "1b",
        records,
        lambda record: str(record["manuscript_number"]),
        _dss_row,
        limit,
        seed,
    )


def _stage_epigraphy(client: PoliteHttp, out_dir: Path, limit: int | None, seed: int) -> None:
    """Stage 2. Museum inscriptions and steles from Wikidata."""
    client.prepare("https://query.wikidata.org")
    records = _cached_records(out_dir, "stage2_epigraphy", lambda: _discover_epigraphy(client))
    _write_stage(
        out_dir,
        "stage2_epigraphy",
        "2",
        records,
        lambda record: str(record["qid"]),
        _epigraphy_row,
        limit,
        seed,
    )


def _discover_nt(client: PoliteHttp) -> list[dict[str, str]]:
    client.prepare("https://query.wikidata.org")
    print("[stage1a] Wikidata SPARQL is the documented data API; one catalog query")
    payload = client.get_json(_sparql_url(_NT_GA_QUERY))
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _bindings(payload):
        ga = _bind(row, "ga")
        if _GA.fullmatch(ga) is None or ga in seen:
            continue
        seen.add(ga)
        found.append(
            {
                "ga": ga,
                "qid": _qid(_bind(row, "item")),
                "label": _bind(row, "itemLabel"),
                "books": _bind(row, "books"),
                "holders": _bind(row, "holders"),
                "inceptions": _bind(row, "inceptions"),
                "materials": _bind(row, "materials"),
                "description": _one_line(_bind(row, "description")),
            }
        )
    found.sort(key=lambda record: record["ga"])
    print(f"[stage1a] catalog rows={len(found)}")
    return found


def _discover_dss(client: PoliteHttp) -> list[dict[str, str]]:
    client.prepare("https://www.deadseascrolls.org.il")
    page = 1
    total_pages = 1
    scanned = 0
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    while page <= total_pages:
        url = DSS_SEARCH + "?" + urllib.parse.urlencode({"t": "manuscript", "q": "Scripture", "p": str(page)})
        payload = client.get_json(url)
        total_pages = _page_count(payload)
        results = payload.get("results")
        rows: list[Any]
        if isinstance(results, list):
            rows = results
        elif isinstance(results, dict):
            rows = [results]
        else:
            rows = []
        scanned += len(rows)
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            record = _dss_record(raw)
            source = record["manuscript_number"]
            if source == "" or source in seen or not _dss_keep(record):
                continue
            seen.add(source)
            found.append(record)
        print(f"[stage1b] page {page}/{total_pages} kept={len(found)}")
        page += 1
    found.sort(key=lambda record: record["manuscript_number"])
    print(f"[stage1b] scripture hits={scanned} biblical Qumran rows={len(found)}")
    return found


def _discover_epigraphy(client: PoliteHttp) -> list[dict[str, str]]:
    client.prepare("https://query.wikidata.org")
    print("[stage2] one Wikidata SPARQL catalog query")
    payload = client.get_json(_sparql_url(_EPIGRAPHY_QUERY))
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in _bindings(payload):
        qid = _qid(_bind(row, "item"))
        if qid in seen:
            continue
        seen.add(qid)
        found.append(
            {
                "qid": qid,
                "label": _bind(row, "label"),
                "museums": _bind(row, "museums"),
                "inventories": _bind(row, "inventories"),
                "materials": _bind(row, "materials"),
                "inceptions": _bind(row, "inceptions"),
                "spots": _bind(row, "spots"),
                "langs": _bind(row, "langs"),
                "description": _one_line(_bind(row, "description")),
                "urls": _bind(row, "urls"),
            }
        )
    found.sort(key=lambda record: record["qid"])
    print(f"[stage2] catalog rows={len(found)}")
    return found


def _write_stage(
    out_dir: Path,
    stem: str,
    label: str,
    records: Sequence[Mapping[str, str]],
    source_id,
    build,
    limit: int | None,
    seed: int,
) -> None:
    done_path = out_dir / f"{stem}.done"
    if done_path.is_file():
        print(f"[stage{label}] already complete ({done_path.name})")
        return
    by_id = {source_id(record): record for record in records}
    fetched = _read_ids(out_dir / f"{stem}.fetched")
    slugs = _existing_slugs(out_dir / f"{stem}.tsv")
    chosen = _sample(sorted(by_id), limit, seed)
    pending = [item for item in chosen if item not in fetched]
    verse_pool: list[str] = []
    built: list[tuple[str, dict[str, str]]] = []
    for item in pending:
        row = build(by_id[item])
        slug = row["slug"]
        if slug in slugs:
            _append_id(out_dir / f"{stem}.fetched", item)
            fetched.add(item)
            continue
        built.append((item, row))
        slugs.add(slug)
        verse_pool.extend(_verse_list(row["corroborated_verses"]))
    confirmed = _verses_in_table(verse_pool)
    wrote = 0
    for item, row in built:
        if confirmed is not None:
            kept = [verse for verse in _verse_list(row["corroborated_verses"]) if verse in confirmed]
            row["corroborated_verses"] = "|".join(kept)
        _append_row(out_dir / f"{stem}.tsv", row)
        _append_id(out_dir / f"{stem}.fetched", item)
        fetched.add(item)
        wrote += 1
    skipped = len(chosen) - len(pending)
    print(f"[stage{label}] catalog={len(by_id)} selected={len(chosen)} skipped={skipped} wrote={wrote}")
    if by_id and set(by_id).issubset(fetched):
        done_path.write_text(f"complete\t{len(by_id)}\n", encoding="utf-8")
        print(f"[stage{label}] wrote {done_path.name}")


def _nt_row(record: Mapping[str, str]) -> dict[str, str]:
    ga = record["ga"]
    label = record["label"] or f"GA {ga}"
    kind = "papyrus" if ga.startswith("P") else "majuscule (uncial)"
    content_names, verses = _nt_content(record["books"])
    period = _format_times(record["inceptions"])
    title = label if ga in label else f"{label} (GA {ga})"
    parts = [f"Greek New Testament {kind} catalogued as Gregory-Aland {ga} in the INTF Kurzgefasste Liste."]
    if record["materials"]:
        parts.append(f"Material: {record['materials']}.")
    if period:
        parts.append(f"Catalog date: {period}.")
    if record["holders"]:
        parts.append(f"Holding institution: {record['holders']}.")
    if content_names:
        parts.append("Catalog content: " + "; ".join(content_names) + ".")
    else:
        parts.append("The catalog record does not name a New Testament book.")
    if record["description"] and record["description"] not in title:
        parts.append(_sentence(record["description"]))
    return _row(
        slug=f"nt-{ga.lower()}",
        category="manuscript",
        title=title,
        summary=" ".join(parts),
        date_discovered="",
        historical_period=period,
        location=record["holders"],
        primary_source=f"https://www.wikidata.org/wiki/{record['qid']}",
        corroborated_verses="|".join(verses),
    )


def _dss_row(record: Mapping[str, str]) -> dict[str, str]:
    number = record["manuscript_number"]
    short = record["short_name"] or record["name"] or number
    title = short if number in short else f"{short} ({number})"
    books = _canon_books(record["composition_name"])
    verses = tuple(f"{code}.1.1" for code in books if _chapter_exists(code, 1))
    cave = _cave(record)
    parts = [
        f"Biblical manuscript {number}"
        + (f" ({short})" if short != number else "")
        + (f", copy {record['copy']}" if record["copy"] else "")
        + f". Composition: {record['composition_name']}."
    ]
    if record["script_language"] or record["script_type"]:
        parts.append(f"Language: {record['script_language'] or 'unspecified'}. Script: {record['script_type'] or 'unspecified'}.")
    if record["material"]:
        parts.append(f"Material: {record['material']}.")
    if record["period"]:
        parts.append(f"Paleographic period: {record['period']}.")
    if record["site"]:
        parts.append(f"Site: {record['site']}.")
    if cave is not None:
        parts.append(f"Qumran cave {cave}.")
    parts.append("Leon Levy Dead Sea Scrolls Digital Library, biblical composition.")
    manuscript_id = record["manuscript_id"] or number
    return _row(
        slug=f"dss-{number.lower()}",
        category="manuscript",
        title=title,
        summary=" ".join(parts),
        date_discovered="",
        historical_period=record["period"],
        location=record["site"],
        primary_source="https://www.deadseascrolls.org.il/explore-the-archive/manuscript/" + urllib.parse.quote(manuscript_id),
        corroborated_verses="|".join(verses),
    )


def _epigraphy_row(record: Mapping[str, str]) -> dict[str, str]:
    qid = record["qid"]
    label = record["label"]
    if label == "" or label.startswith("http://") or label.startswith("https://"):
        label = (record["langs"] + " inscription").strip() if record["langs"] else f"Inscription {qid}"
    period = _format_times(record["inceptions"])
    discovered = ""
    match = _DISCOVERED.search(record["description"])
    if match:
        discovered = match.group(1)
    parts = [_sentence(label)]
    if record["langs"]:
        parts.append(f"Language: {record['langs']}.")
    if record["materials"]:
        parts.append(f"Material: {record['materials']}.")
    if period:
        parts.append(f"Catalog date: {period}.")
    if record["spots"]:
        parts.append(f"Findspot: {record['spots']}.")
    if record["museums"]:
        parts.append(f"Held at {record['museums']}.")
    if record["inventories"]:
        parts.append(f"Inventory number: {record['inventories']}.")
    if record["description"] and record["description"].casefold() not in label.casefold():
        parts.append(_sentence(record["description"]))
    location = "; ".join(part for part in (record["spots"], record["museums"]) if part)
    return _row(
        slug=f"wd-{qid.lower()}",
        category="archaeology",
        title=label,
        summary=" ".join(parts),
        date_discovered=discovered,
        historical_period=period,
        location=location,
        primary_source=_catalog_url(record["urls"], qid),
        corroborated_verses="",
    )


def _row(
    *,
    slug: str,
    category: str,
    title: str,
    summary: str,
    date_discovered: str,
    historical_period: str,
    location: str,
    primary_source: str,
    corroborated_verses: str,
) -> dict[str, str]:
    if _SLUG.fullmatch(slug) is None:
        raise ValueError(f"slug {slug} is not a Tier 2 slug")
    cleaned = {
        "slug": slug,
        "category": category,
        "title": _cell(title),
        "summary": _cell(summary),
        "date_discovered": _cell(date_discovered),
        "historical_period": _cell(historical_period),
        "location": _cell(location),
        "primary_source": _cell(primary_source),
        "corroborated_verses": corroborated_verses,
        "verification_status": "verified",
        "assumptions_flagged": "",
    }
    if cleaned["title"] == "" or cleaned["summary"] == "" or cleaned["primary_source"] == "":
        raise ValueError(f"{slug} is missing title, summary, or primary_source")
    if tuple(cleaned) != TIER2_CONTENT_FIELDS:
        raise ValueError("tier2 row fields drifted from TIER2_CONTENT_FIELDS")
    return cleaned


def _nt_content(raw: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return catalog labels that map to books, and chapter-1 verse anchors."""
    names: list[str] = []
    chapter_verses: dict[str, list[str]] = {}
    book_only: list[str] = []
    for part in raw.split("|"):
        label = " ".join(part.split())
        if label == "":
            continue
        key = label.casefold()
        chapter = _CHAPTER_LABEL.fullmatch(label)
        if chapter is not None:
            codes = _NT_LABELS.get(chapter.group("book").casefold(), ())
            number = int(chapter.group("chapter"))
            if len(codes) == 1 and _chapter_exists(codes[0], number):
                chapter_verses.setdefault(codes[0], []).append(f"{codes[0]}.{number}.1")
                names.append(label)
                continue
        codes = _NT_LABELS.get(key)
        if codes is None:
            continue
        names.append(label)
        for code in codes:
            if code not in book_only:
                book_only.append(code)
    verses: list[str] = []
    seen: set[str] = set()
    for code in book_only:
        if code in chapter_verses:
            continue
        verse = f"{code}.1.1"
        if _chapter_exists(code, 1) and verse not in seen:
            seen.add(verse)
            verses.append(verse)
    for items in chapter_verses.values():
        for verse in items:
            if verse not in seen:
                seen.add(verse)
                verses.append(verse)
    return tuple(names), tuple(verses)


def _canon_books(text: str) -> tuple[str, ...]:
    """Book codes named in a DSS composition, longest name winning each span."""
    lowered = " ".join(text.casefold().split())
    if lowered == "" or any(token in lowered for token in _NOT_BIBLICAL):
        return ()
    occupied = [False] * len(lowered)
    found: list[str] = []
    names = sorted(_CANON_NAMES, key=lambda item: len(item[0]), reverse=True)
    for name, codes in names:
        pattern = re.compile(rf"\b{re.escape(name)}\b")
        for match in pattern.finditer(lowered):
            if any(occupied[index] for index in range(match.start(), match.end())):
                continue
            for index in range(match.start(), match.end()):
                occupied[index] = True
            for code in codes:
                if code not in found:
                    found.append(code)
    return tuple(found)


def _dss_keep(record: Mapping[str, str]) -> bool:
    kind = record["manuscript_type"]
    composition_type = record["composition_type"]
    if kind != "Biblical Compositions" and composition_type != "Scripture":
        return False
    site = record["site_parent"] or record["site"]
    if "qumran" not in site.casefold():
        return False
    cave = _cave(record)
    if cave is None or cave < 1 or cave > 11:
        return False
    return len(_canon_books(record["composition_name"])) > 0


def _dss_record(raw: Mapping[str, Any]) -> dict[str, str]:
    record: dict[str, str] = {}
    for key in _DSS_FIELDS:
        value = raw.get(key)
        if isinstance(value, str):
            record[key] = _one_line(value)
        elif isinstance(value, int) and key == "copy":
            record[key] = str(value)
        else:
            record[key] = ""
    return record


def _cave(record: Mapping[str, str]) -> int | None:
    site_match = re.search(r"\bCave\s+([0-9]{1,2})\b", record.get("site", ""), re.IGNORECASE)
    if site_match is not None:
        return int(site_match.group(1))
    number = record.get("manuscript_number", "").replace(" ", "")
    number_match = re.match(r"^([0-9]{1,2})Q", number, re.IGNORECASE)
    if number_match is not None:
        return int(number_match.group(1))
    return None


def _chapter_exists(code: str, chapter: int) -> bool:
    raw = bible_common.BIBLE_DATA.get(code)
    if not isinstance(raw, list):
        return False
    return 1 <= chapter <= len(raw)


def _verses_in_table(verse_ids: Sequence[str]) -> set[str] | None:
    """Return ids present in verses. None means the table was not reachable."""
    unique = tuple(dict.fromkeys(verse_ids))
    if not unique:
        return set()
    try:
        conn = get_connection()
    except Exception as exc:
        print(f"[verses] table not checked ({exc.__class__.__name__}); ids kept from book chapter bounds")
        return None
    try:
        with conn.cursor() as cur:
            cur.execute(_VERSE_SQL, (list(unique),))
            fetched = cur.fetchall()
    finally:
        conn.close()
    found: set[str] = set()
    if not isinstance(fetched, list):
        print("[verses] unexpected result; ids kept from book chapter bounds")
        return None
    for item in fetched:
        if isinstance(item, dict):
            verse_id = item.get("id")
            if isinstance(verse_id, str):
                found.add(verse_id)
    missing = [verse for verse in unique if verse not in found]
    if missing:
        print(f"[verses] dropped {len(missing)} ids that are not in verses")
    else:
        print(f"[verses] confirmed {len(found)} ids")
    return found


def _cached_records(out_dir: Path, stem: str, discover) -> list[dict[str, str]]:
    path = out_dir / f"{stem}.catalog.json"
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and payload.get("complete") is True and isinstance(payload.get("records"), list):
            records = _string_records(payload["records"])
            print(f"[{stem}] using cached catalog ({len(records)} rows)")
            return records
    records = discover()
    _atomic_json(path, {"complete": True, "records": records})
    return records


def _sample(ids: Sequence[str], limit: int | None, seed: int) -> list[str]:
    ordered = list(ids)
    if limit is None or len(ordered) <= limit:
        return ordered
    return sorted(random.Random(seed).sample(ordered, limit))


def _append_row(path: Path, row: Mapping[str, str]) -> None:
    new_file = not path.is_file() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=list(TIER2_CONTENT_FIELDS),
            delimiter="\t",
            lineterminator="\n",
            quoting=csv.QUOTE_MINIMAL,
        )
        if new_file:
            writer.writeheader()
        writer.writerow({key: row[key] for key in TIER2_CONTENT_FIELDS})
    if b"\r" in path.read_bytes():
        raise ValueError(f"{path} is not LF-only")


def _append_id(path: Path, source_id: str) -> None:
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(source_id + "\n")


def _existing_slugs(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path} is not LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != TIER2_CONTENT_FIELDS:
        raise ValueError(f"{path} header does not match tier2_observable_reality.tsv")
    slugs: set[str] = set()
    for row in reader:
        slug = (row.get("slug") or "").strip()
        if slug:
            slugs.add(slug)
    return slugs


def _read_ids(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    return {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)


def _sparql_url(query: str) -> str:
    return WIKIDATA_SPARQL + "?" + urllib.parse.urlencode({"query": query})


def _bindings(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    results = payload.get("results")
    if not isinstance(results, dict):
        raise RuntimeError("SPARQL response has no results")
    bindings = results.get("bindings")
    if not isinstance(bindings, list):
        raise RuntimeError("SPARQL response has no bindings")
    rows: list[dict[str, Any]] = []
    for item in bindings:
        if isinstance(item, dict):
            rows.append(item)
    return rows


def _bind(row: Mapping[str, Any], key: str) -> str:
    cell = row.get(key)
    if not isinstance(cell, dict):
        return ""
    value = cell.get("value")
    if not isinstance(value, str):
        return ""
    return value.strip()


def _qid(uri: str) -> str:
    token = uri.rstrip("/").rsplit("/", 1)[-1]
    if _QID.fullmatch(token) is None:
        raise ValueError(f"not a Wikidata item: {uri}")
    return token


def _page_count(payload: Mapping[str, Any]) -> int:
    raw = payload.get("totalpages", 1)
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return 1
    try:
        count = int(float(raw))
    except ValueError:
        return 1
    return max(count, 1)


def _format_times(raw: str) -> str:
    years: list[str] = []
    for part in raw.split("|"):
        match = _TIME.match(part.strip())
        if match is None:
            continue
        year = int(match.group(1))
        if year > 0:
            text = str(year)
        else:
            # Wikidata year 0 is 1 BCE, and -1 is 2 BCE.
            text = f"{1 - year} BCE"
        if text not in years:
            years.append(text)
    return "; ".join(years)


def _catalog_url(raw: str, qid: str) -> str:
    for part in raw.split("|"):
        url = part.strip()
        if not url.startswith("http"):
            continue
        if "Special:FilePath" in url or "upload.wikimedia.org" in url:
            continue
        return url
    return f"https://www.wikidata.org/wiki/{qid}"


def _string_records(raw: object) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise ValueError("catalog cache is not a list")
    records: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("catalog cache row is not an object")
        record: dict[str, str] = {}
        for key, value in item.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ValueError("catalog cache row has a non-text field")
            record[key] = value
        records.append(record)
    return records


def _verse_list(cell: str) -> list[str]:
    return [part for part in cell.split("|") if part]


def _looks_like_robots(text: str) -> bool:
    """True for a robots.txt body. A leading comment is normal. HTML is not."""
    lowered = text.lstrip().lower()
    if lowered.startswith("<!doctype") or lowered.startswith("<html") or "<html" in lowered[:800]:
        return False
    return "user-agent:" in lowered


def _parse_robots(text: str) -> tuple[tuple[str, ...], float]:
    """Disallow rules and crawl-delay for the '*' group. Other agents are ignored."""
    rules: list[str] = []
    delay = 0.0
    applies = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        name = key.strip().casefold()
        body = value.strip()
        if name == "user-agent":
            applies = body == "*"
        elif not applies:
            continue
        elif name == "disallow" and body:
            rules.append(body)
        elif name == "crawl-delay":
            try:
                delay = float(body)
            except ValueError:
                delay = 0.0
    return tuple(rules), delay


def _rule_matches(path: str, rule: str) -> bool:
    if any(token in rule for token in "*?["):
        return _wild_match(path, rule)
    return path == rule or path.startswith(rule if rule.endswith("/") else rule + "/")


def _wild_match(path: str, rule: str) -> bool:
    """Robots-style '*' and '?' match. A trailing '*' is not required."""
    index = 0
    parts = rule.split("*")
    if not path.startswith(parts[0].replace("?", "")) and "?" not in parts[0]:
        if not _fixed_prefix(path, parts[0]):
            return False
    for piece_index, piece in enumerate(parts):
        if piece_index == 0:
            if not _fixed_prefix(path, piece):
                return False
            index = len(piece)
            continue
        found = _find_piece(path, piece, index)
        if found is None:
            return False
        index = found + len(piece)
    return True


def _fixed_prefix(path: str, piece: str) -> bool:
    if len(piece) > len(path):
        return False
    for index, char in enumerate(piece):
        if char != "?" and path[index] != char:
            return False
    return True


def _find_piece(path: str, piece: str, start: int) -> int | None:
    if piece == "":
        return start
    limit = len(path) - len(piece)
    for index in range(start, limit + 1):
        matched = True
        for offset, char in enumerate(piece):
            if char != "?" and path[index + offset] != char:
                matched = False
                break
        if matched:
            return index
    return None


def _retry_after(header: str | None) -> float:
    if header and header.strip().isdigit():
        return max(MIN_INTERVAL_S, float(header.strip()))
    return 5.0


def _cell(value: str) -> str:
    return " ".join(value.replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


def _one_line(value: str) -> str:
    return _cell(value)


def _sentence(value: str) -> str:
    text = _cell(value)
    if text == "":
        return text
    if text[-1] in ".!?":
        return text
    return text + "."


def _resolve_out(path: Path) -> Path:
    if path.is_absolute():
        return path
    return ROOT / path


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Harvest Tier 2 catalog metadata into resumable TSVs.")
    parser.add_argument("--stage", choices=("1a", "1b", "2", "all"), default="all")
    parser.add_argument("--limit", type=_positive, default=None, help="Sample at most N new-candidate ids per stage.")
    parser.add_argument("--seed", type=int, default=20261230, help="Sample seed used when --limit is set.")
    parser.add_argument("--out-dir", type=Path, default=Path("db/temp/tier2_harvest"))
    return parser.parse_args(argv)


def _positive(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit must be a positive integer") from exc
    if value < 1:
        raise argparse.ArgumentTypeError("limit must be a positive integer")
    return value


if __name__ == "__main__":
    sys.exit(main())
