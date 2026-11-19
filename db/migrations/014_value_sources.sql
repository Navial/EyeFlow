-- Migration 014 : sources de valeur d'un flux (capteurs, estimations, relevés manuels), valeur de référence, événements de bascule. Idempotente.
-- MÊME contenu que db/schema.sql (SECTION 8). Voir NOTES_H.md. Script de PROJET (tables propres à chaque usine).
-- Un flux SANS source se comporte comme avant (mesures écrites directement dans `measurement`). Un flux AVEC sources : chaque source écrit sa
-- série dans `flow_source_value`, et la valeur de RÉFÉRENCE (première source utilisable par ordre de priorité) est écrite dans `measurement`
-- avec `source_id`. Aucune vue existante n'a à changer.
ALTER TABLE measurement ADD COLUMN IF NOT EXISTS source_id INTEGER;     -- source d'où vient la valeur de référence (NULL = mesure directe, d'avant les sources) ; pas de clé étrangère (hypertable)

CREATE TABLE IF NOT EXISTS flow_source (
    source_id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code              TEXT        NOT NULL UNIQUE,
    flow_id           INTEGER     NOT NULL REFERENCES flow(flow_id),
    kind              TEXT        NOT NULL CHECK (kind IN ('sensor', 'estimate', 'manual')),
    name              TEXT,
    name_i18n         JSONB       CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),
    sensor_id         INTEGER     REFERENCES sensor(sensor_id) ON DELETE SET NULL,           -- kind = sensor : le matériel
    method            TEXT        CHECK (method IN ('fixed_rate', 'flow_ratio', 'nominal_power', 'hourly_profile')),   -- kind = estimate
    params            JSONB       NOT NULL DEFAULT '{}',
    priority          INTEGER     NOT NULL DEFAULT 100,                                       -- plus petit = prioritaire
    status            TEXT        NOT NULL DEFAULT 'active' CHECK (status IN ('planned', 'active', 'faulty', 'retired')),
    valid_from        TIMESTAMPTZ,
    valid_to          TIMESTAMPTZ,
    stale_after_hours INTEGER     NOT NULL DEFAULT 3 CHECK (stale_after_hours >= 1),         -- délai accordé à un capteur avant de basculer sur la source suivante
    origin            TEXT        NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'app')),
    created_by        INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((kind = 'estimate') = (method IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS flow_source_flow_idx ON flow_source (flow_id, priority);

CREATE TABLE IF NOT EXISTS flow_source_value (
    source_id INTEGER          NOT NULL REFERENCES flow_source(source_id) ON DELETE CASCADE,
    ts        TIMESTAMPTZ      NOT NULL,
    quantity  DOUBLE PRECISION NOT NULL CHECK (quantity >= 0),
    quality   SMALLINT         NOT NULL DEFAULT 0,                                           -- 0 OK, 1 estimée / répartie, 2 suspecte (jamais utilisée comme référence)
    origin    TEXT             NOT NULL DEFAULT 'sensor' CHECK (origin IN ('sensor', 'simulated', 'manual', 'computed')),
    PRIMARY KEY (source_id, ts)
);

-- Relevés d'index d'une source manuelle (compteur lu par une personne) : la consommation entre deux relevés est répartie sur les heures.
CREATE TABLE IF NOT EXISTS flow_source_reading (
    reading_id  INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id   INTEGER          NOT NULL REFERENCES flow_source(source_id) ON DELETE CASCADE,
    ts          TIMESTAMPTZ      NOT NULL,
    index_value DOUBLE PRECISION NOT NULL CHECK (index_value >= 0),                           -- index CUMULÉ du compteur, dans l'unité de la ressource
    created_by  INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ      NOT NULL DEFAULT now(),
    UNIQUE (source_id, ts)
);

-- Événements : la valeur de référence a quitté une source prioritaire (capteur muet ou en défaut) pour une autre. `ended_at` NULL = en cours.
-- C'est la matière des alertes (l'écran d'alertes viendra plus tard) ; `drift` est réservé aux écarts entre sources.
CREATE TABLE IF NOT EXISTS flow_source_event (
    event_id   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    flow_id    INTEGER     NOT NULL REFERENCES flow(flow_id),
    source_id  INTEGER     NOT NULL REFERENCES flow_source(source_id) ON DELETE CASCADE,    -- la source qui n'a plus fourni de valeur
    kind       TEXT        NOT NULL DEFAULT 'fallback' CHECK (kind IN ('fallback', 'drift')),
    started_at TIMESTAMPTZ NOT NULL,                                                         -- première heure sans valeur de cette source
    ended_at   TIMESTAMPTZ,                                                                  -- première heure où elle a refourni une valeur
    detail     JSONB       NOT NULL DEFAULT '{}'                                              -- ex. {"fallback_to": "<code de la source utilisée>", "hours": 7}
);
CREATE INDEX IF NOT EXISTS flow_source_event_open_idx ON flow_source_event (flow_id) WHERE ended_at IS NULL;
