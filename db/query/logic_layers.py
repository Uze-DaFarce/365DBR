"""Two logic layers over a Tier 1 cascade result.

Layer 1 is Patricia Engler's 7 checks, in the blueprint's order. Check 7
decides whether Tier 1 has spoken, contradicted the claim, or is silent.
Layer 2 is Bleed. A near neighbor is not the thing itself. Bleed is not
check 6, and it does not assign the speaker.

The result means the word is written. It does not mean God said it.

``evaluate_si_response`` reads a ``search_tier1`` result. It does not run the
weighted OR query. Pass 4 hits must still clear Bleed: two-thirds term
coverage inside the literary unit, a rank at or above the gate, and the same
pericope and ±3 verse window as Passes 1–3. A rejected near neighbor is
removed. Silence does not open a lower tier. A Tier 2 record labeled as
Tier 2 may sit beside a Tier 1 result that has spoken. It is corroboration.
It is not copied into the Tier 1 payload. Presented as Tier 1, or attached
while Tier 1 is silent, it is blocked.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal, LiteralString, cast

from .bleed import BleedRefusal, allows_labeled_corroboration
from .bleed import _refuse_pair as _refuse_shared_words
from .connection import get_connection
from .search import (
    PASS4_BLEED_DEN,
    PASS4_BLEED_NUM,
    PASS4_MIN_MATCHED,
    PASS4_MIN_RANK,
    TIER1_CORPORA,
    Level1ABridge,
    Pass4State,
    Tier1Hit,
    Tier1SearchResult,
    pass4_coverage,
    pass4_score,
)

ENGLER_CHECKS: tuple[str, ...] = (
    "Check the Source.",
    "Check for Hidden Assumptions (e.g., Uniformitarianism).",
    "Check the Evidence.",
    "Check the Logic.",
    "Check the Worldview.",
    "Check the Definitions (e.g., distinguishing Micro-adaptation from Macro-evolution).",
    "Check the Biblical Foundation.",
)

CheckStatus = Literal["pass", "fail", "warn"]
Foundation = Literal["speaks", "contradicts", "silent"]
VerdictName = Literal["approved", "blocked"]
PresentedAs = Literal["tier1", "tier2", "tier3", "tier4", "opinion"]

_MIN_CONTEXT = 3
_LEVEL_1A_SOURCE = "vault-level-1a"
_LEVEL_1A_REF_TYPE = "explicit_quote"
_DISPLAY_ONLY = frozenset({"LSB", "WEB"})
_TIER1 = frozenset(TIER1_CORPORA)
_ASSUMPTIONS = ("uniformitarian", "uniformitarianism", "millions of years", "billions of years")
_DEFINITION_PAIRS = (
    ("micro adaptation", "macro evolution"),
    ("microevolution", "macroevolution"),
)
_COLLAPSE = ("same as", "the same", "no different", "no difference", "equal to", "equals", "synonym")
_DISTINCTION = ("not the same", "distinct", "different", "difference between")
_EXTERNAL_RE = re.compile(
    r"tsk-1834|tier2_external_cross_references|lxx_root_equivalent|unverified_external",
    re.IGNORECASE,
)
_SPEAKER_RULE = "The result means the word is written. It does not mean God said it."

# A Hebrew numbering stub has no KJV, LSV, or YLT text. It is not a missing neighbor.
_WINDOW_SQL: LiteralString = """
SELECT
    anchor.id AS anchor_id,
    near.id AS verse_id
FROM verses AS anchor
JOIN verses AS near
  ON near.book_code = anchor.book_code
 AND near.verse_order BETWEEN anchor.verse_order - %s AND anchor.verse_order + %s
WHERE anchor.id = ANY(%s)
  AND EXISTS (
    SELECT 1
    FROM verse_translations AS vt
    JOIN translations AS tr ON tr.id = vt.translation_id
    WHERE vt.verse_id = near.id
      AND tr.code IN ('KJV', 'LSV', 'YLT')
      AND vt.text IS NOT NULL
      AND btrim(vt.text) <> ''
  )
ORDER BY anchor.id, near.verse_order, near.id
"""
_UNIT_SQL: LiteralString = """
SELECT
    anchor.verse_id AS anchor_id,
    member.unit_id,
    member.verse_id
FROM literary_unit_verses AS anchor
JOIN literary_unit_verses AS member ON member.unit_id = anchor.unit_id
WHERE anchor.verse_id = ANY(%s)
ORDER BY anchor.verse_id, member.unit_id, member.verse_id
"""
_WINDOW_COLUMNS = frozenset({"anchor_id", "verse_id"})
_UNIT_COLUMNS = frozenset({"anchor_id", "unit_id", "verse_id"})


@dataclass(frozen=True, slots=True)
class CheckReason:
    """One machine-readable reason for a check."""

    code: str
    detail: str
    verse_id: str | None = None


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One of Engler's 7 checks. Warn flags a risk that does not by itself block."""

    number: int
    name: str
    status: CheckStatus
    reasons: tuple[CheckReason, ...]


@dataclass(frozen=True, slots=True)
class LowerTierClaim:
    """A Tier 2, 3, or 4 claim someone tried to attach to a Tier 1 answer.

    ``presented_as`` is the label on the claim. Tier 2 with
    ``presented_as="tier2"`` is corroboration. Any other pairing is promotion.
    """

    tier: Literal[2, 3, 4]
    text: str
    presented_as: PresentedAs


