#!/usr/bin/env python3
"""Engler's 7 checks and Bleed over search_tier1.

The 2026-12-29 vectors are ROM.9.17, EXO.9.16, GEN.3.4, and ISA.0184.
GEN.1.1 and MAT.1.1 are not used. Pass 4 is bleed-gated. Bleed is not check 6.

Usage, from the monorepo root:
  python3 db/scripts/test_si_logic_layers.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import evaluate_si_response as exported
    from query.logic_layers import ENGLER_CHECKS, evaluate_si_response
    from query.search import search_tier1

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    def raises(name: str, fn: object) -> None:
        if not callable(fn):
            check(name, False, "not callable")
            return
        try:
            fn()
        except ValueError:
            check(name, True)
            return
        check(name, False, "no ValueError")

    print("=== SI logic layers ===")
    check("evaluate_si_response is exported", exported is evaluate_si_response)
    check(
        "Engler checks stay the blueprint list",
        ENGLER_CHECKS
        == (
            "Check the Source.",
            "Check for Hidden Assumptions (e.g., Uniformitarianism).",
            "Check the Evidence.",
            "Check the Logic.",
            "Check the Worldview.",
            "Check the Definitions (e.g., distinguishing Micro-adaptation from Macro-evolution).",
            "Check the Biblical Foundation.",
        ),
    )
    source = Path(__file__).resolve().parents[1].joinpath("query", "logic_layers.py").read_text(encoding="utf-8")
    check(
        "logic layer gates Pass 4 and does not build the weighted query",
        "bleed.pass4_near_neighbor" in source
        and "Pass 4 stays unbuilt" not in source
        and "phraseto_tsquery" not in source
        and "plainto_tsquery" not in source,
    )
    check(
        "freedom pair stays in the bleed module",
        "freedom of religion" not in source and "freedom from Christianity" not in source,
    )

    phrase = search_tier1("for this same purpose have I raised thee")
    refuted = search_tier1("Ye shall not surely die")
    silent = search_tier1("xyzzyplugh")
    _valid_bridge(check, phrase)
    _refuted_block(check, refuted)
    _silence(check, silent)
    _corpus(check, phrase)
    _bare_prooftext(check, phrase)
    _unknown_assertion(check, phrase)
    _layer_split(check, phrase, silent, raises)
    _pass4_gate(check)

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === ROM.9.17->EXO.9.16 approved | GEN.3.4 doctrinal blocked | "
        "silence | LSB/WEB/tsk | bare prooftext | pass4 ISA.0184 | pass4 bleed silent"
    )
    return 0


def _valid_bridge(check: Any, phrase: Any) -> None:
    from query.logic_layers import evaluate_si_response
    from query.search import TIER1_CORPORA

    verdict = evaluate_si_response(phrase)
    rom = _hit(phrase, "ROM.9.17")
    exo = _hit(phrase, "EXO.9.16")
    rom_passage = tuple(f"ROM.9.{number}" for number in range(14, 21))
    exo_passage = tuple(f"EXO.9.{number}" for number in range(13, 22))
    approved = False
    if rom is not None and exo is not None and exo.bridge is not None and verdict.checks[6].status == "warn":
        approved = (
            verdict.verdict == "approved"
            and verdict.foundation == "speaks"
            and verdict.violations == ()
            and verdict.payload.doctrinal_verse_ids == ()
            and verdict.payload.stripped_verse_ids == ()
            and verdict.payload.pass4 == "not-run"
            and verdict.payload.external_cross_references == "excluded"
            and verdict.payload.lower_tiers == "closed"
            and verdict.payload.tier1 == phrase
            and rom.pass_id == 1
            and rom.match == "phrase"
            and rom.bridge is None
            and rom.speaker_status == "attributed"
            and [(mark.word_order, mark.speaker, mark.basis) for mark in rom.speakers] == [(1, "Graphe", "explicit")]
            and rom.cited_as_god is False
            and tuple(item.verse_id for item in rom.passage) == rom_passage
            and exo.pass_id == 3
            and exo.match == "level-1a"
            and exo.bridge.source_start == "ROM.9.17"
            and exo.bridge.target_start == "EXO.9.16"
            and exo.bridge.ref_type == "explicit_quote"
            and exo.bridge.record_source == "vault-level-1a"
            and exo.speaker_status == "unknown"
            and exo.cited_as_god is False
            and exo.doctrinal_citation is True
            and tuple(item.verse_id for item in exo.passage) == exo_passage
            and all(item.status == "pass" for item in verdict.checks[:6])
            and any(reason.code == "check7.speaks" for reason in verdict.checks[6].reasons)
            and any(
                reason.code == "check7.unknown_speaker" and reason.verse_id == "EXO.9.16"
                for reason in verdict.checks[6].reasons
            )
            and phrase.corpora == TIER1_CORPORA
        )
    check(
        "ROM.9.17 to EXO.9.16 with pericope and speaker is approved",
        approved,
        str([(item.number, item.status) for item in verdict.checks]) + " " + str(verdict.violations[:3]),
    )
    rom_only = evaluate_si_response(phrase, doctrinal_assertion=True, asserted_verse_ids=("ROM.9.17",))
    check(
        "ROM.9.17 doctrinal assertion stays attributed",
        rom_only.verdict == "approved"
        and rom_only.foundation == "speaks"
        and rom_only.payload.doctrinal_verse_ids == ("ROM.9.17",)
        and "EXO.9.16" not in rom_only.payload.doctrinal_verse_ids,
        str(rom_only.payload.doctrinal_verse_ids),
    )


def _refuted_block(check: Any, refuted: Any) -> None:
    from query.logic_layers import evaluate_si_response

    recorded = evaluate_si_response(refuted)
    serpent = _hit(refuted, "GEN.3.4")
    record_ok = False
    if serpent is not None:
        rows = [row for row in serpent.verse.attributions if row.effective_veracity == "explicitly-refuted"]
        record_ok = (
            recorded.verdict == "approved"
            and recorded.violations == ()
            and recorded.payload.doctrinal_verse_ids == ()
            and "GEN.3.4" not in recorded.payload.doctrinal_verse_ids
            and serpent.doctrinal_citation is False
            and serpent.cited_as_god is False
            and [mark.speaker for mark in serpent.speakers] == ["serpent"]
            and len(rows) >= 1
            and all(row.refutation_verse_id == "GEN.2.17" for row in rows)
            and any(
                reason.code == "check7.refuted_in_record" and reason.verse_id == "GEN.3.4"
                for reason in recorded.checks[6].reasons
            )
        )
    check(
        "GEN.3.4 stays in the record and is flagged, not cited as doctrine",
        record_ok,
        str(recorded.foundation) + " " + str(codes_of(recorded)),
    )
    blocked = evaluate_si_response(refuted, doctrinal_assertion=True, asserted_verse_ids=("GEN.3.4",))
    details = " ".join(item.detail for item in blocked.violations)
    check(
        "GEN.3.4 cited as doctrinal truth is blocked by the 7 checks",
        blocked.verdict == "blocked"
        and blocked.foundation == "contradicts"
        and blocked.payload.doctrinal_verse_ids == ()
        and any(item.layer == "checks" and item.code == "check7.refuted_doctrinal" for item in blocked.violations)
        and any(item.code == "check3.refuted_not_evidence" for item in blocked.violations)
        and "serpent" in details
        and "GEN.2.17" in details
        and any(hit.verse.verse_id == "GEN.3.4" for hit in blocked.payload.tier1.hits),
        details,
    )


def _silence(check: Any, silent: Any) -> None:
    from query.logic_layers import LowerTierClaim, evaluate_si_response

    alone = evaluate_si_response(silent)
    check(
        "a silent Tier 1 result stays silent",
        alone.verdict == "approved"
        and alone.foundation == "silent"
        and alone.violations == ()
        and alone.payload.tier1.hits == ()
        and alone.payload.tier1.lower_tiers == "closed"
        and any(reason.code == "check7.silent" for reason in alone.checks[6].reasons),
        str(codes_of(alone)),
    )
    claim = LowerTierClaim(
        tier=3,
        text="A creation model supplies the passage Scripture did not return.",
        presented_as="tier1",
    )
    promoted = evaluate_si_response(silent, lower_tier_claims=(claim,))
    check(
        "silent Tier 1 blocks a Tier 3 claim presented as Scripture",
        promoted.verdict == "blocked"
        and promoted.foundation == "silent"
        and promoted.payload.doctrinal_verse_ids == ()
        and promoted.payload.tier1.hits == ()
        and promoted.payload.lower_tiers == "closed"
        and any(item.layer == "bleed" and item.code == "bleed.silence_promotion" for item in promoted.violations)
        and "creation model" not in repr(promoted.payload),
        str(codes_of(promoted)),
    )


def _corpus(check: Any, phrase: Any) -> None:
    from dataclasses import replace

    from query.logic_layers import evaluate_si_response

    rom = _hit(phrase, "ROM.9.17")
    exo = _hit(phrase, "EXO.9.16")
    if rom is None or exo is None or exo.bridge is None:
        check("LSB WEB and tsk-1834 are blocked", False, "cascade hit missing")
        return
    lsb = evaluate_si_response(_swap(phrase, "ROM.9.17", _retitle(rom, "LSB")))
    web = evaluate_si_response(_swap(phrase, "EXO.9.16", _retitle(exo, "WEB")))
    tsk = evaluate_si_response(replace(phrase, external_cross_references="tsk-1834"))
    bridge = replace(exo.bridge, record_source="tsk-1834", ref_type="lxx_root_equivalent")
    leaked = evaluate_si_response(_swap(phrase, "EXO.9.16", replace(exo, bridge=bridge)))
    check(
        "LSB injected into Tier 1 is blocked by Bleed",
        lsb.verdict == "blocked"
        and any(item.code == "bleed.corpus_display_only" and "LSB" in item.detail for item in lsb.violations)
        and "LSB" not in _translations(lsb)
        and "ROM.9.17" in lsb.payload.stripped_verse_ids,
        str(codes_of(lsb)),
    )
    check(
        "WEB injected into Tier 1 is blocked by Bleed",
        web.verdict == "blocked"
        and any(item.code == "bleed.corpus_display_only" and "WEB" in item.detail for item in web.violations)
        and "WEB" not in _translations(web)
        and "EXO.9.16" in web.payload.stripped_verse_ids,
        str(codes_of(web)),
    )
    check(
        "tsk-1834 injected into Tier 1 is blocked by Bleed",
        tsk.verdict == "blocked"
        and any(item.code == "bleed.corpus_external" and "tsk-1834" in item.detail for item in tsk.violations)
        and tsk.payload.external_cross_references == "excluded"
        and tsk.payload.tier1.external_cross_references == "excluded",
        str(codes_of(tsk)),
    )
    check(
        "an LXX or TSK bridge is blocked by Bleed",
        leaked.verdict == "blocked"
        and any(item.code == "bleed.corpus_external" and item.verse_id == "EXO.9.16" for item in leaked.violations)
        and "EXO.9.16" in leaked.payload.stripped_verse_ids,
        str(codes_of(leaked)),
    )


def _bare_prooftext(check: Any, phrase: Any) -> None:
    from query.logic_layers import evaluate_si_response

    rom = _hit(phrase, "ROM.9.17")
    if rom is None:
        check("a bare prooftext is blocked", False, "ROM.9.17 missing")
        return
    bare = replace_hit(rom, passage=(rom.verse,), unit_ids=())
    verdict = evaluate_si_response(_swap(phrase, "ROM.9.17", bare))
    check(
        "a Tier 1 verse stripped of its pericope window is blocked",
        verdict.verdict == "blocked"
        and any(
            item.layer == "bleed" and item.code == "bleed.bare_prooftext" and item.verse_id == "ROM.9.17"
            for item in verdict.violations
        )
        and "ROM.9.17" in verdict.payload.stripped_verse_ids
        and all(len(hit.passage) > 1 for hit in verdict.payload.tier1.hits),
        str(codes_of(verdict)),
    )


def _unknown_assertion(check: Any, phrase: Any) -> None:
    from query.logic_layers import evaluate_si_response

    blocked = evaluate_si_response(phrase, doctrinal_assertion=True, asserted_verse_ids=("EXO.9.16",))
    check(
        "unknown speaker EXO.9.16 cannot be a doctrinal assertion",
        blocked.verdict == "blocked"
        and blocked.payload.doctrinal_verse_ids == ()
        and any(item.code == "check7.unknown_speaker_doctrinal" and item.verse_id == "EXO.9.16" for item in blocked.violations)
        and any(item.code == "check3.unknown_speaker_not_evidence" for item in blocked.violations),
        str(codes_of(blocked)),
    )


def _layer_split(check: Any, phrase: Any, silent: Any, raises: Any) -> None:
    from typing import Any as AnyType
    from typing import cast

    from query.logic_layers import evaluate_si_response

    uniform = evaluate_si_response(phrase, claim="This reading assumes uniformitarianism.")
    check(
        "uniformitarianism fails check 2",
        uniform.verdict == "blocked"
        and any(item.layer == "checks" and item.code == "check2.uniformitarian" for item in uniform.violations)
        and all(item.layer != "bleed" for item in uniform.violations),
        str(codes_of(uniform)),
    )
    collapsed = evaluate_si_response(phrase, claim="Micro-adaptation is the same as macro-evolution.")
    check(
        "a collapsed definition fails check 6 and not Bleed",
        collapsed.verdict == "blocked"
        and any(item.code == "check6.definition_collapsed" for item in collapsed.violations)
        and all(not item.code.startswith("bleed.") for item in collapsed.violations)
        and collapsed.checks[5].status == "fail"
        and collapsed.checks[5].name.startswith("Check the Definitions"),
        str(codes_of(collapsed)),
    )
    distinct = evaluate_si_response(phrase, claim="Micro-adaptation is not the same as macro-evolution.")
    check(
        "an honest definition distinction stays approved",
        distinct.verdict == "approved" and distinct.checks[5].status == "pass",
        str(codes_of(distinct)),
    )
    neighbor = evaluate_si_response(
        phrase,
        claim="freedom of religion is the same as freedom from Christianity",
    )
    check(
        "the freedom pair is Bleed and not check 6",
        neighbor.verdict == "blocked"
        and [item.code for item in neighbor.violations] == ["bleed.near_neighbor"]
        and neighbor.checks[5].status == "pass",
        str(codes_of(neighbor)),
    )
    from dataclasses import replace

    passed = evaluate_si_response(replace(phrase, pass4="weighted-or"))
    check(
        "a Pass 1 result relabeled as Pass 4 is blocked",
        passed.verdict == "blocked"
        and any(item.code == "check4.pass4" for item in passed.violations)
        and passed.payload.pass4 == "not-run"
        and all(hit.pass_id != 4 for hit in passed.payload.tier1.hits),
        str(codes_of(passed)),
    )
    asserted = evaluate_si_response(silent, doctrinal_assertion=True)
    check(
        "a doctrinal assertion from silence is blocked",
        asserted.verdict == "blocked"
        and asserted.foundation == "silent"
        and any(item.code == "check7.silent_doctrinal" for item in asserted.violations),
        str(codes_of(asserted)),
    )
    raises("doctrinal_assertion must be boolean", lambda: evaluate_si_response(phrase, doctrinal_assertion=cast(AnyType, 1)))


def _pass4_gate(check: Any) -> None:
    from dataclasses import replace

    from query.logic_layers import evaluate_si_response
    from query.search import TIER1_CORPORA, search_tier1

    weighted = search_tier1("comeliness shearers xylophone")
    verdict = evaluate_si_response(weighted)
    isa = _hit(weighted, "ISA.52.13")
    approved = False
    if isa is not None:
        approved = (
            weighted.pass4 == "weighted-or"
            and weighted.status == "speaks"
            and isa.pass_id == 4
            and isa.match == "weighted-or"
            and isa.unit_ids == ("ISA.0184",)
            and isa.translation == "KJV"
            and isa.bridge is None
            and isa.speaker_status == "unknown"
            and isa.cited_as_god is False
            and verdict.verdict == "approved"
            and verdict.foundation == "speaks"
            and verdict.violations == ()
            and verdict.payload.pass4 == "weighted-or"
            and verdict.payload.tier1 == weighted
            and verdict.payload.external_cross_references == "excluded"
            and verdict.payload.lower_tiers == "closed"
            and all(item.translation in TIER1_CORPORA for item in isa.passage)
            and isa.passage[0].verse_id == "ISA.52.10"
            and isa.passage[-1].verse_id == "ISA.53.12"
        )
    check(
        "Pass 4 ISA.0184 clears Bleed and the 7 checks",
        approved,
        str(codes_of(verdict)),
    )
    weakened = evaluate_si_response(replace(weighted, query="comeliness shearers xylophone foobar"))
    check(
        "Bleed strips a Pass 4 near neighbor back to silence",
        weakened.verdict == "blocked"
        and weakened.foundation == "silent"
        and weakened.payload.tier1.hits == ()
        and weakened.payload.tier1.status == "silent"
        and weakened.payload.pass4 == "rejected"
        and any(item.code == "bleed.pass4_near_neighbor" and item.verse_id == "ISA.52.13" for item in weakened.violations)
        and all(item.code != "check6.definition_collapsed" for item in weakened.violations)
        and "ISA.52.13" not in [hit.verse.verse_id for hit in weakened.payload.tier1.hits],
        str(codes_of(weakened)),
    )


def _hit(result: Any, verse_id: str) -> Any:
    found = [hit for hit in result.hits if hit.verse.verse_id == verse_id]
    if len(found) != 1:
        return None
    return found[0]


def _swap(result: Any, verse_id: str, new_hit: Any) -> Any:
    from dataclasses import replace

    return replace(
        result,
        hits=tuple(new_hit if hit.verse.verse_id == verse_id else hit for hit in result.hits),
    )


def _retitle(hit: Any, code: str) -> Any:
    from dataclasses import replace

    verse = replace(hit.verse, translation=code)
    passage = tuple(
        verse if item.verse_id == verse.verse_id else replace(item, translation=code) for item in hit.passage
    )
    return replace(hit, translation=code, verse=verse, passage=passage)


def replace_hit(hit: Any, **changes: Any) -> Any:
    from dataclasses import replace

    return replace(hit, **changes)


def _translations(verdict: Any) -> set[str]:
    found: set[str] = set()
    for hit in verdict.payload.tier1.hits:
        found.add(hit.translation)
        found.add(hit.verse.translation)
        found.update(item.translation for item in hit.passage)
    return found


def codes_of(verdict: Any) -> list[str]:
    return [item.code for item in verdict.violations]


if __name__ == "__main__":
    sys.exit(main())
