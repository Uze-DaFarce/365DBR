"""Read-only English verse search over verse_translations.text_tsv.

Scripture text and Tier 1 / Tier 2 flags come back through retrieval.py.
This module does not attach attributions itself.

The result means the word is written. It does not mean God said it.

Tokenization is the PostgreSQL ``english`` configuration already stored in
``verse_translations.text_tsv`` (``to_tsvector('english', text)``):

- Letters are lowercased.
- Stop words are removed. They leave gaps in the position numbers.
- Remaining words are Snowball-stemmed to lexemes.

Modes, all fail-closed:

- ``PHRASE``: ``phraseto_tsquery('english', query)``. Lexemes must occur in
  order. Stop-word gaps are kept as phrase distance.
- ``AND``: ``plainto_tsquery('english', query)``. Every lexeme must occur.
  Order does not matter.

``OR`` is rejected on this function. Pass 4, the weighted Boolean OR, is
``search_tier1`` only, and only after Passes 1–3 miss. Bleed must still
accept the literary unit.

``search_pericopes`` is Pass 2. Every query lexeme must occur somewhere in
the same literary unit. A unit may cross a chapter. The score uses the same
cover formula on the unit's joined text. The cascade cites a verse inside
that unit that contains the matched lexemes. It does not cite the unit's
opening verse when that verse does not contain them.

An empty query, a query that yields no lexemes, an unknown mode, an unknown
translation, or a limit below 1 raises ``ValueError``. ``LSB`` is accepted
only when ``allow_lsb=True``. ``search_verses`` and ``search_pericopes`` do
not search ``WEB``. ``search_tier1`` may still match a ``verse_id`` when
KJV, LSV, YLT, and WEB together cover the query. ``LSB`` is never one of
those codes. ``pg_trgm`` is installed for annotation values and is not used
here. There is no trigram index on verse text.

``search_tier1`` is the Tier 1 cascade. Pass 1 is ``phraseto_tsquery`` over
KJV, LSV, and YLT, plus an optional consecutive original lemma or surface
sequence. Pass 2 is ``search_pericopes`` when the terms are not already inside
a Pass 1 verse. Pass 3 adds the other side of a Level 1A quote (``source =
'vault-level-1a'`` and ``ref_type = 'explicit_quote'``). The external
cross-reference table is not read. Each hit includes its literary unit and at
least three verses of context on each side when the book has them, the Tier 1
speaker row (a missing row is unknown), and the veracity flag. No hits from
Passes 1–3 opens Pass 4, a weighted Boolean OR inside a literary unit. Weak
verbs (began, come, went, and their stems) are not meaningful lexemes. A
lexeme that is written anywhere in Tier 1 must still be present in the unit;
Pass 4 does not trade a real subject such as evolution for those weak verbs.
A required ``+term`` and a quoted phrase must occur in the returned verse.
Bleed rejects a unit that does not carry at least two thirds of the meaningful
lexemes. If Bleed rejects every candidate, the status is ``silent`` and those
rows are not returned. Lower tiers stay closed.

Score of a matching verse:

    m = number of distinct query lexemes present in text_tsv
    span = max(earliest position of each matched lexeme)
           - min(earliest position of each matched lexeme)
           + 1
    score = round_half_up(m * (span + 1) / span, 6)

``m * (span + 1) / span`` is ``m + m / span``. A tighter cover scores higher.
The rounded value is then converted to ``float``. ``cover_score`` is that
formula.

Order is score descending, then ``books.order_canonical``, chapter, verse,
and ``verse_id`` ascending. The same arguments return the same order.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, LiteralString, cast

from .connection import get_connection
from .lexical import verse_in_testament
from .normalize import QUANTITY_WORDS, NormalizedQuery, literal_surface_tokens, normalize_query, plural_gods_in
from .retrieval import VerifiedVerse, retrieve_verified_passage, retrieve_verified_verse
from .veracity import SourceName
from .word import _query_key, _token_key_sql, token_key

SearchMode = Literal["PHRASE", "AND"]
ALLOWED_TRANSLATIONS: tuple[str, ...] = ("KJV", "LSV", "YLT", "LSB")
_TIER1: frozenset[str] = frozenset({"KJV", "LSV", "YLT"})
_QUANTUM: Decimal = Decimal("0.000001")
# Canonical order puts OT Saul ahead of NT Saul. A scoped alias search
# over-fetches so the limit trim does not drop the other testament.
_SCOPED_FETCH = 1000

_FLAG_SQL: LiteralString = """
SELECT allow_tier1_logic, is_non_commercial_only
FROM translations
WHERE code = %s
"""
_LEXEME_SQL: LiteralString = """
SELECT count(*)::int AS lexeme_count
FROM unnest(to_tsvector('english', %s))
"""
_SEARCH_HEAD: LiteralString = """
WITH input AS (
    SELECT
        """
_PHRASE_QUERY: LiteralString = "phraseto_tsquery('english', %s)"
_AND_QUERY: LiteralString = "plainto_tsquery('english', %s)"
_SEARCH_TAIL: LiteralString = """ AS query,
        to_tsvector('english', %s) AS lexemes
),
matched_verses AS (
    SELECT
        vs.id AS verse_id,
        vs.book_code AS book,
        vs.chapter,
        vs.verse,
        b.order_canonical,
        vt.text_tsv
    FROM verse_translations AS vt
    JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
    JOIN verses AS vs ON vs.id = vt.verse_id
    JOIN books AS b ON b.code = vs.book_code
    CROSS JOIN input AS i
    WHERE vt.text_tsv @@ i.query
      AND (%s = '' OR vt.text ~* %s)
),
scored AS (
    SELECT
        mv.verse_id,
        mv.book,
        mv.chapter,
        mv.verse,
        mv.order_canonical,
        cover.matched,
        cover.span,
        round((cover.matched::numeric * (cover.span::numeric + 1)) / cover.span::numeric, 6) AS score_key
    FROM matched_verses AS mv
    CROSS JOIN input AS i
    CROSS JOIN LATERAL (
        SELECT
            count(*)::int AS matched,
            (max(u.positions[1]) - min(u.positions[1]) + 1)::int AS span
        FROM unnest(mv.text_tsv) AS u(lexeme, positions, weights)
        WHERE u.lexeme IN (SELECT lexeme FROM unnest(i.lexemes))
    ) AS cover
)
SELECT
    verse_id,
    book,
    chapter,
    verse,
    order_canonical,
    matched,
    span,
    score_key
FROM scored
ORDER BY score_key DESC NULLS LAST, order_canonical ASC, chapter ASC, verse ASC, verse_id ASC
LIMIT %s
"""
_SEARCH_SQL: dict[SearchMode, LiteralString] = {
    "PHRASE": _SEARCH_HEAD + _PHRASE_QUERY + _SEARCH_TAIL,
    "AND": _SEARCH_HEAD + _AND_QUERY + _SEARCH_TAIL,
}
_WINDOW_SQL: LiteralString = """
WITH ordered AS (
    SELECT
        vs.id AS verse_id,
        vs.book_code AS book,
        vs.chapter,
        vs.verse,
        row_number() OVER (ORDER BY vs.verse_order, vs.id) AS n
    FROM verses AS vs
    WHERE vs.book_code = %s
),
anchor AS (
    SELECT n
    FROM ordered
    WHERE verse_id = %s
)
SELECT
    ordered.verse_id,
    ordered.book,
    ordered.chapter,
    ordered.verse
FROM ordered
CROSS JOIN anchor
WHERE ordered.n BETWEEN anchor.n - %s AND anchor.n + %s
ORDER BY ordered.n
"""
_HIT_COLUMNS = frozenset(
    {
        "verse_id",
        "book",
        "chapter",
        "verse",
        "order_canonical",
        "matched",
        "span",
        "score_key",
    }
)
_FLAG_COLUMNS = frozenset({"allow_tier1_logic", "is_non_commercial_only"})
_WINDOW_COLUMNS = frozenset({"verse_id", "book", "chapter", "verse"})


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One ranked verse and the verified passage around it.

    ``passage`` is the context window in canonical order. With no context it
    is a one-tuple of ``verse``. ``verse`` is the hit inside ``passage``.
    ``score`` is ``cover_score(matched_lexemes, span)``.
    """

    score: float
    matched_lexemes: int
    span: int
    verse: VerifiedVerse
    passage: tuple[VerifiedVerse, ...]


@dataclass(frozen=True, slots=True)
class _Request:
    query: str
    mode: SearchMode
    translation: str
    limit: int
    veracity_source: SourceName
    context_before: int
    context_after: int


@dataclass(frozen=True, slots=True)
class _Row:
    verse_id: str
    book: str
    chapter: int
    verse: int
    order_canonical: int
    matched: int
    span: int
    score: Decimal
    window_ids: tuple[str, ...] | None
    window_start: tuple[int, int] | None
    window_end: tuple[int, int] | None


def cover_score(matched_lexemes: int, span: int) -> float:
    """``round_half_up(m * (span + 1) / span, 6)`` as a float.

    ``m`` is the number of distinct matched query lexemes. ``span`` is the
    inclusive distance from the earliest of those lexemes' first positions
    to the latest. Both are integers >= 1.
    """
    return float(_score_decimal(matched_lexemes, span))


def search_verses(
    query: str,
    mode: str = "PHRASE",
    translation: str = "KJV",
    *,
    limit: int = 20,
    allow_lsb: bool = False,
    veracity_source: str = "static",
    context_before: int = 0,
    context_after: int = 0,
) -> list[SearchHit]:
    """Ranked English hits with verified text and veracity.

    Default translation is KJV. LSB requires ``allow_lsb=True``.
    ``veracity_source`` is passed through to ``retrieve_verified_verse`` and,
    when a context window is requested, to ``retrieve_verified_passage``.
    Context stays inside the hit's book. A window that would pass the start
    or end of the book is clamped. No hits returns an empty list.
    """
    request = _request(
        query,
        mode,
        translation,
        limit,
        allow_lsb,
        veracity_source,
        context_before,
        context_after,
    )
    rows = _fetch_rows(request)
    return [_enrich(row, request.translation, request.veracity_source) for row in rows]


def _request(
    query: object,
    mode: object,
    translation: object,
    limit: object,
    allow_lsb: object,
    veracity_source: object,
    context_before: object,
    context_after: object,
) -> _Request:
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    normalized = query.strip()
    if normalized == "":
        raise ValueError("query is empty")
    if not isinstance(allow_lsb, bool):
        raise ValueError("allow_lsb must be a boolean")
    return _Request(
        normalized,
        _mode(mode),
        _translation(translation, allow_lsb),
        _limit(limit),
        _source(veracity_source),
        _context(context_before, "context_before"),
        _context(context_after, "context_after"),
    )


def _mode(value: object) -> SearchMode:
    if value == "PHRASE":
        return "PHRASE"
    if value == "AND":
        return "AND"
    raise ValueError("mode must be PHRASE or AND; weighted OR is search_tier1 Pass 4")


def _source(value: object) -> SourceName:
    if value == "static":
        return "static"
    if value == "postgres":
        return "postgres"
    raise ValueError("veracity_source must be 'static' or 'postgres'")


def _translation(translation: object, allow_lsb: bool) -> str:
    if not isinstance(translation, str):
        raise ValueError("translation must be a translation code")
    code = translation.strip().upper()
    if code not in ALLOWED_TRANSLATIONS:
        raise ValueError("translation must be one of KJV, LSV, YLT, LSB")
    if code == "LSB" and allow_lsb is not True:
        raise ValueError("LSB is display-only; pass allow_lsb=True")
    return code


def _limit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("limit must be an integer >= 1")
    return value


def _context(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be an integer >= 0")
    return value


def _score_decimal(matched: int, span: int) -> Decimal:
    if isinstance(matched, bool) or not isinstance(matched, int) or matched < 1:
        raise ValueError("matched_lexemes must be an integer >= 1")
    if isinstance(span, bool) or not isinstance(span, int) or span < 1:
        raise ValueError("span must be an integer >= 1")
    value = (Decimal(matched) * (Decimal(span) + 1)) / Decimal(span)
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _fetch_rows(request: _Request) -> list[_Row]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_FLAG_SQL, (request.translation,))
            flag_rows = cur.fetchall()
            _require_translation_flags(flag_rows, request.translation)
            cur.execute(_LEXEME_SQL, (request.query,))
            lexeme_count = _lexeme_count(cur.fetchall())
            gods_pattern = r"\mgods\M" if plural_gods_in(request.query) else ""
            cur.execute(
                _SEARCH_SQL[request.mode],
                (request.query, request.query, request.translation, gods_pattern, gods_pattern, request.limit),
            )
            rows = [
                _hit_row(item, index, lexeme_count) for index, item in enumerate(cur.fetchall(), start=1)
            ]
            _require_order(rows)
            if request.context_before == 0 and request.context_after == 0:
                return rows
            widened: list[_Row] = []
            for row in rows:
                cur.execute(_WINDOW_SQL, (row.book, row.verse_id, request.context_before, request.context_after))
                widened.append(_with_window(row, cur.fetchall()))
            return widened
    finally:
        conn.close()


def _require_translation_flags(fetched: Sequence[object], code: str) -> None:
    if len(fetched) != 1:
        raise ValueError(f"No translation row for {code}")
    mapping = _mapping(fetched[0], "translation")
    if set(mapping) != _FLAG_COLUMNS:
        raise ValueError("Unexpected translation columns")
    tier1 = _boolean(mapping["allow_tier1_logic"], "allow_tier1_logic")
    noncommercial = _boolean(mapping["is_non_commercial_only"], "is_non_commercial_only")
    if code in _TIER1:
        if tier1 is not True or noncommercial is not False:
            raise ValueError(f"{code} is not enabled for Tier 1 search")
        return
    if code == "LSB":
        if tier1 is not False or noncommercial is not True:
            raise ValueError("LSB flags in the vault are not display-only")
        return
    raise ValueError(f"{code} is not enabled for search")


def _lexeme_count(fetched: Sequence[object]) -> int:
    if len(fetched) != 1:
        raise ValueError("lexeme count failed")
    mapping = _mapping(fetched[0], "lexemes")
    if set(mapping) != {"lexeme_count"}:
        raise ValueError("Unexpected lexeme columns")
    count = _whole(mapping["lexeme_count"], "lexeme_count", minimum=0)
    if count == 0:
        raise ValueError("query has no searchable words")
    return count


def _hit_row(item: object, index: int, lexeme_count: int) -> _Row:
    where = f"search row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _HIT_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    _require_verse_key(verse_id, book, chapter, verse)
    matched = _whole(mapping["matched"], f"{where} matched", minimum=0)
    if matched < 1:
        raise ValueError(f"Search hit matched no query lexemes at {verse_id}")
    if matched != lexeme_count:
        raise ValueError(f"Search hit is missing a query lexeme at {verse_id}")
    span = _whole(mapping["span"], f"{where} span", minimum=1)
    score = _score_decimal(matched, span)
    stored = mapping["score_key"]
    if not isinstance(stored, Decimal) or stored != score:
        raise ValueError(f"Score formula mismatch at {verse_id}")
    return _Row(
        verse_id=verse_id,
        book=book,
        chapter=chapter,
        verse=verse,
        order_canonical=_whole(mapping["order_canonical"], f"{where} order_canonical", minimum=1),
        matched=matched,
        span=span,
        score=score,
        window_ids=None,
        window_start=None,
        window_end=None,
    )


