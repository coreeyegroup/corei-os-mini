-- Older snapshots have unknown coverage. An empty list from a failed read is not an empty broker book.
ALTER TABLE pt_broker_snapshots ADD COLUMN IF NOT EXISTS evidence JSONB NOT NULL DEFAULT '{}'::jsonb;
