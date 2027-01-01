#!/usr/bin/env python3
"""Parser, query mode, and silence-versus-halt flow. Date seed 20261231.

Operators parse and execute. Tier 1 silence returns labeled provenance.
A Tier 1 refutation halts Tiers 2, 3, and 4.

Usage, from the monorepo root:
  python3 db/scripts/test_si_parser_and_flow.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_SEED = 20261231
_NT = frozenset(
    {
        "MAT",
        "MRK",
        "LUK",
        "JHN",
        "ACT",
        "ROM",
        "1CO",
        "2CO",
        "GAL",
        "EPH",
        "PHP",
        "COL",
        "1TH",
        "2TH",
        "1TI",
        "2TI",
        "TIT",
        "PHM",
        "HEB",
        "JAS",
        "1PE",
        "2PE",
        "1JN",
        "2JN",
        "3JN",
        "JUD",
        "REV",
    }
)
_GOSPELS = ("MAT", "MRK", "LUK", "JHN")


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import ParsedQuery, parse_query
    from query.connection import get_connection
    from query.engine import query_vault
    from query.parser import ParsedQuery as ParserParsedQuery
    from query.parser import parse_query as parser_parse

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI parser and flow ===")
    print(f"  seed {_SEED}")
    check("parse_query and ParsedQuery are exported", parse_query is parser_parse and ParsedQuery is ParserParsedQuery)
    _parse(check, parse_query)
    _execute(check, query_vault, get_connection)
    _flow(check, query_vault)
    print("=== samples ===")
    _print_sample("Mount St. Helens", query_vault("Mount St. Helens", limit_t1=3, limit_t2=2, limit_t3=2, limit_t4=2))
    _print_sample("book:mat-john +Jesus -saul", query_vault("book:mat-john +Jesus -saul", limit_t1=3, limit_t2=2, limit_t3=2))
    _print_sample("Satan created the earth", query_vault("Satan created the earth"))
    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _parse(check: Any, parse_query: Any) -> None:
    phrase = parse_query('"In the beginning"')
    check(
        "exact phrase stays intact",
        phrase.raw == '"In the beginning"'
        and phrase.phrases == ("In the beginning",)
        and phrase.query_mode == "lookup"
        and phrase.question_frame is None,
        str(phrase.summary()),
    )
    required = parse_query('+Jesus -saul -"old earth"')
    check(
        "required and excluded terms",
        required.required == ("Jesus",)
        and required.excluded == ("saul", "old earth")
        and "saul" not in required.search_text
        and "Jesus" in required.search_text,
        required.search_text,
    )
    grouped = parse_query("(lamps | oil) wedding")
    check("boolean OR and grouping", grouped.has_or and grouped.plain is False and "wedding" in grouped.expression_text())
    books = parse_query("book:mat-john")
    check("book range is Matthew through John", books.books == _GOSPELS, str(books.books))
    listed = parse_query("book:mat|mark book:Matthew")
    check("book abbreviation, name, and OR list", listed.books == ("MAT", "MRK"), str(listed.books))
    check("t:1 is Old Testament", parse_query("t:1 earth").testament == "OT")
    check("t:2 is New Testament", parse_query("t:2 earth").testament == "NT")
    tiers = parse_query("tier:2-4 tier:1,3")
    check("tier list and range", set(tiers.tiers) == {1, 2, 3, 4}, str(tiers.tiers))
    speakers = parse_query("speaker:jesus -speaker:satan")
    check(
        "speaker include and exclude",
        speakers.speakers == ("jesus",) and speakers.excluded_speakers == ("satan",),
    )
    refs = parse_query("ref:gen.1.1 ref:gen.1.1-5 ref:jhn.8")
    check(
        "verse, range, and chapter refs",
        [ref.label() for ref in refs.refs] == ["GEN.1.1", "GEN.1.1-5", "JHN.8"],
    )
    tokens = parse_query("strongs:H1254 lemma:G26")
    check("strongs and lemma", tokens.strongs == ("H1254",) and tokens.lemmas == ("G26",))
    sites = parse_query("site:creation.com org:icr type:archaeology type:youtube")
    check(
        "site, org, and type",
        sites.sites == ("creation.com",)
        and sites.orgs == ("ICR",)
        and sites.types == ("archaeology", "youtube_transcript"),
    )
    assumptions = parse_query("assumption:uniformitarianism -assumption:uniformitarianism")
    check(
        "assumption include and exclude",
        assumptions.assumptions == ("uniformitarianism",)
        and assumptions.excluded_assumptions == ("uniformitarianism",),
    )
    check("Is Satan a liar is a question", _mode(parse_query, "Is Satan a liar") == ("question", "is"))
    check("Satan created the earth is an assertion", _mode(parse_query, "Satan created the earth") == ("assertion", None))
    check("Mt. Sinai is a lookup", _mode(parse_query, "Mt. Sinai") == ("lookup", None))
    check("dangling OR raises ValueError", _raises(parse_query, "lamps OR"))


def _execute(check: Any, query_vault: Any, get_connection: Any) -> None:
    phrase = query_vault('"In the beginning"', limit_t1=5)
    hits = _hits(phrase)
    check(
        '"In the beginning" matches the phrase',
        phrase.get("status") == "tier1_speaks"
        and any("in the beginning" in str(hit.get("text", "")).casefold() for hit in hits),
        f"status={phrase.get('status')} hits={len(hits)}",
    )
    signed = query_vault("+Jesus -saul", limit_t1=5)
    signed_hits = _hits(signed)
    check(
        "+Jesus -saul keeps Jesus and drops Saul",
        len(signed_hits) > 0
        and all("jesus" in str(hit.get("text", "")).casefold() for hit in signed_hits)
        and all("saul" not in str(hit.get("text", "")).casefold() for hit in signed_hits),
        f"hits={len(signed_hits)}",
    )
    gospels = query_vault("book:mat-john +Jesus -saul", limit_t1=5)
    gospel_hits = _hits(gospels)
    check(
        "book:mat-john +Jesus -saul stays in the Gospels",
        gospels.get("parsed_query", {}).get("query_mode") == "lookup"
        and len(gospel_hits) > 0
        and all(_code(hit) in _GOSPELS for hit in gospel_hits)
        and all("jesus" in str(hit.get("text", "")).casefold() for hit in gospel_hits)
        and all("saul" not in str(hit.get("text", "")).casefold() for hit in gospel_hits),
        f"ids={[_code(hit) for hit in gospel_hits]}",
    )
    old = query_vault('t:1 "In the beginning"', limit_t1=20)
    new = query_vault('t:2 "In the beginning"', limit_t1=20)
    old_hits = _hits(old)
    new_hits = _hits(new)
    check(
        "t:1 and t:2 split the same phrase",
        len(old_hits) > 0
        and len(new_hits) > 0
        and all(_code(hit) not in _NT for hit in old_hits)
        and all(_code(hit) in _NT for hit in new_hits),
        f"ot={len(old_hits)} nt={len(new_hits)}",
    )
    jesus = query_vault("speaker:jesus", limit_t1=5)
    jesus_hits = _hits(jesus)
    check(
        "speaker:jesus returns Jesus speech",
        jesus.get("status") == "tier1_speaks"
        and len(jesus_hits) > 0
        and all(_has_speaker(hit, "jesus") for hit in jesus_hits),
        f"hits={len(jesus_hits)} first={jesus_hits[0].get('verse_id') if jesus_hits else None}",
    )
    strong = query_vault("strongs:H1254", limit_t1=5)
    strong_hits = _hits(strong)
    strong_ids = [str(hit.get("verse_id")) for hit in strong_hits]
    check(
        "strongs:H1254 returns verses that carry H1254",
        strong.get("status") == "tier1_speaks" and len(strong_ids) > 0 and _strong_hits(get_connection, strong_ids),
        f"ids={strong_ids}",
    )
    tier2_only = query_vault("tier:2 Mount St. Helens", limit_t2=5, limit_t3=5, limit_t4=5)
    check(
        "tier:2 keeps silence and returns only Tier 2",
        tier2_only.get("status") == "tier1_silent"
        and tier2_only.get("bleed_blocked") is True
        and _hits(tier2_only) == []
        and _labeled(tier2_only.get("tier2"), 2)
        and tier2_only.get("tier3") == []
        and tier2_only.get("tier4") == [],
        f"t2={len(tier2_only.get('tier2') or [])}",
    )
    icr = query_vault("org:icr", limit_t2=5, limit_t3=5, limit_t4=5)
    check(
        "org:icr browses Tier 3 when Tier 1 is silent",
        icr.get("status") == "tier1_silent"
        and icr.get("tier2") == []
        and _labeled(icr.get("tier3"), 3)
        and all(row.get("source_org") == "ICR" for row in icr.get("tier3") or []),
        f"t3={len(icr.get('tier3') or [])}",
    )
    plain = query_vault("coconino", limit_t2=5)
    excluded = query_vault("coconino -assumption:uniformitarianism", limit_t2=5)
    plain_rows = plain.get("tier2") if isinstance(plain.get("tier2"), list) else []
    check(
        "coconino -assumption:uniformitarianism removes the flagged rows",
        len(plain_rows) > 0
        and all("uniformitarianism" in row.get("assumptions_flagged", []) for row in plain_rows)
        and excluded.get("tier2") == [],
        f"plain={len(plain_rows)} excluded={len(excluded.get('tier2') or [])}",
    )


def _flow(check: Any, query_vault: Any) -> None:
    silent = query_vault("Mount St. Helens")
    tier2 = silent.get("tier2")
    tier3 = silent.get("tier3")
    check(
        "Mount St. Helens logs silence and returns provenance",
        silent.get("status") == "tier1_silent"
        and silent.get("bleed_blocked") is True
        and silent.get("parsed_query", {}).get("query_mode") == "lookup"
        and _labeled(tier2, 2)
        and _labeled(tier3, 3)
        and isinstance(silent.get("tier4"), list),
        str(silent.get("reason")),
    )
    halted = query_vault("Satan created the earth")
    check(
        "Satan created the earth halts Tiers 2, 3, and 4",
        halted.get("status") == "contradicts_tier1"
        and halted.get("bleed_blocked") is True
        and halted.get("tier2") == []
        and halted.get("tier3") == []
        and halted.get("tier4") == []
        and halted.get("parsed_query", {}).get("query_mode") == "assertion"
        and _enforcement(halted) == "refuted_by_tier1_halted",
        str(halted.get("reason")),
    )
    question = query_vault("Is Satan a liar", limit_t1=5)
    check(
        "Is Satan a liar keeps question mode",
        question.get("parsed_query", {}).get("query_mode") == "question"
        and question.get("parsed_query", {}).get("question_frame") == "is"
        and question.get("normalized_query") == "Satan a liar"
        and _check_mode(question) == "question",
    )


def _print_sample(label: str, payload: dict[str, Any]) -> None:
    tier2 = _dict_rows(payload.get("tier2"))
    tier3 = _dict_rows(payload.get("tier3"))
    tier4 = _dict_rows(payload.get("tier4"))
    refs = _dict_rows(payload.get("refuting_verses"))
    sample = {
        "query": payload.get("query"),
        "status": payload.get("status"),
        "bleed_blocked": payload.get("bleed_blocked"),
        "reason": payload.get("reason"),
        "normalized_query": payload.get("normalized_query"),
        "parsed_query": payload.get("parsed_query"),
        "tier_counts": {
            "tier1": len(_hits(payload)),
            "tier2": len(tier2),
            "tier3": len(tier3),
            "tier4": len(tier4),
        },
        "tier2_provenance": [_prov(row) for row in tier2[:2]],
        "tier3_provenance": [_prov(row) for row in tier3[:2]],
        "tier4_provenance": [_prov(row) for row in tier4[:2]],
        "refuting_verses": [row.get("verse_id") for row in refs],
        "check6": _enforcement(payload),
        "check7_mode": _check_mode(payload),
    }
    print(f"SAMPLE {label}")
    print(json.dumps(sample, ensure_ascii=False, indent=2, sort_keys=True))


def _dict_rows(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _prov(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "tier": row.get("tier"),
        "provenance": row.get("provenance"),
        "scriptural_authority": row.get("scriptural_authority"),
        "slug": row.get("slug"),
        "source_org": row.get("source_org"),
        "primary_source": row.get("primary_source"),
    }


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _code(hit: dict[str, Any]) -> str:
    verse_id = str(hit.get("verse_id") or "")
    return verse_id.split(".", 1)[0]


def _has_speaker(hit: dict[str, Any], name: str) -> bool:
    speakers = hit.get("speakers")
    if not isinstance(speakers, list):
        return False
    return any(isinstance(row, dict) and str(row.get("speaker", "")).casefold() == name for row in speakers)


def _labeled(rows: object, tier: int) -> bool:
    if not isinstance(rows, list) or not rows:
        return False
    return all(
        isinstance(row, dict)
        and row.get("tier") == tier
        and row.get("provenance") == f"tier{tier}"
        and row.get("scriptural_authority") is False
        for row in rows
    )


def _strong_hits(get_connection: Any, verse_ids: list[str]) -> bool:
    conn = get_connection()
    try:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT v.id
                FROM verses v
                WHERE v.id = ANY(%s)
                  AND EXISTS (
                    SELECT 1
                    FROM original_tokens ot
                    LEFT JOIN strongs_lexicon lex
                      ON upper(lex.extended_strong) = upper(coalesce(ot.strong_number, ''))
                      OR upper(lex.base_strong) = upper(coalesce(ot.strong_number, ''))
                    WHERE ot.verse_id = v.id
                      AND (
                        upper(coalesce(ot.strong_number, '')) = 'H1254'
                        OR upper(coalesce(lex.base_strong, '')) = 'H1254'
                        OR upper(coalesce(lex.extended_strong, '')) = 'H1254'
                      )
                  )
                """,
                (verse_ids,),
            )
            found = {row["id"] for row in cur.fetchall() if isinstance(row, dict)}
    finally:
        conn.close()
    return set(verse_ids) <= found


def _mode(parse_query: Any, text: str) -> tuple[str, str | None]:
    parsed = parse_query(text)
    return parsed.query_mode, parsed.question_frame


def _raises(parse_query: Any, text: str) -> bool:
    try:
        parse_query(text)
    except ValueError:
        return True
    return False


def _enforcement(payload: dict[str, Any]) -> str | None:
    report = payload.get("seven_checks")
    if not isinstance(report, dict):
        return None
    checks = report.get("checks")
    if not isinstance(checks, list):
        return None
    for item in checks:
        if isinstance(item, dict) and item.get("number") == 6:
            data = item.get("data")
            if isinstance(data, dict):
                value = data.get("enforcement")
                return value if isinstance(value, str) else None
    return None


def _check_mode(payload: dict[str, Any]) -> str | None:
    report = payload.get("seven_checks")
    if not isinstance(report, dict):
        return None
    checks = report.get("checks")
    if not isinstance(checks, list):
        return None
    for item in checks:
        if isinstance(item, dict) and item.get("number") == 7:
            data = item.get("data")
            if isinstance(data, dict):
                value = data.get("query_mode")
                return value if isinstance(value, str) else None
    return None


if __name__ == "__main__":
    sys.exit(main())
