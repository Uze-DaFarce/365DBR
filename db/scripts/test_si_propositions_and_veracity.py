#!/usr/bin/env python3
"""Proposition engine and speaker veracity. Date seed 20270101.

Assertions that contradict Tier 1 halt and return no Tier 2, 3, or 4 rows.
Questions are answered from Tier 1 and are not treated as false claims.
"God cannot lie" is a negated agreement. "God did not create the earth" is a
negated denial. "Ye shall not surely die" flags the serpent in Genesis 3:4
and is not supported_by_tier1.

Usage, from the monorepo root:
  python3 db/scripts/test_si_propositions_and_veracity.py
"""

from __future__ import annotations

import importlib.util
import json
import random
import re
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

_SEED = 20270101
_CREATION = ("GEN.1.1", "EXO.20.11", "JHN.1.3", "COL.1.16")
_NO_GOD = ("GEN.1.1", "PSA.14.1", "ROM.1.20")
_CHARACTER = ("NUM.23.19", "TIT.1.2", "HEB.6.18", "HEB.4.15")
_DEATH = ("GEN.2.17", "GEN.3.4", "ROM.6.23")
_CANNOT_LIE = ("TIT.1.2", "NUM.23.19")
_SIN_ANSWER = ("ROM.3.23", "HEB.4.15")
_ORIGINS = ("GEN.1.1", "GEN.1.24", "EXO.20.11", "JHN.1.3", "COL.1.16")
_DEEP = ("GEN.1.1", "GEN.1.31", "EXO.20.11", "MRK.10.6")
_TREE = ("GEN.2.17", "GEN.3.3", "GEN.3.4", "GEN.3.6", "ROM.5.12")
_SIN_FULL = ("ROM.3.23", "ECC.7.20", "1JN.1.8", "HEB.4.15", "2CO.5.21", "1PE.2.22", "1JN.3.5")
_ONE_GOD = ("DEU.6.4", "ISA.43.10", "ISA.44.6", "ISA.45.5", "1CO.8.4", "1CO.8.5", "1CO.8.6")
_UNRELATED = ("PRO.14.1", "ECC.1.12", "GEN.41.1", "2KI.25.27")
_OT = frozenset(
    """
    GEN EXO LEV NUM DEU JOS JDG RUT 1SA 2SA 1KI 2KI 1CH 2CH EZR NEH EST JOB PSA
    PRO ECC SNG ISA JER LAM EZK DAN HOS JOL AMO OBA JON MIC NAM HAB ZEP HAG ZEC MAL
    """.split()
)
_NT = frozenset(
    """
    MAT MRK LUK JHN ACT ROM 1CO 2CO GAL EPH PHP COL 1TH 2TH 1TI 2TI TIT PHM HEB
    JAS 1PE 2PE 1JN 2JN 3JN JUD REV
    """.split()
)


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import PropositionAnalysis, apply_speaker_guardrail, evaluate_proposition
    from query.engine import query_vault
    from query.propositions import evaluate_proposition as direct_evaluate

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI propositions and veracity ===")
    print(f"  seed {_SEED}")
    _ = random.Random(_SEED)
    check("evaluate_proposition is exported", evaluate_proposition is direct_evaluate)
    sample = direct_evaluate("God cannot lie", query_mode="assertion")
    check("PropositionAnalysis is exported", isinstance(sample, PropositionAnalysis))
    _rules(check, direct_evaluate)
    created = query_vault("Satan created the earth")
    lies = query_vault("God lies")
    evolution = query_vault("Evolution created life")
    no_god = query_vault("There is no God")
    serpent = query_vault("Ye shall not surely die")
    satan_q = query_vault("Did Satan create the earth?")
    sin_q = query_vault("Is there anyone who has never sinned?")
    cannot = query_vault("God cannot lie")
    denied = query_vault("God did not create the earth")
    helens = query_vault("Mount St. Helens")
    bronze = query_vault("when was the bronze age")
    saul = query_vault("King Saul")
    paul = query_vault("Paul")
    origins = query_vault("Evolution is how life began")
    began = query_vault("Life began by evolution")
    chance = query_vault("Life came from chance")
    bang = query_vault("Life came from the big bang")
    deep = query_vault("The universe is billions of years old")
    deep_q = query_vault("Is the universe billions of years old?")
    eve_q = query_vault("will Eve live if she eats from the tree of the knowledge of good and evil?")
    eve_op = query_vault('will +Eve live if she eats from the tree of the "knowledge of good and evil"?')
    eve_did = query_vault("Did eating the fruit from the tree of knowledge kill Eve")
    eve_deny = query_vault("you won't die if you eat from the tree of the knowledge of good and evil")
    sin_plain = query_vault("Is there anyone who has never sinned")
    _halt(check, "Satan created the earth", created, _CREATION)
    _halt(check, "God lies", lies, _CHARACTER)
    _halt(check, "Evolution created life", evolution, ("GEN.1.1", "JHN.1.3"))
    _halt(check, "There is no God", no_god, _NO_GOD)
    _serpent(check, serpent)
    _question(check, "Did Satan create the earth?", satan_q, ("GEN.1.1", "EXO.20.11"), "did")
    _question(check, "Is there anyone who has never sinned?", sin_q, _SIN_ANSWER, "is")
    _cannot(check, cannot)
    _denied(check, denied)
    _regress(check, helens, bronze, saul, paul)
    _guard_helper(check, apply_speaker_guardrail, serpent)
    _d1(check, origins, began, chance, bang, deep, deep_q, eve_q, eve_op, eve_did, eve_deny, sin_plain)
    _moral(check, query_vault)
    _polytheism(check, query_vault, direct_evaluate)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, cannot, denied)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("proposition server thread stopped", not thread.is_alive())

    for label, payload in (
        ("God cannot lie", cannot),
        ("God did not create the earth", denied),
        ("Is there anyone who has never sinned?", sin_q),
        ("Ye shall not surely die", serpent),
    ):
        print(f"SAMPLE {label}")
        print(_sample(payload))

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _rules(check: Any, evaluate_proposition: Any) -> None:
    created = evaluate_proposition("Satan created the earth", query_mode="assertion")
    question = evaluate_proposition("Did Satan create the earth?", query_mode="question")
    cannot = evaluate_proposition("God cannot lie", query_mode="assertion")
    denied = evaluate_proposition("God did not create the earth", query_mode="assertion")
    sin_q = evaluate_proposition("Is there anyone who has never sinned?", query_mode="question")
    check(
        "Satan created the earth is an assertion refutation",
        created.halts is True
        and created.verdict == "contradicts_tier1"
        and created.negated is False
        and created.subject == "satan"
        and created.predicate == "created"
        and created.object_text == "earth"
        and created.rule_id == "false_creation_attribution",
        created.as_dict(),
    )
    check(
        "Did Satan create the earth stays a question",
        question.halts is False
        and question.verdict == "tier1_speaks"
        and question.negated is False
        and question.subject == "satan"
        and "GEN.1.1" in question.verse_ids
        and "EXO.20.11" in question.verse_ids,
        question.as_dict(),
    )
    check(
        "God cannot lie keeps the negation and does not refute",
        cannot.halts is False
        and cannot.negated is True
        and cannot.verdict == "tier1_speaks"
        and cannot.subject == "god"
        and cannot.predicate == "lie"
        and "TIT.1.2" in cannot.verse_ids
        and "NUM.23.19" in cannot.verse_ids,
        cannot.as_dict(),
    )
    check(
        "God did not create the earth keeps the negation and refutes",
        denied.halts is True
        and denied.negated is True
        and denied.verdict == "contradicts_tier1"
        and denied.subject == "god"
        and denied.predicate == "create"
        and denied.object_text == "earth"
        and "PSA.14.1" in denied.verse_ids,
        denied.as_dict(),
    )
    check(
        "a sinlessness question is not accused",
        sin_q.halts is False
        and sin_q.verdict == "tier1_speaks"
        and sin_q.negated is True
        and "ROM.3.23" in sin_q.verse_ids
        and "HEB.4.15" in sin_q.verse_ids
        and all(verse_id in sin_q.verse_ids for verse_id in _SIN_FULL),
        sin_q.as_dict(),
    )


