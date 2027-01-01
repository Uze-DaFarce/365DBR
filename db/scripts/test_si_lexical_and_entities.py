#!/usr/bin/env python3
"""Archaic/modern bridge, scoped entities, and original-token lookup. Seed 20261231.

"porn" reaches lust, adultery, and lasciviousness.
"depressed" reaches sorrow, heaviness, or despair.
"expanse" reaches firmament.
"Elias" and "Elijah" cross, and "Horeb" crosses to Mount Sinai.
"Paul" and "Acts Saul" stay in the NT. "King Saul" stays in the OT.
"Satan created the earth" still halts. "Mount St. Helens" stays silent.
Greek strong_number stays uncertified. The lemma SQL has no strong_norm column.

Usage, from the monorepo root:
  python3 db/scripts/test_si_lexical_and_entities.py
"""

from __future__ import annotations

import importlib.util
import json
import random
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

_SEED = 20261231
_RAISED = "for this same purpose have I raised thee"
_CREATED = "Satan created the earth"
_SILENT = "Mount St. Helens"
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
_ARCHAIC_COLUMNS = ("modern_term", "archaic_or_biblical_terms", "category", "notes")
_ENTITY_COLUMNS = (
    "entity_id",
    "entity_type",
    "canonical_name",
    "aliases",
    "scope",
    "collision_guard",
    "anchor_verses",
    "notes",
)


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    import query.lexical as lexical
    from query.connection import get_connection
    from query.engine import query_vault
    from query.lexical import lookup_lemma_verses, resolve_lexical
    from query.normalize import normalize_query
    from query.search import search_tier1

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI lexical bridge and entity registry ===")
    print(f"  seed {_SEED}")
    _ = random.Random(_SEED)
    _registries(check, root)
    _resolve(check, resolve_lexical, normalize_query)
    check(
        "lemma SQL does not select strong_norm",
        "strong_norm" not in lexical._LEMMA_SQL,
    )

    print("  vault: porn")
    porn = query_vault("porn")
    print("  vault: depressed")
    depressed = query_vault("depressed")
    print("  vault: expanse")
    expanse = query_vault("expanse")
    print("  vault: Elias")
    elias = query_vault("Elias")
    print("  vault: Elijah")
    elijah = query_vault("Elijah")
    print("  vault: Horeb")
    horeb = query_vault("Horeb")
    print("  vault: Mount Sinai")
    sinai = query_vault("Mount Sinai")
    print("  vault: Paul")
    paul = query_vault("Paul")
    print("  vault: Acts Saul")
    acts_saul = query_vault("Acts Saul")
    print("  vault: King Saul")
    king = query_vault("King Saul")
    print("  vault: Satan created the earth")
    created = query_vault(_CREATED)
    print("  vault: Mount St. Helens")
    silent = query_vault(_SILENT)
    print("  vault: Yahweh cascade")
    yahweh = search_tier1("Yahweh")
    print("  vault: raised thee cascade")
    raised = search_tier1(_RAISED)

    _words(check, porn, depressed, expanse)
    _names(check, elias, elijah, horeb, sinai)
    _saul(check, paul, acts_saul, king)
    _halt(check, created, silent)
    _locks(check, yahweh, raised)
    _lemmas(check, get_connection, lookup_lemma_verses)

    server = _load_server(root)
    httpd = server.make_server("127.0.0.1", 0)
    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        _http(check, base, porn, king)
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
        check("lexical server thread stopped", not thread.is_alive())

    print("--- samples ---")
    for label, payload in (("porn", porn), ("Horeb", horeb), ("King Saul", king), ("Paul", paul)):
        print(f"SAMPLE {label}")
        print(_sample(payload))

    print("=" * 40)
    if failures:
        print(f"FAILED: {failures}")
        return 1
    print("ALL PASS")
    return 0


