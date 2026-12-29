#!/usr/bin/env python3
"""Scan the vault for Level 1A explicit Old Testament quotations.

A row is kept only when a Greek Textus Receptus citation formula in
``original_tokens`` is paired with one unique King James wording that
also stands in a Westminster Leningrad Codex verse. TSK and other
external lists are not read. The review file is SHA-256 locked.

Usage, from the monorepo root:
  python3 db/scripts/build_explicit_quotes.py --dry-run
  python3 db/scripts/build_explicit_quotes.py
  python3 db/scripts/build_explicit_quotes.py --verify
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, LiteralString

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))

from query.connection import get_connection  # noqa: E402

TSV_PATH = ROOT / "db" / "review" / "explicit-ot-nt-quotes.tsv"
SHA_PATH = ROOT / "db" / "review" / "explicit-ot-nt-quotes.sha256"
MANIFEST_NAME = "db/review/explicit-ot-nt-quotes.tsv"
REF_TYPE = "explicit_quote"
RECORD_SOURCE = "vault-level-1a"
HEADER = (
    "source_start",
    "source_end",
    "target_start",
    "target_end",
    "ref_type",
    "citation_formula",
    "witness",
)
TRIVIAL = frozenset({"GEN.1.1", "MAT.1.1"})
MIN_N = 5
RARE_DF = 30
WEAK_RARE_DF = 25
INDEX_RARE_DF = 80
CONTINUATION_LIMIT = 3

STOP = frozenset(
    """
    a an the and of to in that for is it as be by he his him ye you thy thou
    shall unto with from not but which who whom this was were are or nor on at
    if then so when than their them they we our us my me your hath have had
    will do did doth into out up upon there here all one saith said saying
    spoken wrote written unto thee thine may might should would can could
    every any no none also even again therefore i am o art hast shalt wilt
    """.split()
)
SPELLING = {
    "sion": "zion",
    "sodoma": "sodom",
    "gomorrha": "gomorrah",
}
STRONG_CUES = (
    ("it", "is", "also", "written"),
    ("it", "is", "written"),
    ("it", "was", "written"),
    ("which", "was", "spoken"),
    ("spoken", "by"),
    ("the", "scripture", "saith"),
    ("scripture", "saith"),
)
WEAK_CUES = (("saying",), ("saith",), ("said",))
LEGEI = frozenset({"λεγω", "επω", "ερω", "ειπον", "φημι"})

DELETE_SQL: LiteralString = "DELETE FROM cross_references WHERE ref_type = %s"
INSERT_SQL: LiteralString = """
INSERT INTO cross_references (
    source_start, source_end, target_start, target_end,
    ref_type, note, source, citation_formula, sha256_lock
) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
KJV_SQL: LiteralString = """
SELECT vs.id, vs.book_code, vs.chapter, vs.verse, vs.verse_order, b.testament, vt.text
FROM verses AS vs
JOIN books AS b ON b.code = vs.book_code
JOIN verse_translations AS vt ON vt.verse_id = vs.id
JOIN translations AS t ON t.id = vt.translation_id AND t.code = %s
ORDER BY b.order_canonical, vs.chapter, vs.verse, vs.verse_order, vs.id
"""
HEBREW_SQL: LiteralString = """
SELECT DISTINCT verse_id
FROM original_tokens
WHERE language = %s
"""
GREEK_SQL: LiteralString = """
SELECT verse_id, word_order, surface_text, lemma, morph
FROM original_tokens
WHERE language = %s
ORDER BY verse_id, word_order
"""


@dataclass(frozen=True, slots=True)
class Verse:
    verse_id: str
    book: str
    chapter: int
    verse: int
    order: int
    testament: str
    words: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Level1ARow:
    source_start: str
    source_end: str
    target_start: str
    target_end: str
    citation_formula: str
    witness: str
    source_order: int
    target_order: int

    def key(self) -> tuple[str, str, str, str]:
        return (self.source_start, self.source_end, self.target_start, self.target_end)


