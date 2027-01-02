"""Data-driven archaic/modern bridge and disambiguated entity registry.

Loads ``db/data/tier1_archaic_modern.tsv`` and ``db/data/tier1_entities.tsv``.
Exact quoted phrases are not rewritten. A pure lookup adds equivalent
search strings. A longer query keeps its other words: the equivalent
replaces only its own term, and a name anchor is kept when the query is
only that name. ``scope`` (``OT`` / ``NT``) and ``collision_guard`` keep
OT King Saul out of NT Paul, and NT Paul out of King Saul.

``lookup_lemma_verses`` reads ``original_tokens`` and ``strongs_lexicon``.
There is no ``strong_norm`` column. A Greek ``strong_number`` is a stored
tag and is not certified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, LiteralString

import psycopg

_DATA = Path(__file__).resolve().parents[1] / "data"
_ARCHAIC_PATH = _DATA / "tier1_archaic_modern.tsv"
_ENTITY_PATH = _DATA / "tier1_entities.tsv"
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
_EDGE = ".,;:!?\"'”’()[]"
_ANCHOR = re.compile(r"^(?:[1-3])?[A-Z]{2,3}\.\d+\.\d+$")
_ENTITY_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_STRONG = re.compile(r"^([HG])0*(\d+)([A-Z])?$", re.IGNORECASE)
# These titles are not KJV search words. Expanding them would turn a silent
# Yahweh/YHWH lookup into a God/LORD search. Jehovah and Elohim stay searchable
# when the caller typed a KJV or other registered form.
_AUDIT_ONLY = frozenset({"yahweh", "yhwh"})
_STOP = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "did",
        "do",
        "does",
        "for",
        "from",
        "he",
        "her",
        "his",
        "i",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "them",
        "they",
        "this",
        "to",
        "was",
        "we",
        "were",
        "will",
        "with",
        "you",
        "your",
    }
)
# PostgreSQL english stop words that yield no lexeme. search_verses rejects them.
_UNSEARCHABLE = _STOP | frozenset(
    {
        "about",
        "above",
        "after",
        "again",
        "all",
        "am",
        "any",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "during",
        "each",
        "few",
        "further",
        "had",
        "has",
        "have",
        "having",
        "here",
        "how",
        "if",
        "into",
        "just",
        "more",
        "most",
        "no",
        "nor",
        "not",
        "now",
        "off",
        "once",
        "only",
        "other",
        "our",
        "ours",
        "out",
        "over",
        "own",
        "same",
        "should",
        "so",
        "some",
        "such",
        "than",
        "then",
        "there",
        "too",
        "under",
        "until",
        "up",
        "very",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "would",
        "yours",
    }
)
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
# Patterns stay on strongs_lexicon. original_tokens is matched by exact tag
# so a Greek G26 lookup finds the stored G0026 form without a token regex.
_LEXICON_SQL: LiteralString = """
SELECT
    coalesce(base_strong, '') AS base_strong,
    coalesce(extended_strong, '') AS extended_strong,
    coalesce(gloss, '') AS gloss
FROM strongs_lexicon
WHERE upper(coalesce(base_strong, '')) = ANY(%s::text[])
   OR upper(coalesce(extended_strong, '')) = ANY(%s::text[])
   OR coalesce(base_strong, '') ~* ANY(%s::text[])
   OR coalesce(extended_strong, '') ~* ANY(%s::text[])
"""
_LEMMA_SQL: LiteralString = """
SELECT
    verse_id,
    language,
    lemma,
    strong_number
FROM (
    SELECT DISTINCT ON (ot.verse_id)
        ot.verse_id AS verse_id,
        coalesce(ot.language, '') AS language,
        coalesce(ot.lemma, '') AS lemma,
        coalesce(ot.strong_number, '') AS strong_number,
        b.order_canonical AS order_canonical,
        vs.chapter AS chapter,
        vs.verse AS verse
    FROM original_tokens AS ot
    JOIN verses AS vs ON vs.id = ot.verse_id
    JOIN books AS b ON b.code = vs.book_code
    WHERE (
        %s
        OR upper(coalesce(ot.strong_number, '')) = ANY(%s::text[])
    )
    AND (
        %s
        OR lower(coalesce(ot.lemma, '')) = ANY(%s::text[])
    )
    ORDER BY ot.verse_id, ot.word_order
) AS hits
ORDER BY order_canonical, chapter, verse, verse_id
LIMIT %s
"""
_GLOSS_SQL: LiteralString = """
SELECT
    coalesce(base_strong, '') AS base_strong,
    coalesce(extended_strong, '') AS extended_strong,
    coalesce(gloss, '') AS gloss
