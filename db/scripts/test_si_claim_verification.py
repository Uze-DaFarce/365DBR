#!/usr/bin/env python3
"""Literal normalization and Tier 1 claim contradiction. Date seed 20261231.

"Mt. Sinai" expands to "Mount Sinai" and Tier 1 speaks.
"Is Satan a liar" strips the question frame, equates Satan with the devil
from Revelation 12:9, and returns John 8:44.
"Satan created the earth" is refuted by Tier 1 and halts Tiers 2–4.
"Mount St. Helens" stays silent and returns labeled lower-tier provenance.
The six-day creation sentence still speaks.
The HTTP checks use an ephemeral localhost port and shut the server down.

Usage, from the monorepo root:
  python3 db/scripts/test_si_claim_verification.py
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
_SINAI = "Mt. Sinai"
_LIAR = "Is Satan a liar"
_CREATED = "Satan created the earth"
_SILENT = "Mount St. Helens"
_SPEAKING = "For in six days the LORD made heaven and earth"
_CREATION_REFS = ("GEN.1.1", "EXO.20.11", "JHN.1.3", "COL.1.16")


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.engine import query_vault
    from query.normalize import normalize_query

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI claim verification ===")
    print(f"  seed {_SEED}")
    _ = random.Random(_SEED)
    _normalize(check, normalize_query)
    sinai = query_vault(_SINAI)
    liar = query_vault(_LIAR)
    created = query_vault(_CREATED)
    silent = query_vault(_SILENT)
    speaking = query_vault(_SPEAKING)
    _sinai(check, sinai)
    _liar(check, liar)
    _created(check, created)
    _silent_claim(check, silent)
    _speaking(check, speaking)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, sinai, liar, created)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("claim verification server thread stopped", not thread.is_alive())

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _normalize(check: Any, normalize_query: Any) -> None:
    sinai = normalize_query(_SINAI)
    liar = normalize_query(_LIAR)
    check(
        "Mt. Sinai normalizes to Mount Sinai",
        sinai.normalized == "Mount Sinai"
        and any("Mt. -> Mount" in note or "Mt -> Mount" in note for note in sinai.expansions_applied),
        sinai.normalized,
    )
    notes = " | ".join(liar.expansions_applied)
    check(
        "Is Satan a liar strips Is and equates Satan with the devil",
        liar.normalized == "Satan a liar"
        and any(note.startswith("question_frame: stripped leading Is") for note in liar.expansions_applied)
        and "satan -> devil" in notes
        and "REV.12.9" in notes
        and "REV.20.2" in notes,
        notes,
    )


def _sinai(check: Any, payload: dict[str, Any]) -> None:
    hits = _hits(payload)
    check(
        "Mt. Sinai returns Tier 1 speaking hits",
        payload.get("status") == "tier1_speaks"
        and payload.get("normalized_query") == "Mount Sinai"
        and payload.get("bleed_blocked") is False
        and len(hits) > 0
        and all(item.get("tier") == 1 for item in hits)
        and any("Sinai" in str(item.get("text", "")) for item in hits)
        and _speaker_fields(hits[0]),
        f"status={payload.get('status')} hits={_ids(hits)}",
    )


def _liar(check: Any, payload: dict[str, Any]) -> None:
    hits = _hits(payload)
    ids = _ids(hits)
    notes = payload.get("expansions_applied")
    note_text = " | ".join(notes) if isinstance(notes, list) else ""
    check(
        "Is Satan a liar returns John 8:44 and Revelation 12:9",
        payload.get("normalized_query") == "Satan a liar"
        and "satan -> devil" in note_text
        and "REV.12.9" in note_text
        and "JHN.8.44" in ids
        and "REV.12.9" in ids
        and all(item.get("tier") == 1 and _speaker_fields(item) for item in hits),
        f"status={payload.get('status')} hits={ids}",
    )


def _created(check: Any, payload: dict[str, Any]) -> None:
    report = payload.get("seven_checks")
    refuting = _verse_ids(payload.get("refuting_verses"))
    report_refs = _verse_ids(report.get("refuting_verses") if isinstance(report, dict) else None)
    check(
        "Satan created the earth is refuted by Tier 1",
        payload.get("status") == "contradicts_tier1"
        and isinstance(report, dict)
        and report.get("status") == "refuted_by_tier1"
        and payload.get("bleed_blocked") is True
        and payload.get("tier2") == []
        and payload.get("tier3") == []
        and payload.get("tier4") == []
        and all(verse_id in refuting for verse_id in ("GEN.1.1", "EXO.20.11", "JHN.1.3"))
        and all(verse_id in report_refs for verse_id in _CREATION_REFS)
        and isinstance(payload.get("reason"), str)
        and "contradicts Tier 1" in str(payload.get("reason")),
        f"status={payload.get('status')} refs={refuting} tiers={len(payload.get('tier2') or [])}",
    )


def _silent_claim(check: Any, payload: dict[str, Any]) -> None:
    tier2 = payload.get("tier2")
    tier3 = payload.get("tier3")
    tier4 = payload.get("tier4")
    check(
        "Mount St. Helens stays tier1_silent and returns labeled provenance",
        payload.get("status") == "tier1_silent"
        and payload.get("bleed_blocked") is True
        and isinstance(tier2, list)
        and len(tier2) > 0
        and isinstance(tier3, list)
        and len(tier3) > 0
        and isinstance(tier4, list)
        and all(item.get("tier") == 2 and item.get("scriptural_authority") is False for item in tier2)
        and all(item.get("tier") == 3 and item.get("scriptural_authority") is False for item in tier3),
        str(payload.get("reason")),
    )


def _speaking(check: Any, payload: dict[str, Any]) -> None:
    check(
        "six-day creation sentence still speaks with lower tiers",
        payload.get("status") == "tier1_speaks"
        and payload.get("bleed_blocked") is False
        and payload.get("tier2") != []
        and payload.get("tier3") != []
        and isinstance(payload.get("tier4"), list)
        and "EXO.20.11" in _ids(_hits(payload)),
        f"t2={len(payload.get('tier2') or [])} t3={len(payload.get('tier3') or [])} t4={len(payload.get('tier4') or [])}",
    )


def _http(
    check: Any,
    base: str,
    sinai: dict[str, Any],
    liar: dict[str, Any],
    created: dict[str, Any],
) -> None:
    for label, direct in (("Mt. Sinai", sinai), ("Is Satan a liar", liar), ("Satan created the earth", created)):
        code, body = _get(f"{base}/api/v1/evaluate?{urlencode({'q': label})}")
        echoed = dict(body)
        ok = echoed.pop("ok", None)
        check(
            f"GET /api/v1/evaluate {label}",
            code == 200 and ok is True and echoed == direct,
            f"code={code} status={body.get('status')}",
        )
        print(f"  SAMPLE {label}")
        print(_sample(body))


def _speaker_fields(hit: dict[str, Any]) -> bool:
    return (
        isinstance(hit.get("speaker_status"), str)
        and isinstance(hit.get("speaker_veracity"), str)
        and isinstance(hit.get("speakers"), list)
        and isinstance(hit.get("refuted_speaker"), bool)
        and isinstance(hit.get("non_divine_speaker"), bool)
        and isinstance(hit.get("divine_endorsement"), bool)
        and isinstance(hit.get("veracity_warning"), bool)
    )


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _ids(hits: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("verse_id")) for item in hits]


def _verse_ids(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    found: list[str] = []
    for item in value:
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, dict) and isinstance(item.get("verse_id"), str):
            found.append(item["verse_id"])
    return found


def _sample(body: dict[str, Any]) -> str:
    report = body.get("seven_checks")
    report_status = report.get("status") if isinstance(report, dict) else None
    projected = {
        "query": body.get("query"),
        "normalized_query": body.get("normalized_query"),
        "expansions_applied": body.get("expansions_applied"),
        "status": body.get("status"),
        "seven_checks_status": report_status,
        "bleed_blocked": body.get("bleed_blocked"),
        "reason": body.get("reason"),
        "refuting_verses": _verse_ids(body.get("refuting_verses")),
        "tier1": _ids(_hits(body)),
        "tier2": len(body.get("tier2") or []),
        "tier3": len(body.get("tier3") or []),
        "tier4": len(body.get("tier4") or []),
    }
    return json.dumps(projected, ensure_ascii=False, indent=2, sort_keys=True)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-claim-verification"})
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
        "serve_query_api_claim",
        root / "db" / "scripts" / "serve_query_api.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
