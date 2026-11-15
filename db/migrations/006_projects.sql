-- Migration 006 : projets (plusieurs usines dans une même base). Idempotente. Script GLOBAL : exécuté une fois, dans `public`
-- (voir GLOBAL_MIGRATIONS dans flowmon/projects.py). MÊME contenu que db/schema.sql (bloc entre [[GLOBAL:BEGIN]] et [[GLOBAL:END]]).
--   * un projet = un schéma PostgreSQL (`p_<code>`) avec ses propres tables ; le projet par défaut est le schéma `public` ;
--   * les comptes (app_user, app_session, role) sont communs : tous les comptes voient tous les projets.

CREATE TABLE IF NOT EXISTS project (
    code        TEXT        PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{0,29}$'),
    name        TEXT        NOT NULL,
    schema_name TEXT        NOT NULL UNIQUE CHECK (schema_name = 'public' OR schema_name ~ '^p_[a-z][a-z0-9_]{0,29}$'),
    config_file TEXT,
    is_default  BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  INTEGER     REFERENCES app_user(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS project_one_default ON project (is_default) WHERE is_default;
