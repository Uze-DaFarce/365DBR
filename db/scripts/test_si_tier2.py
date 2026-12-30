#!/usr/bin/env python3
"""Tier 2 Observable Reality. Date seeds 20261229 and 20261230.

Verse corroboration, phrase search, digest integrity, and the Bleed guard.
Tier 2 may sit beside a Tier 1 result that has spoken only when it is labeled
Tier 2. Promoted as Tier 1, or attached while Tier 1 is silent, it is blocked.
The 20261230 seed draws observational_science vectors from the ARJ batch
and, in a separate draw, Batch 2 archaeology, manuscript, and field rows.
Category and assumption counts are floors. Known slug sets are subsets.
Unanchored rows (empty corroborated_verses) must round-trip through
search_tier2, keep content_sha256, and stay blocked by Bleed.

Usage, from the monorepo root:
  python3 db/scripts/test_si_tier2.py
"""

from __future__ import annotations

import random
import subprocess
import sys
from pathlib import Path
from typing import Any, LiteralString


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import Tier2Record as exported_record
    from query import get_tier2_for_verses as exported_verses
    from query import search_tier2 as exported_search
    from query.connection import get_connection
    from query.logic_layers import LowerTierClaim, evaluate_si_response
    from query.search import search_tier1
    from query.tier2 import Tier2Record, get_tier2_for_verses, search_tier2, tier2_content_sha256

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI Tier 2 observable reality ===")
    check("search_tier2 is exported", exported_search is search_tier2)
    check("get_tier2_for_verses is exported", exported_verses is get_tier2_for_verses)
    check("Tier2Record is exported", exported_record is Tier2Record)

    loader = root / "db" / "scripts" / "load_tier2_observable_reality.py"
    first = _run_loader(loader, root)
    check("seed loader exits 0", first == 0, f"exit {first}")
    if first != 0:
        print("=" * 40)
        print(f"=== FAIL ({failures}) ===")
        return 1

    conn = get_connection()
    try:
        before = _snapshot(conn, get_tier2_for_verses)
        _lookups(check, conn, get_tier2_for_verses)
        _search(check, conn, search_tier2)
        _integrity(check, before, tier2_content_sha256)
        _assumptions(check, conn, before, get_tier2_for_verses, search_tier2, tier2_content_sha256)
        _unrelated(check, conn, get_tier2_for_verses)
        _disputed_hidden(check, conn, get_tier2_for_verses)
    finally:
        conn.close()

    second = _run_loader(loader, root)
    check("reload exits 0", second == 0, f"exit {second}")
    conn = get_connection()
    try:
        after = _snapshot(conn, get_tier2_for_verses)
    finally:
        conn.close()
    original = {row[1] for row in before}
    check(
        "reload keeps the original five ids and content_sha256",
        before == after and _ORIGINAL_FIVE <= original,
        str([(row[1], row[0], row[2][:12]) for row in after]),
    )

    speaking = search_tier1("comeliness shearers xylophone")
    silent = search_tier1("xyzzyplugh")
    isa = next((row for row in before if row[1] == "great-isaiah-scroll-1qisaa"), None)
    check("ISA.52.13 Tier 1 pass is the 20261229 weighted-or hit", _isa_speaks(speaking))
    if isa is not None:
        _bleed(check, speaking, silent, isa, evaluate_si_response, LowerTierClaim)
    _expanded_batch(
        check,
        get_connection,
        search_tier2,
        get_tier2_for_verses,
        search_tier1,
        evaluate_si_response,
        LowerTierClaim,
    )

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print(
        "=== PASS === ISA.52.13 Great Isaiah Scroll | LUK.3.1 Pilate Stone | "
        "2KI.18.1 Hezekiah bulla | House of David tier 2 | sha256 | "
        "silent Tier 2 blocked | 20261230 observational batch | 20261230 batch 2 | "
        "unanchored round-trip"
    )
    return 0


