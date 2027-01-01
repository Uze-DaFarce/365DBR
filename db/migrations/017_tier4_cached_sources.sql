-- Tier 4 cached sources: metadata for verified, frozen local snapshots.
-- The vault reads this table. It does not fetch the live URL at query time.
-- The snapshot body lives in db/data/tier4_cache/<slug>.json (mode 0444).
-- content_sha256 is the SHA-256 of the snapshot's normalized text.
-- The manifest SHA-256 locks the frozen file bytes.

CREATE TABLE IF NOT EXISTS tier4_cached_sources (
    id                  SERIAL PRIMARY KEY,
    slug                TEXT NOT NULL UNIQUE,
    source_type         TEXT NOT NULL,
    source_org          TEXT NOT NULL,
    url                 TEXT NOT NULL UNIQUE,
    canonical_source    TEXT NOT NULL,
    title               TEXT NOT NULL,
    caption_quality     TEXT NOT NULL DEFAULT 'n/a',
    verification_status TEXT NOT NULL DEFAULT 'verified',
    local_relpath       TEXT NOT NULL,
    content_sha256      TEXT NOT NULL,
    fetched_at          TIMESTAMPTZ NOT NULL,
    verified_at         TIMESTAMPTZ NOT NULL,
    summary_meta        TEXT NOT NULL,
    referenced_verses   TEXT[] NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT tier4_cached_sources_slug_check
        CHECK (slug ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'),
    CONSTRAINT tier4_cached_sources_source_type_check
        CHECK (source_type IN ('web_page', 'youtube_transcript')),
    CONSTRAINT tier4_cached_sources_caption_check
        CHECK (
            (source_type = 'web_page' AND caption_quality = 'n/a')
            OR (
                source_type = 'youtube_transcript'
                AND caption_quality IN ('manual_captions', 'auto_captions')
            )
        ),
    CONSTRAINT tier4_cached_sources_status_check
        CHECK (verification_status = 'verified'),
    CONSTRAINT tier4_cached_sources_sha_check
        CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT tier4_cached_sources_relpath_check
        CHECK (local_relpath = 'db/data/tier4_cache/' || slug || '.json'),
    CONSTRAINT tier4_cached_sources_text_check
        CHECK (
            length(btrim(source_org)) > 0
            AND length(source_org) <= 200
            AND length(btrim(canonical_source)) > 0
            AND length(canonical_source) <= 200
            AND canonical_source !~ '[[:space:]]'
            AND length(btrim(title)) > 0
            AND length(title) <= 300
            AND length(btrim(summary_meta)) > 0
            AND length(summary_meta) <= 500
            AND url ~ '^https://[^[:space:]]+$'
            AND length(url) <= 2000
        )
);

COMMENT ON TABLE tier4_cached_sources IS
    'Tier 4 frozen cache index. Verified rows only. The body is the read-only local snapshot. Query time does not fetch the live URL.';

CREATE INDEX IF NOT EXISTS idx_tier4_cached_sources_verses
    ON tier4_cached_sources
    USING GIN (referenced_verses);

CREATE INDEX IF NOT EXISTS idx_tier4_cached_sources_fts
    ON tier4_cached_sources
    USING GIN (to_tsvector('english', title || ' ' || summary_meta));

INSERT INTO schema_migrations (version) VALUES ('017_tier4_cached_sources')
ON CONFLICT DO NOTHING;
