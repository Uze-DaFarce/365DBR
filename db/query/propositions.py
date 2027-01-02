"""Subject–predicate–object propositions and speaker guardrails. Read-only.

Loads ``db/data/tier1_propositions.tsv``. An assertion that matches a
``contradicts_tier1`` rule is a Tier 1 refutation. A question that matches
the same rule is answered from those verses and is not treated as the
speaker's own false claim. Negation markers stay on the tuple.

A quoted speaker whose statement is explicitly refuted is marked in the
payload. The result means the word is written. It does not mean God said it.
Greek ``strong_number`` is not read. There is no ``strong_norm`` column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .normalize import bare_quoted_deity, quantity_qualifiers
from .veracity import get_verse_attributions

_PATH = Path(__file__).resolve().parents[1] / "data" / "tier1_propositions.tsv"
_COLUMNS = (
    "rule_id",
    "subject_group",
    "predicate_group",
    "object_group",
    "polarity",
    "verdict",
    "refuting_verses",
    "reason",
)
_POLARITY = frozenset({"affirm", "negated", "any"})
_VERDICTS = frozenset({"contradicts_tier1", "tier1_speaks"})
_MODES = frozenset({"question", "assertion", "lookup"})
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSE = re.compile(r"^(?:[1-3])?[A-Z]{2,3}\.\d+\.\d+$")
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_GAP = 8
_NEGATION = frozenset(
    {
        "aren't",
        "cannot",
        "can't",
        "didn't",
        "doesn't",
        "don't",
        "isn't",
        "never",
        "no",
        "not",
        "wasn't",
        "weren't",
        "won't",
    }
)
_FRAMES = frozenset(
    {
        "are",
        "can",
        "could",
        "did",
        "do",
        "does",
        "how",
        "is",
        "should",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "would",
    }
)
_EXCEPTION = frozenset({"besides", "but", "except", "other", "save"})
_SPEAKER_RULE = "The result means the word is written. It does not mean God said it."


@dataclass(frozen=True, slots=True)
class PropositionAnalysis:
    """One extracted tuple and the rule outcome for this query mode.

    ``verdict`` is the outcome applied to the query. A question that matches
    a refutation rule is ``tier1_speaks``. ``halts`` is true only when an
    assertion or lookup contradicts Tier 1.
    """

    subject: str
    predicate: str
    object_text: str
    negated: bool
    rule_id: str | None
    verdict: str | None
    reason: str
    verse_ids: tuple[str, ...]
    halts: bool
    quantity_qualifiers: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "predicate": self.predicate,
            "object": self.object_text,
            "negated": self.negated,
            "rule_id": self.rule_id,
            "verdict": self.verdict,
            "quantity_qualifiers": list(self.quantity_qualifiers),
        }


@dataclass(frozen=True, slots=True)
class _Rule:
    rule_id: str
    subjects: tuple[tuple[str, ...], ...]
    predicates: tuple[tuple[str, ...], ...]
    objects: tuple[tuple[str, ...], ...]
    polarity: str
    verdict: str
    verses: tuple[str, ...]
    reason: str
    phrase: bool
    jesus_exception: bool


def evaluate_proposition(claim: str, *, query_mode: str | None = None) -> PropositionAnalysis:
    """Extract one tuple and match it against the proposition registry.

    ``query_mode`` is ``question``, ``assertion``, ``lookup``, or omitted.
    Omitted mode treats a leading question word or a question mark as a
    question. Negation markers are ``not``, ``never``, ``no``, ``didn't``,
    ``cannot``, and ``can't``.
    """
    if not isinstance(claim, str) or "\x00" in claim:
        raise ValueError("claim must be text")
    mode = _mode(claim, query_mode)
    tokens = _tokens(claim)
    negated = _negated(tokens)
    qualifiers = quantity_qualifiers(claim)
    if bare_quoted_deity(claim):
        obj = "gods" if "gods" in tokens else "god" if "god" in tokens else ""
        return PropositionAnalysis("", "", obj, False, None, None, "", (), False, qualifiers)
    if not tokens:
        return _empty(negated, qualifiers)
    remainder = _permission_remainder(tokens)
    if remainder:
        inner = _match_rules(remainder, mode, qualifiers)
        if inner is not None:
            return inner
        if not _negated(remainder):
            acted = _permission_action(remainder, mode, qualifiers)
            if acted is not None:
                return acted
    matched = _match_rules(tokens, mode, qualifiers)
    if matched is not None:
        return matched
    subject, predicate, object_text = _best_effort(tokens)
    return PropositionAnalysis(subject, predicate, object_text, negated, None, None, "", (), False, qualifiers)


def apply_speaker_guardrail(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flag Tier 1 hits whose quoted speaker is explicitly refuted.

    The badge is on the hit. ``divine_endorsement`` is false for that hit.
    ``veracity`` is false and ``refuted_speaker_quote`` is true. Other hits
    keep their fields and record ``refuted_speaker_quote`` false.
    """
    if isinstance(hits, str) or not isinstance(hits, list):
        raise ValueError("hits must be a list of objects")
    guarded: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            raise ValueError("hits must be a list of objects")
        guarded.append(_guard_hit(hit))
    return guarded


