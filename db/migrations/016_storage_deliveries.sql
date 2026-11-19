-- Migration 016 : stocks sans capteur de niveau (livraisons saisies, relevés de jauge) et capteur de niveau déclaré sur un stock (NOTES_L.md §B).
-- Idempotente (voir 002_auth.sql) ; MÊME contenu que db/schema.sql, section 9 : toute modification se fait aux deux endroits. Script de PROJET (tables propres à chaque usine).

-- Un capteur est rattaché soit à un FLUX (débitmètre, compteur : `flow_id`), soit à un STOCK (capteur de niveau : `entity_code` + `resource_code`).
ALTER TABLE sensor ALTER COLUMN flow_id DROP NOT NULL;
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS entity_code   TEXT REFERENCES entity(code);
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS resource_code TEXT REFERENCES resource(code);
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'sensor'::regclass AND conname = 'sensor_target_check') THEN
        ALTER TABLE sensor ADD CONSTRAINT sensor_target_check
            CHECK ((flow_id IS NULL) <> (entity_code IS NULL) AND (entity_code IS NULL) = (resource_code IS NULL));
    END IF;
END
$$;
CREATE INDEX IF NOT EXISTS sensor_entity_idx ON sensor (entity_code, resource_code);

-- Livraisons SAISIES à la main (stock livré sans capteur de niveau, ou livraison non détectée par le capteur) :
--   ts         : instant de la livraison (le bilan l'arrondit à l'heure) ; quantity : quantité livrée, dans l'unité de la ressource ;
--   unit_price : prix payé par unité, facultatif (absent = « à chiffrer », jamais 0) ; origin : manual (saisie) | simulated (opérateur simulé de la démo).
-- Le prix devient, comme celui d'un plein détecté, deux tarifs dérivés (`plein_d<id>`, `achat_d<id>`) recalculés par flowmon/storage.py.
CREATE TABLE IF NOT EXISTS storage_delivery (
    delivery_id   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_code   TEXT             NOT NULL REFERENCES entity(code),
    resource_code TEXT             NOT NULL REFERENCES resource(code),
    ts            TIMESTAMPTZ      NOT NULL,
    quantity      DOUBLE PRECISION NOT NULL CHECK (quantity > 0),
    unit_price    NUMERIC(14, 6)   CHECK (unit_price > 0),
    priced_by     INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    priced_at     TIMESTAMPTZ,
    origin        TEXT             NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated')),
    created_by    INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ      NOT NULL DEFAULT now(),
    UNIQUE (entity_code, resource_code, ts)
);

-- Relevés de jauge (lecture à la main du niveau d'un stock sans capteur) : ils recalent le niveau déduit
-- (dernier relevé + livraisons - sorties mesurées). `level` = niveau lu à l'instant `ts` ; le bilan horaire le compte au début de l'heure de `ts`.
CREATE TABLE IF NOT EXISTS storage_gauge (
    gauge_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_code   TEXT             NOT NULL REFERENCES entity(code),
    resource_code TEXT             NOT NULL REFERENCES resource(code),
    ts            TIMESTAMPTZ      NOT NULL,
    level         DOUBLE PRECISION NOT NULL CHECK (level >= 0),
    origin        TEXT             NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated')),
    created_by    INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at    TIMESTAMPTZ      NOT NULL DEFAULT now(),
    UNIQUE (entity_code, resource_code, ts)
);