FROM strongs_lexicon
WHERE upper(coalesce(base_strong, '')) = ANY(%s::text[])
   OR upper(coalesce(extended_strong, '')) = ANY(%s::text[])
"""


@dataclass(frozen=True, slots=True)
class LexicalExpansion:
    """One archaic/modern group touched by the query."""

    term: str
    equivalents: tuple[str, ...]
    category: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "term": self.term,
            "equivalents": list(self.equivalents),
            "category": self.category,
        }


@dataclass(frozen=True, slots=True)
class EntityResolution:
    """One registry row matched by an alias in the query."""

    entity_id: str
    entity_type: str
    canonical_name: str
    matched: str
    scope: str
    collision_guard: str
    ambiguous: bool
    anchor_verses: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type,
            "canonical_name": self.canonical_name,
            "matched": self.matched,
            "scope": self.scope,
            "collision_guard": self.collision_guard,
            "ambiguous": self.ambiguous,
            "anchor_verses": list(self.anchor_verses),
        }


@dataclass(frozen=True, slots=True)
class LemmaVerse:
    """One original-token row. Greek Strong's numbers stay uncertified."""

    verse_id: str
    language: str
    lemma: str
    strong_number: str
    gloss: str
    strong_certified: bool | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "verse_id": self.verse_id,
            "language": self.language,
            "lemma": self.lemma,
            "strong_number": self.strong_number,
            "gloss": self.gloss,
            "strong_certified": self.strong_certified,
        }


@dataclass(frozen=True, slots=True)
class LexicalResolution:
    """Audit plus the extra searches a pure lookup may run."""

    lexical_expansions: tuple[LexicalExpansion, ...]
    entities_resolved: tuple[EntityResolution, ...]
    equivalence_queries: tuple[str, ...]
    anchor_verse_ids: tuple[str, ...]
    testament_scope: str


@dataclass(frozen=True, slots=True)
class _Group:
    terms: tuple[str, ...]
    folded: frozenset[str]
    category: str


@dataclass(frozen=True, slots=True)
class _Entity:
    entity_id: str
    entity_type: str
    canonical_name: str
    aliases: tuple[str, ...]
    alias_tokens: tuple[tuple[str, ...], ...]
    scope: str
    collision_guard: str
    anchor_verses: tuple[str, ...]
    index: int


@dataclass(frozen=True, slots=True)
class _Hit:
    entity: _Entity
    alias: str
    tokens: tuple[str, ...]


def verse_in_testament(verse_id: str, testament: str) -> bool:
    """True when ``verse_id`` belongs to ``OT`` or ``NT``. Unknown books fail closed."""
    if testament not in {"OT", "NT"}:
        raise ValueError("testament must be OT or NT")
    book = verse_id.split(".", 1)[0]
    if testament == "OT":
        return book in _OT
    return book in _NT


def resolve_lexical(query: str) -> LexicalResolution:
    """Map ``query`` through the archaic table and the entity registry.

    The caller's words stay in place. Equivalent strings are returned beside
    them. A token inside double quotes is not expanded. Expansion searches
    are added only when every content word is a registry term, so a longer
    exact phrase is left on the phrase search.
    """
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    scanned = _scan(query)
    folded = [word.casefold() for word, _locked in scanned]
    locked = [flag for _word, flag in scanned]
    spans = _entity_spans(folded, locked)
    expansions, lexical_cover = _lexical_hits(folded, locked, spans)
    entities, ambiguous = _entity_rows(spans)
    scope = "" if ambiguous else _scope(entities)
    pure = _pure(folded, locked, lexical_cover)
    queries: list[str] = []
    anchors: list[str] = []
    if pure:
        full = " ".join(folded)
        _add_lexical_queries(expansions, full, queries)
        _add_entity_queries(spans, ambiguous, full, queries, anchors, scope)
    return LexicalResolution(
        lexical_expansions=tuple(expansions),
        entities_resolved=tuple(entities),
        equivalence_queries=tuple(queries),
        anchor_verse_ids=tuple(anchors),
        testament_scope=scope,
    )


