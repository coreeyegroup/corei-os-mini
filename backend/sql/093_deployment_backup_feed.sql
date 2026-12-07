-- 1.26.0 (DEC-175, CR-22, WS-9): a running deployment can follow a backup price feed.
-- backup_data_mapping_id: a second symbol mapping (another connection or broker) for the same instrument; when the
-- primary's latest price is older than failover_after_seconds (default 180) and the backup's is fresh, the deployment
-- reads the backup. It switches back automatically when the primary is fresh again. Every read shows which feed is in
-- use (DATA_ON_BACKUP advisory). Orders still go to the deployment's own account: only prices move.
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS backup_data_mapping_id UUID REFERENCES cfg_symbol_mappings(id) ON DELETE SET NULL;
ALTER TABLE cfg_deployments ADD COLUMN IF NOT EXISTS failover_after_seconds INTEGER
    CHECK (failover_after_seconds IS NULL OR failover_after_seconds BETWEEN 30 AND 86400);
