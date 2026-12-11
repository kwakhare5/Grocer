-- A row pauses address mutations until the prior write can be reconciled.
CREATE TABLE shopping_address_claim (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    operation text,
    write_denied boolean NOT NULL DEFAULT false,
    generation_digest bytea,
    target_digest bytea,
    line_digest bytea,
    prior_matches_digest bytea,
    expires_at timestamptz,
    CHECK (
        (operation IS NULL AND generation_digest IS NULL AND target_digest IS NULL
            AND line_digest IS NULL AND prior_matches_digest IS NULL AND expires_at IS NULL)
        OR (
            operation IS NOT NULL AND operation IN ('create', 'delete')
            AND generation_digest IS NOT NULL AND octet_length(generation_digest) = 32
            AND target_digest IS NOT NULL AND octet_length(target_digest) = 32
            AND expires_at IS NOT NULL AND isfinite(expires_at)
            AND ((operation = 'create' AND line_digest IS NOT NULL AND octet_length(line_digest) = 32
                AND prior_matches_digest IS NOT NULL AND octet_length(prior_matches_digest) = 32)
                OR (operation = 'delete' AND line_digest IS NULL AND prior_matches_digest IS NULL))
        )
    ),
    CHECK (NOT write_denied OR operation IS NULL)
);