@dataclass(frozen=True, slots=True)
class LogicViolation:
    """One blocking failure from the checks or from Bleed."""

    layer: Literal["checks", "bleed"]
    code: str
    detail: str
    verse_id: str | None = None


@dataclass(frozen=True, slots=True)
class SanitizedPayload:
    """What may be shown after both layers.

    Lower-tier claims are never copied into the Tier 1 answer. A Tier 2
    record labeled as Tier 2 may sit in ``corroboration`` beside a result
    that has spoken. Silence leaves ``corroboration`` empty. A Pass 4 near
    neighbor is not copied here. ``doctrinal_verse_ids`` is empty unless the
    verdict is approved and the caller asserted those verses. A blocked
    payload is not an answer.
    """

    tier1: Tier1SearchResult
    foundation: Foundation
    doctrinal_verse_ids: tuple[str, ...]
    stripped_verse_ids: tuple[str, ...]
    lower_tiers: Literal["closed"]
    pass4: Pass4State
    external_cross_references: Literal["excluded"]
    corroboration: tuple[LowerTierClaim, ...]


@dataclass(frozen=True, slots=True)
class LogicVerdict:
    """Both layers. ``verdict`` is approved only when no check fails and Bleed is quiet."""

    verdict: VerdictName
    foundation: Foundation
    violations: tuple[LogicViolation, ...]
    checks: tuple[CheckResult, ...]
    payload: SanitizedPayload


@dataclass(frozen=True, slots=True)
class _Context:
    found: bool
    window_ids: frozenset[str]
    unit_ids: frozenset[str]
    unit_verse_ids: frozenset[str]


@dataclass
class _Bag:
    failed: list[CheckReason]
    warned: list[CheckReason]

    def fail(self, code: str, detail: str, verse_id: str | None = None) -> None:
        self.failed.append(CheckReason(code, detail, verse_id))

    def warn(self, code: str, detail: str, verse_id: str | None = None) -> None:
        self.warned.append(CheckReason(code, detail, verse_id))


def evaluate_si_response(
    tier1: Tier1SearchResult,
    *,
    claim: str | None = None,
    doctrinal_assertion: bool = False,
    asserted_verse_ids: Sequence[str] | None = None,
    lower_tier_claims: Sequence[LowerTierClaim] | None = None,
) -> LogicVerdict:
    """Run Engler's 7 checks and Bleed on one Tier 1 cascade result.

    ``doctrinal_assertion`` cites the selected hits as doctrinal truth. A
    missing speaker (``unknown``) or refuted veracity (``doctrinal_citation``
    false, or an explicitly-refuted attribution) blocks that assertion.
    Without the flag, the layer reports the cascade: speaks, contradicts, or
    silent. Silence with any lower-tier claim is blocked. A Tier 2 record
    labeled as Tier 2 may be returned as corroboration only beside a Tier 1
    result that has spoken. Presented as Tier 1, it is blocked. A Pass 4 hit
    below the bleed coverage gate is a near neighbor and is removed.
    """
    _require_request(tier1, claim, doctrinal_assertion, asserted_verse_ids, lower_tier_claims)
    claims = _claims(lower_tier_claims)
    asserted = _asserted(tier1, doctrinal_assertion, asserted_verse_ids)
    rejected = _pass4_reject_ids(tier1)
    contexts = _load_context(tuple(hit.verse.verse_id for hit in tier1.hits))
    refuted = {hit.verse.verse_id for hit in tier1.hits if _is_refuted(hit)}
    checks = (
        _check_source(tier1, asserted),
        _check_assumptions(claim),
        _check_evidence(tier1, asserted, refuted),
        _check_logic(tier1, asserted, refuted),
        _check_worldview(tier1, claims),
        _check_definitions(claim),
        _check_foundation(tier1, asserted, refuted, doctrinal_assertion, rejected),
    )
    bleed = _bleed_violations(tier1, claim, claims, contexts, rejected)
    violations = _check_violations(checks) + bleed
    foundation = _foundation(tier1, asserted, refuted, rejected)
    blocked = any(item.status == "fail" for item in checks) or bool(bleed)
    doctrinal_ids = () if blocked else _doctrinal_ids(tier1, asserted, refuted)
    corroboration = () if blocked or foundation == "silent" else _labeled_tier2(claims)
    payload = _payload(tier1, contexts, foundation, doctrinal_ids, rejected, corroboration)
    return LogicVerdict(
        verdict="blocked" if blocked else "approved",
        foundation=foundation,
        violations=violations,
        checks=checks,
        payload=payload,
    )


