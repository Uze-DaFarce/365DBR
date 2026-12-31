#!/usr/bin/env python3
"""Resumable Stage 4 harvester for Tier 2 catalog metadata.

Metadata and catalog records only. Inscription texts, page images, and PDFs
are never requested or stored.

Stages
  4a  Levantine, Mesopotamian, Egyptian, and Biblical-era inscriptions,
      steles, bullae, seals, ostraca, and cuneiform tablets in eight museum
      collections. Rows come from the Wikidata Query Service. Each row keeps
      category archaeology, the museum inventory id, the findspot, the
      catalog date, and a primary catalog URL.
  4b  USGS field-geology measurement reports from the Publications Warehouse:
      Mount St. Helens 1980-1982 strata and erosion, Channeled Scablands and
      Missoula flood hydraulics, and Grand Canyon Tapeats, Coconino, and Muav
      stratigraphy. Each row keeps category observational_science, the USGS
      series or report id, the publication year, abstract metadata, and the
      primary USGS URL.

robots.txt is read first. Requests use a descriptive User-Agent and wait at
least 1.5 seconds, or the site Crawl-delay when that is higher.
query.wikidata.org disallows /sparql for crawlers; that path is the
documented data API and is called as such. pubs.er.usgs.gov redirects the
service path and drops the query string; the same query is sent again to
the redirect target.

The run is resumable. A catalog cache, a fetched-id list, and a
permanent-failure sidecar (stage4a_failed.tsv or stage4b_failed.tsv) are
kept beside the TSV. Ids already fetched or permanently failed are not
requested again. A .done marker is written only when every discovered id
is saved or recorded in that sidecar. --limit samples the catalog with
--seed.

Usage, from the monorepo root:
  python3 db/scripts/harvest_tier2_stage4.py --stage all --limit 10 --seed 20261231
  python3 db/scripts/harvest_tier2_stage4.py --stage all --seed 20261231 --out-dir db/temp/tier2_harvest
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
from datetime import UTC, datetime
from html import unescape
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.tier2 import TIER2_CONTENT_FIELDS  # noqa: E402

USER_AGENT = "MtSinai-SI-Tier2Harvester/1.0 (+https://mt-sin.ai/)"
MIN_INTERVAL_S = 1.5
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
USGS_ENDPOINT = "https://pubs.er.usgs.gov/pubs-services/publication"
USGS_PUBLIC = "https://pubs.usgs.gov/publication/"
DEFAULT_SEED = 20261231
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_S = (2.0, 5.0)
TIMEOUT_S = 90
_TRANSIENT_HTTP = frozenset({408, 429, 500, 502, 503, 504})
_REDIRECT_HTTP = frozenset({301, 302, 303, 307, 308})

# query.wikidata.org robots.txt disallows this path for crawlers.
# Wikidata's data-access page tells API clients to call it with a User-Agent.
_DOCUMENTED_API = {"query.wikidata.org": ("/sparql",)}

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_QID = re.compile(r"^Q[0-9]+$")
_TIME = re.compile(r"^(-?[0-9]+)-[0-9]{2}-[0-9]{2}")
_TAG = re.compile(r"<[^>]+>")
_SHARED_DROP = re.compile(
    r"\b(?:ground water|groundwater|aquifer|hydrogeolog\w*|water quality|leachate|algae|fauna|toxicity|benthic)\b"
)
_TERM = re.compile(r"[^a-z0-9.]+")
_DISCOVERED = re.compile(r"\b(?:discovered|found|excavated)\s+in\s+([0-9]{4})\b", re.IGNORECASE)

# British Museum Q6373, Israel Museum Q46815, Louvre Q19675,
# Istanbul Archaeology Museums Q636978, Metropolitan Museum of Art Q160236,
# Penn Museum Q1285902, Ashmolean Museum Q636400,
# ISAC (Oriental Institute, University of Chicago) Q1276053.
# Kinds: inscription Q1640824, stele Q178743, ostracon Q834459,
# cylinder seal Q1123756, stamp seal Q2342540, clay tablet Q1570005,
# bulla Q7762436, seal impression Q58679993.
_EPIGRAPHY_QUERY = """
SELECT ?item (SAMPLE(?itemLabel) AS ?label)
  (GROUP_CONCAT(DISTINCT ?museumLabel; SEPARATOR="; ") AS ?museums)
  (GROUP_CONCAT(DISTINCT ?inventory; SEPARATOR="; ") AS ?inventories)
  (GROUP_CONCAT(DISTINCT ?materialLabel; SEPARATOR="; ") AS ?materials)
  (GROUP_CONCAT(DISTINCT STR(?inception); SEPARATOR="|") AS ?inceptions)
  (GROUP_CONCAT(DISTINCT ?spotLabel; SEPARATOR="; ") AS ?spots)
  (GROUP_CONCAT(DISTINCT ?langLabel; SEPARATOR="; ") AS ?langs)
  (GROUP_CONCAT(DISTINCT ?kindLabel; SEPARATOR="; ") AS ?kinds)
  (SAMPLE(?desc) AS ?description)
  (GROUP_CONCAT(DISTINCT STR(?url); SEPARATOR="|") AS ?urls)
