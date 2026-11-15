-- Migration 011 : arborescence de la documentation. Idempotente. Script de PROJET. MÊME contenu que la SECTION 7 de db/schema.sql.
--   parent_id : page parente (NULL = racine) ; la suppression d'une page remonte ses sous-pages (fait par l'application).
--   position  : ordre parmi les pages de même parent (0, 1, 2...).
--   slug      : nom stable d'une page livrée avec l'application (dossier docs/wiki) ; NULL pour les pages créées à la main.
--   seed_hash : empreinte du texte tel que livré ; sert à ne jamais écraser un texte retouché depuis.
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS parent_id INTEGER REFERENCES wiki_page(id) ON DELETE SET NULL;
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS slug TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS wiki_page_slug_idx ON wiki_page (slug) WHERE slug IS NOT NULL;
ALTER TABLE wiki_translation ADD COLUMN IF NOT EXISTS seed_hash TEXT;
