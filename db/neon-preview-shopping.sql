-- Incremental migration for the existing Grocer preview. Run as its schema owner.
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
\ir local-shopping.sql

GRANT SELECT, INSERT, UPDATE, DELETE ON
    grocer_preview.shopping_state, grocer_preview.shopping_inbox TO grocer_preview_access;
GRANT USAGE ON SEQUENCE grocer_preview.shopping_inbox_id_seq TO grocer_preview_access;

COMMIT;
