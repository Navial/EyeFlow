-- Migration 030 : ressources et zones retirées du projet. Idempotente.
-- MÊME contenu que db/schema.sql, section 17. Script de PROJET (colonnes propres à chaque projet ; NE PAS l'ajouter à GLOBAL_MIGRATIONS).
--
-- Comme `entity.active` et `flow.active` : ce qui n'est plus dans le fichier est masqué, jamais effacé. La facture des mois passés a encore besoin du nom de la
-- ressource et de la frontière (`boundary`) de la zone.
ALTER TABLE resource ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE zone     ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
