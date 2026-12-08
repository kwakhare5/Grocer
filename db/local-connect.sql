-- Fresh schema for the disposable local connect slice. Do not apply to production.
CREATE TABLE connect_challenges (
    code_hash bytea PRIMARY KEY,
    sender_hash bytea NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '10 minutes'),
    verified_at timestamptz
);

CREATE TABLE connect_inbox (
    event_id text PRIMARY KEY,
    sender_hash bytea NOT NULL,
    code_hash bytea NOT NULL,
    encrypted_recipient bytea,
    received_at timestamptz NOT NULL DEFAULT now(),
    outcome text CHECK (outcome IN ('verified', 'rejected'))
);

CREATE INDEX connect_pending ON connect_inbox (received_at, event_id)
    WHERE outcome IS NULL;


-- Only the current request for a verified sender can be completed later.
CREATE TABLE swiggy_oauth_requests (
    sender_hash bytea PRIMARY KEY,
    state_hash bytea NOT NULL UNIQUE,
    claimed_at timestamptz,
    encrypted_recipient bytea,
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '10 minutes')
);

-- One encrypted token set per verified WhatsApp sender.
CREATE TABLE swiggy_connections (
    sender_hash bytea PRIMARY KEY,
    encrypted_tokens bytea NOT NULL,
    access_expires_at timestamptz NOT NULL
);


CREATE TABLE connect_outbound (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    encrypted_recipient bytea NOT NULL,
    encrypted_body bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    outcome text CHECK (outcome IN ('claimed', 'sent', 'unconfirmed'))
);

CREATE INDEX connect_outbound_pending ON connect_outbound (id) WHERE outcome IS NULL;