def _require_request(
    tier1: object,
    claim: object,
    doctrinal_assertion: object,
    asserted_verse_ids: object,
    lower_tier_claims: object,
) -> None:
    if not isinstance(tier1, Tier1SearchResult):
        raise ValueError("tier1 must be a Tier1SearchResult from search_tier1")
    for hit in tier1.hits:
        if not isinstance(hit, Tier1Hit):
            raise ValueError("tier1 hits must be Tier1Hit rows")
        if hit.bridge is not None and not isinstance(hit.bridge, Level1ABridge):
            raise ValueError("tier1 bridge must be a Level1ABridge")
    if claim is not None and (not isinstance(claim, str) or "\x00" in claim):
        raise ValueError("claim must be text")
    if type(doctrinal_assertion) is not bool:
        raise ValueError("doctrinal_assertion must be true or false")
    if asserted_verse_ids is not None:
        if isinstance(asserted_verse_ids, str) or not isinstance(asserted_verse_ids, Sequence):
            raise ValueError("asserted_verse_ids must be a sequence of verse ids")
        for item in asserted_verse_ids:
            if not isinstance(item, str) or item.strip() == "" or "\x00" in item:
                raise ValueError("asserted_verse_ids must be verse ids")
    if lower_tier_claims is not None and (
        isinstance(lower_tier_claims, str) or not isinstance(lower_tier_claims, Sequence)
    ):
        raise ValueError("lower_tier_claims must be a sequence")


def _claims(value: Sequence[LowerTierClaim] | None) -> tuple[LowerTierClaim, ...]:
    if value is None:
        return ()
    rows: list[LowerTierClaim] = []
    for item in value:
        if not isinstance(item, LowerTierClaim):
            raise ValueError("lower_tier_claims must contain LowerTierClaim rows")
        if item.tier not in (2, 3, 4):
            raise ValueError("lower tier must be 2, 3, or 4")
        if item.presented_as not in ("tier1", "tier2", "tier3", "tier4", "opinion"):
            raise ValueError("presented_as is not a tier label")
        if not isinstance(item.text, str) or "\x00" in item.text or item.text.strip() == "":
            raise ValueError("lower-tier claim text is empty")
        rows.append(item)
    return tuple(rows)


def _asserted(
    tier1: Tier1SearchResult,
    doctrinal_assertion: bool,
    asserted_verse_ids: Sequence[str] | None,
) -> tuple[str, ...]:
    if not doctrinal_assertion:
        return ()
    if not asserted_verse_ids:
        return tuple(hit.verse.verse_id for hit in tier1.hits)
    return tuple(item.strip() for item in asserted_verse_ids)


def _check_source(tier1: Tier1SearchResult, asserted: tuple[str, ...]) -> CheckResult:
    bag = _Bag([], [])
    if tier1.corpora != TIER1_CORPORA:
        bag.fail("check1.corpora", f"corpora {tier1.corpora} are not the Tier 1 corpora {TIER1_CORPORA}.")
    hit_ids = {hit.verse.verse_id for hit in tier1.hits}
    for verse_id in asserted:
        if verse_id not in hit_ids:
            bag.fail("check1.citation_not_in_result", f"{verse_id} is not in the Tier 1 result.", verse_id)
    for hit in tier1.hits:
        outsider = sorted(_outsider_codes(hit))
        if outsider:
            bag.fail(
                "check1.source_not_tier1",
                f"{', '.join(outsider)} on {hit.verse.verse_id} is not a Tier 1 corpus.",
                hit.verse.verse_id,
            )
    return _finish(1, "check1.tier1", "The citation source is the Tier 1 corpora KJV, LSV, and YLT.", bag)


def _check_assumptions(claim: str | None) -> CheckResult:
    bag = _Bag([], [])
    folded = _fold(claim)
    found = [phrase for phrase in _ASSUMPTIONS if phrase in folded]
    if found:
        bag.fail(
            "check2.uniformitarian",
            "Hidden assumption attached to the citation: " + ", ".join(found) + ".",
        )
    return _finish(2, "check2.none", "No hidden assumption was attached to the citation.", bag)


def _check_evidence(
    tier1: Tier1SearchResult,
    asserted: tuple[str, ...],
    refuted: set[str],
) -> CheckResult:
    bag = _Bag([], [])
    asserted_ids = set(asserted)
    for hit in tier1.hits:
        if hit.verse.text.strip() == "":
            bag.fail("check3.metadata", f"{hit.verse.verse_id} has no verse text.", hit.verse.verse_id)
        if hit.speaker_status not in ("attributed", "unknown"):
            bag.fail("check3.metadata", f"{hit.verse.verse_id} has no speaker status.", hit.verse.verse_id)
        if hit.verse.verse_id not in asserted_ids:
            continue
        if hit.verse.verse_id in refuted or not hit.doctrinal_citation:
            bag.fail("check3.refuted_not_evidence", _refuted_sentence(hit), hit.verse.verse_id)
        if _is_unknown(hit):
            bag.fail(
                "check3.unknown_speaker_not_evidence",
                f"{hit.verse.verse_id} has no speaker row. {_SPEAKER_RULE}",
                hit.verse.verse_id,
            )
    unknown = [hit.verse.verse_id for hit in tier1.hits if _is_unknown(hit)]
    detail = "Tier 1 hits carry text, speaker status, and veracity flags."
    if unknown:
        detail += " Unknown speakers: " + ", ".join(unknown) + ". Unknown means the row is missing."
    return _finish(3, "check3.present", detail, bag)