def lookup_lemma_verses(
    conn: psycopg.Connection[dict[str, Any]],
    *,
    strongs: tuple[str, ...] = (),
    lemmas: tuple[str, ...] = (),
    limit: int = 20,
) -> tuple[LemmaVerse, ...]:
    """Verse rows for ``strongs:`` / ``lemma:`` filters.

    Matching uses the stored ``strong_number``, ``lemma``, and
    ``strongs_lexicon`` base/extended tags. Greek rows set
    ``strong_certified`` false. Hebrew rows leave it unset.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
        raise ValueError("limit must be an integer from 1 to 100")
    strong_tokens, lemma_tokens = _split_filters(strongs, lemmas)
    if not strong_tokens and not lemma_tokens:
        raise ValueError("strongs or lemma is required")
    stored = _stored_strongs(conn, strong_tokens)
    lemma_folded = [token.casefold() for token in lemma_tokens]
    with conn.cursor() as cur:
        cur.execute(
            _LEMMA_SQL,
            (
                not stored,
                stored,
                not lemma_folded,
                lemma_folded,
                limit,
            ),
        )
        fetched = cur.fetchall()
    glosses = _glosses(conn, fetched)
    rows: list[LemmaVerse] = []
    for index, item in enumerate(fetched, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"lemma row {index} is missing")
        strong_number = _cell(item.get("strong_number"), f"lemma row {index} strong_number")
        tagged = dict(item)
        tagged["gloss"] = glosses.get(strong_number.upper(), "")
        rows.append(_lemma_row(tagged, index))
    return tuple(rows)


def _scan(text: str) -> list[tuple[str, bool]]:
    tokens: list[tuple[str, bool]] = []
    locked = False
    for raw in text.split():
        piece = raw
        while piece:
            if piece[0] == '"':
                locked = not locked
                piece = piece[1:]
                continue
            if '"' in piece:
                head, _, tail = piece.partition('"')
                word = head.strip(_EDGE)
                if word:
                    tokens.append((word, locked))
                locked = not locked
                piece = tail
                continue
            word = piece.strip(_EDGE)
            if word:
                tokens.append((word, locked))
            break
    return tokens


def _entity_spans(folded: list[str], locked: list[bool]) -> list[tuple[int, int, tuple[_Hit, ...]]]:
    spans: list[tuple[int, int, tuple[_Hit, ...]]] = []
    if not folded:
        return spans
    occupied = [False] * len(folded)
    width = _MAX_ALIAS
    while width > 0:
        index = 0
        while index <= len(folded) - width:
            if any(occupied[index : index + width]) or any(locked[index : index + width]):
                index += 1
                continue
            span = tuple(folded[index : index + width])
            hits = _ALIASES.get(span, ())
            if not hits:
                index += 1
                continue
            for cursor in range(index, index + width):
                occupied[cursor] = True
            spans.append((index, index + width, hits))
            index += width
        width -= 1
    spans.sort()
    return spans


def _lexical_hits(
    folded: list[str],
    locked: list[bool],
    spans: list[tuple[int, int, tuple[_Hit, ...]]],
) -> tuple[list[LexicalExpansion], list[bool]]:
    covered = [False] * len(folded)
    for start, end, _hits in spans:
        for index in range(start, end):
            covered[index] = True
    expansions: list[LexicalExpansion] = []
    seen: set[int] = set()
    index = 0
    while index < len(folded):
        if locked[index] or covered[index]:
            index += 1
            continue
        matched_width = 0
        for phrase, group in _PHRASES:
            width = len(phrase)
            if index + width > len(folded):
                continue
            if tuple(folded[index : index + width]) != phrase:
                continue
            if any(locked[index : index + width]) or any(covered[index : index + width]):
                continue
            for cursor in range(index, index + width):
                covered[cursor] = True
            _remember(group, " ".join(phrase), expansions, seen)
            matched_width = width
            break
        index += matched_width or 1
    for index, word in enumerate(folded):
        if locked[index] or covered[index]:
            continue
        group = _BY_TERM.get(word)
        surface = word
        span = 1
        if group is None and index + 1 < len(folded) and not locked[index + 1] and not covered[index + 1]:
            joined = f"{word}-{folded[index + 1]}"
            group = _BY_TERM.get(joined)
            if group is not None:
                surface = joined
                span = 2
        if group is None:
            continue
        for cursor in range(index, index + span):
            covered[cursor] = True
        _remember(group, surface, expansions, seen)
    return expansions, covered


def _remember(group: _Group, surface_key: str, expansions: list[LexicalExpansion], seen: set[int]) -> None:
    marker = id(group)
    if marker in seen:
        return
    seen.add(marker)
    surface = next((term for term in group.terms if term.casefold() == surface_key), surface_key)
    others = tuple(term for term in group.terms if term.casefold() != surface.casefold())
    expansions.append(LexicalExpansion(surface, others, group.category))


def _entity_rows(
    spans: list[tuple[int, int, tuple[_Hit, ...]]],
) -> tuple[list[EntityResolution], bool]:
    rows: list[EntityResolution] = []
    ambiguous = False
    seen: set[str] = set()
    for _start, _end, hits in spans:
        if len(hits) > 1:
            ambiguous = True
        for hit in hits:
            if hit.entity.entity_id in seen:
                continue
            seen.add(hit.entity.entity_id)
            rows.append(
                EntityResolution(
                    entity_id=hit.entity.entity_id,
                    entity_type=hit.entity.entity_type,
                    canonical_name=hit.entity.canonical_name,
                    matched=hit.alias,
                    scope=hit.entity.scope,
                    collision_guard=hit.entity.collision_guard,
                    ambiguous=len(hits) > 1,
                    anchor_verses=hit.entity.anchor_verses,
                )
            )
    return rows, ambiguous


def _scope(entities: list[EntityResolution]) -> str:
    scopes = {row.scope for row in entities if row.scope in {"OT", "NT"}}
    if len(scopes) == 1:
        return next(iter(scopes))
    return ""


def _pure(folded: list[str], locked: list[bool], covered: list[bool]) -> bool:
    if not folded or not any(covered):
        return False
    for index, word in enumerate(folded):
        if word in _STOP:
            continue
        if locked[index] or not covered[index]:
            return False
    return any(word not in _STOP and not locked[index] for index, word in enumerate(folded))


def _add_lexical_queries(expansions: list[LexicalExpansion], full: str, queries: list[str]) -> None:
    for item in expansions:
        for equivalent in item.equivalents:
            text = equivalent if _spans_whole(item.term, full) else _substitute(full, item.term, equivalent)
            _add_query(queries, text, full)


def _add_entity_queries(
    spans: list[tuple[int, int, tuple[_Hit, ...]]],
    ambiguous: bool,
    full: str,
    queries: list[str],
    anchors: list[str],
    scope: str,
) -> None:
    if ambiguous:
        return
    seen_entities: set[str] = set()
    for _start, _end, hits in spans:
        if len(hits) != 1:
            continue
        hit = hits[0]
        if hit.entity.entity_id in seen_entities:
            continue
        seen_entities.add(hit.entity.entity_id)
        if _audit_only(hit.tokens):
            continue
        matched = " ".join(hit.tokens)
        whole = _spans_whole(matched, full)
        for alias in hit.entity.aliases:
            folded_alias = alias.casefold()
            if folded_alias in {matched, full} or folded_alias in _AUDIT_ONLY:
                continue
            text = alias if whole else _substitute(full, matched, alias)
            _add_query(queries, text, full)
        if not whole:
            continue
        for verse_id in hit.entity.anchor_verses:
            if scope in {"OT", "NT"} and not verse_in_testament(verse_id, scope):
                continue
            if verse_id not in anchors:
                anchors.append(verse_id)


def _content(text: str) -> tuple[str, ...]:
    words: list[str] = []
    for raw in text.casefold().split():
        word = raw.strip(_EDGE)
        if word and word not in _STOP:
            words.append(word)
    return tuple(words)


def _spans_whole(surface: str, full: str) -> bool:
    """True when ``surface`` is the whole content of ``full``."""
    return _content(surface) == _content(full)


def _substitute(full: str, surface: str, replacement: str) -> str:
    """Replace the first ``surface`` span and keep the other query words."""
    tokens = full.split()
    surface_tokens = surface.split()
    width = len(surface_tokens)
    folded = [token.casefold() for token in tokens]
    wanted = [token.casefold() for token in surface_tokens]
    for index in range(0, len(tokens) - width + 1):
        if folded[index : index + width] != wanted:
            continue
        return " ".join([*tokens[:index], *replacement.split(), *tokens[index + width :]])
    return replacement


def _audit_only(tokens: tuple[str, ...]) -> bool:
    content = [token for token in tokens if token not in _STOP]
    return bool(content) and all(token in _AUDIT_ONLY for token in content)


def _add_query(queries: list[str], text: str, current: str) -> None:
    cleaned = " ".join(text.split())
    if not cleaned or cleaned.casefold() == current.casefold():
        return
    if not _searchable(cleaned):
        return
    if all(item.casefold() != cleaned.casefold() for item in queries):
        queries.append(cleaned)


def _searchable(text: str) -> bool:
    words = [word.strip(_EDGE).casefold() for word in text.split()]
    return any(word and word not in _UNSEARCHABLE for word in words)


def _split_filters(strongs: tuple[str, ...], lemmas: tuple[str, ...]) -> tuple[list[str], list[str]]:
    strong_tokens: list[str] = []
    lemma_tokens: list[str] = []
    for label, values in (("strongs", strongs), ("lemma", lemmas)):
        if not isinstance(values, tuple):
            raise ValueError(f"{label} must be a tuple of text")
        for value in values:
            token = _filter_token(value, label)
            if _STRONG.fullmatch(token):
                strong_tokens.append(token)
            else:
                lemma_tokens.append(token)
    return strong_tokens, lemma_tokens


def _filter_token(value: object, label: str) -> str:
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError(f"{label} must be text")
    token = value.strip()
    if token == "" or len(token) > 80:
        raise ValueError(f"{label} is empty or too long")
    return token


def _stored_strongs(conn: psycopg.Connection[dict[str, Any]], tokens: list[str]) -> list[str]:
    """Exact tags plus lexicon rows for the same number, including G0026 for G26."""
    if not tokens:
        return []
    patterns = [pattern for token in tokens if (pattern := _strong_pattern(token)) is not None]
    exact = [token.upper() for token in tokens]
    with conn.cursor() as cur:
        cur.execute(_LEXICON_SQL, (exact, exact, patterns, patterns))
        fetched = cur.fetchall()
    found = set(exact)
    for item in fetched:
        if not isinstance(item, dict):
            continue
        for key in ("base_strong", "extended_strong"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                found.add(value.strip().upper())
    return sorted(found)


def _glosses(conn: psycopg.Connection[dict[str, Any]], fetched: list[Any]) -> dict[str, str]:
    tags: list[str] = []
    for item in fetched:
        value = item.get("strong_number")
        if isinstance(value, str) and value.strip():
            tags.append(value.strip().upper())
    unique = sorted(set(tags))
    if not unique:
        return {}
    with conn.cursor() as cur:
        cur.execute(_GLOSS_SQL, (unique, unique))
        rows = cur.fetchall()
    found: dict[str, str] = {}
    for item in rows:
        if not isinstance(item, dict):
            continue
        gloss = item.get("gloss")
        if not isinstance(gloss, str):
            continue
        for key in ("extended_strong", "base_strong"):
            value = item.get(key)
            if not isinstance(value, str):
                continue
            tag = value.strip().upper()
            if tag and tag not in found:
                found[tag] = gloss
    return found


def _strong_pattern(token: str) -> str | None:
    match = _STRONG.fullmatch(token.strip())
    if match is None:
        return None
    prefix = match.group(1).upper()
    digits = str(int(match.group(2)))
    return f"^{prefix}0*{digits}[A-Za-z]?$"


def _lemma_row(item: object, index: int) -> LemmaVerse:
    if not isinstance(item, dict):
        raise ValueError(f"lemma row {index} is missing")
    verse_id = _cell(item.get("verse_id"), f"lemma row {index} verse_id")
    language = _cell(item.get("language"), f"lemma row {index} language")
    lemma = _cell(item.get("lemma"), f"lemma row {index} lemma")
    strong_number = _cell(item.get("strong_number"), f"lemma row {index} strong_number")
    gloss = _cell(item.get("gloss"), f"lemma row {index} gloss")
    greek = language.casefold() == "greek" or strong_number.upper().startswith("G")
    return LemmaVerse(
        verse_id=verse_id,
        language=language,
        lemma=lemma,
        strong_number=strong_number,
        gloss=gloss,
        strong_certified=False if greek else None,
    )


def _cell(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Expected text at {where}")
    return value


def _load_rows(path: Path, columns: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    if not path.is_file():
        raise ValueError(f"missing {path.name}")
    text = path.read_text(encoding="utf-8")
    if "\r" in text:
        raise ValueError(f"{path.name} must be LF-only")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if not lines or tuple(lines[0].split("\t")) != columns:
        raise ValueError(f"{path.name} header does not match")
    rows: list[dict[str, str]] = []
    for line_no, line in enumerate(lines[1:], start=2):
        if line == "":
            continue
        parts = line.split("\t")
        if len(parts) != len(columns):
            raise ValueError(f"{path.name}:{line_no} expected {len(columns)} columns")
        rows.append(dict(zip(columns, parts, strict=True)))
    if not rows:
        raise ValueError(f"{path.name} has no rows")
    return tuple(rows)


def _load_archaic() -> dict[str, _Group]:
    index: dict[str, _Group] = {}
    for row in _load_rows(_ARCHAIC_PATH, _ARCHAIC_COLUMNS):
        terms = _pieces(row["modern_term"]) + _pieces(row["archaic_or_biblical_terms"])
        if len(terms) < 2:
            raise ValueError(f"lexical group {terms!r} needs two sides")
        folded = frozenset(term.casefold() for term in terms)
        group = _Group(tuple(terms), folded, row["category"].strip())
        if group.category not in {"archaic_english", "modern_equivalent"}:
            raise ValueError(f"unknown lexical category {group.category}")
        for term in folded:
            if term in index:
                raise ValueError(f"duplicate lexical term {term}")
            index[term] = group
    return index


def _load_entities() -> tuple[dict[tuple[str, ...], tuple[_Hit, ...]], int]:
    catalog: dict[tuple[str, ...], list[_Hit]] = {}
    seen_ids: set[str] = set()
    max_width = 1
    for index, row in enumerate(_load_rows(_ENTITY_PATH, _ENTITY_COLUMNS)):
        entity_id = row["entity_id"].strip()
        if _ENTITY_ID.fullmatch(entity_id) is None:
            raise ValueError(f"bad entity_id {entity_id}")
        if entity_id in seen_ids:
            raise ValueError(f"duplicate entity_id {entity_id}")
        seen_ids.add(entity_id)
        scope = row["scope"].strip()
        if scope not in {"", "OT", "NT"}:
            raise ValueError(f"{entity_id} scope must be OT, NT, or empty")
        aliases = _pieces(row["aliases"])
        if not aliases:
            raise ValueError(f"{entity_id} needs an alias")
        alias_tokens: list[tuple[str, ...]] = []
        seen_alias: set[tuple[str, ...]] = set()
        for alias in aliases:
            tokens = tuple(part.strip(_EDGE).casefold() for part in alias.split())
            if not tokens or any(part == "" for part in tokens):
                raise ValueError(f"{entity_id} has an empty alias")
            if tokens in seen_alias:
                continue
            seen_alias.add(tokens)
            alias_tokens.append(tokens)
        anchors = _anchors(row["anchor_verses"], entity_id)
        entity = _Entity(
            entity_id=entity_id,
            entity_type=row["entity_type"].strip(),
            canonical_name=row["canonical_name"].strip(),
            aliases=tuple(aliases),
            alias_tokens=tuple(alias_tokens),
            scope=scope,
            collision_guard=row["collision_guard"].strip(),
            anchor_verses=anchors,
            index=index,
        )
        for alias, tokens in zip(entity.aliases, entity.alias_tokens, strict=True):
            catalog.setdefault(tokens, []).append(_Hit(entity, alias, tokens))
            max_width = max(max_width, len(tokens))
    frozen = {key: tuple(sorted(value, key=lambda hit: hit.entity.index)) for key, value in catalog.items()}
    return frozen, max_width


def _pieces(value: str) -> list[str]:
    parts = [part.strip() for part in value.split("|")]
    return [part for part in parts if part]


def _anchors(value: str, entity_id: str) -> tuple[str, ...]:
    if value.strip() == "":
        return ()
    found: list[str] = []
    for part in value.replace(",", "|").split("|"):
        verse_id = part.strip()
        if verse_id == "":
            continue
        if _ANCHOR.fullmatch(verse_id) is None:
            raise ValueError(f"{entity_id} anchor {verse_id} is not a verse id")
        if verse_id not in found:
            found.append(verse_id)
    return tuple(found)


def _phrase_table(index: dict[str, _Group]) -> tuple[tuple[tuple[str, ...], _Group], ...]:
    rows: list[tuple[tuple[str, ...], _Group]] = []
    seen: set[tuple[str, ...]] = set()
    for term, group in index.items():
        if " " not in term:
            continue
        tokens = tuple(term.split())
        if not tokens or tokens in seen:
            continue
        seen.add(tokens)
        rows.append((tokens, group))
    rows.sort(key=lambda item: len(item[0]), reverse=True)
    return tuple(rows)


_BY_TERM = _load_archaic()
_PHRASES = _phrase_table(_BY_TERM)
_ALIASES, _MAX_ALIAS = _load_entities()
