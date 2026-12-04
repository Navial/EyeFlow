-- Migration 023 : valeur estimée du jour saisie par l'utilisateur (NOTES_O.md §13.1). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 14 : toute modification se fait aux deux endroits. Script de PROJET (table propre à chaque usine ;
-- NE PAS l'ajouter à GLOBAL_MIGRATIONS) ; la clé étrangère vers `app_user` (table COMMUNE) passe par le search_path, comme `flow_source_reading`.

-- Quantité estimée PAR JOUR LOCAL, saisie à la main pour une source manuelle `params.entry = 'day'` (NOTES_O.md §13.1). Elle est répartie sur les heures
-- du jour (changement d'heure compris) dans `flow_source_value` (origin 'manual', qualité 1 : valeur estimée) ; un jour sans ligne ne produit rien (jamais 0).
--   day    : jour de l'usine (date locale, fuseau du site) ; quantity : total du jour dans l'unité de la ressource (>= 0).
--   origin : `manual` = saisi par une personne ; `simulated` est réservé (le simulateur n'écrit rien ici, la règle « on n'invente rien » l'interdit).
CREATE TABLE IF NOT EXISTS flow_source_day (
    source_id  INTEGER          NOT NULL REFERENCES flow_source(source_id) ON DELETE CASCADE,
    day        DATE             NOT NULL,
    quantity   DOUBLE PRECISION NOT NULL CHECK (quantity >= 0),
    created_by INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
    origin     TEXT             NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated')),
    PRIMARY KEY (source_id, day)
);
