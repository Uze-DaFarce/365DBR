#!/usr/bin/env python3
"""Fail-closed static export of Tier 2 and Tier 3 vault packs.

This is not ``export_tier2_static.py``. That script writes the Tier 1
statement-veracity snapshot. This one reads ``tier2_observable_reality``
and ``tier3_verified_wisdom`` and writes LF-only canonical JSON under
``db/exports/si/``. The connection is read-only. The JSON has no
timestamps. Two successful runs write identical bytes.

Tier 3 rows are the metadata columns only. The table does not store an
article body, and this export does not add one.

Usage, from the monorepo root:
  python3 db/scripts/export_si_static.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402
from query.tier2 import tier2_content_sha256  # noqa: E402
from query.tier3 import tier3_content_sha256  # noqa: E402

EXPORT_DIR = ROOT / "db" / "exports" / "si"
TIER2_PATH = EXPORT_DIR / "tier2_observable_reality.json"
TIER3_PATH = EXPORT_DIR / "tier3_verified_wisdom.json"
MANIFEST_PATH = EXPORT_DIR / "si_manifest.json"
TIER2_NAME = "db/exports/si/tier2_observable_reality.json"
TIER3_NAME = "db/exports/si/tier3_verified_wisdom.json"
EXPECTED_TIER2 = 1468
EXPECTED_TIER3 = 8725
EXPECTED_TIER2_CATEGORIES = {
    "archaeology": 375,
    "historical_record": 54,
    "manuscript": 583,
    "observational_science": 456,
}
EXPECTED_TIER3_ORGS = {
    "AiG": 1812,
    "ARJ": 386,
    "CRSQ": 1426,
    "ICR": 5101,
}
TIER2_STATUSES = frozenset({"verified", "disputed", "retired"})
TIER3_STATUSES = frozenset({"triaged", "verified", "disputed", "retired"})

_TIER2_TOTAL: LiteralString = "SELECT COUNT(*)::int AS n FROM tier2_observable_reality"
_TIER3_TOTAL: LiteralString = "SELECT COUNT(*)::int AS n FROM tier3_verified_wisdom"
_TIER2_COUNTS: LiteralString = """
SELECT category, COUNT(*)::int AS n
FROM tier2_observable_reality
GROUP BY category
ORDER BY category
"""
_TIER3_COUNTS: LiteralString = """
SELECT source_org, COUNT(*)::int AS n
FROM tier3_verified_wisdom
GROUP BY source_org
ORDER BY source_org
"""
_TIER2_SQL: LiteralString = """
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
ORDER BY slug ASC
"""
_TIER3_SQL: LiteralString = """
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
ORDER BY slug ASC
"""


def _canonical_json(document: object) -> bytes:
    try:
        text = json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise SystemExit("Export payload is not JSON-serializable") from exc
    try:
        raw = (text + "\n").encode("utf-8")
    except UnicodeEncodeError as exc:
        raise SystemExit("Export payload is not UTF-8") from exc
    if b"\r" in raw or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
        raise SystemExit("Export payload is not LF-only")
    try:
        parsed: object = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit("Export payload is not JSON") from exc
    if parsed != document:
        raise SystemExit("Export payload does not round-trip")
    return raw


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or value == "" or value != value.strip():
        raise SystemExit(f"Expected text at {where}")
    if any(char in value for char in "\r\n\t\x00"):
        raise SystemExit(f"Expected a single line at {where}")
    return value


def _optional_text(value: object, where: str) -> str | None:
    if value is None:
        return None
    return _text(value, where)


def _text_list(value: object, where: str) -> list[str]:
    if isinstance(value, str) or not isinstance(value, list):
        raise SystemExit(f"Expected a list at {where}")
    return [_text(item, where) for item in value]


def _sha256(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise SystemExit(f"Expected sha256 at {where}")
    text = value.rstrip(" ")
    if text != value.strip() or len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise SystemExit(f"Expected sha256 at {where}")
    return text


def _integer(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SystemExit(f"Expected integer at {where}")
    return value


def _mapping(row: object, where: str) -> dict[str, Any]:
    if not isinstance(row, dict):
        raise SystemExit(f"Postgres returned no {where} row")
    return row


def _scalar(cur: Any, sql: LiteralString, where: str) -> int:
    cur.execute(sql)
    return _integer(_mapping(cur.fetchone(), where).get("n"), where)


def _group_counts(cur: Any, sql: LiteralString, column: str) -> dict[str, int]:
    cur.execute(sql)
    fetched: object = cur.fetchall()
    if not isinstance(fetched, list):
        raise SystemExit(f"Postgres returned no {column} counts")
    counts: dict[str, int] = {}
    for item in fetched:
        mapping = _mapping(item, column)
        name = _text(mapping.get(column), column)
        if name in counts:
            raise SystemExit(f"Duplicate {column} {name}")
        counts[name] = _integer(mapping.get("n"), column)
    return counts


def _require_counts(actual: dict[str, int], expected: dict[str, int], where: str) -> None:
    if actual != expected or sum(actual.values()) != sum(expected.values()):
        raise SystemExit(f"{where} counts {actual} do not match the locked counts")


def _rows(cur: Any, sql: LiteralString, where: str) -> list[dict[str, Any]]:
    cur.execute(sql)
    fetched: object = cur.fetchall()
    if not isinstance(fetched, list):
        raise SystemExit(f"Postgres returned no {where} rows")
    rows: list[dict[str, Any]] = []
    for item in fetched:
        rows.append(_mapping(item, where))
    return rows


def _export_tier2(cur: Any) -> tuple[dict[str, object], dict[str, int]]:
    total = _scalar(cur, _TIER2_TOTAL, "tier2 count")
    grouped = _group_counts(cur, _TIER2_COUNTS, "category")
    _require_counts(grouped, EXPECTED_TIER2_CATEGORIES, "tier2")
    if total != EXPECTED_TIER2:
        raise SystemExit(f"tier2_observable_reality row count is not {EXPECTED_TIER2}")
    fetched = _rows(cur, _TIER2_SQL, "tier2")
    counts = {name: 0 for name in EXPECTED_TIER2_CATEGORIES}
    packed: list[dict[str, object]] = []
    previous = ""
    for index, item in enumerate(fetched, start=1):
        where = f"tier2 row {index}"
        slug = _text(item.get("slug"), f"{where} slug")
        if slug <= previous:
            raise SystemExit(f"Tier 2 slug order broke at {slug}")
        previous = slug
        category = _text(item.get("category"), f"{slug} category")
        if category not in counts:
            raise SystemExit(f"{slug} category is not a Tier 2 category")
        status = _text(item.get("verification_status"), f"{slug} verification_status")
        if status not in TIER2_STATUSES:
            raise SystemExit(f"{slug} verification_status is not a Tier 2 status")
        title = _text(item.get("title"), f"{slug} title")
        summary = _text(item.get("summary"), f"{slug} summary")
        date_discovered = _optional_text(item.get("date_discovered"), f"{slug} date_discovered")
        historical_period = _optional_text(item.get("historical_period"), f"{slug} historical_period")
        location = _optional_text(item.get("location"), f"{slug} location")
        primary_source = _text(item.get("primary_source"), f"{slug} primary_source")
        corroborated_verses = _text_list(item.get("corroborated_verses"), f"{slug} corroborated_verses")
        assumptions_flagged = _text_list(item.get("assumptions_flagged"), f"{slug} assumptions_flagged")
        digest = _sha256(item.get("content_sha256"), f"{slug} content_sha256")
        try:
            expected = tier2_content_sha256(
                slug=slug,
                category=category,
                title=title,
                summary=summary,
                date_discovered=date_discovered,
                historical_period=historical_period,
                location=location,
                primary_source=primary_source,
                corroborated_verses=corroborated_verses,
                verification_status=status,
                assumptions_flagged=assumptions_flagged,
            )
        except ValueError as exc:
            raise SystemExit(f"{slug} content rejected") from exc
        if expected != digest:
            raise SystemExit(f"{slug} content_sha256 does not match its stored content")
        counts[category] += 1
        packed.append(
            {
                "assumptions_flagged": assumptions_flagged,
                "category": category,
                "content_sha256": digest,
                "corroborated_verses": corroborated_verses,
                "date_discovered": date_discovered,
                "historical_period": historical_period,
                "location": location,
                "primary_source": primary_source,
                "slug": slug,
                "summary": summary,
                "title": title,
                "verification_status": status,
            }
        )
    _require_counts(counts, EXPECTED_TIER2_CATEGORIES, "tier2 export")
    if len(packed) != EXPECTED_TIER2:
        raise SystemExit(f"Exported {len(packed)} Tier 2 rows, expected {EXPECTED_TIER2}")
    document: dict[str, object] = {
        "metadata": {
            "category_counts": counts,
            "row_count": len(packed),
            "table": "tier2_observable_reality",
        },
        "rows": packed,
    }
    return document, counts


def _export_tier3(cur: Any) -> tuple[dict[str, object], dict[str, int]]:
    total = _scalar(cur, _TIER3_TOTAL, "tier3 count")
    grouped = _group_counts(cur, _TIER3_COUNTS, "source_org")
    _require_counts(grouped, EXPECTED_TIER3_ORGS, "tier3")
    if total != EXPECTED_TIER3:
        raise SystemExit(f"tier3_verified_wisdom row count is not {EXPECTED_TIER3}")
    fetched = _rows(cur, _TIER3_SQL, "tier3")
    counts = {name: 0 for name in EXPECTED_TIER3_ORGS}
    packed: list[dict[str, object]] = []
    previous = ""
    for index, item in enumerate(fetched, start=1):
        where = f"tier3 row {index}"
        slug = _text(item.get("slug"), f"{where} slug")
        if slug <= previous:
            raise SystemExit(f"Tier 3 slug order broke at {slug}")
        previous = slug
        source_org = _text(item.get("source_org"), f"{slug} source_org")
        if source_org not in counts:
            raise SystemExit(f"{slug} source_org is not a Tier 3 source")
        status = _text(item.get("verification_status"), f"{slug} verification_status")
        if status not in TIER3_STATUSES:
            raise SystemExit(f"{slug} verification_status is not a Tier 3 status")
        title = _text(item.get("title"), f"{slug} title")
        author = _optional_text(item.get("author"), f"{slug} author")
        publish_date = _optional_text(item.get("publish_date"), f"{slug} publish_date")
        url = _text(item.get("url"), f"{slug} url")
        summary_meta = _text(item.get("summary_meta"), f"{slug} summary_meta")
        topic_tags = _text_list(item.get("topic_tags"), f"{slug} topic_tags")
        referenced_verses = _text_list(item.get("referenced_verses"), f"{slug} referenced_verses")
        digest = _sha256(item.get("content_sha256"), f"{slug} content_sha256")
        try:
            expected = tier3_content_sha256(
                slug=slug,
                source_org=source_org,
                title=title,
                author=author,
                publish_date=publish_date,
                url=url,
                summary_meta=summary_meta,
                topic_tags=topic_tags,
                referenced_verses=referenced_verses,
                verification_status=status,
            )
        except ValueError as exc:
            raise SystemExit(f"{slug} content rejected") from exc
        if expected != digest:
            raise SystemExit(f"{slug} content_sha256 does not match its stored content")
        counts[source_org] += 1
        packed.append(
            {
                "author": author,
                "content_sha256": digest,
                "publish_date": publish_date,
                "referenced_verses": referenced_verses,
                "slug": slug,
                "source_org": source_org,
                "summary_meta": summary_meta,
                "title": title,
                "topic_tags": topic_tags,
                "url": url,
                "verification_status": status,
            }
        )
    _require_counts(counts, EXPECTED_TIER3_ORGS, "tier3 export")
    if len(packed) != EXPECTED_TIER3:
        raise SystemExit(f"Exported {len(packed)} Tier 3 rows, expected {EXPECTED_TIER3}")
    document: dict[str, object] = {
        "metadata": {
            "row_count": len(packed),
            "source_org_counts": counts,
            "table": "tier3_verified_wisdom",
        },
        "rows": packed,
    }
    return document, counts


def _file_entry(path: str, payload: bytes, rows: int) -> dict[str, object]:
    return {
        "bytes": len(payload),
        "path": path,
        "rows": rows,
        "sha256": hashlib.sha256(payload).hexdigest(),
    }


def _publish(payloads: Sequence[tuple[Path, bytes]]) -> None:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, Path]] = []
    try:
        for path, payload in payloads:
            temporary = path.with_name(f".{path.name}.tmp")
            temporary.write_bytes(payload)
            staged.append((temporary, path))
        for temporary, path in staged:
            temporary.replace(path)
    finally:
        for temporary, _path in staged:
            if temporary.exists():
                temporary.unlink()
    for path, payload in payloads:
        if path.read_bytes() != payload:
            raise SystemExit(f"Export read-back mismatch for {path.name}")


def _open_read_only() -> Any:
    connection = get_connection()
    connection.read_only = True
    if connection.read_only is not True:
        connection.close()
        raise SystemExit("Export connection is not read-only")
    return connection


def main() -> None:
    connection = _open_read_only()
    try:
        with connection.cursor() as cur:
            tier2_document, tier2_counts = _export_tier2(cur)
            tier3_document, tier3_counts = _export_tier3(cur)
            if _scalar(cur, _TIER2_TOTAL, "tier2 count") != EXPECTED_TIER2:
                raise SystemExit("Tier 2 count changed during export")
            if _scalar(cur, _TIER3_TOTAL, "tier3 count") != EXPECTED_TIER3:
                raise SystemExit("Tier 3 count changed during export")
    finally:
        connection.close()

    tier2_payload = _canonical_json(tier2_document)
    tier3_payload = _canonical_json(tier3_document)
    manifest = {
        "files": [
            _file_entry(TIER2_NAME, tier2_payload, EXPECTED_TIER2),
            _file_entry(TIER3_NAME, tier3_payload, EXPECTED_TIER3),
        ],
        "tiers": {
            "tier2_observable_reality": {
                "category_counts": tier2_counts,
                "rows": EXPECTED_TIER2,
            },
            "tier3_verified_wisdom": {
                "rows": EXPECTED_TIER3,
                "source_org_counts": tier3_counts,
            },
        },
    }
    manifest_payload = _canonical_json(manifest)
    _publish(
        (
            (TIER2_PATH, tier2_payload),
            (TIER3_PATH, tier3_payload),
            (MANIFEST_PATH, manifest_payload),
        )
    )
    tier2_sha = hashlib.sha256(tier2_payload).hexdigest()
    tier3_sha = hashlib.sha256(tier3_payload).hexdigest()
    manifest_sha = hashlib.sha256(manifest_payload).hexdigest()
    print(
        f"OK | tier2_rows={EXPECTED_TIER2} | tier2_bytes={len(tier2_payload)} | tier2_sha256={tier2_sha} | "
        f"tier3_rows={EXPECTED_TIER3} | tier3_bytes={len(tier3_payload)} | tier3_sha256={tier3_sha} | "
        f"manifest_bytes={len(manifest_payload)} | manifest_sha256={manifest_sha}"
    )


if __name__ == "__main__":
    main()
