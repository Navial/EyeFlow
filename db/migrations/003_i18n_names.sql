-- Migration 003 : noms traduits (en / fr / it).
-- Pour une base créée AVANT cette version. Idempotente : `flowmon load-config` et `flowmon serve` l'appliquent
-- automatiquement (une base neuve a déjà ces colonnes via db/schema.sql : les deux fichiers doivent rester identiques).
--
-- Dans le fichier d'usine, `name` (et la `description` d'un flux) est un texte OU un dictionnaire {en:, fr:, it:}.
--   * `name` / `description` restent des textes : l'anglais s'il est fourni, sinon le texte donné (premier de en > fr > it) ;
--   * `name_i18n` / `description_i18n` contiennent le dictionnaire tel que fourni ({"en": ..., "fr": ..., "it": ...}),
--     ou NULL quand le fichier ne donne qu'un texte simple (valable pour toutes les langues).
ALTER TABLE site     ADD COLUMN IF NOT EXISTS name_i18n JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object');
ALTER TABLE resource ADD COLUMN IF NOT EXISTS name_i18n JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object');
ALTER TABLE zone     ADD COLUMN IF NOT EXISTS name_i18n JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object');
ALTER TABLE entity   ADD COLUMN IF NOT EXISTS name_i18n JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object');
ALTER TABLE flow     ADD COLUMN IF NOT EXISTS name_i18n JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object');
ALTER TABLE flow     ADD COLUMN IF NOT EXISTS description_i18n JSONB CHECK (description_i18n IS NULL OR jsonb_typeof(description_i18n) = 'object');
