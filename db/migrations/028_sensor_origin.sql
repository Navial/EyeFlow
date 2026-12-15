-- Migration 028 : origine d'un capteur (`file` = déclaré par le fichier d'usine, `app` = créé ou modifié dans l'application). Idempotente.
-- MÊME contenu que db/schema.sql, section 16 : toute modification se fait aux deux endroits. Script de PROJET (colonne propre à chaque usine ;
-- NE PAS l'ajouter à GLOBAL_MIGRATIONS).
--
-- Même règle que pour `flow_source.origin` : un capteur `app` n'est JAMAIS modifié ni retiré par le rechargement du fichier d'usine. Elle sert aux capteurs
-- de niveau d'un stock (les capteurs de flux sont portés par leur source, qui a déjà son origine).
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'file' CONSTRAINT sensor_origin_check CHECK (origin IN ('file', 'app'));
