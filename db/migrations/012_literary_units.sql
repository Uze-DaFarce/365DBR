-- Tier 1 literary units: deterministic pericope boundaries.
-- books.code is the primary key. The books table has no integer id,
-- so literary_units.book_code references books(code).
-- An inline pe or samekh keeps that verse in every unit it touches.

CREATE TABLE IF NOT EXISTS literary_units (
    unit_id          TEXT PRIMARY KEY,
    book_code        TEXT NOT NULL REFERENCES books (code),
    unit_index       INTEGER NOT NULL,
    start_verse_id   TEXT NOT NULL REFERENCES verses (id),
    end_verse_id     TEXT NOT NULL REFERENCES verses (id),
    primary_source   TEXT NOT NULL,
    crosses_chapter  BOOLEAN NOT NULL,
    kjv_confirmed    BOOLEAN NOT NULL,
    metadata         JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT literary_units_unit_index_check CHECK (unit_index >= 1),
    CONSTRAINT literary_units_source_check CHECK (
        primary_source IN (
            'wlc_masoretic',
            'grctr_usx',
            'kjv_usfm_stanza',
            'kjv_usfm_p'
        )
    ),
    CONSTRAINT literary_units_book_index_unique UNIQUE (book_code, unit_index)
);

COMMENT ON TABLE literary_units IS
    'Deterministic Tier 1 literary-unit boundaries. Inline pe/samekh verses stay in each unit they touch.';

CREATE TABLE IF NOT EXISTS literary_unit_verses (
    unit_id  TEXT NOT NULL REFERENCES literary_units (unit_id) ON DELETE CASCADE,
    verse_id TEXT NOT NULL REFERENCES verses (id),
    PRIMARY KEY (unit_id, verse_id)
);

CREATE INDEX IF NOT EXISTS literary_unit_verses_verse_id_idx
    ON literary_unit_verses (verse_id);

COMMENT ON TABLE literary_unit_verses IS
    'Membership of each literary unit. One verse may belong to more than one unit when an inline pe or samekh splits it.';

INSERT INTO schema_migrations (version) VALUES ('012_literary_units')
ON CONFLICT DO NOTHING;
