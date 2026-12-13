-- Apply to the disposable local checkout schema. Future pilot grants and rollout require review.
CREATE TABLE shopping_checkout_approval (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    button_digest bytea NOT NULL CHECK (octet_length(button_digest) = 32),
    review_digest bytea NOT NULL CHECK (octet_length(review_digest) = 32),
    encrypted_choice bytea NOT NULL,
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at))
);

CREATE TABLE shopping_checkout_attempt (
    sender_hash bytea PRIMARY KEY REFERENCES swiggy_connections (sender_hash) ON DELETE RESTRICT,
    attempt_id uuid NOT NULL UNIQUE,
    state text NOT NULL CHECK (state IN ('claimed', 'sending', 'pending', 'unknown', 'confirmed', 'failed')),
    generation_digest bytea NOT NULL CHECK (octet_length(generation_digest) = 32),
    cart_digest bytea CHECK (cart_digest IS NULL OR octet_length(cart_digest) = 32),
    encrypted_payment bytea,
    encrypted_recovery_order bytea,
    confirm_claimed_at timestamptz,
    encrypted_recipient bytea,
    next_check_at timestamptz,
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at)),
    CHECK (state NOT IN ('confirmed', 'failed') OR (
        cart_digest IS NULL AND encrypted_payment IS NULL AND encrypted_recipient IS NULL
        AND encrypted_recovery_order IS NULL AND confirm_claimed_at IS NULL AND next_check_at IS NULL
    ))
);

CREATE INDEX shopping_checkout_attempt_due ON shopping_checkout_attempt (next_check_at)
    WHERE next_check_at IS NOT NULL;


CREATE TABLE shopping_checkout_receipt (
    attempt_id uuid PRIMARY KEY,
    sender_hash bytea NOT NULL REFERENCES swiggy_connections (sender_hash) ON DELETE CASCADE,
    generation_digest bytea NOT NULL CHECK (octet_length(generation_digest) = 32),
    encrypted_orders bytea NOT NULL,
    expires_at timestamptz NOT NULL CHECK (isfinite(expires_at))
);

CREATE INDEX shopping_checkout_receipt_sender ON shopping_checkout_receipt (sender_hash);
