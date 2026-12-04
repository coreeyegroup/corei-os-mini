-- 1.5.0 (DEC-149): who may trade which account, and the evidence register.
--
-- Trading accounts (C-24): a user with trade_account_scope set places, amends, cancels, releases and resolves orders
-- only on those accounts; NULL keeps platform-wide trading (the behaviour before 1.5.0). The order engine checks it in
-- the order's own transaction, so every path (ticket, basket, flatten, routing) is covered. Read-only Observers keep
-- their separate account_scope.
--
-- Evidence register (Phase 0 of the solution blueprint): every claim the platform relies on — a test run, a drill,
-- a DEMO run, a review — is recorded with what it covers (gap IDs), where the proof is, who verified it and until when
-- it counts. Rows are insert-only for the application: a mistaken row is withdrawn by a new row, never edited.
ALTER TABLE cfg_users ADD COLUMN IF NOT EXISTS trade_account_scope UUID[];

CREATE TABLE IF NOT EXISTS gov_evidence (
    id           UUID PRIMARY KEY,
    claim        TEXT NOT NULL CHECK (length(claim) BETWEEN 5 AND 500),
    gap_ids      TEXT[] NOT NULL DEFAULT '{}' CHECK (cardinality(gap_ids) <= 20),
    kind         TEXT NOT NULL CHECK (kind IN ('TEST', 'DRILL', 'DEMO_RUN', 'LIVE_RUN', 'REVIEW', 'SCREENSHOT', 'DOCUMENT')),
    environment  TEXT NOT NULL DEFAULT 'NONE' CHECK (environment IN ('NONE', 'PAPER', 'DEMO', 'LIVE')),
    artifact     TEXT NOT NULL DEFAULT '' CHECK (length(artifact) <= 1000),
    commit_sha   TEXT NOT NULL DEFAULT '' CHECK (commit_sha ~ '^([0-9a-f]{7,40})?$'),
    observed_on  DATE NOT NULL,
    valid_until  DATE,
    verified_by  TEXT NOT NULL,
    withdraws    UUID REFERENCES gov_evidence(id),
    note         TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 1000),
    recorded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_until IS NULL OR valid_until >= observed_on)
);
CREATE INDEX IF NOT EXISTS gov_evidence_gaps ON gov_evidence USING gin (gap_ids);

CREATE OR REPLACE FUNCTION gov_evidence_insert_only() RETURNS trigger AS $gov$
BEGIN
    RAISE EXCEPTION 'gov_evidence is insert-only: record a withdrawal instead';
END;
$gov$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS gov_evidence_insert_only ON gov_evidence;
CREATE TRIGGER gov_evidence_insert_only BEFORE UPDATE OR DELETE ON gov_evidence
    FOR EACH ROW EXECUTE FUNCTION gov_evidence_insert_only();
