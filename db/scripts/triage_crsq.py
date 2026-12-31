#!/usr/bin/env python3
"""Classify the CRSQ metadata index for Tier 2 curation.

Reads db/temp/tier2_harvest/stage3b_crsq.tsv. Article bodies are never
fetched and never written. Each record is tier2_candidate or
tier3_4_commentary.

A candidate reports field geology, a radiometric or laboratory measurement,
fossils or soft tissue, a genetics measurement, or an astronomy measurement.
Philosophy, theology, reviews, replies, biblical essays, and speculative
models are commentary.

The candidate rows are written to db/temp/tier2_crsq_candidates.tsv. Counts
are printed for both classes, by the index category, and by the candidate
signal.

Usage, from the monorepo root:
  python3 db/scripts/triage_crsq.py
  python3 db/scripts/triage_crsq.py --index db/temp/tier2_harvest/stage3b_crsq.tsv --out db/temp/tier2_crsq_candidates.tsv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = ROOT / "db" / "temp" / "tier2_harvest" / "stage3b_crsq.tsv"
DEFAULT_OUT = ROOT / "db" / "temp" / "tier2_crsq_candidates.tsv"
INDEX_FIELDS = ("source", "category", "title", "author", "publish_date", "url", "meta_description")
OUT_FIELDS = ("triage_class", "signal", *INDEX_FIELDS)
TIER2 = "tier2_candidate"
TIER3 = "tier3_4_commentary"

# Commentary channels. A paper in one of these is not a field or laboratory report.
_EXCLUDED_PREFIXES = (
    "bd-",
    "bb",
    "bu",
    "qs",
    "q175",
    "qh359",
    "qh101-",
    "qh102",
    "qh103",
    "gn",
    "ql101",
    "qb980",
    "qb495-2",
    "qh426-1",
)
_COMMENTARY_FORM = re.compile(
    r"(?i)(?:"
    r"\breply\b|"
    r"\bresponse\b|"
    r"\bcomments?\b|"
    r"\bdiscussion\b|"
    r"\brebuttal\b|"
    r"\bbook review\b|"
    r"\breview of\b|"
    r"\bresponding to\b|"
    r"\breassessing\b|"
    r"\bcritical evaluation\b"
    r")"
)
_NOT_OBSERVATION = re.compile(
    r"(?i)(?:"
    r"philosophy of science|"
    r"numerical simul|"
    r"biblical timescale|"
    r"\bcosmogony\b|"
    r"\btheology\b|"
    r"theological|"
    r"\bbaramin|"
    r"origin of life|"
    r"creationist view|"
    r"\bapologetic"
    r")"
)
_SIGNALS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "radiometric",
        re.compile(
            r"(?i)(?:"
            r"radiocarbon|"
            r"carbon-14|"
            r"\bc-14\b|"
            r"\b14c\b|"
            r"half-life|"
            r"half life|"
            r"decay constant|"
            r"\bisochron\b|"
            r"\bk-ar\b|"
            r"\bar-ar\b|"
            r"radioisotope|"
            r"percent modern|"
            r"\bdpm\b"
            r")"
        ),
    ),
    (
        "fossil",
        re.compile(
            r"(?i)(?:"
            r"\bfossils?\b|"
            r"\bpollen\b|"
            r"\bamber\b|"
            r"\bcollagen\b|"
            r"soft tissue|"
            r"\bdinosaur|"
            r"\bmammoth|"
            r"\bpetrified\b|"
            r"\bbone\b"
            r")"
        ),
    ),
    (
        "genetics",
        re.compile(
            r"(?i)(?:"
            r"\bgenome\b|"
            r"\bdna\b|"
            r"\bchromosome|"
            r"\bmutation|"
            r"gene duplication|"
            r"\bretrovirus|"
            r"\bmitochondrial\b"
            r")"
        ),
    ),
    (
        "astronomy",
        re.compile(
            r"(?i)(?:"
            r"\bgalax|"
            r"\bstars?\b|"
            r"\bplanet|"
            r"supernova|"
            r"rotation[- ]curve|"
            r"\bsolar\b|"
            r"\bparallax\b|"
            r"light curve"
            r")"
        ),
    ),
    (
        "geology",
        re.compile(
            r"(?i)(?:"
            r"\bsandstone\b|"
            r"stratigraph|"
            r"\bfolds?\b|"
            r"\bgravel|"
            r"\bboulder|"
            r"\bcanyon\b|"
            r"\berosion\b|"
            r"planation|"
            r"\bbasalt\b|"
            r"\bthrust|"
            r"\bcoal\b|"
            r"\bcave\b|"
            r"\boutcrop\b|"
            r"\bsediment|"
            r"geomorph|"
            r"petrolog|"
            r"\bpaleosol|"
            r"magnetic field|"
            r"magnetic moment|"
            r"\blava\b|"
            r"\bcrater\b"
            r")"
        ),
    ),
)
_CATEGORY_SIGNAL: tuple[tuple[str, str], ...] = (
    ("qe508", "radiometric"),
    ("qc770", "radiometric"),
    ("qe760", "fossil"),
    ("qh426-2", "genetics"),
    ("qh426", "genetics"),
    ("qb460", "astronomy"),
    ("qb495", "astronomy"),
    ("qb-", "astronomy"),
    ("qc811", "geology"),
    ("qe915", "geology"),
    ("qe420", "geology"),
    ("qe640", "geology"),
    ("qe104", "geology"),
    ("qe521", "geology"),
    ("qe103", "geology"),
    ("gb400", "geology"),
    ("qe-geology", "geology"),
)


def main() -> int:
    _self_check()
    args = _args()
    try:
        index_path = _resolve_index(args.index)
        out_path = _resolve_out(args.out)
        rows = read_index(index_path)
        classified = tuple(classify_row(row) for row in rows)
        candidates = tuple(item for item in classified if item["triage_class"] == TIER2)
        write_candidates(out_path, candidates)
    except ValueError as exc:
        print(f"[triage] {exc}", file=sys.stderr)
        return 1
    _print_counts(classified, candidates, out_path)
    return 0


def read_index(path: Path) -> tuple[dict[str, str], ...]:
    """Return index rows. Rejects a bad header, CR bytes, and a repeated URL."""
    if not path.is_file():
        raise ValueError(f"missing {path}")
    raw = path.read_bytes()
    if b"\r" in raw:
        raise ValueError("index TSV must be LF-only")
    reader = csv.DictReader(raw.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != INDEX_FIELDS:
        raise ValueError("index TSV header does not match the metadata columns")
    rows: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_no, raw_row in enumerate(reader, start=2):
        row = {key: (raw_row.get(key) or "").strip() for key in INDEX_FIELDS}
        if row["title"] == "" or row["url"] == "":
            raise ValueError(f"line {line_no} is missing a title or url")
        if row["url"] in seen:
            raise ValueError(f"line {line_no} repeats url {row['url']}")
        seen.add(row["url"])
        rows.append(row)
    if not rows:
        raise ValueError("index TSV has no rows")
    return tuple(rows)


def classify_row(row: dict[str, str]) -> dict[str, str]:
    """Return the index row plus triage_class and signal."""
    triage_class, signal = classify(row["source"], row["category"], row["title"], row["meta_description"])
    out = {"triage_class": triage_class, "signal": signal}
    out.update(row)
    return out


def classify(source: str, category: str, title: str, description: str = "") -> tuple[str, str]:
    """Classify one CRSQ record from its category, title, and description."""
    del source
    text = f"{title} {description}".replace("\u2019", "'").replace("\u2018", "'")
    title_text = title.replace("\u2019", "'").replace("\u2018", "'")
    if category.startswith(_EXCLUDED_PREFIXES):
        return TIER3, "excluded_channel"
    if _COMMENTARY_FORM.search(title_text):
        return TIER3, "commentary_form"
    if _NOT_OBSERVATION.search(title_text):
        return TIER3, "speculative_or_social"
    matched = tuple(name for name, pattern in _SIGNALS if pattern.search(text))
    if matched:
        return TIER2, "|".join(matched)
    for prefix, signal in _CATEGORY_SIGNAL:
        if category.startswith(prefix):
            return TIER2, signal
    return TIER3, "no_observational_signal"


def write_candidates(path: Path, rows: tuple[dict[str, str], ...]) -> None:
    """Write candidate rows as LF-only TSV. Fields may not contain tabs or breaks."""
    lines = ["\t".join(OUT_FIELDS)]
    for row in rows:
        cells: list[str] = []
        for key in OUT_FIELDS:
            cell = row[key]
            if "\t" in cell or "\n" in cell or "\r" in cell:
                raise ValueError(f"{row['url']} has a broken {key}")
            cells.append(cell)
        lines.append("\t".join(cells))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _print_counts(classified: tuple[dict[str, str], ...], candidates: tuple[dict[str, str], ...], out_path: Path) -> None:
    by_class = Counter(row["triage_class"] for row in classified)
    print(f"[triage] rows {len(classified)}")
    print(f"[triage] {TIER2} {by_class[TIER2]}")
    print(f"[triage] {TIER3} {by_class[TIER3]}")
    commentary = tuple(row for row in classified if row["triage_class"] == TIER3)
    for label, pool in ((TIER2, candidates), (TIER3, commentary)):
        print(f"[triage] {label} by category:")
        counts = Counter(row["category"] for row in pool)
        for category, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            print(f"[triage]   {category} {count}")
    print(f"[triage] {TIER2} by signal:")
    signals = Counter(row["signal"].split("|", 1)[0] for row in candidates)
    for signal, count in sorted(signals.items(), key=lambda item: (-item[1], item[0])):
        print(f"[triage]   {signal} {count}")
    print(f"[triage] wrote {len(candidates)} row(s) to {out_path.relative_to(ROOT)}")


def _resolve_index(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def _resolve_out(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT / path
    temp = (ROOT / "db" / "temp").resolve()
    resolved = path.resolve()
    if resolved != temp and temp not in resolved.parents:
        raise ValueError(f"out must stay under {temp}")
    return resolved


def _args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Classify the CRSQ metadata index.")
    parser.add_argument("--index", default=str(DEFAULT_INDEX), help="Metadata TSV to read.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Candidate TSV under db/temp/.")
    return parser.parse_args()


def _self_check() -> None:
    expect = (
        (
            "Earth's Magnetic Field Is Decaying Steadily",
            "qc811-geomagnetism",
            "A curve fit from 1900 to 2010.",
            TIER2,
            "geology",
        ),
        (
            "Carbon-14 in Colorado CO2 Gas Wells",
            "qe508-1-radiometric-dating-carbon-dating",
            "Two Colorado fields were sampled for carbon-14.",
            TIER2,
            "radiometric",
        ),
        (
            "Scanning Electron Microscope Study of Mummified Collagen Fibers in Fossil Tyrannosaurus Rex Bone",
            "qe760-2-dinosaurs",
            "Intact collagen fibers remain in the bone.",
            TIER2,
            "fossil",
        ),
        (
            "The Natural History of Retroviruses",
            "qr355-virology",
            "They constitute about 8% of the human genome.",
            TIER2,
            "genetics",
        ),
        (
            "The Rotation-Curve of the Virgo Cluster of Galaxies",
            "qb495-4-extraterrestrial-life",
            "The masses of the two clusters are reported.",
            TIER2,
            "astronomy",
        ),
        (
            "Reply to a Radiocarbon Note",
            "qe508-1-radiometric-dating-carbon-dating",
            "Radiocarbon was measured.",
            TIER3,
            "commentary_form",
        ),
        (
            "The Philosophy of Science",
            "q175-philosophy-of-science",
            "A historical essay.",
            TIER3,
            "excluded_channel",
        ),
        (
            "Baraminology of the Family",
            "qh102-baraminology-biosystematics",
            "A classification essay.",
            TIER3,
            "excluded_channel",
        ),
        (
            "A Progress Note",
            "qk-botany",
            "No measurement is stated.",
            TIER3,
            "no_observational_signal",
        ),
    )
    for title, category, description, triage_class, signal in expect:
        got_class, got_signal = classify("crsq", category, title, description)
        if got_class != triage_class or got_signal != signal:
            raise RuntimeError(f"triage self-check failed for {title}: {got_class} {got_signal}")


if __name__ == "__main__":
    sys.exit(main())
