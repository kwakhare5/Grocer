-- Local delivery milestone claims. Apply only to disposable development/test PostgreSQL.
CREATE TABLE delivery_tracking (
    sender_hash bytea NOT NULL REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    order_digest bytea NOT NULL CHECK (octet_length(order_digest) = 32),
    encrypted_target bytea,
    encrypted_recipient bytea,
    last_milestone smallint NOT NULL DEFAULT 0 CHECK (last_milestone BETWEEN 0 AND 3),
    next_poll_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '24 hours'),
    PRIMARY KEY (sender_hash, order_digest),
    CHECK ((encrypted_target IS NULL) = (encrypted_recipient IS NULL)),
    CHECK (expires_at > recorded_at)
);

CREATE INDEX delivery_tracking_due ON delivery_tracking (next_poll_at)
    WHERE encrypted_target IS NOT NULL;
CREATE INDEX delivery_tracking_expiry ON delivery_tracking (expires_at);
