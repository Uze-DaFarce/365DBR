## Foundational Axiom (Non-Negotiable)
S.I. is not presupposition-free. Its single foundational axiom is *Sola Scriptura*: the 66-book Bible (Tier 1), read contextually and holistically, is the inerrant source of truth. Any claim, model, or source that contradicts Tier 1 is false, regardless of intent or consensus. `assumptions_flagged` exists to expose unstated historical-science assumptions that smuggle in contradictions against Tier 1—and to refute secular frameworks built on those assumptions.

# Scriptural Intelligence (S.I.) — Architecture & Tier 1 Specification
**Codename:** "Deep Thought"
**Last Updated:** 2026-12-31
**Priority:** Truth/Accuracy > Safety/Security > Performance ($0 Budget Constraint)

## Locked contract (2026-11-16)

This section was added because the second logic layer lived only in memory, and a long 365DBR session was mistaken for S.I. itself. It does not replace the blueprint or sections 1–5 below. If a later edit conflicts with this section, stop and reconcile it here in writing. Do not rename a term in conversation only.

### What S.I. is

S.I. is the library. The Word of God is its language. The four tiers in section 1 are the only sources it may read, in that order. The blueprint's three tiers, plus the leftover label "Man's Opinion," are the earlier form of that list. Do not collapse this spec back to three tiers. Do not add a Tier 5 or a tier for a neural model.

365DBR is the first application that reads the literal text this library required. It is Pillar 2. Work on the reader, the word-study panel, or a Strong's label is 365DBR work. It is not a session of building the engine.

The vault is Pillar 1 and stays on this machine. Production receives a read-only static copy and has no write path back into the vault. That stops the live site from changing the text. It does not make a bad local load safe. A correction is a new local snapshot, checked, then exported.

God's Word does not change. It is a finite, verifiable, consistent, definitive authority. Consensus is irrelevant. A locked snapshot can be checked and then published with the knowledge that the text will not go out of date between the check and the publication. That is the advantage over a traditional model, which can be stale before it is shipped. Do not trade this for a live query of the workshop.

### The API

The S.I. API is not built. `db/scripts/serve_query_api.py` on `127.0.0.1:8765` is the local API (and serves the local `apps/si/` workbench). It is how this machine queries and controls the vault while the product is still being built. It stays until the snapshot can be locked. It is not the S.I. API. Do not extend it into the engine, and do not tell a later session that the API is already done.

The API, when it is built, reads a locked snapshot only. It has no path into the vault and no write path. A caller sends a question. The two logic layers run against that frozen text. The answer is the passages plus one result: Scripture speaks, Scripture contradicts this claim, or this search is silent. The answer is not a generated opinion. 365DBR keeps reading the static files directly. The API is not a new loader for the daily reader.

### The word LLM

In `docs/INDEX.md`, the primary LLM is the Word of God. That name means this library. A conventional language model is not S.I., not a tier, and not a source. Pillar 4's phrase "using LLM compute strictly as a natural-language parser" means an outside tool, if one is ever used. That tool may not supply the answer. Do not turn S.I. into a chatbot. Do not turn that outside tool into the product.

### Two logic layers

Both layers run before the tiers are allowed to answer, and both run again before an answer is allowed to leave.

1. Patricia Engler's 7 checks, as written in the blueprint. Check 7, the Biblical foundation, decides whether Tier 1 has spoken, contradicted the claim, or is silent. Do not replace these checks with a new list.
2. Bleed. A near neighbor is not the thing itself. Shared words, a nearby topic, or a later redefinition do not create a grey match. This layer was not in the files before 2026-11-16. Check 6 asks whether a definition is honest. Bleed asks whether a similar thing has been allowed to stand in for the real one. Do not merge bleed into check 6. Do not merge it into the hermeneutical validators in section 4. Those validators stay as written.

Before a hit is allowed to count, the words have to be about the same claim, not merely the same vocabulary. Before an answer is allowed to leave, the result has to be the passage's own sense. A concordance may list every place a word is written. It may not assemble those places into a new sentence and call that sentence Scripture. A term that has been turned around is not a shade of the original. "Freedom of religion" and "freedom from Christianity" share words. They are not the same claim.

