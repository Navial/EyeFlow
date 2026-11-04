-- Migration 004 : relevés de niveau des stocks (citerne, silo) et remplissages à chiffrer.
-- Idempotente (voir 002_auth.sql) ; MÊME contenu que db/schema.sql, section 6 : toute modification se fait aux deux endroits.

-- Relevés de niveau d'un stock (citerne, silo) : valeur d'un capteur de niveau, ou niveau simulé.
-- `ts` = début de l'heure, `level` = niveau À LA FIN de cette heure (même convention que v_storage_level, donc les deux
-- se comparent heure par heure). Un stock sans capteur de niveau n'a pas de relevés : son niveau est alors calculé
-- (v_storage_level, entrées - sorties).
CREATE TABLE IF NOT EXISTS storage_reading (
    entity_code   TEXT             NOT NULL REFERENCES entity(code),
    resource_code TEXT             NOT NULL REFERENCES resource(code),
    ts            TIMESTAMPTZ      NOT NULL,
    level         DOUBLE PRECISION NOT NULL CHECK (level >= 0),
    origin        TEXT             NOT NULL DEFAULT 'sensor' CHECK (origin IN ('sensor', 'simulated', 'manual')),
    PRIMARY KEY (entity_code, resource_code, ts)
);

-- Remplissages détectés (le niveau a monté plus que le bruit du capteur) et leur prix.
--   quantity   : volume ajouté = hausse du niveau + sortie mesurée pendant ces heures ; hours = durée (heures consécutives fusionnées) ;
--   status     : pending = prix à saisir ; priced = prix connu ; dismissed = « ce n'est pas une livraison » ;
--   unit_price : prix payé par unité de la ressource (€/L), devise du site.
-- Le coût n'est PAS stocké ailleurs : le prix du plein devient deux tarifs dérivés (`plein_<id>` pour la valeur du stock au
-- prix moyen, `achat_<id>` pour l'achat), recalculés par flowmon/storage.py : les vues de coûts n'ont rien de spécial à savoir.
CREATE TABLE IF NOT EXISTS storage_refill (
    refill_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    entity_code   TEXT             NOT NULL REFERENCES entity(code),
    resource_code TEXT             NOT NULL REFERENCES resource(code),
    ts            TIMESTAMPTZ      NOT NULL,
    quantity      DOUBLE PRECISION NOT NULL CHECK (quantity > 0),
    hours         SMALLINT         NOT NULL DEFAULT 1 CHECK (hours >= 1),
    level_before  DOUBLE PRECISION,
    level_after   DOUBLE PRECISION,
    status        TEXT             NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'priced', 'dismissed')),
    unit_price    NUMERIC(14, 6)   CHECK (unit_price >= 0),
    priced_by     INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    priced_at     TIMESTAMPTZ,
    detected_at   TIMESTAMPTZ      NOT NULL DEFAULT now(),
    origin        TEXT             NOT NULL DEFAULT 'detected' CHECK (origin IN ('detected', 'simulated')),
    UNIQUE (entity_code, resource_code, ts),
    CHECK ((status = 'priced') = (unit_price IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS storage_refill_status_idx ON storage_refill (status, ts);