def _lookups(check: Any, conn: Any, get_tier2_for_verses: Any) -> None:
    expected = {
        "ISA.52.13": "great-isaiah-scroll-1qisaa",
        "LUK.3.1": "pilate-stone",
        "2KI.18.1": "hezekiah-royal-bulla",
    }
    for verse_id, slug in expected.items():
        rows = get_tier2_for_verses(conn, (verse_id,))
        ok = (
            len(rows) == 1
            and rows[0].slug == slug
            and rows[0].tier == 2
            and rows[0].verification_status == "verified"
            and rows[0].assumptions_flagged == ()
            and verse_id in rows[0].corroborated_verses
        )
        check(f"{verse_id} corroborates {slug}", ok, _brief(rows))
    both = get_tier2_for_verses(conn, ("ISA.52.13", "LUK.3.1", "ISA.52.13"))
    check(
        "overlap returns both records once",
        [row.slug for row in both] == ["great-isaiah-scroll-1qisaa", "pilate-stone"],
        _brief(both),
    )


def _search(check: Any, conn: Any, search_tier2: Any) -> None:
    rows = search_tier2(conn, "House of David")
    ok = (
        len(rows) == 1
        and rows[0].slug == "tel-dan-stele"
        and rows[0].tier == 2
        and rows[0].category == "archaeology"
        and rows[0].assumptions_flagged == ()
    )
    check('search "House of David" returns the Tel Dan Stele at tier 2', ok, _brief(rows))
    check("an unrelated phrase returns no Tier 2 row", search_tier2(conn, "xylophone quarry") == ())


def _integrity(check: Any, rows: tuple[tuple[int, str, str, Any], ...], digest: Any) -> None:
    ok = True
    detail = ""
    for record_id, slug, stored, record in rows:
        fresh = digest(
            slug=record.slug,
            category=record.category,
            title=record.title,
            summary=record.summary,
            date_discovered=record.date_discovered,
            historical_period=record.historical_period,
            location=record.location,
            primary_source=record.primary_source,
            corroborated_verses=record.corroborated_verses,
            verification_status=record.verification_status,
            assumptions_flagged=record.assumptions_flagged,
        )
        changed = digest(
            slug=record.slug,
            category=record.category,
            title=record.title + " x",
            summary=record.summary,
            date_discovered=record.date_discovered,
            historical_period=record.historical_period,
            location=record.location,
            primary_source=record.primary_source,
            corroborated_verses=record.corroborated_verses,
            verification_status=record.verification_status,
            assumptions_flagged=record.assumptions_flagged,
        )
        if fresh != stored or fresh == changed or len(fresh) != 64 or record_id != record.id:
            ok = False
            detail = slug
            break
    slugs = {row[1] for row in rows}
    check(
        "content_sha256 matches the stored rows and changes with the title",
        ok and _ORIGINAL_FIVE <= slugs,
        detail or str(tuple(row[1] for row in rows)),
    )


def _assumptions(
    check: Any,
    conn: Any,
    rows: tuple[tuple[int, str, str, Any], ...],
    get_tier2_for_verses: Any,
    search_tier2: Any,
    digest: Any,
) -> None:
    """The original five rows stay unflagged. A flagged row round-trips, then rolls back."""
    clean = {row[1]: row[3].assumptions_flagged for row in rows}
    check(
        "the original five rows return assumptions_flagged == []",
        all(clean.get(slug) == () for slug in _ORIGINAL_FIVE),
        str(tuple(clean.get(slug) for slug in _ORIGINAL_FIVE)),
    )
    flags = ("known_initial_conditions", "closed_system", "constant_decay_rate")
    slug = "assumptions-flag-round-trip"
    title = "Assumptions flag round trip"
    summary = "A rolled back row that flags modeling assumptions."
    fields = {
        "slug": slug,
        "category": "observational_science",
        "title": title,
        "summary": summary,
        "date_discovered": None,
        "historical_period": None,
        "location": None,
        "primary_source": "round-trip fixture",
        "corroborated_verses": ("ROM.9.17",),
        "verification_status": "verified",
    }
    flagged = digest(**fields, assumptions_flagged=flags)
    empty = digest(**fields, assumptions_flagged=())
    insert: LiteralString = """
        INSERT INTO tier2_observable_reality (
            slug,
            category,
            title,
            summary,
            date_discovered,
            historical_period,
            location,
            primary_source,
            corroborated_verses,
            verification_status,
            assumptions_flagged,
            content_sha256
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """

    class _Rollback(Exception):
        pass

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    insert,
                    (
                        slug,
                        fields["category"],
                        title,
                        summary,
                        None,
                        None,
                        None,
                        fields["primary_source"],
                        ["ROM.9.17"],
                        "verified",
                        list(flags),
                        flagged,
                    ),
                )
                inserted = cur.rowcount
            found = get_tier2_for_verses(conn, ("ROM.9.17",))
            searched = search_tier2(conn, title)
            row = next((item for item in found if item.slug == slug), None)
            searched_row = next((item for item in searched if item.slug == slug), None)
            check(
                "flagged assumptions round-trip and change content_sha256",
                inserted == 1
                and empty != flagged
                and len(flagged) == 64
                and row is not None
                and row.assumptions_flagged == flags
                and row.content_sha256 == flagged
                and searched_row is not None
                and searched_row.assumptions_flagged == flags
                and searched_row.content_sha256 == flagged,
                _brief(found),
            )
            raise _Rollback()
    except _Rollback:
        pass
    gone = get_tier2_for_verses(conn, ("ROM.9.17",))
    check("rollback removes the flagged assumptions row", gone == ())