def _check_logic(
    tier1: Tier1SearchResult,
    asserted: tuple[str, ...],
    refuted: set[str],
) -> CheckResult:
    bag = _Bag([], [])
    if tier1.pass4 not in ("not-run", "weighted-or", "rejected", "none"):
        bag.fail("check4.pass4", f"pass4 {tier1.pass4} is not a Tier 1 pass-4 state.")
    if tier1.pass4 == "weighted-or" and (tier1.status != "speaks" or not tier1.hits):
        bag.fail("check4.pass4", "Pass 4 was labeled weighted-or without a hit.")
    if tier1.pass4 in ("rejected", "none") and (tier1.status != "silent" or tier1.hits):
        bag.fail("check4.inconsistent", f"pass4 {tier1.pass4} still carries hits.")
    if tier1.pass4 == "not-run" and any(hit.pass_id == 4 for hit in tier1.hits):
        bag.fail("check4.pass4", "Pass 4 returned a hit while an earlier pass matched.")
    if tier1.status not in ("speaks", "silent"):
        bag.fail("check4.inconsistent", f"status {tier1.status} is not speaks or silent.")
    elif tier1.status == "silent" and tier1.hits:
        bag.fail("check4.inconsistent", "status silent still carries hits.")
    elif tier1.status == "speaks" and not tier1.hits:
        bag.fail("check4.inconsistent", "status speaks has no hits.")
    asserted_ids = set(asserted)
    for hit in tier1.hits:
        if hit.pass_id not in (1, 2, 3, 4):
            bag.fail(
                "check4.pass_out_of_range",
                f"{hit.verse.verse_id} pass_id {hit.pass_id} is outside passes 1-4.",
                hit.verse.verse_id,
            )
        if hit.pass_id == 4 and (
            tier1.pass4 != "weighted-or" or hit.match != "weighted-or" or hit.bridge is not None
        ):
            bag.fail(
                "check4.pass4",
                f"{hit.verse.verse_id} is not a bleed-gated weighted OR hit.",
                hit.verse.verse_id,
            )
        elif hit.pass_id != 4 and tier1.pass4 == "weighted-or":
            bag.fail(
                "check4.pass4",
                f"{hit.verse.verse_id} was labeled Pass 4 and came from an earlier pass.",
                hit.verse.verse_id,
            )
        bridge_bad = hit.pass_id == 3 and (
            hit.bridge is None
            or hit.bridge.record_source != _LEVEL_1A_SOURCE
            or hit.bridge.ref_type != _LEVEL_1A_REF_TYPE
        )
        if bridge_bad or (hit.pass_id != 3 and hit.bridge is not None):
            bag.fail(
                "check4.bridge",
                f"{hit.verse.verse_id} is not a Vault Level 1A explicit quote.",
                hit.verse.verse_id,
            )
        if hit.verse.verse_id in asserted_ids and (hit.verse.verse_id in refuted or not hit.doctrinal_citation):
            bag.fail("check4.refuted_as_support", _refuted_sentence(hit), hit.verse.verse_id)
    return _finish(4, "check4.tier1_passes", "The citation uses the Tier 1 cascade. Pass 4 is bleed-gated.", bag)


def _check_worldview(tier1: Tier1SearchResult, claims: tuple[LowerTierClaim, ...]) -> CheckResult:
    bag = _Bag([], [])
    if _promoting(claims) or tier1.lower_tiers != "closed":
        bag.fail(
            "check5.lower_tier_worldview",
            "A lower tier does not supply the worldview of a Tier 1 answer.",
        )
    return _finish(5, "check5.scripture", "The answer stands on the Tier 1 result.", bag)


def _check_definitions(claim: str | None) -> CheckResult:
    bag = _Bag([], [])
    folded = _fold(claim)
    if folded and _collapsed_definition(folded):
        bag.fail(
            "check6.definition_collapsed",
            "Micro-adaptation and macro-evolution were treated as the same definition.",
        )
    return _finish(
        6,
        "check6.distinct",
        "No definition was collapsed. Micro-adaptation and macro-evolution stay distinct.",
        bag,
    )


def _check_foundation(
    tier1: Tier1SearchResult,
    asserted: tuple[str, ...],
    refuted: set[str],
    doctrinal_assertion: bool,
    rejected: frozenset[str],
) -> CheckResult:
    bag = _Bag([], [])
    visible = [hit for hit in tier1.hits if hit.verse.verse_id not in rejected]
    hit_ids = {hit.verse.verse_id for hit in visible}
    silent = tier1.status != "speaks" or not visible
    if silent:
        if doctrinal_assertion or asserted:
            bag.fail(
                "check7.silent_doctrinal",
                "Tier 1 is silent. A doctrinal assertion has no biblical foundation.",
            )
        return _finish(7, "check7.silent", "This search is silent.", bag)
    for verse_id in asserted:
        if verse_id not in hit_ids:
            bag.fail("check7.citation_not_in_result", f"{verse_id} was asserted and is not a Tier 1 hit.", verse_id)
    asserted_ids = set(asserted)
    for hit in visible:
        verse_id = hit.verse.verse_id
        if verse_id in asserted_ids and (verse_id in refuted or not hit.doctrinal_citation):
            bag.fail("check7.refuted_doctrinal", _refuted_sentence(hit), verse_id)
        elif verse_id in refuted:
            bag.warn("check7.refuted_in_record", _refuted_sentence(hit), verse_id)
        if verse_id in asserted_ids and _is_unknown(hit):
            bag.fail("check7.unknown_speaker_doctrinal", _unknown_sentence(hit), verse_id)
        elif _is_unknown(hit):
            bag.warn("check7.unknown_speaker", _unknown_sentence(hit), verse_id)
    if visible and all(hit.verse.verse_id in refuted for hit in visible):
        sample = next(hit for hit in visible if hit.verse.verse_id in refuted)
        return _finish(7, "check7.contradicts", _refuted_sentence(sample), bag, also_ok=True)
    return _finish(7, "check7.speaks", "Tier 1 has spoken.", bag, also_ok=True)


