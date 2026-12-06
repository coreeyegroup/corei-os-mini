-- 1.18.0 (DEC-165): intelligence validation and stages (S-4.8); bar imports with lineage (S-4.7).
-- intel_validations: one validation run — which intelligence (SIGNAL, OPTIONS, MARKET, EXECUTION) and subject (e.g. a
--   signal definition code, an underlying), on which data (fingerprint), its metrics and the stage the evidence supports.
-- intel_stages: the stage each subject is used at: SHADOW (recorded only), ADVISORY (shown with its measured
--   reliability), GATING (may block or size). Promotion needs a validation that supports it; demotion is always allowed.
-- md_imports + md_bars.import_id / source IMPORT: bars from a vendor file, with vendor, licence and file fingerprint;
--   they fill gaps only (collected and broker bars are never overwritten).
CREATE TABLE IF NOT EXISTS intel_validations (
    id           UUID PRIMARY KEY,
    intelligence TEXT NOT NULL CHECK (intelligence IN ('SIGNAL', 'OPTIONS', 'MARKET', 'EXECUTION')),
    subject      TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 80),
    account_id   UUID,
    broker_symbol TEXT,
    timeframe    TEXT,
    range_from   TIMESTAMPTZ,
    range_to     TIMESTAMPTZ,
    horizon_bars INTEGER,
    data_hash    TEXT,
    metrics      JSONB NOT NULL,
    created_by   TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS intel_validations_subject ON intel_validations (intelligence, subject, created_at DESC);

CREATE TABLE IF NOT EXISTS intel_stages (
    intelligence  TEXT NOT NULL CHECK (intelligence IN ('SIGNAL', 'OPTIONS', 'MARKET', 'EXECUTION')),
    subject       TEXT NOT NULL,
    stage         TEXT NOT NULL DEFAULT 'SHADOW' CHECK (stage IN ('SHADOW', 'ADVISORY', 'GATING')),
    validation_id UUID REFERENCES intel_validations(id),
    set_by        TEXT NOT NULL,
    reason        TEXT NOT NULL DEFAULT '',
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    version       INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (intelligence, subject)
);

CREATE TABLE IF NOT EXISTS md_imports (
    id           UUID PRIMARY KEY,
    account_id   UUID NOT NULL REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    broker_symbol TEXT NOT NULL,
    timeframe    TEXT NOT NULL,
    vendor       TEXT NOT NULL CHECK (length(vendor) BETWEEN 1 AND 80),
    licence      TEXT NOT NULL CHECK (length(licence) BETWEEN 1 AND 300),
    file_sha256  TEXT NOT NULL,
    rows_in      INTEGER NOT NULL,
    rows_added   INTEGER NOT NULL,
    rows_skipped INTEGER NOT NULL,
    first_bar    TIMESTAMPTZ,
    last_bar     TIMESTAMPTZ,
    created_by   TEXT NOT NULL,
    reason       TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE md_bars ADD COLUMN IF NOT EXISTS import_id UUID REFERENCES md_imports(id) ON DELETE SET NULL;
ALTER TABLE md_bars DROP CONSTRAINT IF EXISTS md_bars_source_check;
ALTER TABLE md_bars ADD CONSTRAINT md_bars_source_check CHECK (source IN ('BUILT', 'BROKER', 'IMPORT'));

INSERT INTO cfg_policies (key, value, updated_by) VALUES
    ('validation_advisory_min', '200'::jsonb, 'system'),
    ('validation_gating_min', '1000'::jsonb, 'system')
ON CONFLICT (key) DO NOTHING;