def _unrelated(check: Any, conn: Any, get_tier2_for_verses: Any) -> None:
    check(
        "ROM.9.17 has no Tier 2 corroboration",
        get_tier2_for_verses(conn, ("ROM.9.17",)) == (),
    )
    check("an empty verse list returns nothing", get_tier2_for_verses(conn, ()) == ())


def _disputed_hidden(check: Any, conn: Any, get_tier2_for_verses: Any) -> None:
    class _Rollback(Exception):
        pass

    hide: LiteralString = """
        UPDATE tier2_observable_reality
        SET verification_status = 'disputed'
        WHERE slug = %s
    """
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(hide, ("pilate-stone",))
                changed = cur.rowcount
            hidden = get_tier2_for_verses(conn, ("LUK.3.1",))
            check("a disputed Pilate Stone is not returned", changed == 1 and hidden == ())
            raise _Rollback()
    except _Rollback:
        pass
    restored = get_tier2_for_verses(conn, ("LUK.3.1",))
    check(
        "rollback leaves the Pilate Stone verified",
        len(restored) == 1 and restored[0].slug == "pilate-stone" and restored[0].verification_status == "verified",
        _brief(restored),
    )


def _bleed(check: Any, speaking: Any, silent: Any, isa: tuple[int, str, str, Any], evaluate: Any, claim_type: Any) -> None:
    record = isa[3]
    labeled = claim_type(tier=record.tier, text=record.summary, presented_as="tier2")
    beside = evaluate(speaking, lower_tier_claims=(labeled,))
    check(
        "labeled Tier 2 corroborates an approved Tier 1 result",
        beside.verdict == "approved"
        and beside.foundation == "speaks"
        and beside.violations == ()
        and beside.payload.corroboration == (labeled,)
        and beside.payload.lower_tiers == "closed"
        and beside.payload.tier1.status == "speaks"
        and "1QIsa" not in repr(beside.payload.tier1),
        _codes(beside),
    )
    promoted = claim_type(tier=2, text=record.title, presented_as="tier1")
    blocked = evaluate(speaking, lower_tier_claims=(promoted,))
    check(
        "Tier 2 promoted as Tier 1 is blocked",
        blocked.verdict == "blocked"
        and blocked.payload.corroboration == ()
        and blocked.payload.lower_tiers == "closed"
        and any(item.code == "bleed.tier_promotion" for item in blocked.violations)
        and "1QIsa" not in repr(blocked.payload),
        _codes(blocked),
    )
    as_scripture = claim_type(tier=2, text=record.title, presented_as="tier1")
    silent_block = evaluate(silent, lower_tier_claims=(as_scripture,))
    check(
        "Tier 2 attached to silent Tier 1 as a Scriptural answer is blocked",
        silent_block.verdict == "blocked"
        and silent_block.foundation == "silent"
        and silent_block.payload.tier1.hits == ()
        and silent_block.payload.corroboration == ()
        and silent_block.payload.lower_tiers == "closed"
        and any(item.layer == "bleed" and item.code == "bleed.silence_promotion" for item in silent_block.violations)
        and record.title not in repr(silent_block.payload),
        _codes(silent_block),
    )
    labeled_silent = claim_type(tier=2, text=record.summary, presented_as="tier2")
    still = evaluate(silent, lower_tier_claims=(labeled_silent,))
    check(
        "labeled Tier 2 does not answer a silent Tier 1 search",
        still.verdict == "blocked"
        and still.foundation == "silent"
        and still.payload.corroboration == ()
        and any(item.code == "bleed.silence_promotion" for item in still.violations)
        and "Qumran" not in repr(still.payload),
        _codes(still),
    )


