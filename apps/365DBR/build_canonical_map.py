"""Build pre-aligned Canonical Reference maps for the React frontend.

Default reads the day-pack JSON already on disk. `--from-db` rebuilds every
`data/MMDD/canonical_map.json` and `data/chapter_days.json` from Postgres
`verse_translations` and `original_tokens`, using `readings.json` for the
day's verse set.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from bible_common import ALL_BOOKS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "db"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from generate_readings import TRACK_ORDER, expand_api_section  # noqa: E402
from query.connection import get_connection  # noqa: E402

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
ENGLISH_CODES = ("LSB", "KJV", "LSV")


def filter_ast_for_vid(node, vid: str):
    if not isinstance(node, dict):
        return node
    if node.get("type") == "text":
        node_vid = node.get("attrs", {}).get("verseId")
        if node_vid and node_vid != vid:
            return None
        return node

    def contains_target(n):
        if not isinstance(n, dict):
            return False
        if n.get("type") == "text":
            return n.get("attrs", {}).get("verseId") == vid
        return any(contains_target(child) for child in n.get("items", []))

    if not contains_target(node):
        return None

    new_items = []
    for item in node.get("items", []):
        filtered = filter_ast_for_vid(item, vid)
        if filtered is not None:
            new_items.append(filtered)

    if not new_items and node.get("name") != "para":
        return None

    new_node = node.copy()
    new_node["items"] = new_items
    return new_node


def extract_headings_and_verses(content_array: list) -> tuple:
    headings = defaultdict(list)
    verses = defaultdict(list)
    pending_headings = []

    def find_vids(items: list, out: set[str]) -> None:
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and "verseId" in item.get("attrs", {}):
                out.add(item["attrs"]["verseId"])
            if "items" in item:
                find_vids(item["items"], out)

    for node in content_array:
        if not isinstance(node, dict):
            continue

        vids: set[str] = set()
        find_vids(node.get("items", []), vids)

        if not vids:
            pending_headings.append(node)
        else:
            primary_vid = sorted(list(vids), key=lambda x: int(x.split(".")[2].split("-")[0]))[0]
            if pending_headings:
                headings[primary_vid].extend(pending_headings)
                pending_headings = []

            for v in vids:
                filtered_node = filter_ast_for_vid(node, v)
                if filtered_node and filtered_node not in verses[v]:
                    verses[v].append(filtered_node)

    return headings, verses


def get_semantic_mapping(content_array: list) -> dict:
    mapping = {}

    def find_orgs(items):
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text":
                attrs = item.get("attrs", {})
                v_id = attrs.get("verseId")
                org_ids = attrs.get("verseOrgIds", [])
                if v_id and org_ids:
                    if len(org_ids) > 1 or org_ids[0] != v_id:
                        if v_id not in mapping:
                            mapping[v_id] = org_ids
            if "items" in item:
                find_orgs(item["items"])

    find_orgs(content_array)
    return mapping


def translation_code(par: dict) -> str:
    t_code = par.get("translationCode", "")
    b_id = str(par.get("bibleId", "")).upper()
    code = str(t_code).upper() if t_code else b_id
    if "DE4E12AF" in b_id or code == "KJV":
        return "KJV"
    if "01B29F4B" in b_id or "06125ADA" in b_id or code == "LSV":
        return "LSV"
    if "LSB" in code or "8011347E" in b_id:
        return "LSB"
    return code or "UNK"


def merge_first(dst: dict, src: dict) -> None:
    for key, value in src.items():
        if key not in dst:
            dst[key] = value


def vid_sort_key(vid: str):
    parts = str(vid).split(".")
    if len(parts) != 3:
        return (99, 0, 0, vid)
    book, chapter, verse = parts
    try:
        book_i = ALL_BOOKS.index(book) if book in ALL_BOOKS else 99
        return (book_i, int(chapter), int(str(verse).split("-")[0]))
    except ValueError:
        return (99, 0, 0, vid)


def org_targets(semantic: dict, eng_vid: str) -> list:
    targets = semantic.get(eng_vid, [eng_vid])
    if isinstance(targets, str):
        targets = [targets]
    return list(targets)


def build_all_canonical_maps():
    global_heb_headings = {}
    global_heb_verses = {}
    global_semantic_matrix = {}
    global_parsed_parallels = defaultdict(lambda: ({}, {}))
    day_payloads = {}

    day_dirs = sorted(
        (p for p in DATA_DIR.iterdir() if p.is_dir() and p.name.isdigit()),
        key=lambda p: p.name,
    )

    for day_folder in day_dirs:
        manifest_path = day_folder / "manifest.json"
        if not manifest_path.exists():
            continue

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        day_payloads[day_folder] = []

        for filename in manifest.get("files", []):
            filepath = day_folder / filename
            if not filepath.exists():
                continue

            payload = json.loads(filepath.read_text(encoding="utf-8")).get("data", {})
            day_payloads[day_folder].append(payload)

            h_heads, h_verses = extract_headings_and_verses(payload.get("content", []))
            merge_first(global_heb_headings, h_heads)
            merge_first(global_heb_verses, h_verses)

            for par in payload.get("parallels", []):
                code = translation_code(par)
                p_heads, p_verses = extract_headings_and_verses(par.get("content", []))
                merge_first(global_parsed_parallels[code][0], p_heads)
                merge_first(global_parsed_parallels[code][1], p_verses)
                if code != "LSB":
                    merge_first(global_semantic_matrix, get_semantic_mapping(par.get("content", [])))

    claimed_orgs = set()
    for eng_vid in global_semantic_matrix:
        claimed_orgs.update(org_targets(global_semantic_matrix, eng_vid))

    count = 0
    chapter_days = defaultdict(lambda: defaultdict(list))
    for day_folder, payloads in day_payloads.items():
        english_vids = set()
        for payload in payloads:
            for par in payload.get("parallels", []):
                code = translation_code(par)
                if code not in ENGLISH_CODES:
                    continue
                _, p_verses = extract_headings_and_verses(par.get("content", []))
                english_vids.update(p_verses.keys())

        english_vids = sorted(english_vids, key=vid_sort_key)

        canonical_map = {}
        for eng_vid in english_vids:
            heb_targets = org_targets(global_semantic_matrix, eng_vid)
            heb_block_headings = []
            heb_block_verses = []
            parts = str(eng_vid).split(".")
            verse_num = parts[2].split("-")[0] if len(parts) == 3 else ""

            # Unclaimed preceding org verses in this chapter (Psalm superscriptions).
            # Never attach an org verse already mapped to another English BCV (e.g. JON.1.17 ← org 2.1).
            if len(parts) == 3 and verse_num == "1" and heb_targets:
                first = str(heb_targets[0]).split(".")
                if len(first) == 3 and first[0] == parts[0] and first[1] == parts[1]:
                    try:
                        first_n = int(first[2].split("-")[0])
                    except ValueError:
                        first_n = 1
                    for i in range(1, first_n):
                        missing_vid = f"{parts[0]}.{parts[1]}.{i}"
                        if missing_vid in claimed_orgs:
                            continue
                        heb_block_headings.extend(global_heb_headings.get(missing_vid, []))
                        heb_block_headings.extend(global_heb_verses.get(missing_vid, []))

            for h_vid in heb_targets:
                heb_block_headings.extend(global_heb_headings.get(h_vid, []))
                heb_block_verses.extend(global_heb_verses.get(h_vid, []))

            canonical_block = {
                "displayVid": eng_vid,
                "headings": {"HEB": heb_block_headings},
                "verses": {"HEB": heb_block_verses},
            }
            for trans_code, (heads, verses) in global_parsed_parallels.items():
                canonical_block["headings"][trans_code] = heads.get(eng_vid, [])
                canonical_block["verses"][trans_code] = verses.get(eng_vid, [])

            canonical_map[eng_vid] = canonical_block
            parts = str(eng_vid).split(".")
            if len(parts) >= 2:
                book, ch = parts[0], str(int(parts[1]))
                day_id = day_folder.name
                if day_id not in chapter_days[book][ch]:
                    chapter_days[book][ch].append(day_id)

        out_path = day_folder / "canonical_map.json"
        out_path.write_text(json.dumps(canonical_map, ensure_ascii=False, indent=2), encoding="utf-8")
        count += 1

    index_path = DATA_DIR / "chapter_days.json"
    index_path.write_text(
        json.dumps({book: dict(chs) for book, chs in chapter_days.items()}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Generated canonical_map.json for {count} days.")
    print(f"Wrote {index_path.name} ({sum(len(chs) for chs in chapter_days.values())} chapters).")


ENGLISH_SLOT_ORDER = ("LSB", "KJV", "LSV", "WEB", "YLT")
SLOT_ORDER = ("HEB", *ENGLISH_SLOT_ORDER)
COUNT_KEYS = {
    "OT": "ot_verse_count",
    "NT": "nt_verse_count",
    "PSA": "ps_verse_count",
    "PRO": "pr_verse_count",
}


def text_node(text: str, verse_id: str | None = None, org_ids: list[str] | None = None) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    if verse_id is not None:
        attrs["verseId"] = verse_id
    if org_ids is not None:
        attrs["verseOrgIds"] = org_ids
    return {"type": "text", "text": text, "attrs": attrs}


def para(style: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "tag", "name": "para", "attrs": {"style": style}, "items": items}


def english_nodes(text: str, verse_id: str, org_id: str) -> list[dict[str, Any]]:
    return [para("p", [text_node(text, verse_id, [org_id])])]


def original_nodes(token_rows: list[dict[str, Any]], fallback_org: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for index, row in enumerate(token_rows):
        org = str(row["source_verse_id"] or fallback_org)
        if index:
            items.append(text_node(" ", org, [org]))
        attrs: dict[str, Any] = {"style": "w"}
        strong = row["strong_number"]
        if strong:
            attrs["strong"] = str(strong)
        surface = "" if row["surface_text"] is None else str(row["surface_text"])
        items.append(
            {
                "type": "tag",
                "name": "char",
                "attrs": attrs,
                "items": [text_node(surface, org, [org])],
            }
        )
    if not items:
        return []
    return [para("p", items)]


def heading_slot(source: str, metadata: dict[str, Any]) -> str | None:
    parallel = str(metadata.get("from_parallel") or "").upper()
    if parallel in ENGLISH_SLOT_ORDER:
        return parallel
    if ":original" in source:
        return "HEB"
    if source.endswith(":KJV"):
        return "KJV"
    return None


def load_map_sources(
    conn: Any,
) -> tuple[
    dict[str, dict[str, str]],
    dict[str, list[dict[str, Any]]],
    dict[str, str],
    dict[str, dict[str, list[dict[str, Any]]]],
    list[str],
    dict[str, int],
]:
    texts: dict[str, dict[str, str]] = {}
    tokens: dict[str, list[dict[str, Any]]] = {}
    headings: dict[str, dict[str, list[dict[str, Any]]]] = {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT vt.verse_id, t.code, vt.text
            FROM verse_translations vt
            JOIN translations t ON t.id = vt.translation_id
            WHERE t.code = ANY(%s)
            """,
            (list(ENGLISH_SLOT_ORDER),),
        )
        for row in cur.fetchall():
            texts.setdefault(str(row["verse_id"]), {})[str(row["code"])] = str(row["text"])

        cur.execute(
            """
            SELECT verse_id, word_order, surface_text, strong_number, source_verse_id
            FROM original_tokens
            ORDER BY verse_id, word_order
            """
        )
        for row in cur.fetchall():
            tokens.setdefault(str(row["verse_id"]), []).append(row)

        cur.execute(
            """
            SELECT english_verse_id, source_verse_id
            FROM verse_alignments
            WHERE source_system = %s
            """,
            ("api.bible-org",),
        )
        align = {str(row["english_verse_id"]): str(row["source_verse_id"]) for row in cur.fetchall()}

        cur.execute(
            """
            SELECT start_verse_id, value, source, metadata
            FROM annotations
            WHERE annotation_type = ANY(%s)
            ORDER BY id
            """,
            (["superscription", "title"],),
        )
        for row in cur.fetchall():
            metadata = row["metadata"] if isinstance(row["metadata"], dict) else {}
            slot = heading_slot(str(row["source"] or ""), metadata)
            if slot is None or row["value"] is None:
                continue
            anchor = str(metadata.get("anchor_verse_id") or row["start_verse_id"])
            style = str(metadata.get("style") or "d")
            headings.setdefault(anchor, {}).setdefault(slot, []).append(
                para(style, [text_node(str(row["value"]))])
            )

        cur.execute(
            """
            SELECT v.id
            FROM verses v
            JOIN books b ON b.code = v.book_code
            JOIN verse_translations vt ON vt.verse_id = v.id
            JOIN translations t ON t.id = vt.translation_id
            WHERE t.code = %s
            ORDER BY b.order_canonical, v.chapter, v.verse
            """,
            ("KJV",),
        )
        ordered = [str(row["id"]) for row in cur.fetchall()]
    position = {verse_id: index for index, verse_id in enumerate(ordered)}
    return texts, tokens, align, headings, ordered, position


