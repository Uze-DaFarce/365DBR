#!/usr/bin/env python3
"""Patricia Engler's 7 checks and GET /api/v1/evaluate. Date seed 20261231.

Tier 1 silence blocks lower-tier promotion. A speaking result surfaces
Tier 2 assumptions_flagged. Check 5 classifies the epistemic basis of the
claim. An optional http(s) URL is noted and is not required. A non-http(s)
URL raises ValueError. The HTTP checks use an ephemeral localhost port and
shut the server down in finally.

Usage, from the monorepo root:
  python3 db/scripts/test_si_seven_checks.py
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
_SPEAKING = "For in six days the LORD made heaven and earth"
_SILENT_PHRASE = "Mount St. Helens"
_BEYOND_MESSAGE = (
    "Not confirmed within Tiers 1\u20134. Scriptural Intelligence cannot verify this source; "
    "seek the consensus of man elsewhere."
)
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
_CHANNELS = (
    "@answersingenesis",
    "@biblearchaeology",
    "@biblicalscienceinstitute",
    "@creationministries",
    "@gracetoyou",
    "@icrscience",
    "@isgenesishistory",
)
_FLAG_POOL = ("uniformitarianism", "known_initial_conditions", "deep_time")
_TIER1 = {"tier": 1, "verse_id": "EXO.20.11", "text": "For in six days the LORD made heaven and earth."}


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import query_vault as exported_query_vault
    from query import run_seven_checks as exported_run_seven_checks
    from query.engine import query_vault
    from query.seven_checks import run_seven_checks
    from query.tier4 import BEYOND_VAULT_MESSAGE

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI seven checks and /api/v1/evaluate ===")
    rng = random.Random(_SEED)
    flag = rng.choice(_FLAG_POOL)
    domain = rng.choice(_DOMAINS)
    handle = rng.choice(_CHANNELS)
    print(f"  seed {_SEED} flag={flag} domain={domain} channel={handle}")
    check("run_seven_checks is exported", exported_run_seven_checks is run_seven_checks)
    check("query_vault is exported", exported_query_vault is query_vault)
    check("stop message is pinned", BEYOND_VAULT_MESSAGE == _BEYOND_MESSAGE)
    _synthetic(check, run_seven_checks, flag, domain, handle)
    _live(check, query_vault, run_seven_checks)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, query_vault, run_seven_checks)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("evaluate server thread stopped", not thread.is_alive())

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _synthetic(check: Any, run_seven_checks: Any, flag: str, domain: str, handle: str) -> None:
    tier2 = {
        "tier": 2,
        "slug": "seeded-row",
        "assumptions_flagged": [flag, flag],
        "primary_source": f"https://{domain}/seeded",
        "verification_status": "verified",
    }
    first = run_seven_checks(_SPEAKING, tier1_hits=[dict(_TIER1)], tier2_hits=[tier2])
    second = run_seven_checks(_SPEAKING, tier1_hits=[dict(_TIER1)], tier2_hits=[dict(tier2)])
    check("synthetic speaking report is deterministic JSON", first == second and _json_ok(first))
    check3 = _by_number(first, 3)
    check4 = _by_number(first, 4)
    check(
        "Check 3 surfaces the seeded assumptions_flagged token",
        first.get("status") == "requires_assumption_review"
        and check3.get("data", {}).get("assumptions_flagged") == [flag]
        and _has_flag(first, "assumptions_flagged", flag),
        flag,
    )
    check(
        "Check 4 reports the verified primary source",
        check4.get("status") == "pass"
        and check4.get("data", {}).get("count") == 1
        and check4.get("data", {}).get("primary_sources") == [f"https://{domain}/seeded"],
    )
    silent_hits: list[dict[str, Any]] = []
    promoted = {
        "tier": 2,
        "slug": "should-not-promote",
        "assumptions_flagged": ["uniformitarianism"],
        "primary_source": "http://pubs.usgs.gov/publication/cir850A",
        "verification_status": "verified",
    }
    blocked = run_seven_checks(_SILENT_PHRASE, tier1_hits=silent_hits, tier2_hits=[promoted])
    check6 = _by_number(blocked, 6)
    check7 = _by_number(blocked, 7)
    check(
        "labeled silent Tier 2 is provenance, not a promotion",
        blocked.get("status") == "tier1_silent_blocked"
        and check6.get("status") == "pass"
        and check6.get("data", {}).get("lower_tier_promoted") is False
        and check6.get("data", {}).get("enforcement") == "tier1_silent_proceed_with_provenance"
        and check7.get("status") == "tier1_silent_blocked",
    )
    mislabeled = run_seven_checks(
        _SILENT_PHRASE,
        tier1_hits=[],
        tier2_hits=[{"tier": 1, "slug": "not-tier2", "verification_status": "verified"}],
    )
    check(
        "a mislabeled silent row is still a promotion",
        mislabeled.get("status") == "tier1_silent_blocked"
        and _by_number(mislabeled, 6).get("status") == "fail"
        and _by_number(mislabeled, 6).get("data", {}).get("lower_tier_promoted") is True
        and _by_number(mislabeled, 6).get("data", {}).get("enforcement") == "tier1_silent_proceed_with_provenance",
    )
    held = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[])
    held6 = _by_number(held, 6)
    held7 = _by_number(held, 7)
    check(
        "silent empty lower tiers log provenance and stay tier1_silent_blocked",
        held.get("status") == "tier1_silent_blocked"
        and held6.get("status") == "pass"
        and held6.get("data", {}).get("lower_tier_promoted") is False
        and held6.get("data", {}).get("enforcement") == "tier1_silent_proceed_with_provenance"
        and held7.get("status") == "tier1_silent_blocked"
        and _by_number(held, 1).get("data", {}).get("tier1") == "silent",
    )
    terms = run_seven_checks("and the of", tier1_hits=[dict(_TIER1)], tier2_hits=[])
    loaded = run_seven_checks(
        "uniformitarianism explains the fossils",
        tier1_hits=[dict(_TIER1)],
        tier2_hits=[],
    )
    check(
        "Check 2 flags stopword-only input and a loaded term",
        _by_number(terms, 2).get("data", {}).get("stopword_only") is True
        and _by_number(terms, 2).get("status") == "fail"
        and "uniformitarianism" in _by_number(loaded, 2).get("data", {}).get("loaded_terms", [])
        and loaded.get("status") == "supported_by_tier1",
    )
    trusted_url = f"https://{domain}/vault-check"
    channel_url = f"https://www.youtube.com/{handle}"
    creation_url = "https://creation.com/geology/"
    genesis_url = "https://www.youtube.com/@isgenesishistory"
    usgs_url = "https://pubs.usgs.gov/publication/cir850A"
    watch_url = "https://www.youtube.com/watch?v=abc123"
    trusted = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=trusted_url)
    channel = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=channel_url)
    creation = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=creation_url)
    genesis = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=genesis_url)
    usgs = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=usgs_url)
    watch = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[], source_url=watch_url)
    bare = run_seven_checks(_SILENT_PHRASE, tier1_hits=[], tier2_hits=[])
    check("Check 5 without a URL is an unstated basis and passes", _basis_pass(bare, "unstated_basis", None))
    check("a cited domain is noted and Check 5 still passes", _basis_pass(trusted, "unstated_basis", trusted_url), domain)
    check("a cited channel is noted and Check 5 still passes", _basis_pass(channel, "unstated_basis", channel_url), handle)
    check("creation.com is a cited source, not a Check 5 failure", _basis_pass(creation, "unstated_basis", creation_url))
    check("@isgenesishistory is a cited source, not a Check 5 failure", _basis_pass(genesis, "unstated_basis", genesis_url))
    check("pubs.usgs.gov is cited and does not fail Check 5", _basis_pass(usgs, "unstated_basis", usgs_url))
    check("a generic YouTube watch URL is cited and does not fail Check 5", _basis_pass(watch, "unstated_basis", watch_url))
    hearsay = run_seven_checks("everyone says the earth is old", tier1_hits=[], tier2_hits=[])
    school = run_seven_checks("textbooks say the earth is old", tier1_hits=[], tier2_hits=[])
    science = run_seven_checks("studies show the earth is old", tier1_hits=[], tier2_hits=[])
    scripture = run_seven_checks("the Bible says the earth is old", tier1_hits=[], tier2_hits=[])
    check("everyone says is consensus_or_hearsay", _basis_pass(hearsay, "consensus_or_hearsay", None))
    check("textbooks say is education_or_textbook", _basis_pass(school, "education_or_textbook", None))
    check("studies show is scientific_claim", _basis_pass(science, "scientific_claim", None))
    check("the Bible says is scriptural_claim", _basis_pass(scripture, "scriptural_claim", None))
    nested = run_seven_checks("God said I can lie", tier1_hits=[], tier2_hits=[])
    check(
        "God said I can lie is a scriptural basis and still refutes",
        nested.get("status") == "refuted_by_tier1"
        and _basis_pass(nested, "scriptural_claim", None)
        and "EXO.20.16" in nested.get("refuting_verses", []),
    )
    check(
        "seven check numbers stay 1 through 7",
        [item.get("number") for item in first.get("checks", [])] == [1, 2, 3, 4, 5, 6, 7],
    )
    encoded = json.dumps({"trusted": trusted, "usgs": usgs, "watch": watch})
    check("synthetic reports do not use a removed fallback tier", "mans_opinion_or_speculative" not in encoded and '"tier": 5' not in encoded)
    check("invalid source URL raises ValueError", _raises_value(run_seven_checks, "https://"))


def _live(check: Any, query_vault: Any, run_seven_checks: Any) -> None:
    speaking = query_vault(_SPEAKING, limit_t1=5, limit_t2=100, limit_t3=5)
    silent = query_vault(_SILENT_PHRASE)
    check("live speaking payload is JSON", _json_ok(speaking) and _json_ok(silent))
    tier2 = speaking.get("tier2")
    flags = sorted({flag for item in tier2 for flag in item.get("assumptions_flagged", [])}) if isinstance(tier2, list) else []
    report = speaking.get("seven_checks")
    check3 = _by_number(report, 3) if isinstance(report, dict) else {}
    check(
        "live Tier 1 speaking surfaces Tier 2 assumptions in Check 3",
        speaking.get("status") == "tier1_speaks"
        and speaking.get("bleed_blocked") is False
        and isinstance(report, dict)
        and report.get("status") == "requires_assumption_review"
        and check3.get("data", {}).get("assumptions_flagged") == flags
        and "known_initial_conditions" in flags
        and report == _same_report(run_seven_checks, _SPEAKING, speaking),
        str(flags),
    )
    silent_report = silent.get("seven_checks")
    silent6 = _by_number(silent_report, 6) if isinstance(silent_report, dict) else {}
    silent7 = _by_number(silent_report, 7) if isinstance(silent_report, dict) else {}
    silent_tier2 = silent.get("tier2")
    silent_tier3 = silent.get("tier3")
    silent_flags = (
        sorted({flag for item in silent_tier2 for flag in item.get("assumptions_flagged", [])})
        if isinstance(silent_tier2, list)
        else []
    )
    check(
        "Mount St. Helens is bleed-blocked and returns labeled provenance",
        silent.get("status") == "tier1_silent"
        and silent.get("bleed_blocked") is True
        and isinstance(silent_tier2, list)
        and len(silent_tier2) > 0
        and all(item.get("tier") == 2 and item.get("scriptural_authority") is False for item in silent_tier2)
        and isinstance(silent_tier3, list)
        and len(silent_tier3) > 0
        and all(item.get("tier") == 3 for item in silent_tier3)
        and isinstance(silent_report, dict)
        and silent_report.get("status") == "tier1_silent_blocked"
        and silent6.get("data", {}).get("enforcement") == "tier1_silent_proceed_with_provenance"
        and silent6.get("data", {}).get("lower_tier_promoted") is False
        and silent7.get("status") == "tier1_silent_blocked"
        and silent7.get("data", {}).get("query_mode") == "lookup"
        and _by_number(silent_report, 3).get("data", {}).get("assumptions_flagged") == silent_flags
        and _by_number(silent_report, 4).get("data", {}).get("count") == len(silent_tier2),
        str(silent.get("reason")),
    )


def _http(check: Any, base: str, query_vault: Any, run_seven_checks: Any) -> None:
    speaking_direct = query_vault(_SPEAKING, limit_t1=10, limit_t2=10, limit_t3=10)
    silent_direct = query_vault(_SILENT_PHRASE)
    code, speaking = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SPEAKING})}")
    echoed = dict(speaking)
    ok = echoed.pop("ok", None)
    check(
        "GET /api/v1/evaluate speaking round-trip",
        code == 200 and ok is True and echoed == speaking_direct and echoed.get("bleed_blocked") is False,
        f"code={code} status={speaking.get('status')}",
    )
    code, silent = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SILENT_PHRASE})}")
    silent_echo = dict(silent)
    silent_ok = silent_echo.pop("ok", None)
    check(
        "GET /api/v1/evaluate silent round-trip",
        code == 200
        and silent_ok is True
        and silent_echo == silent_direct
        and silent_echo.get("bleed_blocked") is True
        and _by_number(silent_echo.get("seven_checks"), 7).get("status") == "tier1_silent_blocked",
        f"code={code}",
    )
    creation_url = "https://creation.com/geology/"
    code, creation = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SILENT_PHRASE, 'url': creation_url})}")
    check(
        "GET /api/v1/evaluate creation.com notes the URL",
        code == 200 and creation.get("ok") is True and _basis_pass(creation.get("seven_checks"), "unstated_basis", creation_url),
        f"code={code}",
    )
    genesis_url = "https://www.youtube.com/@isgenesishistory"
    code, genesis = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SILENT_PHRASE, 'url': genesis_url})}")
    check(
        "GET /api/v1/evaluate @isgenesishistory notes the URL",
        code == 200 and genesis.get("ok") is True and _basis_pass(genesis.get("seven_checks"), "unstated_basis", genesis_url),
        f"code={code}",
    )
    usgs_url = "https://pubs.usgs.gov/publication/cir850A"
    code, usgs = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SILENT_PHRASE, 'url': usgs_url})}")
    check(
        "GET /api/v1/evaluate pubs.usgs.gov notes the URL",
        code == 200 and _basis_pass(usgs.get("seven_checks"), "unstated_basis", usgs_url),
        f"code={code}",
    )
    watch_url = "https://www.youtube.com/watch?v=abc123"
    code, watch = _get(f"{base}/api/v1/evaluate?{urlencode({'q': _SILENT_PHRASE, 'url': watch_url})}")
    check(
        "GET /api/v1/evaluate generic YouTube watch URL notes the URL",
        code == 200 and _basis_pass(watch.get("seven_checks"), "unstated_basis", watch_url),
        f"code={code}",
    )
    expected = _same_report(run_seven_checks, silent_direct["query"], silent_direct, usgs_url)
    check(
        "evaluate URL recomputes Check 5 from the same vault hits",
        usgs.get("seven_checks") == expected and usgs.get("status") == "tier1_silent" and usgs.get("bleed_blocked") is True,
    )
    for path in (
        "/api/v1/evaluate",
        "/api/v1/evaluate?q=",
        "/api/v1/evaluate?q=%20",
        "/api/v1/evaluate?url=https%3A%2F%2Fcreation.com%2F",
        "/api/v1/evaluate?q=Mount%20St.%20Helens&url=",
        "/api/v1/evaluate?q=Mount%20St.%20Helens&url=notaurl",
        "/api/v1/evaluate?q=Mount%20St.%20Helens&url=ftp%3A%2F%2Fcreation.com%2Fa",
    ):
        code, err = _get(f"{base}{path}")
        check(f"HTTP 400 {path}", code == 400 and err.get("ok") is False and _clean_error(err), f"code={code} body={err}")
    print("  SAMPLE speaking")
    print(_sample(speaking))
    print("  SAMPLE silent")
    print(_sample(silent))


def _sample(body: dict[str, Any]) -> str:
    audit = body.get("audit")
    audit_counts = audit if isinstance(audit, dict) else {}
    projected = {
        "ok": body.get("ok"),
        "query": body.get("query"),
        "status": body.get("status"),
        "bleed_blocked": body.get("bleed_blocked"),
        "reason": body.get("reason"),
        "tier1_count": audit_counts.get("tier1_count"),
        "tier2_count": audit_counts.get("tier2_count"),
        "tier3_count": audit_counts.get("tier3_count"),
        "seven_checks": body.get("seven_checks"),
    }
    return json.dumps(projected, ensure_ascii=False, indent=2, sort_keys=True)


def _same_report(run_seven_checks: Any, claim: str, payload: dict[str, Any], source_url: str | None = None) -> dict[str, Any]:
    parsed = payload.get("parsed_query")
    mode = parsed.get("query_mode") if isinstance(parsed, dict) else None
    frame = parsed.get("question_frame") if isinstance(parsed, dict) else None
    report = run_seven_checks(
        claim,
        tier1_hits=_hits(payload),
        tier2_hits=payload.get("tier2") if isinstance(payload.get("tier2"), list) else [],
        source_url=source_url,
        query_mode=mode if isinstance(mode, str) else None,
        question_frame=frame if isinstance(frame, str) else None,
    )
    if not isinstance(report, dict):
        raise ValueError("seven checks report is missing")
    return report


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _by_number(report: object, number: int) -> dict[str, Any]:
    if not isinstance(report, dict):
        return {}
    checks = report.get("checks")
    if not isinstance(checks, list):
        return {}
    for item in checks:
        if isinstance(item, dict) and item.get("number") == number:
            return item
    return {}


def _basis_pass(report: object, basis: str, cited: str | None) -> bool:
    check5 = _by_number(report, 5)
    data = check5.get("data")
    if not isinstance(data, dict):
        return False
    flags = check5.get("flags")
    return (
        check5.get("status") == "pass"
        and data.get("basis") == basis
        and data.get("cited_external_source") == cited
        and data.get("supplied") is (cited is not None)
        and isinstance(flags, list)
        and flags == []
    )


def _has_flag(report: dict[str, Any], code: str, detail: str) -> bool:
    flags = report.get("flags")
    if not isinstance(flags, list):
        return False
    return any(isinstance(item, dict) and item.get("code") == code and item.get("detail") == detail for item in flags)


def _raises_value(run_seven_checks: Any, url: str) -> bool:
    try:
        run_seven_checks("In the beginning", tier1_hits=[dict(_TIER1)], tier2_hits=[], source_url=url)
    except ValueError:
        return True
    return False


def _json_ok(payload: dict[str, Any]) -> bool:
    try:
        encoded = json.dumps(payload)
    except TypeError:
        return False
    return json.loads(encoded) == payload


def _clean_error(body: dict[str, Any]) -> bool:
    encoded = json.dumps(body)
    return "Traceback" not in encoded and 'File "' not in encoded and isinstance(body.get("error"), str)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-seven-checks"})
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
    spec = importlib.util.spec_from_file_location("serve_query_api_seven", root / "db" / "scripts" / "serve_query_api.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
