CREATE SCHEMA IF NOT EXISTS grocer_connect;

CREATE TABLE IF NOT EXISTS grocer_connect.handoffs (
    token_hash bytea PRIMARY KEY,
    sender_hash bytea NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS grocer_connect.oauth_states (
    state_hash bytea PRIMARY KEY,
    sender_hash bytea NOT NULL,
    encrypted_verifier bytea NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS grocer_connect.credentials (
    sender_hash bytea PRIMARY KEY,
    encrypted_tokens bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
