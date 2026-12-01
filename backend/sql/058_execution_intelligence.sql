-- 0.78.0: execution-intelligence profiles — the recipe that fuses market, signal and strategy intelligence into one
-- execution decision (trading/execution_intel.py). Versioned and audited; archived, never deleted.
CREATE TABLE IF NOT EXISTS ei_profiles (
    id UUID PRIMARY KEY,
    code TEXT NOT NULL UNIQUE CHECK (code ~ '^[A-Z][A-Z0-9_]{1,39}$'),
    name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    profile JSONB NOT NULL,
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'ARCHIVED')),
    created_by TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