def _require_order(rows: list[_Row]) -> None:
    seen: set[str] = set()
    previous: tuple[Decimal, int, int, int, str] | None = None
    for row in rows:
        if row.verse_id in seen:
            raise ValueError(f"Duplicate search hit {row.verse_id}")
        seen.add(row.verse_id)
        key = (-row.score, row.order_canonical, row.chapter, row.verse, row.verse_id)
        if previous is not None and key < previous:
            raise ValueError(f"Search order is not deterministic at {row.verse_id}")
        previous = key


def _with_window(row: _Row, fetched: Sequence[object]) -> _Row:
    if not fetched:
        raise ValueError(f"Context window missed {row.verse_id}")
    parsed = [_window_verse(item, index) for index, item in enumerate(fetched, start=1)]
    ids = tuple(item[0] for item in parsed)
    if len(ids) != len(set(ids)) or row.verse_id not in ids:
        raise ValueError(f"Context window missed {row.verse_id}")
    if parsed[0][1] != row.book or parsed[-1][1] != row.book:
        raise ValueError(f"Context window left {row.book} at {row.verse_id}")
    anchor = next(item for item in parsed if item[0] == row.verse_id)
    if anchor[2] != row.chapter or anchor[3] != row.verse:
        raise ValueError(f"Context window moved {row.verse_id}")
    start = parsed[0]
    end = parsed[-1]
    if (start[2], start[3]) > (end[2], end[3]):
        raise ValueError(f"Context window is reversed at {row.verse_id}")
    return _Row(
        verse_id=row.verse_id,
        book=row.book,
        chapter=row.chapter,
        verse=row.verse,
        order_canonical=row.order_canonical,
        matched=row.matched,
        span=row.span,
        score=row.score,
        window_ids=ids,
        window_start=(start[2], start[3]),
        window_end=(end[2], end[3]),
    )


def _window_verse(item: object, index: int) -> tuple[str, str, int, int]:
    where = f"window row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _WINDOW_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    _require_verse_key(verse_id, book, chapter, verse)
    return verse_id, book, chapter, verse


def _enrich(row: _Row, translation: str, source: SourceName) -> SearchHit:
    if row.window_ids is None or row.window_start is None or row.window_end is None:
        verse = retrieve_verified_verse(row.verse_id, translation=translation, veracity_source=source)
        passage = (verse,)
    else:
        loaded = retrieve_verified_passage(
            row.book,
            row.window_start[0],
            row.window_start[1],
            row.window_end[0],
            row.window_end[1],
            translation=translation,
            veracity_source=source,
        )
        if tuple(item.verse_id for item in loaded) != row.window_ids:
            raise ValueError(f"Context window does not match canonical verses at {row.verse_id}")
        found = [item for item in loaded if item.verse_id == row.verse_id]
        if len(found) != 1:
            raise ValueError(f"Context window missed {row.verse_id}")
        verse = found[0]
        passage = tuple(loaded)
    if verse.verse_id != row.verse_id or verse.translation != translation or verse.book != row.book:
        raise ValueError(f"Verified verse does not match the search hit {row.verse_id}")
    if verse not in passage:
        raise ValueError(f"Verified passage does not contain {row.verse_id}")
    return SearchHit(
        score=float(row.score),
        matched_lexemes=row.matched,
        span=row.span,
        verse=verse,
        passage=passage,
    )


def _require_verse_key(verse_id: str, book: str, chapter: int, verse: int) -> None:
    parts = verse_id.split(".")
    if len(parts) != 3 or parts[0] != book or parts[1] != str(chapter) or parts[2] != str(verse):
        raise ValueError(f"Verse key mismatch at {verse_id}")


def _mapping(item: object, where: str) -> dict[str, object]:
    if not isinstance(item, dict):
        raise ValueError(f"Expected object at {where}")
    mapping: dict[str, object] = {}
    for key, value in item.items():
        if not isinstance(key, str):
            raise ValueError(f"Expected string key at {where}")
        mapping[key] = value
    return mapping


def _label(value: object, where: str) -> str:
    if not isinstance(value, str) or value == "" or value != value.strip() or any(char in value for char in "\r\n\x00"):
        raise ValueError(f"Expected text at {where}")
    return value


def _whole(value: object, where: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"Expected integer >= {minimum} at {where}")
    return value


def _boolean(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"Expected boolean at {where}")
    return value


_PERICOPE_SOURCES = frozenset({"wlc_masoretic", "grctr_usx", "kjv_usfm_stanza", "kjv_usfm_p"})
_PERICOPE_SQL: LiteralString = """
WITH input AS (
    SELECT
        plainto_tsquery('english', %s) AS query,
        to_tsvector('english', %s) AS lexemes
),
query_lexemes AS MATERIALIZED (
    SELECT u.lexeme
    FROM input AS i
    CROSS JOIN LATERAL unnest(i.lexemes) AS u(lexeme, positions, weights)
),
verse_hits AS (
    SELECT luv.unit_id, ql.lexeme
    FROM literary_unit_verses AS luv
    JOIN verse_translations AS vt ON vt.verse_id = luv.verse_id
    JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
    JOIN query_lexemes AS ql ON TRUE
    WHERE EXISTS (
        SELECT 1
        FROM unnest(vt.text_tsv) AS w(lexeme, positions, weights)
        WHERE w.lexeme = ql.lexeme
    )
    GROUP BY luv.unit_id, ql.lexeme
),
complete_units AS MATERIALIZED (
    SELECT unit_id
    FROM verse_hits
    GROUP BY unit_id
    HAVING count(*) = (SELECT count(*) FROM query_lexemes)
),
unit_docs AS MATERIALIZED (
    SELECT
        lu.unit_id,
        lu.book_code AS book,
        lu.unit_index,
        lu.start_verse_id,
        lu.end_verse_id,
        lu.crosses_chapter,
        lu.primary_source,
        lu.kjv_confirmed,
        b.order_canonical,
        to_tsvector(
            'english',
            string_agg(vt.text, ' ' ORDER BY vs.chapter, vs.verse, vs.id)
        ) AS doc
    FROM complete_units AS cu
    JOIN literary_units AS lu ON lu.unit_id = cu.unit_id
    JOIN literary_unit_verses AS luv ON luv.unit_id = lu.unit_id
    JOIN verses AS vs ON vs.id = luv.verse_id
    JOIN verse_translations AS vt ON vt.verse_id = vs.id
    JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
    JOIN books AS b ON b.code = lu.book_code
    GROUP BY
        lu.unit_id,
        lu.book_code,
        lu.unit_index,
        lu.start_verse_id,
        lu.end_verse_id,
        lu.crosses_chapter,
        lu.primary_source,
        lu.kjv_confirmed,
        b.order_canonical
    HAVING count(vt.text) = count(*)
),
scored AS (
    SELECT
        ud.unit_id,
        ud.book,
        ud.unit_index,
        ud.start_verse_id,
        ud.end_verse_id,
        ud.crosses_chapter,
        ud.primary_source,
        ud.kjv_confirmed,
        ud.order_canonical,
        cover.matched,
        cover.span,
        round(
            (cover.matched::numeric * (cover.span::numeric + 1)) / cover.span::numeric,
            6
        ) AS score_key
    FROM unit_docs AS ud
    CROSS JOIN input AS i
    CROSS JOIN LATERAL (
        SELECT
            count(*)::int AS matched,
            (max(u.positions[1]) - min(u.positions[1]) + 1)::int AS span
        FROM unnest(ud.doc) AS u(lexeme, positions, weights)
        WHERE u.lexeme IN (SELECT lexeme FROM query_lexemes)
    ) AS cover
    WHERE ud.doc @@ i.query
      AND cover.matched = (SELECT count(*)::int FROM query_lexemes)
      AND cover.span >= 1
)
SELECT *
FROM (
(
    SELECT
        'hit'::text AS kind,
        unit_id,
        book,
        unit_index,
        start_verse_id,
        end_verse_id,
        crosses_chapter,
        primary_source,
        kjv_confirmed,
        order_canonical,
        matched,
        span,
        score_key
    FROM scored
    ORDER BY score_key DESC NULLS LAST, order_canonical ASC, unit_index ASC, unit_id ASC
    LIMIT %s
)
UNION ALL
(
    SELECT
        'bad'::text AS kind,
        ud.unit_id,
        NULL::text AS book,
        NULL::int AS unit_index,
        NULL::text AS start_verse_id,
        NULL::text AS end_verse_id,
        NULL::bool AS crosses_chapter,
        NULL::text AS primary_source,
        NULL::bool AS kjv_confirmed,
        NULL::int AS order_canonical,
        cover.matched,
        NULL::int AS span,
        NULL::numeric AS score_key
    FROM unit_docs AS ud
    CROSS JOIN LATERAL (
        SELECT count(*)::int AS matched
        FROM unnest(ud.doc) AS u(lexeme, positions, weights)
        WHERE u.lexeme IN (SELECT lexeme FROM query_lexemes)
    ) AS cover
    WHERE cover.matched <> (SELECT count(*)::int FROM query_lexemes)
    LIMIT 1
)
) AS pericope_rows
ORDER BY kind ASC, score_key DESC NULLS LAST, order_canonical ASC NULLS LAST, unit_index ASC NULLS LAST, unit_id ASC
"""
_MEMBER_SQL: LiteralString = """
SELECT
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse
FROM literary_unit_verses AS luv
JOIN verses AS vs ON vs.id = luv.verse_id
WHERE luv.unit_id = %s
ORDER BY vs.chapter, vs.verse, vs.id
"""
_RANGE_SQL: LiteralString = """
SELECT
    vs.id AS verse_id,
    vs.chapter,
    vs.verse,
    (vt.verse_id IS NOT NULL) AS has_text
FROM verses AS vs
LEFT JOIN translations AS t ON t.code = %s
LEFT JOIN verse_translations AS vt
    ON vt.verse_id = vs.id AND vt.translation_id = t.id
WHERE vs.book_code = %s
  AND (vs.chapter, vs.verse) >= (%s, %s)
  AND (vs.chapter, vs.verse) <= (%s, %s)
ORDER BY vs.chapter, vs.verse, vs.id
"""
_PERICOPE_COLUMNS = frozenset(
    {
        "kind",
        "unit_id",
        "book",
        "unit_index",
        "start_verse_id",
        "end_verse_id",
        "crosses_chapter",
        "primary_source",
        "kjv_confirmed",
        "order_canonical",
        "matched",
        "span",
        "score_key",
    }
)
_MEMBER_COLUMNS = frozenset({"verse_id", "book", "chapter", "verse"})
_RANGE_COLUMNS = frozenset({"verse_id", "chapter", "verse", "has_text"})


@dataclass(frozen=True, slots=True)
class PericopeSearchHit:
    """One literary unit whose verses together contain every query lexeme.

    ``passage`` is that unit's verses in canonical order, loaded through
    ``retrieve_verified_passage``. A versification gap is not filled with a
    verse from another unit. The passage verse ids are the unit's verses.
    ``score`` is ``cover_score(matched_lexemes, span)`` on the joined text.
    """

    score: float
    matched_lexemes: int
    span: int
    unit_id: str
    book: str
    unit_index: int
    start_verse_id: str
    end_verse_id: str
    crosses_chapter: bool
    primary_source: str
    kjv_confirmed: bool
    passage: tuple[VerifiedVerse, ...]


@dataclass(frozen=True, slots=True)
class _Run:
    start_chapter: int
    start_verse: int
    end_chapter: int
    end_verse: int
    verse_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _PericopeRow:
    unit_id: str
    book: str
    unit_index: int
    start_verse_id: str
    end_verse_id: str
    crosses_chapter: bool
    primary_source: str
    kjv_confirmed: bool
    order_canonical: int
    matched: int
    span: int
    score: Decimal
    member_ids: tuple[str, ...]
    runs: tuple[_Run, ...]


def search_pericopes(
    query: str,
    *,
    translation: str = "KJV",
    limit: int = 20,
    veracity_source: SourceName = "static",
    allow_lsb: bool = False,
) -> list[PericopeSearchHit]:
    """Ranked literary units that contain every query lexeme.

    This is pericope-bounded AND. Lexemes may sit in different verses, including
    across a chapter boundary inside one unit. Order is score descending, then
    ``books.order_canonical``, ``unit_index``, and ``unit_id``. LSB requires
    ``allow_lsb=True``. ``WEB`` is not searchable. An empty query, a query with
    no lexemes, an unknown translation, or a limit below 1 raises ``ValueError``.
    """
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    normalized = query.strip()
    if normalized == "":
        raise ValueError("query is empty")
    if not isinstance(allow_lsb, bool):
        raise ValueError("allow_lsb must be a boolean")
    code = _translation(translation, allow_lsb)
    row_limit = _limit(limit)
    source = _source(veracity_source)
    rows = _fetch_pericopes(normalized, code, row_limit)
    return [_enrich_pericope(row, code, source) for row in rows]


def _fetch_pericopes(query: str, translation: str, limit: int) -> list[_PericopeRow]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_FLAG_SQL, (translation,))
            _require_translation_flags(cur.fetchall(), translation)
            cur.execute(_LEXEME_SQL, (query,))
            lexeme_count = _lexeme_count(cur.fetchall())
            cur.execute(_PERICOPE_SQL, (query, query, translation, translation, limit))
            fetched = cur.fetchall()
            hits = [_pericope_hit(item, index, lexeme_count) for index, item in enumerate(fetched, start=1)]
            _require_pericope_order(hits)
            return [_with_members(cur, hit, translation) for hit in hits]
    finally:
        conn.close()


