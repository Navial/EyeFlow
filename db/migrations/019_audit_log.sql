-- Migration 019 : journal d'audit (NOTES_N.md §7.2). Idempotente (voir 002_auth.sql). Script GLOBAL : exécuté une fois, dans `public` (voir GLOBAL_MIGRATIONS dans flowmon/projects.py). MÊME contenu que db/schema.sql (fin du bloc entre [[GLOBAL:BEGIN]] et [[GLOBAL:END]]) : toute modification se fait aux deux endroits.

-- Qui a fait quoi, quand, sur quelle usine, avec l'ancienne et la nouvelle valeur. Table COMMUNE à tous les projets, en AJOUT SEUL : le déclencheur
-- ci-dessous refuse UPDATE et DELETE (TRUNCATE reste possible : nettoyage des bases de test). Un superutilisateur PostgreSQL peut le contourner : c'est une
-- protection contre l'erreur et l'abus applicatif, pas contre un administrateur de base.
-- `actor_id` et `project_code` n'ont VOLONTAIREMENT pas de clé étrangère : un compte ou un projet supprimé ne doit pas toucher au journal (un
-- ON DELETE SET NULL serait un UPDATE, refusé par le déclencheur) ; `actor_email` et `actor_name` sont des copies prises au moment de l'action.
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id     BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_id     INTEGER,                                     -- NULL = pas d'auteur (CLI, API sans authentification)
    actor_email  TEXT,
    actor_name   TEXT,
    source       TEXT        NOT NULL DEFAULT 'api' CHECK (source IN ('api', 'cli')),
    category     TEXT        NOT NULL CHECK (category IN ('auth', 'account', 'config', 'data')),
    action       TEXT        NOT NULL,                        -- code stable du catalogue (flowmon/audit.py : ACTIONS)
    project_code TEXT,                                        -- NULL = action commune (comptes)
    target_type  TEXT,
    target_code  TEXT,
    target_label TEXT,
    details      JSONB       NOT NULL DEFAULT '{}'::jsonb,    -- {"changes": {"champ": [ancien, nouveau]}} + paramètres utiles à la phrase affichée ; jamais de secret
    ip           TEXT                                         -- NULL pour la CLI
);
CREATE INDEX IF NOT EXISTS audit_log_ts_idx       ON audit_log (ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_category_idx ON audit_log (category, ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_actor_idx    ON audit_log (actor_id, ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_project_idx  ON audit_log (project_code, ts DESC);

CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log est en ajout seul : % refusé', TG_OP USING ERRCODE = 'restrict_violation';
END;
$$;
CREATE OR REPLACE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
