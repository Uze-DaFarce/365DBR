"""Deterministic vault-query parser. No database and no third-party packages.

The original string is kept on ``ParsedQuery.raw``. Operators are Google-style
plus S.I. filters. A leading question word or a trailing question mark sets
``query_mode`` to ``question``. A prose verb sets ``assertion``. Anything else
is ``lookup``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

QueryMode = Literal["question", "assertion", "lookup"]
Testament = Literal["OT", "NT"]

_FIELDS = frozenset(
    {
        "assumption",
        "book",
        "lemma",
        "org",
        "ref",
        "site",
        "speaker",
        "strongs",
        "t",
        "tier",
        "type",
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
_VERBS = frozenset(
    {
        "am",
        "are",
        "be",
        "been",
        "began",
        "begin",
        "believe",
        "believed",
        "build",
        "built",
        "call",
        "called",
        "came",
        "cause",
        "caused",
        "come",
        "create",
        "created",
        "creates",
        "creating",
        "did",
        "die",
        "died",
        "do",
        "does",
        "done",
        "form",
        "formed",
        "gave",
        "give",
        "go",
        "had",
        "has",
        "have",
        "is",
        "kill",
        "killed",
        "knew",
        "know",
        "lie",
        "lied",
        "lies",
        "live",
        "lived",
        "love",
        "loved",
        "made",
        "make",
        "makes",
        "making",
        "mean",
        "means",
        "prove",
        "proves",
        "said",
        "save",
        "saved",
        "saw",
        "say",
        "says",
        "see",
        "show",
        "showed",
        "speak",
        "spoke",
        "take",
        "took",
        "was",
        "were",
        "went",
        "write",
        "wrote",
    }
)
_ORG = {"aig": "AiG", "arj": "ARJ", "crsq": "CRSQ", "icr": "ICR"}
_TYPE = {
    "archaeology": "archaeology",
    "historical_record": "historical_record",
    "history": "historical_record",
    "manuscript": "manuscript",
    "observational_science": "observational_science",
    "science": "observational_science",
    "web": "web_page",
    "web_page": "web_page",
    "youtube": "youtube_transcript",
    "youtube_transcript": "youtube_transcript",
}
_TESTAMENT = {"1": "OT", "2": "NT", "new": "NT", "nt": "NT", "old": "OT", "ot": "OT"}
_ASSUMPTION = re.compile(r"^[a-z][a-z0-9_]*$")
_STRONG = re.compile(r"^[HG]\d+[A-Z]?$")
_SITE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")
# code, English name, canonical order, testament. Order matches the vault books table.
_BOOKS: tuple[tuple[str, str, int, str], ...] = (
    ("GEN", "Genesis", 1, "OT"),
    ("EXO", "Exodus", 2, "OT"),
    ("LEV", "Leviticus", 3, "OT"),
    ("NUM", "Numbers", 4, "OT"),
    ("DEU", "Deuteronomy", 5, "OT"),
    ("JOS", "Joshua", 6, "OT"),
    ("JDG", "Judges", 7, "OT"),
    ("RUT", "Ruth", 8, "OT"),
    ("1SA", "1 Samuel", 9, "OT"),
    ("2SA", "2 Samuel", 10, "OT"),
    ("1KI", "1 Kings", 11, "OT"),
    ("2KI", "2 Kings", 12, "OT"),
    ("1CH", "1 Chronicles", 13, "OT"),
    ("2CH", "2 Chronicles", 14, "OT"),
    ("EZR", "Ezra", 15, "OT"),
    ("NEH", "Nehemiah", 16, "OT"),
    ("EST", "Esther", 17, "OT"),
    ("JOB", "Job", 18, "OT"),
    ("PSA", "Psalms", 19, "OT"),
    ("PRO", "Proverbs", 20, "OT"),
    ("ECC", "Ecclesiastes", 21, "OT"),
    ("SNG", "Song of Solomon", 22, "OT"),
    ("ISA", "Isaiah", 23, "OT"),
    ("JER", "Jeremiah", 24, "OT"),
    ("LAM", "Lamentations", 25, "OT"),
    ("EZK", "Ezekiel", 26, "OT"),
    ("DAN", "Daniel", 27, "OT"),
    ("HOS", "Hosea", 28, "OT"),
    ("JOL", "Joel", 29, "OT"),
    ("AMO", "Amos", 30, "OT"),
    ("OBA", "Obadiah", 31, "OT"),
    ("JON", "Jonah", 32, "OT"),
    ("MIC", "Micah", 33, "OT"),
    ("NAM", "Nahum", 34, "OT"),
    ("HAB", "Habakkuk", 35, "OT"),
    ("ZEP", "Zephaniah", 36, "OT"),
    ("HAG", "Haggai", 37, "OT"),
    ("ZEC", "Zechariah", 38, "OT"),
    ("MAL", "Malachi", 39, "OT"),
    ("MAT", "Matthew", 40, "NT"),
    ("MRK", "Mark", 41, "NT"),
    ("LUK", "Luke", 42, "NT"),
    ("JHN", "John", 43, "NT"),
    ("ACT", "Acts", 44, "NT"),
    ("ROM", "Romans", 45, "NT"),
    ("1CO", "1 Corinthians", 46, "NT"),
    ("2CO", "2 Corinthians", 47, "NT"),
    ("GAL", "Galatians", 48, "NT"),
    ("EPH", "Ephesians", 49, "NT"),
    ("PHP", "Philippians", 50, "NT"),
    ("COL", "Colossians", 51, "NT"),
    ("1TH", "1 Thessalonians", 52, "NT"),
    ("2TH", "2 Thessalonians", 53, "NT"),
    ("1TI", "1 Timothy", 54, "NT"),
    ("2TI", "2 Timothy", 55, "NT"),
    ("TIT", "Titus", 56, "NT"),
    ("PHM", "Philemon", 57, "NT"),
    ("HEB", "Hebrews", 58, "NT"),
    ("JAS", "James", 59, "NT"),
    ("1PE", "1 Peter", 60, "NT"),
    ("2PE", "2 Peter", 61, "NT"),
    ("1JN", "1 John", 62, "NT"),
    ("2JN", "2 John", 63, "NT"),
    ("3JN", "3 John", 64, "NT"),
    ("JUD", "Jude", 65, "NT"),
    ("REV", "Revelation", 66, "NT"),
)
_EXTRA_ALIASES = {
    "1ch": "1CH",
    "1chr": "1CH",
    "1co": "1CO",
    "1cor": "1CO",
    "1jn": "1JN",
    "1jo": "1JN",
    "1kgs": "1KI",
    "1ki": "1KI",
    "1pe": "1PE",
    "1pet": "1PE",
    "1sa": "1SA",
    "1sam": "1SA",
    "1th": "1TH",
    "1thess": "1TH",
    "1ti": "1TI",
    "1tim": "1TI",
    "2ch": "2CH",
    "2chr": "2CH",
    "2co": "2CO",
    "2cor": "2CO",
    "2jn": "2JN",
    "2jo": "2JN",
    "2kgs": "2KI",
    "2ki": "2KI",
    "2pe": "2PE",
    "2pet": "2PE",
    "2sa": "2SA",
    "2sam": "2SA",
    "2th": "2TH",
    "2thess": "2TH",
    "2ti": "2TI",
    "2tim": "2TI",
    "3jn": "3JN",
    "3jo": "3JN",
    "ac": "ACT",
    "act": "ACT",
    "am": "AMO",
    "amo": "AMO",
    "cant": "SNG",
    "canticles": "SNG",
    "col": "COL",
    "da": "DAN",
    "dan": "DAN",
    "de": "DEU",
    "deut": "DEU",
    "dt": "DEU",
    "ec": "ECC",
    "ecc": "ECC",
    "eccl": "ECC",
    "eph": "EPH",
    "es": "EST",
    "est": "EST",
    "esth": "EST",
    "ex": "EXO",
    "exo": "EXO",
    "exod": "EXO",
    "eze": "EZK",
    "ezek": "EZK",
    "ezk": "EZK",
    "ezr": "EZR",
    "ga": "GAL",
    "gal": "GAL",
    "ge": "GEN",
    "gen": "GEN",
    "gn": "GEN",
    "hab": "HAB",
    "hag": "HAG",
    "heb": "HEB",
    "ho": "HOS",
    "hos": "HOS",
    "isa": "ISA",
    "jas": "JAS",
    "jb": "JOB",
    "jdg": "JDG",
    "jer": "JER",
    "jhn": "JHN",
    "jn": "JHN",
    "jo": "JHN",
    "job": "JOB",
    "joe": "JOL",
    "joel": "JOL",
    "joh": "JHN",
    "jol": "JOL",
    "jon": "JON",
    "jos": "JOS",
    "josh": "JOS",
    "jud": "JUD",
    "jude": "JUD",
    "judg": "JDG",
    "lam": "LAM",
    "le": "LEV",
    "lev": "LEV",
    "lk": "LUK",
    "lu": "LUK",
    "luk": "LUK",
    "mal": "MAL",
    "mat": "MAT",
    "matt": "MAT",
    "mic": "MIC",
    "mk": "MRK",
    "mr": "MRK",
    "mrk": "MRK",
    "mt": "MAT",
    "na": "NAM",
    "nah": "NAM",
    "nam": "NAM",
    "ne": "NEH",
    "neh": "NEH",
    "nm": "NUM",
    "nu": "NUM",
    "num": "NUM",
    "ob": "OBA",
    "obad": "OBA",
    "php": "PHP",
    "phm": "PHM",
    "philem": "PHM",
    "phil": "PHP",
    "phlm": "PHM",
    "pm": "PHM",
    "pr": "PRO",
    "pro": "PRO",
    "prov": "PRO",
    "ps": "PSA",
    "psa": "PSA",
    "psalm": "PSA",
    "psalms": "PSA",
    "re": "REV",
    "rev": "REV",
    "ro": "ROM",
    "rom": "ROM",
    "ru": "RUT",
    "rut": "RUT",
    "ruth": "RUT",
    "sng": "SNG",
    "so": "SNG",
    "sol": "SNG",
    "song": "SNG",
    "song of songs": "SNG",
    "sos": "SNG",
    "tit": "TIT",
    "titus": "TIT",
    "zec": "ZEC",
    "zech": "ZEC",
    "zep": "ZEP",
    "zeph": "ZEP",
}
_ORDER = {code: order for code, _name, order, _testament in _BOOKS}
_BY_ORDER = tuple(code for code, _name, _order, _testament in _BOOKS)


def _aliases() -> dict[str, str]:
    found: dict[str, str] = {}
    for code, name, _order, _testament in _BOOKS:
        lowered = name.casefold()
        found[code.casefold()] = code
        found[lowered] = code
        found[lowered.replace(" ", "")] = code
        found[lowered.replace(" ", "-")] = code
    found.update(_EXTRA_ALIASES)
    return found


_ALIASES = _aliases()


@dataclass(frozen=True, slots=True)
class QueryWord:
    """One prose token. A phrase keeps its internal spaces."""

    text: str
    phrase: bool = False
    required: bool = False
    excluded: bool = False


@dataclass(frozen=True, slots=True)
class QueryAnd:
    """Every child must match. Filters are not children."""

    parts: tuple[QueryNode, ...]


@dataclass(frozen=True, slots=True)
class QueryOr:
    """Any child may match."""

    parts: tuple[QueryNode, ...]


QueryNode = QueryWord | QueryAnd | QueryOr


@dataclass(frozen=True, slots=True)
class VerseRef:
    """One ``ref:`` target. ``start_verse`` none means the whole chapter."""

    book: str
    chapter: int
    start_verse: int | None = None
    end_verse: int | None = None

    def label(self) -> str:
        if self.start_verse is None:
            return f"{self.book}.{self.chapter}"
        if self.end_verse is None or self.end_verse == self.start_verse:
            return f"{self.book}.{self.chapter}.{self.start_verse}"
        return f"{self.book}.{self.chapter}.{self.start_verse}-{self.end_verse}"


@dataclass(frozen=True, slots=True)
class ParsedQuery:
    """One parsed vault query. ``raw`` is the caller's string, unchanged."""

    raw: str
    query_mode: QueryMode
    question_frame: str | None
    phrases: tuple[str, ...]
    required: tuple[str, ...]
    excluded: tuple[str, ...]
    search_text: str
    expression: QueryNode | None
    plain: bool
    has_or: bool
    books: tuple[str, ...]
    testament: Testament | None
    tiers: tuple[int, ...]
    speakers: tuple[str, ...]
    excluded_speakers: tuple[str, ...]
    refs: tuple[VerseRef, ...]
    strongs: tuple[str, ...]
    lemmas: tuple[str, ...]
    sites: tuple[str, ...]
    orgs: tuple[str, ...]
    types: tuple[str, ...]
    assumptions: tuple[str, ...]
    excluded_assumptions: tuple[str, ...]

    def summary(self) -> dict[str, object]:
        """Compact audit object for the vault payload."""
        return {
            "query_mode": self.query_mode,
            "question_frame": self.question_frame,
            "filters": self.filter_map(),
            "phrases": list(self.phrases),
            "required": list(self.required),
            "excluded": list(self.excluded),
        }

    def filter_map(self) -> dict[str, object]:
        data: dict[str, object] = {}
        if self.books:
            data["books"] = list(self.books)
        if self.testament is not None:
            data["testament"] = self.testament
        if self.tiers:
            data["tiers"] = list(self.tiers)
        if self.speakers:
            data["speakers"] = list(self.speakers)
        if self.excluded_speakers:
            data["excluded_speakers"] = list(self.excluded_speakers)
        if self.refs:
            data["refs"] = [ref.label() for ref in self.refs]
        if self.strongs:
            data["strongs"] = list(self.strongs)
        if self.lemmas:
            data["lemmas"] = list(self.lemmas)
        if self.sites:
            data["sites"] = list(self.sites)
        if self.orgs:
            data["orgs"] = list(self.orgs)
        if self.types:
            data["types"] = list(self.types)
        if self.assumptions:
            data["assumptions"] = list(self.assumptions)
        if self.excluded_assumptions:
            data["excluded_assumptions"] = list(self.excluded_assumptions)
        return data

    def expression_text(self) -> str:
        if self.expression is None:
            return ""
        return _render(self.expression)

    def tier1_uses_sql(self) -> bool:
        """True when verse filters or term operators cannot ride the plain cascade."""
        return bool(
            self.has_or
            or self.required
            or self.excluded
            or self.books
            or self.testament is not None
            or self.refs
            or self.speakers
            or self.excluded_speakers
            or self.strongs
            or self.lemmas
        )

    def wants_tier(self, tier: int) -> bool:
        if tier not in (1, 2, 3, 4):
            raise ValueError("tier must be 1, 2, 3, or 4")
        return not self.tiers or tier in self.tiers


