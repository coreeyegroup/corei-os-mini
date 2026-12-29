-- 124 · Release 1.48.0 (DEC-213) · Part 3 · Protection, order evidence and access.
-- Why: two entries of one plan shared one paper position that kept the first entry's levels, so the paper worker closed
-- the whole position at the first target (EX-04); TP1 was inferred from a bar and the remaining stop was never moved
-- (EX-02); an Unknown order could be closed by hand with a reason and no broker evidence (EX-06); a member limited to
-- named accounts received the organisation's whole lists and totals (AC-01).
-- What (additive; no existing row loses a value, no column is dropped):
--   oms_protection_legs       one row per order that opened or added to a position with a stop or a target: what is left
--                             of it and its own levels. The paper worker closes legs, not whole positions.
--   oms_protection_leg_fills  append-only: every fill that opened or reduced a leg, with the reason of an exit.
--   cockpit_protection_steps  one row per plan, step and remaining leg: the stop moved after a confirmed TP1 fill, or the
--                             visible manual outcome when it could not be moved from here. UNIQUE = at most once.
--   cockpit_decision_events   new events for the above.
--   oms_order_resolutions     append-only: how an Unknown order or amendment was closed by a person: the broker
--                             observation (deal, ticket, source) or the stated reason none exists.
--   corei_account_visible     row visibility by account for a member whose grants name accounts (setting corei.accounts,
--                             empty = every account of the organisation), as a RESTRICTIVE policy beside the organisation
--                             policy on every table that has an account_id and row-level security.

-- ---------- legs ----------
CREATE TABLE IF NOT EXISTS oms_protection_legs (
    id            uuid PRIMARY KEY,
    tenant_id     uuid NOT NULL REFERENCES org_tenants(id),
    account_id    uuid NOT NULL REFERENCES cfg_accounts(id),
    instrument_id uuid NOT NULL,
    deployment_id uuid,
    mode          text NOT NULL CHECK (mode IN ('PAPER', 'BROKER')),
    order_id      uuid NOT NULL UNIQUE REFERENCES oms_orders(id) ON DELETE RESTRICT,
    side          text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    quantity      numeric(38, 12) NOT NULL CHECK (quantity > 0),
    remaining     numeric(38, 12) NOT NULL CHECK (remaining >= 0),
    entry_price   numeric(38, 12) NOT NULL CHECK (entry_price > 0),
    stop_loss     numeric(38, 12),
    take_profit   numeric(38, 12),
    opened_at     timestamptz NOT NULL,
    closed_at     timestamptz,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (remaining <= quantity)
);
CREATE INDEX IF NOT EXISTS oms_protection_legs_open ON oms_protection_legs (account_id, instrument_id, mode) WHERE remaining > 0;

CREATE TABLE IF NOT EXISTS oms_protection_leg_fills (
    id        bigserial PRIMARY KEY,
    leg_id    uuid NOT NULL REFERENCES oms_protection_legs(id) ON DELETE RESTRICT,
    fill_id   uuid NOT NULL REFERENCES oms_fills(id) ON DELETE RESTRICT,
    order_id  uuid NOT NULL REFERENCES oms_orders(id) ON DELETE RESTRICT,
    kind      text NOT NULL CHECK (kind IN ('OPEN', 'EXIT')),
    reason    text NOT NULL CHECK (reason IN ('OPEN', 'TAKE_PROFIT', 'STOP_LOSS', 'BROKER', 'CLOSE')),
    linked    boolean NOT NULL DEFAULT false,   -- true: the fill's order named this leg; false: taken in order of opening
    quantity  numeric(38, 12) NOT NULL CHECK (quantity > 0),
    price     numeric(38, 12) NOT NULL CHECK (price > 0),
    at        timestamptz NOT NULL,
    tenant_id uuid NOT NULL REFERENCES org_tenants(id),
    UNIQUE (leg_id, fill_id)
);
CREATE INDEX IF NOT EXISTS oms_protection_leg_fills_leg ON oms_protection_leg_fills (leg_id, id);

-- ---------- the stop after TP1 ----------
CREATE TABLE IF NOT EXISTS cockpit_protection_steps (
    id           uuid PRIMARY KEY,
    decision_id  uuid NOT NULL REFERENCES cockpit_decisions(id) ON DELETE RESTRICT,
    step         text NOT NULL CHECK (step IN ('TP1_STOP')),
    leg_order_id uuid NOT NULL REFERENCES oms_orders(id) ON DELETE RESTRICT,
    account_id   uuid NOT NULL,
    mode         text NOT NULL CHECK (mode IN ('PAPER', 'BROKER')),
    basis        text NOT NULL CHECK (basis IN ('ENTRY', 'ENTRY_PLUS_COSTS')),
    from_stop    numeric(38, 12),
    to_stop      numeric(38, 12) NOT NULL,
    state        text NOT NULL CHECK (state IN ('APPLIED', 'MANUAL_REQUIRED', 'REJECTED', 'UNKNOWN', 'MANUAL_DONE', 'LEFT_AS_IS', 'NOT_NEEDED')),
    reason       text NOT NULL DEFAULT '',
    evidence     jsonb NOT NULL DEFAULT '{}'::jsonb,   -- the TP1 exit fills this step rests on
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    resolved_by  text,
    resolved_at  timestamptz,
    resolution   jsonb,
    tenant_id    uuid NOT NULL REFERENCES org_tenants(id),
    UNIQUE (decision_id, step, leg_order_id)
);
CREATE INDEX IF NOT EXISTS cockpit_protection_steps_open ON cockpit_protection_steps (state) WHERE state IN ('MANUAL_REQUIRED', 'REJECTED', 'UNKNOWN');