# Phrase, slug, and one assumption flag. random.Random(20261230).sample draws five.
_OBSERVATIONAL_VECTORS: tuple[tuple[str, str, str], ...] = (
    ("Carbon Canyon fold", "carbon-canyon-fold", "uniformitarianism"),
    ("Matkatamiba fold", "matkatamiba-fold", "uniformitarianism"),
    ("Whitmore Helipad", "whitmore-helipad-fold", "uniformitarianism"),
    ("dolomite ooids", "coconino-sandstone-petrology", "uniformitarianism"),
    ("fossil ammonite", "redding-ammonite-wood-radiocarbon", "constant_decay_rate"),
    ("Canyon Diablo", "upb-common-pb", "known_initial_conditions"),
    ("Tuolumne", "po-radiohalos-tuolumne", "constant_decay_rate"),
    ("Vishnu Schist", "po-radiohalos-grand-canyon-schist", "constant_decay_rate"),
    ("Thunderhead Sandstone", "po-radiohalos-thunderhead", "constant_decay_rate"),
    ("Nebraska Sandhills", "beach-dune-quartz-feldspar-rounding", "uniformitarianism"),
)
_SEEDED_SLUGS = (
    "coconino-sandstone-petrology",
    "po-radiohalos-thunderhead",
    "beach-dune-quartz-feldspar-rounding",
    "upb-common-pb",
    "matkatamiba-fold",
)
# Phrase, slug, and category. random.Random(20261230).sample draws all five.
_BATCH2_VECTORS: tuple[tuple[str, str, str], ...] = (
    ("Ketef Hinnom", "ketef-hinnom-silver-scrolls", "archaeology"),
    ("Siloam Inscription", "siloam-inscription", "archaeology"),
    ("P52", "rylands-papyrus-p52", "manuscript"),
    ("Mount St. Helens", "mount-st-helens-rapid-strata", "observational_science"),
    ("MOR 1125", "tyrannosaurus-mor-1125-soft-tissue", "observational_science"),
)
_BATCH2_SEEDED = (
    "siloam-inscription",
    "tyrannosaurus-mor-1125-soft-tissue",
    "rylands-papyrus-p52",
    "ketef-hinnom-silver-scrolls",
    "mount-st-helens-rapid-strata",
)
_CATEGORY_FLOORS = {
    "archaeology": 21,
    "historical_record": 2,
    "manuscript": 7,
    "observational_science": 30,
}
_FLAG_FLOORS = {
    "alignment_parameters": 4,
    "closed_system": 11,
    "constant_decay_rate": 10,
    "constant_mutation_rate": 4,
    "known_initial_conditions": 22,
    "mass_fractionation": 1,
    "uniformitarianism": 10,
}
_FLAG_SQL: LiteralString = """
SELECT slug
FROM tier2_observable_reality
WHERE verification_status = 'verified'
  AND %s = ANY (assumptions_flagged)
ORDER BY slug
"""
_COUNT_SQL: LiteralString = """
SELECT category, count(*)::int AS n
FROM tier2_observable_reality
GROUP BY category
ORDER BY category
"""
_FLAG_COUNT_SQL: LiteralString = """
SELECT flag, count(*)::int AS n
FROM (
    SELECT unnest(assumptions_flagged) AS flag
    FROM tier2_observable_reality
) AS flagged
GROUP BY flag
ORDER BY flag
"""
_ANCHOR_SQL: LiteralString = """
SELECT
    count(*) FILTER (WHERE cardinality(corroborated_verses) = 0)::int AS unanchored,
    count(*) FILTER (WHERE cardinality(corroborated_verses) > 0)::int AS anchored,
    count(*)::int AS total
FROM tier2_observable_reality
"""
_DUP_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM (
    SELECT slug
    FROM tier2_observable_reality
    GROUP BY slug
    HAVING count(*) > 1
) AS duplicated
"""
_CR_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM tier2_observable_reality
WHERE position(chr(13) IN title) > 0
   OR position(chr(13) IN summary) > 0
   OR position(chr(13) IN primary_source) > 0
   OR position(chr(13) IN coalesce(location, '')) > 0
   OR position(chr(13) IN coalesce(historical_period, '')) > 0
   OR position(chr(13) IN coalesce(date_discovered, '')) > 0
"""
_BAD_VERSE_SQL: LiteralString = """
SELECT count(*)::int AS n
FROM (
    SELECT unnest(corroborated_verses) AS verse_id
    FROM tier2_observable_reality
) AS listed
LEFT JOIN verses AS v ON v.id = listed.verse_id
WHERE v.id IS NULL OR listed.verse_id !~ %s
"""
_UNANCHORED_SQL: LiteralString = """
SELECT slug, title
FROM tier2_observable_reality
WHERE verification_status = 'verified'
  AND cardinality(corroborated_verses) = 0
  AND length(title) >= 12
ORDER BY length(title) DESC, slug ASC
LIMIT 12
"""
_VERSE_ID_PATTERN = r"^[0-9A-Z]{2,4}\.[0-9]+\.[0-9]+$"


