-- 1.47.0 (DEC-211): Part 2 · Decision safety and dispatch — what a cockpit plan was made for, and its whole history.
-- Why: a held plan was approved against the watch as it was at approval, not as it was when the plan was made (SG-02);
-- nothing recorded automatic changes of a plan with actor, reason and order links (EX-09); an order could outlive the
-- plan that started it (EX-07).
-- What (additive; no existing row loses a value):
--   cockpit_decisions  identity of the plan: watch revision, organisation (already there), source account and symbol,
--                      timeframe, instrument, the account and the Paper or Broker book the orders go to, the risk %
--                      and pick it was sized and decided with, and the time its orders end (order_expires_at; NULL =
--                      the order's own time in force decides). New state SUPERSEDED: the watch changed materially.
--   cockpit_decision_events  append-only: one row per change of a plan (GENERATED, ATTEMPTED, REFUSED, PLACED, PARTIAL,
--                      FAILED, REJECTED, EXPIRED, SUPERSEDED, TP1, STOP, and from the order engine ORDER_REFUSED (an order of
--                      the plan was refused when it was to be sent) and ORDER_ENDED (its lifetime ended)) with actor, reason,
--                      detail and order ids.
--   Open plans (SHOWN, PENDING) made before this release take their identity from their watch as it is now, once, and
--   say so in their history; a plan without identity can never be placed.
-- Must never: be updated (events; they go only with their plan when a watch without placed plans is removed); hold secrets.

ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS watch_version integer;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS source_account_id uuid;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS broker_symbol text;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS timeframe text;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS instrument_id uuid;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS trade_account_id uuid;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS order_mode text CHECK (order_mode IS NULL OR order_mode IN ('PAPER', 'BROKER'));
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS risk_pct numeric(8, 4);
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS pick jsonb;
ALTER TABLE cockpit_decisions ADD COLUMN IF NOT EXISTS order_expires_at timestamptz;

ALTER TABLE cockpit_decisions DROP CONSTRAINT IF EXISTS cockpit_decisions_state_check;
ALTER TABLE cockpit_decisions ADD CONSTRAINT cockpit_decisions_state_check
    CHECK (state IN ('SHOWN', 'PENDING', 'PLACED', 'REJECTED', 'EXPIRED', 'FAILED', 'SKIPPED', 'SUPERSEDED'));

CREATE TABLE IF NOT EXISTS cockpit_decision_events (
    id          bigserial PRIMARY KEY,
    decision_id uuid NOT NULL REFERENCES cockpit_decisions(id) ON DELETE CASCADE,
    at          timestamptz NOT NULL DEFAULT now(),
    event       text NOT NULL CHECK (event IN ('GENERATED', 'ATTEMPTED', 'REFUSED', 'PLACED', 'PARTIAL', 'FAILED', 'REJECTED',
                                               'EXPIRED', 'SUPERSEDED', 'TP1', 'STOP', 'IDENTITY', 'ORDER_REFUSED', 'ORDER_ENDED')),
    state       text,
    actor       text NOT NULL,
    reason      text NOT NULL DEFAULT '',
    detail      jsonb NOT NULL DEFAULT '{}'::jsonb,
    orders      uuid[] NOT NULL DEFAULT '{}',
    tenant_id   uuid NOT NULL REFERENCES org_tenants(id)
);
CREATE INDEX IF NOT EXISTS cockpit_decision_events_decision ON cockpit_decision_events (decision_id, id);

DROP TRIGGER IF EXISTS corei_tenant_fill ON cockpit_decision_events;
CREATE TRIGGER corei_tenant_fill BEFORE INSERT ON cockpit_decision_events FOR EACH ROW
    EXECUTE FUNCTION corei_tenant_fill('decision_id', 'cockpit_decisions');   -- the plan's own organisation
ALTER TABLE cockpit_decision_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE cockpit_decision_events FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS corei_tenant ON cockpit_decision_events;
CREATE POLICY corei_tenant ON cockpit_decision_events USING (corei_tenant_visible(tenant_id)) WITH CHECK (corei_tenant_visible(tenant_id));
DROP TRIGGER IF EXISTS cockpit_decision_events_no_change ON cockpit_decision_events;
CREATE TRIGGER cockpit_decision_events_no_change BEFORE UPDATE ON cockpit_decision_events
    FOR EACH ROW EXECUTE FUNCTION cfg_append_only();

-- Open plans made before this release: identity from their watch as it is now (once), recorded in their history.
WITH filled AS (
    UPDATE cockpit_decisions d
       SET watch_version = w.version, source_account_id = w.account_id, broker_symbol = w.broker_symbol, timeframe = w.timeframe,
           trade_account_id = w.trade_account_id, order_mode = w.order_mode, risk_pct = w.risk_pct,
           pick = jsonb_build_object('pick', w.pick, 'kinds', to_jsonb(w.kinds), 'include_candidates', w.include_candidates),
           instrument_id = (SELECT p.instrument_id FROM md_collection_plans p WHERE p.account_id = w.account_id AND p.broker_symbol = w.broker_symbol
                             AND p.instrument_id IS NOT NULL ORDER BY p.created_at LIMIT 1)
      FROM cockpit_watches w
     WHERE w.id = d.watch_id AND d.state IN ('SHOWN', 'PENDING') AND d.watch_version IS NULL
 RETURNING d.id, d.state, d.tenant_id)
INSERT INTO cockpit_decision_events (decision_id, event, state, actor, reason, tenant_id)
SELECT id, 'IDENTITY', state, 'migration 122', 'made before plan identity was recorded: taken from the watch as it was on the day of the update', tenant_id
  FROM filled;
