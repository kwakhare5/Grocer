ALTER TABLE pending_requests ADD COLUMN IF NOT EXISTS handoff_state text NOT NULL DEFAULT 'waiting';
ALTER TABLE pending_requests DROP CONSTRAINT IF EXISTS pending_requests_handoff_state_check;
ALTER TABLE pending_requests ADD CONSTRAINT pending_requests_handoff_state_check
    CHECK (handoff_state IN ('waiting', 'ready', 'claimed', 'quarantined'));
ALTER TABLE pending_requests ADD COLUMN IF NOT EXISTS claim_token uuid;
ALTER TABLE pending_requests ADD COLUMN IF NOT EXISTS lease_until timestamptz;
CREATE INDEX IF NOT EXISTS pending_requests_handoff ON pending_requests (handoff_state, created_at);
ALTER TABLE pending_requests ADD COLUMN IF NOT EXISTS intake_sequence bigint;
