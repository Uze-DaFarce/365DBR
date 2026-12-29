-- Tier 1 Pass 3: Cross-Testament bridge.
-- public.cross_references stays Vault Level 1A / 1B only.
-- public.tier2_external_cross_references is a separate table for unverified
-- external lists (TSK-1834 and the like). Sola Scriptura reads must not join it
-- unless the caller opts in and labels those rows unverified_external.

ALTER TABLE cross_references
    ADD COLUMN IF NOT EXISTS citation_formula TEXT,
    ADD COLUMN IF NOT EXISTS sha256_lock TEXT;

ALTER TABLE cross_references
    ALTER COLUMN ref_type SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'cross_references_ref_type_check'
    ) THEN
        ALTER TABLE cross_references
            ADD CONSTRAINT cross_references_ref_type_check
            CHECK (ref_type IN ('explicit_quote', 'lxx_root_equivalent'));
    END IF;
END $$;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'cross_references_sha256_lock_check'
    ) THEN
        ALTER TABLE cross_references
            ADD CONSTRAINT cross_references_sha256_lock_check
            CHECK (sha256_lock IS NULL OR sha256_lock ~ '^[0-9a-f]{64}$');
    END IF;
END $$;

COMMENT ON COLUMN cross_references.citation_formula IS
    'Greek Textus Receptus citation marker that opened this Vault row, for example γέγραπται.';
COMMENT ON COLUMN cross_references.sha256_lock IS
    'SHA-256 of db/review/explicit-ot-nt-quotes.tsv for the snapshot that loaded this row.';

CREATE INDEX IF NOT EXISTS idx_cross_references_source_range
    ON cross_references (source_start, source_end);

CREATE INDEX IF NOT EXISTS idx_cross_references_target_range
    ON cross_references (target_start, target_end);

CREATE UNIQUE INDEX IF NOT EXISTS uq_cross_references_endpoints
    ON cross_references (source_start, source_end, target_start, target_end, ref_type);

CREATE TABLE IF NOT EXISTS tier2_external_cross_references (
    id               BIGSERIAL PRIMARY KEY,
    source_start     TEXT NOT NULL REFERENCES verses (id),
    source_end       TEXT NOT NULL REFERENCES verses (id),
    target_start     TEXT NOT NULL REFERENCES verses (id),
    target_end       TEXT NOT NULL REFERENCES verses (id),
    external_source  TEXT NOT NULL,
    votes_or_weight  INTEGER,
    CONSTRAINT tier2_external_cross_references_source_check
        CHECK (length(btrim(external_source)) > 0),
    CONSTRAINT tier2_external_cross_references_votes_check
        CHECK (votes_or_weight IS NULL OR votes_or_weight >= 0)
);

COMMENT ON TABLE tier2_external_cross_references IS
    'External unverified cross-references (TSK-1834 and other non-Vault lists). Not Tier 1. Do not join from a Sola Scriptura query unless the caller opts in and tags the rows unverified_external.';

CREATE INDEX IF NOT EXISTS idx_tier2_external_xref_source_range
    ON tier2_external_cross_references (source_start, source_end);

CREATE INDEX IF NOT EXISTS idx_tier2_external_xref_target_range
    ON tier2_external_cross_references (target_start, target_end);

CREATE UNIQUE INDEX IF NOT EXISTS uq_tier2_external_xref_endpoints
    ON tier2_external_cross_references (
        source_start,
        source_end,
        target_start,
        target_end,
        external_source
    );

INSERT INTO schema_migrations (version) VALUES ('013_cross_testament_bridge')
ON CONFLICT DO NOTHING;
