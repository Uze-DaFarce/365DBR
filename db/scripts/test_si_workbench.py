#!/usr/bin/env python3
"""Tier 4 vault query and the local S.I. workbench. Date seed 20261231.

Tier 1 speaking may attach frozen Tier 4 cache rows. Silence blocks Tier 4.
The HTTP checks use an ephemeral localhost port and shut the server down
in finally.

Usage, from the monorepo root:
  python3 db/scripts/test_si_workbench.py
"""

from __future__ import annotations

import http.client
import importlib.util
import json
import random
import sys
import threading
from pathlib import Path
from typing import Any

_SEED = 20261231
_SPEAKING = "earth"
_SILENT_PHRASE = "Mount St. Helens"
_TRAVERSAL = "/si/../../db/data/tier2_observable_reality.tsv"


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.engine import query_vault

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI workbench and Tier 4 query ===")
    rng = random.Random(_SEED)
    token = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(16))
    _vault(check, query_vault, token)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    address = httpd.server_address
    host = str(address[0])
    port = int(address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, host, port)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("workbench server thread stopped", not thread.is_alive())

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _vault(check: Any, query_vault: Any, token: str) -> None:
    speaking = query_vault(_SPEAKING, limit_t1=5, limit_t2=5, limit_t3=5, limit_t4=10)
    tier4 = speaking.get("tier4")
    audit = speaking.get("audit")
    rows = tier4 if isinstance(tier4, list) else []
    cache_ok = all(
        isinstance(row, dict)
        and row.get("tier") == 4
        and isinstance(row.get("local_relpath"), str)
        and "tier4_cache" in row["local_relpath"]
        and not str(row.get("url", "")).startswith("file:")
        for row in rows
    )
    check("speaking payload is JSON", _json_ok(speaking))
    check(
        "Tier 1 speaking returns frozen Tier 4 cache hits",
        speaking.get("status") == "tier1_speaks"
        and speaking.get("bleed_blocked") is False
        and isinstance(tier4, list)
        and len(rows) > 0
        and cache_ok
        and isinstance(audit, dict)
        and audit.get("tier4_count") == len(rows)
        and audit.get("bleed_blocked") is False,
        f"count={len(rows)} status={speaking.get('status')}",
    )

    silent = query_vault(_SILENT_PHRASE)
    reason = silent.get("reason")
    silent_audit = silent.get("audit")
    folded = reason.casefold() if isinstance(reason, str) else ""
    check("silent payload is JSON", _json_ok(silent))
    silent_tier2 = silent.get("tier2")
    silent_tier3 = silent.get("tier3")
    silent_tier4 = silent.get("tier4")
    check(
        "Tier 1 silence returns labeled provenance and keeps Tier 4 counted",
        silent.get("status") == "tier1_silent"
        and silent.get("bleed_blocked") is True
        and isinstance(silent_tier2, list)
        and len(silent_tier2) > 0
        and isinstance(silent_tier3, list)
        and len(silent_tier3) > 0
        and isinstance(silent_tier4, list)
        and all(item.get("tier") == 2 and item.get("provenance") == "tier2" for item in silent_tier2)
        and all(item.get("tier") == 3 and item.get("provenance") == "tier3" for item in silent_tier3)
        and isinstance(reason, str)
        and "tier 1 is silent" in folded
        and "tier 2" in folded
        and "tier 3" in folded
        and "tier 4" in folded
        and isinstance(silent_audit, dict)
        and silent_audit.get("tier4_count") == len(silent_tier4)
        and silent_audit.get("bleed_blocked") is True,
        str(reason),
    )
    seeded = query_vault(token, limit_t1=5, limit_t2=5, limit_t3=5, limit_t4=5)
    check(
        f"seeded token {token} blocks Tier 4",
        seeded.get("status") == "tier1_silent" and seeded.get("bleed_blocked") is True and seeded.get("tier4") == [],
    )


def _http(check: Any, host: str, port: int) -> None:
    code, content_type, body = _raw(host, port, "/")
    page = body.decode("utf-8", errors="replace")
    check(
        "GET / returns the workbench",
        code == 200 and "text/html" in content_type and "Vault Workbench" in page and "/si/workbench.js" in page and "/si/workbench.css" in page,
        f"code={code} type={content_type}",
    )
    js_code, js_type, js_body = _raw(host, port, "/si/workbench.js")
    css_code, css_type, css_body = _raw(host, port, "/si/workbench.css")
    check(
        "GET /si/workbench.js",
        js_code == 200 and "javascript" in js_type and b"fetch" in js_body,
        f"code={js_code} type={js_type}",
    )
    check(
        "GET /si/workbench.css",
        css_code == 200 and "text/css" in css_type and b"prefers-color-scheme" in css_body,
        f"code={css_code} type={css_type}",
    )
    blocked_code, blocked_type, blocked_body = _raw(host, port, _TRAVERSAL)
    encoded_code, _, _encoded_body = _raw(host, port, "/si/%2e%2e/%2e%2e/db/data/tier2_observable_reality.tsv")
    suffix_code, _, _suffix_body = _raw(host, port, "/si/workbench.txt")
    check(
        "path traversal is rejected",
        blocked_code in (400, 403, 404)
        and encoded_code in (400, 403, 404)
        and suffix_code in (400, 403, 404)
        and "text/html" not in blocked_type
        and b"observable_reality" not in blocked_body,
        f"literal={blocked_code} encoded={encoded_code} suffix={suffix_code}",
    )
    health_code, health_type, health_body = _raw(host, port, "/api/v1/health")
    health: dict[str, Any] = {}
    try:
        parsed = json.loads(health_body.decode("utf-8"))
        if isinstance(parsed, dict):
            health = parsed
    except json.JSONDecodeError:
        health = {}
    check(
        "GET /api/v1/health still answers",
        health_code == 200
        and "application/json" in health_type
        and health.get("ok") is True
        and isinstance(health.get("tier1_verses"), int)
        and isinstance(health.get("tier4_cached_sources"), int),
        f"code={health_code}",
    )
    catalog_code, catalog_type, _catalog_body = _raw(host, port, "/health")
    check(
        "GET /health still answers JSON",
        catalog_code == 200 and "application/json" in catalog_type,
        f"code={catalog_code} type={catalog_type}",
    )


def _json_ok(payload: dict[str, Any]) -> bool:
    try:
        encoded = json.dumps(payload)
    except TypeError:
        return False
    return json.loads(encoded) == payload


def _raw(host: str, port: int, path: str) -> tuple[int, str, bytes]:
    connection = http.client.HTTPConnection(host, port, timeout=120)
    try:
        connection.putrequest("GET", path, skip_host=True, skip_accept_encoding=True)
        connection.putheader("Host", f"{host}:{port}")
        connection.putheader("Connection", "close")
        connection.endheaders()
        response = connection.getresponse()
        content_type = response.getheader("Content-Type") or ""
        body = response.read()
        status = response.status
    finally:
        connection.close()
    return status, content_type, body


def _load_server(root: Path) -> Any:
    spec = importlib.util.spec_from_file_location("serve_query_api_workbench", root / "db" / "scripts" / "serve_query_api.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