def _pericope_hit(item: object, index: int, lexeme_count: int) -> _PericopeRow:
    where = f"pericope row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _PERICOPE_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    kind = _label(mapping["kind"], f"{where} kind")
    unit_id = _label(mapping["unit_id"], f"{where} unit_id")
    if kind == "bad":
        raise ValueError(f"Unit document dropped a query lexeme at {unit_id}")
    if kind != "hit":
        raise ValueError(f"Unexpected pericope row {kind}")
    book = _label(mapping["book"], f"{where} book")
    unit_index = _whole(mapping["unit_index"], f"{where} unit_index", minimum=1)
    start_verse_id = _label(mapping["start_verse_id"], f"{where} start_verse_id")
    end_verse_id = _label(mapping["end_verse_id"], f"{where} end_verse_id")
    _require_verse_key(start_verse_id, book, *_chapter_verse(start_verse_id, where))
    _require_verse_key(end_verse_id, book, *_chapter_verse(end_verse_id, where))
    source = _label(mapping["primary_source"], f"{where} primary_source")
    if source not in _PERICOPE_SOURCES:
        raise ValueError(f"Unexpected literary-unit source at {unit_id}")
    if unit_id != f"{book}.{unit_index:04d}":
        raise ValueError(f"Unit id mismatch at {unit_id}")
    matched = _whole(mapping["matched"], f"{where} matched", minimum=1)
    if matched != lexeme_count:
        raise ValueError(f"Pericope hit is missing a query lexeme at {unit_id}")
    span = _whole(mapping["span"], f"{where} span", minimum=1)
    score = _score_decimal(matched, span)
    stored = mapping["score_key"]
    if not isinstance(stored, Decimal) or stored != score:
        raise ValueError(f"Score formula mismatch at {unit_id}")
    crosses = _boolean(mapping["crosses_chapter"], f"{where} crosses_chapter")
    start_chapter = _chapter_verse(start_verse_id, where)[0]
    end_chapter = _chapter_verse(end_verse_id, where)[0]
    if crosses is not (start_chapter != end_chapter):
        raise ValueError(f"crosses_chapter does not match the bounds at {unit_id}")
    return _PericopeRow(
        unit_id=unit_id,
        book=book,
        unit_index=unit_index,
        start_verse_id=start_verse_id,
        end_verse_id=end_verse_id,
        crosses_chapter=crosses,
        primary_source=source,
        kjv_confirmed=_boolean(mapping["kjv_confirmed"], f"{where} kjv_confirmed"),
        order_canonical=_whole(mapping["order_canonical"], f"{where} order_canonical", minimum=1),
        matched=matched,
        span=span,
        score=score,
        member_ids=(),
        runs=(),
    )


def _require_pericope_order(rows: list[_PericopeRow]) -> None:
    seen: set[str] = set()
    previous: tuple[Decimal, int, int, str] | None = None
    for row in rows:
        if row.unit_id in seen:
            raise ValueError(f"Duplicate pericope hit {row.unit_id}")
        seen.add(row.unit_id)
        key = (-row.score, row.order_canonical, row.unit_index, row.unit_id)
        if previous is not None and key < previous:
            raise ValueError(f"Pericope order is not deterministic at {row.unit_id}")
        previous = key


def _with_members(cur: Any, row: _PericopeRow, translation: str) -> _PericopeRow:
    cur.execute(_MEMBER_SQL, (row.unit_id,))
    members = [_member_verse(item, index, row) for index, item in enumerate(cur.fetchall(), start=1)]
    if not members:
        raise ValueError(f"Literary unit {row.unit_id} has no verses")
    if members[0][0] != row.start_verse_id or members[-1][0] != row.end_verse_id:
        raise ValueError(f"Literary unit bounds do not match its verses at {row.unit_id}")
    start = _chapter_verse(row.start_verse_id, row.unit_id)
    end = _chapter_verse(row.end_verse_id, row.unit_id)
    cur.execute(_RANGE_SQL, (translation, row.book, start[0], start[1], end[0], end[1]))
    ranged = [_range_verse(item, index) for index, item in enumerate(cur.fetchall(), start=1)]
    runs = _runs_for(row.unit_id, members, ranged)
    return _PericopeRow(
        unit_id=row.unit_id,
        book=row.book,
        unit_index=row.unit_index,
        start_verse_id=row.start_verse_id,
        end_verse_id=row.end_verse_id,
        crosses_chapter=row.crosses_chapter,
        primary_source=row.primary_source,
        kjv_confirmed=row.kjv_confirmed,
        order_canonical=row.order_canonical,
        matched=row.matched,
        span=row.span,
        score=row.score,
        member_ids=tuple(item[0] for item in members),
        runs=runs,
    )


def _member_verse(item: object, index: int, row: _PericopeRow) -> tuple[str, int, int]:
    where = f"{row.unit_id} member {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _MEMBER_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    if book != row.book:
        raise ValueError(f"Literary unit {row.unit_id} left {row.book}")
    _require_verse_key(verse_id, book, chapter, verse)
    return verse_id, chapter, verse


def _range_verse(item: object, index: int) -> tuple[str, int, int, bool]:
    where = f"range row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _RANGE_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    has_text = _boolean(mapping["has_text"], f"{where} has_text")
    _require_verse_key(verse_id, verse_id.split(".")[0], chapter, verse)
    return verse_id, chapter, verse, has_text


def _runs_for(
    unit_id: str,
    members: list[tuple[str, int, int]],
    ranged: list[tuple[str, int, int, bool]],
) -> tuple[_Run, ...]:
    member_ids = [item[0] for item in members]
    member_set = set(member_ids)
    if len(member_set) != len(member_ids):
        raise ValueError(f"Duplicate verse in literary unit {unit_id}")
    runs: list[list[tuple[str, int, int]]] = []
    current: list[tuple[str, int, int]] = []
    seen: list[str] = []
    for verse_id, chapter, verse, has_text in ranged:
        if verse_id not in member_set:
            if current:
                runs.append(current)
                current = []
            continue
        if not has_text:
            raise ValueError(f"Literary unit {unit_id} includes {verse_id} with no translation text")
        current.append((verse_id, chapter, verse))
        seen.append(verse_id)
    if current:
        runs.append(current)
    if seen != member_ids or not runs:
        raise ValueError(f"Literary unit {unit_id} is not a canonical verse range")
    built: list[_Run] = []
    for run in runs:
        built.append(
            _Run(
                start_chapter=run[0][1],
                start_verse=run[0][2],
                end_chapter=run[-1][1],
                end_verse=run[-1][2],
                verse_ids=tuple(item[0] for item in run),
            )
        )
    return tuple(built)


def _enrich_pericope(row: _PericopeRow, translation: str, source: SourceName) -> PericopeSearchHit:
    parts: list[VerifiedVerse] = []
    for run in row.runs:
        loaded = retrieve_verified_passage(
            row.book,
            run.start_chapter,
            run.start_verse,
            run.end_chapter,
            run.end_verse,
            translation=translation,
            veracity_source=source,
        )
        if tuple(item.verse_id for item in loaded) != run.verse_ids:
            raise ValueError(f"Verified passage does not match literary unit {row.unit_id}")
        parts.extend(loaded)
    passage = tuple(parts)
    if tuple(item.verse_id for item in passage) != row.member_ids:
        raise ValueError(f"Verified passage does not match literary unit {row.unit_id}")
    if not passage or passage[0].verse_id != row.start_verse_id or passage[-1].verse_id != row.end_verse_id:
        raise ValueError(f"Verified passage bounds do not match {row.unit_id}")
    if any(item.book != row.book or item.translation != translation for item in passage):
        raise ValueError(f"Verified passage left {row.book} at {row.unit_id}")
    return PericopeSearchHit(
        score=float(row.score),
        matched_lexemes=row.matched,
        span=row.span,
        unit_id=row.unit_id,
        book=row.book,
        unit_index=row.unit_index,
        start_verse_id=row.start_verse_id,
        end_verse_id=row.end_verse_id,
        crosses_chapter=row.crosses_chapter,
        primary_source=row.primary_source,
        kjv_confirmed=row.kjv_confirmed,
        passage=passage,
    )


def _chapter_verse(verse_id: str, where: str) -> tuple[int, int]:
    parts = verse_id.split(".")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        raise ValueError(f"Verse key mismatch at {where}")
    return int(parts[1]), int(parts[2])


TIER1_CORPORA: tuple[str, ...] = ("KJV", "LSV", "YLT")
# WEB is commercially safe and display-only in the translations table.
# Tier 1 logic includes it by this explicit list. LSB is non-commercial
# and is excluded by both the list and is_non_commercial_only.
TIER1_LOGIC_CODES: tuple[str, ...] = ("KJV", "LSV", "YLT", "WEB")
_LEVEL_1A_SOURCE = "vault-level-1a"
_LEVEL_1A_REF_TYPE = "explicit_quote"
_MIN_CONTEXT = 3
_MAX_ORIGINAL_TOKENS = 12
_CORPUS_RANK = {code: index for index, code in enumerate(TIER1_CORPORA)}

_SPOT_SQL: LiteralString = """
SELECT
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse,
    vs.verse_order,
    b.order_canonical
FROM verses AS vs
JOIN books AS b ON b.code = vs.book_code
WHERE vs.id = ANY(%s)
"""
# Order by chapter and verse, the same order retrieve_verified_passage returns.
# Shared verse_order from Hebrew and English numbering is not a canonical sequence.
# Stubs with no KJV, LSV, or YLT text stay in the span so a context run splits
# instead of loading a null row.
_UNIT_CONTEXT_SQL: LiteralString = """
SELECT
    lu.unit_id,
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse,
    vs.verse_order
FROM literary_unit_verses AS anchor
JOIN literary_units AS lu ON lu.unit_id = anchor.unit_id
JOIN literary_unit_verses AS member ON member.unit_id = lu.unit_id
JOIN verses AS vs ON vs.id = member.verse_id
WHERE anchor.verse_id = %s
  AND EXISTS (
    SELECT 1
    FROM verse_translations AS vt
    JOIN translations AS tr ON tr.id = vt.translation_id
    WHERE vt.verse_id = vs.id
      AND tr.code IN ('KJV', 'LSV', 'YLT')
      AND vt.text IS NOT NULL
      AND btrim(vt.text) <> ''
  )
ORDER BY lu.unit_id, vs.verse_order, vs.id
"""
_WINDOW_CONTEXT_SQL: LiteralString = """
SELECT
    near.id AS verse_id,
    near.book_code AS book,
    near.chapter,
    near.verse,
    near.verse_order
FROM verses AS hit
JOIN verses AS near
  ON near.book_code = hit.book_code
 AND near.verse_order BETWEEN hit.verse_order - %s AND hit.verse_order + %s
WHERE hit.id = %s
  AND EXISTS (
    SELECT 1
    FROM verse_translations AS vt
    JOIN translations AS tr ON tr.id = vt.translation_id
    WHERE vt.verse_id = near.id
      AND tr.code IN ('KJV', 'LSV', 'YLT')
      AND vt.text IS NOT NULL
      AND btrim(vt.text) <> ''
  )
ORDER BY near.verse_order, near.id
"""
_SPAN_SQL: LiteralString = """
SELECT
    vs.id AS verse_id,
    vs.book_code AS book,
    vs.chapter,
    vs.verse,
    vs.verse_order
FROM verses AS vs
WHERE vs.book_code = %s
  AND (vs.chapter, vs.verse) >= (%s, %s)
  AND (vs.chapter, vs.verse) <= (%s, %s)
ORDER BY vs.chapter, vs.verse, vs.id
"""
_BRIDGE_SQL: LiteralString = """
SELECT
    cr.source_start,
    cr.source_end,
    cr.target_start,
    cr.target_end,
    cr.ref_type,
    cr.citation_formula,
    cr.source AS record_source,
    ss.book_code AS source_book,
    ss.verse_order AS source_start_order,
    se.book_code AS source_end_book,
    se.verse_order AS source_end_order,
    ts.book_code AS target_book,
    ts.verse_order AS target_start_order,
    te.book_code AS target_end_book,
    te.verse_order AS target_end_order
FROM cross_references AS cr
JOIN verses AS ss ON ss.id = cr.source_start
JOIN verses AS se ON se.id = cr.source_end
JOIN verses AS ts ON ts.id = cr.target_start
JOIN verses AS te ON te.id = cr.target_end
WHERE cr.source = %s
  AND cr.ref_type = %s
ORDER BY ss.verse_order, ss.id, ts.verse_order, ts.id, cr.ref_type
"""
_TOKEN_WINDOW_SQL: LiteralString = """
SELECT verse_id, word_order, language, lemma, surface_text
FROM original_tokens
WHERE verse_id = ANY(%s)
ORDER BY verse_id, word_order
"""
_SPOT_COLUMNS = frozenset({"verse_id", "book", "chapter", "verse", "verse_order", "order_canonical"})
_UNIT_CONTEXT_COLUMNS = frozenset({"unit_id", "verse_id", "book", "chapter", "verse", "verse_order"})
_PLACE_COLUMNS = frozenset({"verse_id", "book", "chapter", "verse", "verse_order"})
_TOKEN_COLUMNS = frozenset({"verse_id", "word_order", "language", "lemma", "surface_text"})
_BRIDGE_COLUMNS = frozenset(
    {
        "source_start",
        "source_end",
        "target_start",
        "target_end",
        "ref_type",
        "citation_formula",
        "record_source",
        "source_book",
        "source_start_order",
        "source_end_book",
        "source_end_order",
        "target_book",
        "target_start_order",
        "target_end_book",
        "target_end_order",
    }
)


@dataclass(frozen=True, slots=True)
class SpeakerMark:
    """One Tier 1 speaker row for the anchor verse.

    A hit with no row uses speaker_status ``unknown`` and an empty tuple.
    The speaker is never filled in as God.
    """

    verse_id: str
    word_order: int
    marker_class: str
    speaker: str
    basis: str


@dataclass(frozen=True, slots=True)
class Level1ABridge:
    """One Vault Level 1A explicit quote used by Pass 3."""

    source_start: str
    source_end: str
    target_start: str
    target_end: str
    ref_type: str
    citation_formula: str | None
    record_source: str


@dataclass(frozen=True, slots=True)
class Tier1Hit:
    """One cascade hit with speaker, veracity, and mandatory context.

    ``pass_id`` 1 is phrase or original sequence, 2 is pericope AND, 3 is
    the other side of a Level 1A quote, and 4 is the bleed-gated weighted OR.
    ``doctrinal_citation`` is false when the anchor or its context has an
    explicitly refuted statement.
    ``cited_as_god`` is true only for safe divine speech on the anchor, and
    never when the speaker row is missing or the context is refuted.
    """

    pass_id: int
    match: str
    score: float
    translation: str
    speaker_status: str
    speakers: tuple[SpeakerMark, ...]
    veracity_warning: bool
    doctrinal_citation: bool
    cited_as_god: bool
    verse: VerifiedVerse
    passage: tuple[VerifiedVerse, ...]
    unit_ids: tuple[str, ...]
    bridge: Level1ABridge | None


Pass4State = Literal["not-run", "weighted-or", "rejected", "none"]


@dataclass(frozen=True, slots=True)
class Tier1SearchResult:
    """Passes 1–4, or an explicit silent result.

    ``lower_tiers`` stays closed. ``pass4`` is ``not-run`` when an earlier pass
    already matched, ``weighted-or`` when Bleed kept a Pass 4 unit, ``rejected``
    when Bleed refused every candidate, and ``none`` when the weighted OR had
    nothing to score. The external cross-reference table is not a source.
    """

    status: str
    query: str
    original_sequence: tuple[str, ...]
    corpora: tuple[str, ...]
    hits: tuple[Tier1Hit, ...]
    lower_tiers: str
    pass4: Pass4State
    external_cross_references: str
    normalized_query: str = ""
    expansions_applied: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Spot:
    verse_id: str
    book: str
    chapter: int
    verse: int
    verse_order: int
    order_canonical: int