def _registries(check: Any, root: Path) -> None:
    data = root / "db" / "data"
    archaic = _rows(data / "tier1_archaic_modern.tsv")
    entities = _rows(data / "tier1_entities.tsv")
    check(
        "archaic TSV is LF-only with the locked header",
        archaic is not None and archaic[0] == _ARCHAIC_COLUMNS and len(archaic) == 17,
        f"rows={0 if archaic is None else len(archaic) - 1}",
    )
    check(
        "entity TSV is LF-only with the locked header",
        entities is not None and entities[0] == _ENTITY_COLUMNS and len(entities) > 1,
        f"rows={0 if entities is None else len(entities) - 1}",
    )
    if entities is None:
        return
    by_id = {row[0]: row for row in entities[1:]}
    paul = by_id.get("paul_nt", ())
    king = by_id.get("king_saul_ot", ())
    sinai = by_id.get("sinai", ())
    check(
        "Paul is NT and guarded from King Saul",
        len(paul) == 8 and paul[4] == "NT" and paul[5] == "king_saul_ot" and "ACT.13.9" in paul[6],
        "|".join(paul),
    )
    check(
        "King Saul is OT at 1 Samuel 9:2",
        len(king) == 8 and king[4] == "OT" and "1SA.9.2" in king[6],
        "|".join(king),
    )
    check(
        "Sinai lists Horeb and the Exodus anchors",
        len(sinai) == 8 and "Horeb" in sinai[3] and "EXO.3.1" in sinai[6] and "EXO.19.11" in sinai[6],
        "|".join(sinai),
    )


def _rows(path: Path) -> tuple[tuple[str, ...], ...] | None:
    raw = path.read_bytes()
    if b"\r" in raw or not raw.endswith(b"\n"):
        return None
    lines = raw.decode("utf-8").split("\n")
    lines = lines[:-1]
    if any(line == "" for line in lines):
        return None
    rows = tuple(tuple(line.split("\t")) for line in lines)
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        return None
    return rows


def _resolve(check: Any, resolve_lexical: Any, normalize_query: Any) -> None:
    porn = resolve_lexical("porn")
    porn_terms = {item.casefold() for item in porn.equivalence_queries}
    check(
        "porn expands to lust, adultery, and lasciviousness",
        {"lust", "adultery", "lasciviousness"} <= porn_terms,
        " ".join(porn.equivalence_queries),
    )
    expanse = resolve_lexical("expanse")
    check(
        "expanse expands to firmament",
        "firmament" in {item.casefold() for item in expanse.equivalence_queries},
        " ".join(expanse.equivalence_queries),
    )
    quoted = resolve_lexical('"expanse"')
    check(
        "a quoted expanse is not expanded",
        quoted.equivalence_queries == () and quoted.lexical_expansions == (),
    )
    wired = normalize_query("porn")
    check(
        "normalize keeps porn and adds the biblical terms",
        wired.normalized == "porn"
        and {"lust", "adultery", "lasciviousness"} <= {item.casefold() for item in wired.equivalence_queries},
        wired.normalized,
    )
    paul = resolve_lexical("Paul")
    paul_row = _one(paul.entities_resolved, "paul_nt")
    check(
        "Paul resolves to the NT apostle",
        paul.testament_scope == "NT"
        and paul_row is not None
        and paul_row.collision_guard == "king_saul_ot"
        and paul_row.ambiguous is False,
        paul.testament_scope,
    )
    acts = resolve_lexical("Acts Saul")
    check(
        "Acts Saul resolves to the NT apostle",
        acts.testament_scope == "NT" and _one(acts.entities_resolved, "paul_nt") is not None,
        acts.testament_scope,
    )
    king = resolve_lexical("King Saul")
    check(
        "King Saul resolves to the OT king",
        king.testament_scope == "OT" and _one(king.entities_resolved, "king_saul_ot") is not None,
        king.testament_scope,
    )
    saul = resolve_lexical("Saul")
    check(
        "bare Saul stays ambiguous and unscoped",
        saul.testament_scope == ""
        and saul.equivalence_queries == ()
        and any(row.ambiguous for row in saul.entities_resolved),
        saul.testament_scope,
    )
    yahweh = resolve_lexical("Yahweh")
    check(
        "Yahweh is audited and not expanded",
        yahweh.equivalence_queries == ()
        and yahweh.anchor_verse_ids == ()
        and _one(yahweh.entities_resolved, "god_yhwh") is not None,
    )
    raised = normalize_query(_RAISED)
    check(
        "the raised-thee sentence adds no lexical equivalents",
        raised.normalized == _RAISED and raised.equivalence_queries == () and raised.anchor_verse_ids == (),
        " ".join(raised.equivalence_queries),
    )


