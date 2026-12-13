-- Additive schema proposal for disposable PostgreSQL. Install after local-shopping.sql.
CREATE TABLE shopper_preferences (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    encrypted_preferences bytea,
    personalization_asked boolean NOT NULL DEFAULT false,
    personalized_suggestions boolean NOT NULL DEFAULT false,
    delivery_notifications boolean NOT NULL DEFAULT true
);

CREATE TABLE shopper_consent (
    sender_hash bytea NOT NULL REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('personalization', 'deletion')),
    code_digest bytea NOT NULL,
    account_digest bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (sender_hash, purpose)
);

-- A marker means all other shopper activity is blocked while the existing
-- connection is held for the unresolved payment or delivery only.
CREATE TABLE shopper_deletion_pending (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    encrypted_order_ids bytea,
    next_check_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '1 minute')
        CHECK (isfinite(next_check_at))
);

CREATE INDEX shopper_deletion_due ON shopper_deletion_pending (next_check_at, sender_hash);
