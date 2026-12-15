-- 1.40.9 (DEC-201): a plan is approvable only with the stop research measured and a positive expected result.
-- Why: the cockpit plan used the recent swing as its stop (up to 3 ATR) while the probabilities came from research at
-- the learned stop (about 0.9 ATR); on 15 Dec 2026 the EURUSD H1 watch offered a TAKE (TP1 55 %) whose own expected
-- result was -0.03 R a trade. Every cockpit decision still waiting for approval expires; the next bar makes a new one.
-- Must never: touch a decision that was placed, rejected or already closed; place or cancel an order.

UPDATE cockpit_decisions
SET state = 'EXPIRED', state_reason = 'expired by 1.40.9: the plan''s stop was not the one research measured; a new plan follows on the next bar',
    decided_by = 'migration-117', decided_at = now()
WHERE state = 'PENDING';
