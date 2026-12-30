-- Tier 2 Observable Reality: corroborative archaeology, manuscripts,
-- historical records, and operational science.
-- This table is not tier2_statement_veracity. It does not override Tier 1.
-- A row may be shown only as labeled corroboration beside a Tier 1 result
-- that has spoken. Silence does not promote it into a Scriptural answer.

CREATE TABLE IF NOT EXISTS tier2_observable_reality (
    id                  SERIAL PRIMARY KEY,
    slug                TEXT NOT NULL UNIQUE,
    category            TEXT NOT NULL,
    title               TEXT NOT NULL,
    summary             TEXT NOT NULL,
    date_discovered     TEXT,
    historical_period   TEXT,
    location            TEXT,
    primary_source      TEXT NOT NULL,
    corroborated_verses TEXT[] NOT NULL DEFAULT '{}',
    verification_status TEXT NOT NULL DEFAULT 'verified',
    content_sha256      CHAR(64) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT tier2_observable_reality_slug_check
        CHECK (slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'),
    CONSTRAINT tier2_observable_reality_category_check
        CHECK (category IN ('archaeology', 'manuscript', 'historical_record', 'observational_science')),
    CONSTRAINT tier2_observable_reality_text_check
        CHECK (
            length(btrim(title)) > 0
            AND length(btrim(summary)) > 0
            AND length(btrim(primary_source)) > 0
        ),
    CONSTRAINT tier2_observable_reality_status_check
        CHECK (verification_status IN ('verified', 'disputed', 'retired')),
    CONSTRAINT tier2_observable_reality_sha_check
        CHECK (content_sha256 ~ '^[0-9a-f]{64}$')
);

COMMENT ON TABLE tier2_observable_reality IS
    'Tier 2 Observable Reality. Corroborative only. Never a Tier 1 answer, and never used when Tier 1 is silent. Not tier2_statement_veracity.';

CREATE INDEX IF NOT EXISTS idx_tier2_observable_reality_fts
    ON tier2_observable_reality
    USING GIN (to_tsvector('english', title || ' ' || summary));

CREATE INDEX IF NOT EXISTS idx_tier2_observable_reality_verses
    ON tier2_observable_reality
    USING GIN (corroborated_verses);

INSERT INTO schema_migrations (version) VALUES ('014_tier2_observable_reality')
ON CONFLICT DO NOTHING;