@dataclass(frozen=True, slots=True)
class _Link:
    source_start: str
    source_end: str
    target_start: str
    target_end: str
    ref_type: str
    citation_formula: str | None
    record_source: str
    source_book: str
    source_start_order: int
    source_end_order: int
    target_book: str
    target_start_order: int
    target_end_order: int


@dataclass(frozen=True, slots=True)
class _Direct:
    pass_id: int
    match: str
    score: float
    translation: str
    verse_id: str
    members: tuple[str, ...]
    unit_ids: tuple[str, ...]
    bridge: Level1ABridge | None


@dataclass(frozen=True, slots=True)
class PericopeRecall:
    """One literary unit whose title, summary, or Tier 1 text holds every story lexeme."""

    unit_id: str
    book: str
    unit_index: int
    start_verse_id: str
    end_verse_id: str
    title: str
    summary: str


_RECALL_FRAME = frozenset(
    {
        "a",
        "about",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "bible",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "like",
        "me",
        "of",
        "on",
        "or",
        "parable",
        "passage",
        "scripture",
        "scriptures",
        "story",
        "talk",
        "talks",
        "tell",
        "that",
        "the",
        "thing",
        "things",
        "this",
        "those",
        "to",
        "verse",
        "verses",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)
_RECALL_EDGE = ".,;:!?\"'”’()[]"
_RECALL_COLUMNS = frozenset(
    {"unit_id", "book", "unit_index", "start_verse_id", "end_verse_id", "title", "summary"}
)
_RECALL_SQL: LiteralString = """
WITH wanted AS (
    SELECT lexeme
    FROM unnest(to_tsvector('english', %s)) AS u(lexeme, positions, weights)
    WHERE length(u.lexeme) >= 3
      AND u.lexeme ~ '^[a-z][a-z0-9]*$'
),
verse_hits AS (
    SELECT luv.unit_id, vt.verse_id, w.lexeme
    FROM wanted AS w
    JOIN verse_translations AS vt
      ON EXISTS (
          SELECT 1
          FROM unnest(vt.text_tsv) AS token(lexeme, positions, weights)
          WHERE token.lexeme = w.lexeme
      )
    JOIN translations AS tr
      ON tr.id = vt.translation_id
     AND tr.code = ANY(%s)
    JOIN literary_unit_verses AS luv ON luv.verse_id = vt.verse_id
),
label_hits AS (
    SELECT lu.unit_id, w.lexeme
    FROM wanted AS w
    JOIN literary_units AS lu
      ON EXISTS (
          SELECT 1
          FROM unnest(
              to_tsvector(
                  'english',
                  COALESCE(lu.metadata->>'title', '') || ' ' || COALESCE(lu.metadata->>'summary', '')
              )
          ) AS token(lexeme, positions, weights)
          WHERE token.lexeme = w.lexeme
      )
),
hits AS (
    SELECT unit_id, lexeme FROM verse_hits
    UNION
    SELECT unit_id, lexeme FROM label_hits
)
SELECT
    lu.unit_id,
    lu.book_code AS book,
    lu.unit_index,
    lu.start_verse_id,
    lu.end_verse_id,
    COALESCE(lu.metadata->>'title', '') AS title,
    COALESCE(lu.metadata->>'summary', '') AS summary
FROM hits
JOIN literary_units AS lu ON lu.unit_id = hits.unit_id
JOIN verses AS start_vs ON start_vs.id = lu.start_verse_id
JOIN verses AS end_vs ON end_vs.id = lu.end_verse_id
GROUP BY
    lu.unit_id,
    lu.book_code,
    lu.unit_index,
    lu.start_verse_id,
    lu.end_verse_id,
    COALESCE(lu.metadata->>'title', ''),
    COALESCE(lu.metadata->>'summary', ''),
    start_vs.verse_order,
    end_vs.verse_order
HAVING count(DISTINCT hits.lexeme) = (SELECT count(*)::int FROM wanted)
   AND (SELECT count(*)::int FROM wanted) >= 2
ORDER BY (
        SELECT count(DISTINCT vh.verse_id)::int
        FROM verse_hits AS vh
        WHERE vh.unit_id = lu.unit_id
    ) DESC,
    (end_vs.verse_order - start_vs.verse_order) ASC,
    lu.unit_id ASC
LIMIT %s
"""


def recall_literary_units(query: str, *, limit: int = 5) -> tuple[PericopeRecall, ...]:
    """Find literary units whose title, summary, or Tier 1 text contains every story lexeme.

    Question words and the words ``scripture`` and ``parable`` are not required
    to occur in the unit. A query with fewer than two content words does not
    recall. Exact phrase search and Pass 4 Bleed are unchanged: callers run
    this only after Passes 1-3 miss.
    """
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    probe = _recall_probe(query)
    if probe.count(" ") < 1:
        return ()
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_RECALL_SQL, (probe, list(TIER1_CORPORA), _limit(limit)))
            fetched = cur.fetchall()
    finally:
        conn.close()
    return tuple(_recall_row(item, index) for index, item in enumerate(fetched, start=1))


def _recall_probe(query: str) -> str:
    kept: list[str] = []
    for raw in query.split():
        word = raw.strip(_RECALL_EDGE).casefold()
        if len(word) >= 3 and word not in _RECALL_FRAME:
            kept.append(word)
    return " ".join(kept)


def _recall_row(item: object, index: int) -> PericopeRecall:
    where = f"pericope recall row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _RECALL_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    book = _label(mapping["book"], f"{where} book")
    unit_index = _whole(mapping["unit_index"], f"{where} unit_index", minimum=1)
    unit_id = _label(mapping["unit_id"], f"{where} unit_id")
    if unit_id != f"{book}.{unit_index:04d}":
        raise ValueError(f"Unit id mismatch at {unit_id}")
    start_verse_id = _label(mapping["start_verse_id"], f"{where} start_verse_id")
    end_verse_id = _label(mapping["end_verse_id"], f"{where} end_verse_id")
    _require_verse_key(start_verse_id, book, *_chapter_verse(start_verse_id, where))
    _require_verse_key(end_verse_id, book, *_chapter_verse(end_verse_id, where))
    return PericopeRecall(
        unit_id=unit_id,
        book=book,
        unit_index=unit_index,
        start_verse_id=start_verse_id,
        end_verse_id=end_verse_id,
        title=_recall_text(mapping["title"], f"{where} title"),
        summary=_recall_text(mapping["summary"], f"{where} summary"),
    )


def _recall_text(value: object, where: str) -> str:
    if not isinstance(value, str) or any(char in value for char in "\r\n\x00"):
        raise ValueError(f"Expected text at {where}")
    return value.strip()


def load_anchor_hits(verse_ids: Sequence[str], *, veracity_source: str = "static") -> tuple[Tier1Hit, ...]:
    """Load Tier 1 hits for verses a concept or secular premise named directly."""
    if isinstance(verse_ids, str) or not isinstance(verse_ids, Sequence):
        raise ValueError("verse_ids must be a sequence of verse ids")
    source = _source(veracity_source)
    directs: list[_Direct] = []
    for verse_id in verse_ids:
        if not isinstance(verse_id, str) or verse_id.strip() == "":
            raise ValueError("verse_ids must be a sequence of verse ids")
        directs.append(
            _Direct(
                pass_id=1,
                match="scripture-equivalence",
                score=100.0,
                translation="KJV",
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(),
                bridge=None,
            )
        )
    if not directs:
        return ()
    return tuple(_enrich_directs(directs, source))


def _recall_hits(english: str, limit: int, source: SourceName, scope: str) -> list[Tier1Hit]:
    units = recall_literary_units(english, limit=limit)
    kept = [unit for unit in units if scope not in {"OT", "NT"} or verse_in_testament(unit.start_verse_id, scope)]
    anchors = _best_unit_verses(english, [unit.unit_id for unit in kept])
    directs: list[_Direct] = []
    for unit in kept:
        verse_id = anchors.get(unit.unit_id)
        if verse_id is None:
            continue
        if scope in {"OT", "NT"} and not verse_in_testament(verse_id, scope):
            continue
        directs.append(
            _Direct(
                pass_id=2,
                match="pericope",
                score=100.0,
                translation="KJV",
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(unit.unit_id,),
                bridge=None,
            )
        )
    if not directs:
        return []
    return _scope_hits(_enrich_directs(directs, source), scope)


def search_tier1(
    query: str,
    *,
    original_sequence: Sequence[str] | None = None,
    limit: int = 20,
    veracity_source: str = "static",
) -> Tier1SearchResult:
    """Run Tier 1 Passes 1–3, then story recall, then Pass 4.

    Display text stays on KJV, LSV, and YLT. A relational match may use WEB
    for the same ``verse_id`` when one literal has a query word the others
    lack. ``LSB`` is not queried. An original sequence is consecutive lemma
    or surface tokens in one language. When Passes 1-3 miss,
    ``recall_literary_units`` may return a unit whose title, summary, or
    Tier 1 text contains every remaining content lexeme, cited at a verse
    that contains those lexemes. Pass 4 still runs only after that recall
    misses. Pass 4 is a weighted Boolean OR inside a literary unit. Bleed
    drops a unit below the coverage gate. Zero kept hits returns status
    ``silent`` and does not open a lower tier.
    """
    normalized, sequence, english = _tier1_request(query, original_sequence)
    prepared = normalize_query(english) if english else None
    search_english = prepared.normalized if prepared is not None and prepared.normalized else english
    row_limit = _limit(limit)
    source = _source(veracity_source)
    phrase: dict[str, SearchHit] = {}
    pericopes: dict[str, PericopeSearchHit] = {}
    if search_english:
        for code in TIER1_CORPORA:
            for hit in search_verses(
                search_english,
                mode="PHRASE",
                translation=code,
                limit=row_limit,
                veracity_source=source,
            ):
                previous = phrase.get(hit.verse.verse_id)
                if previous is None or _better_corpus(hit.score, hit.verse.translation, previous.score, previous.verse.translation):
                    phrase[hit.verse.verse_id] = hit
            for hit in search_pericopes(search_english, translation=code, limit=row_limit, veracity_source=source):
                previous = pericopes.get(hit.unit_id)
                if previous is None or _better_corpus(
                    hit.score,
                    hit.passage[0].translation,
                    previous.score,
                    previous.passage[0].translation,
                ):
                    pericopes[hit.unit_id] = hit
    lemma_ids = _lemma_verse_ids(sequence) if sequence is not None else []
    lemma_score = cover_score(len(sequence), len(sequence)) if sequence is not None else 0.0
    scope = prepared.testament_scope if prepared is not None else ""
    phrase, pericopes, lemma_ids = _scope_candidates(phrase, pericopes, lemma_ids, scope)
    equivalence = _equivalence_hits(prepared, row_limit, source)
    relational = _relational_pairs(search_english, row_limit, scope) if search_english else ()
    directs = _directs(
        phrase,
        pericopes,
        lemma_ids,
        lemma_score,
        row_limit,
        equivalence,
        relational,
        search_english,
    )
    hits = _require_plural_gods(
        _retain_operators(_scope_hits(_enrich_directs(directs, source), scope), normalized),
        normalized,
    )
    audit_query, audit_notes = _normalization_audit(prepared, normalized)
    if hits:
        return _tier1_result(normalized, sequence, "speaks", tuple(hits), "not-run", audit_query, audit_notes)
    if plural_gods_in(normalized):
        # Stemmed english lexemes collapse gods into god. Do not open recall or Pass 4.
        surfaced = _surface_literal_hits(normalized, row_limit, source, scope)
        if surfaced:
            return _tier1_result(normalized, sequence, "speaks", tuple(surfaced), "not-run", audit_query, audit_notes)
        return _tier1_result(normalized, sequence, "silent", (), "not-run", audit_query, audit_notes)
    if not english:
        return _tier1_result(normalized, sequence, "silent", (), "not-run", audit_query, audit_notes)
    # Story recall uses the original English query and requires every content
    # lexeme in one literary unit. It does not replace an exact phrase hit,
    # and it does not relax the Pass 4 Bleed gate.
    recalled = _retain_operators(_recall_hits(english, row_limit, source, scope), normalized)
    if recalled:
        return _tier1_result(normalized, sequence, "speaks", tuple(recalled), "not-run", audit_query, audit_notes)
    # Pass 4 keeps the original English query. Abbreviation expansion is for
    # phrase and pericope search. A widened weighted OR would treat a proper
    # name such as "Mount Saint Helens" as shared Bible vocabulary.
    gated = _pass4_hits(english, row_limit, source)
    if gated is None:
        return _tier1_result(normalized, sequence, "silent", (), "none", audit_query, audit_notes)
    scoped_gate = _retain_operators(_scope_hits(gated, scope), normalized)
    if not scoped_gate:
        state: Pass4State = "none" if scope in {"OT", "NT"} and gated else "rejected"
        return _tier1_result(normalized, sequence, "silent", (), state, audit_query, audit_notes)
    return _tier1_result(normalized, sequence, "speaks", tuple(scoped_gate), "weighted-or", audit_query, audit_notes)


def _normalization_audit(prepared: NormalizedQuery | None, fallback: str) -> tuple[str, tuple[str, ...]]:
    if prepared is None:
        return fallback, ()
    return prepared.normalized or fallback, prepared.expansions_applied


def _scope_candidates(
    phrase: dict[str, SearchHit],
    pericopes: dict[str, PericopeSearchHit],
    lemma_ids: list[str],
    scope: str,
) -> tuple[dict[str, SearchHit], dict[str, PericopeSearchHit], list[str]]:
    """Drop the other testament before the limit trim."""
    if scope not in {"OT", "NT"}:
        return phrase, pericopes, lemma_ids
    kept_phrase = {verse_id: hit for verse_id, hit in phrase.items() if verse_in_testament(verse_id, scope)}
    kept_pericopes = {
        unit_id: hit for unit_id, hit in pericopes.items() if verse_in_testament(hit.start_verse_id, scope)
    }
    kept_lemmas = [verse_id for verse_id in lemma_ids if verse_in_testament(verse_id, scope)]
    return kept_phrase, kept_pericopes, kept_lemmas


def _scope_hits(hits: list[Tier1Hit], scope: str) -> list[Tier1Hit]:
    if scope not in {"OT", "NT"}:
        return hits
    return [hit for hit in hits if verse_in_testament(hit.verse.verse_id, scope)]


