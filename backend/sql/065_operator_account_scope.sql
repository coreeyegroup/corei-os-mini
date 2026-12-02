-- NULL preserves existing platform-wide operators. An empty array grants no financial records.
ALTER TABLE cfg_users
    ADD COLUMN account_scope UUID[],
    ADD CONSTRAINT cfg_users_scoped_observers_only
        CHECK (account_scope IS NULL OR roles = ARRAY['OBSERVER']::TEXT[]);