def _seeded_observational_vectors() -> tuple[tuple[str, str, str], ...]:
    """Five observational queries in the 20261230 sample order."""
    rng = random.Random(20261230)
    return tuple(rng.sample(_OBSERVATIONAL_VECTORS, 5))


def _seeded_batch2_vectors() -> tuple[tuple[str, str, str], ...]:
    """All five Batch 2 queries, in the 20261230 sample order."""
    rng = random.Random(20261230)
    return tuple(rng.sample(_BATCH2_VECTORS, 5))


def _expanded_batch(
    check: Any,
    connect: Any,
    search_tier2: Any,
    get_tier2_for_verses: Any,
    search_tier1: Any,
    evaluate: Any,
    claim_type: Any,
) -> None:
    """Real observational hits, assumption filters, and Bleed on the ARJ batch."""
    picked = _seeded_observational_vectors()
    check(
        "20261230 seed draws five observational vectors",
        tuple(item[1] for item in picked) == _SEEDED_SLUGS,
        str(tuple(item[1] for item in picked)),
    )
    conn = connect()
    try:
        for phrase, slug, flag in picked:
            rows = search_tier2(conn, phrase, limit=10)
            flagged = tuple(row for row in rows if flag in row.assumptions_flagged)
            check(
                f'search "{phrase}" hits {slug} as observational science',
                len(rows) == 1
                and rows[0].slug == slug
                and rows[0].tier == 2
                and rows[0].category == "observational_science"
                and rows[0].verification_status == "verified"
                and flag in rows[0].assumptions_flagged
                and flagged == rows,
                _brief(rows),
            )
        _flag_filter(check, conn, search_tier2)
        _batch_counts(check, conn)
        folds = get_tier2_for_verses(conn, ("GEN.7.19",))
        fold_slugs = {row.slug for row in folds}
        check(
            "GEN.7.19 returns the Grand Canyon folds with uniformitarianism flagged",
            {"carbon-canyon-fold", "matkatamiba-fold", "monument-fold", "whitmore-helipad-fold"} <= fold_slugs
            and all(
                "uniformitarianism" in row.assumptions_flagged
                for row in folds
                if row.slug in {"carbon-canyon-fold", "matkatamiba-fold", "monument-fold", "whitmore-helipad-fold"}
            ),
            _brief(folds),
        )
        carbon = next((row for row in folds if row.slug == "carbon-canyon-fold"), None)
        if carbon is not None:
            _observational_bleed(check, search_tier1, evaluate, claim_type, carbon)
        _batch2_hits(check, conn, search_tier2)
    finally:
        conn.close()
    _unanchored_batch(check, connect, search_tier2, search_tier1, evaluate, claim_type)