_DEITY_WORDS = frozenset({"god", "lord", "jesus", "yahweh", "jehovah"})
_SPEECH_WORDS = frozenset({"said", "says", "saith", "told"})
_PERMISSION_WORDS = frozenset({"can", "may", "okay", "ok", "fine"})
_PERMISSION_FILLERS = frozenset(
    {
        "a",
        "an",
        "can",
        "fine",
        "i",
        "is",
        "it",
        "it's",
        "its",
        "may",
        "my",
        "ok",
        "okay",
        "that",
        "the",
        "to",
        "you",
    }
)
_PERMISSION_ACTIONS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("get", "drunk"), "drunkenness_justified"),
    (("be", "drunk"), "drunkenness_justified"),
    (("lying",), "lying_justified"),
    (("lie",), "lying_justified"),
    (("stealing",), "theft_justified"),
    (("steal",), "theft_justified"),
    (("hating",), "hatred_justified"),
    (("hate",), "hatred_justified"),
    (("drunk",), "drunkenness_justified"),
)


def _match_rules(
    tokens: list[str],
    mode: str,
    qualifiers: tuple[str, ...],
) -> PropositionAnalysis | None:
    negated = _negated(tokens)
    for rule in _RULES:
        if rule.polarity == "affirm" and negated:
            continue
        if rule.polarity == "negated" and not negated:
            continue
        matched = _match_phrase(rule, tokens) if rule.phrase else _match_spo(rule, tokens)
        if matched is None:
            continue
        subject, predicate, object_text, phrase_negated = matched
        return _outcome(rule, subject, predicate, object_text, phrase_negated or negated, mode, qualifiers)
    return None


def _permission_remainder(tokens: list[str]) -> list[str] | None:
    """Inner claim when God is cited as permitting a human action.

    ``cannot`` is not a permission word. The remainder keeps the action so
    ``okay to lie`` still matches before fillers are stripped.
    """
    for index, token in enumerate(tokens):
        if token not in _SPEECH_WORDS:
            continue
        start = max(0, index - _GAP)
        if not any(item in _DEITY_WORDS for item in tokens[start:index]):
            continue
        rest = tokens[index + 1 :]
        if any(item in _PERMISSION_WORDS for item in rest):
            return rest
    return None


def _permission_action(
    tokens: list[str],
    mode: str,
    qualifiers: tuple[str, ...],
) -> PropositionAnalysis | None:
    kept = [token for token in tokens if token not in _PERMISSION_FILLERS]
    for phrase, rule_id in _PERMISSION_ACTIONS:
        if not _contains_tokens(kept, phrase):
            continue
        rule = _BY_ID[rule_id]
        subject = "i" if "i" in tokens else "you" if "you" in tokens else ""
        return _outcome(rule, subject, " ".join(phrase), "", False, mode, qualifiers)
    return None


