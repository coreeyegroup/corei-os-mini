-- 1.27.0 (DEC-176, CR-35): COREI asks CORE-AI (or any integration) a question and reads the answer in the same call.
-- The destination is an integration webhook subscribed to the event 'ask.request' (same signing secret, same safe-
-- destination rules). Every call is recorded here, answered or not. An answer is advice: it never places, changes or
-- approves anything by itself.
CREATE TABLE IF NOT EXISTS int_outbound_calls (
    id          UUID PRIMARY KEY,
    webhook_id  UUID REFERENCES int_webhooks(id) ON DELETE SET NULL,
    client_id   UUID REFERENCES int_clients(id) ON DELETE SET NULL,
    purpose     TEXT NOT NULL CHECK (purpose ~ '^[a-z][a-z0-9_.-]{1,63}$'),
    request     JSONB NOT NULL,
    http_status INTEGER,
    response    JSONB,
    outcome     TEXT NOT NULL CHECK (outcome IN ('ANSWERED', 'NO_ENDPOINT', 'TIMEOUT', 'ERROR', 'INVALID_ANSWER')),
    error       TEXT NOT NULL DEFAULT '',
    ms          INTEGER,
    asked_by    TEXT NOT NULL,
    asked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS int_outbound_calls_recent ON int_outbound_calls (asked_at DESC);