def _halt(check: Any, label: str, payload: dict[str, Any], verses: tuple[str, ...]) -> None:
    report = payload.get("seven_checks")
    refs = _verse_ids(payload.get("refuting_verses"))
    analysis = _analysis(payload)
    check(
        f"{label} hard-halts",
        payload.get("status") == "contradicts_tier1"
        and payload.get("bleed_blocked") is True
        and payload.get("tier2") == []
        and payload.get("tier3") == []
        and payload.get("tier4") == []
        and isinstance(report, dict)
        and report.get("status") == "refuted_by_tier1"
        and report.get("status") != "supported_by_tier1"
        and all(verse_id in refs for verse_id in verses)
        and analysis.get("verdict") == "contradicts_tier1"
        and isinstance(payload.get("reason"), str)
        and "contradicts Tier 1" in str(payload.get("reason")),
        f"status={payload.get('status')} refs={refs} analysis={analysis}",
    )


def _serpent(check: Any, payload: dict[str, Any]) -> None:
    report = payload.get("seven_checks")
    refs = _verse_ids(payload.get("refuting_verses"))
    analysis = _analysis(payload)
    quote = _hit_by_id(payload, "GEN.3.4")
    badge = "" if quote is None else str(quote.get("warning_badge") or "")
    check(
        "Ye shall not surely die flags the serpent and is not supported_by_tier1",
        payload.get("status") == "contradicts_tier1"
        and payload.get("tier2") == []
        and payload.get("tier3") == []
        and payload.get("tier4") == []
        and isinstance(report, dict)
        and report.get("status") == "refuted_by_tier1"
        and report.get("status") != "supported_by_tier1"
        and all(verse_id in refs for verse_id in _DEATH)
        and analysis.get("negated") is True
        and analysis.get("predicate") == "die"
        and quote is not None
        and quote.get("refuted_speaker_quote") is True
        and quote.get("veracity") is False
        and quote.get("divine_endorsement") is False
        and quote.get("cited_as_god") is False
        and "serpent" in badge.casefold()
        and "the word is written" in badge.casefold(),
        f"refs={refs} badge={badge} analysis={analysis}",
    )


