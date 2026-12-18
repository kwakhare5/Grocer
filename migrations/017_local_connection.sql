CREATE SCHEMA IF NOT EXISTS grocer_local_connection;

CREATE TABLE IF NOT EXISTS grocer_local_connection.credentials (
    id smallint PRIMARY KEY CHECK (id = 1),
    encrypted_tokens bytea NOT NULL,
    expires_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