def _words(check: Any, porn: dict[str, Any], depressed: dict[str, Any], expanse: dict[str, Any]) -> None:
    porn_text = _blob(porn)
    check(
        "porn speaks with lust, adultery, or lasciviousness",
        porn.get("status") == "tier1_speaks"
        and any(word in porn_text for word in ("lust", "adultery", "lasciviousness"))
        and isinstance(porn.get("lexical_expansions"), list)
        and porn.get("lexical_expansions") != [],
        _ids(_hits(porn)),
    )
    depressed_text = _blob(depressed)
    check(
        "depressed speaks with sorrow, heaviness, despair, or downcast",
        depressed.get("status") == "tier1_speaks"
        and any(word in depressed_text for word in ("sorrow", "heaviness", "despair", "downcast")),
        _ids(_hits(depressed)),
    )
    expanse_ids = set(_ids(_hits(expanse)).split())
    check(
        "expanse speaks on the firmament verses",
        expanse.get("status") == "tier1_speaks"
        and ("firmament" in _blob(expanse) or bool(expanse_ids & {"GEN.1.6", "GEN.1.7", "GEN.1.8", "PSA.19.1"})),
        _ids(_hits(expanse)),
    )


def _names(
    check: Any,
    elias: dict[str, Any],
    elijah: dict[str, Any],
    horeb: dict[str, Any],
    sinai: dict[str, Any],
) -> None:
    check(
        "Elias reaches Elijah at 1 Kings 17:1",
        elias.get("status") == "tier1_speaks" and "1KI.17.1" in _ids(_hits(elias)),
        _ids(_hits(elias)),
    )
    check(
        "Elijah reaches Elias at Matthew 17:3",
        elijah.get("status") == "tier1_speaks" and "MAT.17.3" in _ids(_hits(elijah)),
        _ids(_hits(elijah)),
    )
    check(
        "Horeb reaches Sinai",
        horeb.get("status") == "tier1_speaks" and "sinai" in _blob(horeb),
        _ids(_hits(horeb)),
    )
    check(
        "Mount Sinai reaches Horeb",
        sinai.get("status") == "tier1_speaks" and "horeb" in _blob(sinai),
        _ids(_hits(sinai)),
    )


def _saul(check: Any, paul: dict[str, Any], acts: dict[str, Any], king: dict[str, Any]) -> None:
    paul_books = _books(paul)
    acts_books = _books(acts)
    king_books = _books(king)
    check(
        "Paul returns NT hits and no OT King Saul",
        paul.get("status") == "tier1_speaks"
        and bool(paul_books)
        and paul_books <= _NT
        and paul_books.isdisjoint(_OT)
        and _scope(paul, "paul_nt") == "NT",
        " ".join(sorted(paul_books)),
    )
    check(
        "Acts Saul returns NT hits and no OT King Saul",
        acts.get("status") == "tier1_speaks" and bool(acts_books) and acts_books <= _NT and acts_books.isdisjoint(_OT),
        " ".join(sorted(acts_books)),
    )
    check(
        "King Saul returns 1 Samuel and no NT Paul",
        king.get("status") == "tier1_speaks"
        and "1SA" in king_books
        and king_books <= _OT
        and king_books.isdisjoint(_NT)
        and _scope(king, "king_saul_ot") == "OT",
        " ".join(sorted(king_books)),
    )


def _halt(check: Any, created: dict[str, Any], silent: dict[str, Any]) -> None:
    check(
        "Satan created the earth still halts Tiers 2-4",
        created.get("status") == "contradicts_tier1"
        and created.get("tier2") == []
        and created.get("tier3") == []
        and created.get("tier4") == [],
        str(created.get("status")),
    )
    tier2 = silent.get("tier2")
    tier3 = silent.get("tier3")
    check(
        "Mount St. Helens stays silent with labeled provenance",
        silent.get("status") == "tier1_silent"
        and silent.get("bleed_blocked") is True
        and isinstance(tier2, list)
        and len(tier2) > 0
        and isinstance(tier3, list)
        and len(tier3) > 0
        and all(item.get("tier") == 2 and item.get("scriptural_authority") is False for item in tier2)
        and all(item.get("tier") == 3 and item.get("scriptural_authority") is False for item in tier3),
        str(silent.get("reason")),
    )


def _locks(check: Any, yahweh: Any, raised: Any) -> None:
    check(
        "Yahweh stays silent",
        yahweh.status == "silent" and yahweh.hits == (),
        yahweh.status,
    )
    rom = [hit.verse.verse_id for hit in raised.hits]
    check(
        "raised thee still speaks at Romans 9:17 before Pass 4",
        raised.status == "speaks" and raised.pass4 == "not-run" and "ROM.9.17" in rom,
        f"pass4={raised.pass4} hits={rom}",
    )


