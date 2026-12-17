CREATE TABLE IF NOT EXISTS intake_work (
    sequence_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_digest bytea NOT NULL UNIQUE,
    event_id text,
    shopper_digest bytea,
    shopper_id text,
    payload jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'claimed', 'completed', 'expired')),
    claim_token uuid,
    lease_until timestamptz,
    CHECK ((state = 'claimed') = (claim_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK (
        (state IN ('pending', 'claimed') AND event_id IS NOT NULL
         AND shopper_id IS NOT NULL AND shopper_digest IS NOT NULL AND payload IS NOT NULL)
        OR
        (state IN ('completed', 'expired') AND event_id IS NULL
         AND shopper_id IS NULL AND shopper_digest IS NULL AND payload IS NULL)
    )
);

CREATE INDEX IF NOT EXISTS intake_work_shopper_order
    ON intake_work (shopper_digest, sequence_id)
    WHERE state IN ('pending', 'claimed');
