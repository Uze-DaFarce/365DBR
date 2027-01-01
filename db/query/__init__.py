"""
365DBR Phase 4–5: DB-backed query layer (Option A + curated annotations).

Static JSON remains the primary source for the live daily reader.
This package exposes optional DB capabilities for tooling, diagnostics,
and future optional features (Strong's lookup, day packs, dual-read,
speaker/theme annotations).

Public API:
  get_connection()
  load_day(conn, day) -> day payload (verseMap-compatible shape)
  load_verse(conn, verse_id) -> single verse detail
  search_strong(conn, strong, limit=...) -> hits
  search_word(conn, word, limit=...) -> written-word place list
  verify_verse(conn, verse_id) -> stored link check, no guessed numbers
  ask_tier1(conn, word, claim=None) -> Tier 1 speaks / contradicts / silent
  dual_read_day(conn, day, source=local|prod) -> comparison report
  annotations_covering_verse / find_by_speaker / find_by_theme / si_demo_query
  retrieve_verified_verse(verse_id) / retrieve_verified_passage(...) -> text plus veracity
  search_verses(query, mode=PHRASE|AND, translation=KJV) -> ranked verified hits
  search_pericopes(query, translation=KJV) -> pericope-bounded AND hits
  search_tier1(query) -> Tier 1 cascade, passes 1-4; Pass 4 runs only after a miss
  evaluate_si_response(tier1) -> Engler's 7 checks and Bleed; Pass 4 is bleed-gated.
    A Tier 2 row may corroborate only when Tier 1 has spoken and the row is labeled tier 2.
  search_tier2(conn, query) -> verified Observable Reality rows, each tagged tier = 2
    Optional category and verse_id filters. Omitted filters keep the phrase match.
  get_tier2_for_verses(conn, verse_ids) -> verified rows that corroborate those verses
    Every Tier 2 record includes assumptions_flagged (empty when none are stored).
  search_tier3(conn, query) -> triaged Verified Wisdom rows, each tagged tier = 3
    Optional source_org and verse_id filters. Metadata only. Not a Tier 1 answer.
  get_tier3_for_verses(conn, verse_ids) -> wisdom metadata that references those verses
  search_tier4_cache(query) -> verified frozen Tier 4 cache rows, each tagged tier = 4
    Optional source_type and caption_quality filters. Reads the local table only.
  parse_query(raw_query) -> ParsedQuery. Operators, query mode, and the raw string.
  query_vault(query) -> Tier 1 first. Silence stays tier1_silent and bleed_blocked.
    Matching Tier 2, Tier 3, and frozen Tier 4 rows return as labeled provenance.
    A Tier 1 refutation returns the refuting verses and empty lower tiers.
    The payload includes parsed_query, tier4, tier4_count, and seven_checks.
  run_seven_checks(claim, tier1_hits=, tier2_hits=, source_url=None, query_mode=None)
    -> Engler's 7 checks. Silence logs provenance. A refutation halts lower tiers.
  evaluate_proposition(claim, query_mode=None) -> subject, predicate, object, negation, rule
  apply_speaker_guardrail(hits) -> badge refuted speaker quotes; they are not divine endorsement
  resolve_lexical(query) -> archaic/modern expansions and scoped entity resolution.
    Quoted phrases are not rewritten. OT/NT scope and collision_guard are enforced.
  resolve_concepts(query) -> modern-concept routes and one secular-premise refutation.
    Literal modern terms stay silent and still return Tier 1 principle anchors.
  recall_literary_units(query) -> literary units whose title, summary, or Tier 1
    text contains every remaining story lexeme.
  lookup_lemma_verses(conn, strongs=, lemmas=) -> original_tokens rows.
    Greek strong_number is a stored tag and is not certified. No strong_norm column.
  list_cross_references(...) -> Tier 1 cross_references unless include_tier2_external
"""

from .annotations import (
    annotations_covering_verse,
    find_by_annotation,
    find_by_speaker,
    find_by_theme,
    si_demo_query,
)
from .concepts import (
    ConceptResolution,
    ConceptRoute,
    SecularPremiseRefutation,
    resolve_concepts,
)
from .connection import get_connection
from .cross_references import CrossReference, list_cross_references
from .day_load import dual_read_day, load_day, load_verse, search_strong
from .engine import query_vault
from .lexical import (
    EntityResolution,
    LemmaVerse,
    LexicalExpansion,
    LexicalResolution,
    lookup_lemma_verses,
    resolve_lexical,
)
from .logic_layers import (
    ENGLER_CHECKS,
    CheckReason,
    CheckResult,
    LogicVerdict,
    LogicViolation,
    LowerTierClaim,
    SanitizedPayload,
    evaluate_si_response,
)
from .parser import ParsedQuery, parse_query
from .propositions import PropositionAnalysis, apply_speaker_guardrail, evaluate_proposition
from .retrieval import VerifiedVerse, retrieve_verified_passage, retrieve_verified_verse
from .search import (
    ALLOWED_TRANSLATIONS,
    TIER1_CORPORA,
    Level1ABridge,
    PericopeRecall,
    PericopeSearchHit,
    SearchHit,
    SearchMode,
    SpeakerMark,
    Tier1Hit,
    Tier1SearchResult,
    cover_score,
    recall_literary_units,
    search_pericopes,
    search_tier1,
    search_verses,
)
from .seven_checks import run_seven_checks
from .tier1 import ask_tier1
from .tier2 import Tier2Record, get_tier2_for_verses, search_tier2
from .tier3 import Tier3Record, get_tier3_for_verses, search_tier3
from .tier4 import Tier4CacheRecord, search_tier4_cache
from .verify import verify_verse
from .word import search_word

__all__ = [
    "get_connection",
    "load_day",
    "load_verse",
    "search_strong",
    "search_word",
    "ask_tier1",
    "verify_verse",
    "dual_read_day",
    "annotations_covering_verse",
    "find_by_annotation",
    "find_by_speaker",
    "find_by_theme",
    "si_demo_query",
    "VerifiedVerse",
    "retrieve_verified_passage",
    "retrieve_verified_verse",
    "ALLOWED_TRANSLATIONS",
    "SearchHit",
    "SearchMode",
    "cover_score",
    "search_verses",
    "PericopeSearchHit",
    "search_pericopes",
    "TIER1_CORPORA",
    "Level1ABridge",
    "SpeakerMark",
    "Tier1Hit",
    "Tier1SearchResult",
    "search_tier1",
    "ParsedQuery",
    "parse_query",
    "PropositionAnalysis",
    "evaluate_proposition",
    "apply_speaker_guardrail",
    "query_vault",
    "EntityResolution",
    "LemmaVerse",
    "LexicalExpansion",
    "LexicalResolution",
    "lookup_lemma_verses",
    "resolve_lexical",
    "ConceptResolution",
    "ConceptRoute",
    "SecularPremiseRefutation",
    "resolve_concepts",
    "PericopeRecall",
    "recall_literary_units",
    "run_seven_checks",
    "ENGLER_CHECKS",
    "CheckReason",
    "CheckResult",
    "LowerTierClaim",
    "LogicViolation",
    "SanitizedPayload",
    "LogicVerdict",
    "evaluate_si_response",
    "Tier2Record",
    "search_tier2",
    "get_tier2_for_verses",
    "Tier3Record",
    "search_tier3",
    "get_tier3_for_verses",
    "Tier4CacheRecord",
    "search_tier4_cache",
    "CrossReference",
    "list_cross_references",
]
