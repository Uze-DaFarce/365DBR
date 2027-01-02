"""Patricia Engler's 7 checks for one vault query. Read-only.

The report says whether Tier 1 has spoken, surfaces Tier 2 assumptions and
primary sources, and classifies the epistemic basis of the claim. An optional
external URL is noted. It is not required. Tier 1 silence
stays ``tier1_silent_blocked``. Labeled Tier 2 rows are subordinate
provenance (``tier1_silent_proceed_with_provenance``). A mislabeled row is
still a promotion. A direct contradiction returns ``refuted_by_tier1`` and
halts lower tiers (``refuted_by_tier1_halted``). This module does not
search the vault and it does not replace Bleed or ``evaluate_si_response``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .bleed import allows_labeled_corroboration
from .normalize import QUANTITY_WORDS, quantity_qualifiers
from .propositions import evaluate_proposition
from .tier4 import _http_host

_CHECK_NAMES: tuple[str, ...] = (
    "Scriptural Alignment",
    "Definitions and Term Clarity",
    "Assumptions and Presuppositions",
    "Observational Evidence",
    "Source Classification",
    "Logical and Bleed Integrity",
    "Verdict and Guardrail Summary",
)
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "for",
        "from",
        "he",
        "her",
        "here",
        "his",
        "how",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "nor",
        "not",
        "of",
        "on",
        "or",
        "our",
        "over",
        "she",
        "so",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "why",
        "with",
        "you",
        "your",
    }
)
_LOADED = (
    "billions of years",
    "deep time",
    "evolutionary",
    "macro evolution",
    "macroevolution",
    "millions of years",
    "uniformitarian",
    "uniformitarianism",
)
_COLLAPSE = ("same as", "the same", "no different", "no difference", "equal to", "equals", "synonym")
_DISTINCTION = ("not the same", "distinct", "different", "difference between")
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_EVOLUTION = re.compile(r"\bevolution\b")
_MICRO = re.compile(r"\bmicro\b")
_SPEAKER_ONLY_REASON = (
    "The only Tier 1 hits are refuted speaker quotes. "
    "The result means the word is written. It does not mean God said it."
)
_QUERY_MODES = frozenset({"question", "assertion", "lookup"})
_QUESTION_FRAMES = frozenset(
    {
        "?",
        "are",
        "can",
        "could",
        "did",
        "do",
        "does",
        "how",
        "is",
        "should",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "would",
    }
)


@dataclass(frozen=True, slots=True)
class ClaimContradiction:
    """One false subject-predicate claim and the Tier 1 verses that refute it."""

    reason: str
    refuting_verse_ids: tuple[str, ...]


def claim_contradiction(claim: str, *, query_mode: str | None = None) -> ClaimContradiction | None:
    """Return a Tier 1 refutation when an assertion matches a proposition rule.

    Questions are not treated as the asker's own false claim. A negated
    agreement such as "God cannot lie" is not a refutation. The verse ids
    and the reason come from ``tier1_propositions.tsv``.
    """
    if not isinstance(claim, str):
        return None
    analysis = evaluate_proposition(claim, query_mode=query_mode)
    if not analysis.halts:
        return None
    return ClaimContradiction(analysis.reason, analysis.verse_ids)


def _refuted_quotes_only(rows: list[dict[str, Any]]) -> bool:
    if not rows:
        return False
    return all(row.get("refuted_speaker_quote") is True for row in rows)


def _quote_refutations(rows: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for row in rows:
        values = row.get("refutation_verse_ids")
        if isinstance(values, str) or not isinstance(values, list):
            continue
        for verse_id in values:
            if isinstance(verse_id, str) and verse_id not in found:
                found.append(verse_id)
    return found


def run_seven_checks(
    claim: str,
    *,
    tier1_hits: list[dict[str, Any]],
    tier2_hits: list[dict[str, Any]],
    source_url: str | None = None,
    query_mode: str | None = None,
    question_frame: str | None = None,
    secular_premise_refutation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one claim against the hits already attached to it.

    ``tier1_hits`` and ``tier2_hits`` are the JSON rows from a vault query.
    ``source_url`` is optional. Check 5 classifies the claim's epistemic basis.
    A valid http(s) URL is noted as a cited external source. It is not required,
    and it is not compared to a whitelist. A non-http(s) URL raises ValueError.
    ``query_mode`` is ``question``, ``assertion``, ``lookup``, or omitted.
    ``secular_premise_refutation`` names a flagged assumption and the Tier 1
    correction. Check 3 and Check 7 surface it. The return value is
    JSON-serializable. Silence yields ``tier1_silent_blocked``. A direct
    contradiction of Tier 1 yields ``refuted_by_tier1``. Tier 1 plus Tier 2
    ``assumptions_flagged`` yields ``requires_assumption_review``. Tier 1
    with no flagged assumptions yields ``supported_by_tier1``.
    """
    text = _claim(claim)
    mode = _query_mode(query_mode)
    frame = _question_frame(question_frame)
    premise = _premise(secular_premise_refutation)
    tier1 = _rows(tier1_hits, "tier1_hits")
    tier2 = _rows(tier2_hits, "tier2_hits")
    speaks = _speaks(tier1)
    contradiction = claim_contradiction(text, query_mode=mode)
    if contradiction is None and _refuted_quotes_only(tier1):
        contradiction = ClaimContradiction(_SPEAKER_ONLY_REASON, tuple(_quote_refutations(tier1)))
    assumptions = _assumptions(tier2)
    qualifiers = list(quantity_qualifiers(text))
    loaded, collapsed, stopword_only = _terms(text)
    if qualifiers:
        stopword_only = False
    promoted = _promoted(speaks, tier1, tier2)
    cited = _cited_external_source(source_url)
    basis, cues = _claim_basis(text)
    verified_count, sources = _evidence(tier2)
    refuting = list(contradiction.refuting_verse_ids) if contradiction is not None else []
    flags1 = [_flag("contradicts_tier1", contradiction.reason)] if contradiction is not None else []
    if contradiction is None and not speaks:
        flags1 = [_flag("tier1_silent", "Tier 1 is silent.")]
    flags2 = [_flag("loaded_term", term) for term in loaded]
    flags2.extend(_flag("quantity_qualifier", item) for item in qualifiers)
    if collapsed:
        flags2.append(_flag("definition_collapsed", "Micro-adaptation and macro-evolution were treated as the same term."))
    if stopword_only:
        flags2.append(_flag("stopword_only", "The claim has no content word."))
    flags3 = [_flag("assumptions_flagged", token) for token in assumptions]
    if premise is not None:
        flags3.append(_flag("secular_premise_refutation", str(premise["flagged_assumption"])))
    flags6: list[dict[str, str]] = []
    if contradiction is not None:
        flags6.append(_flag("contradicts_tier1", contradiction.reason))
    if promoted and not speaks:
        flags6.append(_flag("silence_promotion", "Tier 1 is silent. A lower-tier claim was promoted."))
    elif promoted:
        flags6.append(_flag("tier_promotion", "A lower-tier row was presented as something other than Tier 2."))
    if contradiction is not None:
        check1_detail = contradiction.reason
        check1_data: dict[str, Any] = {"tier1": "contradicts", "hit_count": len(tier1), "refuting_verses": refuting}
        check1_status = "fail"
    else:
        check1_detail = "Tier 1 has spoken." if speaks else "Tier 1 is silent."
        check1_data = {"tier1": "speaks" if speaks else "silent", "hit_count": len(tier1)}
        check1_status = "pass" if speaks else "fail"
    check1 = _check(1, check1_status, check1_detail, flags1, check1_data)
    check2 = _check(
        2,
        _term_status(stopword_only, loaded, collapsed),
        _term_detail(stopword_only, loaded, collapsed),
        flags2,
        {
            "loaded_terms": loaded,
            "definition_collapsed": collapsed,
            "stopword_only": stopword_only,
            "quantity_qualifiers": qualifiers,
        },
    )
    check3_data: dict[str, Any] = {"assumptions_flagged": assumptions}
    if premise is not None:
        check3_data["secular_premise_refutation"] = premise
    check3 = _check(
        3,
        "warn" if assumptions or premise is not None else "pass",
        _assumption_detail(assumptions, premise),
        flags3,
        check3_data,
    )
    check4 = _check(
        4,
        "pass",
        f"{verified_count} verified Tier 2 records.",
        [],
        {"count": verified_count, "primary_sources": sources},
    )
    check5 = _check(
        5,
        "pass",
        _basis_detail(basis, cited),
        [],
        {
            "basis": basis,
            "cues": cues,
            "cited_external_source": cited,
            "supplied": cited is not None,
            "tier1_evidence": _tier1_evidence(speaks, contradiction is not None),
        },
    )
    if contradiction is not None:
        enforcement: str | None = "refuted_by_tier1_halted"
    elif not speaks:
        enforcement = "tier1_silent_proceed_with_provenance"
    else:
        enforcement = None
    check6_data: dict[str, Any] = {
        "lower_tier_promoted": promoted,
        "tier1_silent": not speaks and contradiction is None,
        "enforcement": enforcement,
    }
    if contradiction is not None:
        check6_data["refuting_verses"] = refuting
    check6 = _check(
        6,
        "fail" if promoted or contradiction is not None else "pass",
        _bleed_detail(speaks, promoted, contradiction),
        flags6,
        check6_data,
    )
    verdict = _verdict(speaks, promoted, assumptions, contradiction is not None)
    summary = _unique([flag for check in (check1, check2, check3, check4, check5, check6) for flag in _flag_list(check)])
    check7_data: dict[str, Any] = {
        "verdict": verdict,
        "query_mode": mode,
        "question_frame": frame,
        "quantity_qualifiers": qualifiers,
    }
    if contradiction is not None:
        check7_data["refuting_verses"] = refuting
    if premise is not None:
        check7_data["secular_premise_refutation"] = premise
    check7 = _check(
        7,
        verdict,
        _verdict_detail(
            verdict,
            promoted,
            assumptions,
            None if contradiction is None else contradiction.reason,
            mode,
            frame,
        ),
        summary,
        check7_data,
    )
    return {
        "claim": text,
        "status": verdict,
        "flags": summary,
        "refuting_verses": refuting,
        "quantity_qualifiers": qualifiers,
        "checks": [check1, check2, check3, check4, check5, check6, check7],
    }