*Reconciled 2026-12-31 (see Terminology Lock below):* **Tier 1 refutation halts the answer** (Tiers 2–4 remain empty). **Tier 1 silence logs silence** (`bleed_blocked = true`; lower tiers never fill or substitute for a silent Tier 1) **and proceeds** to return verified Tiers 2–4 clearly labeled with their exact tier and source provenance. Anything outside Tiers 1–4 is `beyond_vault_scope` (no Tier 5).

The written-word place list (`search_word`, `ws/word/`) is a list. It is not the bleed layer. Pass 4 of the retrieval cascade, the weighted Boolean OR, must not be built as a "close enough" match. It is built only as the bleed-gated fallback in the 2026-12-29 terminology lock.

### Speaker rule (2026-11-25)

Old sentence (Tier 1 loop, 2026-11-16): "The result still means the word is written, not that God said it." The code docstring says the same rule in two sentences: "The result means the word is written. It does not mean God said it." Both stay. Do not delete them and do not replace them with a shorter slogan.

Reading, confirmed 2026-11-25. The biblical writer's own words are the inspired Word of God: God said it, or God revealed that truth and the writer wrote it down. That is the default. A quoted speaker other than God is stored and attributed to that speaker. The serpent is a liar: the record of his words is inspired, and his claim is not cited as God's. "The word is written" means a concordance hit. It does not mean the speaker in that verse is God. A missing speaker annotation prints unknown. Unknown means the row is missing. It does not mean the verse is outside God's Word.

Rowley, the same day. The speaker is a liar whenever any human contradicts the Word of God in context from a sola scriptura perspective. Lying is default human behavior, but a sin from a Biblical perspective. The biblical writer who records that speech is not the liar. The speaker who contradicts is. The record stays inspired. That claim is not cited as God's. This rule is core. A lie introduced here makes the library useless.

Reason. The old sentence stays on the page because it is true, and because a later session must still see the words it is not allowed to reinterpret in private. Read alone, "not that God said it" can be taken to mean that the verse is outside God's Word, or that the speaker of a concordance hit is God. A missing speaker row can be taken the same way. Those readings are false. Either one corrupts the engine: one cites a liar as God, and the other treats the inspired record as if it were not the Word. Section 4's speaker weights stay as written. Bleed does not assign the speaker. This rule does not turn shared words into a match.

### Terminology lock (2026-12-27)