def _equivalence_hits(
    prepared: NormalizedQuery | None,
    limit: int,
    source: SourceName,
) -> tuple[tuple[str, float], ...]:
    if prepared is None or (not prepared.equivalence_queries and not prepared.anchor_verse_ids):
        return ()
    scope = prepared.testament_scope
    fetch_limit = max(limit, _SCOPED_FETCH) if scope in {"OT", "NT"} else limit
    scores: dict[str, float] = {}
    for alt in prepared.equivalence_queries:
        try:
            found = search_verses(alt, mode="AND", translation="KJV", limit=fetch_limit, veracity_source=source)
        except ValueError as exc:
            if "no searchable words" not in str(exc):
                raise
            continue
        for hit in found:
            if scope in {"OT", "NT"} and not verse_in_testament(hit.verse.verse_id, scope):
                continue
            previous = scores.get(hit.verse.verse_id)
            if previous is None or hit.score > previous:
                scores[hit.verse.verse_id] = hit.score
    for verse_id in prepared.anchor_verse_ids:
        if scope in {"OT", "NT"} and not verse_in_testament(verse_id, scope):
            continue
        # The naming verse outranks a loose AND hit even when that verse
        # was already found at a lower score. Otherwise canonical order
        # fills the limit before the anchor is reached.
        previous = scores.get(verse_id)
        if previous is None or previous < 100.0:
            scores[verse_id] = 100.0
    return tuple(scores.items())


def _tier1_result(
    query: str,
    sequence: tuple[str, ...] | None,
    status: str,
    hits: tuple[Tier1Hit, ...],
    pass4: Pass4State,
    normalized_query: str,
    expansions_applied: tuple[str, ...],
) -> Tier1SearchResult:
    return Tier1SearchResult(
        status=status,
        query=query,
        original_sequence=sequence or (),
        corpora=TIER1_CORPORA,
        hits=hits,
        normalized_query=normalized_query,
        expansions_applied=expansions_applied,
        lower_tiers="closed",
        pass4=pass4,
        external_cross_references="excluded",
    )


def _tier1_request(query: object, original_sequence: object) -> tuple[str, tuple[str, ...] | None, str]:
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    normalized = query.strip()
    explicit = _explicit_sequence(original_sequence)
    detected = _detected_sequence(normalized)
    sequence = explicit if explicit is not None else detected
    english = "" if detected is not None else normalized
    if english == "" and sequence is None:
        raise ValueError("query is empty")
    if english:
        _require_english_lexemes(english)
    return normalized, sequence, english


def _explicit_sequence(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise ValueError("original_sequence must be a sequence of tokens")
    tokens: list[str] = []
    for item in value:
        if not isinstance(item, str) or "\x00" in item or item.strip() == "":
            raise ValueError("original_sequence must be a sequence of tokens")
        tokens.append(item.strip())
    return _checked_sequence(tuple(tokens))


def _detected_sequence(query: str) -> tuple[str, ...] | None:
    parts = query.split()
    if len(parts) < 2:
        return None
    try:
        keys = [_query_key(part) for part in parts]
    except ValueError:
        return None
    if len({lang for _key, lang in keys}) != 1:
        return None
    if len(parts) > _MAX_ORIGINAL_TOKENS:
        raise ValueError("original sequence is longer than 12 tokens")
    return tuple(parts)


def _checked_sequence(tokens: tuple[str, ...]) -> tuple[str, ...]:
    if len(tokens) < 2:
        raise ValueError("original sequence needs at least two tokens")
    if len(tokens) > _MAX_ORIGINAL_TOKENS:
        raise ValueError("original sequence is longer than 12 tokens")
    languages: set[str] = set()
    for token in tokens:
        _key, language = _query_key(token)
        languages.add(language)
    if len(languages) != 1:
        raise ValueError("original sequence must be one language")
    return tokens


def _require_english_lexemes(query: str) -> None:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_LEXEME_SQL, (query,))
            _lexeme_count(cur.fetchall())
    finally:
        conn.close()


def _better_corpus(new_score: float, new_code: str, old_score: float, old_code: str) -> bool:
    return (new_score, -_CORPUS_RANK[new_code]) > (old_score, -_CORPUS_RANK[old_code])


def _lemma_verse_ids(sequence: tuple[str, ...]) -> list[str]:
    keys: list[str] = []
    language = ""
    for token in sequence:
        key, token_language = _query_key(token)
        if language and token_language != language:
            raise ValueError("original sequence must be one language")
        language = token_language
        keys.append(key)
    joins: list[str] = []
    params: list[object] = []
    for index in range(1, len(keys)):
        alias = f"a{index}"
        expr = _token_key_sql(language, alias)
        joins.append(
            f"JOIN original_tokens AS {alias} "
            f"ON {alias}.verse_id = a0.verse_id "
            f"AND {alias}.word_order = a0.word_order + {index} "
            f"AND lower({alias}.language) = %s "
            f"AND ({expr}) = %s"
        )
        params.extend((language, keys[index]))
    head = _token_key_sql(language, "a0")
    sql = (
        "SELECT a0.verse_id, a0.word_order AS start_order "
        "FROM original_tokens AS a0 "
        + " ".join(joins)
        + f" WHERE lower(a0.language) = %s AND ({head}) = %s "
        "ORDER BY a0.verse_id, a0.word_order"
    )
    params.extend((language, keys[0]))
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            # Aliases are a0..aN from a fixed range. Token text stays in parameters.
            cur.execute(cast(LiteralString, sql), tuple(params))
            found = _lemma_rows(cur.fetchall())
            if not found:
                return []
            cur.execute(_TOKEN_WINDOW_SQL, ([verse_id for verse_id, _start in found],))
            tokens = _token_rows(cur.fetchall())
    finally:
        conn.close()
    _require_lemma_keys(found, tokens, keys, language)
    return [verse_id for verse_id, _start in found]


def _lemma_rows(fetched: Sequence[object]) -> list[tuple[str, int]]:
    rows: list[tuple[str, int]] = []
    seen: set[str] = set()
    for index, item in enumerate(fetched, start=1):
        mapping = _mapping(item, f"lemma row {index}")
        if set(mapping) != {"verse_id", "start_order"}:
            raise ValueError(f"Unexpected keys at lemma row {index}")
        verse_id = _label(mapping["verse_id"], f"lemma row {index} verse_id")
        start = _whole(mapping["start_order"], f"lemma row {index} start_order", minimum=1)
        if verse_id in seen:
            continue
        seen.add(verse_id)
        rows.append((verse_id, start))
    return rows


def _token_rows(fetched: Sequence[object]) -> dict[str, list[tuple[int, str, str | None, str | None]]]:
    grouped: dict[str, list[tuple[int, str, str | None, str | None]]] = {}
    for index, item in enumerate(fetched, start=1):
        where = f"token row {index}"
        mapping = _mapping(item, where)
        if set(mapping) != _TOKEN_COLUMNS:
            raise ValueError(f"Unexpected keys at {where}")
        verse_id = _label(mapping["verse_id"], f"{where} verse_id")
        word_order = _whole(mapping["word_order"], f"{where} word_order", minimum=1)
        language = _label(mapping["language"], f"{where} language").lower()
        lemma = _nullable_text(mapping["lemma"], f"{where} lemma")
        surface = _nullable_text(mapping["surface_text"], f"{where} surface_text")
        grouped.setdefault(verse_id, []).append((word_order, language, lemma, surface))
    return grouped


def _require_lemma_keys(
    found: list[tuple[str, int]],
    tokens: dict[str, list[tuple[int, str, str | None, str | None]]],
    keys: list[str],
    language: str,
) -> None:
    for verse_id, start in found:
        window = {word_order: item for word_order, item in ((row[0], row) for row in tokens.get(verse_id, []))}
        for offset, key in enumerate(keys):
            item = window.get(start + offset)
            if item is None:
                raise ValueError(f"Original-token key drifted at {verse_id}")
            _word_order, token_language, lemma, surface = item
            if token_language != language or token_key(token_language, lemma, surface) != key:
                raise ValueError(f"Original-token key drifted at {verse_id}")