def _bleed_violations(
    tier1: Tier1SearchResult,
    claim: str | None,
    claims: tuple[LowerTierClaim, ...],
    contexts: dict[str, _Context],
    rejected: frozenset[str],
) -> tuple[LogicViolation, ...]:
    found: list[LogicViolation] = []
    seen: set[tuple[str, str, str | None, str]] = set()

    def add(item: LogicViolation) -> None:
        key = (item.layer, item.code, item.verse_id, item.detail)
        if key in seen:
            return
        seen.add(key)
        found.append(item)

    neighbor = _near_neighbor((claim, *(item.text for item in claims)))
    if neighbor is not None:
        add(neighbor)
    visible = any(hit.verse.verse_id not in rejected for hit in tier1.hits)
    silent = tier1.status != "speaks" or not visible
    promoting = _promoting(claims)
    opened = tier1.lower_tiers != "closed"
    if silent and (claims or opened):
        labels = _tier_labels(claims) or tier1.lower_tiers
        add(
            LogicViolation(
                "bleed",
                "bleed.silence_promotion",
                f"Tier 1 is silent. Lower-tier content cannot be a Scriptural answer ({labels}).",
                None,
            )
        )
    elif promoting or opened:
        labels = _tier_labels(promoting) or tier1.lower_tiers
        add(
            LogicViolation(
                "bleed",
                "bleed.tier_promotion",
                f"Lower-tier content cannot enter a Tier 1 payload ({labels}).",
                None,
            )
        )
    if tier1.external_cross_references != "excluded":
        add(
            LogicViolation(
                "bleed",
                "bleed.corpus_external",
                f"{tier1.external_cross_references} cannot enter a Tier 1 payload.",
                None,
            )
        )
    for code in tier1.corpora:
        _add_corpus(add, code, "corpora", None)
    for item in claims:
        token = _external_token(item.text)
        if token is not None:
            add(LogicViolation("bleed", "bleed.corpus_external", f"{token} cannot enter a Tier 1 payload.", None))
        for code in _DISPLAY_ONLY:
            if re.search(rf"\b{code}\b", item.text):
                add(
                    LogicViolation(
                        "bleed",
                        "bleed.corpus_display_only",
                        f"{code} is display_only and cannot enter a Tier 1 payload.",
                        None,
                    )
                )
    for hit in tier1.hits:
        for code in sorted(_outsider_codes(hit)):
            _add_corpus(add, code, hit.verse.verse_id, hit.verse.verse_id)
        if hit.verse.verse_id in rejected:
            add(
                LogicViolation(
                    "bleed",
                    "bleed.pass4_near_neighbor",
                    f"{hit.verse.verse_id} is a near neighbor. Term coverage is below the bleed gate.",
                    hit.verse.verse_id,
                )
            )
        if _bridge_external(hit):
            bridge = hit.bridge
            label = bridge.record_source if bridge is not None else "missing"
            kind = bridge.ref_type if bridge is not None else "missing"
            add(
                LogicViolation(
                    "bleed",
                    "bleed.corpus_external",
                    f"{hit.verse.verse_id} bridge {label} {kind} is not Vault Level 1A.",
                    hit.verse.verse_id,
                )
            )
        context = contexts.get(hit.verse.verse_id)
        if context is None:
            add(
                LogicViolation(
                    "bleed",
                    "bleed.bare_prooftext",
                    f"{hit.verse.verse_id} has no pericope window.",
                    hit.verse.verse_id,
                )
            )
            continue
        for item in _context_violations(hit, context):
            add(item)
    return tuple(found)


def _context_violations(hit: Tier1Hit, context: _Context) -> tuple[LogicViolation, ...]:
    verse_id = hit.verse.verse_id
    passage_ids = {item.verse_id for item in hit.passage}
    if not context.found or verse_id not in passage_ids:
        return (
            LogicViolation(
                "bleed",
                "bleed.bare_prooftext",
                f"{verse_id} has no pericope window.",
                verse_id,
            ),
        )
    found: list[LogicViolation] = []
    if any(item.book != hit.verse.book for item in hit.passage):
        found.append(
            LogicViolation(
                "bleed",
                "bleed.bare_prooftext",
                f"{verse_id} passage leaves {hit.verse.book}.",
                verse_id,
            )
        )
    required = context.window_ids | context.unit_verse_ids
    missing = required - passage_ids
    if missing or verse_id not in context.window_ids:
        shown = ", ".join(_sorted_ids(missing)[:8])
        found.append(
            LogicViolation(
                "bleed",
                "bleed.bare_prooftext",
                f"{verse_id} is missing {len(missing)} literary-unit or ±3 verses: {shown}.",
                verse_id,
            )
        )
    if frozenset(hit.unit_ids) != context.unit_ids or not context.unit_ids:
        found.append(
            LogicViolation(
                "bleed",
                "bleed.missing_literary_unit",
                f"{verse_id} literary units {hit.unit_ids} do not match the vault.",
                verse_id,
            )
        )
    speaker_problem = _speaker_problem(hit)
    if speaker_problem is not None:
        found.append(LogicViolation("bleed", "bleed.speaker_metadata", f"{verse_id} {speaker_problem}.", verse_id))
    veracity_problem = _veracity_problem(hit)
    if veracity_problem is not None:
        found.append(LogicViolation("bleed", "bleed.veracity_metadata", f"{verse_id} {veracity_problem}.", verse_id))
    return tuple(found)


