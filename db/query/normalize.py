"""Deterministic literal normalization for a Tier 1 vault query.

Abbreviation expansion and leading question frames rewrite the search
string. Scripture-defined name groups add equivalent search strings and
the verses that state the equivalence. The original claim is not replaced
in the vault payload. Callers keep both strings and ``expansions_applied``.
"""

from __future__ import annotations

from dataclasses import dataclass

from .concepts import ConceptRoute, SecularPremiseRefutation, resolve_concepts
from .lexical import EntityResolution, LexicalExpansion, resolve_lexical

_ABBREVIATIONS: dict[str, str] = {
    "mt": "Mount",
    "mt.": "Mount",
    "st": "Saint",
    "st.": "Saint",
    "gen": "Genesis",
    "gen.": "Genesis",
    "exo": "Exodus",
    "exo.": "Exodus",
    "exod": "Exodus",
    "exod.": "Exodus",
    "ex": "Exodus",
    "ex.": "Exodus",
    "lev": "Leviticus",
    "lev.": "Leviticus",
    "num": "Numbers",
    "num.": "Numbers",
    "deut": "Deuteronomy",
    "deut.": "Deuteronomy",
    "dt": "Deuteronomy",
    "dt.": "Deuteronomy",
    "josh": "Joshua",
    "josh.": "Joshua",
    "judg": "Judges",
    "judg.": "Judges",
    "ps": "Psalm",
    "ps.": "Psalm",
    "psa": "Psalm",
    "psa.": "Psalm",
    "prov": "Proverbs",
    "prov.": "Proverbs",
    "isa": "Isaiah",
    "isa.": "Isaiah",
    "jer": "Jeremiah",
    "jer.": "Jeremiah",
    "ezek": "Ezekiel",
    "ezek.": "Ezekiel",
    "dan": "Daniel",
    "dan.": "Daniel",
    "hos": "Hosea",
    "hos.": "Hosea",
    "joel": "Joel",
    "joel.": "Joel",
    "amos": "Amos",
    "amos.": "Amos",
    "obad": "Obadiah",
    "obad.": "Obadiah",
    "jon": "Jonah",
    "jon.": "Jonah",
    "mic": "Micah",
    "mic.": "Micah",
    "nah": "Nahum",
    "nah.": "Nahum",
    "hab": "Habakkuk",
    "hab.": "Habakkuk",
    "zeph": "Zephaniah",
    "zeph.": "Zephaniah",
    "hag": "Haggai",
    "hag.": "Haggai",
    "zech": "Zechariah",
    "zech.": "Zechariah",
    "mal": "Malachi",
    "mal.": "Malachi",
    "matt": "Matthew",
    "matt.": "Matthew",
    "mat": "Matthew",
    "mat.": "Matthew",
    "mk": "Mark",
    "mk.": "Mark",
    "lk": "Luke",
    "lk.": "Luke",
    "jn": "John",
    "jn.": "John",
    "jhn": "John",
    "jhn.": "John",
    "rom": "Romans",
    "rom.": "Romans",
    "cor": "Corinthians",
    "cor.": "Corinthians",
    "gal": "Galatians",
    "gal.": "Galatians",
    "eph": "Ephesians",
    "eph.": "Ephesians",
    "phil": "Philippians",
    "phil.": "Philippians",
    "col": "Colossians",
    "col.": "Colossians",
    "thess": "Thessalonians",
    "thess.": "Thessalonians",
    "tim": "Timothy",
    "tim.": "Timothy",
    "tit": "Titus",
    "tit.": "Titus",
    "phlm": "Philemon",
    "phlm.": "Philemon",
    "heb": "Hebrews",
    "heb.": "Hebrews",
    "jas": "James",
    "jas.": "James",
    "pet": "Peter",
    "pet.": "Peter",
    "jude": "Jude",
    "jude.": "Jude",
    "rev": "Revelation",
    "rev.": "Revelation",
}
_FRAMES = frozenset({"is", "was", "are", "were", "did", "does", "do", "can", "will"})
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
_TRAIL = ".,;:!?\"'”’"