def _assumption_detail(assumptions: list[str], premise: dict[str, Any] | None) -> str:
    parts: list[str] = []
    if assumptions:
        parts.append("Tier 2 assumptions are surfaced for review.")
    elif premise is None:
        parts.append("No Tier 2 assumption token was attached.")
    if premise is not None:
        parts.append(
            f"Secular premise {premise['flagged_assumption']} is refuted from Tier 1. {premise['tier1_correction']}"
        )
    return " ".join(parts)


def _premise(value: object) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("secular_premise_refutation must be an object")
    _premise_text(value.get("premise_id"), "premise_id")
    _premise_text(value.get("flagged_assumption"), "flagged_assumption")
    _premise_text(value.get("tier1_correction"), "tier1_correction")
    anchors = value.get("anchor_verses")
    if isinstance(anchors, str) or not isinstance(anchors, list) or len(anchors) < 1:
        raise ValueError("secular_premise_refutation anchor_verses must be a list")
    for item in anchors:
        _premise_text(item, "anchor_verses")
    copied: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise ValueError("secular_premise_refutation keys must be text")
        copied[key] = item
    return copied


def _premise_text(value: object, where: str) -> str:
    if not isinstance(value, str) or value.strip() == "" or "\x00" in value:
        raise ValueError(f"secular_premise_refutation {where} must be text")
    return value