def _nullable_text(value: object, where: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError(f"Expected text at {where}")
    return value


_SURFACE_WORD = re.compile(r"^[a-z]+(?:-[a-z]+)+$|^[a-z]{10,}$")
_RELATIONAL_COLUMNS = frozenset({"verse_id", "order_canonical", "chapter", "verse", "matched"})
_ANCHOR_COLUMNS = frozenset({"unit_id", "verse_id", "matched", "verse_order"})
# English stems use the GIN index. A hyphenated stem such as all-pow is compared
# by lexeme equality because plainto_tsquery splits on the hyphen.
# Greek strong_number is not certified and is not a join key. Hebrew may use
# the stored strong_number or the lemma. WEB is in the code list. LSB is not.
_RELATIONAL_SQL: LiteralString = """
WITH lexemes AS (
    SELECT DISTINCT u.lexeme
    FROM unnest(to_tsvector('english', %s)) AS u(lexeme, positions, weights)
    WHERE length(u.lexeme) >= 2
),
lexeme_count AS (
    SELECT count(*)::int AS total
    FROM lexemes
),
english_hits AS (
    SELECT vt.verse_id, lex.lexeme
    FROM lexemes AS lex
    JOIN verse_translations AS vt
      ON lex.lexeme ~ '^[a-z][a-z0-9]*$'
     AND vt.text_tsv @@ to_tsquery('simple', lex.lexeme)
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.is_non_commercial_only IS FALSE
    GROUP BY vt.verse_id, lex.lexeme
    UNION
    SELECT vt.verse_id, lex.lexeme
    FROM lexemes AS lex
    JOIN verse_translations AS vt
      ON lex.lexeme !~ '^[a-z][a-z0-9]*$'
     AND EXISTS (
         SELECT 1
         FROM unnest(vt.text_tsv) AS w(lexeme, positions, weights)
         WHERE w.lexeme = lex.lexeme
     )
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.is_non_commercial_only IS FALSE
    GROUP BY vt.verse_id, lex.lexeme
),
gloss_rows AS (
    SELECT sl.language, sl.base_strong, sl.extended_strong, sl.original_word, lex.lexeme
    FROM lexemes AS lex
    JOIN strongs_lexicon AS sl
      ON EXISTS (
          SELECT 1
          FROM unnest(to_tsvector('english', coalesce(sl.gloss, ''))) AS g(lexeme, positions, weights)
          WHERE g.lexeme = lex.lexeme
      )
    UNION
    SELECT sl.language, sl.base_strong, sl.extended_strong, sl.original_word, lex.lexeme
    FROM unnest(%s::text[]) AS surface(word)
    JOIN strongs_lexicon AS sl
      ON lower(sl.gloss) = surface.word
      OR regexp_replace(coalesce(sl.definition_html, ''), '<[^>]+>', ' ', 'g')
         ~* ('\\m' || surface.word || '\\M')
    JOIN lexemes AS lex
      ON EXISTS (
          SELECT 1
          FROM unnest(to_tsvector('english', surface.word)) AS g(lexeme, positions, weights)
          WHERE g.lexeme = lex.lexeme
      )
),
lemma_hits AS (
    SELECT ot.verse_id, g.lexeme
    FROM gloss_rows AS g
    JOIN original_tokens AS ot
      ON lower(ot.language) = 'hebrew'
     AND lower(g.language) = 'hebrew'
     AND g.base_strong <> ''
     AND (
         upper(coalesce(ot.strong_number, '')) = upper(g.base_strong)
         OR (
             g.extended_strong <> ''
             AND upper(coalesce(ot.strong_number, '')) = upper(g.extended_strong)
         )
     )
    UNION
    SELECT ot.verse_id, g.lexeme
    FROM gloss_rows AS g
    JOIN original_tokens AS ot
      ON lower(ot.language) = 'hebrew'
     AND lower(g.language) = 'hebrew'
     AND g.original_word <> ''
     AND lower(split_part(coalesce(ot.lemma, ''), '+', 1)) = lower(g.original_word)
    UNION
    SELECT ot.verse_id, g.lexeme
    FROM gloss_rows AS g
    JOIN original_tokens AS ot
      ON lower(ot.language) = 'greek'
     AND lower(g.language) = 'greek'
     AND g.original_word <> ''
     AND lower(split_part(coalesce(ot.lemma, ''), '+', 1)) = lower(g.original_word)
    UNION
    SELECT ot.verse_id, lex.lexeme
    FROM lexemes AS lex
    JOIN original_tokens AS ot
      ON lex.lexeme ~ '[^[:ascii:]]'
     AND lower(split_part(coalesce(ot.lemma, ''), '+', 1)) = lex.lexeme
),
covered AS (
    SELECT verse_id, lexeme FROM english_hits
    UNION
    SELECT verse_id, lexeme FROM lemma_hits
)
SELECT
    vs.id AS verse_id,
    b.order_canonical,
    vs.chapter,
    vs.verse,
    count(*)::int AS matched
FROM covered
JOIN verses AS vs ON vs.id = covered.verse_id
JOIN books AS b ON b.code = vs.book_code
CROSS JOIN lexeme_count AS lc
GROUP BY vs.id, b.order_canonical, vs.chapter, vs.verse, lc.total
HAVING count(*) = lc.total
   AND lc.total >= 1
ORDER BY b.order_canonical ASC, vs.chapter ASC, vs.verse ASC, vs.id ASC
LIMIT %s
"""
_UNIT_ANCHOR_SQL: LiteralString = """
WITH lexemes AS (
    SELECT DISTINCT u.lexeme
    FROM unnest(to_tsvector('english', %s)) AS u(lexeme, positions, weights)
    WHERE length(u.lexeme) >= 2
),
plain_hits AS (
    SELECT luv.unit_id, vt.verse_id, vs.verse_order, lex.lexeme
    FROM lexemes AS lex
    JOIN verse_translations AS vt
      ON lex.lexeme ~ '^[a-z][a-z0-9]*$'
     AND vt.text_tsv @@ to_tsquery('simple', lex.lexeme)
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.is_non_commercial_only IS FALSE
    JOIN literary_unit_verses AS luv
      ON luv.verse_id = vt.verse_id
     AND luv.unit_id = ANY(%s::text[])
    JOIN verses AS vs ON vs.id = vt.verse_id
    GROUP BY luv.unit_id, vt.verse_id, vs.verse_order, lex.lexeme
),
marked_hits AS (
    SELECT luv.unit_id, vt.verse_id, vs.verse_order, lex.lexeme
    FROM lexemes AS lex
    JOIN verse_translations AS vt
      ON lex.lexeme !~ '^[a-z][a-z0-9]*$'
     AND EXISTS (
         SELECT 1
         FROM unnest(vt.text_tsv) AS w(lexeme, positions, weights)
         WHERE w.lexeme = lex.lexeme
     )
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.is_non_commercial_only IS FALSE
    JOIN literary_unit_verses AS luv
      ON luv.verse_id = vt.verse_id
     AND luv.unit_id = ANY(%s::text[])
    JOIN verses AS vs ON vs.id = vt.verse_id
    GROUP BY luv.unit_id, vt.verse_id, vs.verse_order, lex.lexeme
),
hits AS (
    SELECT unit_id, verse_id, verse_order, lexeme FROM plain_hits
    UNION
    SELECT unit_id, verse_id, verse_order, lexeme FROM marked_hits
)
SELECT
    unit_id,
    verse_id,
    count(*)::int AS matched,
    verse_order
FROM hits
GROUP BY unit_id, verse_id, verse_order
"""


def _surface_words(query: str) -> list[str]:
    """Hyphenated compounds and long modern words, for gloss and definition."""
    found: list[str] = []
    for raw in query.split():
        word = raw.strip(_RECALL_EDGE).casefold()
        if _SURFACE_WORD.fullmatch(word) is None or word in found:
            continue
        found.append(word)
    return found


def _relational_pairs(query: str, limit: int, scope: str) -> tuple[tuple[str, float], ...]:
    """Verse ids whose KJV, LSV, YLT, and WEB text, or original lemmas, cover every lexeme."""
    if query.strip() == "":
        return ()
    fetch = max(limit, _SCOPED_FETCH) if scope in {"OT", "NT"} else limit
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(
                _RELATIONAL_SQL,
                (query, list(TIER1_LOGIC_CODES), list(TIER1_LOGIC_CODES), _surface_words(query), fetch),
            )
            fetched = cur.fetchall()
    finally:
        conn.close()
    pairs: list[tuple[str, float]] = []
    seen: set[str] = set()
    previous: tuple[int, int, int, str] | None = None
    for index, item in enumerate(fetched, start=1):
        verse_id, order_canonical, chapter, verse, matched = _relational_row(item, index)
        key = (order_canonical, chapter, verse, verse_id)
        if previous is not None and key < previous:
            raise ValueError(f"Relational order is not deterministic at {verse_id}")
        previous = key
        if verse_id in seen:
            raise ValueError(f"Duplicate relational hit {verse_id}")
        seen.add(verse_id)
        if scope in {"OT", "NT"} and not verse_in_testament(verse_id, scope):
            continue
        pairs.append((verse_id, cover_score(matched, matched)))
        if len(pairs) >= limit:
            break
    return tuple(pairs)


def _relational_row(item: object, index: int) -> tuple[str, int, int, int, int]:
    where = f"relational row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _RELATIONAL_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    _require_verse_key(verse_id, verse_id.split(".")[0], chapter, verse)
    matched = _whole(mapping["matched"], f"{where} matched", minimum=1)
    order_canonical = _whole(mapping["order_canonical"], f"{where} order_canonical", minimum=1)
    return verse_id, order_canonical, chapter, verse, matched


def _best_unit_verses(query: str, unit_ids: Sequence[str]) -> dict[str, str]:
    """The verse in each unit that contains the most query lexemes.

    A unit with no verse that contains a query lexeme is omitted. The opening
    verse is not used as a stand-in.
    """
    if query.strip() == "" or not unit_ids:
        return {}
    unique = list(dict.fromkeys(unit_ids))
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(
                _UNIT_ANCHOR_SQL,
                (query, list(TIER1_LOGIC_CODES), unique, list(TIER1_LOGIC_CODES), unique),
            )
            fetched = cur.fetchall()
    finally:
        conn.close()
    chosen: dict[str, tuple[int, int, str]] = {}
    for index, item in enumerate(fetched, start=1):
        unit_id, verse_id, matched, verse_order = _anchor_row(item, index)
        if unit_id not in unique:
            raise ValueError(f"Anchor unit {unit_id} was not requested")
        current = chosen.get(unit_id)
        if current is None or (matched, -verse_order) > (current[0], -current[1]):
            chosen[unit_id] = (matched, verse_order, verse_id)
    return {unit_id: item[2] for unit_id, item in chosen.items() if item[0] >= 1}


def _anchor_row(item: object, index: int) -> tuple[str, str, int, int]:
    where = f"anchor row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _ANCHOR_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    unit_id = _label(mapping["unit_id"], f"{where} unit_id")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    _require_verse_key(verse_id, verse_id.split(".")[0], *_chapter_verse(verse_id, where))
    matched = _whole(mapping["matched"], f"{where} matched", minimum=1)
    verse_order = _whole(mapping["verse_order"], f"{where} verse_order", minimum=1)
    return unit_id, verse_id, matched, verse_order


def _directs(
    phrase: dict[str, SearchHit],
    pericopes: dict[str, PericopeSearchHit],
    lemma_ids: list[str],
    lemma_score: float,
    limit: int,
    equivalence: tuple[tuple[str, float], ...] = (),
    relational: tuple[tuple[str, float], ...] = (),
    query: str = "",
) -> list[_Direct]:
    needed = [hit.verse.verse_id for hit in phrase.values()]
    needed.extend(lemma_ids)
    needed.extend(verse_id for verse_id, _score in equivalence)
    needed.extend(verse_id for verse_id, _score in relational)
    for hit in pericopes.values():
        needed.extend(item.verse_id for item in hit.passage)
    if not needed:
        return []
    spots = _load_spots(needed)
    pass1 = [_phrase_direct(hit) for hit in phrase.values()]
    phrase_ids = {hit.verse_id for hit in pass1}
    for verse_id in lemma_ids:
        if verse_id in phrase_ids:
            continue
        pass1.append(
            _Direct(
                pass_id=1,
                match="lemma",
                score=lemma_score,
                translation="KJV",
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(),
                bridge=None,
            )
        )
    pass1_ids = {hit.verse_id for hit in pass1}
    for verse_id, score in equivalence:
        if verse_id in pass1_ids:
            continue
        pass1.append(
            _Direct(
                pass_id=1,
                match="scripture-equivalence",
                score=score,
                translation="KJV",
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(),
                bridge=None,
            )
        )
        pass1_ids.add(verse_id)
    for verse_id, score in relational:
        if verse_id in pass1_ids:
            continue
        pass1.append(
            _Direct(
                pass_id=1,
                match="relational",
                score=score,
                translation="KJV",
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(),
                bridge=None,
            )
        )
        pass1_ids.add(verse_id)
    pass1 = _trim(pass1, spots, limit)
    kept_ids = {hit.verse_id for hit in pass1}
    unit_ids = [hit.unit_id for hit in pericopes.values()]
    anchors = _best_unit_verses(query, unit_ids) if query and unit_ids else {}
    pass2: list[_Direct] = []
    for hit in pericopes.values():
        members = tuple(item.verse_id for item in hit.passage)
        if any(verse_id in kept_ids for verse_id in members):
            continue
        if not members or hit.passage[0].translation not in TIER1_CORPORA:
            raise ValueError(f"Pericope {hit.unit_id} is not a Tier 1 corpus")
        anchor = anchors.get(hit.unit_id)
        if anchor is None or anchor not in members:
            continue
        pass2.append(
            _Direct(
                pass_id=2,
                match="pericope",
                score=hit.score,
                translation=hit.passage[0].translation,
                verse_id=anchor,
                members=members,
                unit_ids=(hit.unit_id,),
                bridge=None,
            )
        )
    pass2 = _trim(pass2, spots, limit)
    anchors = _anchor_scores(pass1, pass2)
    bridges = _bridge_directs(anchors, spots, kept_ids | {hit.verse_id for hit in pass2} | _member_ids(pass2))
    return _order_directs([*pass1, *pass2, *bridges], spots)


def _phrase_direct(hit: SearchHit) -> _Direct:
    if hit.verse.translation not in TIER1_CORPORA:
        raise ValueError(f"Phrase hit {hit.verse.verse_id} is not a Tier 1 corpus")
    return _Direct(
        pass_id=1,
        match="phrase",
        score=hit.score,
        translation=hit.verse.translation,
        verse_id=hit.verse.verse_id,
        members=(hit.verse.verse_id,),
        unit_ids=(),
        bridge=None,
    )


def _anchor_scores(pass1: list[_Direct], pass2: list[_Direct]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for hit in pass1:
        scores[hit.verse_id] = hit.score
    for hit in pass2:
        for verse_id in hit.members:
            previous = scores.get(verse_id)
            if previous is None or hit.score > previous:
                scores[verse_id] = hit.score
    return scores


def _member_ids(rows: list[_Direct]) -> set[str]:
    found: set[str] = set()
    for row in rows:
        found.update(row.members)
    return found


def _trim(rows: list[_Direct], spots: dict[str, _Spot], limit: int) -> list[_Direct]:
    return _order_directs(rows, spots)[:limit]


def _order_directs(rows: list[_Direct], spots: dict[str, _Spot]) -> list[_Direct]:
    def key(row: _Direct) -> tuple[int, float, int, int, int, str]:
        spot = spots.get(row.verse_id)
        if spot is None:
            raise ValueError(f"No verse row for {row.verse_id}")
        return (row.pass_id, -row.score, spot.order_canonical, spot.chapter, spot.verse, row.verse_id)

    return sorted(rows, key=key)


def _bridge_directs(
    anchors: dict[str, float],
    spots: dict[str, _Spot],
    occupied: set[str],
) -> list[_Direct]:
    if not anchors:
        return []
    links = _load_links()
    chosen: dict[str, tuple[tuple[float, int, str, str], _Direct]] = {}
    for link in links:
        source_ids = [verse_id for verse_id in anchors if _on_side(_spot_for(spots, verse_id), link, source=True)]
        target_ids = [verse_id for verse_id in anchors if _on_side(_spot_for(spots, verse_id), link, source=False)]
        if source_ids and target_ids:
            continue
        if source_ids and link.target_start not in occupied:
            _keep_bridge(chosen, link, link.target_start, source_ids, anchors, target=True)
        elif target_ids and link.source_start not in occupied:
            _keep_bridge(chosen, link, link.source_start, target_ids, anchors, target=False)
    missing = [verse_id for verse_id in chosen if verse_id not in spots]
    if missing:
        spots.update(_load_spots(missing))
    return [item[1] for item in chosen.values()]


def _spot_for(spots: dict[str, _Spot], verse_id: str) -> _Spot:
    spot = spots.get(verse_id)
    if spot is None:
        raise ValueError(f"No verse row for {verse_id}")
    return spot


def _on_side(spot: _Spot, link: _Link, *, source: bool) -> bool:
    if source:
        book = link.source_book
        start = link.source_start_order
        end = link.source_end_order
    else:
        book = link.target_book
        start = link.target_start_order
        end = link.target_end_order
    low = start if start <= end else end
    high = end if start <= end else start
    return spot.book == book and low <= spot.verse_order <= high


def _keep_bridge(
    chosen: dict[str, tuple[tuple[float, int, str, str], _Direct]],
    link: _Link,
    verse_id: str,
    parent_ids: list[str],
    anchors: dict[str, float],
    *,
    target: bool,
) -> None:
    score = max(anchors[verse_id] for verse_id in parent_ids)
    order = link.source_start_order if target else link.target_start_order
    rank = (score, -order, link.source_start, link.target_start)
    bridge = Level1ABridge(
        source_start=link.source_start,
        source_end=link.source_end,
        target_start=link.target_start,
        target_end=link.target_end,
        ref_type=link.ref_type,
        citation_formula=link.citation_formula,
        record_source=link.record_source,
    )
    direct = _Direct(
        pass_id=3,
        match="level-1a",
        score=score,
        translation="KJV",
        verse_id=verse_id,
        members=(verse_id,),
        unit_ids=(),
        bridge=bridge,
    )
    previous = chosen.get(verse_id)
    if previous is None or rank > previous[0]:
        chosen[verse_id] = (rank, direct)


def _enrich_directs(rows: list[_Direct], source: SourceName) -> list[Tier1Hit]:
    if not rows:
        return []
    plans = _context_plans(rows)
    hits: list[Tier1Hit] = []
    for row in rows:
        unit_ids, runs = plans[row.verse_id]
        if any(unit_id not in unit_ids for unit_id in row.unit_ids):
            raise ValueError(f"Context missed a literary unit at {row.verse_id}")
        passage, translation = _load_preferred(row.verse_id, row.translation, runs, source)
        hits.append(_tier1_hit(row, passage, translation, unit_ids))
    return hits


def _tier1_hit(
    row: _Direct,
    passage: tuple[VerifiedVerse, ...],
    translation: str,
    unit_ids: tuple[str, ...],
) -> Tier1Hit:
    if translation not in TIER1_CORPORA or any(item.translation != translation for item in passage):
        raise ValueError(f"Context left the Tier 1 corpora at {row.verse_id}")
    found = [item for item in passage if item.verse_id == row.verse_id]
    if len(found) != 1:
        raise ValueError(f"Context missed {row.verse_id}")
    verse = found[0]
    warning = any(item.has_explicitly_refuted for item in passage)
    speakers = tuple(
        SpeakerMark(
            verse_id=item.verse_id,
            word_order=item.word_order,
            marker_class=item.marker_class,
            speaker=item.speaker,
            basis=item.basis,
        )
        for item in verse.attributions
    )
    if any(mark.verse_id != verse.verse_id for mark in speakers):
        raise ValueError(f"Speaker row left {verse.verse_id}")
    speaker_status = "unknown" if not speakers else "attributed"
    cited_as_god = speaker_status == "attributed" and not warning and verse.has_safe_divine_speech
    if speaker_status == "unknown" and cited_as_god:
        raise ValueError(f"Missing speaker was treated as God at {verse.verse_id}")
    if row.pass_id not in (1, 2, 3, 4):
        raise ValueError(f"Unexpected pass at {verse.verse_id}")
    if row.pass_id == 4 and (row.match != "weighted-or" or row.bridge is not None or not row.unit_ids):
        raise ValueError(f"Pass 4 hit is not a weighted literary-unit match at {verse.verse_id}")
    if row.pass_id == 3 and (row.bridge is None or row.bridge.record_source != _LEVEL_1A_SOURCE):
        raise ValueError(f"Pass 3 hit is not Level 1A at {verse.verse_id}")
    if row.pass_id != 3 and row.bridge is not None:
        raise ValueError(f"Direct hit carries a bridge at {verse.verse_id}")
    return Tier1Hit(
        pass_id=row.pass_id,
        match=row.match,
        score=row.score,
        translation=translation,
        speaker_status=speaker_status,
        speakers=speakers,
        veracity_warning=warning,
        doctrinal_citation=not warning,
        cited_as_god=cited_as_god,
        verse=verse,
        passage=passage,
        unit_ids=unit_ids,
        bridge=row.bridge,
    )


def _load_preferred(
    verse_id: str,
    preferred: str,
    runs: tuple[_Run, ...],
    source: SourceName,
) -> tuple[tuple[VerifiedVerse, ...], str]:
    if preferred not in TIER1_CORPORA:
        raise ValueError(f"{preferred} is not a Tier 1 corpus")
    order = (preferred,) + tuple(code for code in TIER1_CORPORA if code != preferred)
    last = ValueError(f"No Tier 1 text for {verse_id}")
    for code in order:
        try:
            return _passage_for(verse_id, runs, code, source), code
        except ValueError as exc:
            last = exc
    raise last


def _passage_for(
    verse_id: str,
    runs: tuple[_Run, ...],
    translation: str,
    source: SourceName,
) -> tuple[VerifiedVerse, ...]:
    if not runs:
        raise ValueError(f"Context window missed {verse_id}")
    book = verse_id.split(".")[0]
    parts: list[VerifiedVerse] = []
    for run in runs:
        loaded = retrieve_verified_passage(
            book,
            run.start_chapter,
            run.start_verse,
            run.end_chapter,
            run.end_verse,
            translation=translation,
            veracity_source=source,
        )
        if tuple(item.verse_id for item in loaded) != run.verse_ids:
            raise ValueError(f"Context window does not match canonical verses at {verse_id}")
        parts.extend(loaded)
    if not any(item.verse_id == verse_id for item in parts):
        raise ValueError(f"Context window missed {verse_id}")
    return tuple(parts)


def _context_plans(rows: list[_Direct]) -> dict[str, tuple[tuple[str, ...], tuple[_Run, ...]]]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        plans: dict[str, tuple[tuple[str, ...], tuple[_Run, ...]]] = {}
        with conn.cursor() as cur:
            for row in rows:
                plans[row.verse_id] = _context_plan(cur, row.verse_id)
        return plans
    finally:
        conn.close()


def _context_plan(cur: Any, verse_id: str) -> tuple[tuple[str, ...], tuple[_Run, ...]]:
    cur.execute(_UNIT_CONTEXT_SQL, (verse_id,))
    unit_rows = [_unit_place(item, index) for index, item in enumerate(cur.fetchall(), start=1)]
    cur.execute(_WINDOW_CONTEXT_SQL, (_MIN_CONTEXT, _MIN_CONTEXT, verse_id))
    window_rows = [_place(item, index, "window") for index, item in enumerate(cur.fetchall(), start=1)]
    if not window_rows or all(item[0] != verse_id for item in window_rows):
        raise ValueError(f"Context window missed {verse_id}")
    book = window_rows[0][1]
    wanted: dict[str, tuple[str, int, int, int]] = {}
    unit_ids: list[str] = []
    for unit_id, place_verse_id, place_book, chapter, verse, verse_order in unit_rows:
        if place_book != book:
            raise ValueError(f"Literary unit left {book} at {verse_id}")
        if unit_id not in unit_ids:
            unit_ids.append(unit_id)
        wanted[place_verse_id] = (place_book, chapter, verse, verse_order)
    for place_verse_id, place_book, chapter, verse, verse_order in window_rows:
        if place_book != book:
            raise ValueError(f"Context window left {book} at {verse_id}")
        wanted[place_verse_id] = (place_book, chapter, verse, verse_order)
    if verse_id not in wanted:
        raise ValueError(f"Context window missed {verse_id}")
    places = list(wanted.values())
    start_chapter, start_verse = min((item[1], item[2]) for item in places)
    end_chapter, end_verse = max((item[1], item[2]) for item in places)
    cur.execute(_SPAN_SQL, (book, start_chapter, start_verse, end_chapter, end_verse))
    span = [_place(item, index, "span") for index, item in enumerate(cur.fetchall(), start=1)]
    runs = _context_runs(verse_id, set(wanted), span)
    return tuple(unit_ids), runs


def _context_runs(
    verse_id: str,
    wanted: set[str],
    span: list[tuple[str, str, int, int, int]],
) -> tuple[_Run, ...]:
    runs: list[list[tuple[str, int, int]]] = []
    current: list[tuple[str, int, int]] = []
    seen: list[str] = []
    for place_verse_id, _book, chapter, verse, _order in span:
        if place_verse_id not in wanted:
            if current:
                runs.append(current)
                current = []
            continue
        current.append((place_verse_id, chapter, verse))
        seen.append(place_verse_id)
    if current:
        runs.append(current)
    ordered = [place_verse_id for place_verse_id, _book, _chapter, _verse, _order in span if place_verse_id in wanted]
    if seen != ordered or set(seen) != wanted or not runs:
        raise ValueError(f"Context window missed {verse_id}")
    built: list[_Run] = []
    for run in runs:
        built.append(
            _Run(
                start_chapter=run[0][1],
                start_verse=run[0][2],
                end_chapter=run[-1][1],
                end_verse=run[-1][2],
                verse_ids=tuple(item[0] for item in run),
            )
        )
    return tuple(built)


def _unit_place(item: object, index: int) -> tuple[str, str, str, int, int, int]:
    where = f"unit context {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _UNIT_CONTEXT_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    unit_id = _label(mapping["unit_id"], f"{where} unit_id")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    verse_order = _whole(mapping["verse_order"], f"{where} verse_order", minimum=1)
    _require_verse_key(verse_id, book, chapter, verse)
    return unit_id, verse_id, book, chapter, verse, verse_order


def _place(item: object, index: int, kind: str) -> tuple[str, str, int, int, int]:
    where = f"{kind} row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _PLACE_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    verse_id = _label(mapping["verse_id"], f"{where} verse_id")
    book = _label(mapping["book"], f"{where} book")
    chapter = _whole(mapping["chapter"], f"{where} chapter", minimum=1)
    verse = _whole(mapping["verse"], f"{where} verse", minimum=0)
    verse_order = _whole(mapping["verse_order"], f"{where} verse_order", minimum=1)
    _require_verse_key(verse_id, book, chapter, verse)
    return verse_id, book, chapter, verse, verse_order


def _load_spots(verse_ids: Sequence[str]) -> dict[str, _Spot]:
    unique = list(dict.fromkeys(verse_ids))
    if not unique:
        return {}
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_SPOT_SQL, (unique,))
            fetched = cur.fetchall()
    finally:
        conn.close()
    spots: dict[str, _Spot] = {}
    for index, item in enumerate(fetched, start=1):
        mapping = _mapping(item, f"spot row {index}")
        if set(mapping) != _SPOT_COLUMNS:
            raise ValueError(f"Unexpected keys at spot row {index}")
        verse_id = _label(mapping["verse_id"], f"spot row {index} verse_id")
        book = _label(mapping["book"], f"spot row {index} book")
        chapter = _whole(mapping["chapter"], f"spot row {index} chapter", minimum=1)
        verse = _whole(mapping["verse"], f"spot row {index} verse", minimum=0)
        _require_verse_key(verse_id, book, chapter, verse)
        spots[verse_id] = _Spot(
            verse_id=verse_id,
            book=book,
            chapter=chapter,
            verse=verse,
            verse_order=_whole(mapping["verse_order"], f"spot row {index} verse_order", minimum=1),
            order_canonical=_whole(mapping["order_canonical"], f"spot row {index} order_canonical", minimum=1),
        )
    missing = [verse_id for verse_id in unique if verse_id not in spots]
    if missing:
        raise ValueError(f"No verse row for {missing[0]}")
    return spots


def _load_links() -> list[_Link]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_BRIDGE_SQL, (_LEVEL_1A_SOURCE, _LEVEL_1A_REF_TYPE))
            fetched = cur.fetchall()
    finally:
        conn.close()
    links: list[_Link] = []
    for index, item in enumerate(fetched, start=1):
        links.append(_link(item, index))
    return links


