"""Unified 3-tier vault query. Read-only.

Tier 1 runs first. Engler's checks and Bleed decide whether Scripture has
spoken. Silence blocks Tier 2 and Tier 3 from promoting an answer. When
Tier 1 has spoken, Tier 2 may sit beside it as labeled corroboration, and
Tier 3 stays metadata. Neither lower tier is copied into the Tier 1 hits.
"""

from __future__ import annotations

from typing import Any, LiteralString

import psycopg

from .bleed import allows_labeled_corroboration
from .connection import get_connection
from .logic_layers import LowerTierClaim, evaluate_si_response
from .search import Tier1Hit, Tier1SearchResult, search_tier1
from .seven_checks import run_seven_checks
from .tier2 import Tier2Record, get_tier2_for_verses, search_tier2
from .tier3 import Tier3Record, get_tier3_for_verses, search_tier3

_ORGS = frozenset({"AiG", "ARJ", "CRSQ", "ICR"})
_SILENCE_T2 = "Tier 2 corroboration stays subordinate."
_SILENCE_T3 = "Tier 3 verified wisdom stays metadata."
_SILENCE_FALLBACK = "Tier 1 is silent. Tier 2 and Tier 3 cannot promote an answer."

_HEALTH_SQL: LiteralString = """
SELECT
    (SELECT COUNT(*)::int FROM verses) AS tier1_verses,
    (SELECT COUNT(*)::int FROM tier2_observable_reality) AS tier2_observable_reality,
    (SELECT COUNT(*)::int FROM tier3_verified_wisdom) AS tier3_verified_wisdom
"""


def query_vault(
    query: str,
    *,
    limit_t1: int = 10,
    limit_t2: int = 10,
    limit_t3: int = 10,
    source_org: str | None = None,
) -> dict[str, Any]:
    """Search Tier 1, then attach subordinate rows only when Tier 1 has spoken.

    ``limit_t1``, ``limit_t2``, and ``limit_t3`` are integers from 1 to 100.
    ``source_org`` limits Tier 3 to AiG, ARJ, CRSQ, or ICR. A silent Tier 1
    result returns ``status`` ``tier1_silent``, ``bleed_blocked`` true, and
    empty Tier 2 and Tier 3 lists. The payload includes ``seven_checks`` and
    is JSON-serializable.
    """
    text = _query(query)
    bounded_t1 = _limit(limit_t1, "limit_t1")
    bounded_t2 = _limit(limit_t2, "limit_t2")
    bounded_t3 = _limit(limit_t3, "limit_t3")
    org = _source_org(source_org)
    tier1 = search_tier1(text, limit=bounded_t1)
    verdict = evaluate_si_response(tier1)
    shown = verdict.payload.tier1
    foundation = verdict.payload.foundation
    silent = foundation == "silent" or shown.status != "speaks" or not shown.hits
    if silent:
        return _silent_payload(text, verdict.verdict, shown, foundation)
    return _spoken_payload(text, verdict.verdict, shown, foundation, bounded_t2, bounded_t3, org)


def vault_health() -> dict[str, int]:
    """Live row counts for the Tier 1, Tier 2, and Tier 3 tables."""
    conn = _read_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(_HEALTH_SQL)
            row = cur.fetchone()
    finally:
        conn.close()
    mapping = _mapping(row, "health")
    return {
        "tier1_verses": _count(mapping.get("tier1_verses"), "tier1_verses"),
        "tier2_observable_reality": _count(mapping.get("tier2_observable_reality"), "tier2_observable_reality"),
        "tier3_verified_wisdom": _count(mapping.get("tier3_verified_wisdom"), "tier3_verified_wisdom"),
    }


def tier2_record_dict(row: Tier2Record) -> dict[str, Any]:
    """One Tier 2 row. ``tier`` is 2. Flags and the primary source are kept."""
    return {
        "tier": row.tier,
        "id": row.id,
        "slug": row.slug,
        "category": row.category,
        "title": row.title,
        "summary": row.summary,
        "date_discovered": row.date_discovered,
        "historical_period": row.historical_period,
        "location": row.location,
        "primary_source": row.primary_source,
        "corroborated_verses": list(row.corroborated_verses),
        "assumptions_flagged": list(row.assumptions_flagged),
        "verification_status": row.verification_status,
        "content_sha256": row.content_sha256,
    }


def tier3_record_dict(row: Tier3Record) -> dict[str, Any]:
    """One Tier 3 row. Metadata only. ``kind`` is ``verified_wisdom``."""
    return {
        "tier": row.tier,
        "kind": row.kind,
        "id": row.id,
        "slug": row.slug,
        "source_org": row.source_org,
        "title": row.title,
        "author": row.author,
        "publish_date": row.publish_date,
        "url": row.url,
        "summary_meta": row.summary_meta,
        "topic_tags": list(row.topic_tags),
        "referenced_verses": list(row.referenced_verses),
        "verification_status": row.verification_status,
        "content_sha256": row.content_sha256,
    }


