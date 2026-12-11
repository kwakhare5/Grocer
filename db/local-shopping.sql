-- Shopping table definitions shared by local tests and the reviewed preview migration.
CREATE TABLE shopping_state (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    encrypted_default_address bytea,
    encrypted_session bytea,
    session_saved_at timestamptz,
    session_expires_at timestamptz,
    CHECK (
        (encrypted_session IS NULL AND session_saved_at IS NULL AND session_expires_at IS NULL)
        OR (
            encrypted_session IS NOT NULL AND session_saved_at IS NOT NULL
            AND session_expires_at IS NOT NULL
            AND session_expires_at > session_saved_at
            AND session_expires_at <= session_saved_at + interval '24 hours'
        )
    )
);

CREATE INDEX shopping_session_expiry ON shopping_state (session_expires_at)
    WHERE session_expires_at IS NOT NULL;

CREATE TABLE shopping_inbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id text NOT NULL UNIQUE,
    sender_hash bytea NOT NULL REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    encrypted_message bytea NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT (now() + interval '24 hours'),
    processed_at timestamptz,
    CHECK (expires_at > received_at AND expires_at <= received_at + interval '24 hours')
);

CREATE INDEX shopping_inbox_sender ON shopping_inbox (sender_hash, id);
CREATE INDEX shopping_inbox_expiry ON shopping_inbox (expires_at);
