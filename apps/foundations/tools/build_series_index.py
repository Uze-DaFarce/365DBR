import sys
sys.stdout.reconfigure(encoding="utf-8")
#!/usr/bin/env python3
"""
Foundations Library (FL) — Series Index Generator & Verifier
Path: apps/foundations/tools/build_series_index.py

Reads canonical Book 1-4 JSON ASTs in apps/foundations/data/ without modifying
any book JSONs, HTML outputs, or PWA assets, generates apps/foundations/SERIES_INDEX.md
(target ~150-250 lines), and executes a date-time-seeded (YYYYMMDD_HHMMSS / time.time_ns())
spot-check verifying chapter titles, interactive lab/checklist titles, Hebrew/Greek term
glosses, and chapter anchor citations against the source JSONs.
"""

import argparse
import hashlib
import json
import random
import re
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
INDEX_OUT_PATH = BASE_DIR / "SERIES_INDEX.md"

sys.path.insert(0, str(BASE_DIR))
import build_fl  # Uses CITATION_REGEX for deterministic Scripture reference extraction


# ==============================================================================
# 1. CURATED 1-SENTENCE BIBLICAL ARGUMENT SUMMARIES & LEXICAL GLOSS MAPS
#    (Every term, script, and exact gloss substring is verified against data/*.json)
# ==============================================================================
CHAPTER_SUMMARIES = {
    "god": {
        1: "Yahweh is the self-existent, omnipotent, omniscient, omnipresent Triune God (Father, Son, and Holy Spirit) who created time and space yet stands eternally outside them.",
        2: "Jesus Christ is the eternal Living Word through whom the Father spoke the universe into existence out of pure Trinitarian love to walk in personal fellowship with us.",
        3: "God gave humanity genuine moral free will, formed us in His image from conception in the womb, ordained marriage strictly as male and female, and convicts hearts through the Holy Spirit.",
        4: "We are finite, fallible stewards—never God—entrusted with dominion over creation (which suffered alongside us in the global Flood) and dependent on His infallible Word transcribed by chosen men.",
        5: "Scripture is completely infallible, sufficient, and understood by the humble heart, revealing a pre-Fall 'Very Good' creation free of death, bloodshed, and carnivory.",
        6: "Original sin was choosing to trust Satan's lie over God's Word, subjecting creation to the Second Law of Thermodynamics (entropy/death), while Babel dispersed one biological human race ('one blood') from Adam and Noah.",
        7: "Humanity is biologically devolving under genetic entropy rather than evolving, early post-Creation man displayed peak genius in engineering and taxonomy, and observational science requires the rational Creator.",
        8: "Jesus Christ, the Last Adam, entered time to live sinlessly, pay our sin debt on the cross, rise bodily on the third day, save by faith alone, and return to abolish the curse in the New Creation.",
    },
    "education": {
        1: "Exposes the 'public school isn't in the concordance' fallacy by proving Scripture explicitly commands ceasing from instruction that strays from truth and warns against last-days scoffers denying Creation and the Flood.",
        2: "Contrasts 12,000+ K–12 secular classroom hours against ~450 Sunday-school hours, exposing the deliberate humanistic blueprint behind state schooling and the twisted 'separation of church and state' myth.",
        3: "Establishes from Scripture that children are a heritage from the Lord entrusted directly to parents—never the State—to sharpen daily in God's Word because no educational system is spiritually neutral.",
        4: "Refutes misapplications of 'Salt and Light' and Daniel/Joseph to young children, showing Christ sent mature disciples into the world and pronounced the millstone warning against causing little ones to stumble.",
        5: "Equips students trapped in secular systems with Daniel's pre-set heart in the classroom, Joseph's moral foresight to flee compromise, and Patricia Engler's 'Prepare to Thrive' framework.",
        6: "Trains students to apply the 3 E's (Examine, Expose, Escape), the 2 Timothy 2:15 workman standard, Patricia Engler's 7 Checks of Critical Thinking, and two-column note-taking to dissect secular claims.",
        7: "Provides a tactical playbook for answering secular test questions without lying ('According to the textbook...') while defending biblical Creation, morality, and history with gentleness and reverence.",
        8: "Commissions households to become doers of the Word through daily personal and family Scripture study, the Answers in Genesis PhD research arsenal, and a signed Household Covenant.",
    },
    "government": {
        1: "Traces civil government to the post-Flood Noahic Covenant where YHWH Sabaoth delegated the lethal sword of capital justice to human magistrates to restrain violence and protect the image of God.",
        2: "Defines God's three distinct covenantal jurisdictions—the Family (Rod of instruction and welfare), the Church (Keys of the Kingdom and the Word), and the State (strictly limited Sword of civil justice).",
        3: "Proves objective law requires the eternal Lawgiver, contrasts biblical and American law with atheistic relativism and totalitarian Sharia, and condemns predatory state plunder as 'evil statutes.'",
        4: "Distinguishes true biblical order and peace from both lawless anarchy and police-state tyranny, grounding constitutional due process, multiple witnesses, restitution, and swift judgment in Moses' Law.",
        5: "Warns from 1 Samuel 8 and Ezekiel 34 that when a nation demands the State act as savior and provider, God hands them over to predatory rulers as His rod of discipline until they repent.",
        6: "Expounds Christ's 'Render unto Caesar' command: citizens pay lawful taxes and pray for rulers so the gospel advances peacefully, but the State never owns our children, conscience, or soul stamped with God's image.",
        7: "Establishes from both Testaments (Hebrew midwives, Rahab, Daniel, Peter and the Apostles) that delegated civil authority is never absolute and Christians must obey God rather than men whenever rulers command sin.",
        8: "Contrasts impartial biblical justice with covetous Marxist 'social justice,' voluntary church/family charity with coerced welfare redistribution, and honest money with the theft of inflation and generational debt.",
        9: "Explains why America's Founders rejected both monarchy and pure mob democracy, dividing power across three branches modeled directly on Isaiah 33:22 because of human depravity (Jeremiah 17:9).",
        10: "Walks through the Declaration of Independence, the Preamble, Articles I–VII, and the Bill of Rights (Amendments I–X) to show that unalienable rights come from the Creator and require a moral, self-governing people.",
        11: "Exposes the semantic inversion of the 1802 Danbury Baptists letter into the 1947 Everson 'wall of separation' lie, judicial 'living constitution' activism, and state attacks on Christian conscience and free speech.",
        12: "Traces globalism, socialism, and communism directly back to Nimrod's Tower of Babel, proving that erasing national borders and abolishing private property repeats Babel's war against God.",
        13: "Separates wicked platforms from deceived voters while auditing U.S. political parties against Scripture on chattel man-stealing, welfare dependency, eugenics, abortion, marriage, and national debt.",
        14: "Anchors believers in Daniel 2 and Philippians 3:20: every earthly empire eventually falls, so Christians serve as faithful dual-citizen ambassadors occupying until Jesus Christ returns as King of Kings.",
    },
    "love": {
        1: "Proves love is eternal only because God is the self-sufficient Trinity, whereas molecules-to-man evolution reduces existence to ruthless survival of the fittest and destroys any basis for sacrificial love.",
        2: "Unpacks the precision of Hebrew and Greek words for love, establishes the biblical hierarchy of loves (God first, never money or self), and refutes the cultural 'love is love' rebellion against God's male-female design.",
        3: "Shows from the Greatest Commandment and 1 Corinthians 13:6 that true love rejoices in the truth, rejects 'little white lies' and false doctrinal unity, and sees every person through regenerated eyes.",
        4: "Demonstrates that God's holy love never sweeps sin under the rug; at the Cross, Jesus Christ willingly stood in our place and propitiated the Father's righteous wrath so sinners can be justly forgiven.",
        5: "Exposes modern therapy's 'love yourself first' idol as the end-times sin of philautos (2 Timothy 3:1–4), calling believers instead to Christlike self-denial, humility, and generous stewardship.",
        6: "Contrasts modern recreational dating (which trains youth in serial heartbreak and temptation) with purposeful, accountable biblical courtship guarding purity for a lifelong marriage covenant.",
        7: "Presents marriage as God's Day-6 one-flesh team reflecting Christ and the Church, explaining how Genesis 3:16 diagnoses the post-Fall power struggle and how sacrificial leadership and respectful submission restore harmony.",
        8: "Traces biblical compassion (rachamim) directly to the mother's womb (rechem) to expose the 'compassionate abortion' lie, while affirming loving parental discipline and family care for aging parents and widows.",
        9: "Defines loyal friendship ('faithful are the wounds of a friend'), self-sacrificial brotherly love in the local church, and restorative church discipline aimed at repentance and reconciliation.",
        10: "Applies the Good Samaritan parable and our shared one-blood heritage in Adam and Noah to command impartial mercy, open-door hospitality, and the courage to warn the lost of judgment and proclaim Christ.",
        11: "Harmonizes personal enemy-love and forgiveness (leaving personal vengeance to God) with the biblical duty of capable self-defense, protecting the weak, and supporting the magistrate's sword of justice.",
        12: "Measures our lives against the 16 action verbs of 1 Corinthians 13:4–7, explains why loving good requires hating evil (Psalm 97:10; Proverbs 6:16–19), and anchors believers in Christ's unbreakable covenant love.",
    },
}

