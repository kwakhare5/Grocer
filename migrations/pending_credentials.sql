CREATE TABLE pending_credentials (
    session_hash bytea PRIMARY KEY,
    encrypted_payload bytea NOT NULL,
    expires_at double precision NOT NULL
);
