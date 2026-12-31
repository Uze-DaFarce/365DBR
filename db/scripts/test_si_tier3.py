#!/usr/bin/env python3
"""Tier 3 Verified Wisdom. Date seed 20261231.

Idempotent reload, SHA-256 stability, duplicate slugs, CR bytes, verse ids,
and date-seeded spot checks for AiG, ARJ, CRSQ, and ICR. Tier 3 is labeled
tier = 3 (verified_wisdom). It does not leak into Tier 1 or Tier 2 queries.
Bleed blocks it when Tier 1 is silent and when it conflicts with Tier 1.

Usage, from the monorepo root:
  python3 db/scripts/test_si_tier3.py
"""

from __future__ import annotations

import random
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, LiteralString

_SEED = 20261231
_ORGS = ("AiG", "ARJ", "CRSQ", "ICR")
_WISDOM = "A vetted creation model is Tier 3 verified wisdom and is not Scripture."
_WORD = re.compile(r"[A-Za-z]{4,}")
_LOADED = re.compile(r"loaded (\d+) verified-wisdom rows; removed (\d+) absent slug")

_SNAPSHOT: LiteralString = """
SELECT slug, content_sha256, created_at
FROM tier3_verified_wisdom
ORDER BY slug
"""
_DUPES: LiteralString = """
SELECT COUNT(*) AS n
FROM (
    SELECT slug FROM tier3_verified_wisdom GROUP BY slug HAVING COUNT(*) > 1
) dupes
"""
_BAD_VERSES: LiteralString = """
SELECT COUNT(*) AS n
FROM (
    SELECT DISTINCT verse_id
    FROM tier3_verified_wisdom, unnest(referenced_verses) AS verse_id
    WHERE NOT EXISTS (SELECT 1 FROM verses WHERE verses.id = verse_id)
) bad
"""
_ROWS: LiteralString = """
SELECT slug, source_org, title, referenced_verses
FROM tier3_verified_wisdom
ORDER BY slug
"""
_HIDE: LiteralString = """
UPDATE tier3_verified_wisdom
SET verification_status = 'disputed'
WHERE slug = %s
"""


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "db"))
    from query import Tier3Record as exported_record
    from query import search_tier3 as exported_search
    from query.bleed import allows_labeled_corroboration
    from query.connection import get_connection
    from query.logic_layers import LowerTierClaim, evaluate_si_response
    from query.search import search_tier1
    from query.tier2 import search_tier2
    from query.tier3 import Tier3Record, search_tier3, tier3_content_sha256

    failures = 0

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal failures
        status = "PASS" if cond else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{status}] {name}{suffix}")
        if not cond:
            failures += 1

    print("=== SI Tier 3 verified wisdom ===")
    check("search_tier3 is exported", exported_search is search_tier3)
    check("Tier3Record is exported", exported_record is Tier3Record)

    tsv_path = root / "db" / "data" / "tier3_verified_wisdom.tsv"
    raw = tsv_path.read_bytes()
    check("tier3 TSV is LF-only", b"\r" not in raw, f"cr={raw.count(b'\r')}")
    check("tier3 TSV has rows", raw.count(b"\n") > 1, str(raw.count(b"\n")))

    loader = root / "db" / "scripts" / "load_tier3_verified_wisdom.py"
    first = _run_loader(loader, root)
    check("loader exits 0", first.returncode == 0, _tail(first))
    loaded, removed = _counts(first.stdout)
    if first.returncode != 0 or loaded is None:
        print("=" * 40)
        print(f"=== FAIL ({failures}) ===")
        return 1

    conn = get_connection()
    try:
        before = _snapshot(conn)
        _integrity(check, conn, before, loaded, tier3_content_sha256)
        _spot_checks(check, conn, search_tier3)
        _verse_filter(check, conn, search_tier3)
        _hidden(check, conn, search_tier3)
        sample = before[0]
    finally:
        conn.close()

    second = _run_loader(loader, root)
    again, removed_again = _counts(second.stdout)
    check("reload exits 0", second.returncode == 0, _tail(second))
    conn = get_connection()
    try:
        after = _snapshot(conn)
    finally:
        conn.close()
    check(
        "reload keeps slugs, content_sha256, and created_at",
        second.returncode == 0 and again == loaded and removed_again == 0 and before == after,
        f"loaded {again} removed {removed_again} rows {len(after)}",
    )
    check("first load reports the TSV count", removed is not None and loaded == len(before), f"removed {removed}")

    _bleed(check, search_tier1, evaluate_si_response, LowerTierClaim, allows_labeled_corroboration)
    _leak(check, search_tier1, search_tier2, sample, root)

    print("=" * 40)
    if failures:
        print(f"=== FAIL ({failures}) ===")
        return 1
    print("=== PASS === tier 3 verified_wisdom | sha256 | seed 20261231 | silent Tier 3 blocked")
    return 0