def fold(text: str) -> str:
    text = text.replace("ς", "σ").replace("Σ", "σ")
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def letters(text: str) -> str:
    return "".join(ch for ch in fold(text) if ch.isalpha())


def norm_words(text: str) -> tuple[str, ...]:
    raw = re.findall(r"[a-z0-9']+", text.lower())
    words: list[str] = []
    for word in raw:
        mapped = SPELLING.get(word)
        words.append(word if mapped is None else mapped)
    return tuple(words)


def content_word(word: str) -> bool:
    return len(word) >= 3 and word not in STOP


def clean_surface(surface: str) -> str:
    stripped = surface.strip(" ,;:.··\"'“”‘’()[]")
    return stripped or surface.strip()


def lemma_pieces(lemma: str | None, surface: str | None) -> list[str]:
    raw = lemma or surface or ""
    parts = [letters(bit) for bit in re.split(r"[,+/;]", raw)]
    return [part for part in parts if part]


def marker_kinds(surface: str | None, lemma: str | None, morph: str | None) -> set[str]:
    """Citation-formula classes present on one Greek token."""
    surf = letters(surface or "")
    morph_code = morph or ""
    found: set[str] = set()
    for part in lemma_pieces(lemma, surface):
        if part == "γραφω" or "γεγραπ" in surf:
            if "RP" in morph_code or "γεγραπ" in surf:
                found.add("gegraptai")
            elif "AAI" in morph_code or "εγραψ" in surf:
                found.add("egrapsen")
        if part == "πληροω" and ("APS" in morph_code or "API" in morph_code or "πληρωθ" in surf):
            found.add("plerothe")
        if part in {"μωυσησ", "μωσησ"} or surf.startswith("μωσ") or surf.startswith("μωυσ"):
            found.add("moses")
        if part in {"δαυιδ", "δαβιδ"} or "δαυιδ" in surf or "δαβιδ" in surf:
            found.add("david")
        if part.startswith("ησαι") or surf.startswith("ησαι"):
            found.add("esaias")
        if part in LEGEI or surf.startswith("λεγ") or surf.startswith("ειπ") or surf.startswith("ειρη"):
            found.add("legei")
        if surf.startswith("ερρη") or surf.startswith("ερρε"):
            found.add("legei")
        if part == "γραφη":
            found.add("graphe")
        if part == "προφητησ":
            found.add("prophetes")
        if part == "ψαλμοσ":
            found.add("psalmos")
        if part == "φημι":
            found.add("legei")
    if "γεγραπ" in surf:
        found.add("gegraptai")
    if "πληρωθ" in surf:
        found.add("plerothe")
    return found


def formula_level(kinds: set[str]) -> str:
    """``strong`` citation, ``weak`` speech verb, or empty when it is not a formula."""
    if "gegraptai" in kinds or "esaias" in kinds or "graphe" in kinds:
        return "strong"
    if ("moses" in kinds or "david" in kinds) and ("legei" in kinds or "egrapsen" in kinds):
        return "strong"
    if "psalmos" in kinds and ("gegraptai" in kinds or "legei" in kinds):
        return "strong"
    if "plerothe" in kinds and (kinds & {"prophetes", "esaias", "graphe", "gegraptai", "legei"}):
        return "strong"
    if "prophetes" in kinds and "gegraptai" in kinds:
        return "strong"
    if "egrapsen" in kinds and (kinds & {"moses", "david", "prophetes", "graphe"}):
        return "strong"
    if "legei" in kinds:
        return "weak"
    return ""


def find_sequence(words: tuple[str, ...] | list[str], cue: tuple[str, ...], last: bool) -> int:
    if not cue or len(words) < len(cue):
        return -1
    found = -1
    limit = len(words) - len(cue) + 1
    for index in range(limit):
        if tuple(words[index : index + len(cue)]) == cue:
            found = index
            if not last:
                return found
    return found