def parse_query(raw_query: str) -> ParsedQuery:
    """Parse one vault query. The same input always yields the same object."""
    if not isinstance(raw_query, str) or "\x00" in raw_query:
        raise ValueError("query must be text")
    raw = raw_query.strip()
    if raw == "":
        raise ValueError("query must be text")
    tokens, saw_mark = _lex(raw)
    parser = _Parser(tokens)
    expression = parser.parse_or()
    if parser.peek() is not None:
        raise ValueError("query has an unexpected token")
    words = _words(expression)
    prose = [word.text for word in words if not word.excluded]
    mode, frame = _mode(prose, saw_mark)
    phrases = tuple(word.text for word in words if word.phrase and not word.excluded)
    required = tuple(word.text for word in words if word.required and not word.excluded)
    excluded = tuple(word.text for word in words if word.excluded)
    search_text = " ".join(word.text for word in words if not word.excluded) if expression is not None and not _contains_or(expression) else ""
    if _contains_or(expression):
        search_text = ""
    plain = not (
        phrases
        or required
        or excluded
        or _contains_or(expression)
        or parser.has_group
        or parser.books
        or parser.testament is not None
        or parser.tiers
        or parser.speakers
        or parser.excluded_speakers
        or parser.refs
        or parser.strongs
        or parser.lemmas
        or parser.sites
        or parser.orgs
        or parser.types
        or parser.assumptions
        or parser.excluded_assumptions
    )
    if plain:
        search_text = raw
    return ParsedQuery(
        raw=raw_query.strip(),
        query_mode=mode,
        question_frame=frame,
        phrases=phrases,
        required=required,
        excluded=excluded,
        search_text=search_text,
        expression=expression,
        plain=plain,
        has_or=_contains_or(expression),
        books=_ordered_books(parser.books),
        testament=parser.testament,
        tiers=parser.tiers,
        speakers=parser.speakers,
        excluded_speakers=parser.excluded_speakers,
        refs=parser.refs,
        strongs=parser.strongs,
        lemmas=parser.lemmas,
        sites=parser.sites,
        orgs=parser.orgs,
        types=parser.types,
        assumptions=parser.assumptions,
        excluded_assumptions=parser.excluded_assumptions,
    )


