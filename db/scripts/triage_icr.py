#!/usr/bin/env python3
"""Classify an ICR metadata snapshot for Tier 2 curation.

Reads a metadata TSV copied from the ICR harvest. Article bodies are never
fetched and never written. Each record is tier2_candidate or
tier3_4_commentary.

A candidate names a laboratory or field measurement, a geologic observation,
a fossil or soft-tissue specimen, a radiometric result, a genetics
measurement, an astronomy measurement, or an archaeological find. Devotionals,
news commentary, reviews, catalogs, and speculative models are commentary.

Candidate rows are written to db/temp/tier2_icr_candidates.tsv. Counts are
printed for both classes, by category, and by the candidate signal.

Usage, from the monorepo root:
  python3 db/scripts/triage_icr.py --self-check
  python3 db/scripts/triage_icr.py --index db/temp/icr_snapshot_overnight.tsv --out db/temp/tier2_icr_candidates.tsv
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = ROOT / "db" / "temp" / "icr_snapshot_overnight.tsv"
DEFAULT_OUT = ROOT / "db" / "temp" / "tier2_icr_candidates.tsv"
INDEX_FIELDS = ("source", "category", "title", "author", "publish_date", "url", "meta_description")
OUT_FIELDS = ("triage_class", "signal", *INDEX_FIELDS)
TIER2 = "tier2_candidate"
TIER3 = "tier3_4_commentary"

# Channels that publish devotion, opinion, and news rather than a field report.
_EXCLUDED_CATEGORIES = frozenset(
    {
        "editor-s-column",
        "stewardship",
        "testimonials",
        "announcements",
        "creation-q-a",
        "apologetics",
        "origins-issues",
    }
)
_COMMENTARY_FORM = re.compile(
    r"(?i)(?:"
    r"\breply\b|"
    r"\bbook review\b|"
    r"\breview of\b|"
    r"\bwallpaper\b|"
    r"\bresource catalog\b|"
    r"\bcall for papers\b|"
    r"\bdevotional\b"
    r")"
)
_NOT_OBSERVATION = re.compile(
    r"(?i)(?:"
    r"theoretical model|"
    r"theoretical consideration|"
    r"accelerated decay|"
    r"catastrophic plate tectonics|"
    r"\babiogenesis\b|"
    r"\bmyth\b|"
    r"philosophy of|"
    r"numerical model|"
    r"big bang|"
    r"arguments for design|"
    r"\bat a glance\b|"
    r"creation conference"
    r")"
)
_SIGNALS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "geology",
        re.compile(
            r"(?i)(?:"
            r"\bentablature\b|"
            r"\bdacite\b|"
            r"\bandesite\b|"
            r"\blava dome\b|"
            r"chalk beds|"
            r"\bbasalt\b|"
            r"fossilized wood|"
            r"fossil wood"
            r")"
        ),
    ),
    (
        "fossil",
        re.compile(
            r"(?i)(?:"
            r"soft tissues?|"
            r"\bcollagen\b|"
            r"\barchaeopteryx\b|"
            r"\bmosasaur\b|"
            r"dinosaur fossils?"
            r")"
        ),
    ),
    (
        "radiometric",
        re.compile(
            r"(?i)(?:"
            r"radiocarbon|"
            r"carbon-14|"
            r"carbon dating|"
            r"\bc-14\b|"
            r"excess argon|"
            r"\brb-sr\b|"
            r"\bsm-nd\b|"
            r"\bpb-pb\b|"
            r"\bisochron\b|"
            r"radioisotope|"
            r"helium content|"
            r"helium diffusion"
            r")"
        ),
    ),
    (
        "genetics",
        re.compile(
            r"(?i)(?:"
            r"\bchromosome\b|"
            r"\bgenome\b|"
            r"\bpseudogene\b|"
            r"dna binding|"
            r"\bblastn\b|"
            r"\bvitellogenin\b"
            r")"
        ),
    ),
    (
        "astronomy",
        re.compile(
            r"(?i)(?:"
            r"globular clusters?|"
            r"\bgalax(?:y|ies)\b|"
            r"\bsupernova\b|"
            r"\bparallax\b|"
            r"cosmic rays?"
            r")"
        ),
    ),
    (
        "archaeology",
        re.compile(
            r"(?i)(?:"
            r"\bshipwreck\b|"
            r"\binscription\b|"
            r"\bdead sea scrolls?\b|"
            r"\btablet\b"
            r")"
        ),
    ),
    (
        "laboratory",
        re.compile(
            r"(?i)(?:"
            r"\bft-ir\b|"
            r"\bfourier transform infrared\b|"
            r"\bspectroscopy\b"
            r")"
        ),
    ),
)


def main() -> int:
    args = _args()
    _self_check()
    if args.self_check:
        print("[triage] self-check passed")
        return 0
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
    """Classify one ICR record from its category, title, and description."""
    del source
    title_text = _plain(title)
    text = _plain(f"{title} {description}")
    if category in _EXCLUDED_CATEGORIES:
        return TIER3, "excluded_channel"
    if _COMMENTARY_FORM.search(title_text):
        return TIER3, "commentary_form"
    if _NOT_OBSERVATION.search(title_text):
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


def _plain(text: str) -> str:
    cleaned = unescape(text).replace("\u2019", "'").replace("\u2018", "'")
    return cleaned.replace("\u201c", '"').replace("\u201d", '"')


def _print_counts(
    classified: tuple[dict[str, str], ...],
    candidates: tuple[dict[str, str], ...],
    out_path: Path,
) -> None:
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
    parser = argparse.ArgumentParser(description="Classify an ICR metadata snapshot.")
    parser.add_argument("--index", default=str(DEFAULT_INDEX), help="Metadata TSV to read.")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Candidate TSV under db/temp/.")
    parser.add_argument("--self-check", action="store_true", help="Run the classifier checks and exit.")
    return parser.parse_args()


def _self_check() -> None:
    expect = (
        (
            "Excess Argon within Mineral Concentrates from the New Dacite Lava Dome at Mount St. Helens Volcano",
            "technical-papers",
            "",
            TIER2,
            "geology|radiometric",
        ),
        (
            'Alleged Human Chromosome 2 "Fusion Site" Encodes an Active DNA Binding Domain',
            "technical-papers",
            "",
            TIER2,
            "genetics",
        ),
        (
            "Entablature Reveals Flooding of Columbia River Basalts",
            "research",
            "",
            TIER2,
            "geology",
        ),
        (
            "Central rotation in globular clusters: an indicator of relative youth?",
            "technical-papers",
            "",
            TIER2,
            "astronomy",
        ),
        (
            "ATR FT-IR Spectroscopy Sensitivity to the Thermal Decay of Bone Collagen",
            "technical-papers",
            "",
            TIER2,
            "fossil|laboratory",
        ),
        (
            "The Age of the Earth's Atmosphere Estimated by its Helium Content",
            "technical-papers",
            "",
            TIER2,
            "radiometric",
        ),
        (
            "Accelerated Decay: Theoretical Models",
            "technical-papers",
            "",
            TIER3,
            "speculative_or_social",
        ),
        (
            "Book Review: Heaven Without Her",
            "article",
            "",
            TIER3,
            "commentary_form",
        ),
        (
            "Can Radioisotope Dating Be Trusted?",
            "creation-q-a",
            "Radioisotope ages were discussed.",
            TIER3,
            "excluded_channel",
        ),
        (
            "Carbon Dating of a Mosasaur Soft Tissue Yields Surprising Results",
            "creation-science-update",
            "",
            TIER2,
            "fossil|radiometric",
        ),
        (
            "August Wallpaper",
            "article",
            "",
            TIER3,
            "commentary_form",
        ),
        (
            "Our Advocate in Heaven",
            "article",
            "",
            TIER3,
            "no_observational_signal",
        ),
    )
    for title, category, description, triage_class, signal in expect:
        got_class, got_signal = classify("icr", category, title, description)
        if got_class != triage_class or got_signal != signal:
            raise RuntimeError(f"triage self-check failed for {title}: {got_class} {got_signal}")


if __name__ == "__main__":
    sys.exit(main())