def _claim(value: object) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError("claim must be text")
    text = value.strip()
    if text == "":
        raise ValueError("claim must be text")
    return text


def _rows(value: object, name: str) -> list[dict[str, Any]]:
    if isinstance(value, str) or not isinstance(value, list):
        raise ValueError(f"{name} must be a list of objects")
    rows: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"{name} must be a list of objects")
        rows.append(item)
    return rows


def _speaks(rows: list[dict[str, Any]]) -> bool:
    if not rows:
        return False
    return all(not _tier1_contaminated(row) for row in rows)


def _tier1_contaminated(row: dict[str, Any]) -> bool:
    if row.get("tier") != 1:
        return True
    if "assumptions_flagged" in row or row.get("kind") == "verified_wisdom":
        return True
    return False


def _assumptions(rows: list[dict[str, Any]]) -> list[str]:
    found: set[str] = set()
    for row in rows:
        if row.get("tier") != 2:
            continue
        flags = row.get("assumptions_flagged", [])
        if flags is None:
            continue
        if isinstance(flags, str) or not isinstance(flags, list):
            raise ValueError("assumptions_flagged must be a list of strings")
        for flag in flags:
            if not isinstance(flag, str) or flag.strip() == "" or flag != flag.strip() or "\x00" in flag:
                raise ValueError("assumptions_flagged must be a list of strings")
            found.add(flag)
    return sorted(found)


