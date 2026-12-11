-- A claim row blocks further cart writes until the preceding write is reconciled.
-- Expiry cleanup nulls both target columns while leaving that block in place.
CREATE TABLE shopping_cart_claim (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    target_digest bytea,
    target_expires_at timestamptz,
    write_denied boolean NOT NULL DEFAULT false,
    CHECK (
        (target_digest IS NULL AND target_expires_at IS NULL)
        OR (
            target_digest IS NOT NULL AND octet_length(target_digest) = 32
            AND target_expires_at IS NOT NULL AND isfinite(target_expires_at)
        )
    ),
    CHECK (NOT write_denied OR target_digest IS NULL)
);
