-- Migration 018 : description de l'usine (NOTES_N.md §2). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 11 : toute modification se fait aux deux endroits. Script de PROJET (colonne propre à chaque usine).

-- Description libre de l'usine (mini-Markdown, <= 5000 caractères, UNE seule langue comme la description d'un équipement). NULL = aucune.
-- Clé YAML `site.description` ; modifiable depuis « Paramètres de l'usine » (PATCH /site).
ALTER TABLE site ADD COLUMN IF NOT EXISTS description TEXT;