def _terms(text: str) -> tuple[list[str], bool, bool]:
    folded = " ".join(text.casefold().replace("-", " ").split())
    loaded = [phrase for phrase in _LOADED if phrase in folded]
    if _EVOLUTION.search(folded) is not None and _MICRO.search(folded) is None:
        loaded.append("evolution")
    collapsed = _collapsed(folded)
    tokens = _TOKEN.findall(folded)
    stopword_only = not tokens or all(token in _STOPWORDS and token not in QUANTITY_WORDS for token in tokens)
    return sorted(set(loaded)), collapsed, stopword_only


def _collapsed(folded: str) -> bool:
    if not any(phrase in folded for phrase in _COLLAPSE):
        return False
    if any(phrase in folded for phrase in _DISTINCTION):
        return False
    return "micro" in folded and ("macro evolution" in folded or "macroevolution" in folded)


def _promoted(speaks: bool, tier1: list[dict[str, Any]], tier2: list[dict[str, Any]]) -> bool:
    if any(_tier1_contaminated(row) for row in tier1):
        return True
    for row in tier2:
        tier = row.get("tier")
        if type(tier) is not int:
            return True
        if not speaks:
            if tier != 2:
                return True
            continue
        if not allows_labeled_corroboration(tier=tier, presented_as="tier2", tier1_silent=False):
            return True
    return False


def _evidence(rows: list[dict[str, Any]]) -> tuple[int, list[str]]:
    count = 0
    sources: set[str] = set()
    for row in rows:
        if row.get("tier") != 2:
            continue
        status = row.get("verification_status", "verified")
        if not isinstance(status, str):
            raise ValueError("verification_status must be text")
        if status != "verified":
            continue
        source = row.get("primary_source")
        if source is not None and not isinstance(source, str):
            raise ValueError("primary_source must be text")
        count += 1
        if isinstance(source, str) and source != "":
            sources.add(source)
    return count, sorted(sources)


_BASIS_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "scriptural_claim",
        ("the bible says", "bible says", "god said", "god says", "god saith", "scripture says"),
    ),
    ("scientific_claim", ("studies show", "scientists say", "research proves")),
    ("education_or_textbook", ("taught in school", "textbooks say", "textbook says")),
    ("consensus_or_hearsay", ("everyone says", "people say", "most people believe")),
)
_BASIS_DETAIL = {
    "scriptural_claim": "The claimant bases the claim on Scripture.",
    "scientific_claim": "The claimant bases the claim on a scientific assertion.",
    "education_or_textbook": "The claimant bases the claim on schooling or a textbook.",
    "consensus_or_hearsay": "The claimant bases the claim on consensus or hearsay.",
    "unstated_basis": "The claimant did not state what the claim is based on.",
}


def _claim_basis(claim: str) -> tuple[str, list[str]]:
    folded = " ".join(claim.casefold().split())
    for basis, cues in _BASIS_CUES:
        matched = [cue for cue in cues if cue in folded]
        if matched:
            return basis, matched
    return "unstated_basis", []


def _cited_external_source(source_url: str | None) -> str | None:
    if source_url is None:
        return None
    if not isinstance(source_url, str):
        raise ValueError("source_url must be an http(s) URL")
    text, _host = _http_host(source_url)
    return text


def _tier1_evidence(speaks: bool, contradicted: bool) -> str:
    if contradicted:
        return "contradicts"
    if speaks:
        return "speaks"
    return "silent"


def _basis_detail(basis: str, cited: str | None) -> str:
    detail = _BASIS_DETAIL.get(basis, _BASIS_DETAIL["unstated_basis"])
    if cited is None:
        return detail
    return f"{detail} An external source was cited."