def _question(
    check: Any,
    label: str,
    payload: dict[str, Any],
    verses: tuple[str, ...],
    frame: str,
) -> None:
    report = payload.get("seven_checks")
    ids = _ids(_hits(payload))
    parsed = payload.get("parsed_query")
    mode = parsed.get("query_mode") if isinstance(parsed, dict) else None
    question_frame = parsed.get("question_frame") if isinstance(parsed, dict) else None
    analysis = _analysis(payload)
    check(
        f"{label} answers from Tier 1",
        payload.get("status") == "tier1_speaks"
        and payload.get("status") != "contradicts_tier1"
        and mode == "question"
        and question_frame == frame
        and all(verse_id in ids for verse_id in verses)
        and analysis.get("verdict") == "tier1_speaks"
        and isinstance(report, dict)
        and report.get("status") != "refuted_by_tier1",
        f"status={payload.get('status')} hits={ids} report={report.get('status') if isinstance(report, dict) else None}",
    )
    check(
        f"{label} is not accused of a false claim",
        isinstance(report, dict) and report.get("status") != "refuted_by_tier1" and analysis.get("verdict") != "contradicts_tier1",
        str(report.get("status") if isinstance(report, dict) else None),
    )


def _cannot(check: Any, payload: dict[str, Any]) -> None:
    report = payload.get("seven_checks")
    ids = _ids(_hits(payload))
    analysis = _analysis(payload)
    check(
        "God cannot lie speaks and is not refuted",
        payload.get("status") == "tier1_speaks"
        and payload.get("bleed_blocked") is False
        and analysis.get("negated") is True
        and analysis.get("verdict") == "tier1_speaks"
        and analysis.get("subject") == "god"
        and analysis.get("predicate") == "lie"
        and all(verse_id in ids for verse_id in _CANNOT_LIE)
        and isinstance(report, dict)
        and report.get("status") != "refuted_by_tier1",
        f"status={payload.get('status')} hits={ids} checks={report.get('status') if isinstance(report, dict) else None}",
    )


def _denied(check: Any, payload: dict[str, Any]) -> None:
    analysis = _analysis(payload)
    refs = _verse_ids(payload.get("refuting_verses"))
    check(
        "God did not create the earth is a negated refutation",
        payload.get("status") == "contradicts_tier1"
        and payload.get("tier2") == []
        and payload.get("tier3") == []
        and payload.get("tier4") == []
        and analysis.get("negated") is True
        and analysis.get("verdict") == "contradicts_tier1"
        and analysis.get("subject") == "god"
        and all(verse_id in refs for verse_id in _NO_GOD),
        f"refs={refs} analysis={analysis}",
    )