def _spoken_payload(
    text: str,
    verdict_name: str,
    shown: Tier1SearchResult,
    foundation: str,
    limit_t2: int,
    limit_t3: int,
    source_org: str | None,
) -> dict[str, Any]:
    tier2_allowed = allows_labeled_corroboration(tier=2, presented_as="tier2", tier1_silent=False)
    verse_ids = [hit.verse.verse_id for hit in shown.hits]
    conn = _read_conn()
    try:
        if tier2_allowed:
            anchored = get_tier2_for_verses(conn, verse_ids)
            phrase = search_tier2(conn, text, limit_t2)
            tier2_rows = _merge(anchored, phrase, limit_t2)
        else:
            tier2_rows = ()
        anchored_t3 = get_tier3_for_verses(conn, verse_ids, source_org=source_org)
        phrase_t3 = search_tier3(conn, text, limit_t3, source_org=source_org)
        tier3_rows = _merge(anchored_t3, phrase_t3, limit_t3)
    finally:
        conn.close()
    status = "tier1_contradicts" if foundation == "contradicts" else "tier1_speaks"
    return _payload(text, status, False, None, verdict_name, shown, foundation, tier2_rows, tier3_rows)


def _silent_payload(
    text: str,
    verdict_name: str,
    shown: Tier1SearchResult,
    foundation: str,
) -> dict[str, Any]:
    tier2_open = allows_labeled_corroboration(tier=2, presented_as="tier2", tier1_silent=True)
    tier3_open = allows_labeled_corroboration(tier=3, presented_as="tier3", tier1_silent=True)
    if tier2_open or tier3_open:
        reason = _SILENCE_FALLBACK
    else:
        reason = _silence_reason(shown)
    return _payload(text, "tier1_silent", True, reason, verdict_name, shown, foundation, (), ())


def _silence_reason(shown: Tier1SearchResult) -> str:
    probe = evaluate_si_response(
        shown,
        lower_tier_claims=(
            LowerTierClaim(tier=2, text=_SILENCE_T2, presented_as="tier2"),
            LowerTierClaim(tier=3, text=_SILENCE_T3, presented_as="tier3"),
        ),
    )
    for item in probe.violations:
        if item.code == "bleed.silence_promotion":
            return item.detail
    return _SILENCE_FALLBACK


def _payload(
    text: str,
    status: str,
    bleed_blocked: bool,
    reason: str | None,
    verdict_name: str,
    shown: Tier1SearchResult,
    foundation: str,
    tier2_rows: tuple[Tier2Record, ...],
    tier3_rows: tuple[Tier3Record, ...],
) -> dict[str, Any]:
    tier1_hits = [_tier1_hit(hit) for hit in shown.hits]
    tier2 = [tier2_record_dict(row) for row in tier2_rows]
    tier3 = [tier3_record_dict(row) for row in tier3_rows]
    flags = sorted({flag for row in tier2 for flag in row["assumptions_flagged"]})
    return {
        "query": text,
        "status": status,
        "bleed_blocked": bleed_blocked,
        "reason": reason,
        "tier1": {
            "tier": 1,
            "status": shown.status,
            "foundation": foundation,
            "verdict": verdict_name,
            "pass4": shown.pass4,
            "corpora": list(shown.corpora),
            "lower_tiers": shown.lower_tiers,
            "external_cross_references": shown.external_cross_references,
            "hits": tier1_hits,
        },
        "tier2": tier2,
        "tier3": tier3,
        "audit": {
            "tier1_count": len(tier1_hits),
            "tier2_count": len(tier2),
            "tier3_count": len(tier3),
            "bleed_blocked": bleed_blocked,
            "assumptions_flagged_present": flags,
            "foundation": foundation,
            "verdict": verdict_name,
            "pass4": shown.pass4,
        },
        "seven_checks": run_seven_checks(text, tier1_hits=tier1_hits, tier2_hits=tier2),
    }


def _tier1_hit(hit: Tier1Hit) -> dict[str, Any]:
    verse = hit.verse
    return {
        "tier": 1,
        "pass_id": hit.pass_id,
        "match": hit.match,
        "score": hit.score,
        "translation": hit.translation,
        "speaker_status": hit.speaker_status,
        "veracity_warning": hit.veracity_warning,
        "doctrinal_citation": hit.doctrinal_citation,
        "cited_as_god": hit.cited_as_god,
        "unit_ids": list(hit.unit_ids),
        "verse_id": verse.verse_id,
        "book": verse.book,
        "chapter": verse.chapter,
        "verse": verse.verse,
        "text": verse.text,
    }


def _merge[T](anchored: tuple[T, ...], phrase: tuple[T, ...], limit: int) -> tuple[T, ...]:
    """Verse-anchored rows first, then phrase hits, capped and de-duplicated by slug."""
    merged: list[T] = []
    seen: set[str] = set()
    for row in anchored + phrase:
        slug = _slug(row)
        if slug in seen:
            continue
        seen.add(slug)
        merged.append(row)
        if len(merged) >= limit:
            break
    return tuple(merged)


def _slug(row: object) -> str:
    slug = getattr(row, "slug", None)
    if not isinstance(slug, str) or slug == "":
        raise ValueError("tier row slug is missing")
    return slug


def _read_conn() -> psycopg.Connection[dict[str, Any]]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
    except Exception:
        conn.close()
        raise
    return conn


def _query(value: object) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("query must be text")
    text = value.strip()
    if text == "":
        raise ValueError("query must be text")
    return text


def _limit(value: object, name: str) -> int:
    if type(value) is not int or value < 1 or value > 100:
        raise ValueError(f"{name} must be an integer from 1 to 100")
    return value


def _source_org(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in _ORGS:
        raise ValueError("source_org must be AiG, ARJ, CRSQ, or ICR")
    return value


def _count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} count is missing")
    return value


def _mapping(row: object, where: str) -> dict[str, object]:
    if not isinstance(row, dict):
        raise ValueError(f"Expected a row at {where}")
    return row