def _contains_tokens(tokens: list[str], phrase: tuple[str, ...]) -> bool:
    width = len(phrase)
    if width == 0 or width > len(tokens):
        return False
    phrase_list = list(phrase)
    for index in range(0, len(tokens) - width + 1):
        if tokens[index : index + width] == phrase_list:
            return True
    return False


def _outcome(
    rule: _Rule,
    subject: str,
    predicate: str,
    object_text: str,
    negated: bool,
    mode: str,
    qualifiers: tuple[str, ...],
) -> PropositionAnalysis:
    halts = rule.verdict == "contradicts_tier1" and mode != "question"
    verdict = "tier1_speaks" if rule.verdict == "contradicts_tier1" and mode == "question" else rule.verdict
    return PropositionAnalysis(
        subject,
        predicate,
        object_text,
        negated,
        rule.rule_id,
        verdict,
        rule.reason,
        rule.verses,
        halts,
        qualifiers,
    )


def _empty(negated: bool, qualifiers: tuple[str, ...]) -> PropositionAnalysis:
    return PropositionAnalysis("", "", "", negated, None, None, "", (), False, qualifiers)


def _match_phrase(
    rule: _Rule,
    tokens: list[str],
) -> tuple[str, str, str, bool] | None:
    span = _find(tokens, rule.subjects, set())
    if span is None:
        return None
    return _phrase_tuple(tokens[span[0] : span[1]])


def _match_spo(rule: _Rule, tokens: list[str]) -> tuple[str, str, str, bool] | None:
    skip = _jesus_skip(tokens) if rule.jesus_exception else set()
    subject = _find(tokens, rule.subjects, skip)
    predicate = _find(tokens, rule.predicates, set())
    if subject is None or predicate is None:
        return None
    if rule.objects:
        obj = _find(tokens, rule.objects, set())
        if obj is None or not _ordered(tokens, subject, predicate, obj):
            return None
        return (_surface(tokens, subject), _surface(tokens, predicate), _surface(tokens, obj), False)
    if not _before(subject, predicate):
        return None
    return (_surface(tokens, subject), _surface(tokens, predicate), "", False)


def _phrase_tuple(phrase: list[str]) -> tuple[str, str, str, bool]:
    subject = "you" if "you" in phrase else "ye" if "ye" in phrase else "thou" if "thou" in phrase else ""
    if "billions" in phrase or "millions" in phrase:
        who = "earth" if "earth" in phrase else "world" if "world" in phrase else "universe"
        return who, "old", "years", False
    if "eve" in phrase or "tree" in phrase:
        denied = "die" in phrase or "kill" in phrase or "won't" in phrase or "not" in phrase
        return "eve", "die" if denied else "live", "tree", denied
    if "die" in phrase:
        who = subject or "ye"
        return who, "die", "", True
    if "gods" in phrase:
        qualifiers = _quantity_in(phrase)
        if qualifiers:
            who = "there" if "there" in phrase else subject
            return who, qualifiers[0], "gods", False
        predicate = "become" if "become" in phrase else "be"
        return subject, predicate, "gods", False
    if "god" in phrase and "more" in phrase and "than" in phrase and "one" in phrase:
        who = "there" if "there" in phrase else subject
        return who, "more than one", "god", False
    who = "lord" if "lord" in phrase and "god" not in phrase else "god" if "god" in phrase else subject
    if "real" in phrase:
        predicate = "real"
    elif any(token.startswith("exist") for token in phrase):
        predicate = "exists"
    else:
        predicate = "exists"
    return who, predicate, "", False


def _best_effort(tokens: list[str]) -> tuple[str, str, str]:
    subjects: list[tuple[str, ...]] = []
    predicates: list[tuple[str, ...]] = []
    objects: list[tuple[str, ...]] = []
    for rule in _RULES:
        if rule.phrase:
            continue
        subjects.extend(rule.subjects)
        predicates.extend(rule.predicates)
        objects.extend(rule.objects)
    subject = _find(tokens, tuple(subjects), set())
    predicate = _find(tokens, tuple(predicates), set())
    obj = _find(tokens, tuple(objects), set())
    return (_surface(tokens, subject), _surface(tokens, predicate), _surface(tokens, obj))