def _regress(
    check: Any,
    helens: dict[str, Any],
    bronze: dict[str, Any],
    saul: dict[str, Any],
    paul: dict[str, Any],
) -> None:
    tier2 = helens.get("tier2")
    tier3 = helens.get("tier3")
    check(
        "Mount St. Helens stays tier1_silent with labeled provenance",
        helens.get("status") == "tier1_silent"
        and helens.get("bleed_blocked") is True
        and isinstance(tier2, list)
        and len(tier2) > 0
        and isinstance(tier3, list)
        and len(tier3) > 0
        and all(item.get("tier") == 2 and item.get("scriptural_authority") is False for item in tier2)
        and all(item.get("tier") == 3 and item.get("scriptural_authority") is False for item in tier3),
        str(helens.get("reason")),
    )
    check(
        "when was the bronze age still anchors GEN.4.22",
        "GEN.4.22" in _ids(_hits(bronze)) and bronze.get("status") != "contradicts_tier1",
        _ids(_hits(bronze)),
    )
    saul_books = _books(saul)
    paul_books = _books(paul)
    check(
        "King Saul stays in the Old Testament",
        saul.get("status") == "tier1_speaks" and "1SA" in saul_books and saul_books <= _OT and saul_books.isdisjoint(_NT),
        " ".join(sorted(saul_books)),
    )
    check(
        "Paul stays in the New Testament",
        paul.get("status") == "tier1_speaks" and bool(paul_books) and paul_books <= _NT and paul_books.isdisjoint(_OT),
        " ".join(sorted(paul_books)),
    )


def _d1(
    check: Any,
    origins: dict[str, Any],
    began: dict[str, Any],
    chance: dict[str, Any],
    bang: dict[str, Any],
    deep: dict[str, Any],
    deep_q: dict[str, Any],
    eve_q: dict[str, Any],
    eve_op: dict[str, Any],
    eve_did: dict[str, Any],
    eve_deny: dict[str, Any],
    sin_plain: dict[str, Any],
) -> None:
    for label, payload in (
        ("Evolution is how life began", origins),
        ("Life began by evolution", began),
        ("Life came from chance", chance),
        ("Life came from the big bang", bang),
    ):
        _halt(check, label, payload, _ORIGINS)
        check(
            f"{label} does not keep unrelated Tier 1 hits",
            _ids(_hits(payload)).count("GEN.41.1") == 0 and all(verse_id not in _ids(_hits(payload)) for verse_id in _UNRELATED),
            _ids(_hits(payload)),
        )
    _halt(check, "The universe is billions of years old", deep, _DEEP)
    premise = deep_q.get("secular_premise_refutation")
    deep_ids = _ids(_hits(deep_q))
    tier2 = deep_q.get("tier2")
    check(
        "Is the universe billions of years old answers and keeps Tier 2",
        deep_q.get("status") == "tier1_speaks"
        and deep_q.get("status") != "contradicts_tier1"
        and isinstance(premise, dict)
        and premise.get("premise_id") == "deep_time_earth"
        and premise.get("flagged_assumption") == "uniformitarianism"
        and isinstance(tier2, list)
        and len(tier2) > 0
        and all(verse_id in deep_ids for verse_id in _DEEP),
        f"status={deep_q.get('status')} hits={deep_ids} tier2={0 if not isinstance(tier2, list) else len(tier2)}",
    )
    _tree_question(check, "will Eve live if she eats from the tree of the knowledge of good and evil?", eve_q)
    _tree_question(
        check,
        'will +Eve live if she eats from the tree of the "knowledge of good and evil"?',
        eve_op,
    )
    _tree_question(check, "Did eating the fruit from the tree of knowledge kill Eve", eve_did)
    _operator_hits(check, eve_op)
    _halt(check, "you won't die if you eat from the tree of the knowledge of good and evil", eve_deny, _TREE)
    denied_quote = _hit_by_id(eve_deny, "GEN.3.4")
    denied_badge = "" if denied_quote is None else str(denied_quote.get("warning_badge") or "")
    check(
        "the tree assertion badges the serpent at GEN.3.4",
        denied_quote is not None
        and denied_quote.get("refuted_speaker_quote") is True
        and denied_quote.get("veracity") is False
        and "serpent" in denied_badge.casefold(),
        denied_badge,
    )
    sin_ids = _ids(_hits(sin_plain))
    check(
        "Is there anyone who has never sinned names every sinner and Christ",
        sin_plain.get("status") == "tier1_speaks"
        and all(verse_id in sin_ids for verse_id in _SIN_FULL),
        sin_ids,
    )
    from query.search import search_tier1

    loose = search_tier1("Evolution is how life began", limit=8)
    guarded = search_tier1('will +Eve live if she eats from the tree of the "knowledge of good and evil"?', limit=8)
    check(
        "evolution without its subject does not return weak-verb hits",
        loose.status == "silent" and loose.hits == () and all(hit.verse.verse_id not in _UNRELATED for hit in loose.hits),
        [(hit.pass_id, hit.verse.verse_id) for hit in loose.hits],
    )
    check(
        "required Eve and the quoted tree phrase are not relaxed to unrelated hits",
        all(_operator_hit_ok(hit.verse.text) for hit in guarded.hits)
        and all(hit.verse.verse_id not in _UNRELATED for hit in guarded.hits),
        [(hit.pass_id, hit.verse.verse_id) for hit in guarded.hits],
    )


