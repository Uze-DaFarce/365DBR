#!/usr/bin/env python3
"""Static S.I. packs and the Tier 4 source allowlist. Date seed 20261231.

Two exports must be byte-for-byte identical. The JSON packs must match
Postgres on row count, content_sha256, and the preserved Tier 2 and Tier 3
fields. Seeded samples re-read those rows with parameterized SQL.

Allowlisted domains and YouTube channels are tier 4, label
tier4_trusted_source. Every other http(s) URL is tier None,
beyond_vault_scope. The classifier never returns tier 1, 2, or 3.
GET /api/v1/classify-source is read-only and returns HTTP 400 when the URL
is missing or not http(s).

Usage, from the monorepo root:
  python3 db/scripts/test_si_static_and_tier4.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, LiteralString
from urllib.parse import urlencode

_SEED = 20261231
_SAMPLE = 16
_FLAGGED_SLUG = "bass-rapids-diabase-discordant-isochrons"
_WISDOM_SLUG = "icr-creation-six-days-both-biblical-practical"
_TIER2_ROWS = 1468
_TIER3_ROWS = 8725
_TIER2_CATEGORIES = {
    "archaeology": 375,
    "historical_record": 54,
    "manuscript": 583,
    "observational_science": 456,
}
_TIER3_ORGS = {
    "AiG": 1812,
    "ARJ": 386,
    "CRSQ": 1426,
    "ICR": 5101,
}
_DOMAINS = (
    "answersingenesis.org",
    "answersresearchjournal.org",
    "biblearchaeology.org",
    "biblicalscienceinstitute.com",
    "creation.com",
    "creationresearch.org",
    "crsq.creationresearch.org",
    "gty.org",
    "icr.org",
)
_DOMAIN_ORGS = {
    "answersingenesis.org": "Answers in Genesis",
    "answersresearchjournal.org": "Answers Research Journal",
    "biblearchaeology.org": "Associates for Biblical Research",
    "biblicalscienceinstitute.com": "Biblical Science Institute",
    "creation.com": "Creation Ministries International",
    "creationresearch.org": "Creation Research Society",
    "crsq.creationresearch.org": "Creation Research Society Quarterly",
    "gty.org": "Grace to You",
    "icr.org": "Institute for Creation Research",
}
_CHANNELS = (
    "@answersingenesis",
    "@biblearchaeology",
    "@biblicalscienceinstitute",
    "@creationministries",
    "@gracetoyou",
    "@icrscience",
    "@isgenesishistory",
)
_CHANNEL_ORGS = {
    "@answersingenesis": "Answers in Genesis",
    "@biblearchaeology": "Associates for Biblical Research",
    "@biblicalscienceinstitute": "Biblical Science Institute",
    "@creationministries": "Creation Ministries International",
    "@gracetoyou": "Grace to You",
    "@icrscience": "Institute for Creation Research",
    "@isgenesishistory": "Is Genesis History",
}
_BEYOND_MESSAGE = (
    "Not confirmed within Tiers 1\u20134. Scriptural Intelligence cannot verify this source; "
    "seek the consensus of man elsewhere."
)
_FORBIDDEN = ("mans_opinion_or_speculative", "tier 5", "Tier 5", "tier=5")
_TIER2_ROW_KEYS = frozenset(
    {
        "assumptions_flagged",
        "category",
        "content_sha256",
        "corroborated_verses",
        "date_discovered",
        "historical_period",
        "location",
        "primary_source",
        "slug",
        "summary",
        "title",
        "verification_status",
    }
)
_TIER3_ROW_KEYS = frozenset(
    {
        "author",
        "content_sha256",
        "publish_date",
        "referenced_verses",
        "slug",
        "source_org",
        "summary_meta",
        "title",
        "topic_tags",
        "url",
        "verification_status",
    }
)
_CLASS_KEYS = frozenset(
    {"host", "label", "matched_channel", "matched_domain", "message", "org_name", "scope", "tier", "url"}
)
_TIER2_COUNT: LiteralString = "SELECT COUNT(*)::int AS n FROM tier2_observable_reality"
_TIER3_COUNT: LiteralString = "SELECT COUNT(*)::int AS n FROM tier3_verified_wisdom"
_TIER2_IDENTITIES: LiteralString = """
SELECT slug, primary_source, corroborated_verses, assumptions_flagged, content_sha256
FROM tier2_observable_reality
ORDER BY slug ASC
"""
_TIER3_IDENTITIES: LiteralString = """
SELECT slug, source_org, url, referenced_verses, content_sha256
FROM tier3_verified_wisdom
ORDER BY slug ASC
"""
_TIER2_SAMPLE: LiteralString = """
SELECT
    slug,
    category,
    title,
    summary,
    date_discovered,
    historical_period,
    location,
    primary_source,
    corroborated_verses,
    assumptions_flagged,
    verification_status,
    content_sha256
