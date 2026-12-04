-- 1.2.0: a scheduled read can follow one exact listed expiry ("DATE:2026-12-08"), chosen from the exchange's dropdown,
-- as well as a rule (NEAREST, CURRENT_WEEK …). Exchange expiry dates are fixed; the desk lets the operator pick one.
DO $$
DECLARE c text;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint WHERE conrelid = 'oc_watch'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%expiry_rule%' LOOP
        EXECUTE format('ALTER TABLE oc_watch DROP CONSTRAINT %I', c);
    END LOOP;
END $$;
ALTER TABLE oc_watch ADD CONSTRAINT oc_watch_expiry_rule_check
    CHECK (expiry_rule ~ '^(NEAREST|CURRENT_WEEK|NEXT_WEEK|CURRENT_MONTH|NEXT_MONTH|MIN_DAYS:[0-9]{1,3}|DATE:[0-9]{4}-[0-9]{2}-[0-9]{2})$');