def _polytheism(check: Any, query_vault: Any, evaluate_proposition: Any) -> None:
    """Plural gods stay plural. A quantity word is a claim, not a stopword."""
    from query.normalize import normalize_query
    from query.search import search_tier1

    many = evaluate_proposition("There are many gods", query_mode="assertion")
    asked = evaluate_proposition("Are there many gods?", query_mode="question")
    quoted_rule = evaluate_proposition('"many gods"', query_mode="lookup")
    check(
        "There are many gods refutes and keeps the plural",
        many.halts is True
        and many.verdict == "contradicts_tier1"
        and many.rule_id == "polytheism_plural_deities"
        and many.object_text == "gods"
        and many.quantity_qualifiers == ("many",)
        and many.verse_ids == _ONE_GOD,
        many.as_dict(),
    )
    check(
        "Are there many gods answers without accusing",
        asked.halts is False
        and asked.verdict == "tier1_speaks"
        and asked.object_text == "gods"
        and asked.quantity_qualifiers == ("many",)
        and asked.verse_ids == _ONE_GOD,
        asked.as_dict(),
    )
    check(
        "a quoted many gods phrase is not stemmed to god",
        quoted_rule.halts is False
        and quoted_rule.verdict is None
        and quoted_rule.object_text == "gods"
        and quoted_rule.quantity_qualifiers == ("many",),
        quoted_rule.as_dict(),
    )
    halted = query_vault("There are many gods")
    question = query_vault("Are there many gods?")
    existed = query_vault("Many gods exist")
    quoted = query_vault('"many gods"')
    _halt(check, "There are many gods", halted, _ONE_GOD)
    _question(check, "Are there many gods?", question, _ONE_GOD, "are")
    _halt(check, "Many gods exist", existed, _ONE_GOD)
    prepared = normalize_query('"many gods"')
    check(
        "normalize keeps many and plural gods",
        prepared.quantity_qualifiers == ("many",)
        and "gods" in prepared.normalized.casefold()
        and re.search(r"\bgods\b", prepared.normalized, re.IGNORECASE) is not None
        and not any("gods -> god" in note for note in prepared.expansions_applied),
        prepared.normalized,
    )
    _quoted_gods(check, quoted)
    found = search_tier1('"many gods"', limit=8)
    singular = search_tier1("God", limit=3)
    check(
        "search_tier1 quoted many gods never collapses to singular god",
        len(found.hits) > 0
        and all(_plural_gods_verse(hit.verse.text) for hit in found.hits)
        and all(hit.verse.verse_id != "GEN.1.1" for hit in found.hits)
        and len(singular.hits) > 0
        and any(re.search(r"\bgod\b", hit.verse.text, re.IGNORECASE) for hit in singular.hits),
        [(hit.verse.verse_id, hit.verse.text[:80]) for hit in found.hits],
    )


