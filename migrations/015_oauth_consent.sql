ALTER TABLE grocer_connect.oauth_states ADD COLUMN IF NOT EXISTS encrypted_sender bytea;

CREATE TABLE IF NOT EXISTS grocer_connect.oauth_consents (
    consent_hash bytea PRIMARY KEY,
    sender_hash bytea NOT NULL UNIQUE,
    encrypted_tokens bytea NOT NULL,
    message_id text,
    state text NOT NULL CHECK (state IN ('sending', 'sent', 'uncertain')),
    expires_at timestamptz NOT NULL
);