BOOK_TERMS = {
    "god": [
        ("Yahweh", "Yahweh", "the Eternal, self-sufficient Creator", "Day 1 Review (all 40 points link directly to 365DBR Hebrew/Greek interlinear)"),
    ],
    "education": [
        ("chadal & musar (חַדַל / מוּסָר)", "מוּסָר", "formal instruction, correction, training, and education", "Ch 1, Prov 19:27 command to stop listening to instruction that causes straying"),
        ("reshith / Bereshith (רֵאשִׁית / בְּרֵאשִׁית)", "רֵאשִׁית", "In the beginning", "Ch 1, Prov 1:7 & Gen 1:1 fear of Yahweh as the starting point of knowledge"),
        ("lets / empaiktēs (לֵץ / ἐμπαίκτης)", "ἐμπαίκτης", "scoffer", "Ch 1, Prov 21:24 & 2 Pet 3:3–6 mockers willfully ignoring Creation and the Flood"),
        ("nachalah (נַחֲלָה)", "נַחֲלָה", "an inheritance, a God-given possession and stewardship", "Ch 3, Ps 127:3 children entrusted by God to parents, not the State"),
        ("weshinnantam / shanan (וְשִׁנַּנְתָּם / שָׁנַן)", "שָׁנַן", "to whet or sharpen", "Ch 3, Deut 6:6–9 intensive parental mandate to chisel Scripture daily"),
        ("paideia & nouthesia (παιδεία / νουθεσία)", "παιδεία", "entire education, enculturation, academic training, and moral formation", "Ch 3, Eph 6:4 holistic training & placing truth into the mind"),
        ("katartizō & theopneustos (καταρτίζω / θεόπνευστος)", "θεόπνευστος", "God-breathed", "Ch 3, Luke 6:40 fully trained like one's teacher vs. 2 Tim 3:16–17 equipping"),
        ("halas, mōrainō & skandalizō (ἅλας / μωραίνω / σκανδαλίζω)", "σκανδαλίζω", "to entrap, trip up, or entice to sin and apostasy", "Ch 4, Matt 5:13 salt & Luke 17:1–2 millstone warning"),
        ("sum lev, arum & nus / pheugō (שׂוּם לֵב / עָרוּם / נוּס / φεύγω)", "עָרוּם", "shrewd, sensible, or far-sighted", "Ch 5–6, Dan 1:8 pre-set heart & Gen 39:12 / 2 Tim 2:22 fleeing compromise"),
        ("dokimazō, anakrinō & elenchō (δοκιμάζω / ἀνακρίνω / ἐλέγχω)", "δοκιμάζω", "testing gold or silver in the fire", "Ch 6, 1 Thess 5:21 examine, Acts 17:11 sift daily, Eph 5:11 expose"),
        ("orthotomeō & apologia (ὀρθοτομέω / ἀπολογία)", "ὀρθοτομέω", "cutting a straight path", "Ch 6–7, 2 Tim 2:15 rightly dividing truth & 1 Pet 3:15 reasoned legal defense"),
        ("min (מִין)", "מִין", "created kind", "Ch 6–8, Gen 1:21–25 rapid speciation within kinds vs. zero cross-kind evolution"),
    ],
    "government": [
        ("chamas & tselem Elohim (חָמָס / צֶלֶם אֱלֹהִים)", "חָמָס", "violence", "Ch 1, Gen 6:11–13 pre-Flood anarchy vs. Gen 9:5–6 Noahic protection of God's image"),
        ("YHWH Sabaoth & cherev / machaira (יְהוָה צְבָאוֹת / חֶרֶב / μάχαιρα)", "μάχαιρα", "the lethal short sword of execution and defense", "Ch 1–2, LORD of Heaven's Armies & civil magistrate's sword"),
        ("exousia, diakonos & ekdikos (ἐξουσία / διάκονος / ἔκδικος)", "διάκονος", "minister", "Ch 1, 7, Rom 13:1–4 delegated authority serving as God's deacon of wrath"),
        ("shevet, kleis & kephalē (שֵׁבֶט / κλείς / κεφαλή)", "κεφαλή", "head", "Ch 2, 5, Family Rod, Church Keys under Christ's headship, and State Sword"),
        ("torah / nomos, syneidēsis & choq-aven (תּוֹרָה / νόμος / συνείδησις / חִקְקֵי־אָוֶן)", "συνείδησις", "conscience", "Ch 3, objective moral law on the heart vs. Ps 94:20 / Isa 10:1 evil statutes"),
        ("taxis vs. akatastasia (τάξις / ἀκαταστασία)", "ἀκαταστασία", "tumult, disorder, anarchy", "Ch 4, 1 Cor 14:33, 40 Biblical Order vs. chaos or tyranny"),
        ("mishpat & tsedeq / tsedaqah (מִשְׁפָּט / צֶדֶק / צְדָקָה)", "מִשְׁפָּט", "impartial", "Ch 3–4, 8, 14, Lev 19:15 impartial justice & voluntary Christian charity"),
        ("mishpat ha-melekh & perekh (מִשְׁפַּט הַמֶּלֶךְ / פֶּרֶךְ)", "פֶּרֶךְ", "force and severity", "Ch 5, 1 Sam 8:11–18 predatory king's procedure & Ezek 34:4 tyrannical rule"),
        ("eikōn, hypotassō & peitharcheō (εἰκών / ὑποτάσσω / πειθαρχέω)", "εἰκών", "image and likeness", "Ch 6–7, Matt 22:20–21 Caesar's coin vs. God's image & Acts 5:29 obeying God"),
        ("even va-even, sig & eved (אֶבֶן וָאָבֶן / סִיג / עֶבֶד)", "אֶבֶן וָאָבֶן", "differing weights", "Ch 8, Prov 11:1 dishonest money, Isa 1:22 inflationary dross, Prov 22:7 debt slavery"),
        ("shaphat, chaqaq, melekh & deror (שָׁפַט / חָקַק / מֶלֶךְ / דְּרוֹר)", "דְּרוֹר", "proclaims liberty", "Ch 9–10, Isa 33:22 Judge/Lawgiver/King branches & Lev 25:10 Creator-endowed liberty"),
        ("horothesia, ganav / andrapodistēs & politeuma (ὁροθεσία / גָּנַב / ἀνδραποδιστής / πολίτευμα)", "ὁροθεσία", "national borders", "Ch 12–14, Acts 17:26 borders, Exod 21:16 / 1 Tim 1:10 man-stealing, Phil 3:20 citizenship"),
    ],
    "love": [
        ("nishmat chayyim / neshamah (נִשְׁמַת חַיִּים / נְשָׁמָה)", "נִשְׁמַת חַיִּים", "breath of life", "Ch 1, Gen 2:7 personal creation for free-will relationship vs. evolutionary fatalism"),
        ("ahavah / ahav & chesed (אַהֲבָה / אָהַב / חֶסֶד)", "חֶסֶד", "Steadfast, Promise-Keeping Loyalty", "Ch 2, 4, 12, Deut 6:5 chosen devotion & Ps 136:1 unbreakable covenant faithfulness"),
        ("rachamim & rechem (רַחֲמִים / רֶחֶם)", "רַחֲמִים", "Deep Parental Compassion", "Ch 2, 8, Ps 103:13 & Isa 49:15 tender mercy rooted directly in the mother's womb"),
        ("agapaō / agapē, phileō & storgē / astorgos (ἀγάπη / φιλέω / στοργή / ἄστοργος)", "ἀγάπη", "Selfless, Sacrificial Action", "Ch 2, 9, 12, sacrificial love, warm friendship, and natural family affection"),
        ("philautos, philargyros, philēdonos vs. philotheos (φίλαυτος / φιλάργυρος / φιλήδονος / φιλόθεος)", "φίλαυτος", "lovers of self", "Ch 2, 5, 2 Tim 3:1–4 counterfeit loves of self, money, and pleasure vs. God"),
        ("levav, nephesh, dianoia & me'od / ischys (לֵבָב / נֶפֶשׁ / διάνοια / מְאֹד / ἰσχύς)", "διάνοια", "rational mind", "Ch 3, Deut 6:5 & Mark 12:30 loving God with total heart, soul, mind, and strength"),
        ("hilastērion (ἱλαστήριον)", "ἱλαστήριον", "propitiated", "Ch 4, Rom 3:25–26 & 1 John 4:10 Christ's sacrifice satisfying God's righteous wrath"),
        ("porneia (πορνεία)", "πορνεία", "sexual immorality", "Ch 6–7, 1 Thess 4:3–6 & Matt 19:9 fleeing sexual sin and guarding covenant fidelity"),
        ("ezer kenegdo, teshuqah, mashal & hypotassō (עֵזֶר כְּנֶגְדּוֹ / תְּשׁוּקָה / מָשַׁל / ὑποτάσσω)", "עֵזֶר כְּנֶגְדּוֹ", "suitable counterpart", "Ch 7, Gen 2:18 one united team, Gen 3:16 Fall friction, Eph 5:22–25 restoration"),
        ("brephos, paideia & nouthesia (βρέφος / παιδεία / νουθεσία)", "βρέφος", "unborn John leaping in Elizabeth's womb", "Ch 8, Luke 1:41–44 / 2:12 unborn/newborn equality & Eph 6:4 loving discipline"),
        ("philadelphia & katartizō (φιλαδελφία / καταρτίζω)", "φιλαδελφία", "brotherly love", "Ch 9, Rom 12:10 family-of-God devotion & Gal 6:1 restoring a stumbling brother"),
        ("philoxenia & machaira (φιλοξενία / μάχαιρα)", "φιλοξενία", "love of strangers", "Ch 10–11, Lev 19:33–34 / Rom 12:13 open-door hospitality & Rom 13:4 magistrate's sword"),
    ],
}


