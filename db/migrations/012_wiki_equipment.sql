-- Migration 012 : fiche d'un équipement dans la documentation. Idempotente. Script de PROJET. MÊME contenu que la SECTION 7 de db/schema.sql.
--   entity_code : code de l'équipement dont la page est la fiche (NULL = page ordinaire) ; au plus une page par équipement.
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS entity_code TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS wiki_page_entity_idx ON wiki_page (entity_code) WHERE entity_code IS NOT NULL;
