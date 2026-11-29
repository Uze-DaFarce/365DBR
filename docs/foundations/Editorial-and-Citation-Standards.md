# Foundations Library — Editorial & Scripture Citation Standards

**Scope:** Applies to all Foundations Library manuscripts (`apps/foundations/raw/*_manuscript.md`) and compiled HTML volumes (`apps/foundations/build_fl.py`).

---

## 1. The 5 *Sola Scriptura* Scripture Citation Rules

1. **Zero Citations in Headings or Bold Lead-Ins:**
   - Never place parenthetical Scripture references inside `##` / `###` section headings or `* **Bold Lead-In Titles:**`.
   - Keep titles and lead-ins in clean plain English, and place each Scripture reference once on the exact clause or claim it proves.

2. **Surgical Verse Targets Only (1–6 Verses Max; Zero Whole-Chapter Dumps):**
   - Never ask a reader to wade through an entire chapter (`Genesis 24:1–67`, `Luke 10`, `Genesis 2`, `Genesis 1–11`). Pinpoint the exact 1–6 verses that establish the doctrinal or historical point (e.g., `Genesis 24:12–14; Genesis 24:50–51`, `Luke 10:33–37`, `Genesis 3:20; Genesis 9:19`).
   - Always write the full `Book Chapter:Verse` on each distinct range (e.g., `2 Samuel 13:1–2; 2 Samuel 13:15` rather than comma-split `2 Samuel 13:1–2, 15`) so every clickable link displays unambiguous `[Book Chapter:Verse]` text in the **Scripture Reader**.
   - Compiler Guardrail: `CITATION_REGEX` in `apps/foundations/build_fl.py` requires explicit `chapter:verse` for all 61 multi-chapter books (allowing verse-only syntax solely on the 5 single-chapter books: `Obadiah`, `Philemon`, `2 John`, `3 John`, `Jude`), ensuring prose phrases like `"Genesis 1–11"` or `"1 Corinthians 13"` never auto-link to `verse=1`.

3. **One Sharpest Witness Over Refrain or Parallel Pileups:**
   - Never stack identical poetic refrains (`Song of Solomon 2:7; 3:5; 8:4` -> cite `Song of Solomon 2:7` once) or duplicate Synoptic/Epistle parallels that say the exact same thing (`Matthew 22:37–38; Mark 12:30` -> pick the single clearest text).
   - Use any freed citation slot to pair a complementary Old or New Testament witness that adds distinct biblical depth.

4. **Break the Intra-Chapter Echo Loop (Fresh Witnesses Across Prose, Summary & Labs/Heart Checks):**
   - Never repeat the same verse within a paragraph, subsection, or chapter.
   - Do not copy-paste the main teaching prose's verses into `Worldly Lie vs. Biblical Authority` summaries or end-of-chapter `Labs` / `Heart Checks`. Instead, reinforce the chapter's truth with **fresh, complementary Old and New Testament passages** so every reader click opens new Scripture rather than repeating the same verse three times.

5. **Balanced Two-Testament Proof (`OT + NT` Pairing):**
   - God's Word is one seamless revelation from Genesis to Revelation. Pair every major doctrinal, moral, and practical claim with both **Old Testament** (Law, History, Wisdom, Prophets) and **New Testament** (Gospels, Acts, Epistles, Revelation) anchors whenever applicable, targeting roughly balanced OT/NT coverage in every chapter.

---

## 2. Original-Language Lexical Standard (Zero Strong's Codes)

- Always render original-language word studies using **italicized transliteration + pointed Masoretic Hebrew (WLC) or accented Received Greek (TR) script + plain-English meaning**—for example: `*chesed* (חֶסֶד)` or `*agapē* (ἀγάπη)`.
- **Never output raw Strong's concordance numbers** (`H6754`, `G26`) in reader-facing prose.

---

## 3. Study Framework (`data-pid`) Stability Rule

- `build_fl.py` deterministically stamps `data-pid` attributes onto `<p>` and `<aside class="fl-callout">` blocks inside each section container so reader highlights and private Study Notes (`fl_study_v1`) persist across typo and citation edits.
- When editing published books, preserve paragraph and callout counts per section whenever possible so existing reader `data-pid` anchors never shift.