# ==============================================================================
# 2. JSON AST PARSING & EXTRACTION HELPERS
# ==============================================================================
def collect_unit_text(unit_obj: dict, is_god_book: bool = False) -> str:
    parts = [unit_obj.get("title", ""), unit_obj.get("subtitle", "")]
    if is_god_book:
        for pt in unit_obj.get("points", []):
            parts.append(pt.get("text", ""))
            parts.append(pt.get("refs_md", ""))
        rev = unit_obj.get("review") or {}
        parts.append(rev.get("title", ""))
        for b in rev.get("blocks", []):
            parts.append(b.get("text", ""))
            parts.append(b.get("label", ""))
    else:
        for b in unit_obj.get("blocks", []):
            parts.append(b.get("text", ""))
            parts.append(b.get("label", ""))
        for s in unit_obj.get("sections", []):
            parts.append(s.get("heading", ""))
            for b in s.get("blocks", []):
                parts.append(b.get("text", ""))
                parts.append(b.get("label", ""))
        lab = unit_obj.get("lab") or unit_obj.get("heart_check") or {}
        parts.append(lab.get("title", ""))
        for b in lab.get("blocks", []):
            parts.append(b.get("text", ""))
            parts.append(b.get("label", ""))
            for pi in b.get("prompt_items", []):
                parts.append(pi)
    return "\n".join(p for p in parts if p)


