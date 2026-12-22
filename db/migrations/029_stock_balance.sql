-- Migration 029 : méthode d'estimation « bilan de stock » (`stock_balance`, DECISIONS.md du 22/12/2026). Idempotente.
-- MÊME contenu que db/schema.sql (SECTION 8, colonne `method` de `flow_source`). Script de PROJET (table propre à chaque usine).
-- Le débit d'un flux se déduit de la variation du niveau mesuré d'un stock et des autres flux de ce stock. Seule la liste des méthodes permises change.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'flow_source'::regclass AND conname = 'flow_source_method_check'
                   AND pg_get_constraintdef(oid) LIKE '%stock_balance%') THEN
        ALTER TABLE flow_source DROP CONSTRAINT IF EXISTS flow_source_method_check;
        ALTER TABLE flow_source ADD CONSTRAINT flow_source_method_check
            CHECK (method IN ('fixed_rate', 'flow_ratio', 'nominal_power', 'hourly_profile', 'stock_balance'));
    END IF;
END
$$;
