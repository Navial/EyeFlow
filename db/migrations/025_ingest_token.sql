-- Migration 025 : jetons d'ingestion (NOTES_O.md §15.1). Idempotente (voir 002_auth.sql). Script GLOBAL : exécuté une fois, dans `public` (voir GLOBAL_MIGRATIONS dans
-- flowmon/projects.py). MÊME contenu que db/schema.sql (bloc entre [[GLOBAL:BEGIN]] et [[GLOBAL:END]], avant `audit_log`) : toute modification se fait aux deux endroits.

-- Jetons d'ingestion (NOTES_O.md §15.1) : un par collecteur ou usage, au niveau de l'USINE (`project` = code du projet). Le secret (`fmi_` + 32 octets aléatoires en
-- base64 « URL-safe ») n'est affiché qu'à la création et n'est JAMAIS stocké : seul son SHA-256 l'est (haute entropie : pas de sel). `prefix` (8 premiers caractères)
-- sert à reconnaître un jeton dans la liste. Un jeton révoqué (`revoked_at`) ne s'efface pas : il reste dans la liste, refusé. Supprimer l'usine supprime ses jetons.
CREATE TABLE IF NOT EXISTS ingest_token (
    token_id     INTEGER     GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project      TEXT        NOT NULL REFERENCES project(code) ON DELETE CASCADE,
    name         TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 80),
    prefix       TEXT        NOT NULL,
    token_hash   TEXT        NOT NULL UNIQUE,
    created_by   INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ingest_token_prefix_idx  ON ingest_token (prefix);
CREATE INDEX IF NOT EXISTS ingest_token_project_idx ON ingest_token (project, created_at DESC);
