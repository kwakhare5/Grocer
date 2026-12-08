-- Apply with psql from a direct connection to the approved Neon preview database.
-- This file creates the schema and a permission group. The app login is separate.
\set ON_ERROR_STOP on
BEGIN;

CREATE ROLE grocer_preview_access NOLOGIN;
CREATE SCHEMA grocer_preview;
REVOKE ALL ON SCHEMA grocer_preview FROM PUBLIC;
SET LOCAL search_path TO grocer_preview;

-- Load just the table definitions into the isolated schema above.
\ir local-connect.sql

GRANT USAGE ON SCHEMA grocer_preview TO grocer_preview_access;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA grocer_preview
    TO grocer_preview_access;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA grocer_preview TO grocer_preview_access;

COMMIT;