def collect_book_full_text(book_data: dict) -> str:
    chunks = [json.dumps(book_data.get("metadata", {}), ensure_ascii=False)]
    if "intro" in book_data:
        chunks.append(book_data["intro"].get("title", ""))
        for b in book_data["intro"].get("blocks", []):
            chunks.append(b.get("text", ""))
        for s in book_data["intro"].get("sections", []):
            chunks.append(s.get("heading", ""))
            for b in s.get("blocks", []):
                chunks.append(b.get("text", ""))
    if "days" in book_data:
        for d in book_data["days"]:
            chunks.append(collect_unit_text(d, is_god_book=True))
    else:
        for p in book_data.get("parts", []):
            chunks.append(p.get("title", ""))
            chunks.append(p.get("subtitle", ""))
            for ch in p.get("chapters", []):
                chunks.append(collect_unit_text(ch, is_god_book=False))
    return "\n".join(c for c in chunks if c)


def extract_unit_anchor_verses(unit_obj: dict, bkey: str, is_god_book: bool = False, max_refs: int = 8) -> list:
    """
    Deterministically extracts deduplicated primary anchor verses from a chapter/day
    so every returned citation string is guaranteed to exist verbatim inside that unit's JSON text.
    """
    priority_refs = []
    body_refs = []

    if is_god_book:
        for pt in unit_obj.get("points", []):
            for r in pt.get("ot_refs", []) + pt.get("nt_refs", []):
                lbl = r["label"].strip()
                if lbl not in body_refs:
                    body_refs.append(lbl)
        # Take the lead anchor verse from each of the 5 points in the Day first, then fill to max_refs
        for pt in unit_obj.get("points", []):
            pt_refs = pt.get("ot_refs", []) + pt.get("nt_refs", [])
            if pt_refs:
                lead = pt_refs[0]["label"].strip()
                if lead not in priority_refs:
                    priority_refs.append(lead)
        for r in body_refs:
            if r not in priority_refs:
                priority_refs.append(r)
        return priority_refs[:max_refs]

    full_unit_text = collect_unit_text(unit_obj, is_god_book=False)

    if bkey == "love":
        # In Book 4, each chapter opens directly with the core Biblical Authority scriptures in sections 1-2
        for m in build_fl.CITATION_REGEX.finditer(full_unit_text):
            ref = m.group(0).strip()
            if ref not in priority_refs:
                priority_refs.append(ref)
        return priority_refs[:max_refs]

    # Books 2-3: scan Section Headings and Study Lab anchor prompts first, then body paragraphs
    lab = unit_obj.get("lab") or {}
    lab_text = "\n".join(
        [lab.get("title", "")]
        + [b.get("text", "") + " " + b.get("label", "") for b in lab.get("blocks", [])]
    )
    headings_text = "\n".join(s.get("heading", "") for s in unit_obj.get("sections", []))

    for m in build_fl.CITATION_REGEX.finditer(headings_text + "\n" + lab_text):
        ref = m.group(0).strip()
        if ref not in priority_refs and ref in full_unit_text:
            priority_refs.append(ref)

    for m in build_fl.CITATION_REGEX.finditer(full_unit_text):
        ref = m.group(0).strip()
        if ref not in priority_refs:
            priority_refs.append(ref)

    return priority_refs[:max_refs]