@dataclass(frozen=True, slots=True)
class _Tok:
    kind: str
    text: str = ""
    sign: str = ""
    field: str = ""
    value: str = ""


class _Parser:
    def __init__(self, tokens: list[_Tok]) -> None:
        self.tokens = tokens
        self.index = 0
        self.has_group = False
        self.books: list[str] = []
        self.testament: Testament | None = None
        self.tiers: tuple[int, ...] = ()
        self.speakers: tuple[str, ...] = ()
        self.excluded_speakers: tuple[str, ...] = ()
        self.refs: tuple[VerseRef, ...] = ()
        self.strongs: tuple[str, ...] = ()
        self.lemmas: tuple[str, ...] = ()
        self.sites: tuple[str, ...] = ()
        self.orgs: tuple[str, ...] = ()
        self.types: tuple[str, ...] = ()
        self.assumptions: tuple[str, ...] = ()
        self.excluded_assumptions: tuple[str, ...] = ()

    def peek(self) -> _Tok | None:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def take(self) -> _Tok:
        token = self.peek()
        if token is None:
            raise ValueError("query ended early")
        self.index += 1
        return token

    def parse_or(self) -> QueryNode | None:
        left = self.parse_and()
        parts: list[QueryNode] = []
        if left is not None:
            parts.append(left)
        while True:
            peeked = self.peek()
            if peeked is None or peeked.kind != "or":
                break
            self.take()
            right = self.parse_and()
            if right is None:
                raise ValueError("OR is missing a term")
            parts.append(right)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return QueryOr(tuple(parts))

    def parse_and(self) -> QueryNode | None:
        parts: list[QueryNode] = []
        while True:
            token = self.peek()
            if token is None or token.kind in ("or", "rparen"):
                break
            node = self.parse_atom()
            if node is not None:
                parts.append(node)
        if not parts:
            return None
        if len(parts) == 1:
            return parts[0]
        return QueryAnd(tuple(parts))

    def parse_atom(self) -> QueryNode | None:
        token = self.take()
        if token.kind == "lparen":
            self.has_group = True
            node = self.parse_or()
            closing = self.peek()
            if closing is None or closing.kind != "rparen":
                raise ValueError("query has an unclosed parenthesis")
            self.take()
            return node
        if token.kind == "filter":
            self._filter(token)
            return None
        if token.kind in ("word", "phrase"):
            return QueryWord(
                text=token.text,
                phrase=token.kind == "phrase",
                required=token.sign == "+",
                excluded=token.sign == "-",
            )
        raise ValueError("query has an unexpected token")

    def _filter(self, token: _Tok) -> None:
        field = token.field
        value = token.value
        excluded = token.sign == "-"
        if excluded and field not in ("speaker", "assumption"):
            raise ValueError(f"{field}: cannot be excluded")
        if field == "book":
            self.books.extend(_book_value(value))
            return
        if field == "t":
            mapped = _TESTAMENT.get(value.casefold())
            if mapped == "OT":
                self.testament = "OT"
            elif mapped == "NT":
                self.testament = "NT"
            else:
                raise ValueError("t: must be 1 or 2")
            return
        if field == "tier":
            self.tiers = _union_ints(self.tiers, _tier_value(value))
            return
        if field == "speaker":
            name = " ".join(value.casefold().split())
            if name == "":
                raise ValueError("speaker: is empty")
            if excluded:
                self.excluded_speakers = _union_text(self.excluded_speakers, (name,))
            else:
                self.speakers = _union_text(self.speakers, (name,))
            return
        if field == "ref":
            self.refs = self.refs + _ref_value(value)
            return
        if field == "strongs":
            self.strongs = _union_text(self.strongs, _strong_value(value))
            return
        if field == "lemma":
            self.lemmas = _union_text(self.lemmas, _lemma_value(value))
            return
        if field == "site":
            self.sites = _union_text(self.sites, (_site_value(value),))
            return
        if field == "org":
            self.orgs = _union_text(self.orgs, (_org_value(value),))
            return
        if field == "type":
            self.types = _union_text(self.types, (_type_value(value),))
            return
        if field == "assumption":
            flag = _assumption_value(value)
            if excluded:
                self.excluded_assumptions = _union_text(self.excluded_assumptions, (flag,))
            else:
                self.assumptions = _union_text(self.assumptions, (flag,))
            return
        raise ValueError(f"unknown filter {field}")


