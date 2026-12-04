-- 1.0.0: the options intelligence's learning record. Every forecast the desk or the scheduler (shadow) makes is stored
-- with the exact features, regime, model version and chosen trade it used; its outcome is labelled later from the first
-- stored read at or after the horizon (market event time). Both tables are insert-only: a label is a new row, never an
-- edit of the signal. The signal report (Brier score, calibration, baselines, per regime) and the calibration that
-- replaces the prior are computed from these rows alone, so they can be recomputed exactly.
CREATE TABLE IF NOT EXISTS fno_signals (
    id UUID PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('DESK', 'SHADOW')),
    desk_id UUID,
    underlying TEXT NOT NULL,
    expiry DATE NOT NULL,
    snapshot_id UUID NOT NULL,
    taken_at TIMESTAMPTZ NOT NULL,                       -- the read's own time: the signal's market time
    horizon_min INTEGER NOT NULL CHECK (horizon_min BETWEEN 5 AND 375),
    spot NUMERIC NOT NULL,
    model TEXT NOT NULL,
    p_up_raw NUMERIC NOT NULL CHECK (p_up_raw BETWEEN 0 AND 1),
    p_up NUMERIC NOT NULL CHECK (p_up BETWEEN 0 AND 1),
    p_momentum NUMERIC NOT NULL CHECK (p_momentum BETWEEN 0 AND 1),
    regime TEXT NOT NULL,
    features JSONB NOT NULL,
    forecast JSONB NOT NULL,
    chosen JSONB,
    decision TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- one signal per read, horizon and desk (the scheduler's shadow has no desk)
CREATE UNIQUE INDEX IF NOT EXISTS fno_signals_once ON fno_signals (source, snapshot_id, horizon_min, COALESCE(desk_id, '00000000-0000-0000-0000-000000000000'::uuid));
CREATE INDEX IF NOT EXISTS fno_signals_open ON fno_signals (underlying, taken_at);

CREATE TABLE IF NOT EXISTS fno_signal_labels (
    signal_id UUID PRIMARY KEY REFERENCES fno_signals(id),
    label_snapshot_id UUID NOT NULL,
    label_taken_at TIMESTAMPTZ NOT NULL,
    spot_after NUMERIC NOT NULL,
    up BOOLEAN NOT NULL,
    move_pct NUMERIC NOT NULL,
    chosen_pnl_lot NUMERIC,                              -- the chosen trade's value change per lot at the label read (model prices), when one was chosen
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
