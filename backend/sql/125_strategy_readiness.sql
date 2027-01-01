-- 125 · Release 1.49.0 (DEC-214) · Part 3C · Strategy readiness and promotion evidence.
-- Why: a stage gate read whatever record of the strategy came first: the latest backtest of any version (G2), the latest
-- robustness run (G3), the earliest Paper run of any version, account or timeframe, counted in calendar days and passed
-- with decay and health never measured (G4), the earliest Pilot run (G5), the latest approved version (G6). A stored
-- result did not say which version it had judged, so "0 of 7 gates passed" could not tell never evaluated from failed.
-- What (additive; no existing row loses a value, no column is dropped, no stored result is rewritten):
--   si_cases.candidate_version_id / paper_deployment_id
--                       the version a case is promoting and the Paper run named as its record, when a person names them.
--                       Empty = resolved by rule (stratintel.evidence) and shown with the rule that chose it.
--   si_gate_results.candidate_version_id / evidence
--                       which version a result judged and which records, thresholds and policy it read. Results stored
--                       before this release keep both empty and are shown as "candidate not recorded".
--   si_active_days      one row per run, version and day on which the strategy runtime evaluated at least one closed bar.
--                       Paused days and days without a bar have no row, so they are never counted as Paper or Pilot time.
--                       Days before this release are taken from the recorded runtime signals (source SIGNAL_HISTORY): a
--                       day on which the run evaluated bars and no signal changed is missing there, so the count can
--                       only be too low, never too high.
--   si_case_events      one new kind, CANDIDATE (naming the candidate version or the Paper run, with the reason).

ALTER TABLE si_cases ADD COLUMN IF NOT EXISTS candidate_version_id uuid REFERENCES cfg_strategy_versions(id) ON DELETE SET NULL;
ALTER TABLE si_cases ADD COLUMN IF NOT EXISTS paper_deployment_id  uuid REFERENCES cfg_deployments(id) ON DELETE SET NULL;

ALTER TABLE si_gate_results ADD COLUMN IF NOT EXISTS candidate_version_id uuid;
ALTER TABLE si_gate_results ADD COLUMN IF NOT EXISTS evidence jsonb NOT NULL DEFAULT '{}';

ALTER TABLE si_case_events DROP CONSTRAINT IF EXISTS si_case_events_kind_check;
ALTER TABLE si_case_events ADD CONSTRAINT si_case_events_kind_check
    CHECK (kind IN ('CREATED', 'STAGE', 'GATE', 'WAIVER', 'DECAY', 'HEALTH', 'PROPOSAL', 'APPROVAL', 'NOTE', 'COMPLIANCE', 'RETIRE',
                    'PORTFOLIO', 'CHALLENGER', 'REGIME', 'RESEARCH', 'CANDIDATE'));

CREATE TABLE IF NOT EXISTS si_active_days (
    deployment_id       uuid NOT NULL REFERENCES cfg_deployments(id) ON DELETE CASCADE,
    strategy_version_id uuid NOT NULL,
    day                 date NOT NULL,                      -- the UTC date of the closed bar (market time, not the machine clock)
    tenant_id           uuid NOT NULL REFERENCES org_tenants(id),
    bars                integer NOT NULL DEFAULT 0 CHECK (bars >= 0),
    first_bar           timestamptz,
    last_bar            timestamptz,
    source              text NOT NULL DEFAULT 'RUNTIME' CHECK (source IN ('RUNTIME', 'SIGNAL_HISTORY')),
    PRIMARY KEY (deployment_id, strategy_version_id, day)
);

DROP TRIGGER IF EXISTS corei_tenant_fill ON si_active_days;
CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON si_active_days FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill('deployment_id', 'cfg_deployments');
ALTER TABLE si_active_days ENABLE ROW LEVEL SECURITY;
ALTER TABLE si_active_days FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS corei_tenant ON si_active_days;
CREATE POLICY corei_tenant ON si_active_days USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id));

-- Days before this release, from the runtime signals already on record (one signal row per run and bar at most).
INSERT INTO si_active_days (deployment_id, strategy_version_id, day, tenant_id, bars, first_bar, last_bar, source)
SELECT s.deployment_id, s.strategy_version_id, (s.bar_time AT TIME ZONE 'UTC')::date, d.tenant_id, count(*), min(s.bar_time), max(s.bar_time),
       'SIGNAL_HISTORY'
FROM tr_signals s JOIN cfg_deployments d ON d.id = s.deployment_id
WHERE s.source = 'RUNTIME' AND s.strategy_version_id IS NOT NULL
GROUP BY 1, 2, 3, 4
ON CONFLICT DO NOTHING;