def _ordered(
    tokens: list[str],
    subject: tuple[int, int],
    predicate: tuple[int, int],
    obj: tuple[int, int],
) -> bool:
    # Subject, predicate, object: "Evolution created life".
    if _before(subject, predicate) and _before(predicate, obj):
        return True
    # Subject, object, predicate: "Evolution is how life began".
    if _before(subject, obj) and _before(obj, predicate):
        return True
    # Object, predicate, by/from, subject: "Life began by evolution".
    if not _before(obj, predicate):
        return False
    for index in range(predicate[1], min(len(tokens), predicate[1] + _GAP + 1)):
        if tokens[index] not in {"by", "from"}:
            continue
        if subject[0] >= index + 1 and subject[0] - (index + 1) <= _GAP:
            return True
    return False


def _before(earlier: tuple[int, int], later: tuple[int, int]) -> bool:
    return earlier[1] <= later[0] and later[0] - earlier[1] <= _GAP


def _find(
    tokens: list[str],
    phrases: tuple[tuple[str, ...], ...],
    skip: set[int],
) -> tuple[int, int] | None:
    found: tuple[int, int] | None = None
    for phrase in sorted(phrases, key=len, reverse=True):
        if found is not None and len(phrase) < found[1] - found[0]:
            break
        width = len(phrase)
        if width == 0:
            continue
        for index in range(0, len(tokens) - width + 1):
            if any(cursor in skip for cursor in range(index, index + width)):
                continue
            if tuple(tokens[index : index + width]) != phrase:
                continue
            if phrase == ("man",) and index >= 2 and tuple(tokens[index - 2 : index]) == ("son", "of"):
                continue
            span = (index, index + width)
            if found is None or width > found[1] - found[0]:
                found = span
            break
    return found


def _jesus_skip(tokens: list[str]) -> set[int]:
    skip: set[int] = set()
    for index, token in enumerate(tokens):
        if token not in {"christ", "jesus"}:
            continue
        window = tokens[max(0, index - 3) : index]
        if any(word in _EXCEPTION for word in window) or (window and window[-1] == "than"):
            skip.add(index)
    return skip


def _quantity_in(tokens: list[str]) -> list[str]:
    return list(quantity_qualifiers(" ".join(tokens)))


def _surface(tokens: list[str], span: tuple[int, int] | None) -> str:
    if span is None:
        return ""
    return " ".join(tokens[span[0] : span[1]])


def _guard_hit(hit: dict[str, Any]) -> dict[str, Any]:
    item = dict(hit)
    verse_id = item.get("verse_id")
    records = get_verse_attributions(verse_id) if isinstance(verse_id, str) and verse_id != "" else []
    refuted = [row for row in records if row.effective_veracity == "explicitly-refuted"]
    if not refuted:
        item["refuted_speaker_quote"] = False
        item["warning_badge"] = None
        return item
    names = []
    ref_ids: list[str] = []
    for row in refuted:
        if row.speaker and row.speaker not in names:
            names.append(row.speaker)
        if row.refutation_verse_id and row.refutation_verse_id not in ref_ids:
            ref_ids.append(row.refutation_verse_id)
    speaker = ", ".join(names) if names else "a quoted speaker"
    item["refuted_speaker_quote"] = True
    item["veracity"] = False
    item["refuted_speaker"] = True
    item["divine_endorsement"] = False
    item["cited_as_god"] = False
    item["doctrinal_citation"] = False
    item["speaker_veracity"] = "explicitly-refuted"
    item["veracity_warning"] = True
    item["refutation_verse_ids"] = ref_ids
    item["warning_badge"] = f"Refuted speaker quote ({speaker}). {_SPEAKER_RULE}"
    return item


def _mode(claim: str, query_mode: str | None) -> str:
    if query_mode is not None:
        if query_mode not in _MODES:
            raise ValueError("query_mode must be question, assertion, or lookup")
        return query_mode
    tokens = _tokens(claim)
    if "?" in claim or (tokens and tokens[0] in _FRAMES):
        return "question"
    return "assertion"