def _lex(raw: str) -> tuple[list[_Tok], bool]:
    tokens: list[_Tok] = []
    saw_mark = False
    index = 0
    length = len(raw)
    while index < length:
        char = raw[index]
        if char.isspace():
            index += 1
            continue
        if char == "(":
            tokens.append(_Tok("lparen"))
            index += 1
            continue
        if char == ")":
            tokens.append(_Tok("rparen"))
            index += 1
            continue
        if char == "|":
            tokens.append(_Tok("or"))
            index += 1
            continue
        if char == "?":
            saw_mark = True
            index += 1
            continue
        sign = ""
        if char in "+-" and index + 1 < length and raw[index + 1] not in " \t\r\n()|":
            sign = char
            index += 1
            char = raw[index]
        if char in "\"“”":
            text, index = _quote(raw, index)
            tokens.append(_Tok("phrase", text=text, sign=sign))
            continue
        word, index = _word(raw, index)
        if word.endswith("?"):
            saw_mark = True
            word = word[:-1]
        if word == "":
            continue
        if word.casefold() == "or" and sign == "":
            tokens.append(_Tok("or"))
            continue
        field, value = _field_split(word)
        if field is not None and value is not None:
            tokens.append(_Tok("filter", sign=sign, field=field, value=value))
            continue
        tokens.append(_Tok("word", text=word, sign=sign))
    return tokens, saw_mark


