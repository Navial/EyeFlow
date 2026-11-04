-- Migration 001 : pictogramme et valorisation en euros des ressources.
-- Pour une base créée AVANT cette version. Idempotente : `flowmon load-config` et `flowmon serve`
-- l'appliquent automatiquement (une base neuve a déjà ces colonnes via db/schema.sql).
ALTER TABLE resource ADD COLUMN IF NOT EXISTS icon TEXT CHECK (icon ~ '^[a-z0-9-]+$');
ALTER TABLE resource ADD COLUMN IF NOT EXISTS valuation TEXT CHECK (valuation IN ('tariff'));
