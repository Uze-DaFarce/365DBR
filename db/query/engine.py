"""Unified vault query. Read-only.

Tier 1 runs first. A claim that directly contradicts Tier 1 returns
``contradicts_tier1``, the refuting verses, and empty lower tiers.
When Tier 1 is silent the status stays ``tier1_silent`` and
``bleed_blocked`` stays true: lower tiers are not Scriptural authority.
Matching Tier 2, Tier 3, and frozen Tier 4 rows are still returned as
labeled provenance. When Tier 1 has spoken, Tier 2 may sit beside it as
labeled corroboration, Tier 3 stays metadata, and Tier 4 is the local
frozen cache. No lower tier is copied into the Tier 1 hits. The cache
search does not open a live URL.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, LiteralString

import psycopg

from .bleed import allows_labeled_corroboration
from .concepts import SecularPremiseRefutation, unchallenged_premise_hit
from .connection import get_connection
from .filters import (
    load_tier2_matches,
    load_tier3_matches,
    load_tier4_matches,
    narrow_tier2,
    narrow_tier3,
    tier1_hits,
)
from .lexical import lookup_lemma_verses
from .logic_layers import evaluate_si_response
from .normalize import NormalizedQuery, normalize_query
from .parser import ParsedQuery, parse_query
from .propositions import PropositionAnalysis, apply_speaker_guardrail, evaluate_proposition
from .retrieval import content_match_query, retrieve_verified_verse, tier4_body_matches
from .search import TIER1_CORPORA, Pass4State, Tier1Hit, Tier1SearchResult, load_anchor_hits, search_tier1
from .seven_checks import run_seven_checks
from .tier2 import Tier2Record, get_tier2_for_verses
from .tier3 import Tier3Record, get_tier3_for_verses
from .tier4 import Tier4CacheRecord, tier4_cache_record_dict

_ORGS = frozenset({"AiG", "ARJ", "CRSQ", "ICR"})
_SILENCE_PROCEED = (
    "Tier 1 is silent. Silence is logged. "
    "Tier 2, Tier 3, and Tier 4 are not Scriptural authority. "
    "Matching rows are labeled provenance only."
)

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
    limit_t4: int = 10,
    source_org: str | None = None,
) -> dict[str, Any]:
    """Search Tier 1, then attach subordinate rows with their tier labels.

    ``limit_t1``, ``limit_t2``, ``limit_t3``, and ``limit_t4`` are integers
    from 1 to 100. ``source_org`` limits Tier 3 to AiG, ARJ, CRSQ, or ICR.
    A silent Tier 1 result returns ``status`` ``tier1_silent`` and
    ``bleed_blocked`` true. Matching Tier 2, Tier 3, and frozen Tier 4 rows
    are still returned, labeled as provenance and not Scriptural authority.
    A claim that contradicts Tier 1 returns ``status`` ``contradicts_tier1``,
    ``bleed_blocked`` true, ``refuting_verses``, and empty lower tiers.
    Tier 4 reads the frozen cache and does not open a live URL. The payload
    includes ``parsed_query``, ``seven_checks``, ``proposition_analysis``,
    ``normalized_query``, ``expansions_applied``, ``lexical_expansions``,
    ``entities_resolved``, ``concept_routing``, ``secular_premise_refutation``,
    and ``literal_term_silent``, and is JSON-serializable. A refuted speaker
    quote is badged and is not divine endorsement.
    """
    text = _query(query)
    bounded_t1 = _limit(limit_t1, "limit_t1")
    bounded_t2 = _limit(limit_t2, "limit_t2")
    bounded_t3 = _limit(limit_t3, "limit_t3")
    bounded_t4 = _limit(limit_t4, "limit_t4")
    org = _source_org(source_org)
    parsed = parse_query(text)
    normalize_input = text if parsed.plain else (parsed.search_text or text)
    prepared = normalize_query(normalize_input)
    bridge = _bridge(prepared, parsed)
    analysis = evaluate_proposition(text, query_mode=parsed.query_mode)
    if analysis.halts:
        return _with_analysis(_refuted_payload(text, prepared, analysis, parsed, bridge), analysis)
    tier1 = _with_concept_anchors(_tier1_search(text, parsed, prepared, bounded_t1), prepared, bounded_t1)
    if analysis.verdict == "tier1_speaks" and analysis.verse_ids:
        tier1 = _prepend_anchors(tier1, analysis.verse_ids, bounded_t1)
    if _quotes_only(tier1):
        return _with_analysis(_speaker_quote_payload(text, prepared, tier1, parsed, bridge), analysis)
    verdict = evaluate_si_response(tier1)
    shown = verdict.payload.tier1
    foundation = verdict.payload.foundation
    silent = foundation == "silent" or shown.status != "speaks" or not shown.hits
    verse_ids = [] if silent else [hit.verse.verse_id for hit in shown.hits]
    if not parsed.wants_tier(1):
        shown = replace(shown, hits=())
    tier2_rows, tier3_rows, tier4_rows = _drop_unchallenged(
        prepared.secular_premise_refutation,
        *_lower_tiers(
            text,
            parsed,
            verse_ids,
            bounded_t2,
            bounded_t3,
            bounded_t4,
            org,
            anchor=not silent,
        ),
    )
    if silent:
        return _with_analysis(
            _payload(
                text,
                "tier1_silent",
                True,
                _SILENCE_PROCEED,
                verdict.verdict,
                shown,
                foundation,
                tier2_rows,
                tier3_rows,
                tier4_rows,
                prepared,
                parsed,
                bridge,
            ),
            analysis,
        )
    status = "tier1_contradicts" if foundation == "contradicts" else "tier1_speaks"
    return _with_analysis(
        _payload(
            text,
            status,
            False,
            None,
            verdict.verdict,
            shown,
            foundation,
            tier2_rows,
            tier3_rows,
            tier4_rows,
            prepared,
            parsed,
            bridge,
        ),
        analysis,
    )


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


def _bridge(prepared: NormalizedQuery, parsed: ParsedQuery) -> dict[str, Any]:
    """Lexical audit. Lemma rows are loaded only for strongs: or lemma: filters."""
    lemma_rows: list[dict[str, Any]] = []
    if parsed.strongs or parsed.lemmas:
        conn = _read_conn()
        try:
            lemma_rows = [
                row.as_dict()
                for row in lookup_lemma_verses(conn, strongs=parsed.strongs, lemmas=parsed.lemmas, limit=20)
            ]
        finally:
            conn.close()
    return {
        "lexical_expansions": [row.as_dict() for row in prepared.lexical_expansions],
        "entities_resolved": [row.as_dict() for row in prepared.entities_resolved],
        "lemma_verses": lemma_rows,
    }


def _refuted_payload(
    text: str,
    prepared: NormalizedQuery,
    analysis: PropositionAnalysis,
    parsed: ParsedQuery,
    bridge: dict[str, Any],
) -> dict[str, Any]:
    hits = apply_speaker_guardrail([_refuting_hit(verse_id) for verse_id in analysis.verse_ids])
    reason = (
        f"{analysis.reason} The claim contradicts Tier 1 Scripture. "
        "Tiers 2, 3, and 4 are halted."
    )
    expansions = list(prepared.expansions_applied)
    parsed_query = parsed.summary()
    return {
        "query": text,
        "status": "contradicts_tier1",
        "bleed_blocked": True,
        "reason": reason,
        "normalized_query": prepared.normalized,
        "expansions_applied": expansions,
        "lexical_expansions": bridge["lexical_expansions"],
        "entities_resolved": bridge["entities_resolved"],
        **_concept_fields(prepared),
        "parsed_query": parsed_query,
        "refuting_verses": hits,
        "tier1": {
            "tier": 1,
            "status": "contradicts",
            "foundation": "contradicts",
            "verdict": "blocked",
            "pass4": "not-run",
            "corpora": list(TIER1_CORPORA),
            "lower_tiers": "closed",
            "external_cross_references": "excluded",
            "hits": hits,
        },
        "tier2": [],
        "tier3": [],
        "tier4": [],
        "audit": {
            "tier1_count": len(hits),
            "tier2_count": 0,
            "tier3_count": 0,
            "tier4_count": 0,
            "bleed_blocked": True,
            "assumptions_flagged_present": [],
            "foundation": "contradicts",
            "verdict": "blocked",
            "pass4": "not-run",
            "normalized_query": prepared.normalized,
            "expansions_applied": expansions,
            "lexical_expansions": bridge["lexical_expansions"],
            "entities_resolved": bridge["entities_resolved"],
            **_concept_fields(prepared),
            "lemma_verses": bridge["lemma_verses"],
            "parsed_query": parsed_query,
        },
        "seven_checks": _checks(text, parsed, hits, [], prepared),
    }


def _speaker_quote_payload(
    text: str,
    prepared: NormalizedQuery,
    tier1: Tier1SearchResult,
    parsed: ParsedQuery,
    bridge: dict[str, Any],
) -> dict[str, Any]:
    """Halt when every Tier 1 hit is a refuted speaker quote."""
    quotes = apply_speaker_guardrail([_tier1_hit(hit) for hit in tier1.hits])
    ref_ids: list[str] = []
    for hit in quotes:
        values = hit.get("refutation_verse_ids")
        if isinstance(values, str) or not isinstance(values, list):
            continue
        for verse_id in values:
            if isinstance(verse_id, str) and verse_id not in ref_ids:
                ref_ids.append(verse_id)
    refuting = apply_speaker_guardrail([_refuting_hit(verse_id) for verse_id in ref_ids])
    reason = (
        "The only Tier 1 hits are refuted speaker quotes. "
        "The result means the word is written. It does not mean God said it. "
        "Tiers 2, 3, and 4 are halted."
    )
    expansions = list(prepared.expansions_applied)
    parsed_query = parsed.summary()
    return {
        "query": text,
        "status": "contradicts_tier1",
        "bleed_blocked": True,
        "reason": reason,
        "normalized_query": prepared.normalized,
        "expansions_applied": expansions,
        "lexical_expansions": bridge["lexical_expansions"],
        "entities_resolved": bridge["entities_resolved"],
        **_concept_fields(prepared),
        "parsed_query": parsed_query,
        "refuting_verses": refuting,
        "tier1": {
            "tier": 1,
            "status": "contradicts",
            "foundation": "contradicts",
            "verdict": "blocked",
            "pass4": tier1.pass4,
            "corpora": list(tier1.corpora),
            "lower_tiers": "closed",
            "external_cross_references": "excluded",
            "hits": quotes,
        },
        "tier2": [],
        "tier3": [],
        "tier4": [],
        "audit": {
            "tier1_count": len(quotes),
            "tier2_count": 0,
            "tier3_count": 0,
            "tier4_count": 0,
            "bleed_blocked": True,
            "assumptions_flagged_present": [],
            "foundation": "contradicts",
            "verdict": "blocked",
            "pass4": tier1.pass4,
            "normalized_query": prepared.normalized,
            "expansions_applied": expansions,
            "lexical_expansions": bridge["lexical_expansions"],
            "entities_resolved": bridge["entities_resolved"],
            **_concept_fields(prepared),
            "lemma_verses": bridge["lemma_verses"],
            "parsed_query": parsed_query,
        },
        "seven_checks": _checks(text, parsed, quotes, [], prepared),
    }


def _quotes_only(result: Tier1SearchResult) -> bool:
    if not result.hits:
        return False
    for hit in result.hits:
        refuted = any(row.effective_veracity == "explicitly-refuted" for row in hit.verse.attributions)
        if not refuted or hit.cited_as_god:
            return False
    return True


def _prepend_anchors(result: Tier1SearchResult, verse_ids: tuple[str, ...], limit: int) -> Tier1SearchResult:
    """Place proposition answer verses ahead of cascade hits."""
    present = {hit.verse.verse_id for hit in result.hits}
    missing = tuple(verse_id for verse_id in verse_ids if verse_id not in present)
    loaded = {hit.verse.verse_id: hit for hit in load_anchor_hits(missing)} if missing else {}
    by_id = {hit.verse.verse_id: hit for hit in result.hits}
    by_id.update(loaded)
    ordered: list[Tier1Hit] = []
    seen: set[str] = set()
    for verse_id in verse_ids:
        hit = by_id.get(verse_id)
        if hit is None or verse_id in seen:
            continue
        seen.add(verse_id)
        ordered.append(hit)
    for hit in result.hits:
        if hit.verse.verse_id in seen:
            continue
        seen.add(hit.verse.verse_id)
        ordered.append(hit)
        if len(ordered) >= limit:
            break
    kept = tuple(ordered[:limit])
    status = "speaks" if kept else result.status
    return replace(result, status=status, hits=kept)


def _with_analysis(payload: dict[str, Any], analysis: PropositionAnalysis) -> dict[str, Any]:
    report = analysis.as_dict()
    payload["proposition_analysis"] = report
    audit = payload.get("audit")
    if isinstance(audit, dict):
        audit["proposition_analysis"] = report
    return payload


def _tier1_search(
    text: str,
    parsed: ParsedQuery,
    prepared: NormalizedQuery,
    limit: int,
) -> Tier1SearchResult:
    """Plain prose stays on the cascade. Verse operators use parameterized SQL."""
    if parsed.plain:
        return search_tier1(text, limit=limit)
    if parsed.tier1_uses_sql():
        return _sql_tier1(text, parsed, prepared, limit)
    if parsed.search_text:
        # Keep quote marks so a quoted phrase is not stemmed or stopword-stripped.
        cascade_query = text if parsed.phrases else parsed.search_text
        return search_tier1(cascade_query, limit=limit)
    return _empty_tier1(text, prepared)


def _sql_tier1(
    text: str,
    parsed: ParsedQuery,
    prepared: NormalizedQuery,
    limit: int,
) -> Tier1SearchResult:
    conn = _read_conn()
    try:
        hits = tier1_hits(conn, parsed, limit)
    finally:
        conn.close()
    status = "speaks" if hits else "silent"
    pass4: Pass4State = "not-run" if hits else "none"
    return Tier1SearchResult(
        status=status,
        query=text,
        original_sequence=(),
        corpora=TIER1_CORPORA,
        hits=hits,
        lower_tiers="closed",
        pass4=pass4,
        external_cross_references="excluded",
        normalized_query=prepared.normalized,
        expansions_applied=prepared.expansions_applied,
    )


def _empty_tier1(text: str, prepared: NormalizedQuery) -> Tier1SearchResult:
    return Tier1SearchResult(
        status="silent",
        query=text,
        original_sequence=(),
        corpora=TIER1_CORPORA,
        hits=(),
        lower_tiers="closed",
        pass4="none",
        external_cross_references="excluded",
        normalized_query=prepared.normalized,
        expansions_applied=prepared.expansions_applied,
    )


def _lower_tiers(
    text: str,
    parsed: ParsedQuery,
    verse_ids: list[str],
    limit_t2: int,
    limit_t3: int,
    limit_t4: int,
    source_org: str | None,
    *,
    anchor: bool,
) -> tuple[tuple[Tier2Record, ...], tuple[Tier3Record, ...], tuple[Tier4CacheRecord, ...]]:
    """Verse-anchored rows first when Tier 1 has spoken, then the phrase or SQL match."""
    reduced = ""
    framing_stripped = False
    conn = _read_conn()
    try:
        tier2_anchors: tuple[Tier2Record, ...] = ()
        tier2_open = allows_labeled_corroboration(tier=2, presented_as="tier2", tier1_silent=False)
        if anchor and parsed.wants_tier(2) and verse_ids and tier2_open:
            tier2_anchors = get_tier2_for_verses(conn, verse_ids)
            if not parsed.plain:
                tier2_anchors = narrow_tier2(conn, tier2_anchors, parsed)
        orgs = _matching_orgs(parsed, source_org)
        org_blocked = source_org is not None and bool(parsed.orgs) and not orgs
        tier3_anchors: tuple[Tier3Record, ...] = ()
        if anchor and parsed.wants_tier(3) and verse_ids and not org_blocked:
            tier3_anchors = get_tier3_for_verses(conn, verse_ids, source_org=source_org)
            if not parsed.plain:
                tier3_anchors = narrow_tier3(conn, tier3_anchors, parsed, orgs)
        tier2 = _merge(tier2_anchors, load_tier2_matches(conn, parsed, text, limit_t2), limit_t2)
        tier3 = _merge(tier3_anchors, load_tier3_matches(conn, parsed, text, limit_t3, source_org), limit_t3)
        reduced, framing_stripped = content_match_query(text)
        if parsed.plain and framing_stripped:
            if not tier2:
                tier2 = _merge(tier2_anchors, load_tier2_matches(conn, parsed, reduced, limit_t2), limit_t2)
            if not tier3:
                tier3 = _merge(tier3_anchors, load_tier3_matches(conn, parsed, reduced, limit_t3, source_org), limit_t3)
    finally:
        conn.close()
    tier4 = load_tier4_matches(parsed, text, limit_t4)
    if parsed.plain and framing_stripped and not tier4:
        tier4 = load_tier4_matches(parsed, reduced, limit_t4)
        if not tier4:
            tier4 = tier4_body_matches(reduced, limit_t4)
    return tier2, tier3, tier4


def _matching_orgs(parsed: ParsedQuery, source_org: str | None) -> tuple[str, ...]:
    if source_org is None:
        return parsed.orgs
    if not parsed.orgs:
        return (source_org,)
    return tuple(org for org in parsed.orgs if org == source_org)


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
    tier4_rows: tuple[Tier4CacheRecord, ...],
    prepared: NormalizedQuery,
    parsed: ParsedQuery,
    bridge: dict[str, Any],
) -> dict[str, Any]:
    silent = status == "tier1_silent"
    label_lower = silent or prepared.literal_term_silent
    tier1_rows = apply_speaker_guardrail([_tier1_hit(hit) for hit in shown.hits])
    tier2 = _provenance([tier2_record_dict(row) for row in tier2_rows], "tier2", label_lower)
    tier3 = _provenance([tier3_record_dict(row) for row in tier3_rows], "tier3", label_lower)
    tier4 = _provenance([tier4_cache_record_dict(row) for row in tier4_rows], "tier4", label_lower)
    flags = sorted({flag for row in tier2 for flag in row["assumptions_flagged"]})
    expansions = list(prepared.expansions_applied)
    parsed_query = parsed.summary()
    return {
        "query": text,
        "status": status,
        "bleed_blocked": bleed_blocked,
        "reason": reason,
        "normalized_query": prepared.normalized,
        "expansions_applied": expansions,
        "lexical_expansions": bridge["lexical_expansions"],
        "entities_resolved": bridge["entities_resolved"],
        **_concept_fields(prepared),
        "parsed_query": parsed_query,
        "refuting_verses": [],
        "tier1": {
            "tier": 1,
            "status": shown.status,
            "foundation": foundation,
            "verdict": verdict_name,
            "pass4": shown.pass4,
            "corpora": list(shown.corpora),
            "lower_tiers": shown.lower_tiers,
            "external_cross_references": shown.external_cross_references,
            "hits": tier1_rows,
        },
        "tier2": tier2,
        "tier3": tier3,
        "tier4": tier4,
        "audit": {
            "tier1_count": len(tier1_rows),
            "tier2_count": len(tier2),
            "tier3_count": len(tier3),
            "tier4_count": len(tier4),
            "bleed_blocked": bleed_blocked,
            "assumptions_flagged_present": flags,
            "foundation": foundation,
            "verdict": verdict_name,
            "pass4": shown.pass4,
            "normalized_query": prepared.normalized,
            "expansions_applied": expansions,
            "lexical_expansions": bridge["lexical_expansions"],
            "entities_resolved": bridge["entities_resolved"],
            **_concept_fields(prepared),
            "lemma_verses": bridge["lemma_verses"],
            "parsed_query": parsed_query,
        },
        "seven_checks": _checks(text, parsed, tier1_rows, tier2, prepared),
    }


def _checks(
    text: str,
    parsed: ParsedQuery,
    tier1_rows: list[dict[str, Any]],
    tier2_rows: list[dict[str, Any]],
    prepared: NormalizedQuery,
) -> dict[str, Any]:
    refutation = prepared.secular_premise_refutation
    return run_seven_checks(
        text,
        tier1_hits=tier1_rows,
        tier2_hits=tier2_rows,
        query_mode=parsed.query_mode,
        question_frame=parsed.question_frame,
        secular_premise_refutation=None if refutation is None else refutation.as_dict(),
    )


def _with_concept_anchors(
    result: Tier1SearchResult,
    prepared: NormalizedQuery,
    limit: int,
) -> Tier1SearchResult:
    """Keep concept and secular-premise anchors ahead of cascade hits.

    A boolean ``or`` does not run the plain cascade, so those anchors are
    loaded here and placed first. The limit still applies.
    """
    wanted = _concept_anchor_ids(prepared)
    if not wanted:
        return result
    present = {hit.verse.verse_id for hit in result.hits}
    missing = tuple(verse_id for verse_id in wanted if verse_id not in present)
    loaded = {hit.verse.verse_id: hit for hit in load_anchor_hits(missing)} if missing else {}
    by_id = {hit.verse.verse_id: hit for hit in result.hits}
    by_id.update(loaded)
    ordered: list[Tier1Hit] = []
    seen: set[str] = set()
    for verse_id in wanted:
        hit = by_id.get(verse_id)
        if hit is None or verse_id in seen:
            continue
        seen.add(verse_id)
        ordered.append(hit)
    for hit in result.hits:
        if hit.verse.verse_id in seen:
            continue
        seen.add(hit.verse.verse_id)
        ordered.append(hit)
        if len(ordered) >= limit:
            break
    kept = tuple(ordered[:limit])
    status = "speaks" if kept else result.status
    return replace(result, status=status, hits=kept)


def _concept_anchor_ids(prepared: NormalizedQuery) -> tuple[str, ...]:
    found: list[str] = []
    for route in prepared.concept_routing:
        for verse_id in route.anchor_verses:
            if verse_id not in found:
                found.append(verse_id)
    premise = prepared.secular_premise_refutation
    if premise is not None:
        for verse_id in premise.anchor_verses:
            if verse_id not in found:
                found.append(verse_id)
    return tuple(found)


def _concept_fields(prepared: NormalizedQuery) -> dict[str, Any]:
    refutation = prepared.secular_premise_refutation
    return {
        "concept_routing": [row.as_dict() for row in prepared.concept_routing],
        "secular_premise_refutation": None if refutation is None else refutation.as_dict(),
        "literal_term_silent": prepared.literal_term_silent,
        "quantity_qualifiers": list(prepared.quantity_qualifiers),
    }


def _drop_unchallenged(
    premise: SecularPremiseRefutation | None,
    tier2_rows: tuple[Tier2Record, ...],
    tier3_rows: tuple[Tier3Record, ...],
    tier4_rows: tuple[Tier4CacheRecord, ...],
) -> tuple[tuple[Tier2Record, ...], tuple[Tier3Record, ...], tuple[Tier4CacheRecord, ...]]:
    """Drop lower-tier rows that repeat a secular label without flagging it."""
    if premise is None:
        return tier2_rows, tier3_rows, tier4_rows
    tier2 = tuple(
        row
        for row in tier2_rows
        if not unchallenged_premise_hit(premise, _tier2_text(row), row.assumptions_flagged)
    )
    tier3 = tuple(row for row in tier3_rows if not unchallenged_premise_hit(premise, _tier3_text(row), ()))
    tier4 = tuple(row for row in tier4_rows if not unchallenged_premise_hit(premise, _tier4_text(row), ()))
    return tier2, tier3, tier4


def _tier2_text(row: Tier2Record) -> str:
    return " ".join(part for part in (row.title, row.summary, row.historical_period, row.location) if part)


def _tier3_text(row: Tier3Record) -> str:
    return " ".join((row.title, row.summary_meta, " ".join(row.topic_tags)))


def _tier4_text(row: Tier4CacheRecord) -> str:
    return " ".join((row.title, row.summary_meta))


def _provenance(rows: list[dict[str, Any]], label: str, silent: bool) -> list[dict[str, Any]]:
    """Mark lower-tier rows as provenance when Tier 1, or the modern term, is silent.

    They are not Scriptural authority. A literal modern term such as the
    internet keeps its Tier 1 principles and still labels Tiers 2-4.
    """
    if not silent:
        return rows
    labeled: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["provenance"] = label
        item["scriptural_authority"] = False
        labeled.append(item)
    return labeled


def _tier1_hit(hit: Tier1Hit) -> dict[str, Any]:
    verse = hit.verse
    records = {(row.verse_id, row.word_order): row for row in verse.attributions}
    anchor_refuted = any(row.effective_veracity == "explicitly-refuted" for row in verse.attributions)
    if anchor_refuted:
        speaker_veracity = "explicitly-refuted"
    elif not verse.attributions:
        speaker_veracity = "unknown"
    elif hit.cited_as_god:
        speaker_veracity = "divine-speech"
    else:
        speaker_veracity = "unrated"
    speakers: list[dict[str, Any]] = []
    for mark in hit.speakers:
        record = records.get((mark.verse_id, mark.word_order))
        speakers.append(
            {
                "verse_id": mark.verse_id,
                "word_order": mark.word_order,
                "marker_class": mark.marker_class,
                "speaker": mark.speaker,
                "basis": mark.basis,
                "effective_veracity": record.effective_veracity if record is not None else "unrated",
                "refutation_verse_id": None if record is None else record.refutation_verse_id,
            }
        )
    return {
        "tier": 1,
        "pass_id": hit.pass_id,
        "match": hit.match,
        "score": hit.score,
        "translation": hit.translation,
        "speaker_status": hit.speaker_status,
        "speakers": speakers,
        "speaker_veracity": speaker_veracity,
        "veracity_warning": hit.veracity_warning,
        "doctrinal_citation": hit.doctrinal_citation,
        "cited_as_god": hit.cited_as_god,
        "refuted_speaker": anchor_refuted,
        "non_divine_speaker": bool(verse.attributions) and not hit.cited_as_god,
        "divine_endorsement": hit.cited_as_god,
        "unit_ids": list(hit.unit_ids),
        "verse_id": verse.verse_id,
        "book": verse.book,
        "chapter": verse.chapter,
        "verse": verse.verse,
        "text": verse.text,
    }


def _refuting_hit(verse_id: str) -> dict[str, Any]:
    verse = retrieve_verified_verse(verse_id, "KJV")
    refuted = any(row.effective_veracity == "explicitly-refuted" for row in verse.attributions)
    speaker_status = "unknown" if not verse.attributions else "attributed"
    cited = speaker_status == "attributed" and not refuted and verse.has_safe_divine_speech
    if refuted:
        speaker_veracity = "explicitly-refuted"
    elif not verse.attributions:
        speaker_veracity = "unknown"
    elif cited:
        speaker_veracity = "divine-speech"
    else:
        speaker_veracity = "unrated"
    return {
        "tier": 1,
        "role": "refutation",
        "pass_id": 1,
        "match": "refutation",
        "score": 1.0,
        "translation": verse.translation,
        "speaker_status": speaker_status,
        "speakers": [
            {
                "verse_id": row.verse_id,
                "word_order": row.word_order,
                "marker_class": row.marker_class,
                "speaker": row.speaker,
                "basis": row.basis,
                "effective_veracity": row.effective_veracity,
                "refutation_verse_id": row.refutation_verse_id,
            }
            for row in verse.attributions
        ],
        "speaker_veracity": speaker_veracity,
        "veracity_warning": verse.has_explicitly_refuted,
        "doctrinal_citation": not verse.has_explicitly_refuted,
        "cited_as_god": cited,
        "refuted_speaker": refuted,
        "non_divine_speaker": bool(verse.attributions) and not cited,
        "divine_endorsement": cited,
        "unit_ids": [],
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
