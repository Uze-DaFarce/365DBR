#!/usr/bin/env python3
"""Modern concepts, secular-premise refutation, and parable recall. Seed 20261231.

"when was the bronze age" names evolutionary_technological_ages and GEN.4.22.
"lamps and the wedding" resolves Matthew 25 through literary_units.
"internet or ai" logs literal silence, returns Tier 1 principles, and leaves
Tiers 2-4 available as labeled provenance.
"Who invented music" hits GEN.4.21. "I need dating advice" routes to marriage.
"Satan created the earth" still halts. "Mount St. Helens" stays tier1_silent.

Usage, from the monorepo root:
  python3 db/scripts/test_si_concepts_and_parables.py
"""

from __future__ import annotations

import importlib.util
import json
import random
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

_SEED = 20261231
_BRONZE = "when was the bronze age"
_LAMPS = "what is that scripture about the lamps and the wedding"
_INTERNET = "does the Bible talk about things like the internet or ai"
_MUSIC = "Who invented music"
_DATING = "I need dating advice"
_CREATED = "Satan created the earth"
_SILENT = "Mount St. Helens"
_CONCEPT_COLUMNS = (
    "concept_id",
    "trigger_terms",
    "routing_mode",
    "biblical_principle_terms",
    "anchor_verses",
    "notes",
)
_PREMISE_COLUMNS = (
    "premise_id",
    "trigger_terms",
    "flagged_assumption",
    "tier1_correction",
    "anchor_verses",
    "notes",
)
_DATING_VERSES = ("2CO.6.14", "1TH.4.3", "1TH.4.4", "HEB.13.4")
_PRINCIPLE_VERSES = ("PRO.14.15", "COL.2.8")


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.concepts import resolve_concepts
    from query.engine import query_vault
    from query.search import recall_literary_units

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI concepts, secular premises, and parable recall ===")
    print(f"  seed {_SEED}")
    _ = random.Random(_SEED)
    _registries(check, root)
    _routes(check, resolve_concepts)

    print("  vault: bronze age")
    bronze = query_vault(_BRONZE)
    print("  vault: lamps and the wedding")
    lamps = query_vault(_LAMPS)
    print("  vault: internet or ai")
    internet = query_vault(_INTERNET)
    print("  vault: Who invented music")
    music = query_vault(_MUSIC)
    print("  vault: dating advice")
    dating = query_vault(_DATING)
    print("  vault: Satan created the earth")
    created = query_vault(_CREATED)
    print("  vault: Mount St. Helens")
    silent = query_vault(_SILENT)
    print("  recall: lamps")
    recalled = recall_literary_units(_LAMPS)

    _bronze(check, bronze)
    _lamps(check, lamps, recalled)
    _internet(check, internet)
    _music(check, music)
    _dating(check, dating)
    _regressions(check, created, silent)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, bronze, internet)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("concepts server thread stopped", not thread.is_alive())

    print("--- samples ---")
    for label, payload in ((_BRONZE, bronze), (_LAMPS, lamps), (_INTERNET, internet)):
        print(f"SAMPLE {label}")
        print(_sample(payload))

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _registries(check: Any, root: Path) -> None:
    data = root / "db" / "data"
    concepts = _rows(data / "tier1_concepts_and_principles.tsv")
    premises = _rows(data / "tier1_secular_premises.tsv")
    check(
        "concept TSV is LF-only with the locked header",
        concepts is not None and concepts[0] == _CONCEPT_COLUMNS and len(concepts) == 11,
        f"rows={0 if concepts is None else len(concepts) - 1}",
    )
    check(
        "premise TSV is LF-only with the locked header",
        premises is not None and premises[0] == _PREMISE_COLUMNS and len(premises) == 3,
        f"rows={0 if premises is None else len(premises) - 1}",
    )
    if concepts is None or premises is None:
        return
    by_concept = {row[0]: row for row in concepts[1:]}
    by_premise = {row[0]: row for row in premises[1:]}
    dating = by_concept.get("dating_marriage", ())
    internet = by_concept.get("internet_ai", ())
    bronze = by_premise.get("bronze_age", ())
    deep = by_premise.get("deep_time_earth", ())
    check(
        "dating_marriage anchors marriage, purity, and the yoke",
        len(dating) == 6
        and dating[2] == "principle_direct"
        and "2CO.6.14" in dating[4]
        and "1TH.4.3-4" in dating[4]
        and "HEB.13.4" in dating[4],
        "|".join(dating),
    )
    check(
        "internet_ai logs literal silence and keeps principle anchors",
        len(internet) == 6
        and internet[2] == "literal_silent_principle_applies"
        and "PRO.14.15" in internet[4]
        and "COL.2.8" in internet[4],
        "|".join(internet),
    )
    check(
        "bronze_age flags evolutionary_technological_ages at GEN.4.22",
        len(bronze) == 6
        and bronze[2] == "evolutionary_technological_ages"
        and "GEN.4.22" in bronze[4]
        and "Tubal-cain" in bronze[3],
        "|".join(bronze),
    )
    check(
        "deep_time_earth flags uniformitarianism",
        len(deep) == 6 and deep[2] == "uniformitarianism" and "EXO.20.11" in deep[4],
        "|".join(deep),
    )


