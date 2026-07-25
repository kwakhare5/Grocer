CREATE TABLE grocer_confirmed_connections (
    telegram_user_id BIGINT PRIMARY KEY CHECK (telegram_user_id > 0),
    encrypted_payload BYTEA NOT NULL
);
