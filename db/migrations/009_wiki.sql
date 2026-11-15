-- Migration 009 : documentation (mini-wiki). Idempotente. MÊME contenu que la SECTION 7 de db/schema.sql. Script de PROJET.

-- =====================================================================
-- SECTION 7 — DOCUMENTATION (mini-wiki ; identique à db/migrations/009_wiki.sql). Propre à chaque projet.
-- Une page a UNE langue source (celle où elle a été écrite) et, au plus, une version par langue (en / fr / it).
--   wiki_page.source_rev : compteur de modifications de la version source. Une traduction retient `based_on` = le source_rev
--                          qu'elle traduit : based_on < source_rev = « à mettre à jour » (calculé, jamais stocké).
--   wiki_translation.body : Markdown. origin = manual (écrit ou relu par une personne) | auto (traduction automatique).
--   rev : compteur de la version, pour refuser une écriture faite sur un texte déjà modifié par quelqu'un d'autre.
--   tsv : index plein texte, rempli par le déclencheur (configuration de langue : french / english / italian, accents ignorés).
-- =====================================================================
CREATE OR REPLACE FUNCTION wiki_cfg(lang TEXT) RETURNS regconfig LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE lang WHEN 'fr' THEN 'french'::regconfig WHEN 'it' THEN 'italian'::regconfig ELSE 'english'::regconfig END
$$;

CREATE TABLE IF NOT EXISTS wiki_page (
    id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_lang TEXT        NOT NULL CHECK (source_lang IN ('en', 'fr', 'it')),
    source_rev  INTEGER     NOT NULL DEFAULT 1,
    created_by  INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS wiki_translation (
    page_id    INTEGER     NOT NULL REFERENCES wiki_page(id) ON DELETE CASCADE,
    lang       TEXT        NOT NULL CHECK (lang IN ('en', 'fr', 'it')),
    title      TEXT        NOT NULL CHECK (length(btrim(title)) > 0),
    body       TEXT        NOT NULL DEFAULT '',
    origin     TEXT        NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'auto')),
    based_on   INTEGER     NOT NULL DEFAULT 1,
    rev        INTEGER     NOT NULL DEFAULT 1,
    updated_by INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    tsv        tsvector,
    PRIMARY KEY (page_id, lang)
);
CREATE INDEX IF NOT EXISTS wiki_translation_tsv_idx ON wiki_translation USING gin (tsv);

CREATE OR REPLACE FUNCTION wiki_translation_tsv() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.tsv := setweight(to_tsvector(wiki_cfg(NEW.lang), unaccent(NEW.title)), 'A')
            || setweight(to_tsvector(wiki_cfg(NEW.lang), unaccent(NEW.body)), 'B');
    RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS wiki_translation_tsv_trg ON wiki_translation;
CREATE TRIGGER wiki_translation_tsv_trg BEFORE INSERT OR UPDATE OF title, body, lang ON wiki_translation
    FOR EACH ROW EXECUTE FUNCTION wiki_translation_tsv();
