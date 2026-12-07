CREATE TABLE grocer_checkout_attempts (
    attempt_id TEXT PRIMARY KEY CHECK (length(attempt_id) BETWEEN 8 AND 128),
    telegram_user_id BIGINT NOT NULL CHECK (telegram_user_id > 0),
    cart_fingerprint TEXT NOT NULL CHECK (cart_fingerprint ~ '^[0-9a-f]{64}$'),
    amount_paise INTEGER NOT NULL CHECK (amount_paise >= 0),
    status TEXT NOT NULL CHECK (status IN ('dispatched', 'uncertain', 'confirmed', 'failed')),
    swiggy_order_id TEXT CHECK (swiggy_order_id IS NULL OR length(swiggy_order_id) BETWEEN 1 AND 128),
    paas_id TEXT CHECK (paas_id IS NULL OR length(paas_id) BETWEEN 1 AND 128),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX grocer_checkout_active_user_idx
    ON grocer_checkout_attempts (telegram_user_id)
    WHERE status IN ('dispatched', 'uncertain');
