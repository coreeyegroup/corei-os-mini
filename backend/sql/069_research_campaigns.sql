-- Historical research is isolated from trading orders and deployment state.
CREATE TABLE research_campaigns (
    id uuid PRIMARY KEY,
    created_by text NOT NULL,
    request jsonb NOT NULL,
    recipes jsonb NOT NULL,
    revision text NOT NULL,
    status text NOT NULL DEFAULT 'QUEUED' CHECK (status IN ('QUEUED','RUNNING','PAUSED','COMPLETED','FAILED')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE research_jobs (
    campaign_id uuid NOT NULL REFERENCES research_campaigns(id) ON DELETE CASCADE,
    instrument text NOT NULL,
    timeframe text NOT NULL,
    source jsonb NOT NULL,
    completed boolean NOT NULL DEFAULT false,
    error text,
    input_digest text,
    snapshot bytea,
    PRIMARY KEY (campaign_id, instrument, timeframe)
);
CREATE INDEX research_pending ON research_jobs(campaign_id) WHERE NOT completed;

CREATE TABLE research_results (
    campaign_id uuid NOT NULL,
    instrument text NOT NULL,
    timeframe text NOT NULL,
    recipe text NOT NULL,
    status text NOT NULL CHECK (status IN ('CANDIDATE','HOLD','BLOCKED','INCOMPATIBLE','COMPONENT','ERROR')),
    detail jsonb NOT NULL,
    PRIMARY KEY (campaign_id, instrument, timeframe, recipe),
    FOREIGN KEY (campaign_id, instrument, timeframe) REFERENCES research_jobs(campaign_id, instrument, timeframe) ON DELETE CASCADE
);
CREATE INDEX research_result_status ON research_results(campaign_id, status);

CREATE TABLE research_reviews (
    id uuid PRIMARY KEY,
    campaign_id uuid NOT NULL REFERENCES research_campaigns(id) ON DELETE CASCADE,
    actor text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('REVIEW','PORTFOLIO','PAPER_DRAFT')),
    detail jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX research_review_candidate ON research_reviews(campaign_id, kind, (detail->'candidate'), created_at DESC);
