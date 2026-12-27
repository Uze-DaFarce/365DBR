#!/usr/bin/env python3
"""Parity and fail-closed checks for db/query/veracity.py.

Static JSON is the default. Postgres reads v_tier2_statement_veracity.
Both must return the same records. A bad sidecar or a tampered copy must raise
ValueError before the rows are used.

Usage, from the monorepo root:
  python3 db/scripts/test_veracity_query.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query.veracity import (
        get_explicitly_refuted,
        get_passage_attributions,
        get_verse_attributions,
        is_safe_divine_speech,
        load_static_snapshot,
    )

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    def raises_value_error(name: str, fn: object) -> None:
        if not callable(fn):
            check(name, False, "not callable")
            return
        try:
            fn()
        except ValueError:
            check(name, True)
        except Exception as exc:
            check(name, False, type(exc).__name__ + ": " + str(exc))
        else:
            check(name, False, "no exception")

    print("=== Veracity query parity ===")
    sources = ("static", "postgres")

    gen18 = {source: get_verse_attributions("GEN.18.13", source=source) for source in sources}
    check("GEN.18.13 parity", gen18["static"] == gen18["postgres"])
    w9 = next((row for row in gen18["static"] if row.word_order == 9), None)
    check("GEN.18.13 w9 present", w9 is not None)
    if w9 is not None:
        check("GEN.18.13 w9 Sarah", w9.speaker == "Sarah")
        check("GEN.18.13 w9 nested", w9.basis == "nested")
        check("GEN.18.13 w9 outer frame", w9.requires_outer_frame is True)
        check("GEN.18.13 w9 unrated", w9.effective_veracity == "unrated")
    safe_w9 = {source: is_safe_divine_speech("GEN.18.13", 9, source=source) for source in sources}
    check("GEN.18.13 w9 unsafe", safe_w9["static"] is False and safe_w9["postgres"] is False)

    gen34 = {source: get_verse_attributions("GEN.3.4", source=source) for source in sources}
    check("GEN.3.4 parity", gen34["static"] == gen34["postgres"])
    w1 = next((row for row in gen34["static"] if row.word_order == 1), None)
    check("GEN.3.4 w1 present", w1 is not None)
    if w1 is not None:
        check("GEN.3.4 w1 explicitly-refuted", w1.effective_veracity == "explicitly-refuted")
        check("GEN.3.4 w1 refutation", w1.refutation_verse_id == "GEN.2.17")
        check("GEN.3.4 w1 evidence", isinstance(w1.evidence, str) and w1.evidence != "")

    jer = {source: get_verse_attributions("JER.28.11", source=source) for source in sources}
    check("JER.28.11 parity", jer["static"] == jer["postgres"] and len(jer["static"]) > 0)
    lords = [row for row in jer["static"] if row.speaker == "YHWH"]
    check(
        "JER.28.11 saith the LORD refuted",
        len(lords) >= 1
        and all(
            row.effective_veracity == "explicitly-refuted" and row.refutation_verse_id == "JER.28.15" for row in lords
        ),
        "words=" + ",".join(str(row.word_order) for row in lords),
    )
    jer_unsafe = True
    for row in jer["static"]:
        for source in sources:
            if is_safe_divine_speech(row.verse_id, row.word_order, source=source) is not False:
                jer_unsafe = False
    check("JER.28.11 unsafe", jer_unsafe and any(row.word_order == 8 for row in lords))

    jhn = {source: get_passage_attributions("JHN", 9, 41, 10, 1, source=source) for source in sources}
    jhn_ids = [(row.verse_id, row.word_order) for row in jhn["static"]]
    check("JHN 9:41-10:1 parity", jhn["static"] == jhn["postgres"])
    check(
        "JHN 9:41-10:1 unbroken",
        jhn_ids == [("JHN.9.41", 1), ("JHN.9.41", 14), ("JHN.10.1", 3)],
        str(jhn_ids),
    )

    mat = {source: get_passage_attributions("MAT", 5, 48, 6, 2, source=source) for source in sources}
    mat_only5 = {source: get_passage_attributions("MAT", 5, 48, 5, 48, source=source) for source in sources}
    mat_ids = [(row.verse_id, row.word_order, row.basis) for row in mat["static"]]
    check("MAT 5:48-6:2 parity", mat["static"] == mat["postgres"])
    check("MAT 5:48 alone empty", mat_only5["static"] == mat_only5["postgres"] == [])
    check("MAT 5:48-6:2 crosses chapter", mat_ids == [("MAT.6.2", 26, "named")], str(mat_ids))

    refuted = {source: get_explicitly_refuted(source=source) for source in sources}
    check(
        "explicitly-refuted count",
        refuted["static"] == refuted["postgres"] and len(refuted["static"]) == 38,
        str(len(refuted["static"])),
    )
    one_verse = {source: get_explicitly_refuted("GEN.3.4", source=source) for source in sources}
    check(
        "GEN.3.4 refuted filter",
        one_verse["static"] == one_verse["postgres"]
        and any(row.word_order == 1 and row.refutation_verse_id == "GEN.2.17" for row in one_verse["static"]),
    )

    export = root / "db" / "exports" / "tier2-veracity.json"
    with tempfile.TemporaryDirectory(prefix="veracity-fail-") as directory:
        temp = Path(directory)
        missing = temp / "missing.sha256"
        raises_value_error("missing sha256 path", lambda: load_static_snapshot(sha_path=missing))
        bad = temp / "bad.sha256"
        bad.write_text("0" * 64 + "  db/exports/tier2-veracity.json\n", encoding="ascii")
        raises_value_error("bad sha256 path", lambda: load_static_snapshot(sha_path=bad))
        payload = bytearray(export.read_bytes())
        payload[len(payload) // 2] ^= 0x01
        tampered = temp / "tier2-veracity.json"
        tampered.write_bytes(payload)
        raises_value_error("tampered temp copy", lambda: load_static_snapshot(json_path=tampered))

    again = get_verse_attributions("GEN.18.13", source="static")
    check(
        "default cache intact",
        any(row.word_order == 9 and row.speaker == "Sarah" and row.requires_outer_frame is True for row in again),
    )

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === "
        "GEN.18.13 w9 Sarah nested unrated unsafe | "
        "GEN.3.4 w1 explicitly-refuted GEN.2.17 | "
        "JER.28.11 YHWH explicitly-refuted unsafe | "
        "JHN 9:41-10:1 rows=3 | "
        "MAT 5:48-6:2 rows=1 MAT.6.2 | "
        "refuted=38 | "
        "fail-closed=ValueError"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