def quotation_start(words: tuple[str, ...], kinds: set[str]) -> int:
    best = 0
    for cue in STRONG_CUES:
        index = find_sequence(words, cue, last=True)
        if index >= 0:
            best = max(best, index + len(cue))
    if "esaias" in kinds:
        for name in (("esaias",), ("isaiah",)):
            index = find_sequence(words, name, last=True)
            if index >= 0:
                best = max(best, index + 1)
    if "moses" in kinds or "david" in kinds:
        for name in (("moses",), ("david",)):
            index = find_sequence(words, name, last=True)
            if index >= 0:
                best = max(best, index + 1)
        # "saying" / "calleth" opens the quotation. Do not skip a later "said"
        # inside the quoted line ("the LORD said unto my Lord").
        for cue in (("saying",), ("calleth",), ("called",)):
            index = find_sequence(words, cue, last=True)
            if index >= best:
                best = index + len(cue)
    if best == 0:
        for cue in WEAK_CUES:
            index = find_sequence(words, cue, last=False)
            if index >= 0:
                return index + len(cue)
    return best


def _require_text(row: dict[str, Any], key: str) -> str:
    value = row[key]
    if not isinstance(value, str) or value == "":
        raise SystemExit(f"Expected text in {key}")
    return value


def _require_int(row: dict[str, Any], key: str) -> int:
    value = row[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise SystemExit(f"Expected integer in {key}")
    return value


def load_vault(conn: Any) -> tuple[list[Verse], set[str], dict[str, list[dict[str, Any]]]]:
    with conn.cursor() as cur:
        cur.execute(KJV_SQL, ("KJV",))
        kjv_rows = cur.fetchall()
        cur.execute(HEBREW_SQL, ("hebrew",))
        hebrew = { _require_text(row, "verse_id") for row in cur.fetchall() }
        cur.execute(GREEK_SQL, ("greek",))
        greek_rows = cur.fetchall()
    verses: list[Verse] = []
    for row in kjv_rows:
        if not isinstance(row, dict):
            raise SystemExit("KJV row was not a dict")
        verses.append(
            Verse(
                verse_id=_require_text(row, "id"),
                book=_require_text(row, "book_code"),
                chapter=_require_int(row, "chapter"),
                verse=_require_int(row, "verse"),
                order=_require_int(row, "verse_order"),
                testament=_require_text(row, "testament"),
                words=norm_words(_require_text(row, "text")),
            )
        )
    greek: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in greek_rows:
        if not isinstance(row, dict):
            raise SystemExit("Greek token row was not a dict")
        greek[_require_text(row, "verse_id")].append(row)
    return verses, hebrew, greek


def verse_kinds(tokens: list[dict[str, Any]]) -> set[str]:
    found: set[str] = set()
    for token in tokens:
        surface = token["surface_text"]
        lemma = token["lemma"]
        morph = token["morph"]
        found |= marker_kinds(
            surface if isinstance(surface, str) else None,
            lemma if isinstance(lemma, str) else None,
            morph if isinstance(morph, str) else None,
        )
    return found


def citation_formula(tokens: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for token in tokens:
        surface = token["surface_text"]
        lemma = token["lemma"]
        morph = token["morph"]
        kinds = marker_kinds(
            surface if isinstance(surface, str) else None,
            lemma if isinstance(lemma, str) else None,
            morph if isinstance(morph, str) else None,
        )
        if not kinds or not isinstance(surface, str):
            continue
        cleaned = clean_surface(surface)
        if cleaned and cleaned not in parts:
            parts.append(cleaned)
    if not parts:
        raise SystemExit("Formula verse produced no Greek surface")
    return " + ".join(parts)


def gram_ok(gram: tuple[str, ...], level: str, df: dict[str, int]) -> bool:
    contents = [word for word in gram if content_word(word)]
    rare = [word for word in contents if df.get(word, 10**9) <= WEAK_RARE_DF]
    if level == "strong":
        if len(gram) >= 6 and len(contents) >= 3:
            return True
        if len(gram) >= MIN_N and len(contents) >= 3 and len(rare) >= 2:
            return True
        if len(gram) >= 8 and len(contents) >= 2 and rare:
            return True
        return False
    if len(gram) >= 8 and len(contents) >= 3 and rare:
        return True
    return len(gram) >= 10 and len(contents) >= 2 and len(rare) > 0


class VaultIndex:
    def __init__(self, ot: list[Verse], hebrew: set[str]) -> None:
        self.by_id = {verse.verse_id: verse for verse in ot}
        self.hebrew = hebrew
        self.df: dict[str, int] = defaultdict(int)
        self.unique: dict[tuple[str, ...], tuple[str, str]] = {}
        self.ambiguous: set[tuple[str, ...]] = set()
        self.postings: dict[str, list[str]] = defaultdict(list)
        self.wide_postings: dict[str, list[str]] = defaultdict(list)
        self.next_id: dict[str, str] = {}
        self.prev_id: dict[str, str] = {}
        books: dict[str, list[Verse]] = defaultdict(list)
        for verse in ot:
            books[verse.book].append(verse)
            seen: set[str] = set()
            for word in verse.words:
                if content_word(word) and word not in seen:
                    seen.add(word)
                    self.df[word] += 1
        for rows in books.values():
            ordered = sorted(rows, key=lambda item: (item.order, item.verse_id))
            for index, verse in enumerate(ordered):
                if index + 1 < len(ordered):
                    self.next_id[verse.verse_id] = ordered[index + 1].verse_id
                if index > 0:
                    self.prev_id[verse.verse_id] = ordered[index - 1].verse_id
        for verse in ot:
            for word in set(verse.words):
                if not content_word(word):
                    continue
                if self.df[word] <= RARE_DF:
                    self.postings[word].append(verse.verse_id)
                if self.df[word] <= 200:
                    self.wide_postings[word].append(verse.verse_id)
        for rows in books.values():
            ordered = sorted(rows, key=lambda item: (item.order, item.verse_id))
            self._index_book(ordered)

    def _add(self, gram: tuple[str, ...], span: tuple[str, str]) -> None:
        if gram in self.ambiguous:
            return
        previous = self.unique.get(gram)
        if previous is None:
            self.unique[gram] = span
        elif previous != span:
            self.ambiguous.add(gram)
            self.unique.pop(gram, None)

    def _index_words(self, words: tuple[str, ...] | list[str], span: tuple[str, str], crossing: bool, boundary: int) -> None:
        length = len(words)
        for size in range(MIN_N, 13):
            if length < size:
                continue
            for start in range(length - size + 1):
                if crossing and not (start < boundary < start + size):
                    continue
                gram = tuple(words[start : start + size])
                contents = [word for word in gram if content_word(word)]
                if len(contents) < 2:
                    continue
                if len(contents) < 3 and not any(self.df.get(word, 10**9) <= INDEX_RARE_DF for word in contents):
                    continue
                self._add(gram, span)

    def _index_book(self, ordered: list[Verse]) -> None:
        for verse in ordered:
            if verse.verse_id not in self.hebrew:
                continue
            self._index_words(verse.words, (verse.verse_id, verse.verse_id), False, 0)
        for index, verse in enumerate(ordered[:-1]):
            nxt = ordered[index + 1]
            if verse.verse_id not in self.hebrew or nxt.verse_id not in self.hebrew:
                continue
            boundary = len(verse.words)
            self._index_words(verse.words + nxt.words, (verse.verse_id, nxt.verse_id), True, boundary)

    def lookup(self, gram: tuple[str, ...]) -> tuple[str, str] | None:
        if gram in self.ambiguous:
            return None
        return self.unique.get(gram)


def _span_content(index: VaultIndex, span: tuple[str, str]) -> set[str]:
    bag: set[str] = set()
    for verse_id in span:
        verse = index.by_id.get(verse_id)
        if verse is None:
            continue
        bag.update(word for word in verse.words if content_word(word))
    return bag


def rare_target(index: VaultIndex, tail: list[str]) -> tuple[tuple[str, str], str] | None:
    rare = sorted({word for word in tail if content_word(word) and index.df.get(word, 10**9) <= RARE_DF})
    content_count = sum(1 for word in tail if content_word(word))
    if len(rare) < 3 or content_count > 12:
        return None
    rarest = min(rare, key=lambda word: (index.df[word], word))
    scores: dict[tuple[str, str], int] = {}
    rare_set = set(rare)
    for verse_id in index.postings.get(rarest, []):
        spans = [(verse_id, verse_id)]
        previous = index.prev_id.get(verse_id)
        following = index.next_id.get(verse_id)
        if previous and previous in index.hebrew:
            spans.append((previous, verse_id))
        if following and following in index.hebrew:
            spans.append((verse_id, following))
        for span in spans:
            if span[0] not in index.hebrew or span[1] not in index.hebrew:
                continue
            score = len(rare_set & _span_content(index, span))
            if score:
                scores[span] = max(scores.get(span, 0), score)
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best_span, best_score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    if best_score < 3 or best_score < second + 2:
        return None
    if best_score / len(rare_set) < 0.75:
        return None
    if best_span[0] in TRIVIAL or best_span[1] in TRIVIAL:
        return None
    return best_span, "rare:" + ",".join(rare)


def _ordered_hits(wanted: list[str], target_words: tuple[str, ...]) -> int:
    position = 0
    score = 0
    for word in wanted:
        while position < len(target_words) and target_words[position] != word:
            position += 1
        if position >= len(target_words):
            return score
        score += 1
        position += 1
    return score


def _span_ordered(index: VaultIndex, wanted: list[str], span: tuple[str, str]) -> int:
    words: list[str] = []
    words.extend(index.by_id[span[0]].words)
    if span[1] != span[0]:
        words.extend(index.by_id[span[1]].words)
    return _ordered_hits(wanted, tuple(words))


def better_target_exists(index: VaultIndex, tail: list[str], span: tuple[str, str]) -> bool:
    """True when another WLC span preserves the quotation in order more fully.

    A unique run of words can still land on the wrong verse when one function
    word differs. Mark 12:26's "the God of Abraham, and the God of" is unique
    in Genesis 31:53. Exodus 3:6 keeps Abraham, then Isaac, then Jacob.
    """
    wanted = [word for word in tail if content_word(word)]
    if len(wanted) < 3:
        return False
    rarest = min(set(wanted), key=lambda word: (index.df.get(word, 10**9), word))
    if index.df.get(rarest, 10**9) > 200:
        return False
    target_score = _span_ordered(index, wanted, span)
    best_other = 0
    for verse_id in index.wide_postings.get(rarest, []):
        candidates = [(verse_id, verse_id)]
        following = index.next_id.get(verse_id)
        if following and following in index.hebrew:
            candidates.append((verse_id, following))
        for other in candidates:
            if other == span:
                continue
            other_verse = index.by_id[other[0]]
            target_verse = index.by_id[span[0]]
            if (
                other_verse.book == target_verse.book
                and other_verse.chapter == target_verse.chapter
                and abs(other_verse.verse - target_verse.verse) <= 2
            ):
                continue
            score = _span_ordered(index, wanted, other)
            if score > best_other:
                best_other = score
    return best_other >= target_score + 2


def same_passage(index: VaultIndex, span: tuple[str, str], anchors: list[tuple[str, str]]) -> bool:
    """Continuation verses may extend the anchor's target, not jump to a new book."""
    target = index.by_id[span[0]]
    for start_id, end_id in anchors:
        for anchor_id in (start_id, end_id):
            anchor = index.by_id[anchor_id]
            if anchor.book != target.book or anchor.chapter != target.chapter:
                continue
            if abs(anchor.verse - target.verse) <= 4:
                return True
    return False


def _endpoints(ids: list[str], verses_by_id: dict[str, Verse]) -> tuple[str, str, int]:
    ordered = sorted(ids, key=lambda verse_id: (verses_by_id[verse_id].order, verse_id))
    start = ordered[0]
    end = ordered[-1]
    return start, end, verses_by_id[start].order


def collect_window(
    index: VaultIndex,
    by_id: dict[str, Verse],
    words: list[str],
    ids: list[str],
    level: str,
    formula: str,
) -> list[Level1ARow]:
    best: dict[tuple[str, str, str, str], tuple[int, str, int, int]] = {}
    upper = min(12, len(words))
    for size in range(upper, MIN_N - 1, -1):
        if size > len(words):
            continue
        for start in range(len(words) - size + 1):
            gram = tuple(words[start : start + size])
            if not gram_ok(gram, level, index.df):
                continue
            span = index.lookup(gram)
            if span is None:
                continue
            if span[0] not in index.hebrew or span[1] not in index.hebrew:
                continue
            if span[0] in TRIVIAL or span[1] in TRIVIAL:
                continue
            if better_target_exists(index, words, span):
                continue
            source_ids = ids[start : start + size]
            source_start, source_end, source_order = _endpoints(source_ids, by_id)
            if source_start in TRIVIAL or source_end in TRIVIAL:
                continue
            witness = "ngram:" + " ".join(gram)
            key = (source_start, source_end, span[0], span[1])
            current = best.get(key)
            target_order = index.by_id[span[0]].order
            if current is None or size > current[0]:
                best[key] = (size, witness, source_order, target_order)
    found: list[Level1ARow] = []
    for key, (_size, witness, source_order, target_order) in best.items():
        found.append(
            Level1ARow(
                source_start=key[0],
                source_end=key[1],
                target_start=key[2],
                target_end=key[3],
                citation_formula=formula,
                witness=witness[:240],
                source_order=source_order,
                target_order=target_order,
            )
        )
    return found


def scan_level1a(conn: Any) -> list[Level1ARow]:
    """Return deterministic Level 1A rows from the open connection. Reads only."""
    verses, hebrew, greek = load_vault(conn)
    by_id = {verse.verse_id: verse for verse in verses}
    nt_books: dict[str, list[Verse]] = defaultdict(list)
    ot: list[Verse] = []
    for verse in verses:
        if verse.testament == "OT":
            ot.append(verse)
        elif verse.testament == "NT":
            nt_books[verse.book].append(verse)
    index = VaultIndex(ot, hebrew)
    pending: list[Level1ARow] = []
    for rows in nt_books.values():
        ordered = sorted(rows, key=lambda item: (item.order, item.verse_id))
        levels = [formula_level(verse_kinds(greek.get(verse.verse_id, []))) for verse in ordered]
        for anchor_index, anchor in enumerate(ordered):
            level = levels[anchor_index]
            if not level:
                continue
            tokens = greek.get(anchor.verse_id, [])
            if not tokens:
                continue
            formula = citation_formula(tokens)
            kinds = verse_kinds(tokens)
            cut = quotation_start(anchor.words, kinds)
            anchor_words = list(anchor.words[cut:])
            anchor_ids = [anchor.verse_id] * len(anchor_words)
            if anchor_index + 1 < len(ordered) and len(anchor_words) < 8 and not levels[anchor_index + 1]:
                nxt = ordered[anchor_index + 1]
                anchor_words = anchor_words + list(nxt.words)
                anchor_ids = anchor_ids + [nxt.verse_id] * len(nxt.words)
            primary: list[Level1ARow] = []
            if len(anchor_words) >= MIN_N:
                primary = collect_window(index, by_id, anchor_words, anchor_ids, level, formula)
            pending.extend(primary)
            anchor_spans = [(row.target_start, row.target_end) for row in primary]
            if level == "strong" and anchor_spans:
                follow = anchor_index + 1
                added = 0
                while follow < len(ordered) and added < CONTINUATION_LIMIT and not levels[follow]:
                    nxt = ordered[follow]
                    if len(nxt.words) >= MIN_N:
                        extra = collect_window(
                            index,
                            by_id,
                            list(nxt.words),
                            [nxt.verse_id] * len(nxt.words),
                            level,
                            formula,
                        )
                        pending.extend(
                            row
                            for row in extra
                            if same_passage(index, (row.target_start, row.target_end), anchor_spans)
                        )
                    follow += 1
                    added += 1
            if level == "strong" and not primary:
                rare = rare_target(index, anchor_words)
                if rare is None:
                    continue
                span, witness = rare
                if better_target_exists(index, anchor_words, span):
                    continue
                pending.append(
                    Level1ARow(
                        source_start=anchor.verse_id,
                        source_end=anchor.verse_id,
                        target_start=span[0],
                        target_end=span[1],
                        citation_formula=formula,
                        witness=witness[:240],
                        source_order=anchor.order,
                        target_order=index.by_id[span[0]].order,
                    )
                )
    merged: dict[tuple[str, str, str, str], Level1ARow] = {}
    for row in pending:
        current = merged.get(row.key())
        if current is None or (row.source_order, row.citation_formula) < (current.source_order, current.citation_formula):
            if current is not None and current.citation_formula not in row.citation_formula:
                formula = row.citation_formula
                if current.citation_formula not in formula:
                    formula = f"{row.citation_formula} | {current.citation_formula}"
                row = Level1ARow(
                    source_start=row.source_start,
                    source_end=row.source_end,
                    target_start=row.target_start,
                    target_end=row.target_end,
                    citation_formula=formula,
                    witness=row.witness if len(row.witness) >= len(current.witness) else current.witness,
                    source_order=min(row.source_order, current.source_order),
                    target_order=row.target_order,
                )
            merged[row.key()] = row
        elif len(row.witness) > len(current.witness):
            merged[row.key()] = Level1ARow(
                source_start=current.source_start,
                source_end=current.source_end,
                target_start=current.target_start,
                target_end=current.target_end,
                citation_formula=current.citation_formula,
                witness=row.witness,
                source_order=current.source_order,
                target_order=current.target_order,
            )
    rows = list(merged.values())
    rows.sort(key=lambda item: (item.source_order, item.target_order, item.key(), item.witness))
    return rows


def render_tsv(rows: list[Level1ARow]) -> bytes:
    lines = ["\t".join(HEADER)]
    for row in rows:
        fields = [
            row.source_start,
            row.source_end,
            row.target_start,
            row.target_end,
            REF_TYPE,
            row.citation_formula,
            row.witness,
        ]
        if any(char in field for field in fields for char in "\t\r\n"):
            raise SystemExit("TSV field contains a tab or line break")
        if any(field.strip() == "" or field != field.strip() for field in fields):
            raise SystemExit("TSV field is empty or padded")
        lines.append("\t".join(fields))
    return ("\n".join(lines) + "\n").encode("utf-8")


def manifest_bytes(digest: str) -> bytes:
    return f"{digest}  {MANIFEST_NAME}\n".encode()


def file_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def write_lock(raw: bytes) -> str:
    digest = file_digest(raw)
    TSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    TSV_PATH.write_bytes(raw)
    SHA_PATH.write_bytes(manifest_bytes(digest))
    return digest


def read_locked_tsv() -> tuple[str, list[Level1ARow]]:
    """Return the manifest digest and rows. Raises SystemExit when the lock is bad."""
    if not TSV_PATH.is_file() or not SHA_PATH.is_file():
        raise SystemExit("Level 1A review file is missing")
    raw = TSV_PATH.read_bytes()
    manifest = SHA_PATH.read_bytes()
    if b"\r" in raw or b"\r" in manifest:
        raise SystemExit("CR line ending in the Level 1A review file")
    if not raw.endswith(b"\n") or not manifest.endswith(b"\n"):
        raise SystemExit("Level 1A review file is missing a trailing LF")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("UTF-8 BOM is not allowed in the Level 1A review file")
    digest = file_digest(raw)
    expected = manifest_bytes(digest)
    if manifest != expected:
        raise SystemExit("SHA-256 manifest does not match explicit-ot-nt-quotes.tsv")
    text = raw.decode("utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != "\t".join(HEADER):
        raise SystemExit("Level 1A header mismatch")
    rows: list[Level1ARow] = []
    for line_number, line in enumerate(lines[1:], start=2):
        fields = line.split("\t")
        if len(fields) != len(HEADER):
            raise SystemExit(f"Bad column count at line {line_number}")
        if any(field.strip() == "" or field != field.strip() for field in fields):
            raise SystemExit(f"Empty or padded field at line {line_number}")
        if fields[4] != REF_TYPE:
            raise SystemExit(f"ref_type is not {REF_TYPE} at line {line_number}")
        rows.append(
            Level1ARow(
                source_start=fields[0],
                source_end=fields[1],
                target_start=fields[2],
                target_end=fields[3],
                citation_formula=fields[5],
                witness=fields[6],
                source_order=line_number,
                target_order=line_number,
            )
        )
    if not rows:
        raise SystemExit("Level 1A review file has no rows")
    return digest, rows


def rows_match(scanned: list[Level1ARow], locked: list[Level1ARow]) -> bool:
    left = [(row.source_start, row.source_end, row.target_start, row.target_end, row.citation_formula, row.witness) for row in scanned]
    right = [(row.source_start, row.source_end, row.target_start, row.target_end, row.citation_formula, row.witness) for row in locked]
    return left == right


def load_rows(conn: Any, rows: list[Level1ARow], digest: str) -> None:
    payload = [
        (
            row.source_start,
            row.source_end,
            row.target_start,
            row.target_end,
            REF_TYPE,
            row.witness,
            RECORD_SOURCE,
            row.citation_formula,
            digest,
        )
        for row in rows
    ]
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(DELETE_SQL, (REF_TYPE,))
            cur.executemany(INSERT_SQL, payload)
            cur.execute(
                "SELECT count(*)::int AS n FROM cross_references WHERE ref_type = %s",
                (REF_TYPE,),
            )
            found = cur.fetchone()
            if not isinstance(found, dict) or found["n"] != len(rows):
                raise SystemExit("Level 1A load count does not match the review file")


def _chapter_hits(rows: list[Level1ARow], book: str, chapter: int) -> list[Level1ARow]:
    prefix = f"{book}.{chapter}."

    def touches(verse_id: str) -> bool:
        return verse_id.startswith(prefix)

    return [
        row
        for row in rows
        if touches(row.source_start)
        or touches(row.source_end)
        or touches(row.target_start)
        or touches(row.target_end)
    ]


def print_report(rows: list[Level1ARow]) -> None:
    print(f"Level 1A rows: {len(rows)}")
    for label in ("ROM.9", "HEB.1", "GAL.3", "ACT.13", "ISA.53"):
        book, chapter_text = label.split(".")
        chosen = _chapter_hits(rows, book, int(chapter_text))
        print(f"  {label}: {len(chosen)}")
    for row in rows:
        print(
            f"{row.source_start}-{row.source_end} -> {row.target_start}-{row.target_end} "
            f"| {row.citation_formula} | {row.witness}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the locked Level 1A explicit-quote review file.")
    parser.add_argument("--dry-run", action="store_true", help="Scan and print. Do not write the review file or the vault.")
    parser.add_argument("--verify", action="store_true", help="Re-scan and require an exact match to the locked review file.")
    args = parser.parse_args(argv)
    if args.dry_run and args.verify:
        print("Pass only one of --dry-run and --verify", file=sys.stderr)
        return 2
    conn = get_connection()
    try:
        scanned = scan_level1a(conn)
        if not scanned:
            print("Level 1A scan returned no rows", file=sys.stderr)
            return 1
        print_report(scanned)
        raw = render_tsv(scanned)
        digest = file_digest(raw)
        if args.dry_run:
            print(f"dry-run sha256 {digest}")
            return 0
        if args.verify:
            locked_digest, locked_rows = read_locked_tsv()
            if locked_digest != digest or not rows_match(scanned, locked_rows):
                print("Level 1A scan does not match the locked review file", file=sys.stderr)
                return 1
            print(f"verify ok {digest}")
            return 0
        # scan_level1a already ran SELECTs. Those open a transaction, and a
        # later conn.transaction() would only be a savepoint. Roll the read
        # back so the load commits on its own.
        conn.rollback()
        write_lock(raw)
        load_rows(conn, scanned, digest)
        print(f"wrote {MANIFEST_NAME} {digest}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
