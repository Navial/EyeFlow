-- Migration 021 : corrections manuelles de valeurs horaires (NOTES_N.md §7.4). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 12 : toute modification se fait aux deux endroits. Script de PROJET (table propre à chaque usine ;
-- NE PAS l'ajouter à GLOBAL_MIGRATIONS) ; les clés étrangères vers `app_user` (table COMMUNE) passent par le search_path, comme `alert`.

-- Corrections manuelles d'une valeur horaire (NOTES_N.md §7.4). Corriger une heure = écrire `measurement(flux, heure)` avec origin = 'manual',
-- quality = 0 et source_id NULL (mesure directe : le résolveur de sources ne l'écrase jamais) ; cette table garde la valeur d'origine, le motif
-- et l'auteur. Jamais supprimée (historique), même si le flux est désactivé.
--   status : active = la correction en vigueur ; reverted = annulée (état d'origine rétabli) ; superseded = remplacée par une correction plus récente.
--   original_* : état de la ligne `measurement` AVANT la première correction de l'heure (NULL = l'heure n'avait pas de valeur : trou comblé) ;
--   une nouvelle correction de la même heure recopie les `original_*` de la précédente (jamais la valeur déjà corrigée).
CREATE TABLE IF NOT EXISTS measurement_correction (
    correction_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    flow_id            INTEGER          NOT NULL REFERENCES flow(flow_id),
    ts                 TIMESTAMPTZ      NOT NULL,                          -- début de l'heure corrigée
    new_quantity       DOUBLE PRECISION NOT NULL CHECK (new_quantity >= 0),
    original_quantity  DOUBLE PRECISION,
    original_quality   SMALLINT,
    original_origin    TEXT,
    original_source_id INTEGER,                                            -- sans clé étrangère : la source peut être supprimée plus tard
    reason             TEXT             NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
    status             TEXT             NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reverted', 'superseded')),
    created_by         INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ      NOT NULL DEFAULT now(),
    reverted_by        INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    reverted_at        TIMESTAMPTZ
);
-- Une seule correction active par flux et par heure.
CREATE UNIQUE INDEX IF NOT EXISTS measurement_correction_active_idx ON measurement_correction (flow_id, ts) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS measurement_correction_flow_idx ON measurement_correction (flow_id, ts DESC);
CREATE INDEX IF NOT EXISTS measurement_correction_created_idx ON measurement_correction (created_at DESC);