def _routes(check: Any, resolve_concepts: Any) -> None:
    bronze = resolve_concepts(_BRONZE)
    internet = resolve_concepts(_INTERNET)
    city = resolve_concepts("Ai")
    premise = bronze.secular_premise_refutation
    check(
        "bronze age resolution names the assumption and GEN.4.22",
        premise is not None
        and premise.flagged_assumption == "evolutionary_technological_ages"
        and "GEN.4.22" in premise.anchor_verses
        and bronze.literal_term_silent is False,
        "" if premise is None else premise.flagged_assumption,
    )
    route = next((row for row in internet.concept_routing if row.concept_id == "internet_ai"), None)
    check(
        "internet resolution is literally silent and keeps PRO.14.15",
        route is not None
        and route.literal_term_silent is True
        and route.routing_mode == "literal_silent_principle_applies"
        and "PRO.14.15" in route.anchor_verses
        and internet.literal_term_silent is True,
        "" if route is None else route.matched_trigger,
    )
    check(
        "bare Ai is not routed as artificial intelligence",
        city.concept_routing == () and city.literal_term_silent is False,
        str([row.concept_id for row in city.concept_routing]),
    )


def _bronze(check: Any, payload: dict[str, Any]) -> None:
    ids = _ids(payload)
    premise = payload.get("secular_premise_refutation")
    check3 = _check_data(payload, 3)
    check7 = _check_data(payload, 7)
    ref3 = check3.get("secular_premise_refutation") if isinstance(check3, dict) else None
    ref7 = check7.get("secular_premise_refutation") if isinstance(check7, dict) else None
    named = (
        isinstance(premise, dict)
        and premise.get("flagged_assumption") == "evolutionary_technological_ages"
        and isinstance(premise.get("tier1_correction"), str)
        and "GEN.4.22" in premise.get("anchor_verses", [])
    )
    check(
        "bronze age surfaces the secular premise and GEN.4.22",
        named and "GEN.4.22" in ids and isinstance(ref3, dict) and isinstance(ref7, dict),
        ids,
    )
    check(
        "Check 3 and Check 7 name evolutionary_technological_ages",
        isinstance(ref3, dict)
        and ref3.get("flagged_assumption") == "evolutionary_technological_ages"
        and isinstance(ref7, dict)
        and ref7.get("flagged_assumption") == "evolutionary_technological_ages",
    )
    check(
        "unchallenged bronze-age rows are not returned from lower tiers",
        _lower_clean(payload, "bronze age", "evolutionary_technological_ages"),
    )


def _lamps(check: Any, payload: dict[str, Any], recalled: Any) -> None:
    ids = _ids(payload).split()
    matthew = [verse_id for verse_id in ids if verse_id.startswith("MAT.25.")]
    unit = next((row for row in recalled if row.start_verse_id == "MAT.25.1"), None)
    check(
        "lamps and the wedding resolves Matthew 25 through literary_units",
        matthew != []
        and unit is not None
        and unit.end_verse_id == "MAT.25.13"
        and unit.book == "MAT"
        and payload.get("status") != "contradicts_tier1",
        " ".join(ids),
    )


def _internet(check: Any, payload: dict[str, Any]) -> None:
    ids = _ids(payload)
    routes = payload.get("concept_routing")
    route = None
    if isinstance(routes, list):
        for row in routes:
            if isinstance(row, dict) and row.get("concept_id") == "internet_ai":
                route = row
    principles = all(verse_id in ids.split() for verse_id in _PRINCIPLE_VERSES)
    lists_ok = all(isinstance(payload.get(name), list) for name in ("tier2", "tier3", "tier4"))
    check(
        "internet logs literal silence and returns Tier 1 principles",
        payload.get("literal_term_silent") is True
        and isinstance(route, dict)
        and route.get("literal_term_silent") is True
        and principles
        and lists_ok
        and payload.get("status") != "contradicts_tier1",
        ids,
    )
    check(
        "internet lower tiers stay labeled provenance",
        _provenance_ok(payload),
    )


def _music(check: Any, payload: dict[str, Any]) -> None:
    ids = _ids(payload)
    routes = payload.get("concept_routing")
    routed = False
    if isinstance(routes, list):
        routed = any(isinstance(row, dict) and row.get("concept_id") == "origin_of_music" for row in routes)
    check("Who invented music hits GEN.4.21", routed and "GEN.4.21" in ids.split(), ids)


def _dating(check: Any, payload: dict[str, Any]) -> None:
    ids = _ids(payload).split()
    routes = payload.get("concept_routing")
    route = None
    if isinstance(routes, list):
        for row in routes:
            if isinstance(row, dict) and row.get("concept_id") == "dating_marriage":
                route = row
    check(
        "dating advice routes to marriage principles",
        isinstance(route, dict)
        and route.get("routing_mode") == "principle_direct"
        and route.get("literal_term_silent") is False
        and all(verse_id in ids for verse_id in _DATING_VERSES),
        " ".join(ids),
    )