def _integrity(
    check: Any,
    conn: Any,
    snapshot: tuple[tuple[str, str, object], ...],
    loaded: int,
    digest: Any,
) -> None:
    dupes = _scalar(conn, _DUPES)
    bad = _scalar(conn, _BAD_VERSES)
    check("0 duplicate slugs", dupes == 0, str(dupes))
    check("0 invalid verse ids", bad == 0, str(bad))
    check("table count matches the loader", len(snapshot) == loaded, str(len(snapshot)))
    slugs = [row[0] for row in snapshot]
    check("snapshot slugs are unique", len(slugs) == len(set(slugs)))
    rows = _mappings(conn, _ROWS)
    by_org: dict[str, int] = {org: 0 for org in _ORGS}
    anchored: dict[str, int] = {org: 0 for org in _ORGS}
    for row in rows:
        org = row.get("source_org")
        verses = row.get("referenced_verses")
        if isinstance(org, str) and org in by_org:
            by_org[org] += 1
            if isinstance(verses, list) and verses:
                anchored[org] += 1
    for org in _ORGS:
        check(f"{org} rows loaded", by_org[org] > 0, f"rows {by_org[org]} anchored {anchored[org]}")
        print(f"  [info] {org} rows {by_org[org]} anchored {anchored[org]} unanchored {by_org[org] - anchored[org]}")
    hashed = _hash_rows(conn, digest)
    check("content_sha256 matches every stored row", hashed == len(snapshot) and hashed > 0, str(hashed))


def _spot_checks(check: Any, conn: Any, search_tier3: Any) -> None:
    pools = {org: [] for org in _ORGS}
    for row in _mappings(conn, _ROWS):
        org = row.get("source_org")
        title = row.get("title")
        slug = row.get("slug")
        if not isinstance(org, str) or org not in pools:
            continue
        if not isinstance(title, str) or not isinstance(slug, str):
            continue
        if _WORD.search(title) is None:
            continue
        pools[org].append((slug, title))
    rng = random.Random(_SEED)
    keyword_done = False
    for org in _ORGS:
        pool = pools[org]
        if len(pool) < 5:
            check(f"{org} has five searchable titles", False, str(len(pool)))
            continue
        for slug, title in rng.sample(pool, 5):
            try:
                hits = search_tier3(conn, title, 100, source_org=org, mode="phrase")
            except ValueError as exc:
                check(f"{org} spot-check {slug}", False, str(exc))
                continue
            found = any(hit.slug == slug and hit.tier == 3 and hit.kind == "verified_wisdom" for hit in hits)
            labeled = all(hit.tier == 3 and hit.kind == "verified_wisdom" and hit.source_org == org for hit in hits)
            check(f"{org} spot-check {slug}", found and labeled and len(hits) > 0, title[:80])
            other = "ICR" if org != "ICR" else "AiG"
            try:
                missed = search_tier3(conn, title, 100, source_org=other, mode="phrase")
            except ValueError as exc:
                check(f"{org} source filter blocks {slug}", False, str(exc))
                continue
            check(
                f"{org} source filter blocks {slug}",
                all(hit.slug != slug and hit.source_org == other for hit in missed),
            )
            if not keyword_done:
                keyword_done = True
                word = max(_WORD.findall(title), key=len)
                try:
                    words = search_tier3(conn, word, 100, source_org=org, mode="keyword")
                except ValueError as exc:
                    check(f"keyword search {word}", False, str(exc))
                else:
                    check(
                        f"keyword search {word}",
                        any(hit.slug == slug and hit.tier == 3 for hit in words)
                        and all(hit.source_org == org and hit.kind == "verified_wisdom" for hit in words),
                        f"hits {len(words)}",
                    )