WHERE {
  {
    VALUES ?root { wd:Q6373 wd:Q46815 wd:Q19675 wd:Q636978 wd:Q160236 wd:Q1285902 wd:Q636400 wd:Q1276053 }
    ?item wdt:P195 ?root .
  } UNION {
    VALUES ?root { wd:Q6373 wd:Q46815 wd:Q19675 wd:Q636978 wd:Q160236 wd:Q1285902 wd:Q636400 wd:Q1276053 }
    ?item wdt:P195 ?part .
    { ?part wdt:P361 ?root } UNION { ?part wdt:P749 ?root }
  }
  ?item wdt:P31 ?kind .
  VALUES ?kind { wd:Q1640824 wd:Q178743 wd:Q834459 wd:Q1123756 wd:Q2342540 wd:Q1570005 wd:Q7762436 wd:Q58679993 }
  OPTIONAL { ?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "en") }
  OPTIONAL { ?root rdfs:label ?museumLabel . FILTER(LANG(?museumLabel) = "en") }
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
  OPTIONAL {
    ?kind rdfs:label ?kindLabel . FILTER(LANG(?kindLabel) = "en")
  }
  OPTIONAL { ?item schema:description ?desc . FILTER(LANG(?desc) = "en") }
  OPTIONAL { ?item wdt:P973 ?url }
  FILTER NOT EXISTS {
    ?item wdt:P571 ?late .
    FILTER(YEAR(?late) >= 500)
  }
  BIND(CONCAT(COALESCE(?itemLabel, ""), " ", COALESCE(?desc, ""), " ", COALESCE(?langLabel, ""), " ", COALESCE(?spotLabel, ""), " ", COALESCE(?kindLabel, "")) AS ?blob)
  FILTER(
    REGEX(COALESCE(?langLabel, ""), "^(Biblical Hebrew|Hebrew|Mishnaic Hebrew|Aramaic|Imperial Aramaic|Akkadian|Assyrian|Sumerian|Egyptian|Middle Egyptian|Late Egyptian|Ancient Egyptian|Demotic|Coptic|Moabite|Phoenician|Ugaritic|Ammonite|Edomite|Old Persian|Elamite|Hurrian|Hittite|Babylonian)$")
    || REGEX(?blob, "(Hebrew|Aramaic|Akkadian|Sumerian|cuneiform|Egyptian|hieroglyph|Demotic|Mesopotam|Babylon|Assyria|Levant|Canaan|Judah|Jerusalem|Phoenician|Ugarit|Moabite|Nineveh|Nimrud|Uruk|Lagash|Mari|Ebla|Amarna|Thebes|Luxor|Sinai|Samaria|Megiddo|Hazor|Lachish|Gezer|Byblos|Persepolis|Elam|Hittite|ostracon|bulla)", "i")
  )
}
GROUP BY ?item
ORDER BY ?item
""".strip()

# USGS numbered-series reports. Maps and journal articles are not in this set.
_USGS_SERIES = frozenset(
    {
        "Professional Paper",
        "Open-File Report",
        "Bulletin",
        "Circular",
        "Scientific Investigations Report",
        "Water Supply Paper",
    }
)
_USGS_PAGE_SIZE = 100

# topic, query params, place, period, assumption flags, keep words, drop words.
_USGS_TOPICS: tuple[tuple[str, tuple[tuple[str, str], ...], str, str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "st_helens",
        (
            ("title", "Mount St. Helens"),
            ("startYear", "1980"),
            ("endYear", "1982"),
            ("subtypeName", "USGS Numbered Series"),
        ),
        "Mount St. Helens, Washington",
        "1980-1982",
        "",
        (
            "sediment",
            "deposit",
            "ash",
            "mudflow",
            "lahar",
            "debris",
            "pyroclastic",
            "tephra",
            "erosion",
            "strat",
            "thickness",
            "volume",
            "mineralog",
            "glacier",
            "flood",
            "toutle",
            "blockage",
            "landslide",
            "radiocarbon",
            "crater",
        ),
        ("alga", "fauna", "toxicity", "benthic", "plotting program", "leachate", "water-quality", "water quality"),
    ),
    (
        "scablands",
        (("q", "Channeled Scabland"), ("subtypeName", "USGS Numbered Series")),
        "Channeled Scablands",
        "",
        "uniformitarianism",
        ("flood", "hydraulic", "discharge", "erosion", "coulee", "inundation", "erratic", "facies", "scabland"),
        ("mars", "kasei"),
    ),
    (
        "missoula",
        (("q", "Missoula flood"), ("subtypeName", "USGS Numbered Series")),
        "Channeled Scablands",
        "",
        "uniformitarianism",
        ("flood", "hydraulic", "discharge", "scabland", "coulee", "inundation"),
        ("mars", "kasei", "missoula county"),
    ),
    (
        "tapeats",
        (("q", "Tapeats Sandstone"), ("subtypeName", "USGS Numbered Series")),
        "Grand Canyon, Arizona",
        "",
        "uniformitarianism",
        ("tapeats", "stratigraph", "sandstone", "formation", "geologic", "paleozoic"),
        ("groundwater", "aquifer", "hydrogeolog", "water-quality", "water quality"),
    ),
    (
        "coconino",
        (("q", "Coconino Sandstone"), ("subtypeName", "USGS Numbered Series")),
        "Grand Canyon region, Arizona",
        "",
        "uniformitarianism",
        ("coconino", "sandstone", "stratigraph", "formation", "geologic", "paleozoic"),
        ("groundwater", "aquifer", "hydrogeolog", "water-quality", "water quality"),
    ),
    (
        "muav",
        (("q", "Muav Limestone"), ("subtypeName", "USGS Numbered Series")),
        "Grand Canyon, Arizona",
        "",
        "uniformitarianism",
        ("muav", "limestone", "stratigraph", "formation", "geologic", "paleozoic"),
        ("groundwater", "aquifer", "hydrogeolog", "water-quality", "water quality"),
    ),
)


class FetchError(Exception):
    """One request failed. The message is a status, not a document body."""

    def __init__(self, url: str, status: int | None, message: str, *, transient: bool) -> None:
        super().__init__(message)
        self.url = url
        self.status = status
        self.transient = transient

    def sidecar_status(self) -> str:
        if self.status is not None:
            return f"HTTP {self.status}"
        return _cell(str(self))[:300]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Leave redirects to the caller so a dropped query string can be restored."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


class PoliteClient:
    """One request at a time per host, with robots.txt, retry, and a 1.5s floor."""

    def __init__(self) -> None:
        self._next_at: dict[str, float] = {}
        self._delay: dict[str, float] = {}
        self._disallow: dict[str, tuple[str, ...]] = {}
        self._ready: set[str] = set()
        self._opener = urllib.request.build_opener(_NoRedirect)
        self._usgs_redirect_noted = False

    def prepare(self, origin: str) -> None:
        """Read robots.txt once. A missing file leaves the 1.5s floor in place."""
        key = origin.rstrip("/")
        if key in self._ready:
            return
        status, body, _headers, final = self._open(f"{key}/robots.txt", accept="text/plain", enforce=False)
        text = body.decode("utf-8", errors="replace")
        if status == 200 and _looks_like_robots(text):
            rules, delay = _parse_robots(text)
            self._disallow[key] = rules
            self._delay[key] = max(MIN_INTERVAL_S, delay)
            shown = ", ".join(rules) if rules else "(none)"
            print(f"[robots] {key} crawl-delay={self._delay[key]:.1f}s disallow={shown} final={final}")
            host = urllib.parse.urlsplit(key).netloc.split(":", 1)[0]
            for allowed in _DOCUMENTED_API.get(host, ()):
                if any(_rule_matches(allowed, rule) for rule in rules):
                    print(
                        f"[robots] {host} disallows {allowed} for crawlers; "
                        "the harvester calls it as the documented data API"
                    )
            final_origin = _origin_of(final)
            if final_origin != key:
                self._disallow[final_origin] = rules
                self._delay[final_origin] = self._delay[key]
                self._ready.add(final_origin)
        else:
            self._disallow[key] = ()
            self._delay[key] = MIN_INTERVAL_S
            print(f"[robots] {key} has no robots.txt (HTTP {status}); interval={MIN_INTERVAL_S:.1f}s")
        self._ready.add(key)
        self._mark_used(key)

    def get_json(self, url: str) -> dict[str, Any]:
        """GET a JSON document. Transient failures are retried."""
        status, body, _headers, final = self._fetch(url, method="GET", data=None, accept="application/json")
        if status != 200:
            raise FetchError(final, status, f"HTTP {status} for {url}", transient=False)
        return _json_object(body, final)

    def post_form(self, url: str, fields: Mapping[str, str], accept: str) -> dict[str, Any]:
        """POST a form body. Used for the Wikidata Query Service."""
        data = urllib.parse.urlencode(fields).encode("utf-8")
        status, body, _headers, final = self._fetch(url, method="POST", data=data, accept=accept)
        if status != 200:
            raise FetchError(final, status, f"HTTP {status} for {url}", transient=False)
        return _json_object(body, final)

    def _fetch(self, url: str, *, method: str, data: bytes | None, accept: str) -> tuple[int, bytes, Mapping[str, str], str]:
        last: FetchError | None = None
        for attempt in range(1, RETRY_ATTEMPTS + 1):
            try:
                return self._open(url, method=method, data=data, accept=accept, enforce=True)
            except FetchError as exc:
                last = exc
                if not exc.transient or attempt == RETRY_ATTEMPTS:
                    raise
                wait = RETRY_BACKOFF_S[attempt - 1]
                print(f"[harvest] retry {attempt}/{RETRY_ATTEMPTS - 1} in {wait:.0f}s after {exc}", file=sys.stderr)
                time.sleep(wait)
        if last is None:
            raise FetchError(url, None, "network error: no attempt", transient=True)
        raise last

    def _open(
        self,
        url: str,
        *,
        method: str = "GET",
        data: bytes | None = None,
        accept: str,
        enforce: bool,
    ) -> tuple[int, bytes, Mapping[str, str], str]:
        current = url
        for _hop in range(2):
            parts = urllib.parse.urlsplit(current)
            if parts.scheme not in ("https", "http") or not parts.netloc:
                raise FetchError(current, None, f"refusing URL {current}", transient=False)
            origin = f"{parts.scheme}://{parts.netloc}"
            host = parts.netloc.split(":", 1)[0]
            path = parts.path or "/"
            if enforce and self._blocked(origin, host, path):
                raise FetchError(current, None, f"robots.txt disallows {current}", transient=False)
            if enforce or path.endswith("/robots.txt"):
                self._wait(origin)
            request = urllib.request.Request(
                current,
                data=data,
                method=method,
                headers={"User-Agent": USER_AGENT, "Accept": accept},
            )
            if data is not None:
                request.add_header("Content-Type", "application/x-www-form-urlencoded")
            try:
                with self._opener.open(request, timeout=TIMEOUT_S) as response:
                    status = int(response.status)
                    payload = response.read()
                    headers = {key.lower(): value for key, value in response.headers.items()}
                    final = response.geturl()
            except urllib.error.HTTPError as exc:
                status = int(exc.code)
                payload = exc.read()
                headers = {key.lower(): value for key, value in exc.headers.items()}
                final = exc.geturl() or current
                if status in _REDIRECT_HTTP:
                    self._mark_used(origin)
                    location = headers.get("location") or ""
                    rebuilt = _restore_query(current, location)
                    if rebuilt != location and not self._usgs_redirect_noted:
                        self._usgs_redirect_noted = True
                        print(
                            "[robots] pubs.er.usgs.gov redirects the publication service and drops "
                            f"the query string; resubmitting on {rebuilt.split('?', 1)[0]}"
                        )
                    if rebuilt == current or rebuilt == "":
                        raise FetchError(current, status, f"HTTP {status} redirect loop", transient=False) from exc
                    current = rebuilt
                    method = "GET"
                    data = None
                    continue
                self._mark_used(origin)
                if status in _TRANSIENT_HTTP:
                    raise FetchError(final, status, f"HTTP {status}", transient=True) from exc
                return status, payload, headers, final
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self._mark_used(origin)
                raise FetchError(current, None, f"network error: {exc}", transient=True) from exc
            self._mark_used(origin)
            return status, payload, headers, final
        raise FetchError(url, None, "too many redirects", transient=False)

    def _blocked(self, origin: str, host: str, path: str) -> bool:
        if origin not in self._ready:
            self.prepare(origin)
        for rule in self._disallow.get(origin, ()):
            if not _rule_matches(path, rule):
                continue
            for allowed in _DOCUMENTED_API.get(host, ()):
                if path == allowed or path.startswith(allowed + "/"):
                    return False
            return True
        return False

    def _wait(self, origin: str) -> None:
        delay = self._delay.get(origin, MIN_INTERVAL_S)
        remaining = self._next_at.get(origin, 0.0) - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        self._next_at[origin] = time.monotonic() + max(delay, MIN_INTERVAL_S)

    def _mark_used(self, origin: str) -> None:
        delay = self._delay.get(origin, MIN_INTERVAL_S)
        self._next_at[origin] = time.monotonic() + max(delay, MIN_INTERVAL_S)


def main(argv: Sequence[str] | None = None) -> int:
    """Harvest the requested Stage 4 slices. Returns 0 when every slice finishes."""
    args = _parse_args(argv)
    out_dir = _resolve_out(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    client = PoliteClient()
    stages = ("4a", "4b") if args.stage == "all" else (args.stage,)
    print("[harvest] metadata only. Inscription texts and PDFs are not stored.")
    print(f"[harvest] stage={args.stage} limit={args.limit if args.limit is not None else 'none'} seed={args.seed}")
    failures = 0
    for stage in stages:
        try:
            if stage == "4a":
                _stage_epigraphy(client, out_dir, args.limit, args.seed)
            else:
                _stage_usgs(client, out_dir, args.limit, args.seed)
        except (FetchError, OSError, RuntimeError, ValueError, urllib.error.URLError) as exc:
            failures += 1
            print(f"[stage{stage}] {exc}", file=sys.stderr)
    return 1 if failures else 0


def _stage_epigraphy(client: PoliteClient, out_dir: Path, limit: int | None, seed: int) -> None:
    """Stage 4a. Expanded museum epigraphy from Wikidata."""
    client.prepare("https://query.wikidata.org")
    records = _cached_records(out_dir, "stage4a_museum_epigraphy", lambda: _discover_epigraphy(client))
    _write_stage(
        out_dir,
        "stage4a_museum_epigraphy",
        "stage4a_failed.tsv",
        "4a",
        records,
        lambda record: str(record["qid"]),
        _epigraphy_row,
        limit,
        seed,
    )


def _stage_usgs(client: PoliteClient, out_dir: Path, limit: int | None, seed: int) -> None:
    """Stage 4b. USGS field-geology reports."""
    client.prepare("https://pubs.er.usgs.gov")
    records = _cached_records(out_dir, "stage4b_usgs_geology", lambda: _discover_usgs(client))
    _write_stage(
        out_dir,
        "stage4b_usgs_geology",
        "stage4b_failed.tsv",
        "4b",
        records,
        lambda record: str(record["index_id"]),
        _usgs_row,
        limit,
        seed,
    )


def _discover_epigraphy(client: PoliteClient) -> list[dict[str, str]]:
    client.prepare("https://query.wikidata.org")
    print("[stage4a] one Wikidata SPARQL catalog query")
    payload = client.post_form(
        WIKIDATA_SPARQL,
        {"query": _EPIGRAPHY_QUERY},
        "application/sparql-results+json",
    )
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
                "kinds": _bind(row, "kinds"),
                "description": _one_line(_bind(row, "description")),
                "urls": _bind(row, "urls"),
            }
        )
    found.sort(key=lambda record: record["qid"])
    print(f"[stage4a] catalog rows={len(found)}")
    return found


def _discover_usgs(client: PoliteClient) -> list[dict[str, str]]:
    client.prepare("https://pubs.er.usgs.gov")
    found: dict[str, dict[str, str]] = {}
    for topic, params, place, period, flags, keep_words, drop_words in _USGS_TOPICS:
        kept = 0
        scanned = 0
        page = 1
        total = 1
        while page <= total:
            query = dict(params)
            query["page_size"] = str(_USGS_PAGE_SIZE)
            query["page_number"] = str(page)
            url = USGS_ENDPOINT + "?" + urllib.parse.urlencode(query)
            payload = client.get_json(url)
            total = _page_count(payload.get("recordCount"), payload.get("pageSize"))
            records = payload.get("records")
            rows: list[Any] = records if isinstance(records, list) else []
            scanned += len(rows)
            for raw in rows:
                if not isinstance(raw, dict):
                    continue
                record = _usgs_record(raw, topic, place, period, flags)
                if record is None or not _usgs_keep(record, keep_words, drop_words):
                    continue
                if record["index_id"] in found:
                    continue
                found[record["index_id"]] = record
                kept += 1
            print(f"[stage4b] {topic} page {page}/{total} kept_new={kept}")
            page += 1
        print(f"[stage4b] {topic} scanned={scanned} kept_new={kept}")
    rows_out = sorted(found.values(), key=lambda record: record["index_id"])
    print(f"[stage4b] catalog rows={len(rows_out)}")
    return rows_out


def _usgs_record(raw: Mapping[str, Any], topic: str, place: str, period: str, flags: str) -> dict[str, str] | None:
    index_id = raw.get("indexId")
    title = raw.get("title")
    if not isinstance(index_id, str) or index_id.strip() == "" or not isinstance(title, str) or title.strip() == "":
        return None
    series = _text_obj(raw.get("seriesTitle"))
    if series not in _USGS_SERIES:
        return None
    year = raw.get("publicationYear")
    year_text = year.strip() if isinstance(year, str) else ""
    abstract_raw = raw.get("docAbstract")
    citation_raw = raw.get("usgsCitation")
    abstract = _clean_abstract(abstract_raw if isinstance(abstract_raw, str) else "")
    citation = _plain_html(citation_raw if isinstance(citation_raw, str) else "")
    return {
        "index_id": index_id.strip(),
        "title": _cell(title),
        "series": series,
        "year": year_text,
        "abstract": abstract,
        "citation": citation,
        "topic": topic,
        "place": place,
        "period": period,
        "flags": flags,
    }


def _usgs_keep(record: Mapping[str, str], keep_words: Sequence[str], drop_words: Sequence[str]) -> bool:
    """Keep a numbered-series report only when the title names the field subject.

    A keyword must begin at a word boundary, so the "ash" inside "Washington"
    does not count. A trailing stem still matches (strat/stratigraphy,
    mineralog/mineralogy). Groundwater and aquifer reports are dropped even
    when they name a Grand Canyon formation or mention the Missoula floods.
    """
    text = _norm_match(f"{record['title']} {record['abstract']}")
    title = _norm_match(record["title"])
    if any(_has_term(text, word) for word in drop_words) or _SHARED_DROP.search(text):
        return False
    if record["topic"] == "st_helens":
        if not _has_term(title, "mount st. helens") and not _has_term(title, "mount st helens"):
            return False
        if record["series"] == "Professional Paper":
            return True
        return any(_has_term(text, word) for word in keep_words)
    if record["topic"] in ("scablands", "missoula"):
        named = _has_term(title, "scabland") or _has_term(title, "missoula flood") or _has_term(title, "lake missoula")
        return named and any(_has_term(text, word) for word in keep_words)
    formation = {"tapeats": "tapeats", "coconino": "coconino", "muav": "muav"}.get(record["topic"], "")
    if formation == "" or not _has_term(title, formation):
        return False
    if _has_term(title, "water in") or _has_term(title, "ground water"):
        return False
    return any(_has_term(text, word) for word in ("stratigraph", "formation", "geologic", "paleozoic", "sedimentary"))


def _write_stage(
    out_dir: Path,
    stem: str,
    failed_name: str,
    label: str,
    records: Sequence[Mapping[str, str]],
    source_id: Any,
    build: Any,
    limit: int | None,
    seed: int,
) -> None:
    done_path = out_dir / f"{stem}.done"
    if done_path.is_file():
        print(f"[stage{label}] already complete ({done_path.name})")
        return
    by_id: dict[str, Mapping[str, str]] = {}
    for record in records:
        by_id[str(source_id(record))] = record
    fetched = _read_ids(out_dir / f"{stem}.fetched")
    failed_path = out_dir / failed_name
    failed = _read_failed(failed_path)
    slugs = _existing_slugs(out_dir / f"{stem}.tsv")
    chosen = _sample(sorted(by_id), limit, seed)
    pending = [item for item in chosen if item not in fetched and item not in failed]
    wrote = 0
    failed_now = 0
    for item in pending:
        try:
            row = build(by_id[item])
        except (ValueError, KeyError) as exc:
            _record_failure(failed_path, failed, item, _cell(str(exc))[:300])
            failed_now += 1
            print(f"[stage{label}] PERMANENT {item}: {exc}", file=sys.stderr)
            continue
        slug = str(row["slug"])
        if slug in slugs:
            _append_id(out_dir / f"{stem}.fetched", item)
            fetched.add(item)
            continue
        _append_row(out_dir / f"{stem}.tsv", row)
        _append_id(out_dir / f"{stem}.fetched", item)
        fetched.add(item)
        slugs.add(slug)
        wrote += 1
    skipped = len(chosen) - len(pending)
    print(
        f"[stage{label}] catalog={len(by_id)} selected={len(chosen)} "
        f"skipped={skipped} wrote={wrote} failed={failed_now}"
    )
    resolved = fetched | failed
    if by_id and set(by_id).issubset(resolved):
        done_path.write_text(f"complete\t{len(by_id)}\n", encoding="utf-8")
        print(f"[stage{label}] wrote {done_path.name}")


def _epigraphy_row(record: Mapping[str, str]) -> dict[str, str]:
    qid = record["qid"]
    label = record["label"]
    if label == "" or label.startswith("http://") or label.startswith("https://"):
        kind = record["kinds"] or "inscription"
        label = f"{kind} {qid}"
    period = _format_times(record["inceptions"])
    discovered = ""
    match = _DISCOVERED.search(record["description"])
    if match is not None:
        discovered = match.group(1)
    parts = [_sentence(label)]
    if record["kinds"]:
        parts.append(f"Cataloged type: {record['kinds']}.")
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
        assumptions_flagged="",
    )


def _usgs_row(record: Mapping[str, str]) -> dict[str, str]:
    index_id = record["index_id"]
    url = USGS_PUBLIC + urllib.parse.quote(index_id)
    citation = record["citation"] or f"U.S. Geological Survey {record['series']} {index_id}."
    if url not in citation:
        source = f"{citation} {url}"
    else:
        source = citation
    abstract = record["abstract"]
    if len(abstract) > 500:
        abstract = abstract[:497].rsplit(" ", 1)[0] + "..."
    parts = [
        f"USGS {record['series']} {index_id}"
        + (f" ({record['year']})" if record["year"] else "")
        + f". { _sentence(record['title']) }"
    ]
    if abstract:
        parts.append(abstract if abstract.endswith(".") else abstract + ".")
    else:
        parts.append("The Publications Warehouse record has no abstract text.")
    period = record["period"]
    if "pleistocene" in f"{record['title']} {record['abstract']}".casefold() and period == "":
        period = "Late Pleistocene"
    return _row(
        slug=f"usgs-{_slug_token(index_id)}",
        category="observational_science",
        title=record["title"],
        summary=" ".join(parts),
        date_discovered=record["year"],
        historical_period=period,
        location=record["place"],
        primary_source=source,
        corroborated_verses="",
        assumptions_flagged=record["flags"],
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
    assumptions_flagged: str,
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
        "assumptions_flagged": assumptions_flagged,
    }
    if cleaned["title"] == "" or cleaned["summary"] == "" or cleaned["primary_source"] == "":
        raise ValueError(f"{slug} is missing title, summary, or primary_source")
    if tuple(cleaned) != TIER2_CONTENT_FIELDS:
        raise ValueError("tier2 row fields drifted from TIER2_CONTENT_FIELDS")
    return cleaned


def _cached_records(out_dir: Path, stem: str, discover: Any) -> list[dict[str, str]]:
    path = out_dir / f"{stem}.catalog.json"
    if path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and payload.get("complete") is True and isinstance(payload.get("records"), list):
            records = _string_records(payload["records"])
            print(f"[{stem}] using cached catalog ({len(records)} rows)")
            return records
    records = discover()
    if not isinstance(records, list):
        raise RuntimeError(f"{stem} discovery did not return a list")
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


def _record_failure(path: Path, known: set[str], source_id: str, status: str) -> None:
    if source_id in known:
        return
    new_file = not path.is_file() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["source_id", "status_or_error", "timestamp"],
            delimiter="\t",
            lineterminator="\n",
            quoting=csv.QUOTE_MINIMAL,
        )
        if new_file:
            writer.writeheader()
        writer.writerow(
            {
                "source_id": _cell(source_id),
                "status_or_error": _cell(status),
                "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
    known.add(source_id)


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


def _read_failed(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError(f"{path} is not LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    found: set[str] = set()
    for row in reader:
        source_id = (row.get("source_id") or "").strip()
        if source_id:
            found.add(source_id)
    return found


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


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


def _page_count(record_count: object, page_size: object) -> int:
    try:
        total = int(record_count) if isinstance(record_count, (int, str)) and not isinstance(record_count, bool) else 0
        size = int(page_size) if isinstance(page_size, (int, str)) and not isinstance(page_size, bool) else _USGS_PAGE_SIZE
    except ValueError:
        return 1
    if size < 1:
        size = _USGS_PAGE_SIZE
    if total < 1:
        return 1
    return max(1, (total + size - 1) // size)


def _json_object(body: bytes, url: str) -> dict[str, Any]:
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(url, None, "response is not JSON", transient=False) from exc
    if not isinstance(payload, dict):
        raise FetchError(url, None, "JSON object expected", transient=False)
    return payload


def _text_obj(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        text = value.get("text")
        if isinstance(text, str):
            return text.strip()
    return ""


def _format_times(raw: str) -> str:
    years: list[str] = []
    for part in raw.split("|"):
        match = _TIME.match(part.strip())
        if match is None:
            continue
        year = int(match.group(1))
        text = str(year) if year > 0 else f"{1 - year} BCE"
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


def _plain_html(value: str) -> str:
    return _cell(unescape(_TAG.sub(" ", value)))


def _clean_abstract(value: str) -> str:
    text = _plain_html(value)
    if text.casefold().strip(" .") in {"no abstract available", "none", "n/a"}:
        return ""
    return text


def _norm_match(value: str) -> str:
    """Lowercase and turn hyphens into spaces so ground-water matches ground water."""
    return " ".join(_TERM.sub(" ", value.casefold()).split())


def _has_term(text: str, term: str) -> bool:
    """True when term starts at a word boundary. A longer letter ending is allowed.

    Hyphens in the term are treated as spaces so water-quality matches the
    normalized text. "ash" matches ash and ashfall, and it does not match the
    "ash" inside "washington".
    """
    normalized = " ".join(part for part in _TERM.sub(" ", term.casefold()).split())
    parts = [re.escape(part) for part in normalized.split() if part]
    if not parts:
        return False
    pattern = r"\b" + r"\s+".join(parts) + r"[a-z]*"
    return re.search(pattern, text) is not None


def _slug_token(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def _looks_like_robots(text: str) -> bool:
    lowered = text.lstrip().lower()
    if lowered.startswith("<!doctype") or lowered.startswith("<html") or "<html" in lowered[:800]:
        return False
    return "user-agent:" in lowered


def _parse_robots(text: str) -> tuple[tuple[str, ...], float]:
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


def _restore_query(original: str, location: str) -> str:
    if location == "":
        return ""
    target = urllib.parse.urljoin(original, location)
    original_parts = urllib.parse.urlsplit(original)
    target_parts = urllib.parse.urlsplit(target)
    if original_parts.query and not target_parts.query:
        target = urllib.parse.urlunsplit(
            (target_parts.scheme, target_parts.netloc, target_parts.path, original_parts.query, target_parts.fragment)
        )
    return target


def _origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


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
    parser = argparse.ArgumentParser(description="Harvest Stage 4 Tier 2 catalog metadata into resumable TSVs.")
    parser.add_argument("--stage", choices=("4a", "4b", "all"), default="all")
    parser.add_argument("--limit", type=_positive, default=None, help="Sample at most N catalog ids per stage.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="Sample seed used when --limit is set.")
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
