"""Apply a parsed vault query with parameterized SQL. Read-only.

Plain prose still uses the existing tier search. Operators add ``%s``
predicates. A lower tier is never treated as Scripture.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg import sql

from .parser import ParsedQuery, QueryNode, QueryOr, QueryWord, VerseRef
from .search import Tier1Hit, _Direct, _enrich_directs
from .tier2 import Tier2Record, search_tier2
from .tier2 import _record as _tier2_record
from .tier3 import Tier3Record, search_tier3
from .tier3 import _record as _tier3_record
from .tier4 import Tier4CacheRecord, _cache_record, search_tier4_cache

_T2_CATEGORIES = frozenset({"archaeology", "historical_record", "manuscript", "observational_science"})
_T4_TYPES = frozenset({"web_page", "youtube_transcript"})
_T2_COLUMNS = sql.SQL(
    """
    id,
    slug,
    category,
    title,
    summary,
    date_discovered,
    historical_period,
    location,
    primary_source,
    corroborated_verses,
    assumptions_flagged,
    verification_status,
    content_sha256
    """
)
_T3_COLUMNS = sql.SQL(
    """
    id,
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
    """
)
_T4_COLUMNS = sql.SQL(
    """
    id,
    slug,
    source_type,
    source_org,
    url,
    canonical_source,
    title,
    caption_quality,
    verification_status,
    local_relpath,
    content_sha256,
    fetched_at,
    verified_at,
    summary_meta,
    referenced_verses
    """
)


def tier1_hits(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    limit: int,
) -> tuple[Tier1Hit, ...]:
    """Tier 1 hits for an operator query. The cascade still owns plain prose."""
    if not _tier1_scan(parsed):
        return ()
    ids = _verse_ids(conn, parsed, limit)
    directs = [
        _Direct(
            pass_id=1,
            match="phrase",
            score=1.0,
            translation="KJV",
            verse_id=verse_id,
            members=(verse_id,),
            unit_ids=(),
            bridge=None,
        )
        for verse_id in ids
    ]
    return tuple(_enrich_directs(directs, "static"))


def load_tier2_matches(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    raw: str,
    limit: int,
) -> tuple[Tier2Record, ...]:
    """Tier 2 rows for this query. Plain prose keeps the phrase search."""
    if not parsed.wants_tier(2):
        return ()
    if parsed.plain:
        return search_tier2(conn, raw, limit)
    if parsed.has_or or (parsed.search_text == "" and _tier2_scoped(parsed)):
        return _select_tier2(conn, parsed, limit)
    if parsed.search_text:
        found = search_tier2(conn, parsed.search_text, 100)
        return narrow_tier2(conn, found, parsed)[:limit]
    return ()


def narrow_tier2(
    conn: psycopg.Connection[dict[str, Any]],
    rows: tuple[Tier2Record, ...],
    parsed: ParsedQuery,
) -> tuple[Tier2Record, ...]:
    """Keep Tier 2 rows that satisfy the operator predicates."""
    if not rows:
        return ()
    clauses, params = _tier2_predicates(parsed)
    if not clauses:
        return rows
    params.insert(0, [row.id for row in rows])
    clauses.insert(0, sql.SQL("id = ANY(%s)"))
    allowed = _id_set(conn, "tier2_observable_reality", clauses, params)
    return tuple(row for row in rows if row.id in allowed)


def load_tier3_matches(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    raw: str,
    limit: int,
    source_org: str | None,
) -> tuple[Tier3Record, ...]:
    """Tier 3 metadata for this query. An org filter stays on Tier 3."""
    if not parsed.wants_tier(3):
        return ()
    orgs = _orgs(parsed, source_org)
    if source_org is not None and parsed.orgs and not orgs:
        return ()
    if parsed.plain:
        return search_tier3(conn, raw, limit, source_org=source_org)
    if parsed.has_or or (parsed.search_text == "" and _tier3_scoped(parsed, orgs)):
        return _select_tier3(conn, parsed, limit, orgs)
    if parsed.search_text:
        found = search_tier3(conn, parsed.search_text, 100, source_org=source_org if len(orgs) <= 1 else None)
        return narrow_tier3(conn, found, parsed, orgs)[:limit]
    return ()


def narrow_tier3(
    conn: psycopg.Connection[dict[str, Any]],
    rows: tuple[Tier3Record, ...],
    parsed: ParsedQuery,
    orgs: tuple[str, ...],
) -> tuple[Tier3Record, ...]:
    """Keep Tier 3 rows that satisfy the operator predicates."""
    if not rows:
        return ()
    clauses, params = _tier3_predicates(parsed, orgs)
    if not clauses:
        return rows
    params.insert(0, [row.id for row in rows])
    clauses.insert(0, sql.SQL("id = ANY(%s)"))
    allowed = _id_set(conn, "tier3_verified_wisdom", clauses, params)
    return tuple(row for row in rows if row.id in allowed)


def load_tier4_matches(parsed: ParsedQuery, raw: str, limit: int) -> tuple[Tier4CacheRecord, ...]:
    """Frozen Tier 4 rows. This does not open a live URL."""
    if not parsed.wants_tier(4):
        return ()
    if parsed.plain:
        return search_tier4_cache(raw, limit=limit)
    if parsed.has_or or (parsed.search_text == "" and _tier4_scoped(parsed)):
        return _select_tier4(parsed, limit)
    if parsed.search_text:
        found = search_tier4_cache(parsed.search_text, limit=100)
        return narrow_tier4(found, parsed)[:limit]
    return ()


def narrow_tier4(
    rows: tuple[Tier4CacheRecord, ...],
    parsed: ParsedQuery,
) -> tuple[Tier4CacheRecord, ...]:
    """Keep frozen cache rows that satisfy the operator predicates."""
    if not rows or not _tier4_predicates(parsed)[0]:
        return rows
    from .connection import get_connection

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        clauses, params = _tier4_predicates(parsed)
        params.insert(0, [row.id for row in rows])
        clauses.insert(0, sql.SQL("id = ANY(%s)"))
        allowed = _id_set(conn, "tier4_cached_sources", clauses, params)
    finally:
        conn.close()
    return tuple(row for row in rows if row.id in allowed)


def _tier1_scan(parsed: ParsedQuery) -> bool:
    return bool(
        parsed.search_text
        or parsed.has_or
        or parsed.books
        or parsed.testament is not None
        or parsed.refs
        or parsed.speakers
        or parsed.excluded_speakers
        or parsed.strongs
        or parsed.lemmas
    )


def _verse_ids(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    limit: int,
) -> list[str]:
    clauses: list[sql.Composable] = [sql.SQL("tr.code = 'KJV'")]
    params: list[object] = []
    if parsed.books:
        clauses.append(sql.SQL("b.code = ANY(%s)"))
        params.append(list(parsed.books))
    if parsed.testament is not None:
        clauses.append(sql.SQL("b.testament = %s"))
        params.append(parsed.testament)
    ref_sql, ref_params = _direct_refs(parsed.refs)
    if ref_sql is not None:
        clauses.append(ref_sql)
        params.extend(ref_params)
    if parsed.speakers:
        clauses.append(
            sql.SQL(
                """EXISTS (
                    SELECT 1 FROM tier1_speaker_attributions s
                    WHERE s.verse_id = v.id AND lower(s.speaker) = ANY(%s)
                )"""
            )
        )
        params.append(list(parsed.speakers))
    if parsed.excluded_speakers:
        clauses.append(
            sql.SQL(
                """NOT EXISTS (
                    SELECT 1 FROM tier1_speaker_attributions s
                    WHERE s.verse_id = v.id AND lower(s.speaker) = ANY(%s)
                )"""
            )
        )
        params.append(list(parsed.excluded_speakers))
    token_sql, token_params = _token_exists(sql.SQL("v.id"), parsed)
    if token_sql is not None:
        clauses.append(token_sql)
        params.extend(token_params)
    text_sql, text_params = _positive(parsed.expression, sql.SQL("vt.text"))
    if text_sql is not None:
        clauses.append(text_sql)
        params.extend(text_params)
    clauses.extend(_excluded(parsed.excluded, sql.SQL("vt.text")))
    params.extend(parsed.excluded)
    params.append(limit)
    query = sql.SQL(
        """
        SELECT v.id
        FROM verses v
        JOIN books b ON b.code = v.book_code
        JOIN verse_translations vt ON vt.verse_id = v.id
        JOIN translations tr ON tr.id = vt.translation_id
        WHERE {where}
        ORDER BY b.order_canonical, v.chapter, v.verse, v.id
        LIMIT %s
        """
    ).format(where=sql.SQL(" AND ").join(clauses))
    with conn.cursor() as cur:
        cur.execute(query, tuple(params))
        fetched = cur.fetchall()
    found: list[str] = []
    seen: set[str] = set()
    for row in fetched:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] == "":
            raise ValueError("verse id is missing")
        verse_id = row["id"]
        if verse_id in seen:
            continue
        seen.add(verse_id)
        found.append(verse_id)
    return found


def _tier2_scoped(parsed: ParsedQuery) -> bool:
    return bool(_tier2_predicates(parsed)[0])


def _tier2_predicates(parsed: ParsedQuery) -> tuple[list[sql.Composable], list[object]]:
    clauses: list[sql.Composable] = []
    params: list[object] = []
    categories = [item for item in parsed.types if item in _T2_CATEGORIES]
    if categories:
        clauses.append(sql.SQL("category = ANY(%s)"))
        params.append(categories)
    for flag in parsed.assumptions:
        clauses.append(sql.SQL("%s = ANY(assumptions_flagged)"))
        params.append(flag)
    for flag in parsed.excluded_assumptions:
        clauses.append(sql.SQL("NOT (%s = ANY(assumptions_flagged))"))
        params.append(flag)
    _sites(clauses, params, parsed.sites, sql.SQL("primary_source"))
    _verse_link(clauses, params, parsed, sql.SQL("corroborated_verses"))
    for term in parsed.excluded:
        clauses.append(sql.SQL("strpos(lower(title || ' ' || summary), lower(%s)) = 0"))
        params.append(term)
    return clauses, params


def _select_tier2(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    limit: int,
) -> tuple[Tier2Record, ...]:
    clauses, params = _tier2_predicates(parsed)
    text_sql, text_params = _positive(parsed.expression, sql.SQL("title || ' ' || summary"))
    if text_sql is not None:
        clauses.append(text_sql)
        params.extend(text_params)
    if not clauses:
        return ()
    params.append(limit)
    query = sql.SQL(
        """
        SELECT {columns}
        FROM tier2_observable_reality
        WHERE verification_status = 'verified' AND {where}
        ORDER BY slug ASC
        LIMIT %s
        """
    ).format(columns=_T2_COLUMNS, where=sql.SQL(" AND ").join(clauses))
    return tuple(_tier2_record(row) for row in _fetch(conn, query, params))


def _tier3_scoped(parsed: ParsedQuery, orgs: tuple[str, ...]) -> bool:
    return bool(_tier3_predicates(parsed, orgs)[0])


def _tier3_predicates(
    parsed: ParsedQuery,
    orgs: tuple[str, ...],
) -> tuple[list[sql.Composable], list[object]]:
    clauses: list[sql.Composable] = []
    params: list[object] = []
    if orgs:
        clauses.append(sql.SQL("source_org = ANY(%s)"))
        params.append(list(orgs))
    _sites(clauses, params, parsed.sites, sql.SQL("url"))
    _verse_link(clauses, params, parsed, sql.SQL("referenced_verses"))
    for term in parsed.excluded:
        clauses.append(sql.SQL("strpos(lower(title || ' ' || summary_meta), lower(%s)) = 0"))
        params.append(term)
    return clauses, params


def _select_tier3(
    conn: psycopg.Connection[dict[str, Any]],
    parsed: ParsedQuery,
    limit: int,
    orgs: tuple[str, ...],
) -> tuple[Tier3Record, ...]:
    clauses, params = _tier3_predicates(parsed, orgs)
    text_sql, text_params = _positive(parsed.expression, sql.SQL("title || ' ' || summary_meta"))
    if text_sql is not None:
        clauses.append(text_sql)
        params.extend(text_params)
    if not clauses:
        return ()
    params.append(limit)
    query = sql.SQL(
        """
        SELECT {columns}
        FROM tier3_verified_wisdom
        WHERE verification_status IN ('triaged', 'verified') AND {where}
        ORDER BY slug ASC
        LIMIT %s
        """
    ).format(columns=_T3_COLUMNS, where=sql.SQL(" AND ").join(clauses))
    return tuple(_tier3_record(row) for row in _fetch(conn, query, params))


def _tier4_scoped(parsed: ParsedQuery) -> bool:
    return bool(_tier4_predicates(parsed)[0])


def _tier4_predicates(parsed: ParsedQuery) -> tuple[list[sql.Composable], list[object]]:
    clauses: list[sql.Composable] = []
    params: list[object] = []
    kinds = [item for item in parsed.types if item in _T4_TYPES]
    if kinds:
        clauses.append(sql.SQL("source_type = ANY(%s)"))
        params.append(kinds)
    if parsed.orgs:
        clauses.append(sql.SQL("source_org = ANY(%s)"))
        params.append(list(parsed.orgs))
    _sites(clauses, params, parsed.sites, sql.SQL("url"))
    _verse_link(clauses, params, parsed, sql.SQL("referenced_verses"))
    for term in parsed.excluded:
        clauses.append(sql.SQL("strpos(lower(title || ' ' || summary_meta), lower(%s)) = 0"))
        params.append(term)
    return clauses, params


def _select_tier4(parsed: ParsedQuery, limit: int) -> tuple[Tier4CacheRecord, ...]:
    clauses, params = _tier4_predicates(parsed)
    text_sql, text_params = _positive(parsed.expression, sql.SQL("title || ' ' || summary_meta"))
    if text_sql is not None:
        clauses.append(text_sql)
        params.extend(text_params)
    if not clauses:
        return ()
    params.append(limit)
    query = sql.SQL(
        """
        SELECT {columns}
        FROM tier4_cached_sources
        WHERE verification_status = 'verified' AND {where}
        ORDER BY slug ASC
        LIMIT %s
        """
    ).format(columns=_T4_COLUMNS, where=sql.SQL(" AND ").join(clauses))
    from .connection import get_connection

    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        return tuple(_cache_record(row) for row in _fetch(conn, query, params))
    finally:
        conn.close()


def _verse_link(
    clauses: list[sql.Composable],
    params: list[object],
    parsed: ParsedQuery,
    column: sql.Composable,
) -> None:
    if parsed.books:
        clauses.append(
            sql.SQL(
                """EXISTS (
                    SELECT 1 FROM unnest({column}) AS cid(verse_id)
                    JOIN verses vv ON vv.id = cid.verse_id
                    WHERE vv.book_code = ANY(%s)
                )"""
            ).format(column=column)
        )
        params.append(list(parsed.books))
    if parsed.testament is not None:
        clauses.append(
            sql.SQL(
                """EXISTS (
                    SELECT 1 FROM unnest({column}) AS cid(verse_id)
                    JOIN verses vv ON vv.id = cid.verse_id
                    JOIN books bb ON bb.code = vv.book_code
                    WHERE bb.testament = %s
                )"""
            ).format(column=column)
        )
        params.append(parsed.testament)
    if parsed.refs:
        clauses.append(
            sql.SQL(
                """EXISTS (
                    SELECT 1 FROM unnest({column}) AS cid(verse_id)
                    JOIN verses vv ON vv.id = cid.verse_id
                    WHERE {refs}
                )"""
            ).format(column=column, refs=_ref_or(parsed.refs, sql.SQL("vv")))
        )
        params.extend(_ref_params(parsed.refs))
    if parsed.speakers:
        clauses.append(
            sql.SQL(
                """EXISTS (
                    SELECT 1 FROM unnest({column}) AS cid(verse_id)
                    JOIN tier1_speaker_attributions s ON s.verse_id = cid.verse_id
                    WHERE lower(s.speaker) = ANY(%s)
                )"""
            ).format(column=column)
        )
        params.append(list(parsed.speakers))
    if parsed.excluded_speakers:
        clauses.append(
            sql.SQL(
                """NOT EXISTS (
                    SELECT 1 FROM unnest({column}) AS cid(verse_id)
                    JOIN tier1_speaker_attributions s ON s.verse_id = cid.verse_id
                    WHERE lower(s.speaker) = ANY(%s)
                )"""
            ).format(column=column)
        )
        params.append(list(parsed.excluded_speakers))
    token_sql, token_params = _token_exists(sql.SQL("cid.verse_id"), parsed, column)
    if token_sql is not None:
        clauses.append(token_sql)
        params.extend(token_params)


def _direct_refs(refs: tuple[VerseRef, ...]) -> tuple[sql.Composable, list[object]] | tuple[None, list[object]]:
    if not refs:
        return None, []
    return _ref_or(refs, sql.SQL("v")), _ref_params(refs)


def _ref_or(refs: tuple[VerseRef, ...], alias: sql.Composable) -> sql.Composable:
    parts: list[sql.Composable] = []
    for ref in refs:
        if ref.start_verse is None:
            parts.append(sql.SQL("({alias}.book_code = %s AND {alias}.chapter = %s)").format(alias=alias))
        else:
            parts.append(
                sql.SQL(
                    "({alias}.book_code = %s AND {alias}.chapter = %s AND {alias}.verse BETWEEN %s AND %s)"
                ).format(alias=alias)
            )
    return sql.SQL("({})").format(sql.SQL(" OR ").join(parts))


def _ref_params(refs: tuple[VerseRef, ...]) -> list[object]:
    params: list[object] = []
    for ref in refs:
        params.append(ref.book)
        params.append(ref.chapter)
        if ref.start_verse is not None:
            params.append(ref.start_verse)
            params.append(ref.end_verse if ref.end_verse is not None else ref.start_verse)
    return params


def _token_exists(
    verse_sql: sql.Composable,
    parsed: ParsedQuery,
    unnest_column: sql.Composable | None = None,
) -> tuple[sql.Composable, list[object]] | tuple[None, list[object]]:
    tokens = [item.upper() for item in (*parsed.strongs, *parsed.lemmas)]
    if not tokens:
        return None, []
    lemmas = [item.casefold() for item in parsed.lemmas]
    match = sql.SQL(
        """(
            upper(coalesce(ot.strong_number, '')) = ANY(%s)
            OR upper(coalesce(lex.base_strong, '')) = ANY(%s)
            OR upper(coalesce(lex.extended_strong, '')) = ANY(%s)
            OR lower(coalesce(ot.lemma, '')) = ANY(%s)
        )"""
    )
    params: list[object] = [tokens, tokens, tokens, lemmas]
    if unnest_column is None:
        body = sql.SQL(
            """EXISTS (
                SELECT 1
                FROM original_tokens ot
                LEFT JOIN strongs_lexicon lex
                  ON upper(lex.extended_strong) = upper(coalesce(ot.strong_number, ''))
                  OR upper(lex.base_strong) = upper(coalesce(ot.strong_number, ''))
                WHERE ot.verse_id = {verse} AND {match}
            )"""
        ).format(verse=verse_sql, match=match)
        return body, params
    body = sql.SQL(
        """EXISTS (
            SELECT 1 FROM unnest({column}) AS cid(verse_id)
            JOIN original_tokens ot ON ot.verse_id = cid.verse_id
            LEFT JOIN strongs_lexicon lex
              ON upper(lex.extended_strong) = upper(coalesce(ot.strong_number, ''))
              OR upper(lex.base_strong) = upper(coalesce(ot.strong_number, ''))
            WHERE {match}
        )"""
    ).format(column=unnest_column, match=match)
    return body, params


def _sites(
    clauses: list[sql.Composable],
    params: list[object],
    sites: tuple[str, ...],
    column: sql.Composable,
) -> None:
    if not sites:
        return
    parts: list[sql.Composable] = []
    for site in sites:
        parts.append(sql.SQL("strpos(lower({column}), lower(%s)) > 0").format(column=column))
        params.append(site)
    clauses.append(sql.SQL("({})").format(sql.SQL(" OR ").join(parts)))


def _positive(node: QueryNode | None, blob: sql.Composable) -> tuple[sql.Composable, list[object]] | tuple[None, list[object]]:
    if node is None:
        return None, []
    if isinstance(node, QueryWord):
        if node.excluded:
            return None, []
        return sql.SQL("strpos(lower({blob}), lower(%s)) > 0").format(blob=blob), [node.text]
    compiled: list[sql.Composable] = []
    params: list[object] = []
    for part in node.parts:
        child, child_params = _positive(part, blob)
        if child is None:
            continue
        compiled.append(child)
        params.extend(child_params)
    if not compiled:
        return None, []
    if len(compiled) == 1:
        return compiled[0], params
    joiner = " OR " if isinstance(node, QueryOr) else " AND "
    return sql.SQL("({})").format(sql.SQL(joiner).join(compiled)), params


def _excluded(terms: tuple[str, ...], blob: sql.Composable) -> list[sql.Composable]:
    return [sql.SQL("strpos(lower({blob}), lower(%s)) = 0").format(blob=blob) for _term in terms]


def _orgs(parsed: ParsedQuery, source_org: str | None) -> tuple[str, ...]:
    if source_org is None:
        return parsed.orgs
    if not parsed.orgs:
        return (source_org,)
    return tuple(org for org in parsed.orgs if org == source_org)


def _id_set(
    conn: psycopg.Connection[dict[str, Any]],
    table: str,
    clauses: list[sql.Composable],
    params: list[object],
) -> set[int]:
    if table not in ("tier2_observable_reality", "tier3_verified_wisdom", "tier4_cached_sources"):
        raise ValueError("tier table is not searchable")
    query = sql.SQL("SELECT id FROM {table} WHERE {where}").format(
        table=sql.Identifier(table),
        where=sql.SQL(" AND ").join(clauses),
    )
    found: set[int] = set()
    for row in _fetch(conn, query, params):
        if not isinstance(row, dict) or type(row.get("id")) is not int:
            raise ValueError("tier row id is missing")
        found.add(row["id"])
    return found


def _fetch(
    conn: psycopg.Connection[dict[str, Any]],
    query: sql.Composable,
    params: list[object],
) -> list[dict[str, Any]]:
    statement = query if isinstance(query, sql.SQL | sql.Composed) else sql.Composed([query])
    with conn.cursor() as cur:
        cur.execute(statement, tuple(params))
        fetched = cur.fetchall()
    rows: list[dict[str, Any]] = []
    for row in fetched:
        if not isinstance(row, dict):
            raise ValueError("tier row is missing")
        rows.append(row)
    return rows
