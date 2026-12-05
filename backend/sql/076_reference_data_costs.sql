-- 1.10.0 (DEC-154): reference data and the cost engine (Phase 2b of the solution blueprint).
--
-- ref_instrument_versions: every change to an instrument's contract kept with the time it took effect (a trigger on
--   cfg_instruments), so research and post-trade read the contract as it was.
-- ref_holidays: closed days per market (FX, NSE, NSE_FO, BSE, MCX, US, LSE, XETRA, …); orders and calendars read them.
-- ref_corporate_actions: splits, bonus issues and dividends per instrument; prices and quantities before the ex-date
--   are back-adjusted by their factor.
-- ref_fee_schedules: versioned costs per connection, asset class or instrument (the most specific schedule in force on
--   the day applies): commission, exchange and regulatory fees, stamp duty, tax on charges, spread mark-up, overnight
--   swap with its triple day, funding and borrowing.
CREATE TABLE IF NOT EXISTS ref_instrument_versions (
    id            BIGSERIAL PRIMARY KEY,
    instrument_id UUID NOT NULL REFERENCES cfg_instruments(id) ON DELETE CASCADE,
    valid_from    TIMESTAMPTZ NOT NULL,
    valid_to      TIMESTAMPTZ,
    spec          JSONB NOT NULL,
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
CREATE UNIQUE INDEX IF NOT EXISTS ref_instrument_versions_open ON ref_instrument_versions (instrument_id) WHERE valid_to IS NULL;
CREATE INDEX IF NOT EXISTS ref_instrument_versions_at ON ref_instrument_versions (instrument_id, valid_from);

CREATE OR REPLACE FUNCTION ref_instrument_version() RETURNS trigger AS $ref$
DECLARE spec JSONB := to_jsonb(NEW) - 'updated_at' - 'version';
BEGIN
    IF TG_OP = 'UPDATE' AND spec = (to_jsonb(OLD) - 'updated_at' - 'version') THEN
        RETURN NEW;
    END IF;
    UPDATE ref_instrument_versions SET valid_to = clock_timestamp() WHERE instrument_id = NEW.id AND valid_to IS NULL;
    INSERT INTO ref_instrument_versions(instrument_id, valid_from, spec) VALUES (NEW.id, clock_timestamp(), spec);
    RETURN NEW;
END;
$ref$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS ref_instrument_version ON cfg_instruments;
CREATE TRIGGER ref_instrument_version AFTER INSERT OR UPDATE ON cfg_instruments FOR EACH ROW EXECUTE FUNCTION ref_instrument_version();
-- Instruments that exist before this release: their current contract, in force since they were created.
INSERT INTO ref_instrument_versions(instrument_id, valid_from, spec)
SELECT i.id, COALESCE(i.created_at, '2000-01-01'::timestamptz), to_jsonb(i) - 'updated_at' - 'version' FROM cfg_instruments i
WHERE NOT EXISTS (SELECT 1 FROM ref_instrument_versions v WHERE v.instrument_id = i.id);

CREATE TABLE IF NOT EXISTS ref_holidays (
    market      TEXT NOT NULL CHECK (market ~ '^[A-Z0-9_]{2,20}$'),
    day         DATE NOT NULL,
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    source      TEXT NOT NULL CHECK (length(source) BETWEEN 2 AND 300),
    recorded_by TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (market, day)
);

CREATE TABLE IF NOT EXISTS ref_corporate_actions (
    id            UUID PRIMARY KEY,
    instrument_id UUID NOT NULL REFERENCES cfg_instruments(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('SPLIT', 'BONUS', 'DIVIDEND', 'CONSOLIDATION')),
    ex_date       DATE NOT NULL,
    ratio_new     NUMERIC(38, 12) CHECK (ratio_new IS NULL OR ratio_new > 0),
    ratio_old     NUMERIC(38, 12) CHECK (ratio_old IS NULL OR ratio_old > 0),
    cash_amount   NUMERIC(38, 12) CHECK (cash_amount IS NULL OR cash_amount >= 0),
    currency      TEXT CHECK (currency IS NULL OR currency ~ '^[A-Z0-9]{2,10}$'),
    source        TEXT NOT NULL CHECK (length(source) BETWEEN 2 AND 300),
    recorded_by   TEXT NOT NULL,
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((kind = 'DIVIDEND' AND cash_amount IS NOT NULL) OR (kind <> 'DIVIDEND' AND ratio_new IS NOT NULL AND ratio_old IS NOT NULL)),
    UNIQUE (instrument_id, kind, ex_date)
);

CREATE TABLE IF NOT EXISTS ref_fee_schedules (
    id                  UUID PRIMARY KEY,
    name                TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    connection_id       UUID REFERENCES cfg_connections(id) ON DELETE CASCADE,
    asset_class         TEXT,
    instrument_id       UUID REFERENCES cfg_instruments(id) ON DELETE CASCADE,
    valid_from          DATE NOT NULL,
    valid_to            DATE,
    currency            TEXT NOT NULL CHECK (currency ~ '^[A-Z0-9]{2,10}$'),
    commission_per_lot  NUMERIC(38, 12) NOT NULL DEFAULT 0,
    commission_bps      NUMERIC(38, 12) NOT NULL DEFAULT 0,
    min_commission      NUMERIC(38, 12) NOT NULL DEFAULT 0,
    exchange_fee_bps    NUMERIC(38, 12) NOT NULL DEFAULT 0,
    regulatory_fee_bps  NUMERIC(38, 12) NOT NULL DEFAULT 0,
    stamp_bps_buy       NUMERIC(38, 12) NOT NULL DEFAULT 0,
    tax_on_charges_pct  NUMERIC(38, 12) NOT NULL DEFAULT 0,
    spread_markup_ticks NUMERIC(38, 12) NOT NULL DEFAULT 0,
    swap_long_per_lot   NUMERIC(38, 12) NOT NULL DEFAULT 0,
    swap_short_per_lot  NUMERIC(38, 12) NOT NULL DEFAULT 0,
    triple_swap_weekday SMALLINT CHECK (triple_swap_weekday IS NULL OR triple_swap_weekday BETWEEN 1 AND 7),
    funding_bps_8h      NUMERIC(38, 12) NOT NULL DEFAULT 0,
    borrow_bps_day      NUMERIC(38, 12) NOT NULL DEFAULT 0,
    note                TEXT NOT NULL DEFAULT '',
    created_by          TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (connection_id IS NOT NULL OR asset_class IS NOT NULL OR instrument_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS ref_fee_schedules_match ON ref_fee_schedules (connection_id, asset_class, instrument_id, valid_from);
