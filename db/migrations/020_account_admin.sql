-- Migration 020 : administration des comptes (NOTES_N §7.3) : identifiant opaque, adresse IP et navigateur d'une session.
-- COMMUNE à tous les projets (table de `public` : voir GLOBAL_MIGRATIONS dans flowmon/projects.py). Idempotente.
-- Une base neuve a déjà ces colonnes via db/schema.sql (section 5, MÊME contenu : toute modification se fait aux deux endroits).

-- `session_id` : identifiant OPAQUE d'une session, exposé par l'API d'administration (jamais `token_hash`, qui dérive du jeton du cookie).
-- Les sessions déjà ouvertes en reçoivent un à l'ajout de la colonne (valeur par défaut volatile : une valeur par ligne).
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS session_id TEXT NOT NULL DEFAULT gen_random_uuid()::text;
CREATE UNIQUE INDEX IF NOT EXISTS app_session_session_id_key ON app_session (session_id);
-- IP du visiteur au moment de la connexion et navigateur (tronqué à 200 caractères par l'application) ; NULL pour les sessions antérieures.
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS ip TEXT;
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS user_agent TEXT;