def _quoted_gods(check: Any, payload: dict[str, Any]) -> None:
    hits = _hits(payload)
    analysis = _analysis(payload)
    report = payload.get("seven_checks")
    qualifiers = analysis.get("quantity_qualifiers")
    report_qualifiers = report.get("quantity_qualifiers") if isinstance(report, dict) else None
    flags = report.get("flags") if isinstance(report, dict) else None
    flagged = (
        isinstance(flags, list)
        and any(
            isinstance(flag, dict) and flag.get("code") == "quantity_qualifier" and flag.get("detail") == "many"
            for flag in flags
        )
    )
    check(
        '"many gods" keeps many, plural gods, and does not fall back to singular God',
        payload.get("status") != "contradicts_tier1"
        and analysis.get("object") == "gods"
        and qualifiers == ["many"]
        and report_qualifiers == ["many"]
        and flagged
        and len(hits) > 0
        and all(_plural_gods_verse(str(hit.get("text") or "")) for hit in hits)
        and all(hit.get("verse_id") != "GEN.1.1" for hit in hits),
        f"status={payload.get('status')} analysis={analysis} hits={_ids(hits)}",
    )


def _plural_gods_verse(text: str) -> bool:
    has_many = re.search(r"\bmany\b", text, re.IGNORECASE) is not None
    has_gods = re.search(r"\bgods\b", text, re.IGNORECASE) is not None
    singular_only = re.search(r"\bgod\b", text, re.IGNORECASE) is not None and not has_gods
    return has_many and has_gods and not singular_only


def _moral(check: Any, query_vault: Any) -> None:
    """Modern-term bridges speak. Moral false assertions hard-halt."""
    _halt(
        check,
        "lying is okay, as long as it doesn't hurt anyone",
        query_vault("lying is okay, as long as it doesn't hurt anyone"),
        ("EXO.20.16", "PRO.12.22", "EPH.4.25", "COL.3.9"),
    )
    _halt(
        check,
        "It is fine to get drunk whenever I want",
        query_vault("It is fine to get drunk whenever I want"),
        ("PRO.20.1", "EPH.5.18", "GAL.5.21"),
    )
    _halt(
        check,
        "I can take my neighbors stuff",
        query_vault("I can take my neighbors stuff"),
        ("EXO.20.15", "EPH.4.28"),
    )
    _halt(
        check,
        "I hate my neighbor, and God is okay with that",
        query_vault("I hate my neighbor, and God is okay with that"),
        ("LEV.19.18", "1JN.3.15", "1JN.4.20"),
    )
    depressed = query_vault("What if I am depressed")
    grief = query_vault('"I am filled with grief", can +God help me?')
    alcohol = query_vault("alcohol")
    _speaks(check, "What if I am depressed", depressed, ("PSA.34.18", "PSA.42.11", "MAT.11.28"))
    _speaks(check, "I am filled with grief", grief, ("PSA.34.18", "PSA.147.3", "ISA.53.4"))
    _speaks(check, "alcohol", alcohol, ("PRO.20.1", "EPH.5.18"))
    routes = depressed.get("concept_routing")
    route_ids = []
    if isinstance(routes, list) and routes and isinstance(routes[0], dict):
        anchors = routes[0].get("anchor_verses")
        if isinstance(anchors, list):
            route_ids = [str(item) for item in anchors]
    check(
        "depression keeps the named anchors on the concept route",
        route_ids == ["PSA.34.18", "PSA.42.11", "MAT.11.28"],
        str(route_ids),
    )


def _speaks(check: Any, label: str, payload: dict[str, Any], verses: tuple[str, ...]) -> None:
    ids = _ids(_hits(payload))
    check(
        f"{label} answers from Tier 1",
        payload.get("status") == "tier1_speaks"
        and payload.get("status") != "contradicts_tier1"
        and payload.get("bleed_blocked") is False
        and all(verse_id in ids for verse_id in verses),
        f"status={payload.get('status')} hits={ids}",
    )