def _payload(
    tier1: Tier1SearchResult,
    contexts: dict[str, _Context],
    foundation: Foundation,
    doctrinal_ids: tuple[str, ...],
    rejected: frozenset[str],
    corroboration: tuple[LowerTierClaim, ...],
) -> SanitizedPayload:
    earlier = any(hit.pass_id in (1, 2, 3) for hit in tier1.hits)
    kept: list[Tier1Hit] = []
    stripped: list[str] = []
    for hit in tier1.hits:
        context = contexts.get(hit.verse.verse_id)
        drop = bool(_outsider_codes(hit)) or _bridge_external(hit) or context is None
        if hit.verse.verse_id in rejected or (earlier and hit.pass_id == 4):
            drop = True
        if context is not None and _context_violations(hit, context):
            drop = True
        if drop:
            stripped.append(hit.verse.verse_id)
            continue
        kept.append(hit)
    kept_hits = tuple(kept)
    return SanitizedPayload(
        tier1=_clean_tier1(tier1, kept_hits),
        foundation=foundation,
        doctrinal_verse_ids=doctrinal_ids,
        stripped_verse_ids=tuple(stripped),
        lower_tiers="closed",
        pass4=_pass4_label(tier1, tuple(kept)),
        external_cross_references="excluded",
        corroboration=corroboration,
    )


def _clean_tier1(tier1: Tier1SearchResult, kept: tuple[Tier1Hit, ...]) -> Tier1SearchResult:
    status = "silent" if not kept else "speaks"
    label = _pass4_label(tier1, kept)
    unchanged = (
        kept == tier1.hits
        and tier1.status == status
        and tier1.corpora == TIER1_CORPORA
        and tier1.lower_tiers == "closed"
        and tier1.pass4 == label
        and tier1.external_cross_references == "excluded"
    )
    if unchanged:
        return tier1
    return replace(
        tier1,
        status=status,
        corpora=TIER1_CORPORA,
        hits=kept,
        lower_tiers="closed",
        pass4=label,
        external_cross_references="excluded",
    )


def _pass4_label(tier1: Tier1SearchResult, kept: tuple[Tier1Hit, ...]) -> Pass4State:
    if not kept:
        if tier1.pass4 == "weighted-or":
            return "rejected"
        if tier1.pass4 in ("rejected", "none", "not-run"):
            return tier1.pass4
        return "none"
    if all(hit.pass_id == 4 for hit in kept):
        return "weighted-or"
    return "not-run"


def _pass4_reject_ids(tier1: Tier1SearchResult) -> frozenset[str]:
    found = {hit.verse.verse_id for hit in tier1.hits if hit.pass_id == 4 and _pass4_near_neighbor(tier1.query, hit)}
    return frozenset(found)


def _pass4_near_neighbor(query: str, hit: Tier1Hit) -> bool:
    """True when a Pass 4 row is shared vocabulary rather than the claim.

    The query gate already discarded a single term and anything under half
    the meaningful lexemes. Bleed requires two thirds, a rank at or above
    ``PASS4_MIN_RANK``, and a score that matches that measurement.
    """
    if hit.match != "weighted-or" or hit.bridge is not None or not hit.unit_ids:
        return True
    if hit.translation not in _TIER1 or hit.verse.translation not in _TIER1:
        return True
    covered = pass4_coverage(query, hit.unit_ids, hit.translation)
    if covered is None:
        return True
    matched, total, rank = covered
    if matched < PASS4_MIN_MATCHED or total < PASS4_MIN_MATCHED or rank < PASS4_MIN_RANK:
        return True
    if matched * PASS4_BLEED_DEN < total * PASS4_BLEED_NUM:
        return True
    return hit.score != pass4_score(rank, matched, total)


def _load_context(verse_ids: tuple[str, ...]) -> dict[str, _Context]:
    unique = list(dict.fromkeys(verse_ids))
    if not unique:
        return {}
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_WINDOW_SQL, (_MIN_CONTEXT, _MIN_CONTEXT, unique))
            windows = _grouped_ids(_rows(cur.fetchall(), _WINDOW_COLUMNS, "window"), unique, "window")
            cur.execute(_UNIT_SQL, (unique,))
            unit_ids, unit_verses = _grouped_units(_rows(cur.fetchall(), _UNIT_COLUMNS, "unit"), unique)
    finally:
        conn.close()
    contexts: dict[str, _Context] = {}
    for verse_id in unique:
        window_ids = windows.get(verse_id, frozenset())
        contexts[verse_id] = _Context(
            found=verse_id in window_ids,
            window_ids=window_ids,
            unit_ids=unit_ids.get(verse_id, frozenset()),
            unit_verse_ids=unit_verses.get(verse_id, frozenset()),
        )
    return contexts