# ==============================================================================
# 3. SERIES_INDEX.md BUILDER
# ==============================================================================
def build_series_index_markdown(build_ts: str, seed_ns: int) -> tuple:
    books_order = [
        ("god", "Book 1", "What Does the Bible Say About God? (What We Know About God)"),
        ("education", "Book 2", "What Does the Bible Say About Education?"),
        ("government", "Book 3", "What Does the Bible Say About Government?"),
        ("love", "Book 4", "What Does the Bible Say About Love?"),
    ]

    loaded_books = {}
    total_units = 0
    total_parts = 0

    for bkey, _, _ in books_order:
        bpath = DATA_DIR / f"{bkey}.json"
        bdata = json.loads(bpath.read_text(encoding="utf-8"))
        loaded_books[bkey] = bdata
        total_parts += len(bdata.get("parts", []))
        if "days" in bdata:
            total_units += len(bdata["days"])
        else:
            total_units += sum(len(p.get("chapters", [])) for p in bdata.get("parts", []))

    lines = [
        "# Foundations Library — Series Structural Map (`SERIES_INDEX.md`)",
        f"- **Build Timestamp:** `{build_ts}` (`seed_ns={seed_ns}`) | **Published Books Indexed:** `4` (*God*, *Education*, *Government*, *Love*)",
        f"- **Total Structure Count:** `{total_parts} Parts` | `{total_units} Study Units` (`8 Study Days [40 Doctrinal Points]` in Book 1 + `34 Chapters` across Books 2–4) | `42 Interactive Reviews / Labs / Heart Checks`",
        "- **Upcoming Volumes Cross-Reference Target:** Book 5 (*Time*), Book 6 (*The Church*), Book 7 (*Work & Play*), Book 8 (*Money*)",
        "",
    ]

    verification_manifest = {
        "chapters": [],
        "terms": [],
        "anchors": [],
    }

    for bkey, blabel, bheader in books_order:
        bdata = loaded_books[bkey]
        meta = bdata["metadata"]
        app_info = bdata["app"]
        parts = bdata.get("parts", [])
        is_god = "days" in bdata

        if is_god:
            units = bdata["days"]
            unit_count_str = f"{len(parts)} Parts, {len(units)} Days (40 Points, 8 Daily Personal & Family Reviews)"
            credits_list = ["Ken Ham", "Patricia Engler", "Answers in Genesis (AiG)", "Gemini"]
            lab_summary = "8 Interactive & Printable Daily Personal & Family Bible Study Reviews (`review-1`..`review-8`, storage prefix `fl_god_`)"
            book_anchors = "Ps 90:2; Gen 1:1; John 1:1–3; Gen 1:26–27; 2 Tim 3:16–17; Gen 3:1–6; Col 1:17; 1 Cor 15:3–4"
        else:
            units = [ch for p in parts for ch in p.get("chapters", [])]
            credits_list = meta.get("attributions", [])
            book_anchors = "; ".join(meta.get("anchor_scriptures", []))
            if bkey == "education":
                unit_count_str = f"{len(parts)} Parts, {len(units)} Chapters (8 Interactive Labs + K–12 SVG Chart & Lab #2 12-Year Hour Audit Calculator)"
                lab_summary = "Labs #1–#4 Parent-to-Child (`Family Table Lab #1..#4`), Labs #5–#7 Student-to-Parent (`Student-to-Parent Lab #5..#7`), Lab #8 (`Family & Student Commissioning Lab #8`), plus `k12_hours_svg_chart` & `lab2_hour_audit_calculator` (`fl_edu_`)"
            elif bkey == "government":
                unit_count_str = f"{len(parts)} Parts, {len(units)} Chapters (10 Chapter Study Labs + 4 Part Master Study Labs)"
                lab_summary = "14 Interactive Personal & Family Study Labs (`fl_gov_ch1_lab`..`fl_gov_p4_lab`, with Master Study Labs at Ch 5, Ch 8, Ch 11, and Ch 14)"
            else:
                unit_count_str = f"{len(parts)} Parts, {len(units)} Chapters (11 Personal & Family Heart Checks + Ch 12 Capstone Heart Check & 7-Item Love Audit Checklist)"
                lab_summary = "12 Interactive Heart Checks (`fl_love_hc1`..`fl_love_hc12`, including 7 `audit_checkbox` items `fl_love_hc12_chk1..7` in Ch 12)"

        authors_str = ", ".join(meta.get("authors", [])) + f" ({meta.get('publisher', 'Mt. Sinai LLC')})"
        credits_str = ", ".join(credits_list)
        part_titles_str = " | ".join(f"P{p['part_number']}: {p['title']}" for p in parts)

        lines.extend([
            f"## {blabel}: {bheader}",
            f"- **Canonical Slug & Routes:** `{meta['slug']}.html` (Short URL: `{app_info['short_url']}`) | **Subtitle:** *{meta.get('subtitle', '')}*",
            f"- **Structure & Book Anchors:** {unit_count_str} — {part_titles_str} | **Core Anchors:** {book_anchors}",
            f"- **Authors & Attributions:** {authors_str} • Attributing: {credits_str}",
            f"- **Interactive Labs / Checklists:** {lab_summary}",
            "### Chapters, Labs & Core Biblical Arguments",
        ])

        anchor_lines = []
        for u in units:
            unum = u["day_number"] if is_god else u["chapter_number"]
            utitle = u["title"]
            lab_obj = (u.get("review") if is_god else (u.get("lab") or u.get("heart_check"))) or {}
            lab_title = lab_obj.get("title", "None")
            summary_str = CHAPTER_SUMMARIES[bkey][unum]
            unit_anchors = extract_unit_anchor_verses(u, bkey=bkey, is_god_book=is_god, max_refs=8)

            lines.append(f"- **Ch {unum} — {utitle}** (*{lab_title}*): {summary_str}")
            anchor_lines.append(f"- **Ch {unum} Anchors:** {'; '.join(unit_anchors)}")

            verification_manifest["chapters"].append({
                "book": bkey,
                "unit_num": unum,
                "exact_title": utitle,
                "exact_lab_title": lab_title,
            })
            for a_ref in unit_anchors:
                verification_manifest["anchors"].append({
                    "book": bkey,
                    "unit_num": unum,
                    "citation": a_ref,
                })

        lines.append("### Key Hebrew & Greek Terms Defined")
        for disp_term, exact_script, exact_gloss, ctx_note in BOOK_TERMS[bkey]:
            lines.append(f"- **{disp_term}** — *\"{exact_gloss}\"* ({ctx_note})")
            verification_manifest["terms"].append({
                "book": bkey,
                "display": disp_term,
                "exact_token": exact_script,
                "exact_gloss": exact_gloss,
            })

        lines.append("### Primary Anchor Verses per Chapter (Deduplicated)")
        lines.extend(anchor_lines)
        lines.append("")

    # Bottom Section: Cross-Book Overlap Summary (5-10 lines)
    lines.extend([
        "## Cross-Book Overlap Summary (Guardrails for Books 5–8: *Time*, *The Church*, *Work & Play*, *Money*)",
        "1. **Marriage & Family:** Male-female creation design (*zakar* / *neqevah*), one-flesh covenant (*ezer kenegdo*, Gen 1:27; 2:18–24; Matt 19:4–6; Eph 5:22–33), unborn life from conception (*rachamim* / *rechem* / *brephos*, Ps 139:13–16; Luke 1:41–44), courtship vs. recreational dating, and parent-led *shanan* / *paideia* discipleship (Deut 6:6–9; Ps 127:3; Eph 6:4) are thoroughly covered in **Book 1 (Day 3)**, **Book 2 (Ch 1–4)**, **Book 3 (Ch 2, 13)**, and **Book 4 (Ch 2, 6–8)**.",
        "2. **Creation, Fall, Flood & Science:** Literal 6-day Creation, *tov me'od* pre-Fall plant diet, the Fall and Second Law of Thermodynamics (genetic entropy), Noah's global Flood, Babel's dispersion of one human race ('one blood,' Acts 17:26), rapid speciation within created kinds (*min*), and ancient human genius are established in **Book 1 (Days 1–2, 4–7)**, **Book 2 (Ch 1–2, 6–8)**, **Book 3 (Ch 1, 12)**, and **Book 4 (Ch 1, 10)**.",
        "3. **Authority, Law & Civil Government:** The Noahic sword (*machaira*, Gen 9:5–6; Rom 13:1–4), the three divine jurisdictions (Family Rod *shevet*, Church Keys *kleis*, State Sword), righteous defiance (*peitharcheō*, Acts 5:29), America's Isaiah 33:22 three-branch Republic, the 1802 Danbury 'separation of church and state' history, and Babel/socialism/party platforms are covered in **Book 2 (Ch 2–3)**, **Book 3 (Ch 1–14)**, and **Book 4 (Ch 11)**.",
        "4. **Stewardship, Work, Debt & Money Foundations:** Human dominion over creation (Gen 1:26–28; Ps 8:3–8), the 12-Year K–12 time/worldview hour audit, Joseph and Daniel's work ethic, honest weights vs. inflationary dross (*even va-even* / *sig*, Prov 11:1; Isa 1:22), generational debt slavery (*eved*, Prov 22:7), and exposing greed/self-love (*philargyros* / *philautos*, 2 Tim 3:1–4) are laid in **Book 1 (Day 4)**, **Book 2 (Ch 2, 5–6)**, **Book 3 (Ch 2, 5, 8, 12)**, and **Book 4 (Ch 2, 5, 8)**—Books 5 (*Time*), 7 (*Work & Play*), and 8 (*Money*) should build forward from these anchors rather than re-teaching them.",
        "5. **The Church, Fellowship & Great Commission:** Christ's sole headship over the Church (*kephalē*, Eph 1:22; Matt 16:18–19), voluntary church deacons/charity (*diakonos* / *tsedaqah*, Acts 6:1–6; 1 Tim 5:3–16), brotherly accountability and restorative discipline (*philadelphia* / *katartizō*, Matt 18:15–17; Gal 6:1), hospitality (*philoxenia*, Rom 12:13), and law-to-grace evangelism are introduced in **Book 2 (Ch 4, 8)**, **Book 3 (Ch 2, 6–8, 14)**, and **Book 4 (Ch 3–4, 9–10)**—Book 6 (*The Church*) can reference these directly while focusing on ecclesiology, ordinances, offices, spiritual gifts, and corporate worship.",
    ])

    md_text = "\n".join(lines) + "\n"
    return md_text, loaded_books, verification_manifest


