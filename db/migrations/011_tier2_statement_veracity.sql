-- Tier 2 statement veracity for explicitly refuted speech.
-- Keyed to the locked Tier 1 speaker snapshot. This file does not write that
-- table or the demo annotations. The record stays inspired. The claim is not cited as God's.

CREATE TABLE IF NOT EXISTS tier2_statement_veracity (
    verse_id            TEXT NOT NULL,
    word_order          INTEGER NOT NULL,
    veracity_status     TEXT NOT NULL,
    refutation_verse_id TEXT NOT NULL,
    evidence            TEXT NOT NULL,
    tsv_sha256          TEXT NOT NULL,
    loaded_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (verse_id, word_order),
    CONSTRAINT tier2_statement_veracity_tier1_fkey
        FOREIGN KEY (verse_id, word_order)
        REFERENCES tier1_speaker_attributions (verse_id, word_order)
        ON DELETE RESTRICT,
    CONSTRAINT tier2_statement_veracity_status_check
        CHECK (veracity_status IN ('explicitly-refuted')),
    CONSTRAINT tier2_statement_veracity_refutation_check
        CHECK (length(trim(refutation_verse_id)) > 0),
    CONSTRAINT tier2_statement_veracity_evidence_check
        CHECK (length(trim(evidence)) > 0)
);

COMMENT ON TABLE tier2_statement_veracity IS
    'Explicitly refuted speech keyed to tier1_speaker_attributions. A missing row is not divine speech. The record stays inspired; the claim is not cited as God''s.';

CREATE OR REPLACE VIEW v_tier2_statement_veracity AS
SELECT
    t1.verse_id,
    t1.word_order,
    t1.marker_class,
    t1.speaker,
    t1.basis,
    t2.veracity_status,
    t2.refutation_verse_id,
    t2.evidence AS veracity_evidence,
    CASE
        WHEN t2.verse_id IS NOT NULL THEN 'explicitly-refuted'
        WHEN t1.basis NOT IN ('nested', 'carried', 'not-quotation', 'not-spoken')
         AND t1.speaker IN (
             'YHWH',
             'God',
             'Jesus',
             'the Lord',
             'the Lord Jesus',
             'the Son of God'
         )
            THEN 'divine-speech'
        ELSE 'unrated'
    END AS effective_veracity
FROM tier1_speaker_attributions AS t1
LEFT JOIN tier2_statement_veracity AS t2
    ON t2.verse_id = t1.verse_id
   AND t2.word_order = t1.word_order;

COMMENT ON VIEW v_tier2_statement_veracity IS
    'Read-only join. explicitly-refuted when Tier 2 has the key; divine-speech only for a direct divine speaker; otherwise unrated.';

INSERT INTO schema_migrations (version) VALUES ('011_tier2_statement_veracity')
ON CONFLICT DO NOTHING;
