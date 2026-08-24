CREATE TABLE grocer_telegram_inbox (
    update_id BIGINT PRIMARY KEY CHECK (update_id >= 0),
    state TEXT NOT NULL CHECK (state IN ('claimed', 'sending', 'sent')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