def _rows(fetched: object, columns: frozenset[str], kind: str) -> list[dict[str, str]]:
    if not isinstance(fetched, list):
        raise ValueError(f"Expected {kind} rows")
    rows: list[dict[str, str]] = []
    for index, item in enumerate(fetched, start=1):
        where = f"{kind} row {index}"
        mapping = _mapping(item, where)
        if set(mapping) != columns:
            raise ValueError(f"Unexpected keys at {where}")
        rows.append({key: _label(mapping[key], f"{where} {key}") for key in columns})
    return rows


def _grouped_ids(
    rows: list[dict[str, str]],
    anchors: list[str],
    kind: str,
) -> dict[str, frozenset[str]]:
    allowed = set(anchors)
    grouped: dict[str, set[str]] = {verse_id: set() for verse_id in anchors}
    for row in rows:
        anchor_id = row["anchor_id"]
        if anchor_id not in allowed:
            raise ValueError(f"Unexpected {kind} anchor {anchor_id}")
        grouped[anchor_id].add(row["verse_id"])
    return {verse_id: frozenset(ids) for verse_id, ids in grouped.items()}


def _grouped_units(
    rows: list[dict[str, str]],
    anchors: list[str],
) -> tuple[dict[str, frozenset[str]], dict[str, frozenset[str]]]:
    allowed = set(anchors)
    units: dict[str, set[str]] = {verse_id: set() for verse_id in anchors}
    verses: dict[str, set[str]] = {verse_id: set() for verse_id in anchors}
    for row in rows:
        anchor_id = row["anchor_id"]
        if anchor_id not in allowed:
            raise ValueError(f"Unexpected unit anchor {anchor_id}")
        units[anchor_id].add(row["unit_id"])
        verses[anchor_id].add(row["verse_id"])
    return (
        {verse_id: frozenset(ids) for verse_id, ids in units.items()},
        {verse_id: frozenset(ids) for verse_id, ids in verses.items()},
    )


def _finish(
    number: int,
    ok_code: str,
    ok_detail: str,
    bag: _Bag,
    *,
    also_ok: bool = False,
) -> CheckResult:
    if bag.failed:
        status: CheckStatus = "fail"
        reasons = tuple(bag.failed)
    elif bag.warned:
        status = "warn"
        reasons = tuple(bag.warned)
        if also_ok:
            reasons = (CheckReason(ok_code, ok_detail),) + reasons
    else:
        status = "pass"
        reasons = (CheckReason(ok_code, ok_detail),)
    return CheckResult(number, ENGLER_CHECKS[number - 1], status, reasons)


def _check_violations(checks: tuple[CheckResult, ...]) -> tuple[LogicViolation, ...]:
    found: list[LogicViolation] = []
    for check in checks:
        if check.status != "fail":
            continue
        for reason in check.reasons:
            found.append(LogicViolation("checks", reason.code, reason.detail, reason.verse_id))
    return tuple(found)


def _foundation(
    tier1: Tier1SearchResult,
    asserted: tuple[str, ...],
    refuted: set[str],
    rejected: frozenset[str],
) -> Foundation:
    visible = [hit for hit in tier1.hits if hit.verse.verse_id not in rejected]
    if tier1.status != "speaks" or not visible:
        return "silent"
    if asserted and any(verse_id in refuted for verse_id in asserted):
        return "contradicts"
    if not asserted and all(hit.verse.verse_id in refuted for hit in visible):
        return "contradicts"
    return "speaks"


def _doctrinal_ids(
    tier1: Tier1SearchResult,
    asserted: tuple[str, ...],
    refuted: set[str],
) -> tuple[str, ...]:
    asserted_ids = set(asserted)
    ids: list[str] = []
    for hit in tier1.hits:
        verse_id = hit.verse.verse_id
        if verse_id not in asserted_ids or verse_id in refuted or _is_unknown(hit):
            continue
        if hit.speaker_status != "attributed" or not hit.doctrinal_citation:
            continue
        ids.append(verse_id)
    return tuple(ids)


def _is_refuted(hit: Tier1Hit) -> bool:
    if hit.veracity_warning or not hit.doctrinal_citation:
        return True
    if any(item.has_explicitly_refuted for item in hit.passage):
        return True
    return any(row.effective_veracity == "explicitly-refuted" for item in hit.passage for row in item.attributions)


def _is_unknown(hit: Tier1Hit) -> bool:
    return hit.speaker_status == "unknown" or not hit.speakers


def _unknown_sentence(hit: Tier1Hit) -> str:
    return f"{hit.verse.verse_id} speaker_status=unknown. {_SPEAKER_RULE}"


def _refuted_sentence(hit: Tier1Hit) -> str:
    rows = [row for item in hit.passage for row in item.attributions if row.effective_veracity == "explicitly-refuted"]
    if not rows:
        return f"{hit.verse.verse_id} doctrinal_citation is false and cannot be cited as doctrinal truth."
    parts = [
        f"{row.verse_id} w{row.word_order} {row.speaker or 'unknown'} refuted by {row.refutation_verse_id}"
        for row in rows
    ]
    return f"{hit.verse.verse_id} cannot be cited as doctrinal truth. " + "; ".join(parts) + "."


