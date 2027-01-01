#!/usr/bin/env python3
"""Unified vault query and read-only /api/v1 routes. Date seed 20261231.

Tier 1 speaks before Tier 2 or Tier 3 are attached. Silence sets
bleed_blocked and returns matching lower tiers as labeled provenance.
The HTTP checks use an ephemeral localhost port and shut the server down
in finally.

Usage, from the monorepo root:
  python3 db/scripts/test_si_engine_api.py
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any, LiteralString
from urllib.parse import urlencode

_SEED = 20261231
_SPEAKING = "For in six days the LORD made heaven and earth"
_SILENT_PHRASE = "Mount St. Helens"
_FLAGGED_SLUG = "bass-rapids-diabase-discordant-isochrons"
_WISDOM_SLUG = "icr-creation-six-days-both-biblical-practical"
_WORD = re.compile(r"[A-Za-z]{4,}")
_FLAGGED_TITLES: LiteralString = """
SELECT slug, title, assumptions_flagged
FROM tier2_observable_reality
WHERE verification_status = 'verified'
  AND cardinality(assumptions_flagged) > 0
ORDER BY slug
"""


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import query_vault as exported_query_vault
    from query.connection import get_connection
    from query.engine import query_vault
    from query.tier2 import get_tier2_for_verses, search_tier2
    from query.tier3 import search_tier3

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI unified query engine and vault API ===")
    check("query_vault is exported", exported_query_vault is query_vault)

    rng = random.Random(_SEED)
    token = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(16))
    conn = get_connection()
    try:
        conn.read_only = True
        _speaking(check, conn, query_vault, get_tier2_for_verses)
        _silent(check, conn, query_vault, search_tier2, search_tier3)
        _seeded(check, conn, query_vault, search_tier2, rng, token)
    finally:
        conn.close()

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, query_vault)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("vault API thread stopped", not thread.is_alive())

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _speaking(check: Any, conn: Any, query_vault: Any, get_tier2_for_verses: Any) -> None:
    first = query_vault(_SPEAKING, limit_t1=5, limit_t2=100, limit_t3=20)
    second = query_vault(_SPEAKING, limit_t1=5, limit_t2=100, limit_t3=20)
    check("speaking payload is deterministic", first == second)
    check("speaking payload is JSON", _json_ok(first))
    check(
        "Tier 1 speaking status",
        first.get("status") == "tier1_speaks" and first.get("bleed_blocked") is False and first.get("reason") is None,
        str(first.get("status")),
    )
    tier1_hits = _hits(first)
    tier2 = _rows(first, "tier2")
    tier3 = _rows(first, "tier3")
    check(
        "tiers stay separated",
        all(item.get("tier") == 1 and "assumptions_flagged" not in item and item.get("kind") != "verified_wisdom" for item in tier1_hits)
        and all(item.get("tier") == 2 and item.get("kind") != "verified_wisdom" for item in tier2)
        and all(item.get("tier") == 3 and item.get("kind") == "verified_wisdom" for item in tier3)
        and {1} == {item.get("tier") for item in tier1_hits}
        and {2} == {item.get("tier") for item in tier2}
        and {3} == {item.get("tier") for item in tier3},
        f"t1={len(tier1_hits)} t2={len(tier2)} t3={len(tier3)}",
    )
    verse_ids = {item.get("verse_id") for item in tier1_hits}
    check("EXO.20.11 is in the Tier 1 hits", "EXO.20.11" in verse_ids, str(sorted(str(item) for item in verse_ids)))
    live = {row.slug: row for row in get_tier2_for_verses(conn, ["EXO.20.11"])}
    flagged = live.get(_FLAGGED_SLUG)
    found = next((item for item in tier2 if item.get("slug") == _FLAGGED_SLUG), None)
    flagged_flags = getattr(flagged, "assumptions_flagged", None)
    flagged_source = getattr(flagged, "primary_source", None)
    flags_ok = (
        isinstance(flagged_flags, tuple)
        and isinstance(found, dict)
        and found.get("tier") == 2
        and found.get("assumptions_flagged") == list(flagged_flags)
        and found.get("primary_source") == flagged_source
        and len(flagged_flags) > 0
    )
    check("Tier 2 keeps assumptions_flagged and primary_source", flags_ok, _FLAGGED_SLUG)
    wisdom = next((item for item in tier3 if item.get("slug") == _WISDOM_SLUG), None)
    check(
        "Tier 3 stays verified-wisdom metadata",
        isinstance(wisdom, dict)
        and wisdom.get("tier") == 3
        and wisdom.get("kind") == "verified_wisdom"
        and isinstance(wisdom.get("summary_meta"), str)
        and wisdom.get("summary_meta") != "",
        _WISDOM_SLUG,
    )
    audit = first.get("audit")
    present = sorted({flag for item in tier2 for flag in item.get("assumptions_flagged", [])})
    check(
        "audit counts match the separated rows",
        isinstance(audit, dict)
        and audit.get("tier1_count") == len(tier1_hits)
        and audit.get("tier2_count") == len(tier2)
        and audit.get("tier3_count") == len(tier3)
        and audit.get("bleed_blocked") is False
        and audit.get("assumptions_flagged_present") == present
        and "known_initial_conditions" in present,
        str(audit.get("assumptions_flagged_present") if isinstance(audit, dict) else None),
    )


def _silent(check: Any, conn: Any, query_vault: Any, search_tier2: Any, search_tier3: Any) -> None:
    would_tier2 = search_tier2(conn, _SILENT_PHRASE, limit=10)
    would_tier3 = search_tier3(conn, _SILENT_PHRASE, limit=10)
    check(
        "Mount St. Helens has subordinate rows to label",
        len(would_tier2) > 0 and len(would_tier3) > 0 and all(row.tier == 2 for row in would_tier2),
        f"t2={len(would_tier2)} t3={len(would_tier3)}",
    )
    payload = query_vault(_SILENT_PHRASE)
    check("silent payload is JSON", _json_ok(payload))
    reason = payload.get("reason")
    tier2 = payload.get("tier2")
    tier3 = payload.get("tier3")
    flags = sorted({flag for item in tier2 for flag in item.get("assumptions_flagged", [])}) if isinstance(tier2, list) else []
    check(
        "Tier 1 silence returns labeled Tier 2 and Tier 3 provenance",
        payload.get("status") == "tier1_silent"
        and payload.get("bleed_blocked") is True
        and isinstance(tier2, list)
        and len(tier2) > 0
        and isinstance(tier3, list)
        and len(tier3) > 0
        and all(item.get("tier") == 2 and item.get("provenance") == "tier2" and item.get("scriptural_authority") is False for item in tier2)
        and all(item.get("tier") == 3 and item.get("provenance") == "tier3" and item.get("scriptural_authority") is False for item in tier3)
        and isinstance(reason, str)
        and "Tier 1 is silent" in reason,
        str(reason),
    )
    audit = payload.get("audit")
    check(
        "silent audit records the block and the provenance counts",
        isinstance(audit, dict)
        and audit.get("bleed_blocked") is True
        and audit.get("tier2_count") == len(tier2)
        and audit.get("tier3_count") == len(tier3)
        and audit.get("assumptions_flagged_present") == flags,
    )


def _seeded(check: Any, conn: Any, query_vault: Any, search_tier2: Any, rng: random.Random, token: str) -> None:
    rows = _flagged_titles(conn)
    check("seed pool has flagged Tier 2 titles", len(rows) >= 3, str(len(rows)))
    if len(rows) >= 3:
        for slug, title, flags in rng.sample(rows, 3):
            hits = search_tier2(conn, title, limit=100)
            hit = next((row for row in hits if row.slug == slug), None)
            check(
                f"seeded Tier 2 {slug} keeps assumptions_flagged",
                hit is not None and hit.tier == 2 and hit.assumptions_flagged == flags and len(flags) > 0,
                title[:80],
            )
    silent = query_vault(token, limit_t1=5, limit_t2=5, limit_t3=5)
    check(
        f"seeded token {token} is bleed-blocked",
        silent.get("status") == "tier1_silent" and silent.get("bleed_blocked") is True and silent.get("tier2") == [] and silent.get("tier3") == [],
    )


def _http(check: Any, base: str, query_vault: Any) -> None:
    code, health = _get(f"{base}/api/v1/health")
    print("  health " + json.dumps(health, sort_keys=True))
    counts_ok = (
        code == 200
        and health.get("ok") is True
        and isinstance(health.get("tier1_verses"), int)
        and health.get("tier1_verses", 0) > 30000
        and isinstance(health.get("tier2_observable_reality"), int)
        and health.get("tier2_observable_reality", 0) > 0
        and isinstance(health.get("tier3_verified_wisdom"), int)
        and health.get("tier3_verified_wisdom", 0) > 0
    )
    check("GET /api/v1/health", counts_ok, f"code={code}")

    code, old = _get(f"{base}/health")
    check("existing GET /health still answers", code == 200 and old.get("ok") is True, f"code={code}")

    direct = query_vault(_SILENT_PHRASE)
    query = urlencode({"q": _SILENT_PHRASE, "limit_t1": 10, "limit_t2": 10, "limit_t3": 10})
    code, body = _get(f"{base}/api/v1/query?{query}")
    echoed = dict(body)
    ok = echoed.pop("ok", None)
    echo_tier2 = echoed.get("tier2")
    check(
        "GET /api/v1/query silent round-trip",
        code == 200
        and ok is True
        and echoed == direct
        and echoed.get("bleed_blocked") is True
        and isinstance(echo_tier2, list)
        and len(echo_tier2) > 0,
        f"code={code} status={body.get('status')}",
    )

    tier2_query = urlencode({"q": "Bass Rapids Diabase", "category": "observational_science", "verse_id": "EXO.20.11", "limit": 20})
    code, tier2 = _get(f"{base}/api/v1/tier2?{tier2_query}")
    rows = tier2.get("rows")
    flagged = next((item for item in rows if item.get("slug") == _FLAGGED_SLUG), None) if isinstance(rows, list) else None
    check(
        "GET /api/v1/tier2 category and verse filters",
        code == 200
        and tier2.get("ok") is True
        and isinstance(flagged, dict)
        and flagged.get("tier") == 2
        and isinstance(flagged.get("assumptions_flagged"), list)
        and len(flagged.get("assumptions_flagged", [])) > 0
        and isinstance(flagged.get("primary_source"), str),
        f"code={code} count={tier2.get('count')}",
    )
    blocked = urlencode({"q": "Bass Rapids Diabase", "verse_id": "GEN.1.1", "limit": 20})
    code, missed = _get(f"{base}/api/v1/tier2?{blocked}")
    raw_rows = missed.get("rows")
    missed_rows = raw_rows if isinstance(raw_rows, list) else []
    check(
        "Tier 2 verse filter excludes a different verse",
        code == 200 and all(isinstance(item, dict) and item.get("slug") != _FLAGGED_SLUG for item in missed_rows),
        f"count={missed.get('count')}",
    )

    tier3_query = urlencode({"q": "In the beginning", "source_org": "AiG", "limit": 5})
    code, tier3 = _get(f"{base}/api/v1/tier3?{tier3_query}")
    wisdom_rows = tier3.get("rows")
    check(
        "GET /api/v1/tier3 source filter",
        code == 200
        and tier3.get("ok") is True
        and isinstance(wisdom_rows, list)
        and len(wisdom_rows) > 0
        and all(item.get("tier") == 3 and item.get("kind") == "verified_wisdom" and item.get("source_org") == "AiG" for item in wisdom_rows),
        f"code={code} count={tier3.get('count')}",
    )

    for path in ("/api/v1/query", "/api/v1/query?q=", "/api/v1/query?q=%20", "/api/v1/tier2", "/api/v1/tier3?q="):
        code, err = _get(f"{base}{path}")
        check(f"HTTP 400 {path}", code == 400 and err.get("ok") is False and _clean_error(err), f"code={code} body={err}")
    code, bad_limit = _get(f"{base}/api/v1/query?q=xyzzyplugh&limit_t1=101")
    check("HTTP 400 limit out of bounds", code == 400 and bad_limit.get("ok") is False and _clean_error(bad_limit), str(bad_limit))
    code, bad_org = _get(f"{base}/api/v1/tier3?q=beginning&source_org=CNN")
    check("HTTP 400 bad source_org", code == 400 and bad_org.get("ok") is False and _clean_error(bad_org), str(bad_org))
    code, bad_verse = _get(f"{base}/api/v1/tier2?q=Siloam&verse_id=not-a-verse")
    check("HTTP 400 bad verse_id", code == 400 and bad_verse.get("ok") is False and _clean_error(bad_verse), str(bad_verse))
    code, missing = _get(f"{base}/api/v1/missing")
    check("unknown v1 path is 404", code == 404 and missing.get("ok") is False and _clean_error(missing), f"code={code}")


def _flagged_titles(conn: Any) -> list[tuple[str, str, tuple[str, ...]]]:
    found: list[tuple[str, str, tuple[str, ...]]] = []
    with conn.cursor() as cur:
        cur.execute(_FLAGGED_TITLES)
        fetched = cur.fetchall()
    for item in fetched:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        title = item.get("title")
        flags = item.get("assumptions_flagged")
        if not isinstance(slug, str) or not isinstance(title, str) or isinstance(flags, str) or not isinstance(flags, Sequence):
            continue
        if _WORD.search(title) is None or not all(isinstance(flag, str) for flag in flags):
            continue
        found.append((slug, title, tuple(flags)))
    return found


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _rows(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = payload.get(key)
    if not isinstance(rows, list):
        return []
    return [item for item in rows if isinstance(item, dict)]


def _json_ok(payload: dict[str, Any]) -> bool:
    try:
        encoded = json.dumps(payload)
    except TypeError:
        return False
    return json.loads(encoded) == payload


def _clean_error(body: dict[str, Any]) -> bool:
    encoded = json.dumps(body)
    return "Traceback" not in encoded and "File \"" not in encoded and isinstance(body.get("error"), str)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-engine-test"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.loads(response.read().decode("utf-8"))
            status = response.status
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        status = exc.code
    if not isinstance(body, dict):
        return status, {"ok": False, "error": "response was not an object"}
    return status, body


def _load_server(root: Path) -> Any:
    spec = importlib.util.spec_from_file_location("serve_query_api", root / "db" / "scripts" / "serve_query_api.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
