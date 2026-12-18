-- 1.44.0 (DEC-208): the manual — "Report wrong or missing" from any page of the manual.
-- Why: the manual is the source of truth for every operator; the people who use it see first where it is wrong, unclear
-- or missing. Their reports go to the developer's documentation backlog (Manual › Documentation health and
-- Infrastructure › Health › Documentation).
-- What: doc_feedback, one row per report: which page, what kind, the text, who and for which organisation, and when it
-- was dealt with.
-- Must never: hold secrets (the form says so); be readable by anyone but the platform (the API checks).

CREATE TABLE IF NOT EXISTS doc_feedback (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    page_id TEXT NOT NULL CHECK (length(page_id) BETWEEN 1 AND 120),
    section TEXT CHECK (section IS NULL OR length(section) <= 120),
    kind TEXT NOT NULL CHECK (kind IN ('WRONG', 'MISSING', 'UNCLEAR', 'IDEA')),
    body TEXT NOT NULL CHECK (length(body) BETWEEN 3 AND 4000),
    username TEXT NOT NULL,
    tenant_id UUID,
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'DONE', 'DECLINED')),
    resolved_by TEXT,
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS doc_feedback_open ON doc_feedback (status, created_at DESC);