def _batch2_hits(check: Any, conn: Any, search_tier2: Any) -> None:
    """Batch 2 museum, manuscript, and field rows. Extra later hits may remain."""
    picked = _seeded_batch2_vectors()
    check(
        "20261230 seed draws the five Batch 2 vectors",
        tuple(item[1] for item in picked) == _BATCH2_SEEDED,
        str(tuple(item[1] for item in picked)),
    )
    required_flags = {
        "mount-st-helens-rapid-strata": frozenset({"uniformitarianism"}),
        "tyrannosaurus-mor-1125-soft-tissue": frozenset({"uniformitarianism", "known_initial_conditions"}),
    }
    for phrase, slug, category in picked:
        rows = search_tier2(conn, phrase, limit=20)
        hit = next((row for row in rows if row.slug == slug), None)
        flags_ok = hit is not None and required_flags.get(slug, frozenset()) <= set(hit.assumptions_flagged)
        if slug not in required_flags and hit is not None:
            flags_ok = hit.assumptions_flagged == ()
        check(
            f'Batch 2 search "{phrase}" hits {slug}',
            hit is not None
            and hit.tier == 2
            and hit.category == category
            and hit.verification_status == "verified"
            and flags_ok,
            _brief(rows),
        )
    siloam = {row.slug for row in search_tier2(conn, "Siloam", limit=20)}
    check(
        "Siloam hits the inscription and the pool",
        {"siloam-inscription", "pool-of-siloam"} <= siloam,
        str(sorted(siloam)),
    )
    helens = search_tier2(conn, "Mount St. Helens", limit=20)
    by_slug = {row.slug: row for row in helens}
    rapid = by_slug.get("mount-st-helens-rapid-strata")
    dacite = by_slug.get("mount-st-helens-dacite-k-ar")
    check(
        "Mount St. Helens hits the rapid strata and the dacite ages",
        rapid is not None
        and dacite is not None
        and "uniformitarianism" in rapid.assumptions_flagged
        and {"known_initial_conditions", "closed_system"} <= set(dacite.assumptions_flagged),
        _brief(helens),
    )


def _flag_filter(check: Any, conn: Any, search_tier2: Any) -> None:
    """Parameterized flag filters, checked against phrase search."""
    uniform = _flag_slugs(conn, "uniformitarianism")
    alignment = _flag_slugs(conn, "alignment_parameters")
    mutation = _flag_slugs(conn, "constant_mutation_rate")
    decay = _flag_slugs(conn, "constant_decay_rate")
    original = {"tel-dan-stele", "pilate-stone", "hezekiah-royal-bulla", "great-isaiah-scroll-1qisaa", "cyrus-cylinder"}
    check(
        "uniformitarianism filter keeps the folds and excludes the original five",
        "carbon-canyon-fold" in uniform
        and "coconino-sandstone-petrology" in uniform
        and "blastn-18000-chimp-contigs" not in uniform
        and original.isdisjoint(uniform),
        str(uniform),
    )
    alignment_slugs = {
        "blastn-18000-chimp-contigs",
        "blastn-40000-chimp-sequences",
        "blastn-version-anomaly-nucmer-lastz",
        "chimp-human-chromosome-blastn",
    }
    check(
        "alignment_parameters filter includes the genome measurements",
        alignment_slugs <= set(alignment),
        str(alignment),
    )
    mutation_slugs = {
        "mtdna-americas-lineage-clock",
        "mtdna-whole-genome-mutation-rate",
        "y-chromosome-branch-growth",
        "y-chromosome-pedigree-mutation-rates",
    }
    check(
        "constant_mutation_rate filter includes the pedigree clocks",
        mutation_slugs <= set(mutation),
        str(mutation),
    )
    check(
        "constant_decay_rate filter includes the ammonite ages and excludes common Pb",
        "redding-ammonite-wood-radiocarbon" in decay and "upb-common-pb" not in decay,
        str(decay),
    )
    halo_hits = search_tier2(conn, "polonium radiohalos", limit=20)
    kept = {row.slug for row in halo_hits if "constant_decay_rate" in row.assumptions_flagged}
    hit_slugs = {row.slug for row in halo_hits}
    check(
        "polonium radiohalos search filters to decay-rate rows",
        len(halo_hits) >= 2 and kept == hit_slugs and "po-radiohalos-tuolumne" in kept,
        _brief(halo_hits),
    )


def _flag_slugs(conn: Any, flag: str) -> tuple[str, ...]:
    with conn.cursor() as cur:
        cur.execute(_FLAG_SQL, (flag,))
        fetched = cur.fetchall()
    slugs: list[str] = []
    for item in fetched:
        if not isinstance(item, dict):
            continue
        slug = item.get("slug")
        if isinstance(slug, str):
            slugs.append(slug)
    return tuple(slugs)


