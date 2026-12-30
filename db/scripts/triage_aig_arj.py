#!/usr/bin/env python3
"""Classify the ARJ and AiG metadata index for Tier 2 curation.

Reads db/temp/aig_arj_index.tsv. Article bodies are never fetched and never
written. Each paper is tier2_candidate or tier3_4_commentary.

A candidate reports observational geology, radiometric laboratory
measurements, genetics measurements, fossils, or an archaeological or
chronological anchor. Philosophy, theology, reviews, replies, social issues,
and speculative models are commentary.

The candidate rows are written to db/temp/tier2_candidates.tsv. Counts are
printed for both classes, by the index category, and by the candidate signal.

Usage, from the monorepo root:
  python3 db/scripts/triage_aig_arj.py
  python3 db/scripts/triage_aig_arj.py --index db/temp/aig_arj_index.tsv --out db/temp/tier2_candidates.tsv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = ROOT / "db" / "temp" / "aig_arj_index.tsv"
DEFAULT_OUT = ROOT / "db" / "temp" / "tier2_candidates.tsv"
INDEX_FIELDS = ("source", "category", "title", "author", "publish_date", "url", "meta_description")
OUT_FIELDS = ("triage_class", "signal", *INDEX_FIELDS)
TIER2 = "tier2_candidate"
TIER3 = "tier3_4_commentary"

# Commentary channels. A paper in one of these is not a laboratory or field report.
_COMMENTARY_CATEGORIES = frozenset(
    {
        "magazine",
        "biblical-authority-devotional",
        "books",
        "feedback",
        "news-to-know",
        "in-depth",
        "research-journal",
        "social-issues",
        "racism",
        "human-nature",
        "charles-darwin",
        "baraminology",
    }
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
    r"numerical model|"
    r"calibration model|"
    r"biblical timescale|"
    r"\bcosmogony\b|"
    r"hypercane|hypercyclone|"
    r"heat problems|"
    r"prove an old earth|"
    r"origin of life|"
    r"creationist view|"
    r"\babortion\b|"
    r"\bracism\b|"
    r"\beugenic|"
    r"theistic evolution|"
    r"\btheology\b|"
    r"theological|"
    r"\bbaramin"
    r")"
)
_SIGNALS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "geology",
        re.compile(
            r"(?i)(?:"
            r"\bfolds?\b|"
            r"\bsandstone\b|"
            r"\bpetrology\b|"
            r"\bradiohalos?\b|"
            r"lithostratigraph|"
            r"rounding of quartz|"
            r"geomorphology of"
            r")"
        ),
    ),
    (
        "radiometric",
        re.compile(
            r"(?i)(?:"
            r"\bu-pb\b|"
            r"common pb|"
            r"radiocarbon ages|"
            r"radioisotope dating|"
            r"radioisotope decay|"
            r"decay constants|"
            r"half-lives|"
            r"half-life|"
            r"radiometric isotope|"
            r"mass fractionation|"
            r"\bu and pb mobility\b"
            r")"
        ),
    ),
    (
        "genetics",
        re.compile(
            r"(?i)(?:"
            r"\bblastn\b|"
            r"\bnucmer\b|"
            r"\blastz\b|"
            r"y[- ]chromosome|"
            r"human mitochondrial dna|"
            r"mitochondrial genome mutation|"
            r"chimpanzee and human chromosomes|"
            r"chimpanzee dna|"
            r"chimpanzee genomic|"
            r"chimpanzee genome|"
            r"chimpanzee contig|"
            r"chimpanzee trace|"
            r"dna similarity|"
            r"alignment identities"
            r")"
        ),
    ),
    (
        "fossil",
        re.compile(
            r"(?i)(?:"
            r"soft tissue|"
            r"\bcollagen\b|"
            r"fossil ammonite|"
            r"allosaurus fragilis|"
            r"palaeocastor"
            r")"
        ),
    ),
    (
        "archaeology",
        re.compile(
            r"(?i)(?:"
            r"walls of jericho|"
            r"tel lachish|"
            r"rameses iii|"
            r"hezekiah and bible chronology|"
            r"masoretic text of genesis|"
            r"achaemenid|"
            r"anchor points of ancient history|"
            r"abraham and the chronology of ancient mesopotamia|"
            r"historical witnesses|"
            r"stone tools from the early tertiary|"
            r"engravings at ta prohm"
            r")"
        ),
    ),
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
    triage_class, signal = classify(row["source"], row["category"], row["title"])
    out = {"triage_class": triage_class, "signal": signal}
    out.update(row)
    return out


def classify(source: str, category: str, title: str) -> tuple[str, str]:
    """Classify one paper from its source, category, and title."""
    del source  # The category and title carry the class. Source stays in the row.
    text = title.replace("\u2019", "'").replace("\u2018", "'")
    if category in _COMMENTARY_CATEGORIES:
        return TIER3, "excluded_channel"
    if _COMMENTARY_FORM.search(text):
        return TIER3, "commentary_form"
    if _NOT_OBSERVATION.search(text):
        return TIER3, "speculative_or_social"
    matched = tuple(name for name, pattern in _SIGNALS if pattern.search(text))
    if matched:
        return TIER2, "|".join(matched)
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
    for label, pool in ((TIER2, candidates), (TIER3, tuple(row for row in classified if row["triage_class"] == TIER3))):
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
    parser = argparse.ArgumentParser(description="Classify the ARJ and AiG metadata index.")
    parser.add_argument("--index", default=str(DEFAULT_INDEX), help="Metadata TSV to read.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Candidate TSV under db/temp/.")
    return parser.parse_args()


def _self_check() -> None:
    expect = (
        ("The Carbon Canyon Fold, Eastern Grand Canyon, Arizona", "geology", "arj", TIER2, "geology"),
        ("The Petrology of the Coconino Sandstone (Permian), Arizona, USA", "general", "arj", TIER2, "geology"),
        ("Problems with the U-Pb Radioisotope Dating Methods—1. Common Pb", "general", "arj", TIER2, "radiometric"),
        (
            "Radiocarbon Ages for Fossil Ammonites and Wood in Cretaceous Strata near Redding, California",
            "general",
            "arj",
            TIER2,
            "radiometric|fossil",
        ),
        (
            "Comparison of 18,000 De Novo Assembled Chimpanzee Contigs to the Human Genome Yields Average BLASTN Alignment Identities of 84%",
            "general",
            "arj",
            TIER2,
            "genetics",
        ),
        ("Hezekiah and Bible Chronology", "chronology", "arj", TIER2, "archaeology"),
        ("The Textual Superiority of the Masoretic Text of Genesis 5 and 11", "bible", "arj", TIER2, "archaeology"),
        ("Rameses III and Tel Lachish—A Test Case For the Egyptian Chronology of David Down", "general", "arj", TIER2, "archaeology"),
        ("The Walls of Jericho: Dating Joshua's Conquest of Canaan—Comments", "archaeology", "arj", TIER3, "commentary_form"),
        ("Reply to “Response to ‘On the Creationist View on mtDNA’.”", "general", "arj", TIER3, "commentary_form"),
        ("The Philosophy of Science 4: A Brief History of Science", "science", "arj", TIER3, "speculative_or_social"),
        ("Numerical Simulation of Precipitation in Yosemite National Park", "general", "arj", TIER3, "speculative_or_social"),
        ("A Non-Equilibrium Radiocarbon Calibration Model", "general", "arj", TIER3, "speculative_or_social"),
        ("A Biblical Timescale for Radiocarbon Dating", "radiometric-dates", "arj", TIER3, "speculative_or_social"),
        ("On the Creationist View on mtDNA", "general", "arj", TIER3, "speculative_or_social"),
        ("Abortion: A Biblical, Biological, and Philosophical Refutation", "general", "arj", TIER3, "speculative_or_social"),
        ("Baraminic Analysis of Crocodylia Based on Mitochondrial DNA Similarity", "bioinformatics", "arj", TIER3, "speculative_or_social"),
        ("Answers magazine October – December 2008", "magazine", "aig", TIER3, "excluded_channel"),
        ("Testing the Hydrothermal Fluid Transport Model for Polonium Radiohalo Formation", "general", "arj", TIER2, "geology"),
    )
    for title, category, source, triage_class, signal in expect:
        got_class, got_signal = classify(source, category, title)
        if got_class != triage_class or got_signal != signal:
            raise RuntimeError(f"triage self-check failed for {title}: {got_class} {got_signal}")


if __name__ == "__main__":
    sys.exit(main())
