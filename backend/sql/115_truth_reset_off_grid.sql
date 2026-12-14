-- 1.40.7 (DEC-199): measurements taken on bars off their grid are not evidence.
-- Why: a year of broker H1 bars had been stored 45 minutes off (a broker clock mis-measured from an old tick) and sat
-- beside the correct backfill of the same period. The nightly research run of 13 Dec 2026 read both, so a bar already
-- held the next hour's prices: 13 EURUSD H1 formulas "validated" at t 28-56 (8 clean years gave at most 5.9). Research
-- and the cockpit now read only the series' own grid (intel.engine.on_grid). Every formula that was Validated or on
-- Watch goes back to Candidate until a research run on clean bars measures it again; each change is logged.
-- Production (a person's approval) is left as it is.
-- Must never: delete a cell, an event or a log row; touch Production.

INSERT INTO truth_status_log (cell_id, status_from, status_to, reason, actor)
SELECT id, status, 'CANDIDATE', 'reset: measured on bars off their grid (1.40.7); re-run research', 'migration-115'
FROM truth_cells WHERE status IN ('VALIDATED', 'WATCH');

UPDATE truth_cells SET status = 'CANDIDATE', status_reason = 'reset: measured on bars off their grid (1.40.7); re-run research'
WHERE status IN ('VALIDATED', 'WATCH');
