-- Isolated Tier 1 speaker snapshot.
-- Source file: db/review/speaker-names.tsv (locked). Not the demo annotations table.
-- No foreign key to verses or annotations. Demo seeders do not write this table.

CREATE TABLE IF NOT EXISTS tier1_speaker_attributions (
    verse_id      TEXT NOT NULL,
    word_order    INT  NOT NULL,
    marker_class  TEXT NOT NULL,
    speaker       TEXT NOT NULL,
    basis         TEXT NOT NULL,
    evidence      TEXT NOT NULL,
    tsv_sha256    TEXT NOT NULL,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (verse_id, word_order),
    CONSTRAINT tier1_speaker_attributions_basis_check
        CHECK (basis IN (
            'explicit',
            'carried',
            'reply',
            'heading',
            'named',
            'nested',
            'not-quotation',
            'not-spoken'
        )),
    CONSTRAINT tier1_speaker_attributions_sha256_check
        CHECK (tsv_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE tier1_speaker_attributions IS
    'Locked Tier 1 speaker snapshot loaded from db/review/speaker-names.tsv. Isolated from annotations. The row means the word is written. It does not mean God said it.';

INSERT INTO schema_migrations (version) VALUES ('010_tier1_speaker_attributions')
ON CONFLICT DO NOTHING;
