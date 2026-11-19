-- Migration 015 : tolérance de dérive d'une source de valeur (NOTES_H.md §11.1). Idempotente.
-- MÊME contenu que db/schema.sql (SECTION 8, colonne `drift_tolerance_pct` de `flow_source`). Script de PROJET (table propre à chaque usine).
-- NULL = écart toléré par défaut (15 %) ; 0 = contrôle de dérive désactivé pour cette source ; sinon 1..100 (en %).
-- Les événements de dérive utilisent la table `flow_source_event` existante (kind = 'drift', déjà autorisé par la migration 014) : rien d'autre à changer.
ALTER TABLE flow_source ADD COLUMN IF NOT EXISTS drift_tolerance_pct NUMERIC;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'flow_source'::regclass AND conname = 'flow_source_drift_tolerance_check') THEN
        ALTER TABLE flow_source ADD CONSTRAINT flow_source_drift_tolerance_check
            CHECK (drift_tolerance_pct IS NULL OR drift_tolerance_pct = 0 OR (drift_tolerance_pct >= 1 AND drift_tolerance_pct <= 100));
    END IF;
END
$$;
