-- 1.26.0 (DEC-175, CR-10): capital changes are dated events, not an overwritten value.
-- Before: pf_accounts.starting_capital was replaced in place, so a change rewrote how every earlier equity point read
-- (1.24.1: lowering paper capital read as a 98.99% drawdown and paused seven strategies). Now each change is a row:
--   INITIAL     the first capital of the account
--   RESET       start the book again at this amount (the drawdown peak restarts here; earlier equity is history)
--   DEPOSIT     money added (capital rises; the peak rises by the same amount, so a deposit is never a "gain")
--   WITHDRAWAL  money taken out (capital falls; the peak falls by the same amount, so a withdrawal is never a "loss")
-- pf_accounts.starting_capital stays the current capital (every reader keeps working); the events are its history.
CREATE TABLE IF NOT EXISTS pf_capital_events (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id    UUID NOT NULL REFERENCES cfg_accounts(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('INITIAL', 'RESET', 'DEPOSIT', 'WITHDRAWAL')),
    amount        NUMERIC(38, 2) NOT NULL CHECK (amount > 0),
    capital_after NUMERIC(38, 2) NOT NULL CHECK (capital_after > 0),
    currency      TEXT NOT NULL,
    effective_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason        TEXT NOT NULL,
    created_by    TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pf_capital_events_account ON pf_capital_events(account_id, effective_at);

-- Insert-only: a capital event is corrected by a new event, never edited or deleted (account deletion cascades).
CREATE OR REPLACE FUNCTION pf_capital_events_insert_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'pf_capital_events is insert-only: record a new event instead';
END $$;
DROP TRIGGER IF EXISTS pf_capital_events_no_update ON pf_capital_events;
CREATE TRIGGER pf_capital_events_no_update BEFORE UPDATE ON pf_capital_events
    FOR EACH ROW EXECUTE FUNCTION pf_capital_events_insert_only();

-- History for accounts that exist: their current capital as the first event (RESET at the last change when the
-- capital was changed after creation, as 1.24.1 already measured the peak from there).
INSERT INTO pf_capital_events(account_id, kind, amount, capital_after, currency, effective_at, reason, created_by)
SELECT a.account_id, CASE WHEN a.version > 1 THEN 'RESET' ELSE 'INITIAL' END, a.starting_capital, a.starting_capital,
       a.currency, a.updated_at, 'Recorded at upgrade to 1.25.x+ (capital before this was not kept as events)', a.updated_by
  FROM pf_accounts a
 WHERE NOT EXISTS (SELECT 1 FROM pf_capital_events e WHERE e.account_id = a.account_id);