def _verdict(speaks: bool, promoted: bool, assumptions: list[str], contradicted: bool) -> str:
    if contradicted:
        return "refuted_by_tier1"
    if not speaks:
        return "tier1_silent_blocked"
    if promoted or assumptions:
        return "requires_assumption_review"
    return "supported_by_tier1"


def _term_status(stopword_only: bool, loaded: list[str], collapsed: bool) -> str:
    if stopword_only:
        return "fail"
    if loaded or collapsed:
        return "warn"
    return "pass"


def _term_detail(stopword_only: bool, loaded: list[str], collapsed: bool) -> str:
    if stopword_only:
        return "The claim has no content word."
    parts: list[str] = []
    if loaded:
        parts.append("Loaded terms: " + ", ".join(loaded) + ".")
    if collapsed:
        parts.append("Micro-adaptation and macro-evolution were treated as the same term.")
    if parts:
        return " ".join(parts)
    return "No ambiguous or loaded term was flagged."


def _bleed_detail(speaks: bool, promoted: bool, contradiction: ClaimContradiction | None) -> str:
    if contradiction is not None:
        return "The claim contradicts Tier 1. Lower tiers are halted."
    if not speaks and promoted:
        return "Tier 1 is silent. A lower-tier claim was promoted."
    if not speaks:
        return (
            "Tier 1 is silent. Silence is logged. "
            "Lower tiers are subordinate provenance and are not Scriptural authority."
        )
    if promoted:
        return "A lower-tier row was presented as something other than Tier 2."
    return "Tier 2 rows stay labeled corroboration beside Tier 1."


def _verdict_detail(
    verdict: str,
    promoted: bool,
    assumptions: list[str],
    contradiction_reason: str | None,
    query_mode: str | None,
    question_frame: str | None,
) -> str:
    if verdict == "refuted_by_tier1":
        reason = contradiction_reason or "The claim contradicts Tier 1."
        detail = f"{reason} Lower tiers are halted."
    elif verdict == "tier1_silent_blocked":
        detail = "Tier 1 is silent. Lower tiers cannot promote an answer."
    elif promoted and not assumptions:
        detail = "Tier 1 has spoken. A lower-tier row was not left as labeled corroboration."
    elif verdict == "requires_assumption_review":
        detail = "Tier 1 has spoken. Tier 2 assumptions remain under review."
    else:
        detail = "Tier 1 has spoken. No Tier 2 assumption token was attached."
    return _with_mode(detail, query_mode, question_frame)


def _with_mode(detail: str, query_mode: str | None, question_frame: str | None) -> str:
    if query_mode == "question" and question_frame is not None:
        return f"{detail} Query mode: question ({question_frame})."
    if query_mode is not None:
        return f"{detail} Query mode: {query_mode}."
    return detail


def _query_mode(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in _QUERY_MODES:
        raise ValueError("query_mode must be question, assertion, or lookup")
    return value


def _question_frame(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in _QUESTION_FRAMES:
        raise ValueError("question_frame is not recognized")
    return value


def _check(
    number: int,
    status: str,
    detail: str,
    flags: list[dict[str, str]],
    data: dict[str, Any],
) -> dict[str, Any]:
    return {
        "number": number,
        "name": _CHECK_NAMES[number - 1],
        "status": status,
        "detail": detail,
        "flags": _unique(flags),
        "data": data,
    }


def _flag(code: str, detail: str) -> dict[str, str]:
    return {"code": code, "detail": detail}


def _flag_list(check: dict[str, Any]) -> list[dict[str, str]]:
    flags = check.get("flags")
    if not isinstance(flags, list):
        return []
    found: list[dict[str, str]] = []
    for item in flags:
        if not isinstance(item, dict):
            continue
        code = item.get("code")
        detail = item.get("detail")
        if isinstance(code, str) and isinstance(detail, str):
            found.append({"code": code, "detail": detail})
    return found


def _unique(flags: list[dict[str, str]]) -> list[dict[str, str]]:
    ordered: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in sorted(flags, key=lambda flag: (flag["code"], flag["detail"])):
        key = (item["code"], item["detail"])
        if key in seen:
            continue
        seen.add(key)
        ordered.append({"code": item["code"], "detail": item["detail"]})
    return ordered