def _verse_filter(check: Any, conn: Any, search_tier3: Any) -> None:
    anchored = None
    plain = None
    for row in _mappings(conn, _ROWS):
        verses = row.get("referenced_verses")
        title = row.get("title")
        slug = row.get("slug")
        org = row.get("source_org")
        if not isinstance(title, str) or not isinstance(slug, str) or not isinstance(org, str):
            continue
        if not isinstance(verses, list):
            continue
        if verses and anchored is None and all(isinstance(item, str) for item in verses):
            anchored = (slug, title, org, verses[0])
        if not verses and plain is None and _WORD.search(title) is not None:
            plain = (slug, title, org)
        if anchored is not None and plain is not None:
            break
    if anchored is None:
        check("verse filter finds an anchored row", False, "no referenced verses")
        return
    slug, title, org, verse_id = anchored
    hits = search_tier3(conn, title, 100, source_org=org, verse_id=verse_id, mode="phrase")
    other_verse = "GEN.1.1" if verse_id != "GEN.1.1" else "JHN.1.1"
    missed = search_tier3(conn, title, 100, source_org=org, verse_id=other_verse, mode="phrase")
    check(
        "verse filter returns the anchored row",
        any(hit.slug == slug and verse_id in hit.referenced_verses and hit.tier == 3 for hit in hits),
        f"{slug} {verse_id}",
    )
    check(
        "a different verse id does not return that row",
        all(hit.slug != slug for hit in missed),
        other_verse,
    )
    if plain is not None:
        plain_slug, plain_title, plain_org = plain
        blocked = search_tier3(conn, plain_title, 100, source_org=plain_org, verse_id="GEN.1.1", mode="phrase")
        check("an unanchored row is excluded by a verse filter", all(hit.slug != plain_slug for hit in blocked))


def _hidden(check: Any, conn: Any, search_tier3: Any) -> None:
    row = _mappings(conn, _ROWS)[0]
    slug = row.get("slug")
    title = row.get("title")
    org = row.get("source_org")
    if not isinstance(slug, str) or not isinstance(title, str) or not isinstance(org, str):
        check("a disputed Tier 3 row is not returned", False, "sample missing")
        return

    class _Rollback(Exception):
        pass

    try:
        with conn.transaction():
            visible = search_tier3(conn, title, 100, source_org=org, mode="phrase")
            with conn.cursor() as cur:
                cur.execute(_HIDE, (slug,))
                changed = cur.rowcount
            hidden = search_tier3(conn, title, 100, source_org=org, mode="phrase")
            check(
                "a disputed Tier 3 row is not returned",
                changed == 1 and any(hit.slug == slug for hit in visible) and all(hit.slug != slug for hit in hidden),
                slug,
            )
            raise _Rollback()
    except _Rollback:
        pass
    restored = search_tier3(conn, title, 100, source_org=org, mode="phrase")
    check("rollback leaves the Tier 3 row triaged", any(hit.slug == slug and hit.verification_status == "triaged" for hit in restored))


def _bleed(
    check: Any,
    search_tier1: Any,
    evaluate: Any,
    claim_type: Any,
    allows: Any,
) -> None:
    check(
        "Bleed refuses Tier 3 as corroboration",
        allows(tier=3, presented_as="tier3", tier1_silent=False) is False
        and allows(tier=3, presented_as="tier1", tier1_silent=False) is False
        and allows(tier=3, presented_as="tier3", tier1_silent=True) is False,
    )
    silent = search_tier1("xyzzyplugh")
    speaking = search_tier1("for this same purpose have I raised thee")
    refuted = search_tier1("Ye shall not surely die")
    labeled = claim_type(tier=3, text=_WISDOM, presented_as="tier3")
    promoted = claim_type(tier=3, text=_WISDOM, presented_as="tier1")
    quiet = evaluate(silent, lower_tier_claims=(labeled,))
    check(
        "silent Tier 1 blocks Tier 3",
        quiet.verdict == "blocked"
        and quiet.foundation == "silent"
        and quiet.payload.corroboration == ()
        and quiet.payload.lower_tiers == "closed"
        and quiet.payload.tier1.hits == ()
        and any(item.code == "bleed.silence_promotion" for item in quiet.violations)
        and _WISDOM not in repr(quiet.payload.corroboration),
        " ".join(item.code for item in quiet.violations),
    )
    beside = evaluate(speaking, lower_tier_claims=(labeled,))
    check(
        "Tier 3 labeled as Tier 3 does not corroborate Tier 1",
        beside.verdict == "blocked"
        and beside.payload.corroboration == ()
        and beside.payload.lower_tiers == "closed"
        and any(item.code == "bleed.tier_promotion" for item in beside.violations)
        and any(hit.verse.verse_id == "ROM.9.17" for hit in beside.payload.tier1.hits),
        " ".join(item.code for item in beside.violations),
    )
    as_scripture = evaluate(speaking, lower_tier_claims=(promoted,))
    check(
        "Tier 3 promoted as Tier 1 is blocked",
        as_scripture.verdict == "blocked"
        and as_scripture.payload.corroboration == ()
        and any(item.code == "bleed.tier_promotion" for item in as_scripture.violations),
        " ".join(item.code for item in as_scripture.violations),
    )
    conflict = evaluate(refuted, lower_tier_claims=(labeled,))
    check(
        "Tier 3 cannot override a Tier 1 contradiction",
        conflict.verdict == "blocked"
        and conflict.payload.corroboration == ()
        and conflict.payload.doctrinal_verse_ids == ()
        and conflict.payload.lower_tiers == "closed"
        and any(hit.verse.verse_id == "GEN.3.4" for hit in conflict.payload.tier1.hits)
        and _WISDOM not in repr(conflict.payload.corroboration),
        " ".join(item.code for item in conflict.violations),
    )