def _batch_counts(check: Any, conn: Any) -> None:
    with conn.cursor() as cur:
        cur.execute(_COUNT_SQL)
        categories = cur.fetchall()
        cur.execute(_FLAG_COUNT_SQL)
        flags = cur.fetchall()
    got = {str(row["category"]): int(row["n"]) for row in categories if isinstance(row, dict)}
    check(
        "Tier 2 category counts meet the Batch 2 floors",
        all(got.get(key, 0) >= floor for key, floor in _CATEGORY_FLOORS.items()),
        str(got),
    )
    got_flags = {str(row["flag"]): int(row["n"]) for row in flags if isinstance(row, dict)}
    check(
        "assumptions_flagged token counts meet the Batch 2 floors",
        all(got_flags.get(key, 0) >= floor for key, floor in _FLAG_FLOORS.items()),
        str(got_flags),
    )


def _observational_bleed(check: Any, search_tier1: Any, evaluate: Any, claim_type: Any, record: Any) -> None:
    speaking = search_tier1("comeliness shearers xylophone")
    silent = search_tier1("xyzzyplugh")
    labeled = claim_type(tier=record.tier, text=record.summary, presented_as="tier2")
    beside = evaluate(speaking, lower_tier_claims=(labeled,))
    check(
        "labeled Carbon Canyon fold corroborates an approved Tier 1 result",
        beside.verdict == "approved"
        and beside.foundation == "speaks"
        and beside.violations == ()
        and beside.payload.corroboration == (labeled,)
        and beside.payload.lower_tiers == "closed"
        and "Tapeats" in labeled.text,
        _codes(beside),
    )
    promoted = claim_type(tier=2, text=record.title, presented_as="tier1")
    blocked = evaluate(speaking, lower_tier_claims=(promoted,))
    check(
        "Carbon Canyon fold promoted as Tier 1 is blocked",
        blocked.verdict == "blocked"
        and blocked.payload.corroboration == ()
        and any(item.code == "bleed.tier_promotion" for item in blocked.violations)
        and "Carbon Canyon" not in repr(blocked.payload),
        _codes(blocked),
    )
    silent_claim = claim_type(tier=2, text=record.summary, presented_as="tier2")
    still = evaluate(silent, lower_tier_claims=(silent_claim,))
    check(
        "labeled observational science does not answer a silent Tier 1 search",
        still.verdict == "blocked"
        and still.foundation == "silent"
        and still.payload.corroboration == ()
        and any(item.code == "bleed.silence_promotion" for item in still.violations)
        and "Carbon Canyon" not in repr(still.payload)
        and "Tapeats" not in repr(still.payload),
        _codes(still),
    )


def _unanchored_batch(
    check: Any,
    connect: Any,
    search_tier2: Any,
    search_tier1: Any,
    evaluate: Any,
    claim_type: Any,
) -> None:
    """Empty corroborated_verses round-trips, and Bleed still blocks promotion."""
    from query.tier2 import tier2_content_sha256

    tsv_path = Path(__file__).resolve().parents[2] / "db" / "data" / "tier2_observable_reality.tsv"
    raw = tsv_path.read_bytes()
    slugs = [line.split("\t", 1)[0] for line in raw.decode("utf-8").split("\n")[1:] if line]
    check(
        "tier2 TSV is LF-only and has no duplicate slugs",
        b"\r" not in raw and raw.endswith(b"\n") and len(slugs) == len(set(slugs)) and len(slugs) >= 700,
        f"rows={len(slugs)} unique={len(set(slugs))}",
    )
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(_ANCHOR_SQL)
            anchor_row = _one_mapping(cur.fetchone())
            cur.execute(_DUP_SQL)
            dup_row = _one_mapping(cur.fetchone())
            cur.execute(_CR_SQL)
            cr_row = _one_mapping(cur.fetchone())
            cur.execute(_BAD_VERSE_SQL, (_VERSE_ID_PATTERN,))
            bad_row = _one_mapping(cur.fetchone())
            cur.execute(_UNANCHORED_SQL)
            candidates = cur.fetchall()
        unanchored = _int_field(anchor_row, "unanchored")
        anchored = _int_field(anchor_row, "anchored")
        total = _int_field(anchor_row, "total")
        check(
            "Tier 2 anchored and unanchored counts cover the harvested catalog",
            unanchored >= 393 and anchored >= 295 and total >= 700 and total == anchored + unanchored,
            f"anchored={anchored} unanchored={unanchored} total={total}",
        )
        check(
            "full Tier 2 table has no duplicate slugs, CR bytes, or invalid verse ids",
            _int_field(dup_row, "n") == 0 and _int_field(cr_row, "n") == 0 and _int_field(bad_row, "n") == 0,
            f"dups={dup_row} cr={cr_row} bad_verses={bad_row}",
        )
        found = None
        for item in candidates:
            mapping = _one_mapping(item)
            title = mapping.get("title")
            slug = mapping.get("slug")
            if not isinstance(title, str) or not isinstance(slug, str):
                continue
            rows = search_tier2(conn, title, limit=100)
            hit = next((row for row in rows if row.slug == slug), None)
            if hit is None:
                continue
            digest = tier2_content_sha256(
                slug=hit.slug,
                category=hit.category,
                title=hit.title,
                summary=hit.summary,
                date_discovered=hit.date_discovered,
                historical_period=hit.historical_period,
                location=hit.location,
                primary_source=hit.primary_source,
                corroborated_verses=hit.corroborated_verses,
                verification_status=hit.verification_status,
                assumptions_flagged=hit.assumptions_flagged,
            )
            if hit.corroborated_verses == () and hit.content_sha256 == digest and hit.tier == 2:
                found = hit
                break
        check(
            "an unanchored Tier 2 row round-trips through search_tier2",
            found is not None,
            _brief((found,)) if found is not None else "no candidate matched",
        )
        if found is not None:
            _unanchored_bleed(check, search_tier1, evaluate, claim_type, found)
    finally:
        conn.close()


