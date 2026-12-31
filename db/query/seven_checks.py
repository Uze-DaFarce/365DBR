"""Patricia Engler's 7 checks for one vault query. Read-only.

The report says whether Tier 1 has spoken, surfaces Tier 2 assumptions and
primary sources, classifies an optional external URL, and blocks a
lower-tier promotion when Tier 1 is silent. It does not search the vault
and it does not replace Bleed or ``evaluate_si_response``.
"""

from __future__ import annotations

import re
from typing import Any

from .bleed import allows_labeled_corroboration
from .tier4 import BEYOND_VAULT_MESSAGE, classify_external_source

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
        "no",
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
_TOKEN = re.compile(r"[a-z0-9]+")
_EVOLUTION = re.compile(r"\bevolution\b")
_MICRO = re.compile(r"\bmicro\b")


def run_seven_checks(
    claim: str,
    *,
    tier1_hits: list[dict[str, Any]],
    tier2_hits: list[dict[str, Any]],
    source_url: str | None = None,
) -> dict[str, Any]:
    """Evaluate one claim against the hits already attached to it.

    ``tier1_hits`` and ``tier2_hits`` are the JSON rows from a vault query.
    ``source_url`` is optional. When it is set, Check 5 classifies it.
    The return value is JSON-serializable. Silence yields
    ``tier1_silent_blocked``. Tier 1 plus Tier 2 ``assumptions_flagged``
    yields ``requires_assumption_review``. Tier 1 with no flagged
    assumptions yields ``supported_by_tier1``.
    """
    text = _claim(claim)
    tier1 = _rows(tier1_hits, "tier1_hits")
    tier2 = _rows(tier2_hits, "tier2_hits")
    speaks = _speaks(tier1)
    assumptions = _assumptions(tier2)
    loaded, collapsed, stopword_only = _terms(text)
    promoted = _promoted(speaks, tier1, tier2)
    classification = _classification(source_url)
    verified_count, sources = _evidence(tier2)
    flags1 = [_flag("tier1_silent", "Tier 1 is silent.")] if not speaks else []
    flags2 = [_flag("loaded_term", term) for term in loaded]
    if collapsed:
        flags2.append(_flag("definition_collapsed", "Micro-adaptation and macro-evolution were treated as the same term."))
    if stopword_only:
        flags2.append(_flag("stopword_only", "The claim has no content word."))
    flags3 = [_flag("assumptions_flagged", token) for token in assumptions]
    flags5: list[dict[str, str]] = []
    if classification is not None and classification["label"] == "beyond_vault_scope":
        flags5.append(_flag("beyond_vault_scope", BEYOND_VAULT_MESSAGE))
    flags6: list[dict[str, str]] = []
    if promoted and not speaks:
        flags6.append(_flag("silence_promotion", "Tier 1 is silent. A lower-tier claim was promoted."))
    elif promoted:
        flags6.append(_flag("tier_promotion", "A lower-tier row was presented as something other than Tier 2."))
    check1 = _check(
        1,
        "pass" if speaks else "fail",
        "Tier 1 has spoken." if speaks else "Tier 1 is silent.",
        flags1,
        {"tier1": "speaks" if speaks else "silent", "hit_count": len(tier1)},
    )
    check2 = _check(
        2,
        _term_status(stopword_only, loaded, collapsed),
        _term_detail(stopword_only, loaded, collapsed),
        flags2,
        {"loaded_terms": loaded, "definition_collapsed": collapsed, "stopword_only": stopword_only},
    )
    check3 = _check(
        3,
        "warn" if assumptions else "pass",
        "Tier 2 assumptions are surfaced for review." if assumptions else "No Tier 2 assumption token was attached.",
        flags3,
        {"assumptions_flagged": assumptions},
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
        _source_status(classification),
        _source_detail(classification),
        flags5,
        {"supplied": source_url is not None, "classification": classification},
    )
    check6 = _check(
        6,
        "fail" if promoted else "pass",
        _bleed_detail(speaks, promoted),
        flags6,
        {
            "lower_tier_promoted": promoted,
            "tier1_silent": not speaks,
            "enforcement": "tier1_silent_blocked" if not speaks else None,
        },
    )
    verdict = _verdict(speaks, promoted, assumptions)
    summary = _unique([flag for check in (check1, check2, check3, check4, check5, check6) for flag in _flag_list(check)])
    check7 = _check(7, verdict, _verdict_detail(verdict, promoted, assumptions), summary, {"verdict": verdict})
    return {
        "claim": text,
        "status": verdict,
        "flags": summary,
        "checks": [check1, check2, check3, check4, check5, check6, check7],
    }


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
    stopword_only = not tokens or all(token in _STOPWORDS for token in tokens)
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
        if not allows_labeled_corroboration(tier=tier, presented_as="tier2", tier1_silent=not speaks):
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


def _classification(source_url: str | None) -> dict[str, Any] | None:
    if source_url is None:
        return None
    if not isinstance(source_url, str):
        raise ValueError("source_url must be an http(s) URL")
    copied: dict[str, Any] = {}
    for key, value in classify_external_source(source_url).as_dict().items():
        copied[key] = value
    return copied


def _verdict(speaks: bool, promoted: bool, assumptions: list[str]) -> str:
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


def _source_status(classification: dict[str, Any] | None) -> str:
    if classification is None or classification.get("tier") == 4:
        return "pass"
    return "fail"


def _source_detail(classification: dict[str, Any] | None) -> str:
    if classification is None:
        return "No external source URL was supplied."
    if classification.get("tier") == 4:
        return "The URL is a Tier 4 vetted source."
    message = classification.get("message")
    if isinstance(message, str) and message != "":
        return message
    return BEYOND_VAULT_MESSAGE


def _bleed_detail(speaks: bool, promoted: bool) -> str:
    if not speaks and promoted:
        return "Tier 1 is silent. A lower-tier claim was promoted."
    if not speaks:
        return "Tier 1 is silent. No lower-tier claim was promoted."
    if promoted:
        return "A lower-tier row was presented as something other than Tier 2."
    return "Tier 2 rows stay labeled corroboration beside Tier 1."


def _verdict_detail(verdict: str, promoted: bool, assumptions: list[str]) -> str:
    if verdict == "tier1_silent_blocked":
        return "Tier 1 is silent. Lower tiers cannot promote an answer."
    if promoted and not assumptions:
        return "Tier 1 has spoken. A lower-tier row was not left as labeled corroboration."
    if verdict == "requires_assumption_review":
        return "Tier 1 has spoken. Tier 2 assumptions remain under review."
    return "Tier 1 has spoken. No Tier 2 assumption token was attached."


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