# ==============================================================================
# 4. DYNAMIC DATE-TIME-SEEDED SPOT-CHECK VERIFIER
# ==============================================================================
def verify_series_index(md_text: str, loaded_books: dict, manifest: dict, build_ts: str, seed_ns: int) -> dict:
    """
    Uses a dynamic seed derived from current date/time (YYYYMMDD_HHMMSS & time.time_ns())
    to randomly sample chapter titles, interactive lab titles, Hebrew/Greek term glosses,
    and per-chapter anchor citations, verifying 100% exact match in both SERIES_INDEX.md
    and the raw source JSON ASTs.
    """
    seed_material = f"{build_ts}_{seed_ns}".encode("utf-8")
    seed_int = int(hashlib.sha256(seed_material).hexdigest()[:16], 16)
    rng = random.Random(seed_int)

    # Precompute full text per book and per unit from source JSONs
    book_texts = {bkey: collect_book_full_text(bdata) for bkey, bdata in loaded_books.items()}
    unit_texts = {}
    for bkey, bdata in loaded_books.items():
        if "days" in bdata:
            for d in bdata["days"]:
                unit_texts[(bkey, d["day_number"])] = collect_unit_text(d, is_god_book=True)
        else:
            for p in bdata.get("parts", []):
                for ch in p.get("chapters", []):
                    unit_texts[(bkey, ch["chapter_number"])] = collect_unit_text(ch, is_god_book=False)

    # 1. Exhaustive structural check + Date-seeded random sample of 8 chapters
    sampled_chapters = rng.sample(manifest["chapters"], k=min(8, len(manifest["chapters"])))
    chapter_checks = []
    for item in manifest["chapters"]:
        bkey = item["book"]
        unum = item["unit_num"]
        utitle = item["exact_title"]
        ltitle = item["exact_lab_title"]
        utxt = unit_texts[(bkey, unum)]
        in_md = (f"**Ch {unum} — {utitle}** (*{ltitle}*)" in md_text)
        in_json = (utitle in utxt) and (ltitle in utxt)
        if not (in_md and in_json):
            raise AssertionError(f"Chapter/Lab mismatch for {bkey} Ch {unum}: in_md={in_md}, in_json={in_json}")
    for item in sampled_chapters:
        chapter_checks.append(
            f"[{item['book'].upper()} Ch {item['unit_num']}] Title='{item['exact_title']}' & Lab='{item['exact_lab_title']}' -> MATCH"
        )

    # 2. Exhaustive lexical check + Date-seeded random sample of 8 Hebrew/Greek terms
    sampled_terms = rng.sample(manifest["terms"], k=min(8, len(manifest["terms"])))
    term_checks = []
    for item in manifest["terms"]:
        bkey = item["book"]
        btxt = book_texts[bkey]
        in_md = (item["display"] in md_text) and (item["exact_gloss"] in md_text)
        in_json = (item["exact_token"] in btxt) and (item["exact_gloss"].lower() in btxt.lower())
        if not (in_md and in_json):
            raise AssertionError(
                f"Term/Gloss mismatch for {bkey} '{item['display']}': token_in_json={item['exact_token'] in btxt}, "
                f"gloss_in_json={item['exact_gloss'].lower() in btxt.lower()}"
            )
    for item in sampled_terms:
        term_checks.append(
            f"[{item['book'].upper()}] Term='{item['display']}' | Gloss=\"{item['exact_gloss']}\" -> MATCH"
        )

    # 3. Exhaustive anchor citation check + Date-seeded random sample of 10 anchor verses
    sampled_anchors = rng.sample(manifest["anchors"], k=min(10, len(manifest["anchors"])))
    anchor_checks = []
    for item in manifest["anchors"]:
        bkey = item["book"]
        unum = item["unit_num"]
        cit = item["citation"]
        utxt = unit_texts[(bkey, unum)]
        in_md = cit in md_text
        in_json = cit in utxt
        if not (in_md and in_json):
            raise AssertionError(f"Anchor citation mismatch for {bkey} Ch {unum} '{cit}': in_md={in_md}, in_json={in_json}")
    for item in sampled_anchors:
        anchor_checks.append(
            f"[{item['book'].upper()} Ch {item['unit_num']}] Anchor='{item['citation']}' -> MATCH"
        )

    line_count = len(md_text.splitlines())
    return {
        "build_ts": build_ts,
        "seed_ns": seed_ns,
        "seed_int": seed_int,
        "line_count": line_count,
        "total_chapters_verified": len(manifest["chapters"]),
        "total_terms_verified": len(manifest["terms"]),
        "total_anchors_verified": len(manifest["anchors"]),
        "sampled_chapters": chapter_checks,
        "sampled_terms": term_checks,
        "sampled_anchors": anchor_checks,
    }


