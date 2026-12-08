-- 1.32.0 Strategy Studio completion (DEC-181): shadow runs beside the live run (champion / challenger), options structures
-- through the order engine with automatic entry and exit, F&O contract rolls, and the run origin. Nothing is dropped.

-- A SHADOW run records decisions and never orders; it may run a different version of the same strategy on the same
-- instrument, account and timeframe as the RUN it shadows. The one-run rule now applies to RUN rows only.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'RUN';
DO $$ BEGIN
  ALTER TABLE cfg_deployments ADD CONSTRAINT cfg_deployments_role_check CHECK (role IN ('RUN', 'SHADOW'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DROP INDEX IF EXISTS cfg_deployments_key;
CREATE UNIQUE INDEX IF NOT EXISTS cfg_deployments_key ON cfg_deployments (strategy_id, instrument_id, account_id, COALESCE(timeframe, '')) WHERE role = 'RUN';
CREATE UNIQUE INDEX IF NOT EXISTS cfg_deployments_shadow_key ON cfg_deployments (strategy_id, strategy_version_id, instrument_id, account_id, COALESCE(timeframe, ''))
    WHERE role = 'SHADOW';
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'STRATEGIES';   -- STRATEGIES, STUDIO, DESK, CHALLENGER, ROLL
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS rolled_from uuid REFERENCES cfg_deployments(id) ON DELETE SET NULL;

ALTER TABLE si_challengers ADD COLUMN IF NOT EXISTS shadow_deployment_id uuid REFERENCES cfg_deployments(id) ON DELETE SET NULL;

-- Options structures: MODEL fills (paper at the model price) or OMS (real order tickets: paper or broker accounts);
-- an optional trigger opens the structure when a run's target turns to a side and closes it when it turns away.
ALTER TABLE si_structure_runs ADD COLUMN IF NOT EXISTS execution text NOT NULL DEFAULT 'MODEL';
DO $$ BEGIN
  ALTER TABLE si_structure_runs ADD CONSTRAINT si_structure_runs_execution_check CHECK (execution IN ('MODEL', 'OMS'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
ALTER TABLE si_structure_runs ADD COLUMN IF NOT EXISTS account_id uuid REFERENCES cfg_accounts(id) ON DELETE SET NULL;
ALTER TABLE si_structure_runs ADD COLUMN IF NOT EXISTS trigger jsonb NOT NULL DEFAULT '{}';
ALTER TABLE si_structure_runs ADD COLUMN IF NOT EXISTS request jsonb NOT NULL DEFAULT '{}';
ALTER TABLE si_structure_runs DROP CONSTRAINT IF EXISTS si_structure_runs_status_check;
ALTER TABLE si_structure_runs ADD CONSTRAINT si_structure_runs_status_check CHECK (status IN ('PLANNED', 'ARMED', 'OPENING', 'OPEN', 'HALTED', 'CLOSED'));
ALTER TABLE si_structure_runs DROP CONSTRAINT IF EXISTS si_structure_runs_mode_check;
ALTER TABLE si_structure_runs ADD CONSTRAINT si_structure_runs_mode_check CHECK (mode IN ('PAPER', 'LIVE'));
