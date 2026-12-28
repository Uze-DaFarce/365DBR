#!/usr/bin/env python3
"""Deterministic English verse search over the vault.

PHRASE and AND hits keep canonical tie-break order. OR (Pass 4) is rejected
until the Bleed logic layer can reject a near neighbor. Static and Postgres
veracity sources must agree. Search does not bypass verified retrieval.

Usage, from the monorepo root:
  python3 db/scripts/test_si_search.py
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from typing import cast

    from query import PericopeSearchHit, search_pericopes
    from query.retrieval import retrieve_verified_passage, retrieve_verified_verse
    from query.search import ALLOWED_TRANSLATIONS, cover_score, search_verses
    from query.search import search_pericopes as search_pericopes_direct
    from query.veracity import SourceName, is_safe_divine_speech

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

    print("=== SI English search ===")
    check(
        "allowed translations",
        ALLOWED_TRANSLATIONS == ("KJV", "LSV", "YLT", "LSB"),
        str(ALLOWED_TRANSLATIONS),
    )

    phrase = search_verses("Ye shall not surely die", mode="PHRASE")
    phrase_again = search_verses("Ye shall not surely die", mode="PHRASE", translation="KJV")
    check("PHRASE surely die is one KJV hit", len(phrase) == 1 and phrase == phrase_again)
    die = phrase[0]
    check(
        "PHRASE GEN.3.4 score and tie inputs",
        die.verse.verse_id == "GEN.3.4"
        and die.verse.translation == "KJV"
        and die.matched_lexemes == 4
        and die.span == 5
        and die.score == cover_score(4, 5)
        and f"{die.score:.6f}" == "4.800000"
        and die.passage == (die.verse,),
    )

    both = search_verses("Ye shall not surely die", mode="AND")
    check(
        "AND surely die ranks the tighter cover first",
        [hit.verse.verse_id for hit in both] == ["GEN.3.4", "ISA.22.14"]
        and [(hit.matched_lexemes, hit.span) for hit in both] == [(4, 5), (4, 12)]
        and [hit.score for hit in both] == [cover_score(4, 5), cover_score(4, 12)]
        and both[0].score > both[1].score,
        str([(hit.verse.verse_id, f"{hit.score:.6f}") for hit in both]),
    )

    heaven = search_verses("God created heaven", mode="AND", limit=10)
    heaven_ids = [hit.verse.verse_id for hit in heaven]
    heaven_expected = (
        ("GEN.1.1", 3, 4),
        ("ISA.45.18", 3, 4),
        ("ISA.42.5", 3, 8),
        ("DEU.4.32", 3, 14),
        ("GEN.2.4", 3, 16),
    )
    check(
        "AND heaven scores then canonical tie-break",
        heaven_ids == [item[0] for item in heaven_expected]
        and [(hit.matched_lexemes, hit.span) for hit in heaven] == [(item[1], item[2]) for item in heaven_expected]
        and [hit.score for hit in heaven] == [cover_score(item[1], item[2]) for item in heaven_expected]
        and heaven[0].score == heaven[1].score
        and heaven[3].score > heaven[4].score,
        str(heaven_ids),
    )
    check(
        "repeated AND heaven order is identical",
        heaven == search_verses("God created heaven", mode="AND", limit=10),
    )

    or_error = ""
    try:
        search_verses("behemoth unicorn", mode="OR", limit=10)
    except ValueError as exc:
        or_error = str(exc)
    check(
        "OR mode is rejected until Bleed can reject near neighbors",
        "OR (Pass 4) is disabled until the Bleed logic layer is built" in or_error,
        or_error or "no ValueError",
    )

    unicorn = search_verses("unicorn", mode="AND", limit=10)
    unicorn_ids = [hit.verse.verse_id for hit in unicorn]
    unicorn_expected = [
        "NUM.23.22",
        "NUM.24.8",
        "DEU.33.17",
        "JOB.39.9",
        "JOB.39.10",
        "PSA.22.21",
        "PSA.29.6",
        "PSA.92.10",
        "ISA.34.7",
    ]
    check(
        "AND equal scores use canonical order, not verse_id order",
        unicorn_ids == unicorn_expected
        and all(hit.score == cover_score(1, 1) and hit.matched_lexemes == 1 and hit.span == 1 for hit in unicorn)
        and unicorn_ids.index("NUM.23.22") < unicorn_ids.index("DEU.33.17")
        and unicorn == search_verses("unicorn", mode="AND", limit=10)
        and [hit.verse.verse_id for hit in search_verses("unicorn", mode="AND", limit=3)] == unicorn_expected[:3],
        str(unicorn_ids),
    )

    begin = search_verses("beginning God")
    begin_and = search_verses("beginning God", mode="AND", limit=5)
    check(
        "default PHRASE beginning God is KJV GEN.1.1",
        [hit.verse.verse_id for hit in begin] == ["GEN.1.1"]
        and begin[0].verse.translation == "KJV"
        and "heavens" not in begin[0].verse.text
        and begin == search_verses("beginning God", mode="PHRASE", translation=" kjv "),
    )
    check(
        "AND beginning God ranks tighter covers ahead of canon",
        [(hit.verse.verse_id, hit.matched_lexemes, hit.span) for hit in begin_and]
        == [
            ("GEN.1.1", 2, 2),
            ("JHN.1.2", 2, 3),
            ("1SA.22.15", 2, 5),
            ("ECC.3.11", 2, 5),
            ("MRK.10.6", 2, 5),
        ]
        and [hit.score for hit in begin_and] == [cover_score(2, 2), cover_score(2, 3), cover_score(2, 5), cover_score(2, 5), cover_score(2, 5)]
        and begin_and[1].verse.verse_id == "JHN.1.2"
        and begin_and[1].score > begin_and[2].score,
    )
    stopped = search_verses("in the beginning", limit=1)
    check(
        "stop words collapse in the beginning to GEN.1.1",
        len(stopped) == 1
        and stopped[0].verse.verse_id == "GEN.1.1"
        and stopped[0].matched_lexemes == 1
        and stopped[0].span == 1
        and stopped[0].score == cover_score(1, 1),
    )

    lsv = search_verses("beginning God", translation="LSV")
    ylt = search_verses("serpent subtil", mode="AND", translation="YLT")
    check(
        "LSV and YLT use their own text",
        len(lsv) == 1
        and lsv[0].verse.verse_id == "GEN.1.1"
        and lsv[0].verse.translation == "LSV"
        and "heavens" in lsv[0].verse.text
        and [hit.verse.verse_id for hit in ylt] == ["GEN.3.1"]
        and ylt[0].verse.translation == "YLT"
        and "subtile" in ylt[0].verse.text
        and ylt[0].matched_lexemes == 2
        and ylt[0].span == 4
        and ylt[0].score == cover_score(2, 4)
        and search_verses("serpent subtil", mode="AND", translation="LSV") == []
        and search_verses("Ye shall not surely die", translation="LSV") == [],
    )
    kjv_subtil = search_verses("serpent subtil", mode="AND")
    check(
        "KJV subtil is GEN.3.1 only",
        [hit.verse.verse_id for hit in kjv_subtil] == ["GEN.3.1"]
        and "subtil" in kjv_subtil[0].verse.text
        and "subtile" not in kjv_subtil[0].verse.text
        and kjv_subtil[0].score == cover_score(2, 4),
    )

    lsb = search_verses("serpent crafty", mode="AND", translation="lsb", allow_lsb=True)
    check(
        "opt-in LSB crafty ranks GEN.3.1 before 2CO.11.3",
        [hit.verse.verse_id for hit in lsb] == ["GEN.3.1", "2CO.11.3"]
        and [hit.verse.translation for hit in lsb] == ["LSB", "LSB"]
        and [(hit.matched_lexemes, hit.span) for hit in lsb] == [(2, 4), (2, 6)]
        and [hit.score for hit in lsb] == [cover_score(2, 4), cover_score(2, 6)]
        and "crafty" in lsb[0].verse.text
        and lsb[0].score > lsb[1].score,
    )
    padded_lsb = search_verses("beginning God", translation=" LSB ", allow_lsb=True)
    check(
        "opt-in LSB beginning God",
        len(padded_lsb) == 1
        and padded_lsb[0].verse.verse_id == "GEN.1.1"
        and padded_lsb[0].verse.translation == "LSB"
        and "heavens" in padded_lsb[0].verse.text,
    )

    raises("WEB is rejected", lambda: search_verses("beginning God", translation="WEB"))
    raises("NIV is rejected", lambda: search_verses("beginning God", translation="NIV"))
    raises("empty translation is rejected", lambda: search_verses("beginning God", translation=""))
    raises("LSB without opt-in is rejected", lambda: search_verses("serpent crafty", translation="LSB"))
    raises("LSB false opt-in is rejected", lambda: search_verses("serpent crafty", translation="LSB", allow_lsb=False))
    raises("empty query is rejected", lambda: search_verses(""))
    raises("blank query is rejected", lambda: search_verses("   "))
    raises("stop-word query is rejected", lambda: search_verses("the and of"))
    raises("bad mode is rejected", lambda: search_verses("beginning God", mode="NEAR"))
    raises("lower mode is rejected", lambda: search_verses("beginning God", mode="or"))
    raises("limit 0 is rejected", lambda: search_verses("beginning God", limit=0))
    raises("negative limit is rejected", lambda: search_verses("beginning God", limit=-1))
    raises("bool limit is rejected", lambda: search_verses("beginning God", limit=True))
    raises("negative context is rejected", lambda: search_verses("beginning God", context_before=-1))
    raises("bad veracity source is rejected", lambda: search_verses("beginning God", veracity_source="file"))
    check("zero hits", search_verses("xyzzyplugh") == [])

    sources = ("static", "postgres")
    die_hits = {
        source: search_verses("Ye shall not surely die", veracity_source=source) for source in sources
    }
    check("PHRASE GEN.3.4 static/postgres parity", die_hits["static"] == die_hits["postgres"])
    sarah_hits = {
        source: search_verses("Wherefore did Sarah laugh", veracity_source=source) for source in sources
    }
    check("PHRASE GEN.18.13 static/postgres parity", sarah_hits["static"] == sarah_hits["postgres"])
    window_hits = {
        source: search_verses("Ye shall not surely die", context_before=1, context_after=1, veracity_source=source)
        for source in sources
    }
    check("context window static/postgres parity", window_hits["static"] == window_hits["postgres"])

    refuted = die_hits["static"][0]
    refuted_rows = [row for row in refuted.verse.attributions if row.effective_veracity == "explicitly-refuted"]
    direct_die = {source: retrieve_verified_verse("GEN.3.4", veracity_source=source) for source in sources}
    check(
        "GEN.3.4 search hit keeps the refuted serpent",
        refuted.verse == direct_die["static"]
        and direct_die["static"] == direct_die["postgres"]
        and refuted.verse.has_explicitly_refuted is True
        and refuted.verse.has_safe_divine_speech is False
        and len(refuted_rows) >= 1
        and all(row.refutation_verse_id == "GEN.2.17" for row in refuted_rows),
    )

    sarah_hit = sarah_hits["static"][0]
    direct_sarah = {source: retrieve_verified_verse("GEN.18.13", veracity_source=source) for source in sources}
    sarah = next((row for row in sarah_hit.verse.attributions if row.word_order == 9), None)
    yhwh = next((row for row in sarah_hit.verse.attributions if row.word_order == 1), None)
    sarah_safe = {source: is_safe_divine_speech("GEN.18.13", 9, source=source) for source in sources}
    check(
        "GEN.18.13 search hit keeps Sarah nested and YHWH safe",
        sarah_hit.verse.verse_id == "GEN.18.13"
        and sarah_hit.matched_lexemes == 3
        and sarah_hit.span == 4
        and sarah_hit.score == cover_score(3, 4)
        and sarah_hit.verse == direct_sarah["static"]
        and direct_sarah["static"] == direct_sarah["postgres"]
        and sarah is not None
        and yhwh is not None
        and sarah.speaker == "Sarah"
        and sarah.requires_outer_frame is True
        and sarah_hit.verse.has_nested_outer_frame is True
        and sarah_safe["static"] is False
        and sarah_safe["postgres"] is False
        and yhwh.speaker == "YHWH"
        and yhwh.effective_veracity == "divine-speech"
        and sarah_hit.verse.has_safe_divine_speech is True,
    )

    window = window_hits["static"][0]
    direct_window = {
        source: retrieve_verified_passage("GEN", 3, 3, 3, 5, veracity_source=source) for source in sources
    }
    check(
        "context window around GEN.3.4",
        [item.verse_id for item in window.passage] == ["GEN.3.3", "GEN.3.4", "GEN.3.5"]
        and window.verse.verse_id == "GEN.3.4"
        and window.verse in window.passage
        and window.passage == tuple(direct_window["static"])
        and direct_window["static"] == direct_window["postgres"]
        and window.verse.has_explicitly_refuted is True
        and window.passage[0].has_explicitly_refuted is False
        and window.passage[2].has_explicitly_refuted is False,
    )
    clamped = search_verses("beginning God", context_before=4, context_after=1)
    direct_clamp = retrieve_verified_passage("GEN", 1, 1, 1, 2)
    check(
        "context clamps at GEN.1.1",
        len(clamped) == 1
        and [item.verse_id for item in clamped[0].passage] == ["GEN.1.1", "GEN.1.2"]
        and clamped[0].verse.verse_id == "GEN.1.1"
        and clamped[0].passage == tuple(direct_clamp),
    )
    check("zero hits with context", search_verses("xyzzyplugh", context_before=2, context_after=2) == [])

    print("=== SI pericope search ===")
    check("pericope export", search_pericopes is search_pericopes_direct)
    verse_pair = search_verses("generations enmity", mode="AND")
    peri = search_pericopes("generations enmity", limit=20)
    peri_again = search_pericopes("generations enmity", limit=20, translation="KJV")
    named = [hit for hit in peri if hit.start_verse_id == "GEN.2.4" and hit.end_verse_id == "GEN.3.15"]
    check("generations and enmity share no single verse", verse_pair == [])
    check(
        "GEN.2.4-3.15 is one cross-chapter pericope hit",
        peri == peri_again
        and len(named) == 1
        and isinstance(named[0], PericopeSearchHit)
        and named[0].book == "GEN"
        and named[0].crosses_chapter is True
        and named[0].primary_source == "wlc_masoretic"
        and named[0].matched_lexemes == 2
        and named[0].span >= 1
        and named[0].score == cover_score(named[0].matched_lexemes, named[0].span)
        and [item.verse_id for item in named[0].passage][0] == "GEN.2.4"
        and [item.verse_id for item in named[0].passage][-1] == "GEN.3.15",
        str([(hit.unit_id, hit.start_verse_id, hit.end_verse_id) for hit in peri]),
    )
    direct_gen = {
        source: retrieve_verified_passage("GEN", 2, 4, 3, 15, veracity_source=source) for source in sources
    }
    peri_sources = {
        source: search_pericopes("generations enmity", limit=20, veracity_source=source) for source in sources
    }
    check("pericope generations enmity static/postgres parity", peri_sources["static"] == peri_sources["postgres"])
    gen_candidates = [
        hit for hit in peri_sources["static"] if hit.start_verse_id == "GEN.2.4" and hit.end_verse_id == "GEN.3.15"
    ]
    if len(gen_candidates) != 1:
        check("GEN.2.4-3.15 passage keeps GEN.3.4 refuted by GEN.2.17", False, "missing unit")
    else:
        gen_hit = gen_candidates[0]
        gen34 = next(item for item in gen_hit.passage if item.verse_id == "GEN.3.4")
        gen34_rows = [row for row in gen34.attributions if row.effective_veracity == "explicitly-refuted"]
        check(
            "GEN.2.4-3.15 passage keeps GEN.3.4 refuted by GEN.2.17",
            gen_hit.passage == tuple(direct_gen["static"])
            and direct_gen["static"] == direct_gen["postgres"]
            and gen34 == direct_die["static"]
            and gen34.has_explicitly_refuted is True
            and gen34.has_safe_divine_speech is False
            and len(gen34_rows) >= 1
            and all(row.refutation_verse_id == "GEN.2.17" for row in gen34_rows),
        )
    horeb_verses = search_verses("Horeb signs", mode="AND")
    horeb = search_pericopes("Horeb signs", limit=30)
    exodus = [hit for hit in horeb if hit.start_verse_id == "EXO.3.1" and hit.end_verse_id == "EXO.4.17"]
    direct_exo = retrieve_verified_passage("EXO", 3, 1, 4, 17)
    check(
        "EXO.3.1-4.17 joins Horeb and signs across the chapter seam",
        horeb_verses == []
        and len(exodus) == 1
        and exodus[0].crosses_chapter is True
        and exodus[0].primary_source == "wlc_masoretic"
        and exodus[0].passage == tuple(direct_exo)
        and exodus[0].passage[0].verse_id == "EXO.3.1"
        and exodus[0].passage[-1].verse_id == "EXO.4.17",
        str([(hit.start_verse_id, hit.end_verse_id) for hit in horeb]),
    )
    sarah_peri = {
        source: search_pericopes("Wherefore did Sarah laugh", limit=20, veracity_source=source) for source in sources
    }
    check("pericope GEN.18.13 static/postgres parity", sarah_peri["static"] == sarah_peri["postgres"])
    sarah_unit = next(
        (
            hit
            for hit in sarah_peri["static"]
            if any(item.verse_id == "GEN.18.13" for item in hit.passage)
        ),
        None,
    )
    sarah_peri_verse = None if sarah_unit is None else next(item for item in sarah_unit.passage if item.verse_id == "GEN.18.13")
    peri_sarah = None if sarah_peri_verse is None else next((row for row in sarah_peri_verse.attributions if row.word_order == 9), None)
    peri_yhwh = None if sarah_peri_verse is None else next((row for row in sarah_peri_verse.attributions if row.word_order == 1), None)
    sarah_ok = False
    if sarah_peri_verse is not None and peri_sarah is not None and peri_yhwh is not None:
        sarah_ok = (
            sarah_peri_verse == direct_sarah["static"]
            and peri_sarah.speaker == "Sarah"
            and peri_sarah.requires_outer_frame is True
            and sarah_peri_verse.has_nested_outer_frame is True
            and sarah_peri_verse.has_safe_divine_speech is True
            and peri_yhwh.speaker == "YHWH"
            and peri_yhwh.effective_veracity == "divine-speech"
            and is_safe_divine_speech("GEN.18.13", 9, source="static") is False
            and is_safe_divine_speech("GEN.18.13", 9, source="postgres") is False
        )
    check("pericope GEN.18.13 keeps Sarah nested and YHWH safe", sarah_ok)
    raises("pericope empty query is rejected", lambda: search_pericopes(""))
    raises("pericope blank query is rejected", lambda: search_pericopes("   "))
    raises("pericope WEB is rejected", lambda: search_pericopes("beginning God", translation="WEB"))
    raises("pericope NIV is rejected", lambda: search_pericopes("beginning God", translation="NIV"))
    raises("pericope LSB without opt-in is rejected", lambda: search_pericopes("beginning God", translation="LSB"))
    raises("pericope limit 0 is rejected", lambda: search_pericopes("beginning God", limit=0))
    bad_source = cast(SourceName, "file")
    raises("pericope bad veracity source is rejected", lambda: search_pericopes("beginning God", veracity_source=bad_source))
    lsb_peri = search_pericopes("beginning God", translation="LSB", allow_lsb=True, limit=1)
    check(
        "opt-in LSB pericope beginning God",
        len(lsb_peri) == 1
        and lsb_peri[0].passage[0].verse_id == "GEN.1.1"
        and lsb_peri[0].passage[0].translation == "LSB"
        and "heavens" in lsb_peri[0].passage[0].text,
    )
    check("pericope zero hits", search_pericopes("xyzzyplugh") == [])

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === "
        "PHRASE GEN.3.4 score=4.800000 | "
        "AND GEN.3.4 before ISA.22.14 | "
        "heaven tie GEN.1.1 before ISA.45.18 | "
        "AND unicorn NUM.23.22 before DEU.33.17 | "
        "OR rejected | "
        "LSB opt-in | "
        "GEN.18.13 outer_frame=True Sarah w9 safe=False | "
        "pericope GEN.2.4-3.15 and EXO.3.1-4.17 | "
        "static=postgres"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
