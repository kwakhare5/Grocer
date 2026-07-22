ALTER TABLE pending_credentials ADD COLUMN reference_hash bytea UNIQUE;

CREATE TABLE confirmation_buttons (
    button_hash bytea PRIMARY KEY,
    sender_hash bytea NOT NULL,
    reference_hash bytea NOT NULL REFERENCES pending_credentials(reference_hash) ON DELETE CASCADE,
    expires_at double precision NOT NULL
);

CREATE TABLE confirmation_messages (
    message_hash bytea PRIMARY KEY,
    reference_hash bytea NOT NULL REFERENCES pending_credentials(reference_hash) ON DELETE CASCADE
);

CREATE TABLE linked_credentials (
    sender_hash bytea PRIMARY KEY,
    encrypted_payload bytea NOT NULL
);
