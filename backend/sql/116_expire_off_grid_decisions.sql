-- 1.40.8 (DEC-200): plans made on bars off the market's clock are not approvable.
-- Why: in 1.40.7 the live cockpit picked its H1 grid by count, and in the newest 3 000 EURUSD H1 bars the copy stored
-- 45 minutes off outnumbered the correct one; the watch's plans (entry, SL, TP1, TP2) were computed on it. Every
-- cockpit decision still waiting for approval expires; the next closed bar makes a new one on the right grid.
-- Must never: touch a decision that was placed, rejected or already closed; place or cancel an order.

UPDATE cockpit_decisions
SET state = 'EXPIRED', state_reason = 'expired by 1.40.8: computed on bars off the market''s clock; a new plan follows on the next bar',
    decided_by = 'migration-116', decided_at = now()
WHERE state = 'PENDING';
