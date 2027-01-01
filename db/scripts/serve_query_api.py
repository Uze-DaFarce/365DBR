#!/usr/bin/env python3
"""
365DBR Phase 4 Option A — thin local read-only HTTP API over db/query.

Static JSON remains primary for live 365DBR (index.html / bible.html).
This server is for local/dev tooling and optional future UI hooks.
It does NOT replace loadDailyBread / verseMap / playVerse.

Default bind: 127.0.0.1:8765 (localhost only).

Endpoints (JSON, plus the local workbench):
  GET /                          S.I. vault workbench (apps/si/index.html)
  GET /si/*                      workbench .html, .css, and .js only
  GET /health
  GET /verse/{verse_id}          e.g. /verse/GEN.1.1
  GET /strong/{num}?limit=20     e.g. /strong/H430?limit=5
  GET /day/{mmdd}?compact=1      e.g. /day/0101?compact=1
  GET /dual-read/{mmdd}?source=local
  GET /speaker/{name}?limit=20   Phase 5 curated speaker ranges
  GET /theme/{name}?limit=20     Phase 5 curated theme ranges
  GET /annotations/{verse_id}    annotations covering verse
  GET /si-demo?speaker=&theme=&strong=&limit=20
  GET /api/v1/health             live Tier 1, Tier 2, Tier 3, and Tier 4 cache counts
  GET /api/v1/query?q=           unified vault query; silence returns labeled provenance
  GET /api/v1/tier2?q=&category=&verse_id=
  GET /api/v1/tier3?q=&source_org=&verse_id=
  GET /api/v1/tier4-cache?q=&source_type=&caption_quality=
  GET /api/v1/classify-source?url=   Tier 4 allowlist, else beyond_vault_scope
  GET /api/v1/evaluate?q=&url=   read-only 7 checks; url is optional

Usage (monorepo root):
  python db/scripts/serve_query_api.py
  python db/scripts/serve_query_api.py --port 8765 --host 127.0.0.1

Smoke (another shell):
  curl http://127.0.0.1:8765/health
  curl http://127.0.0.1:8765/verse/GEN.1.1
  curl "http://127.0.0.1:8765/strong/H430?limit=3"
  curl "http://127.0.0.1:8765/speaker/Jesus"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query import (  # noqa: E402
    annotations_covering_verse,
    dual_read_day,
    find_by_speaker,
    find_by_theme,
    get_connection,
    load_day,
    load_verse,
    query_vault,
    run_seven_checks,
    search_strong,
    search_tier2,
    search_tier3,
    si_demo_query,
)
from query.engine import tier2_record_dict, tier3_record_dict, vault_health  # noqa: E402
from query.tier4 import (  # noqa: E402
    classify_external_source,
    count_tier4_cached_sources,
    search_tier4_cache,
    tier4_cache_record_dict,
)


def _json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")


_SI_ROOT = (ROOT / "apps" / "si").resolve()
_STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
_STATIC_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_STATIC_CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)


class StaticRefusal(Exception):
    """A workbench path was rejected before a file was read."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def resolve_si_static(url_path: str) -> tuple[Path, str]:
    """Map ``/`` and ``/si/*`` onto one html, css, or js file inside ``apps/si``.

    A ``..`` segment, a null, or a suffix outside those three types is refused
    before the path is resolved. The resolved file must stay inside ``apps/si``.
    """
    if "\x00" in url_path or "\\" in url_path or url_path.startswith("//"):
        raise StaticRefusal(400, "path rejected")
    if url_path in ("/", "/si"):
        parts = ["index.html"]
    elif url_path.startswith("/si/"):
        relative = url_path[4:]
        if relative == "" or relative.startswith("/"):
            raise StaticRefusal(400, "path rejected")
        parts = relative.split("/")
    else:
        raise StaticRefusal(404, "not found")
    for part in parts:
        if part in ("", ".", "..") or _STATIC_NAME.fullmatch(part) is None:
            raise StaticRefusal(400, "path rejected")
    suffix = Path(parts[-1]).suffix.lower()
    if suffix not in _STATIC_TYPES:
        raise StaticRefusal(403, "type rejected")
    candidate = _SI_ROOT.joinpath(*parts).resolve()
    if not candidate.is_relative_to(_SI_ROOT):
        raise StaticRefusal(400, "path rejected")
    resolved_suffix = candidate.suffix.lower()
    if resolved_suffix not in _STATIC_TYPES or resolved_suffix != suffix:
        raise StaticRefusal(403, "type rejected")
    if not candidate.is_file():
        raise StaticRefusal(404, "not found")
    return candidate, _STATIC_TYPES[resolved_suffix]


