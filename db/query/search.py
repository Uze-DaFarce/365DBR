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

``OR`` is rejected. Retrieval Pass 4, the weighted Boolean OR, stays unbuilt
until the Bleed logic layer can reject a near neighbor.

An empty query, a query that yields no lexemes, an unknown mode, an unknown
translation, or a limit below 1 raises ``ValueError``. ``LSB`` is accepted
only when ``allow_lsb=True``. ``WEB`` is not searchable. ``pg_trgm`` is
installed for annotation values and is not used here. There is no trigram
index on verse text.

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

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, LiteralString

from .connection import get_connection
from .retrieval import VerifiedVerse, retrieve_verified_passage, retrieve_verified_verse
from .veracity import SourceName

SearchMode = Literal["PHRASE", "AND"]
ALLOWED_TRANSLATIONS: tuple[str, ...] = ("KJV", "LSV", "YLT", "LSB")
_TIER1: frozenset[str] = frozenset({"KJV", "LSV", "YLT"})
_QUANTUM: Decimal = Decimal("0.000001")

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
    raise ValueError("mode must be PHRASE or AND; OR (Pass 4) is disabled until the Bleed logic layer is built")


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
            cur.execute(
                _SEARCH_SQL[request.mode],
                (request.query, request.query, request.translation, request.limit),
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
