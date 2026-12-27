#!/usr/bin/env python3
"""Verified passage retrieval: scripture text plus Tier 1 and Tier 2 veracity.

Static and Postgres attribution sources must agree. Verse text always comes
from the vault. Demo annotation rows are not a source.

Usage, from the monorepo root:
  python3 db/scripts/test_si_retrieval.py
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.retrieval import retrieve_verified_passage, retrieve_verified_verse
    from query.veracity import is_safe_divine_speech

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI verified retrieval ===")
    sources = ("static", "postgres")

    gen34 = {source: retrieve_verified_verse("GEN.3.4", veracity_source=source) for source in sources}
    check("GEN.3.4 parity", gen34["static"] == gen34["postgres"])
    serpent = gen34["static"]
    serpent_refs = [row for row in serpent.attributions if row.effective_veracity == "explicitly-refuted"]
    check(
        "GEN.3.4 refuted to GEN.2.17 and not safe divine speech",
        serpent.has_explicitly_refuted is True
        and serpent.has_safe_divine_speech is False
        and serpent.translation == "KJV"
        and serpent.text != ""
        and len(serpent_refs) >= 1
        and all(row.refutation_verse_id == "GEN.2.17" for row in serpent_refs),
    )

    gen18 = {source: retrieve_verified_verse("GEN.18.13", veracity_source=source) for source in sources}
    check("GEN.18.13 parity", gen18["static"] == gen18["postgres"])
    sarah_verse = gen18["static"]
    sarah = next((row for row in sarah_verse.attributions if row.word_order == 9), None)
    yhwh = next((row for row in sarah_verse.attributions if row.word_order == 1), None)
    sarah_safe = {source: is_safe_divine_speech("GEN.18.13", 9, source=source) for source in sources}
    check(
        "GEN.18.13 Sarah w9 nested outer frame and not safe divine speech",
        sarah is not None
        and yhwh is not None
        and sarah.speaker == "Sarah"
        and sarah.requires_outer_frame is True
        and sarah_verse.has_nested_outer_frame is True
        and sarah_safe["static"] is False
        and sarah_safe["postgres"] is False
        and yhwh.speaker == "YHWH"
        and yhwh.effective_veracity == "divine-speech"
        and sarah_verse.has_safe_divine_speech is True,
        "verse flag is True because YHWH w1 is explicit divine-speech; Sarah w9 is False",
    )

    jer = {source: retrieve_verified_verse("JER.28.11", veracity_source=source) for source in sources}
    check("JER.28.11 parity", jer["static"] == jer["postgres"])
    hananiah = jer["static"]
    jer_refs = [row for row in hananiah.attributions if row.effective_veracity == "explicitly-refuted"]
    check(
        "JER.28.11 refuted and not safe divine speech",
        hananiah.has_explicitly_refuted is True
        and hananiah.has_safe_divine_speech is False
        and any(row.word_order == 8 and row.speaker == "YHWH" for row in jer_refs)
        and all(row.refutation_verse_id == "JER.28.15" for row in jer_refs),
    )

    ki_verses = {
        source: {
            verse_id: retrieve_verified_verse(verse_id, veracity_source=source) for verse_id in ("2KI.5.22", "2KI.5.25")
        }
        for source in sources
    }
    ki_passage = {source: retrieve_verified_passage("2KI", 5, 22, 5, 26, veracity_source=source) for source in sources}
    check("2KI.5.22-26 parity", ki_passage["static"] == ki_passage["postgres"])
    check("2KI.5.22 parity", ki_verses["static"]["2KI.5.22"] == ki_verses["postgres"]["2KI.5.22"])
    check("2KI.5.25 parity", ki_verses["static"]["2KI.5.25"] == ki_verses["postgres"]["2KI.5.25"])
    ki_ids = [row.verse_id for row in ki_passage["static"]]
    ki_refuted = [row.verse_id for row in ki_passage["static"] if row.has_explicitly_refuted is True]
    check(
        "2KI.5.22-26 canonical order",
        ki_ids == ["2KI.5.22", "2KI.5.23", "2KI.5.24", "2KI.5.25", "2KI.5.26"]
        and all(row.text != "" and row.translation == "KJV" for row in ki_passage["static"]),
        str(ki_ids),
    )
    check(
        "2KI.5.22 and 2KI.5.25 Gehazi refuted",
        ki_verses["static"]["2KI.5.22"].has_explicitly_refuted is True
        and ki_verses["static"]["2KI.5.22"].has_safe_divine_speech is False
        and ki_verses["static"]["2KI.5.25"].has_explicitly_refuted is True
        and ki_verses["static"]["2KI.5.25"].has_safe_divine_speech is False
        and ki_refuted == ["2KI.5.22", "2KI.5.25"]
        and all(
            row.refutation_verse_id == "2KI.5.26"
            for verse in ki_verses["static"].values()
            for row in verse.attributions
            if row.effective_veracity == "explicitly-refuted"
        ),
        str(ki_refuted),
    )

    jhn = {source: retrieve_verified_passage("JHN", 9, 41, 10, 1, veracity_source=source) for source in sources}
    check("JHN 9:41-10:1 parity", jhn["static"] == jhn["postgres"])
    jhn_ids = [row.verse_id for row in jhn["static"]]
    jhn_keys = [(row.verse_id, item.word_order) for row in jhn["static"] for item in row.attributions]
    jhn_wrapped = [
        retrieve_verified_verse("JHN.9.41", veracity_source="static"),
        retrieve_verified_verse("JHN.10.1", veracity_source="static"),
    ]
    check(
        "JHN 9:41-10:1 canonical order and unbroken attributions",
        jhn_ids == ["JHN.9.41", "JHN.10.1"]
        and jhn_keys == [("JHN.9.41", 1), ("JHN.9.41", 14), ("JHN.10.1", 3)]
        and jhn["static"] == jhn_wrapped
        and all(row.text != "" for row in jhn["static"]),
        str(jhn_keys),
    )

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === "
        "GEN.3.4 refuted->GEN.2.17 safe=False | "
        "GEN.18.13 outer_frame=True Sarah w9 safe=False verse safe=True (YHWH w1) | "
        "JER.28.11 refuted->JER.28.15 safe=False | "
        "2KI.5.22 and 2KI.5.25 refuted->2KI.5.26 safe=False | "
        "JHN.9.41 then JHN.10.1 attributions=3 | "
        "static=postgres"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
