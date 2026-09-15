-- ===========================================================================
-- PostgreSQL initialisation, executed once when the data volume is created.
-- ===========================================================================
-- Schema objects are NOT created here. All tables come from Alembic migrations
-- (`backend/alembic/versions`) so that the schema has a single, versioned source
-- of truth and can be upgraded and downgraded reproducibly.
--
-- This file is limited to database-level facilities that migrations cannot
-- create portably.
-- ===========================================================================

-- pg_trgm gives trigram indexes, used for the substring search in
-- GET /api/knowledge?search=... on larger corpora. Harmless if unused.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Case-insensitive, accent-insensitive comparison helper for Devanagari and
-- Latin text in ad-hoc research queries.
CREATE EXTENSION IF NOT EXISTS unaccent;