def _link(item: object, index: int) -> _Link:
    where = f"bridge row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _BRIDGE_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    record_source = _label(mapping["record_source"], f"{where} record_source")
    ref_type = _label(mapping["ref_type"], f"{where} ref_type")
    if record_source != _LEVEL_1A_SOURCE or ref_type != _LEVEL_1A_REF_TYPE:
        raise ValueError(f"Bridge row is not Level 1A at row {index}")
    source_book = _label(mapping["source_book"], f"{where} source_book")
    source_end_book = _label(mapping["source_end_book"], f"{where} source_end_book")
    target_book = _label(mapping["target_book"], f"{where} target_book")
    target_end_book = _label(mapping["target_end_book"], f"{where} target_end_book")
    if source_book != source_end_book or target_book != target_end_book:
        raise ValueError(f"Bridge row crosses books at row {index}")
    source_start = _label(mapping["source_start"], f"{where} source_start")
    source_end = _label(mapping["source_end"], f"{where} source_end")
    target_start = _label(mapping["target_start"], f"{where} target_start")
    target_end = _label(mapping["target_end"], f"{where} target_end")
    _require_verse_key(source_start, source_book, *_chapter_verse(source_start, where))
    _require_verse_key(source_end, source_book, *_chapter_verse(source_end, where))
    _require_verse_key(target_start, target_book, *_chapter_verse(target_start, where))
    _require_verse_key(target_end, target_book, *_chapter_verse(target_end, where))
    return _Link(
        source_start=source_start,
        source_end=source_end,
        target_start=target_start,
        target_end=target_end,
        ref_type=ref_type,
        citation_formula=_optional_label(mapping["citation_formula"], f"{where} citation_formula"),
        record_source=record_source,
        source_book=source_book,
        source_start_order=_whole(mapping["source_start_order"], f"{where} source_start_order", minimum=1),
        source_end_order=_whole(mapping["source_end_order"], f"{where} source_end_order", minimum=1),
        target_book=target_book,
        target_start_order=_whole(mapping["target_start_order"], f"{where} target_start_order", minimum=1),
        target_end_order=_whole(mapping["target_end_order"], f"{where} target_end_order", minimum=1),
    )


def _optional_label(value: object, where: str) -> str | None:
    if value is None:
        return None
    return _label(value, where)


PASS4_MIN_MATCHED = 2
PASS4_SQL_NUM = 1
PASS4_SQL_DEN = 2
PASS4_BLEED_NUM = 2
PASS4_BLEED_DEN = 3
PASS4_MIN_RANK = Decimal("0.100000")
# These stems are too common to carry a Pass 4 hit when the subject is absent.
_WEAK_LEXEMES = frozenset(
    {
        "began",
        "begin",
        "begun",
        "came",
        "come",
        "comes",
        "go",
        "gone",
        "how",
        "went",
    }
)
_PLUS_TERM = re.compile(r"(?<![\w\"“”])\+([A-Za-z][A-Za-z']*)")
_QUOTED_PHRASE = re.compile(r"[\"“”]([^\"“”]+)[\"“”]")
_SURFACE_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_LITERAL_GODS_SQL: LiteralString = """
SELECT v.id AS verse_id, tr.code AS translation
FROM verses AS v
JOIN books AS b ON b.code = v.book_code
JOIN verse_translations AS vt ON vt.verse_id = v.id
JOIN translations AS tr
  ON tr.id = vt.translation_id
 AND tr.code = ANY(%s::text[])
 AND tr.allow_tier1_logic IS TRUE
 AND tr.is_non_commercial_only IS FALSE
WHERE vt.text ~* '\\mgods\\M'
  AND NOT EXISTS (
      SELECT 1
      FROM unnest(%s::text[]) AS tok(word)
      WHERE vt.text !~* ('\\m' || tok.word || '\\M')
  )
ORDER BY b.order_canonical ASC, v.chapter ASC, v.verse ASC, v.id ASC,
         CASE tr.code WHEN 'KJV' THEN 0 WHEN 'LSV' THEN 1 WHEN 'YLT' THEN 2 ELSE 3 END ASC
LIMIT %s
"""

_MEANING_SQL: LiteralString = """
SELECT DISTINCT u.lexeme
FROM unnest(to_tsvector('english', %s)) AS u(lexeme, positions, weights)
WHERE length(u.lexeme) >= 3
  AND u.lexeme ~ '^[a-z][a-z0-9]*$'
ORDER BY u.lexeme
"""
_PRESENT_SQL: LiteralString = """
SELECT lex.lexeme
FROM unnest(%s::text[]) AS lex(lexeme)
WHERE EXISTS (
    SELECT 1
    FROM verse_translations AS vt
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.allow_tier1_logic IS TRUE
     AND t.is_non_commercial_only IS FALSE
    WHERE vt.text_tsv @@ to_tsquery('simple', lex.lexeme)
)
ORDER BY lex.lexeme
"""
_PASS4_SQL: LiteralString = """
WITH terms AS (
    SELECT lexeme
    FROM unnest(%s::text[]) AS lexeme
),
term_count AS (
    SELECT count(*)::int AS total
    FROM terms
),
verse_hits AS (
    SELECT luv.unit_id, t.code AS translation, tm.lexeme
    FROM terms AS tm
    JOIN verse_translations AS vt
      ON EXISTS (
          SELECT 1
          FROM unnest(vt.text_tsv) AS w(lexeme, positions, weights)
          WHERE w.lexeme = tm.lexeme
      )
    JOIN translations AS t
      ON t.id = vt.translation_id
     AND t.code = ANY(%s::text[])
     AND t.allow_tier1_logic IS TRUE
     AND t.is_non_commercial_only IS FALSE
    JOIN literary_unit_verses AS luv ON luv.verse_id = vt.verse_id
    GROUP BY luv.unit_id, t.code, tm.lexeme
),
covered AS (
    SELECT vh.unit_id, vh.translation, count(*)::int AS matched
    FROM verse_hits AS vh
    CROSS JOIN term_count AS tc
    GROUP BY vh.unit_id, vh.translation, tc.total
    HAVING count(*) >= 2
       AND count(*) * 2 >= tc.total
       AND tc.total >= 2
       AND count(*) FILTER (WHERE vh.lexeme = ANY(%s::text[])) = cardinality(%s::text[])
),
unit_docs AS (
    SELECT
        lu.unit_id,
        lu.book_code AS book,
        lu.unit_index,
        lu.start_verse_id,
        c.translation,
        c.matched,
        tc.total,
        b.order_canonical,
        to_tsvector(
            'english',
            string_agg(vt.text, ' ' ORDER BY vs.verse_order, vs.id)
        ) AS doc
    FROM covered AS c
    CROSS JOIN term_count AS tc
    JOIN literary_units AS lu ON lu.unit_id = c.unit_id
    JOIN literary_unit_verses AS luv ON luv.unit_id = lu.unit_id
    JOIN verses AS vs ON vs.id = luv.verse_id
    JOIN translations AS t ON t.code = c.translation
    JOIN verse_translations AS vt
      ON vt.verse_id = vs.id AND vt.translation_id = t.id
    JOIN books AS b ON b.code = lu.book_code
    GROUP BY
        lu.unit_id,
        lu.book_code,
        lu.unit_index,
        lu.start_verse_id,
        c.translation,
        c.matched,
        tc.total,
        b.order_canonical
    HAVING count(vt.text) = count(*)
),
scored AS (
    SELECT
        ud.unit_id,
        ud.book,
        ud.unit_index,
        ud.start_verse_id,
        ud.translation,
        ud.order_canonical,
        ud.matched,
        ud.total,
        round(cover.rank_value::numeric, 6) AS rank_key,
        round(
            (round(cover.rank_value::numeric, 6) * ud.matched::numeric) / ud.total::numeric,
            6
        ) AS score_key
    FROM unit_docs AS ud
    CROSS JOIN LATERAL (
        SELECT
            count(*)::int AS matched,
            ts_rank_cd(
                ud.doc,
                (SELECT to_tsquery('simple', string_agg(lexeme, ' | ' ORDER BY lexeme)) FROM terms),
                32
            ) AS rank_value
        FROM unnest(ud.doc) AS u(lexeme, positions, weights)
        WHERE u.lexeme IN (SELECT lexeme FROM terms)
    ) AS cover
    WHERE cover.matched = ud.matched
      AND cover.matched >= 2
      AND round(cover.rank_value::numeric, 6) >= 0.100000
)
SELECT
    unit_id,
    book,
    unit_index,
    start_verse_id,
    translation,
    order_canonical,
    matched,
    total,
    rank_key,
    score_key
FROM scored
ORDER BY score_key DESC NULLS LAST, order_canonical ASC, unit_index ASC, translation ASC, unit_id ASC
LIMIT %s
"""
_COVERAGE_SQL: LiteralString = """
WITH terms AS (
    SELECT lexeme
    FROM unnest(%s::text[]) AS lexeme
),
doc AS (
    SELECT to_tsvector(
        'english',
        string_agg(vt.text, ' ' ORDER BY vs.verse_order, vs.id)
    ) AS doc
    FROM literary_unit_verses AS luv
    JOIN verses AS vs ON vs.id = luv.verse_id
    JOIN translations AS t
      ON t.code = %s
     AND t.allow_tier1_logic IS TRUE
     AND t.is_non_commercial_only IS FALSE
    JOIN verse_translations AS vt
      ON vt.verse_id = vs.id AND vt.translation_id = t.id
    WHERE luv.unit_id = ANY(%s::text[])
    HAVING count(vt.text) = count(*)
)
SELECT
    (SELECT count(*)::int FROM terms) AS total,
    (
        SELECT count(*)::int
        FROM terms AS tm
        WHERE doc.doc @@ to_tsquery('simple', tm.lexeme)
    ) AS matched,
    round(
        ts_rank_cd(
            doc.doc,
            (SELECT to_tsquery('simple', string_agg(lexeme, ' | ' ORDER BY lexeme)) FROM terms),
            32
        )::numeric,
        6
    ) AS rank_key
FROM doc
"""
_PASS4_COLUMNS = frozenset(
    {
        "unit_id",
        "book",
        "unit_index",
        "start_verse_id",
        "translation",
        "order_canonical",
        "matched",
        "total",
        "rank_key",
        "score_key",
    }
)
_COVERAGE_COLUMNS = frozenset({"total", "matched", "rank_key"})