class QueryAPIHandler(BaseHTTPRequestHandler):
    """Read-only JSON API. Failures → 4xx/5xx with error JSON."""

    server_version = "365DBR-QueryAPI/0.1"

    def log_message(self, format: str, *args: object) -> None:
        # Compact access log
        sys.stderr.write(f"{self.address_string()} - {format % args}\n")

    def _cors(self) -> None:
        # Local optional UI experiments only; not a public prod surface.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send(self, code: int, body: dict | list, *, cache: bool = False) -> None:
        data = _json_bytes(body)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if not cache:
            self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code: int, message: str, **extra) -> None:
        payload = {"ok": False, "error": message, **extra}
        self._send(code, payload)

    def _send_static(self, body: bytes, content_type: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", _STATIC_CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def _serve_si(self, path: str) -> None:
        try:
            file_path, content_type = resolve_si_static(path)
            body = file_path.read_bytes()
        except StaticRefusal as exc:
            self._err(exc.code, str(exc))
            return
        except OSError:
            self._err(404, "not found")
            return
        self._send_static(body, content_type)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route_get()
        except Exception as e:
            traceback.print_exc()
            self._err(500, f"internal error: {e}")

    def _route_get(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path or "/")
        qs = parse_qs(parsed.query or "")

        # Normalize trailing slash (except root)
        if path != "/" and path.endswith("/"):
            path = path.rstrip("/")

        if path == "/" or path == "/si" or path.startswith("/si/"):
            self._serve_si(path)
            return

        if path == "/health":
            self._send(
                200,
                {
                    "ok": True,
                    "service": "365DBR-query-api",
                    "phase": "4-option-A+5-annotations",
                    "note": "Static JSON remains primary for live daily reader",
                    "endpoints": [
                        "GET /",
                        "GET /si/*",
                        "GET /health",
                        "GET /verse/{verse_id}",
                        "GET /strong/{num}?limit=20",
                        "GET /day/{mmdd}?compact=1",
                        "GET /dual-read/{mmdd}?source=local",
                        "GET /speaker/{name}?limit=20",
                        "GET /theme/{name}?limit=20",
                        "GET /annotations/{verse_id}",
                        "GET /si-demo?speaker=&theme=&strong=&limit=20",
                        "GET /api/v1/health",
                        "GET /api/v1/query?q=",
                        "GET /api/v1/tier2?q=&category=&verse_id=",
                        "GET /api/v1/tier3?q=&source_org=&verse_id=",
                        "GET /api/v1/tier4-cache?q=&source_type=&caption_quality=",
                        "GET /api/v1/classify-source?url=",
                        "GET /api/v1/evaluate?q=&url=",
                    ],
                },
            )
            return

        parts = [p for p in path.split("/") if p]
        if not parts:
            self._err(404, "not found")
            return

        if len(parts) >= 3 and parts[0].lower() == "api" and parts[1].lower() == "v1":
            v1_qs = parse_qs(parsed.query or "", keep_blank_values=True)
            self._route_v1(parts[2].lower(), v1_qs)
            return

        head = parts[0].lower()

        if head == "verse" and len(parts) == 2:
            self._handle_verse(parts[1])
            return
        if head == "strong" and len(parts) == 2:
            limit = int((qs.get("limit") or ["20"])[0])
            self._handle_strong(parts[1], limit=limit)
            return
        if head == "day" and len(parts) == 2:
            compact = (qs.get("compact") or ["0"])[0] in ("1", "true", "yes")
            self._handle_day(parts[1], compact=compact)
            return
        if head in ("dual-read", "dual_read") and len(parts) == 2:
            source = (qs.get("source") or ["local"])[0]
            compact = (qs.get("compact") or ["0"])[0] in ("1", "true", "yes")
            self._handle_dual_read(parts[1], source=source, compact=compact)
            return
        if head == "speaker" and len(parts) == 2:
            limit = int((qs.get("limit") or ["20"])[0])
            self._handle_speaker(parts[1], limit=limit)
            return
        if head == "theme" and len(parts) == 2:
            limit = int((qs.get("limit") or ["20"])[0])
            self._handle_theme(parts[1], limit=limit)
            return
        if head == "annotations" and len(parts) == 2:
            self._handle_annotations(parts[1])
            return
        if head in ("si-demo", "si_demo") and len(parts) == 1:
            speaker = (qs.get("speaker") or [None])[0]
            theme = (qs.get("theme") or [None])[0]
            strong = (qs.get("strong") or [None])[0]
            limit = int((qs.get("limit") or ["20"])[0])
            self._handle_si_demo(speaker=speaker, theme=theme, strong=strong, limit=limit)
            return

        self._err(404, f"unknown path: {path}")

    def _route_v1(self, name: str, qs: dict[str, list[str]]) -> None:
        try:
            if name == "health":
                self._handle_v1_health()
                return
            if name == "query":
                self._handle_v1_query(qs)
                return
            if name == "tier2":
                self._handle_v1_tier2(qs)
                return
            if name == "tier3":
                self._handle_v1_tier3(qs)
                return
            if name == "tier4-cache":
                self._handle_v1_tier4_cache(qs)
                return
            if name == "classify-source":
                self._handle_v1_classify_source(qs)
                return
            if name == "evaluate":
                self._handle_v1_evaluate(qs)
                return
            self._err(404, "not found")
        except ValueError as exc:
            self._err(400, str(exc))
        except Exception:
            sys.stderr.write("api v1 request failed\n")
            self._err(500, "internal error")

    def _handle_v1_health(self) -> None:
        counts = vault_health()
        counts["tier4_cached_sources"] = count_tier4_cached_sources()
        self._send(200, {"ok": True, "service": "365DBR-query-api", **counts})

    def _handle_v1_query(self, qs: dict[str, list[str]]) -> None:
        payload = query_vault(
            _required_q(qs),
            limit_t1=_limit_param(qs, "limit_t1"),
            limit_t2=_limit_param(qs, "limit_t2"),
            limit_t3=_limit_param(qs, "limit_t3"),
            limit_t4=_limit_param(qs, "limit_t4"),
            source_org=_optional_param(qs, "source_org"),
        )
        self._send(200, {"ok": True, **payload})

    def _handle_v1_tier2(self, qs: dict[str, list[str]]) -> None:
        text = _required_q(qs)
        category = _optional_param(qs, "category")
        verse_id = _optional_param(qs, "verse_id")
        limit = _limit_param(qs, "limit")
        conn = get_connection()
        try:
            conn.read_only = True
            rows = search_tier2(conn, text, limit, category=category, verse_id=verse_id)
        finally:
            conn.close()
        self._send(
            200,
            {
                "ok": True,
                "query": text,
                "category": category,
                "verse_id": verse_id,
                "count": len(rows),
                "rows": [tier2_record_dict(row) for row in rows],
            },
        )

    def _handle_v1_tier3(self, qs: dict[str, list[str]]) -> None:
        text = _required_q(qs)
        source_org = _optional_param(qs, "source_org")
        verse_id = _optional_param(qs, "verse_id")
        limit = _limit_param(qs, "limit")
        conn = get_connection()
        try:
            conn.read_only = True
            rows = search_tier3(conn, text, limit, source_org=source_org, verse_id=verse_id)
        finally:
            conn.close()
        self._send(
            200,
            {
                "ok": True,
                "query": text,
                "source_org": source_org,
                "verse_id": verse_id,
                "count": len(rows),
                "rows": [tier3_record_dict(row) for row in rows],
            },
        )

    def _handle_v1_tier4_cache(self, qs: dict[str, list[str]]) -> None:
        text = _required_q(qs)
        source_type = _optional_param(qs, "source_type")
        caption_quality = _optional_param(qs, "caption_quality")
        limit = _limit_param(qs, "limit")
        rows = search_tier4_cache(text, source_type=source_type, caption_quality=caption_quality, limit=limit)
        self._send(
            200,
            {
                "ok": True,
                "query": text,
                "source_type": source_type,
                "caption_quality": caption_quality,
                "count": len(rows),
                "rows": [tier4_cache_record_dict(row) for row in rows],
            },
        )

    def _handle_v1_classify_source(self, qs: dict[str, list[str]]) -> None:
        classified = classify_external_source(_required_url(qs))
        self._send(200, {"ok": True, **classified.as_dict()})

    def _handle_v1_evaluate(self, qs: dict[str, list[str]]) -> None:
        text = _required_q(qs)
        source_url = _optional_http_url(qs)
        payload = query_vault(text)
        claim = payload.get("query")
        tier1 = payload.get("tier1")
        tier1_hits = tier1.get("hits") if isinstance(tier1, dict) else None
        tier2_hits = payload.get("tier2")
        if not isinstance(claim, str):
            raise RuntimeError("vault payload is missing the query")
        parsed = payload.get("parsed_query")
        mode = parsed.get("query_mode") if isinstance(parsed, dict) else None
        frame = parsed.get("question_frame") if isinstance(parsed, dict) else None
        refutation = payload.get("secular_premise_refutation")
        payload["seven_checks"] = run_seven_checks(
            claim,
            tier1_hits=_dict_rows(tier1_hits, "tier1 hits"),
            tier2_hits=_dict_rows(tier2_hits, "tier2 hits"),
            source_url=source_url,
            query_mode=mode if isinstance(mode, str) else None,
            question_frame=frame if isinstance(frame, str) else None,
            secular_premise_refutation=refutation if isinstance(refutation, dict) else None,
        )
        self._send(200, {"ok": True, **payload})

    def _handle_verse(self, verse_id: str) -> None:
        conn = get_connection()
        try:
            payload = load_verse(conn, verse_id)
            self._send(200, {"ok": True, **payload})
        except KeyError as e:
            self._err(404, str(e))
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_strong(self, num: str, *, limit: int) -> None:
        conn = get_connection()
        try:
            payload = search_strong(conn, num, limit=limit)
            self._send(200, {"ok": True, **payload})
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_day(self, day: str, *, compact: bool) -> None:
        conn = get_connection()
        try:
            payload = load_day(conn, day)
            if compact:
                first = next(iter(payload["verseMap"]))
                out = {
                    "ok": True,
                    "day": payload["day"],
                    "label": payload["label"],
                    "verseCount": payload["verseCount"],
                    "availableTranslations": payload["availableTranslations"],
                    "passages": payload["passages"],
                    "sample": {first: payload["verseMap"][first]},
                    "source": payload["source"],
                }
                self._send(200, out)
            else:
                self._send(200, {"ok": True, **payload})
        except KeyError as e:
            self._err(404, str(e))
        except (ValueError, RuntimeError) as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_dual_read(self, day: str, *, source: str, compact: bool = False) -> None:
        if source not in ("local", "prod"):
            self._err(400, "source must be local or prod")
            return
        conn = get_connection()
        try:
            report = dual_read_day(conn, day, source=source)
            # Always HTTP 200 with ok true/false so browsers show full JSON body
            # (409 "Conflict" is easy to misread as a broken response).
            if compact:
                out = {
                    "ok": report.get("ok"),
                    "day": report.get("day"),
                    "label": report.get("label"),
                    "source": report.get("source"),
                    "checked": report.get("checked"),
                    "plan_checked": report.get("plan_checked"),
                    "spillover_checked": report.get("spillover_checked"),
                    "mismatch_count": report.get("mismatch_count"),
                    "mismatches": report.get("mismatches", [])[:5],
                    "plan_missing_english_count": report.get("plan_missing_english_count"),
                    "plan_missing_english_sample": report.get("plan_missing_english_sample", [])[:5],
                    "notes": report.get("notes"),
                    "db_verse_count": report.get("db_verse_count"),
                    "json_lsv_count": report.get("json_lsv_count"),
                    "json_kjv_count": report.get("json_kjv_count"),
                }
                self._send(200, out)
            else:
                self._send(200, {"ok": report.get("ok"), **report})
        except FileNotFoundError as e:
            self._err(404, str(e))
        except (KeyError, ValueError, RuntimeError) as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_speaker(self, name: str, *, limit: int) -> None:
        conn = get_connection()
        try:
            payload = find_by_speaker(conn, name, limit=limit)
            self._send(200, {"ok": True, **payload})
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_theme(self, name: str, *, limit: int) -> None:
        conn = get_connection()
        try:
            # Path segment is literal; wrap for partial match like CLI
            filt = name if "%" in name else f"%{name}%"
            payload = find_by_theme(conn, filt, limit=limit)
            self._send(200, {"ok": True, **payload})
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_annotations(self, verse_id: str) -> None:
        conn = get_connection()
        try:
            payload = annotations_covering_verse(conn, verse_id)
            self._send(200, {"ok": True, **payload})
        except KeyError as e:
            self._err(404, str(e))
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()

    def _handle_si_demo(
        self,
        *,
        speaker: str | None,
        theme: str | None,
        strong: str | None,
        limit: int,
    ) -> None:
        conn = get_connection()
        try:
            th = theme
            if th and "%" not in th:
                th = f"%{th}%"
            payload = si_demo_query(conn, speaker=speaker, theme=th, strong=strong, limit=limit)
            self._send(200, {"ok": True, **payload})
        except ValueError as e:
            self._err(400, str(e))
        finally:
            conn.close()


def _dict_rows(value: object, name: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise RuntimeError(f"{name} are missing")
    rows: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise RuntimeError(f"{name} are missing")
        rows.append(dict(item))
    return rows


def _optional_http_url(qs: dict[str, list[str]]) -> str | None:
    raw = qs.get("url")
    if raw is None:
        return None
    if len(raw) != 1 or "\x00" in raw[0] or raw[0].strip() == "":
        raise ValueError("url is required")
    text = raw[0].strip()
    classify_external_source(text)
    return text


def _required_url(qs: dict[str, list[str]]) -> str:
    raw = qs.get("url")
    if raw is None or len(raw) != 1:
        raise ValueError("url is required")
    if "\x00" in raw[0] or raw[0].strip() == "":
        raise ValueError("url is required")
    return raw[0].strip()


def _required_q(qs: dict[str, list[str]]) -> str:
    raw = qs.get("q")
    if raw is None or len(raw) != 1:
        raise ValueError("q is required")
    if "\x00" in raw[0]:
        raise ValueError("q must be text")
    if raw[0].strip() == "":
        raise ValueError("q is required")
    return raw[0]


def _optional_param(qs: dict[str, list[str]], name: str) -> str | None:
    raw = qs.get(name)
    if raw is None or raw == [""]:
        return None
    if len(raw) != 1:
        raise ValueError(f"{name} must be a single value")
    text = raw[0].strip()
    if text == "" or "\x00" in text:
        raise ValueError(f"{name} must be a single value")
    return text


def _limit_param(qs: dict[str, list[str]], name: str, *, default: int = 10) -> int:
    raw = qs.get(name)
    if raw is None or raw == [""]:
        return default
    if len(raw) != 1:
        raise ValueError(f"{name} must be an integer from 1 to 100")
    text = raw[0].strip()
    if text == "":
        return default
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"{name} must be an integer from 1 to 100")
    value = int(text)
    if value < 1 or value > 100:
        raise ValueError(f"{name} must be an integer from 1 to 100")
    return value


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), QueryAPIHandler)


def main() -> int:
    parser = argparse.ArgumentParser(description="Phase 4 local read-only DB query API (static JSON remains primary)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default localhost)")
    parser.add_argument("--port", type=int, default=8765, help="Port (default 8765)")
    args = parser.parse_args()

    # Fail fast if DB unreachable
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) AS c FROM books")
            counted = cur.fetchone()
            if counted is None:
                raise RuntimeError("books count is missing")
            n = counted["c"]
        conn.close()
    except Exception as e:
        print(f"ERROR: cannot connect to DB: {e}", file=sys.stderr)
        print("Ensure docker compose up -d and db/.env DATABASE_URL are set.", file=sys.stderr)
        return 1

    httpd = make_server(args.host, args.port)
    print(f"365DBR query API listening on http://{args.host}:{args.port}/")
    print(f"  DB books row count smoke: {n}")
    print("  Static JSON remains primary for live daily reader.")
    print("  Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