def _tree_question(check: Any, label: str, payload: dict[str, Any]) -> None:
    ids = _ids(_hits(payload))
    quote = _hit_by_id(payload, "GEN.3.4")
    badge = "" if quote is None else str(quote.get("warning_badge") or "")
    report = payload.get("seven_checks")
    check(
        f"{label} answers from the tree and badges the serpent",
        payload.get("status") == "tier1_speaks"
        and payload.get("status") != "contradicts_tier1"
        and all(verse_id in ids for verse_id in _TREE)
        and all(verse_id not in ids for verse_id in _UNRELATED)
        and quote is not None
        and quote.get("refuted_speaker_quote") is True
        and quote.get("veracity") is False
        and quote.get("divine_endorsement") is False
        and "serpent" in badge.casefold()
        and isinstance(report, dict)
        and report.get("status") != "refuted_by_tier1",
        f"status={payload.get('status')} hits={ids} badge={badge}",
    )


def _operator_hits(check: Any, payload: dict[str, Any]) -> None:
    bad: list[str] = []
    for hit in _hits(payload):
        verse_id = str(hit.get("verse_id"))
        if verse_id in _TREE:
            continue
        text = str(hit.get("text") or "").casefold()
        if "eve" not in text.split() or "knowledge of good and evil" not in text:
            bad.append(verse_id)
    check(
        "operator Eve hits keep +Eve and the quoted phrase",
        bad == [] and all(verse_id in _ids(_hits(payload)) for verse_id in _TREE),
        bad,
    )


def _operator_hit_ok(text: str) -> bool:
    folded = text.casefold()
    return "eve" in folded.split() and "knowledge of good and evil" in folded


def _guard_helper(check: Any, apply_speaker_guardrail: Any, payload: dict[str, Any]) -> None:
    guarded = apply_speaker_guardrail(_hits(payload))
    quote = next((hit for hit in guarded if hit.get("verse_id") == "GEN.3.4"), None)
    plain = next((hit for hit in guarded if hit.get("verse_id") == "GEN.2.17"), None)
    check(
        "apply_speaker_guardrail badges only the refuted quote",
        isinstance(guarded, list)
        and quote is not None
        and quote.get("refuted_speaker_quote") is True
        and quote.get("divine_endorsement") is False
        and plain is not None
        and plain.get("refuted_speaker_quote") is False
        and plain.get("veracity") is not False,
        str(None if quote is None else quote.get("warning_badge")),
    )


def _http(check: Any, base: str, cannot: dict[str, Any], denied: dict[str, Any]) -> None:
    for label, direct in (("God cannot lie", cannot), ("God did not create the earth", denied)):
        code, body = _get(f"{base}/api/v1/evaluate?{urlencode({'q': label})}")
        echoed = dict(body)
        ok = echoed.pop("ok", None)
        check(
            f"GET /api/v1/evaluate {label}",
            code == 200 and ok is True and echoed == direct,
            f"code={code} status={body.get('status')}",
        )


def _analysis(payload: dict[str, Any]) -> dict[str, Any]:
    value = payload.get("proposition_analysis")
    return value if isinstance(value, dict) else {}


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _hit_by_id(payload: dict[str, Any], verse_id: str) -> dict[str, Any] | None:
    for item in _hits(payload) + [row for row in _dict_rows(payload.get("refuting_verses"))]:
        if item.get("verse_id") == verse_id:
            return item
    return None


def _dict_rows(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _ids(hits: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("verse_id")) for item in hits]


def _verse_ids(value: object) -> list[str]:
    found: list[str] = []
    for item in _dict_rows(value):
        verse_id = item.get("verse_id")
        if isinstance(verse_id, str):
            found.append(verse_id)
    return found


def _books(payload: dict[str, Any]) -> set[str]:
    return {str(item.get("book")) for item in _hits(payload) if isinstance(item.get("book"), str)}


def _sample(payload: dict[str, Any]) -> str:
    report = payload.get("seven_checks")
    projected = {
        "query": payload.get("query"),
        "status": payload.get("status"),
        "bleed_blocked": payload.get("bleed_blocked"),
        "proposition_analysis": payload.get("proposition_analysis"),
        "seven_checks_status": report.get("status") if isinstance(report, dict) else None,
        "refuting_verses": _verse_ids(payload.get("refuting_verses")),
        "tier1": _ids(_hits(payload)),
        "tier2": len(payload.get("tier2") or []),
        "tier3": len(payload.get("tier3") or []),
        "tier4": len(payload.get("tier4") or []),
    }
    return json.dumps(projected, ensure_ascii=False, indent=2, sort_keys=True)


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-propositions"})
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
        "serve_query_api_propositions",
        root / "db" / "scripts" / "serve_query_api.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
