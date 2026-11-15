-- Migration 007 : ordre d'affichage des ressources, groupes, zones et machines. Idempotente. MÊME contenu que db/schema.sql
-- (tables resource, zone, entity et resource_group). Script de PROJET : exécuté dans chaque schéma de projet.
--   * `position` = rang dans le fichier d'usine, alimenté par `flowmon load-config` (en attendant, l'ordre retombe sur le code) ;
--   * resource_group : ordre des groupes de ressources (clé `groups` du fichier).

ALTER TABLE resource ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE zone     ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE entity   ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS resource_group (
    code     TEXT PRIMARY KEY CHECK (code IN ('energy', 'water', 'utility', 'material')),
    position INTEGER NOT NULL DEFAULT 0
);
INSERT INTO resource_group (code, position) VALUES ('energy', 0), ('utility', 1), ('water', 2), ('material', 3)
ON CONFLICT (code) DO NOTHING;

CREATE TABLE IF NOT EXISTS schema_migration (
    name       TEXT        PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