def _leak(check: Any, search_tier1: Any, search_tier2: Any, sample: tuple[str, str, object], root: Path) -> None:
    tier2_source = (root / "db" / "query" / "tier2.py").read_text(encoding="utf-8")
    search_source = (root / "db" / "query" / "search.py").read_text(encoding="utf-8")
    check(
        "Tier 1 and Tier 2 query modules do not read tier3_verified_wisdom",
        "tier3_verified_wisdom" not in tier2_source and "tier3_verified_wisdom" not in search_source,
    )
    from query.connection import get_connection

    conn = get_connection()
    try:
        title, url = _title_for(conn, sample[0])
        tier2_hits = search_tier2(conn, title)
        leaked = [hit.slug for hit in tier2_hits if url in f"{hit.summary} {hit.primary_source}"]
        check(
            "search_tier2 does not return the Tier 3 slug or url",
            all(hit.tier == 2 and hit.slug != sample[0] for hit in tier2_hits) and leaked == [],
            sample[0],
        )
    finally:
        conn.close()
    tier1 = search_tier1("xyzzyplugh tier3 verified wisdom")
    blob = " ".join(hit.verse.text for hit in tier1.hits)
    check(
        "search_tier1 does not return a Tier 3 url",
        tier1.lower_tiers == "closed" and "https://" not in blob and sample[0] not in blob,
        tier1.status,
    )


def _title_for(conn: Any, slug: str) -> tuple[str, str]:
    sql: LiteralString = "SELECT title, url FROM tier3_verified_wisdom WHERE slug = %s"
    with conn.cursor() as cur:
        cur.execute(sql, (slug,))
        row = cur.fetchone()
    if not isinstance(row, dict):
        raise ValueError("missing tier3 title")
    title = row.get("title")
    url = row.get("url")
    if not isinstance(title, str) or title.strip() == "" or not isinstance(url, str):
        raise ValueError("missing tier3 title")
    return title, url


def _hash_rows(conn: Any, digest: Any) -> int:
    sql: LiteralString = """
    SELECT
        slug,
        source_org,
        title,
        author,
        publish_date,
        url,
        summary_meta,
        topic_tags,
        referenced_verses,
        verification_status,
        content_sha256
    FROM tier3_verified_wisdom
    """
    matched = 0
    for row in _mappings(conn, sql):
        tags = row.get("topic_tags")
        verses = row.get("referenced_verses")
        if not isinstance(tags, list) or not isinstance(verses, list):
            return -1
        fresh = digest(
            slug=row.get("slug"),
            source_org=row.get("source_org"),
            title=row.get("title"),
            author=row.get("author"),
            publish_date=row.get("publish_date"),
            url=row.get("url"),
            summary_meta=row.get("summary_meta"),
            topic_tags=tags,
            referenced_verses=verses,
            verification_status=row.get("verification_status"),
        )
        if fresh != row.get("content_sha256"):
            return -1
        matched += 1
    return matched


def _snapshot(conn: Any) -> tuple[tuple[str, str, object], ...]:
    found: list[tuple[str, str, object]] = []
    for row in _mappings(conn, _SNAPSHOT):
        slug = row.get("slug")
        digest = row.get("content_sha256")
        created = row.get("created_at")
        if not isinstance(slug, str) or not isinstance(digest, str):
            raise ValueError("snapshot row is incomplete")
        found.append((slug, digest, created))
    return tuple(found)


def _mappings(conn: Any, sql: LiteralString, params: tuple[object, ...] = ()) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        fetched = cur.fetchall()
    if not isinstance(fetched, list):
        raise ValueError("Expected rows")
    rows: list[dict[str, Any]] = []
    for item in fetched:
        if not isinstance(item, dict):
            raise ValueError("Expected a mapping row")
        rows.append(item)
    return rows


def _scalar(conn: Any, sql: LiteralString) -> int:
    rows = _mappings(conn, sql)
    if len(rows) != 1:
        raise ValueError("expected one count")
    value = rows[0].get("n")
    if type(value) is not int:
        raise ValueError("expected an integer count")
    return value


def _run_loader(path: Path, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(path)],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )


def _counts(stdout: str) -> tuple[int | None, int | None]:
    match = _LOADED.search(stdout)
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _tail(proc: subprocess.CompletedProcess[str]) -> str:
    text = (proc.stderr or proc.stdout or "").strip()
    return text[-400:]


if __name__ == "__main__":
    sys.exit(main())