ALTER TABLE cockpit_decision_events DROP CONSTRAINT IF EXISTS cockpit_decision_events_event_check;
ALTER TABLE cockpit_decision_events ADD CONSTRAINT cockpit_decision_events_event_check
    CHECK (event IN ('GENERATED', 'ATTEMPTED', 'REFUSED', 'PLACED', 'PARTIAL', 'FAILED', 'REJECTED', 'EXPIRED', 'SUPERSEDED', 'TP1', 'STOP',
                     'IDENTITY', 'ORDER_REFUSED', 'ORDER_ENDED',
                     'TP1_FILLED', 'STOP_MOVED', 'STOP_MANUAL', 'STOP_REFUSED', 'STOP_UNKNOWN', 'STOP_CONFIRMED', 'STOP_LEFT'));

-- ---------- how an Unknown order was closed by a person ----------
CREATE TABLE IF NOT EXISTS oms_order_resolutions (
    id          bigserial PRIMARY KEY,
    order_id    uuid NOT NULL REFERENCES oms_orders(id) ON DELETE RESTRICT,
    account_id  uuid NOT NULL,
    at          timestamptz NOT NULL DEFAULT now(),
    actor       text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('ORDER', 'REPLACE')),
    outcome     text NOT NULL,
    reason      text NOT NULL,
    evidence    text NOT NULL CHECK (evidence IN ('BROKER_LOOKUP', 'BROKER_STATEMENT', 'BROKER_TERMINAL', 'BROKER_CONFIRMATION', 'NONE')),
    observed    jsonb NOT NULL DEFAULT '{}'::jsonb,   -- what was seen at the broker: deal, ticket, quantity, price, time
    no_evidence_reason text,                         -- required when evidence = NONE
    lookup      jsonb,                               -- the last automatic look-up before the person decided
    tenant_id   uuid NOT NULL REFERENCES org_tenants(id),
    CHECK (evidence <> 'NONE' OR length(COALESCE(no_evidence_reason, '')) >= 10)
);
CREATE INDEX IF NOT EXISTS oms_order_resolutions_order ON oms_order_resolutions (order_id, id);

-- ---------- organisation rules for the new tables ----------
DO $part3$
DECLARE
    t text; parent text; col text;
BEGIN
    FOR t, col, parent IN VALUES ('oms_protection_legs', 'account_id', 'cfg_accounts'), ('oms_protection_leg_fills', 'leg_id', 'oms_protection_legs'),
                                 ('cockpit_protection_steps', 'decision_id', 'cockpit_decisions'), ('oms_order_resolutions', 'order_id', 'oms_orders')
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS corei_tenant_fill ON %I', t);
        EXECUTE format('CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION corei_tenant_fill(%L, %L)', t, col, parent);
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS corei_tenant ON %I', t);
        EXECUTE format('CREATE POLICY corei_tenant ON %I USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id))', t);
    END LOOP;
END
$part3$;
DROP TRIGGER IF EXISTS oms_protection_leg_fills_no_change ON oms_protection_leg_fills;
CREATE TRIGGER oms_protection_leg_fills_no_change BEFORE UPDATE ON oms_protection_leg_fills FOR EACH ROW EXECUTE FUNCTION cfg_append_only();
DROP TRIGGER IF EXISTS oms_order_resolutions_no_change ON oms_order_resolutions;
CREATE TRIGGER oms_order_resolutions_no_change BEFORE UPDATE ON oms_order_resolutions FOR EACH ROW EXECUTE FUNCTION cfg_append_only();

-- ---------- row visibility by account (AC-01) ----------
-- corei.accounts: '' = every account of the organisation (platform roles, firm-wide grants, system jobs); otherwise the
-- ids the member's active grants cover, comma separated; 'none' when they cover no account. Rows without an account
-- (organisation-level rows) stay visible. RESTRICTIVE: it narrows what the organisation policy allows, never widens it.
CREATE OR REPLACE FUNCTION corei_account_visible(a uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT a IS NULL
      OR COALESCE(current_setting('corei.accounts', true), '') = ''
      OR position(a::text IN current_setting('corei.accounts', true)) > 0
$$;

CREATE OR REPLACE FUNCTION corei_account_policy(tbl regclass, account_expr text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('DROP POLICY IF EXISTS corei_account ON %s', tbl);
    EXECUTE format('CREATE POLICY corei_account ON %s AS RESTRICTIVE USING (corei_account_visible(%s)) WITH CHECK (corei_account_visible(%s))',
                   tbl, account_expr, account_expr);
END
$$;

DO $scope$
DECLARE
    r record;
BEGIN
    -- every table with row-level security on, in this schema and in the schema of an organisation that has its own
    FOR r IN SELECT c.oid::regclass AS tbl, c.relname AS name,
                    EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'account_id' AND NOT a.attisdropped
                                                           AND a.atttypid = 'uuid'::regtype) AS has_account
               FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE c.relkind IN ('r', 'p') AND c.relrowsecurity
                AND (n.nspname = current_schema()
                     OR n.nspname IN (SELECT isolation_target FROM org_tenants WHERE isolation = 'SCHEMA' AND isolation_target IS NOT NULL))
    LOOP
        IF r.name = 'cfg_accounts' THEN                 -- the account list itself
            PERFORM corei_account_policy(r.tbl, 'id');
        ELSIF r.name = 'cockpit_decisions' THEN         -- a plan belongs to the account its orders go to
            PERFORM corei_account_policy(r.tbl, 'trade_account_id');
        ELSIF r.name = 'cockpit_watches' THEN           -- a watch: the account it trades on, else the one it reads prices from
            PERFORM corei_account_policy(r.tbl, 'COALESCE(trade_account_id, account_id)');
        ELSIF r.has_account THEN
            PERFORM corei_account_policy(r.tbl, 'account_id');
        END IF;
    END LOOP;
END
$scope$;
