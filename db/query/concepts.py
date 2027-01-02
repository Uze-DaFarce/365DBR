"""Modern-concept routes and secular-premise refutations. Read-only.

Loads ``db/data/tier1_concepts_and_principles.tsv`` and
``db/data/tier1_secular_premises.tsv``. A modern situation maps to Tier 1
principle anchors. A modern invention logs literal silence and still
returns those anchors. A secular label names its flagged assumption and
the Tier 1 correction. There is no Tier 5 and no ``strong_norm`` column.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_DATA = Path(__file__).resolve().parents[1] / "data"
_CONCEPT_PATH = _DATA / "tier1_concepts_and_principles.tsv"
_PREMISE_PATH = _DATA / "tier1_secular_premises.tsv"
_CONCEPT_COLUMNS = (
    "concept_id",
    "trigger_terms",
    "routing_mode",
    "biblical_principle_terms",
    "anchor_verses",
    "notes",
)
_PREMISE_COLUMNS = (
    "premise_id",
    "trigger_terms",
    "flagged_assumption",
    "tier1_correction",
    "anchor_verses",
    "notes",
)
_MODES = frozenset({"principle_direct", "literal_silent_principle_applies"})
_EDGE = ".,;:!?\"'”’()[]"
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_ASSUMPTION = re.compile(r"^[a-z][a-z0-9_]*$")
_ANCHOR = re.compile(r"^((?:[1-3])?[A-Z]{2,3})\.(\d+)\.(\d+)(?:-(\d+))?$")


@dataclass(frozen=True, slots=True)
class ConceptRoute:
    """One modern concept matched in a query, with its Tier 1 anchors."""

    concept_id: str
    routing_mode: str
    literal_term_silent: bool
    matched_trigger: str
    biblical_principle_terms: tuple[str, ...]
    anchor_verses: tuple[str, ...]
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "routing_mode": self.routing_mode,
            "literal_term_silent": self.literal_term_silent,
            "matched_trigger": self.matched_trigger,
            "biblical_principle_terms": list(self.biblical_principle_terms),
            "anchor_verses": list(self.anchor_verses),
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class SecularPremiseRefutation:
    """One secular label, the assumption it smuggles, and the Tier 1 correction."""

    premise_id: str
    matched_trigger: str
    trigger_terms: tuple[str, ...]
    flagged_assumption: str
    tier1_correction: str
    anchor_verses: tuple[str, ...]
    notes: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "premise_id": self.premise_id,
            "matched_trigger": self.matched_trigger,
            "trigger_terms": list(self.trigger_terms),
            "flagged_assumption": self.flagged_assumption,
            "tier1_correction": self.tier1_correction,
            "anchor_verses": list(self.anchor_verses),
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class ConceptResolution:
    """Concept routes, one secular-premise refutation, and the Tier 1 anchors."""

    concept_routing: tuple[ConceptRoute, ...]
    secular_premise_refutation: SecularPremiseRefutation | None
    literal_term_silent: bool
    anchor_verse_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Concept:
    concept_id: str
    routing_mode: str
    triggers: tuple[tuple[str, ...], ...]
    trigger_text: tuple[str, ...]
    principles: tuple[str, ...]
    anchors: tuple[str, ...]
    notes: str


@dataclass(frozen=True, slots=True)
class _Premise:
    premise_id: str
    triggers: tuple[tuple[str, ...], ...]
    trigger_text: tuple[str, ...]
    flagged_assumption: str
    tier1_correction: str
    anchors: tuple[str, ...]
    notes: str
    index: int


def resolve_concepts(query: str) -> ConceptResolution:
    """Match ``query`` against the concept and secular-premise registries.

    Trigger phrases match whole tokens. Hyphenated compounds match their parts,
    so ``all-knowing`` and ``all knowing`` are the same trigger. A trigger
    that contains ``+`` matches when each part is present anywhere in the
    query. A one- or two-letter trigger matches only inside a longer query,
    so a bare place name such as Ai is left alone. The caller's words are
    not rewritten.
    """
    if not isinstance(query, str) or "\x00" in query:
        raise ValueError("query must be text")
    tokens = _tokens(query)
    routes: list[ConceptRoute] = []
    anchors: list[str] = []
    for concept in _CONCEPTS:
        matched = _best_trigger(tokens, concept.triggers, concept.trigger_text)
        if matched is None:
            continue
        silent = concept.routing_mode == "literal_silent_principle_applies"
        routes.append(
            ConceptRoute(
                concept_id=concept.concept_id,
                routing_mode=concept.routing_mode,
                literal_term_silent=silent,
                matched_trigger=matched,
                biblical_principle_terms=concept.principles,
                anchor_verses=concept.anchors,
                notes=concept.notes,
            )
        )
        for verse_id in concept.anchors:
            if verse_id not in anchors:
                anchors.append(verse_id)
    premise = _best_premise(tokens)
    if premise is not None:
        for verse_id in premise.anchor_verses:
            if verse_id not in anchors:
                anchors.append(verse_id)
    return ConceptResolution(
        concept_routing=tuple(routes),
        secular_premise_refutation=premise,
        literal_term_silent=any(row.literal_term_silent for row in routes),
        anchor_verse_ids=tuple(anchors),
    )


def unchallenged_premise_hit(premise: SecularPremiseRefutation, text: str, flags: Sequence[str]) -> bool:
    """True when ``text`` uses the secular label and does not flag that assumption.

    A row that already names ``flagged_assumption`` has challenged the label.
    Those rows stay. A row that repeats the label without that flag is an
    unchallenged secular hit and is dropped from Tiers 2-4.
    """
    if not isinstance(text, str) or "\x00" in text:
        raise ValueError("text must be text")
    folded = " ".join(text.casefold().split())
    if not any(trigger.casefold() in folded for trigger in premise.trigger_terms):
        return False
    return premise.flagged_assumption not in flags


def _best_premise(tokens: tuple[str, ...]) -> SecularPremiseRefutation | None:
    chosen: tuple[tuple[int, int, int], SecularPremiseRefutation] | None = None
    for premise in _PREMISES:
        matched = _best_trigger(tokens, premise.triggers, premise.trigger_text)
        if matched is None:
            continue
        rank = (len(matched.split()), len(matched), -premise.index)
        row = SecularPremiseRefutation(
            premise_id=premise.premise_id,
            matched_trigger=matched,
            trigger_terms=premise.trigger_text,
            flagged_assumption=premise.flagged_assumption,
            tier1_correction=premise.tier1_correction,
            anchor_verses=premise.anchors,
            notes=premise.notes,
        )
        if chosen is None or rank > chosen[0]:
            chosen = (rank, row)
    if chosen is None:
        return None
    return chosen[1]


def _best_trigger(
    tokens: tuple[str, ...],
    triggers: tuple[tuple[str, ...], ...],
    texts: tuple[str, ...],
) -> str | None:
    best: tuple[int, int, str] | None = None
    for phrase, text in zip(triggers, texts, strict=True):
        if len(phrase) == 1 and len(phrase[0]) < 3 and len(tokens) < 3:
            continue
        if not _contains(tokens, phrase):
            continue
        if best is None or (len(phrase), len(text)) > (best[0], best[1]):
            best = (len(phrase), len(text), text)
    if best is None:
        return None
    return best[2]


def _contains(tokens: tuple[str, ...], phrase: tuple[str, ...]) -> bool:
    if phrase and phrase[0] == "+":
        needed = phrase[1:]
        return bool(needed) and all(part in tokens for part in needed)
    width = len(phrase)
    if width == 0 or width > len(tokens):
        return False
    for index in range(0, len(tokens) - width + 1):
        if tokens[index : index + width] == phrase:
            return True
    return False


def _tokens(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for raw in text.split():
        word = raw.strip(_EDGE).casefold()
        if word:
            found.extend(_split_compound(word))
    return tuple(found)


def _split_compound(word: str) -> tuple[str, ...]:
    """Same hyphen split as a content token. ``all-knowing`` is ``all``, ``knowing``."""
    parts = tuple(part for part in word.split("-") if part)
    return parts if parts else (word,)


def _phrase_tokens(phrase: str) -> tuple[str, ...]:
    if "+" in phrase:
        pieces: list[str] = []
        for part in phrase.split("+"):
            cleaned = part.strip()
            if cleaned == "":
                return ()
            for word in cleaned.split():
                token = word.strip(_EDGE).casefold()
                if token:
                    pieces.extend(_split_compound(token))
        if not pieces:
            return ()
        return ("+", *pieces)
    tokens: list[str] = []
    for part in phrase.split():
        token = part.strip(_EDGE).casefold()
        if token:
            tokens.extend(_split_compound(token))
    return tuple(tokens)


def _load_concepts() -> tuple[_Concept, ...]:
    rows: list[_Concept] = []
    seen_ids: set[str] = set()
    seen_triggers: set[tuple[str, ...]] = set()
    for row in _load_rows(_CONCEPT_PATH, _CONCEPT_COLUMNS):
        concept_id = row["concept_id"].strip()
        if _ID.fullmatch(concept_id) is None:
            raise ValueError(f"bad concept_id {concept_id}")
        if concept_id in seen_ids:
            raise ValueError(f"duplicate concept_id {concept_id}")
        seen_ids.add(concept_id)
        mode = row["routing_mode"].strip()
        if mode not in _MODES:
            raise ValueError(f"{concept_id} routing_mode is not a known mode")
        triggers, texts = _trigger_pairs(row["trigger_terms"], concept_id, seen_triggers)
        principles = _pieces(row["biblical_principle_terms"], f"{concept_id} principles")
        notes = row["notes"].strip()
        if notes == "":
            raise ValueError(f"{concept_id} notes are empty")
        rows.append(
            _Concept(
                concept_id=concept_id,
                routing_mode=mode,
                triggers=triggers,
                trigger_text=texts,
                principles=principles,
                anchors=_expand_anchors(row["anchor_verses"], concept_id),
                notes=notes,
            )
        )
    if not rows:
        raise ValueError("tier1_concepts_and_principles.tsv has no rows")
    return tuple(rows)


def _load_premises() -> tuple[_Premise, ...]:
    rows: list[_Premise] = []
    seen_ids: set[str] = set()
    seen_triggers: set[tuple[str, ...]] = set()
    for index, row in enumerate(_load_rows(_PREMISE_PATH, _PREMISE_COLUMNS)):
        premise_id = row["premise_id"].strip()
        if _ID.fullmatch(premise_id) is None:
            raise ValueError(f"bad premise_id {premise_id}")
        if premise_id in seen_ids:
            raise ValueError(f"duplicate premise_id {premise_id}")
        seen_ids.add(premise_id)
        assumption = row["flagged_assumption"].strip()
        if _ASSUMPTION.fullmatch(assumption) is None:
            raise ValueError(f"{premise_id} flagged_assumption is not a token")
        correction = row["tier1_correction"].strip()
        if correction == "":
            raise ValueError(f"{premise_id} tier1_correction is empty")
        notes = row["notes"].strip()
        if notes == "":
            raise ValueError(f"{premise_id} notes are empty")
        triggers, texts = _trigger_pairs(row["trigger_terms"], premise_id, seen_triggers)
        rows.append(
            _Premise(
                premise_id=premise_id,
                triggers=triggers,
                trigger_text=texts,
                flagged_assumption=assumption,
                tier1_correction=correction,
                anchors=_expand_anchors(row["anchor_verses"], premise_id),
                notes=notes,
                index=index,
            )
        )
    if not rows:
        raise ValueError("tier1_secular_premises.tsv has no rows")
    return tuple(rows)


def _trigger_pairs(
    value: str,
    owner: str,
    seen: set[tuple[str, ...]],
) -> tuple[tuple[tuple[str, ...], ...], tuple[str, ...]]:
    phrases = _pieces(value, f"{owner} triggers")
    triggers: list[tuple[str, ...]] = []
    texts: list[str] = []
    for phrase in phrases:
        tokens = _phrase_tokens(phrase)
        if not tokens or any(part == "" for part in tokens):
            raise ValueError(f"{owner} has an empty trigger")
        if tokens in seen:
            raise ValueError(f"duplicate trigger {phrase}")
        seen.add(tokens)
        triggers.append(tokens)
        texts.append(phrase)
    return tuple(triggers), tuple(texts)


def _pieces(value: str, where: str) -> tuple[str, ...]:
    parts = tuple(part.strip() for part in value.split("|") if part.strip())
    if not parts:
        raise ValueError(f"{where} are empty")
    return parts


def _expand_anchors(value: str, owner: str) -> tuple[str, ...]:
    found: list[str] = []
    for part in value.split(","):
        piece = part.strip()
        if piece == "":
            continue
        match = _ANCHOR.fullmatch(piece)
        if match is None:
            raise ValueError(f"{owner} anchor {piece} is not a verse id")
        book, chapter, start_text, end_text = match.groups()
        start = int(start_text)
        end = start if end_text is None else int(end_text)
        if start < 1 or end < start:
            raise ValueError(f"{owner} anchor {piece} is not a verse range")
        for verse in range(start, end + 1):
            verse_id = f"{book}.{chapter}.{verse}"
            if verse_id not in found:
                found.append(verse_id)
    if not found:
        raise ValueError(f"{owner} has no anchor verse")
    return tuple(found)


def _load_rows(path: Path, columns: tuple[str, ...]) -> tuple[dict[str, str], ...]:
    if not path.is_file():
        raise ValueError(f"missing {path.name}")
    text = path.read_text(encoding="utf-8")
    if "\r" in text or not text.endswith("\n"):
        raise ValueError(f"{path.name} must be LF-only")
    lines = text.split("\n")[:-1]
    if not lines or tuple(lines[0].split("\t")) != columns:
        raise ValueError(f"{path.name} header does not match")
    rows: list[dict[str, str]] = []
    for line_no, line in enumerate(lines[1:], start=2):
        if line == "" or "\t" not in line and len(columns) > 1:
            raise ValueError(f"{path.name}:{line_no} is empty")
        parts = line.split("\t")
        if len(parts) != len(columns):
            raise ValueError(f"{path.name}:{line_no} expected {len(columns)} columns")
        rows.append(dict(zip(columns, parts, strict=True)))
    return tuple(rows)


_CONCEPTS = _load_concepts()
_PREMISES = _load_premises()
