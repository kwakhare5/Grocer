CREATE TABLE IF NOT EXISTS pending_requests (
    event_hash bytea PRIMARY KEY,
    shopper_hash bytea NOT NULL,
    encrypted_request bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS pending_requests_shopper ON pending_requests (shopper_hash, created_at);