def _quote(raw: str, index: int) -> tuple[str, int]:
    index += 1
    end = index
    while end < len(raw) and raw[end] not in "\"“”":
        end += 1
    if end >= len(raw):
        raise ValueError("query has an unclosed quote")
    text = " ".join(raw[index:end].split())
    if text == "":
        raise ValueError("query has an empty quote")
    return text, end + 1


def _word(raw: str, index: int) -> tuple[str, int]:
    start = index
    field = False
    while index < len(raw):
        char = raw[index]
        if char.isspace() or char in "()":
            break
        if char == "|" and not field:
            break
        if char == "?" and index > start:
            break
        if char == ":" and not field:
            key = raw[start:index].casefold()
            if key in _FIELDS:
                field = True
        index += 1
    if index == start:
        raise ValueError("query has an unexpected token")
    return raw[start:index], index


def _field_split(word: str) -> tuple[str, str] | tuple[None, None]:
    if ":" not in word:
        return None, None
    field, value = word.split(":", 1)
    key = field.casefold()
    if key not in _FIELDS or value == "":
        return None, None
    return key, value


def _mode(words: list[str], saw_mark: bool) -> tuple[QueryMode, str | None]:
    if words and words[0].casefold() in _FRAMES:
        return "question", words[0].casefold()
    if saw_mark:
        return "question", "?"
    if any(word.casefold() in _VERBS for word in words):
        return "assertion", None
    return "lookup", None