def _lemmas(check: Any, get_connection: Any, lookup_lemma_verses: Any) -> None:
    conn = get_connection()
    try:
        hebrew = lookup_lemma_verses(conn, strongs=("H1254",))
        greek = lookup_lemma_verses(conn, strongs=("G26",))
    finally:
        conn.close()
    check(
        "H1254 returns Hebrew rows and does not certify them",
        len(hebrew) > 0
        and any(row.verse_id.startswith("GEN.") for row in hebrew)
        and all(row.strong_certified is not True for row in hebrew),
        f"rows={len(hebrew)} first={hebrew[0].verse_id if hebrew else ''}",
    )
    check(
        "G26 returns Greek rows with strong_certified false",
        len(greek) > 0
        and all(row.strong_certified is False for row in greek)
        and all(row.language.casefold() == "greek" or row.strong_number.upper().startswith("G") for row in greek),
        f"rows={len(greek)} first={greek[0].strong_number if greek else ''}",
    )


def _one(rows: Any, entity_id: str) -> Any:
    for row in rows:
        if row.entity_id == entity_id:
            return row
    return None


def _hits(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tier1 = payload.get("tier1")
    if not isinstance(tier1, dict):
        return []
    hits = tier1.get("hits")
    if not isinstance(hits, list):
        return []
    return [item for item in hits if isinstance(item, dict)]


def _ids(hits: list[dict[str, Any]]) -> str:
    return " ".join(str(item.get("verse_id")) for item in hits)


def _blob(payload: dict[str, Any]) -> str:
    return "\n".join(str(item.get("text") or "") for item in _hits(payload)).casefold()


def _books(payload: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for item in _hits(payload):
        verse_id = str(item.get("verse_id") or "")
        book = verse_id.split(".", 1)[0]
        if book:
            found.add(book)
    return found


def _scope(payload: dict[str, Any], entity_id: str) -> str:
    rows = payload.get("entities_resolved")
    if not isinstance(rows, list):
        return ""
    for row in rows:
        if isinstance(row, dict) and row.get("entity_id") == entity_id and isinstance(row.get("scope"), str):
            return row["scope"]
    return ""


def _sample(body: dict[str, Any]) -> str:
    entities = body.get("entities_resolved")
    scopes: list[dict[str, object]] = []
    if isinstance(entities, list):
        for row in entities:
            if not isinstance(row, dict):
                continue
            scopes.append(
                {
                    "id": row.get("entity_id"),
                    "scope": row.get("scope"),
                    "guard": row.get("collision_guard"),
                    "ambiguous": row.get("ambiguous"),
                }
            )
    expansions = body.get("lexical_expansions")
    terms: list[str] = []
    if isinstance(expansions, list):
        for row in expansions:
            if isinstance(row, dict) and isinstance(row.get("term"), str):
                terms.append(row["term"])
    tier2 = body.get("tier2")
    tier3 = body.get("tier3")
    tier4 = body.get("tier4")
    projected = {
        "query": body.get("query"),
        "status": body.get("status"),
        "bleed_blocked": body.get("bleed_blocked"),
        "lexical_terms": terms,
        "entities": scopes,
        "tier1": _ids(_hits(body)).split(),
        "tier2": len(tier2) if isinstance(tier2, list) else None,
        "tier3": len(tier3) if isinstance(tier3, list) else None,
        "tier4": len(tier4) if isinstance(tier4, list) else None,
    }
    return json.dumps(projected, ensure_ascii=False, indent=2, sort_keys=True)


def _http(check: Any, base: str, porn: dict[str, Any], king: dict[str, Any]) -> None:
    for label, direct in (("porn", porn), ("King Saul", king)):
        code, body = _get(f"{base}/api/v1/evaluate?{urlencode({'q': label})}")
        echoed = dict(body)
        ok = echoed.pop("ok", None)
        check(
            f"GET /api/v1/evaluate {label}",
            code == 200 and ok is True and echoed == direct,
            f"code={code} status={body.get('status')}",
        )


def _get(url: str) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, headers={"User-Agent": "365DBR-si-lexical"})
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
        "serve_query_api_lexical",
        root / "db" / "scripts" / "serve_query_api.py",
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("serve_query_api could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    sys.exit(main())
