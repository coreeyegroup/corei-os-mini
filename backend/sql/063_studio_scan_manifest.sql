ALTER TABLE studio_scan_runs ADD COLUMN IF NOT EXISTS manifest JSONB;

CREATE TABLE IF NOT EXISTS studio_scan_inputs (
    run_id UUID NOT NULL REFERENCES studio_scan_runs(id) ON DELETE CASCADE,
    instrument TEXT NOT NULL,
    snapshot JSONB NOT NULL,
    PRIMARY KEY (run_id, instrument)
);

CREATE TABLE IF NOT EXISTS studio_scan_attempts (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES studio_scan_runs(id) ON DELETE CASCADE,
    instrument TEXT NOT NULL,
    strategy TEXT NOT NULL,
    detail JSONB NOT NULL,
    replaced_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS studio_scan_attempts_pair_idx ON studio_scan_attempts (run_id, instrument, strategy, id);
