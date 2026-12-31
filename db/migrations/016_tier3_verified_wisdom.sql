-- Tier 3 Verified Wisdom: metadata for already-triaged commentary.
-- Store title, author, date, source, url, summary_meta, topic tags, and
-- verse ids only. Do not store an article body.
-- This table is subordinate to Tier 1 and to tier2_observable_reality.
-- It does not override Scripture. Bleed blocks it when Tier 1 is silent
-- and when a Tier 3 claim is presented as a Tier 1 answer.

CREATE TABLE IF NOT EXISTS tier3_verified_wisdom (
    id                  SERIAL PRIMARY KEY,
    slug                TEXT NOT NULL UNIQUE,
    source_org          TEXT NOT NULL,
    title               TEXT NOT NULL,
    author              TEXT,
    publish_date        TEXT,
    url                 TEXT NOT NULL UNIQUE,
    summary_meta        TEXT NOT NULL,
    topic_tags          TEXT[] NOT NULL DEFAULT '{}',
    referenced_verses   TEXT[] NOT NULL DEFAULT '{}',
    verification_status TEXT NOT NULL DEFAULT 'triaged',
    content_sha256      TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT tier3_verified_wisdom_slug_check
        CHECK (slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'),
    CONSTRAINT tier3_verified_wisdom_source_org_check
        CHECK (source_org IN ('AiG', 'ARJ', 'CRSQ', 'ICR')),
    CONSTRAINT tier3_verified_wisdom_status_check
        CHECK (verification_status IN ('triaged', 'verified', 'disputed', 'retired')),
    CONSTRAINT tier3_verified_wisdom_sha_check
        CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT tier3_verified_wisdom_text_check
        CHECK (
            length(btrim(title)) > 0
            AND length(title) <= 300
            AND length(btrim(summary_meta)) > 0
            AND length(summary_meta) <= 500
            AND url ~ '^https://[^[:space:]]+$'
            AND (author IS NULL OR (length(btrim(author)) > 0 AND length(author) <= 200))
            AND (publish_date IS NULL OR (length(btrim(publish_date)) > 0 AND length(publish_date) <= 80))
        )
);

COMMENT ON TABLE tier3_verified_wisdom IS
    'Tier 3 Verified Wisdom. Metadata only. Subordinate to Tier 1 and Tier 2. Never a Tier 1 answer. Blocked when Tier 1 is silent.';

CREATE INDEX IF NOT EXISTS idx_tier3_verified_wisdom_topic_tags
    ON tier3_verified_wisdom
    USING GIN (topic_tags);

CREATE INDEX IF NOT EXISTS idx_tier3_verified_wisdom_verses
    ON tier3_verified_wisdom
    USING GIN (referenced_verses);

CREATE INDEX IF NOT EXISTS idx_tier3_verified_wisdom_fts
    ON tier3_verified_wisdom
    USING GIN (to_tsvector('english', title || ' ' || summary_meta));

INSERT INTO schema_migrations (version) VALUES ('016_tier3_verified_wisdom')
ON CONFLICT DO NOTHING;