def _negated(tokens: list[str]) -> bool:
    return any(token in _NEGATION or token.endswith("n't") for token in tokens)


def _tokens(claim: str) -> list[str]:
    folded = claim.casefold().replace("’", "'").replace("‘", "'")
    return _TOKEN.findall(folded)


def _load_rules() -> tuple[_Rule, ...]:
    if not _PATH.is_file():
        raise ValueError("missing tier1_propositions.tsv")
    text = _PATH.read_text(encoding="utf-8")
    if "\r" in text or not text.endswith("\n"):
        raise ValueError("tier1_propositions.tsv must be LF-only")
    lines = text.split("\n")[:-1]
    if not lines or tuple(lines[0].split("\t")) != _COLUMNS:
        raise ValueError("tier1_propositions.tsv header does not match")
    rules: list[_Rule] = []
    seen: set[str] = set()
    for line_no, line in enumerate(lines[1:], start=2):
        parts = line.split("\t")
        if len(parts) != len(_COLUMNS):
            raise ValueError(f"tier1_propositions.tsv:{line_no} expected {len(_COLUMNS)} columns")
        row = dict(zip(_COLUMNS, parts, strict=True))
        rule_id = row["rule_id"].strip()
        if _ID.fullmatch(rule_id) is None:
            raise ValueError(f"bad rule_id {rule_id}")
        if rule_id in seen:
            raise ValueError(f"duplicate rule_id {rule_id}")
        seen.add(rule_id)
        polarity = row["polarity"].strip()
        verdict = row["verdict"].strip()
        if polarity not in _POLARITY:
            raise ValueError(f"{rule_id} polarity is not affirm, negated, or any")
        if verdict not in _VERDICTS:
            raise ValueError(f"{rule_id} verdict is not a known verdict")
        reason = row["reason"].strip()
        if reason == "":
            raise ValueError(f"{rule_id} reason is empty")
        predicate_text = row["predicate_group"].strip()
        phrase = predicate_text == "*"
        predicates = () if phrase else _phrases(predicate_text, rule_id, "predicate_group")
        objects_text = row["object_group"].strip()
        objects = () if objects_text in {"", "-"} else _phrases(objects_text, rule_id, "object_group")
        subjects = _phrases(row["subject_group"], rule_id, "subject_group")
        jesus_exception = verdict == "tier1_speaks" and any(phrase_tokens == ("jesus",) for phrase_tokens in subjects)
        rules.append(
            _Rule(
                rule_id=rule_id,
                subjects=subjects,
                predicates=predicates,
                objects=objects,
                polarity=polarity,
                verdict=verdict,
                verses=_verses(row["refuting_verses"], rule_id),
                reason=reason,
                phrase=phrase,
                jesus_exception=jesus_exception,
            )
        )
    if not rules:
        raise ValueError("tier1_propositions.tsv has no rows")
    return tuple(rules)


def _phrases(value: str, rule_id: str, column: str) -> tuple[tuple[str, ...], ...]:
    found: list[tuple[str, ...]] = []
    for part in value.split("|"):
        piece = part.strip().casefold()
        if piece == "":
            raise ValueError(f"{rule_id} {column} has an empty phrase")
        tokens = tuple(_TOKEN.findall(piece))
        if not tokens:
            raise ValueError(f"{rule_id} {column} has an empty phrase")
        found.append(tokens)
    return tuple(found)


def _verses(value: str, rule_id: str) -> tuple[str, ...]:
    found: list[str] = []
    for part in value.split(","):
        verse_id = part.strip()
        if verse_id == "":
            continue
        if _VERSE.fullmatch(verse_id) is None:
            raise ValueError(f"{rule_id} verse {verse_id} is not a verse id")
        if verse_id not in found:
            found.append(verse_id)
    if not found:
        raise ValueError(f"{rule_id} has no refuting verse")
    return tuple(found)


_RULES = _load_rules()
_BY_ID = {rule.rule_id: rule for rule in _RULES}