FROM tier2_observable_reality
WHERE slug = ANY(%s)
"""
_TIER3_SAMPLE: LiteralString = """
SELECT
    slug,
    source_org,
    title,
    author,
    publish_date,
    url,
    summary_meta,
    topic_tags,
    referenced_verses,
    verification_status,
    content_sha256
FROM tier3_verified_wisdom
WHERE slug = ANY(%s)
"""


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.connection import get_connection
    from query.tier4 import (
        BEYOND_VAULT_MESSAGE,
        classify_external_source,
        load_trusted_channels,
        load_trusted_domains,
    )

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI static packs and Tier 4 allowlist ===")
    export_script = root / "db" / "scripts" / "export_si_static.py"
    first = _run_export(export_script, root)
    check("first export exits 0", first.returncode == 0, _tail(first))
    if first.returncode != 0:
        print("=" * 40)
        print(f"FAILED: {failures}")
        return 1
    before = _snapshot_exports(root)
    second = _run_export(export_script, root)
    after = _snapshot_exports(root)
    check("second export exits 0", second.returncode == 0, _tail(second))
    check(
        "two exports are byte-for-byte identical",
        before == after and all(len(payload) > 0 for payload in before.values()),
        " ".join(f"{name}={hashlib.sha256(payload).hexdigest()[:12]}" for name, payload in sorted(after.items())),
    )
    for name, payload in sorted(after.items()):
        print(f"  FILE {name} bytes={len(payload)} sha256={hashlib.sha256(payload).hexdigest()}")

    conn = get_connection()
    try:
        conn.read_only = True
        _parity(check, conn, after)
    finally:
        conn.close()

    _allowlist(check, root, classify_external_source, load_trusted_domains, load_trusted_channels, BEYOND_VAULT_MESSAGE)
    _http(check, root, classify_external_source)

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _parity(check: Any, conn: Any, files: dict[str, bytes]) -> None:
    tier2_raw = files.get("tier2_observable_reality.json")
    tier3_raw = files.get("tier3_verified_wisdom.json")
    manifest_raw = files.get("si_manifest.json")
    check("export files are present", tier2_raw is not None and tier3_raw is not None and manifest_raw is not None)
    if tier2_raw is None or tier3_raw is None or manifest_raw is None:
        return
    tier2 = _parse_pack(tier2_raw)
    tier3 = _parse_pack(tier3_raw)
    manifest = _parse_manifest(manifest_raw)
    check("tier2 pack is canonical LF JSON", tier2 is not None and _canonical(tier2) == tier2_raw)
    check("tier3 pack is canonical LF JSON", tier3 is not None and _canonical(tier3) == tier3_raw)
    check("manifest is canonical LF JSON", manifest is not None and _canonical(manifest) == manifest_raw)
    if not isinstance(tier2, dict) or not isinstance(tier3, dict) or not isinstance(manifest, dict):
        return

    tier2_rows = _row_list(tier2.get("rows"))
    tier3_rows = _row_list(tier3.get("rows"))
    tier2_meta = tier2.get("metadata")
    tier3_meta = tier3.get("metadata")
    check(
        "tier2 metadata locks 1468 rows and category counts",
        isinstance(tier2_meta, dict)
        and tier2_meta.get("table") == "tier2_observable_reality"
        and tier2_meta.get("row_count") == _TIER2_ROWS
        and tier2_meta.get("category_counts") == _TIER2_CATEGORIES
        and len(tier2_rows) == _TIER2_ROWS,
    )
    check(
        "tier3 metadata locks 8725 metadata rows and source counts",
        isinstance(tier3_meta, dict)
        and tier3_meta.get("table") == "tier3_verified_wisdom"
        and tier3_meta.get("row_count") == _TIER3_ROWS
        and tier3_meta.get("source_org_counts") == _TIER3_ORGS
        and len(tier3_rows) == _TIER3_ROWS
        and all("body" not in row and "article" not in row and "created_at" not in row for row in tier3_rows),
    )
    check(
        "manifest checksums and breakdowns match the packs",
        _manifest_ok(manifest, tier2_raw, tier3_raw),
    )
    check("tier2 pack keys stay on the content columns", all(set(row) == _TIER2_ROW_KEYS for row in tier2_rows))
    check("tier3 pack keys stay on the metadata columns", all(set(row) == _TIER3_ROW_KEYS for row in tier3_rows))

    with conn.cursor() as cur:
        tier2_count = _count(cur, _TIER2_COUNT)
        tier3_count = _count(cur, _TIER3_COUNT)
        tier2_live = _identities(cur, _TIER2_IDENTITIES, ("primary_source", "corroborated_verses", "assumptions_flagged"))
        tier3_live = _identities(cur, _TIER3_IDENTITIES, ("source_org", "url", "referenced_verses"))
    check("Postgres tier2 count is 1468", tier2_count == _TIER2_ROWS, str(tier2_count))
    check("Postgres tier3 count is 8725", tier3_count == _TIER3_ROWS, str(tier3_count))
    check(
        "every Tier 2 slug, source, verses, flags, and sha256 matches Postgres",
        _same_identities(tier2_rows, tier2_live, ("primary_source", "corroborated_verses", "assumptions_flagged")),
    )
    check(
        "every Tier 3 slug, org, url, verses, and sha256 matches Postgres",
        _same_identities(tier3_rows, tier3_live, ("source_org", "url", "referenced_verses")),
    )

    rng = random.Random(_SEED)
    tier2_slugs = [str(row.get("slug")) for row in tier2_rows]
    tier3_slugs = [str(row.get("slug")) for row in tier3_rows]
    tier2_draw = rng.sample(tier2_slugs, _SAMPLE)
    tier3_draw = rng.sample(tier3_slugs, _SAMPLE)
    if _FLAGGED_SLUG not in tier2_draw:
        tier2_draw.append(_FLAGGED_SLUG)
    if _WISDOM_SLUG not in tier3_draw:
        tier3_draw.append(_WISDOM_SLUG)
    with conn.cursor() as cur:
        cur.execute(_TIER2_SAMPLE, (tier2_draw,))
        tier2_sample = cur.fetchall()
        cur.execute(_TIER3_SAMPLE, (tier3_draw,))
        tier3_sample = cur.fetchall()
    by_tier2 = {str(row.get("slug")): row for row in tier2_rows}
    by_tier3 = {str(row.get("slug")): row for row in tier3_rows}
    tier2_hits = _sample_matches(tier2_sample, by_tier2, _TIER2_ROW_KEYS)
    tier3_hits = _sample_matches(tier3_sample, by_tier3, _TIER3_ROW_KEYS)
    check(
        "seed 20261231 Tier 2 spot-checks match Postgres",
        tier2_hits == len(tier2_draw) and len(tier2_sample) == len(tier2_draw),
        f"matched={tier2_hits} drawn={len(tier2_draw)}",
    )
    check(
        "seed 20261231 Tier 3 spot-checks match Postgres",
        tier3_hits == len(tier3_draw) and len(tier3_sample) == len(tier3_draw),
        f"matched={tier3_hits} drawn={len(tier3_draw)}",
    )
    flagged = by_tier2.get(_FLAGGED_SLUG)
    flagged_flags = flagged.get("assumptions_flagged") if isinstance(flagged, dict) else None
    check(
        "flagged Tier 2 row keeps assumptions_flagged",
        isinstance(flagged_flags, list) and len(flagged_flags) > 0 and all(isinstance(flag, str) for flag in flagged_flags),
        _FLAGGED_SLUG,
    )


def _allowlist(
    check: Any,
    root: Path,
    classify_external_source: Any,
    load_trusted_domains: Any,
    load_trusted_channels: Any,
    beyond_message: str,
) -> None:
    raw = (root / "db" / "data" / "tier4_trusted_domains.tsv").read_bytes()
    channel_raw = (root / "db" / "data" / "tier4_trusted_channels.tsv").read_bytes()
    check("Tier 4 domain TSV is LF-only UTF-8", raw.startswith(b"domain\t") and b"\r" not in raw and raw.endswith(b"\n"))
    check(
        "Tier 4 channel TSV is LF-only UTF-8",
        channel_raw.startswith(b"handle\t") and b"\r" not in channel_raw and channel_raw.endswith(b"\n"),
    )
    domain_text = raw.decode("utf-8")
    for banned in ("pubs.usgs.gov", "ntvmr.uni-muenster.de", "deadseascrolls.org.il", "wikidata.org", "youtube.com"):
        check(f"Tier 4 domains omit {banned}", banned not in domain_text)
    rows = load_trusted_domains()
    domains = tuple(row.domain for row in rows)
    check(
        "Tier 4 allowlist is the nine vetted domains",
        domains == _DOMAINS and all(row.tier_rank == 4 and row.scope == "verified_wisdom" for row in rows),
        str(domains),
    )
    channels = load_trusted_channels()
    handles = tuple(row.handle for row in channels)
    check(
        "Tier 4 channel allowlist is the seven vetted handles",
        handles == _CHANNELS and all(row.scope == "verified_wisdom" for row in channels),
        str(handles),
    )
    check("stop message is the beyond-vault sentence", beyond_message == _BEYOND_MESSAGE)
    _no_removed_fallback(check, root)
    first = classify_external_source("https://icr.org/article/foo")
    second = classify_external_source("https://icr.org/article/foo")
    check("classifier is deterministic", first == second and first.as_dict() == second.as_dict())
    for domain in _DOMAINS:
        apex = classify_external_source(f"https://{domain}/vault-check")
        child = classify_external_source(f"https://www.{domain}/vault-check")
        check(
            f"{domain} is tier 4",
            apex.tier == 4
            and apex.label == "tier4_trusted_source"
            and apex.matched_domain == domain
            and apex.matched_channel is None
            and apex.message is None
            and apex.host == domain
            and apex.org_name == _DOMAIN_ORGS[domain]
            and apex.scope == "verified_wisdom",
        )
        check(
            f"www.{domain} stays on that Tier 4 domain",
            child.tier == 4
            and child.label == "tier4_trusted_source"
            and child.matched_domain == domain
            and child.host == f"www.{domain}",
        )
    quarterly = classify_external_source("https://crsq.creationresearch.org/id/eprint/1856/")
    parent = classify_external_source("https://www.creationresearch.org/about")
    check(
        "CRSQ host wins over the parent society host",
        quarterly.matched_domain == "crsq.creationresearch.org"
        and quarterly.org_name == "Creation Research Society Quarterly"
        and parent.matched_domain == "creationresearch.org"
        and parent.org_name == "Creation Research Society",
    )
    for handle in _CHANNELS:
        channel = classify_external_source(f"https://www.youtube.com/{handle}/videos")
        check(
            f"{handle} is a Tier 4 channel",
            channel.tier == 4
            and channel.label == "tier4_trusted_source"
            and channel.matched_channel == handle
            and channel.matched_domain is None
            and channel.org_name == _CHANNEL_ORGS[handle]
            and channel.scope == "verified_wisdom"
            and channel.message is None
            and channel.host == "www.youtube.com",
        )
    genesis = classify_external_source("HTTPS://WWW.YOUTUBE.COM/@IsGenesisHistory")
    mobile = classify_external_source("https://m.youtube.com/@icrscience")
    apex_channel = classify_external_source("https://youtube.com/@answersingenesis")
    check(
        "channel handle match is case-insensitive",
        genesis.tier == 4 and genesis.matched_channel == "@isgenesishistory" and genesis.host == "www.youtube.com",
    )
    check(
        "m.youtube.com and youtube.com channel hosts stay tier 4",
        mobile.tier == 4
        and mobile.host == "m.youtube.com"
        and mobile.matched_channel == "@icrscience"
        and apex_channel.tier == 4
        and apex_channel.host == "youtube.com"
        and apex_channel.matched_channel == "@answersingenesis",
    )
    untrusted = (
        "https://www.deadseascrolls.org.il/explore-the-archive/manuscript/1Q1-1",
        "http://pubs.usgs.gov/publication/cir850A",
        "HTTPS://ntvmr.uni-muenster.de/community/modules/papyri/",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/",
        "https://www.youtube.com/@not-a-vetted-channel",
        "https://www.wikidata.org/wiki/Q42",
        "https://example.com/opinion",
        "https://icr.org.evil.com/article",
        "https://noticr.org/",
        "https://www.louvre.fr/en",
        "https://pubs.er.usgs.gov/pubs-services/publication",
    )
    for url in untrusted:
        classified = classify_external_source(url)
        check(
            f"unlisted source stays beyond_vault_scope {classified.host}",
            classified.tier is None
            and classified.label == "beyond_vault_scope"
            and classified.message == _BEYOND_MESSAGE
            and classified.matched_domain is None
            and classified.matched_channel is None
            and classified.org_name is None
            and classified.scope is None
            and classified.tier not in (1, 2, 3, 4),
        )
    for url in ("", "   ", "icr.org", "ftp://icr.org/a", "https://", "javascript:alert(1)", "https://icr.org/a b"):
        check(f"invalid URL raises ValueError {url!r}", _raises_value(classify_external_source, url))


def _no_removed_fallback(check: Any, root: Path) -> None:
    paths = (
        root / "db" / "query" / "tier4.py",
        root / "db" / "query" / "seven_checks.py",
        root / "db" / "query" / "engine.py",
        root / "db" / "scripts" / "serve_query_api.py",
        root / "db" / "data" / "tier4_trusted_domains.tsv",
        root / "db" / "data" / "tier4_trusted_channels.tsv",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        hits = [token for token in _FORBIDDEN if token in text]
        check(f"{path.name} has no removed fallback label", hits == [], " ".join(hits))


def _http(check: Any, root: Path, classify_external_source: Any) -> None:
    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        code, health = _get(f"{base}/api/v1/health")
        check(
            "existing GET /api/v1/health still answers",
            code == 200 and health.get("ok") is True and isinstance(health.get("tier2_observable_reality"), int),
            f"code={code}",
        )
        trusted = "https://www.icr.org/article/age-earth-atmosphere-helium/"
        direct = classify_external_source(trusted).as_dict()
        code, body = _get(f"{base}/api/v1/classify-source?{urlencode({'url': trusted})}")
        echoed = dict(body)
        ok = echoed.pop("ok", None)
        check(
            "GET classify-source trusted domain",
            code == 200 and ok is True and echoed == direct and body.get("tier") == 4 and body.get("label") == "tier4_trusted_source",
            f"code={code} tier={body.get('tier')}",
        )
        unknown = "https://www.wikidata.org/wiki/Q42"
        direct_unknown = classify_external_source(unknown).as_dict()
        code, unknown_body = _get(f"{base}/api/v1/classify-source?{urlencode({'url': unknown})}")
        unknown_echo = dict(unknown_body)
        unknown_ok = unknown_echo.pop("ok", None)
        check(
            "GET classify-source unlisted domain",
            code == 200
            and unknown_ok is True
            and unknown_echo == direct_unknown
            and unknown_body.get("tier") is None
            and unknown_body.get("label") == "beyond_vault_scope"
            and unknown_body.get("message") == _BEYOND_MESSAGE,
            f"code={code}",
        )
        channel_url = "https://www.youtube.com/@isgenesishistory"
        direct_channel = classify_external_source(channel_url).as_dict()
        code, channel_body = _get(f"{base}/api/v1/classify-source?{urlencode({'url': channel_url})}")
        channel_echo = dict(channel_body)
        channel_ok = channel_echo.pop("ok", None)
        check(
            "GET classify-source vetted channel",
            code == 200
            and channel_ok is True
            and channel_echo == direct_channel
            and channel_body.get("tier") == 4
            and channel_body.get("matched_channel") == "@isgenesishistory",
            f"code={code}",
        )
        watch_url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        code, watch_body = _get(f"{base}/api/v1/classify-source?{urlencode({'url': watch_url})}")
        check(
            "GET classify-source generic YouTube watch URL",
            code == 200
            and watch_body.get("ok") is True
            and watch_body.get("tier") is None
            and watch_body.get("label") == "beyond_vault_scope"
            and watch_body.get("message") == _BEYOND_MESSAGE,
            f"code={code}",
        )
        code, aig = _get(f"{base}/api/v1/classify-source?{urlencode({'url': 'https://answersingenesis.org/genesis/'})}")
        check(
            "GET classify-source answersingenesis.org",
            code == 200 and aig.get("tier") == 4 and aig.get("matched_domain") == "answersingenesis.org" and set(aig) == _CLASS_KEYS | {"ok"},
            f"code={code}",
        )
        for path in (
            "/api/v1/classify-source",
            "/api/v1/classify-source?url=",
            "/api/v1/classify-source?url=%20",
            "/api/v1/classify-source?url=notaurl",
            "/api/v1/classify-source?url=ftp%3A%2F%2Ficr.org%2Fa",
            "/api/v1/classify-source?url=https%3A%2F%2Ficr.org%2Fa&url=https%3A%2F%2Fexample.com",
        ):
            code, err = _get(f"{base}{path}")
            check(f"HTTP 400 {path}", code == 400 and err.get("ok") is False and _clean_error(err), f"code={code} body={err}")
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("classify-source server thread stopped", not thread.is_alive())


def _run_export(script: Path, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script)],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )


def _snapshot_exports(root: Path) -> dict[str, bytes]:
    directory = root / "db" / "exports" / "si"
    names = ("tier2_observable_reality.json", "tier3_verified_wisdom.json", "si_manifest.json")
    return {name: (directory / name).read_bytes() for name in names}


def _parse_pack(payload: bytes) -> dict[str, Any] | None:
    if payload.startswith(b"\xef\xbb\xbf") or b"\r" in payload or payload.count(b"\n") != 1 or not payload.endswith(b"\n"):
        return None
    try:
        parsed: object = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or set(parsed) != {"metadata", "rows"}:
        return None
    return parsed


def _parse_manifest(payload: bytes) -> dict[str, Any] | None:
    if payload.startswith(b"\xef\xbb\xbf") or b"\r" in payload or payload.count(b"\n") != 1 or not payload.endswith(b"\n"):
        return None
    try:
        parsed: object = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or set(parsed) != {"files", "tiers"}:
        return None
    return parsed


def _canonical(document: object) -> bytes:
    text = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return (text + "\n").encode("utf-8")


def _manifest_ok(manifest: dict[str, Any], tier2_raw: bytes, tier3_raw: bytes) -> bool:
    files = manifest.get("files")
    tiers = manifest.get("tiers")
    if not isinstance(files, list) or len(files) != 2 or not isinstance(tiers, dict):
        return False
    expected = {
        "db/exports/si/tier2_observable_reality.json": (hashlib.sha256(tier2_raw).hexdigest(), len(tier2_raw), _TIER2_ROWS),
        "db/exports/si/tier3_verified_wisdom.json": (hashlib.sha256(tier3_raw).hexdigest(), len(tier3_raw), _TIER3_ROWS),
    }
    seen: dict[str, tuple[str, int, int]] = {}
    for item in files:
        if not isinstance(item, dict) or set(item) != {"bytes", "path", "rows", "sha256"}:
            return False
        path = item.get("path")
        digest = item.get("sha256")
        size = item.get("bytes")
        rows = item.get("rows")
        if not isinstance(path, str) or not isinstance(digest, str) or isinstance(size, bool) or not isinstance(size, int):
            return False
        if isinstance(rows, bool) or not isinstance(rows, int):
            return False
        seen[path] = (digest, size, rows)
    tier2 = tiers.get("tier2_observable_reality")
    tier3 = tiers.get("tier3_verified_wisdom")
    return (
        seen == expected
        and isinstance(tier2, dict)
        and tier2.get("rows") == _TIER2_ROWS
        and tier2.get("category_counts") == _TIER2_CATEGORIES
        and isinstance(tier3, dict)
        and tier3.get("rows") == _TIER3_ROWS
        and tier3.get("source_org_counts") == _TIER3_ORGS
    )


def _row_list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _count(cur: Any, sql: LiteralString) -> int:
    cur.execute(sql)
    row = cur.fetchone()
    if not isinstance(row, dict):
        return -1
    value = row.get("n")
    if isinstance(value, bool) or not isinstance(value, int):
        return -1
    return value


def _identities(cur: Any, sql: LiteralString, fields: tuple[str, ...]) -> list[tuple[Any, ...]]:
    cur.execute(sql)
    fetched = cur.fetchall()
    found: list[tuple[Any, ...]] = []
    for item in fetched:
        if not isinstance(item, dict):
            continue
        digest = item.get("content_sha256")
        if isinstance(digest, str):
            digest = digest.rstrip(" ")
        found.append((item.get("slug"), digest, *tuple(_jsonish(item.get(name)) for name in fields)))
    return found


def _same_identities(rows: list[dict[str, Any]], live: list[tuple[Any, ...]], fields: tuple[str, ...]) -> bool:
    if len(rows) != len(live):
        return False
    for row, item in zip(rows, live, strict=True):
        digest = row.get("content_sha256")
        expected = (row.get("slug"), digest, *tuple(row.get(name) for name in fields))
        if item != expected:
            return False
    return True


def _sample_matches(fetched: Any, packed: dict[str, dict[str, Any]], keys: frozenset[str]) -> int:
    if not isinstance(fetched, list):
        return 0
    matched = 0
    for item in fetched:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        if not isinstance(slug, str):
            continue
        exported = packed.get(slug)
        if exported is None or set(exported) != keys:
            continue
        if all(exported.get(key) == _jsonish(item.get(key)) for key in keys):
            matched += 1
    return matched


def _jsonish(value: object) -> object:
    if isinstance(value, str):
        stripped = value.rstrip(" ")
        if len(stripped) == 64 and stripped != value and all(char in "0123456789abcdef" for char in stripped):
            return stripped
    return value


def _raises_value(classify_external_source: Any, url: str) -> bool:
    try:
        classify_external_source(url)
    except ValueError:
        return True
    return False


def _clean_error(body: dict[str, Any]) -> bool:
    encoded = json.dumps(body)
    return "Traceback" not in encoded and 'File "' not in encoded and isinstance(body.get("error"), str)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-static-test"})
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


def _load_server(root: Path) -> Any:
    spec = importlib.util.spec_from_file_location("serve_query_api_tier4", root / "db" / "scripts" / "serve_query_api.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tail(completed: subprocess.CompletedProcess[str]) -> str:
    text = (completed.stderr or completed.stdout or "").strip()
    if len(text) > 500:
        return text[-500:]
    return text or f"exit {completed.returncode}"


if __name__ == "__main__":
    sys.exit(main())
