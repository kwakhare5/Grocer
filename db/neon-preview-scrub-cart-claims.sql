-- Schedule with the existing restricted preview database login after adding the claim table.
-- Keep the connection in a scheduler-managed psql service and password store. Use sslmode=verify-full.
-- Command: psql -X --no-password "service=grocer-preview-cleanup" -f db/neon-preview-scrub-cart-claims.sql
-- Run every five minutes and alert on a nonzero exit or missed run. The cutoff must leave
-- enough room before the 24-hour retention deadline for the schedule and transient retries.
\set ON_ERROR_STOP on

BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';

UPDATE grocer_preview.shopping_cart_claim
SET target_digest = NULL, target_expires_at = NULL
WHERE target_expires_at <= statement_timestamp();

COMMIT;
