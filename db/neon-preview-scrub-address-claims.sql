-- Use the preview's restricted login and the existing independently scheduled scrub.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

UPDATE grocer_preview.shopping_address_claim
SET operation = NULL, generation_digest = NULL, target_digest = NULL, line_digest = NULL,
    prior_matches_digest = NULL, expires_at = NULL
WHERE expires_at <= statement_timestamp();

COMMIT;