@dataclass(frozen=True, slots=True)
class _Group:
    """One Scripture-defined name group.

    ``triggers`` are the surface forms that open the group. ``replacements``
    are the forms substituted into extra Tier 1 searches. ``members`` are
    excluded when deciding whether the query has any other content word.
    """

    triggers: tuple[tuple[str, ...], ...]
    replacements: tuple[tuple[str, ...], ...]
    members: tuple[tuple[str, ...], ...]
    anchors: tuple[str, ...]


# REV.12.9 and REV.20.2 name the dragon, that old serpent, the Devil, and Satan as one.
_SATAN = _Group(
    triggers=(("old", "serpent"), ("satan",), ("devil",), ("dragon",), ("serpent",)),
    replacements=(("satan",), ("devil",), ("old", "serpent"), ("dragon",)),
    members=(("old", "serpent"), ("satan",), ("devil",), ("dragon",), ("serpent",)),
    anchors=("REV.12.9", "REV.20.2"),
)
# GEN.2.4 uses "the LORD God". PSA.83.18 gives the name JEHOVAH.
# Only the forms absent from the KJV search text open this group.
_DIVINE = _Group(
    triggers=(("yahweh",), ("jehovah",)),
    replacements=(("lord",), ("god",)),
    members=(("yahweh",), ("jehovah",), ("lord",), ("god",)),
    anchors=("GEN.2.4", "PSA.83.18"),
)
_GROUPS = (_SATAN, _DIVINE)


@dataclass(frozen=True, slots=True)
class NormalizedQuery:
    """One deterministic rewrite of a vault query.

    ``normalized`` is the phrase-search string after abbreviation expansion
    and leading question-frame stripping. ``equivalence_queries`` are extra
    AND searches. ``anchor_verse_ids`` are the verses that state a group
    which this query actually used. ``expansions_applied`` is the audit list.
    """

    original: str
    normalized: str
    expansions_applied: tuple[str, ...]
    equivalence_queries: tuple[str, ...]
    anchor_verse_ids: tuple[str, ...]
    lexical_expansions: tuple[LexicalExpansion, ...] = ()
    entities_resolved: tuple[EntityResolution, ...] = ()
    testament_scope: str = ""
    concept_routing: tuple[ConceptRoute, ...] = ()
    secular_premise_refutation: SecularPremiseRefutation | None = None
    literal_term_silent: bool = False


def normalize_query(query: str) -> NormalizedQuery:
    """Rewrite ``query`` without changing a string that has no rule match.

    A second call on ``normalized`` does not stack abbreviation or question
    rewrites. Equivalence lines are recorded only when the query still has
    a content word outside the matched name group.
    """
    if not isinstance(query, str):
        raise ValueError("query must be text")
    original = " ".join(query.split())
    tokens, abbrev_notes = _abbreviations(original.split())
    tokens, frame_notes = _frames(tokens)
    normalized = " ".join(tokens)
    notes = abbrev_notes + frame_notes
    queries, anchors, equiv_notes = _equivalence(tokens, normalized)
    lexical = resolve_lexical(normalized)
    merged_queries = list(queries)
    merged_anchors = list(anchors)
    for alternate in lexical.equivalence_queries:
        if alternate not in merged_queries:
            merged_queries.append(alternate)
    for verse_id in lexical.anchor_verse_ids:
        if verse_id not in merged_anchors:
            merged_anchors.append(verse_id)
    concepts = resolve_concepts(normalized)
    for verse_id in concepts.anchor_verse_ids:
        if verse_id not in merged_anchors:
            merged_anchors.append(verse_id)
    return NormalizedQuery(
        original=original,
        normalized=normalized,
        expansions_applied=tuple(notes + equiv_notes),
        equivalence_queries=tuple(merged_queries),
        anchor_verse_ids=tuple(merged_anchors),
        lexical_expansions=lexical.lexical_expansions,
        entities_resolved=lexical.entities_resolved,
        testament_scope=lexical.testament_scope,
        concept_routing=concepts.concept_routing,
        secular_premise_refutation=concepts.secular_premise_refutation,
        literal_term_silent=concepts.literal_term_silent,
    )