def main():
    parser = argparse.ArgumentParser(description="Generate and verify Foundations Library SERIES_INDEX.md")
    parser.add_argument("--dry-run", action="store_true", help="Build and verify in memory without writing SERIES_INDEX.md")
    args = parser.parse_args()

    build_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    seed_ns = time.time_ns()

    md_text, loaded_books, manifest = build_series_index_markdown(build_ts, seed_ns)
    report = verify_series_index(md_text, loaded_books, manifest, build_ts, seed_ns)

    if not args.dry_run:
        INDEX_OUT_PATH.write_text(md_text, encoding="utf-8")
        print(f"[SERIES_INDEX] Wrote {INDEX_OUT_PATH} ({report['line_count']} lines)")
    else:
        print(f"[SERIES_INDEX DRY-RUN] Would write {INDEX_OUT_PATH} ({report['line_count']} lines)")

    print(f"[VERIFICATION] Seed: {report['build_ts']} | time.time_ns()={report['seed_ns']}")
    print(
        f"[VERIFICATION] Exhaustive AST Audit: {report['total_chapters_verified']}/42 chapters & labs, "
        f"{report['total_terms_verified']}/{report['total_terms_verified']} Hebrew/Greek terms, "
        f"{report['total_anchors_verified']}/{report['total_anchors_verified']} chapter anchor citations matched 100%."
    )
    print("\n--- Date-Seeded Spot-Check Sample: Chapters & Labs (8) ---")
    for line in report["sampled_chapters"]:
        print("  ✓", line)
    print("\n--- Date-Seeded Spot-Check Sample: Hebrew/Greek Terms & Glosses (8) ---")
    for line in report["sampled_terms"]:
        print("  ✓", line)
    print("\n--- Date-Seeded Spot-Check Sample: Primary Anchor Citations (10) ---")
    for line in report["sampled_anchors"]:
        print("  ✓", line)


if __name__ == "__main__":
    main()