def _words(node: QueryNode | None) -> list[QueryWord]:
    if node is None:
        return []
    if isinstance(node, QueryWord):
        return [node]
    return [word for part in node.parts for word in _words(part)]


def _contains_or(node: QueryNode | None) -> bool:
    if isinstance(node, QueryOr):
        return True
    if isinstance(node, QueryAnd):
        return any(_contains_or(part) for part in node.parts)
    return False


def _render(node: QueryNode) -> str:
    if isinstance(node, QueryWord):
        body = f'"{node.text}"' if node.phrase else node.text
        if node.required:
            return f"+{body}"
        if node.excluded:
            return f"-{body}"
        return body
    if isinstance(node, QueryOr):
        return "(" + " | ".join(_render(part) for part in node.parts) + ")"
    return " ".join(_render(part) for part in node.parts)


def _book_value(value: str) -> list[str]:
    codes: list[str] = []
    for part in re.split(r"[|,]", value):
        piece = part.strip()
        if piece == "":
            continue
        codes.extend(_book_span(piece))
    if not codes:
        raise ValueError("book: is empty")
    return codes


def _book_span(piece: str) -> list[str]:
    key = piece.casefold().strip().rstrip(".")
    direct = _ALIASES.get(key)
    if direct is not None:
        return [direct]
    if "-" not in key:
        raise ValueError(f"book:{piece} is not a book")
    for split_at in range(1, len(key) - 1):
        if key[split_at] != "-":
            continue
        left = _ALIASES.get(key[:split_at].strip("."))
        right = _ALIASES.get(key[split_at + 1 :].strip("."))
        if left is None or right is None:
            continue
        start = _ORDER[left]
        end = _ORDER[right]
        low, high = (start, end) if start <= end else (end, start)
        return list(_BY_ORDER[low - 1 : high])
    raise ValueError(f"book:{piece} is not a book")


