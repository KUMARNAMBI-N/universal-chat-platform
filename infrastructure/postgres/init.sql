-- =============================================================================
-- Universal Business Solutions Platform — PostgreSQL Bootstrap Script
-- Runs once on fresh container initialization.
-- =============================================================================

-- Required extensions
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS vector;

-- Logical domain schemas
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS erp;
CREATE SCHEMA IF NOT EXISTS builder;
CREATE SCHEMA IF NOT EXISTS commerce;
CREATE SCHEMA IF NOT EXISTS ai;
CREATE SCHEMA IF NOT EXISTS automation;

-- Non-superuser runtime role (NOBYPASSRLS ensures PostgreSQL RLS is always enforced)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ubp_app') THEN
        CREATE ROLE ubp_app LOGIN PASSWORD 'ubp_app_dev_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

-- Grant schema usage to runtime app role
GRANT USAGE ON SCHEMA core, erp, builder, commerce, ai, automation TO ubp_app;

-- Default privileges for tables created by migration owner
ALTER DEFAULT PRIVILEGES IN SCHEMA core, erp, builder, commerce, ai, automation
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ubp_app;

ALTER DEFAULT PRIVILEGES IN SCHEMA core, erp, builder, commerce, ai, automation
    GRANT USAGE, SELECT ON SEQUENCES TO ubp_app;

-- Helper function returning current transaction-scoped tenant UUID (NULL if unset)
CREATE OR REPLACE FUNCTION core.current_tenant_id() RETURNS uuid AS $$
BEGIN
    RETURN NULLIF(current_setting('app.current_tenant_id', true), '')::uuid;
EXCEPTION
    WHEN invalid_text_representation THEN
        RETURN NULL;
END;
$$ LANGUAGE plpgsql STABLE;
