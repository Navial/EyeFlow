-- Migration 022 : origine des relevés d'index manuels (NOTES_O.md §11). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 13 : toute modification se fait aux deux endroits. Script de PROJET (table propre à chaque usine ;
-- NE PAS l'ajouter à GLOBAL_MIGRATIONS).

-- Origine d'un relevé d'index d'une source manuelle (NOTES_O.md §11) : `manual` = saisi par une personne, `simulated` = écrit par le simulateur de la démo.
-- Sans cette colonne, la commande `flowmon purge-simulated` ne pourrait pas distinguer les relevés simulés des vrais.
-- Reprise des lignes existantes : un relevé sans auteur (`created_by` NULL) dans une base qui contient des mesures simulées est considéré comme simulé
-- (le simulateur n'écrit jamais d'auteur). Seul cas d'erreur possible : le relevé d'une personne dont le compte a été supprimé ; la commande de purge
-- affiche ses comptes avant de supprimer quoi que ce soit.
ALTER TABLE flow_source_reading ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated'));
UPDATE flow_source_reading SET origin = 'simulated'
 WHERE origin = 'manual' AND created_by IS NULL AND EXISTS (SELECT 1 FROM measurement WHERE origin = 'simulated');