def _ordered_books(codes: list[str]) -> tuple[str, ...]:
    unique = list(dict.fromkeys(codes))
    return tuple(sorted(unique, key=lambda code: _ORDER[code]))


def _tier_value(value: str) -> tuple[int, ...]:
    found: list[int] = []
    for part in re.split(r"[|,]", value):
        piece = part.strip()
        if piece == "":
            continue
        if re.fullmatch(r"[1-4]", piece):
            found.append(int(piece))
            continue
        if re.fullmatch(r"[1-4]-[1-4]", piece):
            start = int(piece[0])
            end = int(piece[2])
            low, high = (start, end) if start <= end else (end, start)
            found.extend(range(low, high + 1))
            continue
        raise ValueError(f"tier:{value} is not a tier")
    if not found:
        raise ValueError("tier: is empty")
    return tuple(dict.fromkeys(found))


def _ref_value(value: str) -> tuple[VerseRef, ...]:
    refs: list[VerseRef] = []
    for part in re.split(r"[|,]", value):
        piece = part.strip()
        if piece == "":
            continue
        refs.append(_one_ref(piece))
    if not refs:
        raise ValueError("ref: is empty")
    return tuple(refs)


def _one_ref(piece: str) -> VerseRef:
    match = re.fullmatch(r"([A-Za-z0-9 ]+)\.(\d+)(?:\.(\d+)(?:-(\d+))?)?", piece.strip())
    if match is None:
        raise ValueError(f"ref:{piece} is not a verse reference")
    book_token, chapter_text, start_text, end_text = match.groups()
    book = _ALIASES.get(book_token.casefold().strip())
    if book is None:
        raise ValueError(f"ref:{piece} is not a verse reference")
    chapter = int(chapter_text)
    if chapter < 1:
        raise ValueError(f"ref:{piece} is not a verse reference")
    if start_text is None:
        return VerseRef(book, chapter, None, None)
    start = int(start_text)
    end = int(end_text) if end_text is not None else start
    if start < 1 or end < start:
        raise ValueError(f"ref:{piece} is not a verse reference")
    return VerseRef(book, chapter, start, end)


def _strong_value(value: str) -> tuple[str, ...]:
    found: list[str] = []
    for part in re.split(r"[|,]", value):
        token = part.strip().upper()
        if _STRONG.fullmatch(token) is None:
            raise ValueError(f"strongs:{part} is not a Strong's number")
        found.append(token)
    if not found:
        raise ValueError("strongs: is empty")
    return tuple(found)


def _lemma_value(value: str) -> tuple[str, ...]:
    found: list[str] = []
    for part in re.split(r"[|,]", value):
        token = part.strip()
        if token == "":
            continue
        if _STRONG.fullmatch(token.upper()) is not None:
            found.append(token.upper())
        else:
            found.append(token)
    if not found:
        raise ValueError("lemma: is empty")
    return tuple(found)


def _site_value(value: str) -> str:
    text = value.strip().casefold()
    if "://" in text:
        text = text.split("://", 1)[1]
    text = text.split("/", 1)[0]
    if text.startswith("www."):
        text = text[4:]
    if _SITE.fullmatch(text) is None:
        raise ValueError(f"site:{value} is not a domain")
    return text


def _org_value(value: str) -> str:
    org = _ORG.get(value.casefold().strip())
    if org is None:
        raise ValueError("org: must be AiG, ARJ, CRSQ, or ICR")
    return org


def _type_value(value: str) -> str:
    kind = _TYPE.get(value.casefold().strip())
    if kind is None:
        raise ValueError(f"type:{value} is not a vault type")
    return kind


def _assumption_value(value: str) -> str:
    flag = value.casefold().strip()
    if _ASSUMPTION.fullmatch(flag) is None:
        raise ValueError(f"assumption:{value} is not an assumption token")
    return flag


def _union_text(left: tuple[str, ...], right: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*left, *right)))


def _union_ints(left: tuple[int, ...], right: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(dict.fromkeys((*left, *right)))
