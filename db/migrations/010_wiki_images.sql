-- Migration 010 : images de la documentation. Idempotente. Script COMMUN (voir GLOBAL_MIGRATIONS dans flowmon/projects.py) :
-- une image est dans `public`, son adresse /api/v1/wiki/images/<id> est la même pour tous les projets. MÊME contenu que dans le bloc GLOBAL de db/schema.sql.
CREATE TABLE IF NOT EXISTS wiki_image (
    id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         TEXT        NOT NULL,
    content_type TEXT        NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')),
    data         BYTEA       NOT NULL,
    sha256       TEXT        NOT NULL UNIQUE,
    created_by   INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
