-- 1.27.0 (DEC-176, CR-19): three more end-to-end scenarios — drills that inject a fault on a Paper deployment.
-- PARTIAL_FILL (half fills, the rest is cancelled, the position is half and then closed), UNKNOWN_OUTCOME (an order's
-- outcome is lost: it is never re-sent, cannot be cancelled blind, a repeat of its intent is refused as a duplicate,
-- and an audited resolution settles it) and RESTART (a working order and its trail are read back after the runtime's
-- state is dropped; replaying its intent creates no second order). Broker tracks keep FLOW and RISK_REFUSAL.
ALTER TABLE tr_e2e_runs DROP CONSTRAINT IF EXISTS tr_e2e_runs_scenario_check;
ALTER TABLE tr_e2e_runs ADD CONSTRAINT tr_e2e_runs_scenario_check
    CHECK (scenario IN ('FLOW', 'RISK_REFUSAL', 'PARTIAL_FILL', 'UNKNOWN_OUTCOME', 'RESTART'));