- The 4 Tiers (Section 1) and Two Logic Layers (Patricia Engler's 7 Checks + Bleed) remain locked as written.
- Speaker Attribution, Statement Veracity, and the Retrieval Cascade (Passes 1–3) are internal layers of **Tier 1 (Scripture)**.
- Legacy artifact names containing `tier2` (`tier2_statement_veracity`, `v_tier2_statement_veracity`, `tier2-veracity.json`, `verify_tier2_export.py`, `export_tier2_static.py`) refer to the Tier 1 Statement Veracity layer, not Tier 2 (Observable Reality). Do not rename them; do not confuse them with Tier 2.

### Terminology lock (2026-12-28)

- The 4 Tiers (Section 1), the Two Logic Layers (Patricia Engler's 7 Checks + Bleed), and the Speaker Rule remain locked as written.
- **Old:** Level 1B (LXX/root equivalents) and TSK-1834 listed under Section 4 Tier 1 Pass 3.
- **New:** Moved to **Tier 3 (Verified Wisdom / study aids)**, physically isolated outside Tier 1 (`tier2_external_cross_references` holds TSK-1834; legacy table name preserved per naming discipline).
- **Reason:** LXX is an external translation and Strong's/TSK mappings are human study aids; Tier 1 remains strictly WLC/TR Sola Scriptura (Level 1A explicit quotes only).

### Terminology lock (2026-12-29)

- The 4 Tiers (Section 1), the Two Logic Layers (Patricia Engler's 7 Checks + Bleed), and the Speaker Rule remain locked as written.
- **Old:** Pass 4, the weighted Boolean OR, left unbuilt until Bleed could reject a near neighbor.
- **New:** Pass 4 is built inside `search_tier1`. It runs only when Passes 1–3 return no hits. Meaningful English lexemes (stopwords and tokens shorter than three characters removed) are matched with OR over KJV, LSV, and YLT inside one literary unit. The score is `ts_rank_cd` (normalization 32) times the distinct matched-term ratio. The query discards a unit with fewer than two matched lexemes, under half of the meaningful lexemes, or a rank below `0.100000`. Bleed then requires at least two thirds of those lexemes in that same unit, a rank at or above that floor, and a score that matches the measurement. The hit still carries the literary unit, at least three verses of context, the speaker row (`unknown` when the row is missing), and statement veracity. A candidate Bleed rejects is not returned. If Bleed rejects every candidate, the status is `silent`.
- **Reason:** The unbuilt condition was that Bleed could not yet reject a near neighbor. That gate now exists, so the cascade can finish without turning shared vocabulary into a grey match. `search_verses` still has no OR mode. LSB, WEB, and `tier2_external_cross_references` stay outside the pass.

### Terminology lock (2026-12-31)

- **Tier 1 Silence vs. Refutation:**
  - **Old:** "Silence stops the answer. A lower tier does not fill a silent Tier 1."
  - **New:** **Tier 1 Refutation (`contradicts_tier1`) -> HARD HALT** (return refuting Tier 1 verses; Tiers 2–4 remain `[]`). **Tier 1 Silence (`tier1_silent`) -> LOG SILENCE & PROCEED** (`bleed_blocked = true`, explicitly noting Tier 1 is silent and lower tiers are NOT Scriptural authority, while returning matching Tiers 2–4 clearly labeled with their exact tier and source provenance).
  - **Reason:** Valid real-world queries where Scripture is literally silent (e.g., `"Mount St. Helens"`, `"AI"`) still deserve verified Tiers 2–4 provenance without falsely promoting lower tiers as Scripture, whereas direct contradictions of Scripture (e.g., `"Satan created the earth"`) must halt immediately at Tier 1.
- **Tier 4 (Frozen *Sola Scriptura* Cache) & Elimination of Tier 5:**
  - **Old:** Tier 4 described as "Trusted Live Domains" with a fallback labeled "Man's Opinion / Speculative" (previously coded as Tier 5).
  - **New:** Tier 4 is strictly **Frozen *Sola Scriptura* Cache** (9 vetted domains + 7 YouTube channels, staged, verified, SHA-256 locked, `0o444` read-only). The query layer reads local frozen cache only—never live web URLs. **There is no Tier 5:** anything outside Tiers 1–4 returns `tier: null`, `label: "beyond_vault_scope"`, and stops with: *"Not confirmed within Tiers 1–4. Scriptural Intelligence cannot verify this source; seek the consensus of man elsewhere."*
  - **Reason:** Live web domains can be silently edited or compromised, and secular archives (e.g., USGS, museums) belong only to triple-checked Tier 2 ingestion—never Tier 4.
- **Pre-Tier Resolution Layer (Section 5):**
  - **New:** Added a deterministic, audit-logged Pre-Tier Resolution Pipeline (Operator Parser, Query Mode preservation, Bidirectional Lexical/Archaic/Lemma Bridge, Disambiguated Entity Registry, and Modern-Concept/Pericope Mapping) running once before per-tier logic gates.

### What a later session must not do

- Do not start the vault or 365DBR over.
- Do not call the word-study panel S.I.
- Do not store a guessed Strong's number. Greek `strong_number` is not certified. There is no `strong_norm` column. The 2026-10-28 status lines that say otherwise are a withdrawn snapshot.
- Do not run the retired api.bible fetcher. KJV and LSV are the local eBible files.
- Do not use `What_We_Know.html` as a Tier 1 input. It remains an output benchmark.
- Do not add a Tier 5 or allow Tier 4 queries to read live web URLs.
- Do not let the owner or an agent rename a locked term without writing the old term, the new term, and the reason in this section. A redefinition that stays only in conversation is how bleed was lost.

## 1. The 4-Tier Hierarchy of Reality
Every query and claim processed by S.I. is evaluated through a strict descending filter (4 tiers only; no Tier 5):

1. **TIER 1: The Absolute (The 66 Books of Scripture)**
   * **Engine Core:** Original Hebrew (WLC) and Greek (Textus Receptus / GRCTR), supported by royalty-free literal English translations (KJV, LSV, YLT).
   * **Rule:** God cannot lie; His Word is the definition of reality. Any human claim contradicting Tier 1 is rejected (`contradicts_tier1` -> hard halt).
   * **Licensing Separation:** Non-commercial translations (e.g., LSB) and modern display translations (e.g., WEB) are flagged as `display_only` in the database so the core S.I. reasoning engine remains 100% commercially unencumbered and free of translator drift.
2. **TIER 2: Observable Reality (Physical Laws & Verified History)**
   * **Operational Science:** Repeatable, testable physical laws in the present strictly separated from uniformitarian historical speculation (`assumptions_flagged` exposes and refutes anti-biblical premises).
   * **Verified Archaeology/History:** Hard physical discoveries confirming Biblical history (e.g., Tel Dan Stele, Hezekiah/Isaiah bullae, Dead Sea Scrolls, Pilate Stone) triple-checked and locked in the local DB.
3. **TIER 3: Verified Wisdom (Vetted Apologetics & Models)**
   * **Sources:** Decades-tested *Sola Scriptura* creationist and apologetic works (metadata-only in static packs; strictly subordinate to Tier 1 and never posing as Tier 2).
4. **TIER 4: Frozen *Sola Scriptura* Cache (Vetted Domains & Channels)**
   * **Allowlist:** 9 vetted *Sola Scriptura* domains (`answersingenesis.org`, `answersresearchjournal.org`, `biblearchaeology.org`, `biblicalscienceinstitute.com`, `creation.com`, `creationresearch.org`, `crsq.creationresearch.org`, `gty.org`, `icr.org`) and 7 vetted YouTube channels (`@answersingenesis`, `@biblearchaeology`, `@biblicalscienceinstitute`, `@creationministries`, `@gracetoyou`, `@icrscience`, `@isgenesishistory`).
   * **Immutability:** Staged, verified, frozen as canonical local JSON (`0o444`), and SHA-256 locked in `tier4_cache_manifest.json`. Query layer reads frozen local cache only.
   * **Out of Scope (`beyond_vault_scope`):** Anything unconfirmed across Tiers 1–4 returns `tier: null` and directs the user to seek the consensus of man elsewhere.

## 2. The 4-Pillar Ecosystem & Immutable Compilation
Because God's Word never changes, S.I. turns the GoDaddy shared hosting freeze into a security advantage:
* **Pillar 1 — The Vault (Local Docker Postgres 16):** Air-gapped local workshop storing the relational database, SHA-256 row/table integrity hashes, and static export compilers. `serve_query_api.py` on `127.0.0.1:8765` is the local API (and serves `apps/si/`). It is not the S.I. API. See the locked contract.
* **Pillar 2 — `365DBR`:** The first application of this library. Daily reader (`index.html`, `bible.html`, `ws/`) consuming pre-compiled static JSON and Word Study shards from The Vault. Finishing the reader is not the same work as building the engine.
* **Pillar 3 — `What_We_Know.html`:** 40-point doctrinal framework used as an **output benchmark** (S.I. must independently prove/validate these 40 points from Tier 1; it is never used as a Tier 1 input).
* **Pillar 4 — `S.I.` Engine & Agent:** Deterministic 4-tier gate plus both logic layers (the 7 checks, and bleed) sitting over The Vault. An outside language model, if one is ever used, is a parser only and is not a source. See the locked contract for the word LLM.

## 3. Tier 1 Data Sources & 4-Gate Zero-Corruption Verification
* **Local Raw USX Baseline (`apps/365DBR/RAW/`):**
  * `HEB_WLC` (UBS Westminster Leningrad Codex)
  * `GRCTR` (eBible Greek Textus Receptus — Elzevir/Scrivener/Stephanus)
  * `WEB` (eBible World English Bible — filtered strictly to the 66 canonical books in `bible_common.BIBLE_DATA`, rejecting all Apocrypha/Deuterocanon files)
* **Open-Source Linguistic Augmentation ($0, CC-BY 4.0 / Public Domain):**
  * `STEPBible-Data` (`TAHOT` Hebrew OT & `TAGNT` Greek TR NT) + `OpenScriptures/morphhb` supply Strong's tags, root lemmas, Robinson morphology, and KJV English word-level alignment. A stored number remains a source tag. It is not certified until one linked row's letters match the word and the tag is the same written tag. See `db/query/verify.py` and the locked contract.
* **4-Gate Verification Before DB Commit:**
  1. **Canonical Inventory Match:** Must match the 66 books and verse inventory of `BIBLE_DATA` (zero Critical Text omissions).
  2. **Surface Character Diff:** Strip cantillation/punctuation in memory and verify 100% word-for-word match between external tagged tokens and official `RAW/` USX + existing Postgres text.
  3. **Tag Completeness:** 100% valid `Hxxxx`/`Gxxxx` and morphology codes on substantive words. This is the standard for a future commit. The loaded Greek `strong_number` column has not passed it.
  4. **Cryptographic Lock:** Compute and store `SHA-256` hashes per verse and translation.

## 4. Tier 1 Deterministic Retrieval, Scoring & Context Validation
Every prompt is evaluated through a deterministic PostgreSQL cascade before any AI summary:
1. **4-Pass Retrieval Cascade:**
   * *Pass 1:* Exact phrase + Original Lemma sequence match (`phraseto_tsquery` + `original_tokens`).
   * *Pass 2:* Pericope-bounded `AND` (co-occurrence within the same literary unit, not just single BCV).
   * *Pass 3:* Cross-Testament Bridge. Level 1A explicit OT/NT quotes only (`cross_references.source = 'vault-level-1a'`, `ref_type = 'explicit_quote'`). Level 1B (LXX/root equivalents) and TSK-1834 are Tier 3 study aids, outside this pass. TSK-1834 stays in `tier2_external_cross_references` (legacy table name preserved). A Tier 1 query does not join that table.
   * *Pass 4:* Weighted Boolean `OR` fallback. Built 2026-12-29 and bleed-gated. Runs only when Passes 1–3 return no hits. See the 2026-12-29 terminology lock. It is not a grey match. The Tier 1 retrieval cascade is complete.
2. **Hermeneutical & Context Validators (`annotations` metadata):**
   * **Speaker Authority Tier:** `1.0` (God, Jesus, Holy Spirit, inspired Prophet/Apostle doctrine) vs. `0.5` (descriptive human speech) vs. `0.0 / WARNING` (Satan, demons, Job's friends, scoffers — *never cited as doctrinal truth*).
   * **Genre & Speech Mode:** Distinguishes Prescriptive Command/Doctrine from Descriptive Narrative (recording human sin without approving it), Poetry/Metaphor/Anthropomorphism, and Apocalyptic Symbolism.
   * **Covenant & Audience Scope:** Distinguishes Universal Moral Law (`EXO.20`) and New Covenant commands from temporary/fulfilled Mosaic Civil/Ceremonial laws or one-time historical commands.
   * **Grammatical Polarity & Coreference:** Preserves Hebrew/Greek negation (`lo`/`ou`/`me`) and conditional (`if`/`ean`) particles, and resolves pericope pronouns to their antecedent subjects.
   * **Mandatory Pericope Expansion:** Always retrieves the surrounding literary unit (±3 verses minimum) to prevent proof-texting out of context.

## 5. Pre-Tier Resolution Pipeline & Logic Layer Roadmap
Runs **once up front** on every raw query with a transparent audit trail before per-tier logic gates execute:
1. **Advanced Search Operator Parser (`db/query/parser.py`):**
   * **Standard:** `"exact phrase"`, `+required`, `-exclude`, `OR` / `|`, `(...)` grouping, `site:domain`.
   * **Scripture:** `book:mat|Matthew|mat-john` (`-` inside `book:` = range, not NOT), `t:1` (OT), `t:2` (NT), `ref:gen.1.1-5`.
   * **S.I.-Native:** `tier:1-4`, `speaker:jesus` / `-speaker:satan`, `strongs:H1254` / `lemma:G26`, `org:icr`, `type:archaeology|youtube`, `assumption:` / `-assumption:`.
2. **Intent & Query Mode Preservation:** Classifies `query_mode` (`question`, `assertion`, `lookup`) and preserves `question_frame` (`is`, `did`, `who`, `what`, `when`, `where`, `how`, `why`, `?`).
3. **Bidirectional Lexical & Original-Lemma Bridge (Data-Driven TSVs):**
   * Abbreviations (`Mt.` <-> `Mount`, `St.` <-> `Saint`), Archaic-to-Modern English (`thee/thou/saith/wot/prevent` <-> modern English), modern single-word equivalents (`porn` <-> `lust`, `depression` <-> `downcast`/`sorrow`), and Hebrew/Greek lemma anchors (respecting Section 3 certification rules).
4. **Disambiguated Entity Registry (Data-Driven, Context-Scoped):**
   * Scripture-anchored aliases (`Abram`/`Abraham`, `Jacob`/`Israel`, `Saul`/`Paul`, `Simon`/`Peter`/`Cephas`, `Satan`/`Devil`/`Dragon`/`Beelzebub`/`Lucifer`), homonym/testament collision guards (OT King Saul vs. NT Apostle Paul; `Mary`, `John`, `James`, `Judas`, `Herod`, `Pharaoh`), places (`Sinai`/`Horeb`, `Jerusalem`/`Zion`), divine titles, and biblical measures/time.
5. **Modern-Concept, Pericope & Secular-Premise Mapping:**
   * Indexes `literary_units` for story/parable recall; routes modern inventions (e.g., Internet, AI) by logging literal silence while applying Tier 1 biblical principles + vetted Tiers 3–4; refutes secular labels (e.g., *"Bronze Age"*) directly from Tier 1 (e.g., Gen 4:22) and their flagged assumptions.

## Logic Layer Implementation Status (Milestones A–D.1 Complete)

**Status:** Complete & Verified (2027-01-01) — All S.I. test and Vault integrity gates passing (`ruff check` and `basedpyright` clean).

### Completed Milestones
* **Milestone A — Core Flow & Operator Parser**
  * Implemented `db/query/parser.py` supporting explicit search operators (`book:`, `+`, `-`, `"quoted phrases"`, `t:1`, `t:2`).
  * Locked core evaluation flow: **Tier 1 Refutation** (`contradicts_tier1`) triggers a hard halt (Tiers 2–4 returned empty `[]`); **Tier 1 Silence** (`tier1_silent`) logs silence, blocks bleed (`bleed_blocked = True`), and proceeds to lower tiers with explicit tier/source provenance.
* **Milestone B — Lexical Bridge & Entity Disambiguation**
  * Added `db/data/tier1_archaic_modern.tsv`, `db/data/tier1_entities.tsv`, and `db/query/lexical.py`.
  * Bridges archaic KJV/literal terminology to modern query terms and disambiguates homonymous biblical entities (e.g., OT King Saul vs. NT Apostle Paul).
* **Milestone C — Concept Routing, Parable Recall & Secular-Premise Refutation**
  * Added `db/data/tier1_concepts_and_principles.tsv`, `db/data/tier1_secular_premises.tsv`, and `db/query/concepts.py`.
  * Routes modern concepts absent from Scripture (e.g., `"internet"`, `"ai"`) with `literal_term_silent = True` while anchoring to applicable Tier 1 principles, recalls full `literary_units` for parables (e.g., Matthew 25:1–13), and flags/refutes secular presuppositions (e.g., `"bronze age"`, `"uniformitarianism"`).
* **Milestone D & D.1 — Proposition Engine, Speaker Veracity & Search Hardening**
  * Added `db/data/tier1_propositions.tsv`, `db/query/propositions.py`, and `db/scripts/test_si_propositions_and_veracity.py`.
  * Evaluates `(subject, predicate, object, negated)` tuples against `tier1_propositions.tsv`: false assertions (e.g., origins/evolution, deep-time assertions, denial of creation, serpent's lie) hard-halt at Tier 1; questions (e.g., `"Did Satan create the earth?"`, `"Is there anyone who has never sinned?"`) return authoritative Tier 1 answers—including the sinless exception of Jesus Christ (`HEB.4.15`, `2CO.5.21`, `1PE.2.22`, `1JN.3.5`)—without falsely accusing the user.
  * Wired `db/query/veracity.py` speaker guardrails across `engine.py` and `seven_checks.py`: refuted speaker quotes (e.g., Serpent in `GEN.3.4`) are explicitly badged (`"The result means the word is written. It does not mean God said it."`) and never marked `supported_by_tier1`.
  * Hardened `db/query/search.py` to strictly enforce `+term` and `"quoted phrase"` requirements and strip weak-verb stopword bleed (`began`, `came`, `went`, `how`, etc.) from Pass 4 matching.

## Production Status Update

### Current Vault Status (2026-12-31)
- **Live Vault Counts (`/api/v1/health`):** `tier1_verses`: `31,305`; `tier2_observable_reality`: `1,468`; `tier3_verified_wisdom`: `8,725`; `tier4_cached_sources`: `2` (frozen `0o444`, SHA-256 locked).
- **Migrations & Gates:** Migrations through `017_tier4_cached_sources.sql` applied on `mt_sinai_365dbr`; 18+ deterministic verification gates active; local read-only workbench served at `apps/si/` (`http://127.0.0.1:8765/`).

### Historical Record (2026-10-28 — Stages 1–3 Complete, Withdrawn Notes Preserved)
- **Authoritative Database (`mt_sinai_365dbr`):**
  - `verses`: `31,102` canonical rows (`LUK.17.37`, `ACT.15.41`, `ACT.24.27` restored; bogus `REV.12.18` removed).
  - `verse_translations`: `155,510` rows (`LSB`, `LSV`, `KJV`, `WEB`, `YLT` x `31,102`) with SHA-256 verification (`text_sha256`).
  - `original_tokens`: `439,531` rows (`299,420` Hebrew WLC + `140,111` Greek TR) with 100% normalized Strong's (`strong_norm`). **Withdrawn 2026-11-16:** there is no `strong_norm` column. Greek `strong_number` is not certified. Later loads changed the row counts. See `docs/365DBR/Handoff-Next-Session.md`.
  - `strongs_lexicon`: `22,716` entries (`11,681` Hebrew `TBESH` + `11,035` Greek `TBESG`), 100% token join coverage. **Withdrawn 2026-11-16:** "100% token join" is not a certification of Greek numbers.
  - `verse_alignments`: `31,102` rows; `data_sources`: `7` registered corpora; `schema_migrations`: `001` through `007` applied.
  - Views: `v_interlinear_tokens` and `v_daily_reading_verses`.
- **GoDaddy Static Hosting & S.I. Architecture Alignment:**
  - GoDaddy static hosting is **not** a blocker for S.I. development. The local PostgreSQL database serves as the Tier-1 S.I. Master Spine and compiles deterministic static JSON packs (`apps/365DBR/data/<MMDD>/canonical_map.json` and `apps/365DBR/ws/{verse,strong}/*.json`) for $0 static hosting while Tier-1/2/3/4 S.I. engineering proceeds locally.
- **Monthly `api.bible` Refresh Workflow:** **Withdrawn.** Do not run `apps/365DBR/reference/retired-api-bible/`. KJV and LSV are the local eBible files. The older sentence is kept so it is not revived by mistake: rather than overwriting `canonical_map.json` from scratch with the legacy `fetch_readings.py -> inject_lsb.py -> compile_site.py` chain, monthly `api.bible` refreshes were once described as updating cached translations in Postgres. That workflow is not the plan.
