-- Tier 2 Observable Reality: assumptions a row depends on.
-- Empty means the row does not flag a modeling assumption.
-- This does not change tier2_statement_veracity or any Tier 1 table.
-- A flagged row remains corroboration only. It is not a Tier 1 answer.

ALTER TABLE tier2_observable_reality
    ADD COLUMN IF NOT EXISTS assumptions_flagged TEXT[] NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_tier2_observable_reality_assumptions
    ON tier2_observable_reality
    USING GIN (assumptions_flagged);

COMMENT ON COLUMN tier2_observable_reality.assumptions_flagged IS
    'Modeling assumptions this corroboration depends on. Empty for a row that does not flag one. Not a Tier 1 claim.';

INSERT INTO schema_migrations (version) VALUES ('015_tier2_assumptions_flagged')
ON CONFLICT DO NOTHING;