def _speaker_problem(hit: Tier1Hit) -> str | None:
    if hit.speaker_status == "unknown":
        if hit.speakers:
            return "unknown speaker has rows"
        if hit.cited_as_god:
            return "unknown speaker was cited as God"
        if hit.verse.attributions:
            return "unknown speaker disagrees with stored attributions"
        return None
    if hit.speaker_status != "attributed":
        return "speaker_status is missing"
    if not hit.speakers:
        return "attributed speaker has no row"
    got = {(mark.verse_id, mark.word_order, mark.marker_class, mark.speaker, mark.basis) for mark in hit.speakers}
    expected = {
        (row.verse_id, row.word_order, row.marker_class, row.speaker, row.basis) for row in hit.verse.attributions
    }
    if got != expected:
        return "speaker rows do not match veracity attributions"
    if any(mark.verse_id != hit.verse.verse_id for mark in hit.speakers):
        return "speaker row left the verse"
    return None


def _veracity_problem(hit: Tier1Hit) -> str | None:
    rows = [row for item in hit.passage for row in item.attributions]
    attr_refuted = any(row.effective_veracity == "explicitly-refuted" for row in rows)
    flag_refuted = any(item.has_explicitly_refuted for item in hit.passage)
    if attr_refuted != flag_refuted:
        return "has_explicitly_refuted disagrees with attributions"
    if hit.veracity_warning != attr_refuted:
        return "veracity_warning disagrees with attributions"
    if hit.doctrinal_citation is not (not attr_refuted):
        return "doctrinal_citation disagrees with refuted veracity"
    expected_god = hit.speaker_status == "attributed" and not attr_refuted and hit.verse.has_safe_divine_speech
    if hit.cited_as_god is not expected_god:
        return "cited_as_god disagrees with speaker and veracity"
    return None


def _outsider_codes(hit: Tier1Hit) -> set[str]:
    codes = {hit.translation, hit.verse.translation}
    codes.update(item.translation for item in hit.passage)
    return {code for code in codes if code not in _TIER1}


def _bridge_external(hit: Tier1Hit) -> bool:
    bridge = hit.bridge
    if bridge is None:
        return False
    if bridge.record_source != _LEVEL_1A_SOURCE or bridge.ref_type != _LEVEL_1A_REF_TYPE:
        return True
    return any(
        _external_token(value) is not None
        for value in (bridge.record_source, bridge.ref_type, bridge.citation_formula)
    )


def _add_corpus(
    add: Callable[[LogicViolation], None],
    code: str,
    where: str,
    verse_id: str | None,
) -> None:
    if code in _TIER1:
        return
    if code in _DISPLAY_ONLY:
        add(
            LogicViolation(
                "bleed",
                "bleed.corpus_display_only",
                f"{code} at {where} is display_only and cannot enter a Tier 1 payload.",
                verse_id,
            )
        )
        return
    add(
        LogicViolation(
            "bleed",
            "bleed.corpus_not_tier1",
            f"{code} at {where} is not a Tier 1 corpus.",
            verse_id,
        )
    )


def _is_labeled_tier2(item: LowerTierClaim) -> bool:
    return allows_labeled_corroboration(tier=item.tier, presented_as=item.presented_as, tier1_silent=False)


def _labeled_tier2(claims: tuple[LowerTierClaim, ...]) -> tuple[LowerTierClaim, ...]:
    return tuple(item for item in claims if _is_labeled_tier2(item))


def _promoting(claims: tuple[LowerTierClaim, ...]) -> tuple[LowerTierClaim, ...]:
    return tuple(item for item in claims if not _is_labeled_tier2(item))


def _tier_labels(claims: tuple[LowerTierClaim, ...]) -> str:
    return ", ".join(f"tier {item.tier} as {item.presented_as}" for item in claims)


def _near_neighbor(texts: tuple[str | None, ...]) -> LogicViolation | None:
    try:
        _refuse_shared_words(*texts)
    except BleedRefusal as exc:
        return LogicViolation("bleed", "bleed.near_neighbor", str(exc), None)
    return None


def _external_token(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    found = _EXTERNAL_RE.search(value)
    if found is None:
        return None
    return found.group(0)


def _collapsed_definition(folded: str) -> bool:
    if not any(phrase in folded for phrase in _COLLAPSE):
        return False
    if any(phrase in folded for phrase in _DISTINCTION):
        return False
    return any(all(side in folded for side in pair) for pair in _DEFINITION_PAIRS)


def _fold(text: str | None) -> str:
    return " ".join((text or "").casefold().replace("-", " ").split())


def _sorted_ids(verse_ids: set[str] | frozenset[str]) -> list[str]:
    def key(verse_id: str) -> tuple[str, int, int, str]:
        parts = verse_id.split(".")
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            return parts[0], int(parts[1]), int(parts[2]), verse_id
        return verse_id, 0, 0, verse_id

    return sorted(verse_ids, key=key)


def _mapping(item: object, where: str) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ValueError(f"Expected a row at {where}")
    return cast(dict[str, object], item)


def _label(value: object, where: str) -> str:
    if not isinstance(value, str) or value.strip() == "" or "\x00" in value:
        raise ValueError(f"Expected text at {where}")
    return value
