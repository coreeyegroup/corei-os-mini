-- 0.82.0: the desk decision log — every decision-engine and AI-analyst evaluation a desk makes (on a strategy entry at
-- run time, or on demand from the Decision board), with the evidence, the AI's answer and the outcome. Append-only: a
-- decision is evidence, never edited (the replay of an AI decision reads this row, it never asks the AI again).
CREATE TABLE IF NOT EXISTS tr_decisions (
    id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),   -- distinct per row within one transaction
    desk_id UUID,
    deployment_id UUID,
    signal_id UUID,
    instrument_id UUID,
    symbol TEXT NOT NULL,
    timeframe TEXT,
    bar_time TIMESTAMPTZ,                       -- the closed bar the evidence ends on (market event time)
    side TEXT CHECK (side IS NULL OR side IN ('BUY', 'SELL')),
    route TEXT NOT NULL,                        -- STRATEGY | ENGINE_CONFIRM | ENGINE_AND_AI
    ai_role TEXT NOT NULL,                      -- OFF | ADVISE | CONFIRM | VETO
    engine JSONB,                               -- decision, score, groups, agreement, holds, input fingerprint
    ai JSONB,                                   -- provider, model, packet hash, answer (or the failure), latency
    outcome TEXT NOT NULL CHECK (outcome IN ('PASS', 'HOLD', 'INFO')),
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    actor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tr_decisions_desk ON tr_decisions (desk_id, created_at DESC);
CREATE INDEX IF NOT EXISTS tr_decisions_signal ON tr_decisions (signal_id);

CREATE OR REPLACE FUNCTION tr_decisions_append_only() RETURNS trigger AS $tr_dec$
BEGIN
    RAISE EXCEPTION 'tr_decisions is append-only';
END;
$tr_dec$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS tr_decisions_no_change ON tr_decisions;
CREATE TRIGGER tr_decisions_no_change BEFORE UPDATE OR DELETE ON tr_decisions
    FOR EACH ROW EXECUTE FUNCTION tr_decisions_append_only();
