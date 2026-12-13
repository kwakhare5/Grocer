-- Additive migration for the existing redesign preview. Run as schema owner.
\set ON_ERROR_STOP on
BEGIN;
DO $check$
BEGIN
    IF to_regclass('grocer_preview.swiggy_connections') IS NULL
        OR to_regrole('grocer_preview_access') IS NULL THEN
        RAISE EXCEPTION 'Expected the existing Grocer preview schema and app role';
    END IF;
END;
$check$;
SET LOCAL search_path TO grocer_preview, pg_temp;
\ir local-privacy.sql
\ir local-checkout.sql
\ir local-delivery-tracking.sql
REVOKE ALL ON shopper_preferences, shopper_consent, shopper_deletion_pending,
    shopping_checkout_approval, shopping_checkout_attempt, shopping_checkout_receipt,
    delivery_tracking FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON shopper_preferences, shopper_consent, shopper_deletion_pending,
    shopping_checkout_approval, shopping_checkout_attempt, shopping_checkout_receipt,
    delivery_tracking TO grocer_preview_access;
COMMIT;