def pass4_score(rank: Decimal, matched: int, total: int) -> float:
    """``round_half_up(ts_rank_cd * matched / total, 6)`` as a float."""
    return float(_pass4_score(rank, matched, total))


def pass4_coverage(query: str, unit_ids: tuple[str, ...], translation: str) -> tuple[int, int, Decimal] | None:
    """Meaningful lexemes written in the literary units, plus ``ts_rank_cd``.

    ``None`` means the query is below two meaningful lexemes, the translation
    is outside KJV, LSV, and YLT, or the units have no Tier 1 text. The rank
    uses normalization 32, so it stays in ``(0, 1)``.
    """
    if translation not in TIER1_CORPORA or not unit_ids:
        return None
    if any(not _unit_label(unit_id) for unit_id in unit_ids):
        return None
    lexemes = _meaningful_lexemes(query)
    if len(lexemes) < PASS4_MIN_MATCHED:
        return None
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_COVERAGE_SQL, (list(lexemes), translation, list(unit_ids)))
            fetched = cur.fetchall()
    finally:
        conn.close()
    if len(fetched) != 1:
        return None
    return _coverage_row(fetched[0], len(lexemes))


def _pass4_hits(query: str, limit: int, source: SourceName) -> list[Tier1Hit] | None:
    lexemes = _meaningful_lexemes(query)
    if len(lexemes) < PASS4_MIN_MATCHED:
        return None
    rows = _fetch_pass4(lexemes, _corpus_lexemes(lexemes), limit)
    if not rows:
        return None
    spots = _load_spots([row.verse_id for row in rows])
    enriched = _enrich_directs(_trim(rows, spots, limit), source)
    return _gate_pass4(enriched, query)


def _gate_pass4(hits: list[Tier1Hit], query: str) -> list[Tier1Hit]:
    from .logic_layers import evaluate_si_response

    approved: list[Tier1Hit] = []
    for hit in hits:
        provisional = _tier1_result(query, None, "speaks", (hit,), "weighted-or", query, ())
        verdict = evaluate_si_response(provisional)
        kept = verdict.payload.tier1.hits
        if verdict.verdict != "approved" or len(kept) != 1 or kept[0].verse.verse_id != hit.verse.verse_id:
            continue
        if verdict.payload.pass4 != "weighted-or" or any(item.layer == "bleed" for item in verdict.violations):
            continue
        approved.append(kept[0])
    return approved


def _meaningful_lexemes(query: str) -> tuple[str, ...]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_MEANING_SQL, (query,))
            fetched = cur.fetchall()
    finally:
        conn.close()
    lexemes: list[str] = []
    for index, item in enumerate(fetched, start=1):
        mapping = _mapping(item, f"lexeme row {index}")
        if set(mapping) != {"lexeme"}:
            raise ValueError(f"Unexpected keys at lexeme row {index}")
        lexeme = _label(mapping["lexeme"], f"lexeme row {index} lexeme")
        if not _lexeme_ok(lexeme) or lexeme in _WEAK_LEXEMES:
            continue
        if lexeme not in lexemes:
            lexemes.append(lexeme)
    return tuple(lexemes)


def _corpus_lexemes(lexemes: tuple[str, ...]) -> tuple[str, ...]:
    """Lexemes from ``lexemes`` that are written in KJV, LSV, or YLT."""
    if not lexemes:
        return ()
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_PRESENT_SQL, (list(lexemes), list(TIER1_CORPORA)))
            fetched = cur.fetchall()
    finally:
        conn.close()
    found: list[str] = []
    allowed = set(lexemes)
    for index, item in enumerate(fetched, start=1):
        mapping = _mapping(item, f"corpus lexeme {index}")
        if set(mapping) != {"lexeme"}:
            raise ValueError(f"Unexpected keys at corpus lexeme {index}")
        lexeme = _label(mapping["lexeme"], f"corpus lexeme {index}")
        if lexeme in allowed and lexeme not in found:
            found.append(lexeme)
    return tuple(found)


def _retain_operators(hits: list[Tier1Hit], query: str) -> list[Tier1Hit]:
    """Drop hits that omit a required ``+term`` or a quoted phrase."""
    required, phrases = _operator_constraints(query)
    if not required and not phrases:
        return hits
    return [hit for hit in hits if _hit_has_constraints(hit, required, phrases)]


def _operator_constraints(query: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    required: list[str] = []
    for match in _PLUS_TERM.finditer(query):
        word = match.group(1).casefold()
        if word not in required:
            required.append(word)
    phrases: list[str] = []
    for match in _QUOTED_PHRASE.finditer(query):
        phrase = " ".join(match.group(1).split()).casefold()
        if phrase and phrase not in phrases:
            phrases.append(phrase)
    return tuple(required), tuple(phrases)


def _hit_has_constraints(hit: Tier1Hit, required: tuple[str, ...], phrases: tuple[str, ...]) -> bool:
    parts = [hit.verse.text]
    parts.extend(item.text for item in hit.passage)
    folded = " ".join(parts).casefold()
    for phrase in phrases:
        tokens = tuple(_SURFACE_TOKEN.findall(phrase))
        if "gods" in tokens or any(token in QUANTITY_WORDS for token in tokens):
            # The anchor verse itself must carry the plural and the quantity word.
            if not _verse_has_literals(hit.verse.text, tokens):
                return False
            continue
        if phrase not in folded:
            return False
    for word in required:
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", folded) is None:
            return False
    return True


def _require_plural_gods(hits: list[Tier1Hit], query: str) -> list[Tier1Hit]:
    """Drop hits that satisfy ``gods`` only by stemming it to ``god``."""
    if not plural_gods_in(query):
        return hits
    tokens = literal_surface_tokens(query)
    if "gods" not in tokens:
        tokens = ("gods",)
    return [hit for hit in hits if _verse_has_literals(hit.verse.text, tokens)]


def _verse_has_literals(text: str, tokens: tuple[str, ...]) -> bool:
    for token in tokens:
        if re.search(rf"\b{re.escape(token)}\b", text, re.IGNORECASE) is None:
            return False
    return True


def _surface_literal_hits(query: str, limit: int, source: SourceName, scope: str) -> list[Tier1Hit]:
    """Verses whose text contains plural ``gods`` and the other literal tokens.

    PostgreSQL ``english`` stems ``gods`` to ``god``. This read uses word
    boundaries so a singular ``God`` verse is not a match.
    """
    tokens = literal_surface_tokens(query)
    if "gods" not in tokens:
        return []
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            cur.execute(_LITERAL_GODS_SQL, (list(TIER1_CORPORA), list(tokens), limit * len(TIER1_CORPORA)))
            fetched = cur.fetchall()
    finally:
        conn.close()
    directs: list[_Direct] = []
    seen: set[str] = set()
    for index, item in enumerate(fetched, start=1):
        verse_id, translation = _surface_row(item, index)
        if verse_id in seen:
            continue
        if scope in {"OT", "NT"} and not verse_in_testament(verse_id, scope):
            continue
        seen.add(verse_id)
        directs.append(
            _Direct(
                pass_id=1,
                match="phrase",
                score=1.0,
                translation=translation,
                verse_id=verse_id,
                members=(verse_id,),
                unit_ids=(),
                bridge=None,
            )
        )
        if len(directs) >= limit:
            break
    return [hit for hit in _enrich_directs(directs, source) if _verse_has_literals(hit.verse.text, tokens)]


def _surface_row(item: object, index: int) -> tuple[str, str]:
    mapping = _mapping(item, f"literal gods row {index}")
    if set(mapping) != {"verse_id", "translation"}:
        raise ValueError(f"Unexpected keys at literal gods row {index}")
    verse_id = _label(mapping["verse_id"], f"literal gods row {index} verse_id")
    translation = _label(mapping["translation"], f"literal gods row {index} translation")
    if translation not in TIER1_CORPORA:
        raise ValueError(f"Literal gods row {index} left the Tier 1 corpora")
    return verse_id, translation


def _lexeme_ok(lexeme: str) -> bool:
    if len(lexeme) < 3 or not lexeme.isascii() or not lexeme.isalnum() or not lexeme[0].isalpha():
        return False
    return lexeme == lexeme.lower()


def _unit_label(unit_id: str) -> bool:
    parts = unit_id.split(".")
    return len(parts) == 2 and parts[0] != "" and len(parts[1]) == 4 and parts[1].isdigit()


def _fetch_pass4(lexemes: tuple[str, ...], required: tuple[str, ...], limit: int) -> list[_Direct]:
    conn = get_connection()
    try:
        conn.read_only = True
        if conn.read_only is not True:
            raise ValueError("Postgres connection is not read-only")
        with conn.cursor() as cur:
            for code in TIER1_CORPORA:
                cur.execute(_FLAG_SQL, (code,))
                _require_translation_flags(cur.fetchall(), code)
            cur.execute(
                _PASS4_SQL,
                (
                    list(lexemes),
                    list(TIER1_CORPORA),
                    list(required),
                    list(required),
                    limit * len(TIER1_CORPORA),
                ),
            )
            fetched = cur.fetchall()
    finally:
        conn.close()
    chosen: dict[str, _Direct] = {}
    for index, item in enumerate(fetched, start=1):
        direct = _pass4_direct(item, index, len(lexemes))
        previous = chosen.get(direct.unit_ids[0])
        if previous is None or _better_corpus(direct.score, direct.translation, previous.score, previous.translation):
            chosen[direct.unit_ids[0]] = direct
    return list(chosen.values())


def _pass4_direct(item: object, index: int, lexeme_count: int) -> _Direct:
    where = f"pass 4 row {index}"
    mapping = _mapping(item, where)
    if set(mapping) != _PASS4_COLUMNS:
        raise ValueError(f"Unexpected keys at {where}")
    unit_id = _label(mapping["unit_id"], f"{where} unit_id")
    book = _label(mapping["book"], f"{where} book")
    unit_index = _whole(mapping["unit_index"], f"{where} unit_index", minimum=1)
    if unit_id != f"{book}.{unit_index:04d}":
        raise ValueError(f"Unit id mismatch at {unit_id}")
    start_verse_id = _label(mapping["start_verse_id"], f"{where} start_verse_id")
    _require_verse_key(start_verse_id, book, *_chapter_verse(start_verse_id, where))
    translation = _label(mapping["translation"], f"{where} translation")
    if translation not in TIER1_CORPORA:
        raise ValueError(f"Pass 4 hit left the Tier 1 corpora at {unit_id}")
    matched = _whole(mapping["matched"], f"{where} matched", minimum=PASS4_MIN_MATCHED)
    total = _whole(mapping["total"], f"{where} total", minimum=PASS4_MIN_MATCHED)
    if total != lexeme_count or matched > total or matched * PASS4_SQL_DEN < total * PASS4_SQL_NUM:
        raise ValueError(f"Pass 4 coverage is below the query gate at {unit_id}")
    rank = _rank_decimal(mapping["rank_key"], f"{where} rank_key")
    score = _pass4_score(rank, matched, total)
    stored = mapping["score_key"]
    if not isinstance(stored, Decimal) or stored != score:
        raise ValueError(f"Pass 4 score formula mismatch at {unit_id}")
    return _Direct(
        pass_id=4,
        match="weighted-or",
        score=float(score),
        translation=translation,
        verse_id=start_verse_id,
        members=(start_verse_id,),
        unit_ids=(unit_id,),
        bridge=None,
    )


def _pass4_score(rank: Decimal, matched: int, total: int) -> Decimal:
    if total < 1:
        raise ValueError("Pass 4 total is zero")
    value = (rank * Decimal(matched)) / Decimal(total)
    return value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)


def _rank_decimal(value: object, where: str) -> Decimal:
    if not isinstance(value, Decimal):
        raise ValueError(f"Expected rank at {where}")
    rank = value.quantize(_QUANTUM, rounding=ROUND_HALF_UP)
    if rank != value or rank < PASS4_MIN_RANK or rank > 1:
        raise ValueError(f"Pass 4 rank is outside the gate at {where}")
    return rank


def _coverage_row(item: object, lexeme_count: int) -> tuple[int, int, Decimal] | None:
    mapping = _mapping(item, "coverage")
    if set(mapping) != _COVERAGE_COLUMNS:
        raise ValueError("Unexpected coverage columns")
    total = _whole(mapping["total"], "coverage total", minimum=0)
    matched = _whole(mapping["matched"], "coverage matched", minimum=0)
    if total != lexeme_count or matched > total:
        raise ValueError("Pass 4 coverage lexeme count drifted")
    rank = mapping["rank_key"]
    if rank is None:
        return None
    if not isinstance(rank, Decimal):
        raise ValueError("Expected rank at coverage")
    quantized = rank.quantize(_QUANTUM, rounding=ROUND_HALF_UP)
    if quantized != rank:
        raise ValueError("Pass 4 coverage rank is not 6 decimal places")
    return matched, total, quantized