def _unanchored_bleed(check: Any, search_tier1: Any, evaluate: Any, claim_type: Any, record: Any) -> None:
    speaking = search_tier1("comeliness shearers xylophone")
    silent = search_tier1("xyzzyplugh")
    promoted = claim_type(tier=2, text=record.title, presented_as="tier1")
    blocked = evaluate(speaking, lower_tier_claims=(promoted,))
    check(
        "unanchored Tier 2 promoted as Tier 1 is blocked",
        blocked.verdict == "blocked"
        and blocked.payload.corroboration == ()
        and any(item.code == "bleed.tier_promotion" for item in blocked.violations)
        and record.title not in repr(blocked.payload),
        _codes(blocked),
    )
    silent_claim = claim_type(tier=2, text=record.summary, presented_as="tier2")
    still = evaluate(silent, lower_tier_claims=(silent_claim,))
    check(
        "unanchored Tier 2 does not answer a silent Tier 1 search",
        still.verdict == "blocked"
        and still.foundation == "silent"
        and still.payload.corroboration == ()
        and any(item.code == "bleed.silence_promotion" for item in still.violations)
        and record.title not in repr(still.payload)
        and record.summary not in repr(still.payload),
        _codes(still),
    )


def _one_mapping(row: object) -> dict[str, object]:
    if not isinstance(row, dict):
        return {}
    return row


def _int_field(row: dict[str, object], key: str) -> int:
    value = row.get(key)
    if type(value) is int:
        return value
    return -1


def _isa_speaks(result: Any) -> bool:
    return (
        result.status == "speaks"
        and result.pass4 == "weighted-or"
        and any(hit.verse.verse_id == "ISA.52.13" and hit.pass_id == 4 for hit in result.hits)
    )


_ORIGINAL_FIVE = frozenset(
    {
        "cyrus-cylinder",
        "great-isaiah-scroll-1qisaa",
        "hezekiah-royal-bulla",
        "pilate-stone",
        "tel-dan-stele",
    }
)


def _snapshot(conn: Any, get_tier2_for_verses: Any) -> tuple[tuple[int, str, str, Any], ...]:
    verse_ids = ("2SA.7.16", "1KI.15.20", "LUK.3.1", "MAT.27.2", "2KI.18.1", "ISA.53.1", "ISA.52.13", "EZR.1.1")
    rows = get_tier2_for_verses(conn, verse_ids)
    return tuple((row.id, row.slug, row.content_sha256, row) for row in rows)


def _run_loader(loader: Path, root: Path) -> int:
    done = subprocess.run(
        [sys.executable, str(loader)],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        print(done.stdout)
        print(done.stderr)
    return done.returncode


def _brief(rows: object) -> str:
    if not isinstance(rows, tuple):
        return str(rows)
    return ", ".join(getattr(row, "slug", "?") for row in rows)


def _codes(verdict: Any) -> str:
    return ",".join(item.code for item in verdict.violations)


if __name__ == "__main__":
    sys.exit(main())