def verse_block(
    verse_id: str,
    texts: dict[str, dict[str, str]],
    tokens: dict[str, list[dict[str, Any]]],
    align: dict[str, str],
    headings: dict[str, dict[str, list[dict[str, Any]]]],
) -> dict[str, Any]:
    org = align.get(verse_id, verse_id)
    stored_heads = headings.get(verse_id, {})
    head_out = {slot: list(stored_heads.get(slot, [])) for slot in SLOT_ORDER}
    verse_out: dict[str, list[dict[str, Any]]] = {"HEB": original_nodes(tokens.get(verse_id, []), org)}
    translated = texts.get(verse_id, {})
    for code in ENGLISH_SLOT_ORDER:
        body = translated.get(code)
        verse_out[code] = english_nodes(body, verse_id, org) if body else []
    return {"displayVid": verse_id, "headings": head_out, "verses": verse_out}


def build_from_postgres() -> None:
    readings_path = DATA_DIR / "readings.json"
    rows = json.loads(readings_path.read_text(encoding="utf-8"))
    if len(rows) != 365:
        raise SystemExit(f"readings.json has {len(rows)} days")
    conn = get_connection()
    try:
        texts, tokens, align, headings, ordered, position = load_map_sources(conn)
    finally:
        conn.close()

    chapter_days: dict[str, dict[str, list[str]]] = defaultdict(dict)
    missing_original = 0
    written = 0
    for plan in rows:
        day = str(plan["day"])
        ranges = str(plan["api_format"]).split(",")
        if len(ranges) != 4:
            raise SystemExit(f"{day}: expected 4 sections")
        canonical: dict[str, Any] = {}
        for name, range_str in zip(TRACK_ORDER, ranges, strict=True):
            verse_ids = expand_api_section(range_str, position, ordered)
            expected = int(plan[COUNT_KEYS[name]])
            if len(verse_ids) != expected:
                raise SystemExit(f"{day} {name}: expanded {len(verse_ids)} verses, plan says {expected}")
            for verse_id in verse_ids:
                if verse_id in canonical:
                    raise SystemExit(f"{day} repeats {verse_id}")
                block = verse_block(verse_id, texts, tokens, align, headings)
                if not block["verses"]["HEB"]:
                    missing_original += 1
                canonical[verse_id] = block
                book, chapter, _verse = verse_id.split(".")
                chapter_key = str(int(chapter))
                days = chapter_days[book].setdefault(chapter_key, [])
                if day not in days:
                    days.append(day)
        out_path = DATA_DIR / day / "canonical_map.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(canonical, ensure_ascii=False, indent=2), encoding="utf-8")
        written += 1
        if written % 30 == 0:
            print(f"  wrote {written} daypacks")

    index_path = DATA_DIR / "chapter_days.json"
    payload = {book: chapter_days[book] for book in ALL_BOOKS if book in chapter_days}
    index_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Generated canonical_map.json for {written} days from Postgres.")
    print(f"Wrote {index_path.name} ({sum(len(chs) for chs in payload.values())} chapters).")
    print(f"Verses with no original tokens: {missing_original}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build canonical_map.json daypacks")
    parser.add_argument(
        "--from-db",
        action="store_true",
        help="Rebuild maps from Postgres using readings.json. Does not call api.bible.",
    )
    args = parser.parse_args()
    if args.from_db:
        build_from_postgres()
    else:
        build_all_canonical_maps()


if __name__ == "__main__":
    main()