def _abbreviations(tokens: list[str]) -> tuple[list[str], list[str]]:
    rewritten: list[str] = []
    notes: list[str] = []
    for token in tokens:
        body, extra = _split_extra(token)
        key = body.casefold()
        replacement = _ABBREVIATIONS.get(key)
        if replacement is None and key.endswith("."):
            replacement = _ABBREVIATIONS.get(key[:-1])
        if replacement is None:
            rewritten.append(token)
            continue
        rewritten.append(replacement + extra)
        notes.append(f"abbreviation: {body} -> {replacement}")
    return rewritten, notes


def _split_extra(token: str) -> tuple[str, str]:
    body = token
    extra = ""
    while body and body[-1] in ",;:!?\"'”’":
        extra = body[-1] + extra
        body = body[:-1]
    return body, extra


def _frames(tokens: list[str]) -> tuple[list[str], list[str]]:
    notes: list[str] = []
    index = 0
    while index < len(tokens) and _word(tokens[index]) in _FRAMES:
        index += 1
    if index == 0 or index == len(tokens):
        return tokens, notes
    for token in tokens[:index]:
        notes.append(f"question_frame: stripped leading {token}")
    return tokens[index:], notes


def _word(token: str) -> str:
    return token.casefold().strip(_TRAIL)


def _equivalence(
    tokens: list[str],
    normalized: str,
) -> tuple[list[str], tuple[str, ...], list[str]]:
    folded = [_word(token) for token in tokens]
    queries: list[str] = []
    anchors: list[str] = []
    notes: list[str] = []
    seen: set[str] = set()
    for group in _GROUPS:
        trigger_spans = _find_spans(folded, group.triggers)
        if not trigger_spans:
            continue
        member_spans = _find_spans(folded, group.members)
        if not _outside(folded, member_spans):
            continue
        label = ", ".join(group.anchors)
        surface = " ".join(folded[trigger_spans[0][0] : trigger_spans[0][1]])
        if normalized and normalized not in seen:
            seen.add(normalized)
            queries.append(normalized)
        for replacement in group.replacements:
            if any(folded[start:end] == list(replacement) for start, end in trigger_spans):
                continue
            alternate = _substitute(tokens, trigger_spans, replacement)
            target = " ".join(replacement)
            notes.append(f"scripture_equivalence: {surface} -> {target} ({label})")
            if alternate and alternate not in seen:
                seen.add(alternate)
                queries.append(alternate)
        for verse_id in group.anchors:
            if verse_id not in anchors:
                anchors.append(verse_id)
    return queries, tuple(anchors), notes


def _outside(tokens: list[str], spans: list[tuple[int, int]]) -> bool:
    covered = [False] * len(tokens)
    for start, end in spans:
        for index in range(start, end):
            covered[index] = True
    return any(not covered[index] and tokens[index] not in _STOP for index in range(len(tokens)))


def _find_spans(tokens: list[str], phrases: tuple[tuple[str, ...], ...]) -> list[tuple[int, int]]:
    occupied = [False] * len(tokens)
    spans: list[tuple[int, int]] = []
    for phrase in sorted(phrases, key=len, reverse=True):
        width = len(phrase)
        if width == 0:
            continue
        for index in range(0, len(tokens) - width + 1):
            if any(occupied[index : index + width]):
                continue
            if tuple(tokens[index : index + width]) != phrase:
                continue
            for cursor in range(index, index + width):
                occupied[cursor] = True
            spans.append((index, index + width))
    spans.sort()
    return spans


def _substitute(tokens: list[str], spans: list[tuple[int, int]], replacement: tuple[str, ...]) -> str:
    bounds = {start: end for start, end in spans}
    rewritten: list[str] = []
    index = 0
    while index < len(tokens):
        end = bounds.get(index)
        if end is None:
            rewritten.append(tokens[index])
            index += 1
            continue
        rewritten.extend(replacement)
        index = end
    return " ".join(rewritten)