def _regressions(check: Any, created: dict[str, Any], silent: dict[str, Any]) -> None:
    halted = all(created.get(name) == [] for name in ("tier2", "tier3", "tier4"))
    check(
        "Satan created the earth still hard-halts",
        created.get("status") == "contradicts_tier1" and created.get("bleed_blocked") is True and halted,
        str(created.get("status")),
    )
    tier2 = silent.get("tier2")
    tier3 = silent.get("tier3")
    labeled = isinstance(tier2, list) and isinstance(tier3, list) and (len(tier2) > 0 or len(tier3) > 0)
    check(
        "Mount St. Helens stays tier1_silent with labeled Tier 2/3 provenance",
        silent.get("status") == "tier1_silent"
        and silent.get("bleed_blocked") is True
        and labeled
        and _provenance_ok(silent),
        f"tier2={len(tier2) if isinstance(tier2, list) else None} tier3={len(tier3) if isinstance(tier3, list) else None}",
    )


def _lower_clean(payload: dict[str, Any], phrase: str, assumption: str) -> bool:
    for name in ("tier2", "tier3", "tier4"):
        rows = payload.get(name)
        if not isinstance(rows, list):
            return False
        for row in rows:
            if not isinstance(row, dict):
                return False
            blob = " ".join(
                str(row.get(key) or "")
                for key in ("title", "summary", "summary_meta", "historical_period", "location")
            ).casefold()
            flags = row.get("assumptions_flagged")
            flagged = isinstance(flags, list) and assumption in flags
            if phrase in blob and not flagged:
                return False
    return True


def _provenance_ok(payload: dict[str, Any]) -> bool:
    for name in ("tier2", "tier3", "tier4"):
        rows = payload.get(name)
        if not isinstance(rows, list):
            return False
        for row in rows:
            if not isinstance(row, dict):
                return False
            if row.get("provenance") != name or row.get("scriptural_authority") is not False:
                return False
            if row.get("tier") not in (2, 3, 4):
                return False
    return True


def _check_data(payload: dict[str, Any], number: int) -> dict[str, Any]:
    report = payload.get("seven_checks")
    if not isinstance(report, dict):
        return {}
    checks = report.get("checks")
    if not isinstance(checks, list):
        return {}
    for item in checks:
        if isinstance(item, dict) and item.get("number") == number and isinstance(item.get("data"), dict):
            data = item["data"]
            if isinstance(data, dict):
                return data
    return {}


def _ids(payload: dict[str, Any]) -> str:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return ""
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return ""
    return " ".join(str(item.get("verse_id")) for item in hits if isinstance(item, dict))


def _rows(path: Path) -> tuple[tuple[str, ...], ...] | None:
    raw = path.read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        return None
    lines = raw.decode("utf-8").split("\n")[:-1]
    if any(line == "" for line in lines):
        return None
    rows = tuple(tuple(line.split("\t")) for line in lines)
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        return None
    return rows


def _sample(body: dict[str, Any]) -> str:
    premise = body.get("secular_premise_refutation")
    assumption = premise.get("flagged_assumption") if isinstance(premise, dict) else None
    routes = body.get("concept_routing")
    concepts: list[str] = []
    if isinstance(routes, list):
        for row in routes:
            if isinstance(row, dict) and isinstance(row.get("concept_id"), str):
                concepts.append(row["concept_id"])
    tier2 = body.get("tier2")
    tier3 = body.get("tier3")
    tier4 = body.get("tier4")
    projected = {
        "query": body.get("query"),
        "status": body.get("status"),
        "bleed_blocked": body.get("bleed_blocked"),
        "literal_term_silent": body.get("literal_term_silent"),
        "concepts": concepts,
        "flagged_assumption": assumption,
        "tier1": _ids(body).split(),
        "tier2": len(tier2) if isinstance(tier2, list) else None,
        "tier3": len(tier3) if isinstance(tier3, list) else None,
        "tier4": len(tier4) if isinstance(tier4, list) else None,
    }
    return json.dumps(projected, ensure_ascii=False, indent=2, sort_keys=True)


def _http(check: Any, base: str, bronze: dict[str, Any], internet: dict[str, Any]) -> None:
    for label, direct in ((_BRONZE, bronze), (_INTERNET, internet)):
        code, body = _get(f"{base}/api/v1/evaluate?{urlencode({'q': label})}")
        echoed = dict(body)
        ok = echoed.pop("ok", None)
        check(
            f"GET /api/v1/evaluate {label}",
            code == 200 and ok is True and echoed == direct,
            f"code={code} status={body.get('status')}",
        )


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-concepts"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = json.loads(response.read().decode("utf-8"))
            status = response.status
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        status = exc.code
    if not isinstance(body, dict):
        return status, {"ok": False, "error": "response was not an object"}
    return status, body


def _load_server(root: Path) -> Any:
    spec = importlib.util.spec_from_file_location(
        "serve_query_api_concepts",
        root / "db" / "scripts" / "serve_query_api.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
