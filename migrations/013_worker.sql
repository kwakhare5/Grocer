CREATE TABLE IF NOT EXISTS connect_outbound_effects (
    event_hash bytea PRIMARY KEY,
    state text NOT NULL CHECK (
        state IN ('reserved', 'preparing', 'ready', 'sending', 'sent', 'rejected', 'uncertain')
    ),
    encrypted_url bytea,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
