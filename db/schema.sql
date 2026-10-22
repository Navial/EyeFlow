-- =====================================================================
-- Fixolite — Monitoring des flux d'une usine · Schéma de base (POC)
-- PostgreSQL 15+ avec l'extension TimescaleDB 2.13+
--
-- Principe : 1 installation = 1 usine = 1 base de données.
--   Section 1  Configuration (alimentée par le fichier YAML, via un loader)
--   Section 2  Mesures       (simulateur d'abord, capteurs ensuite)
--   Section 3  TimescaleDB   (hypertable, compression, agrégat journalier)
--   Section 4  Vues          (diagramme, coûts, moyennes, rendements)
--
-- Installation : psql -d <base> -f schema.sql
--   (sans --single-transaction : les agrégats continus ne s'y exécutent pas)
--
-- Conventions
--   * Une mesure = la QUANTITÉ écoulée pendant l'intervalle qui COMMENCE à `ts`
--     (14:00 = consommation de 14:00 à 15:00), dans l'unité de la ressource
--     (kWh, m³, L, kg...). Ce sont des quantités, pas des puissances.
--   * Les coûts ne sont JAMAIS stockés : ils sont calculés à la lecture
--     (vue v_flow_cost) avec le tarif en vigueur à l'heure locale du site.
--     Un changement de prix ne réécrit donc aucun historique.
--   * Un échange dans les deux sens (radiateur <-> formeuse) = 2 flux orientés.
--   * Ce qui quitte le système (pertes) va vers une entité de kind 'sink'
--     via un flux is_loss = TRUE.
--   * Retirer une machine du YAML ne supprime rien : active = FALSE
--     (l'historique des mesures est conservé).
-- =====================================================================


-- =====================================================================
-- SECTION 1 — CONFIGURATION
-- =====================================================================

-- Une seule ligne (une usine par base). Le loader doit la créer en premier :
-- les vues de coûts s'appuient sur site.timezone.
CREATE TABLE site (
    id                        BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    code                      TEXT    NOT NULL UNIQUE,
    name                      TEXT    NOT NULL,
    timezone                  TEXT    NOT NULL DEFAULT 'Europe/Brussels',
    currency                  CHAR(3) NOT NULL DEFAULT 'EUR',
    sampling_interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (sampling_interval_minutes > 0)
);

-- Ressource échangée : électricité, eau, air comprimé, vapeur...
-- L'unité est celle des mesures et des tarifs.
CREATE TABLE resource (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    unit        TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT 'utility'
                CHECK (category IN ('energy', 'water', 'utility', 'material')),
    color       TEXT NOT NULL CHECK (color ~ '^#[0-9A-Fa-f]{6}$'),  -- couleur des flèches
    description TEXT
);

-- Hiérarchie de l'usine (usine > atelier > ...) : sert aux niveaux de zoom.
CREATE TABLE zone (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    parent_code TEXT REFERENCES zone(code),
    description TEXT
);

-- Nœud du graphe.
--   source        : produit ou fournit (panneau solaire, réseau, eau de ville, pluie...)
--   machine       : consomme et/ou produit (chaudière, compresseur, formeuse...)
--   distribution  : simple répartiteur sans transformation (tableau électrique)
--   sink          : sortie du système (pertes, égout...)
CREATE TABLE entity (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('source', 'machine', 'distribution', 'sink')),
    type        TEXT,                                   -- libellé libre : compresseur, chaudière...
    zone_code   TEXT REFERENCES zone(code),
    description TEXT,
    attributes  JSONB NOT NULL DEFAULT '{}',            -- métadonnées libres (puissance, marque...)
    display     JSONB NOT NULL DEFAULT '{}',            -- aide au dessin (x, y, icône...)
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    retired_at  TIMESTAMPTZ
);

-- Flux orienté entre deux entités, pour UNE ressource (= une flèche du diagramme).
--   measurement_mode : measured (capteur), estimated, computed (déduit d'un bilan)
CREATE TABLE flow (
    flow_id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code             TEXT NOT NULL UNIQUE,              -- clé stable utilisée par le YAML
    from_entity      TEXT NOT NULL REFERENCES entity(code),
    to_entity        TEXT NOT NULL REFERENCES entity(code),
    resource_code    TEXT NOT NULL REFERENCES resource(code),
    name             TEXT,
    is_loss          BOOLEAN NOT NULL DEFAULT FALSE,
    measurement_mode TEXT NOT NULL DEFAULT 'measured'
                     CHECK (measurement_mode IN ('measured', 'estimated', 'computed')),
    description      TEXT,
    active           BOOLEAN NOT NULL DEFAULT TRUE,
    retired_at       TIMESTAMPTZ,
    CHECK (from_entity <> to_entity)
);

-- Capteurs (à installer après le POC). Un flux peut avoir plusieurs capteurs
-- au fil du temps (remplacement).
CREATE TABLE sensor (
    sensor_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code         TEXT NOT NULL UNIQUE,
    flow_id      INTEGER NOT NULL REFERENCES flow(flow_id),
    model        TEXT,
    protocol     TEXT NOT NULL
                 CHECK (protocol IN ('simulated', 'manual', 'modbus', 'mqtt', 'mbus', 'api', 'pulse', 'other')),
    connection   JSONB NOT NULL DEFAULT '{}',           -- adresse, registre, topic...
    status       TEXT NOT NULL DEFAULT 'planned'
                 CHECK (status IN ('planned', 'installed', 'simulated', 'faulty', 'removed')),
    installed_at DATE,
    notes        TEXT
);

-- Rendement nominal d'une machine : unités de sortie par unité d'entrée.
-- Sert à détecter les pertes cachées (écart entre rendement réel et nominal).
CREATE TABLE conversion (
    entity_code     TEXT NOT NULL REFERENCES entity(code),
    input_resource  TEXT NOT NULL REFERENCES resource(code),
    output_resource TEXT NOT NULL REFERENCES resource(code),
    nominal_ratio   DOUBLE PRECISION NOT NULL CHECK (nominal_ratio > 0),
    note            TEXT,
    PRIMARY KEY (entity_code, input_resource, output_resource)
);

-- Tarifs, avec historique de validité. Portée (du plus précis au plus général) :
--   flow_id renseigné   -> ce flux uniquement (ex. injection du solaire, revenu)
--   entity_code renseigné -> tous les flux SORTANT de cette entité source (ex. eau de ville)
--   ni l'un ni l'autre  -> prix par défaut de la ressource
-- Le plus précis gagne ; à portée égale, le plus récent (valid_from).
CREATE TABLE tariff (
    tariff_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE,
    resource_code TEXT NOT NULL REFERENCES resource(code),
    entity_code   TEXT REFERENCES entity(code),
    flow_id       INTEGER REFERENCES flow(flow_id),
    is_revenue    BOOLEAN NOT NULL DEFAULT FALSE,       -- TRUE : le montant est un revenu (coût négatif)
    valid_from    TIMESTAMPTZ NOT NULL,
    valid_to      TIMESTAMPTZ,                          -- NULL = en vigueur
    description   TEXT,
    CHECK (entity_code IS NULL OR flow_id IS NULL),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

-- Prix par plage horaire (heures pleines / creuses, week-end...).
-- Heures LOCALES du site ; end_hour est exclusive (22 -> 24 = de 22:00 à minuit).
-- Une plage qui passe minuit s'écrit en deux lignes (22-24 puis 0-7).
-- Le loader doit vérifier que les plages couvrent les 24 h des 7 jours.
CREATE TABLE tariff_period (
    period_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tariff_id    INTEGER NOT NULL REFERENCES tariff(tariff_id) ON DELETE CASCADE,
    period_name  TEXT NOT NULL,                         -- HP, HC...
    days_of_week SMALLINT[] NOT NULL DEFAULT '{1,2,3,4,5,6,7}',  -- ISO : 1 = lundi ... 7 = dimanche
    start_hour   SMALLINT NOT NULL CHECK (start_hour BETWEEN 0 AND 23),
    end_hour     SMALLINT NOT NULL CHECK (end_hour BETWEEN 1 AND 24),
    unit_price   NUMERIC(14, 6) NOT NULL CHECK (unit_price >= 0),   -- devise du site / unité de la ressource
    CHECK (end_hour > start_hour)
);

-- Trace des chargements de configuration (audit / retour arrière).
CREATE TABLE config_load (
    id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    sha256    TEXT NOT NULL,
    content   JSONB NOT NULL
);

CREATE INDEX ON entity (zone_code);
CREATE INDEX ON flow (from_entity);
CREATE INDEX ON flow (to_entity);
CREATE INDEX ON flow (resource_code);
CREATE INDEX ON tariff (resource_code, valid_from);
CREATE INDEX ON sensor (flow_id);


-- =====================================================================
-- SECTION 2 — MESURES
-- =====================================================================

-- Format « long » : une ligne par flux et par intervalle. Ajouter une ressource
-- ou une machine ne modifie jamais ce schéma.
CREATE TABLE measurement (
    ts       TIMESTAMPTZ      NOT NULL,                 -- début de l'intervalle
    flow_id  INTEGER          NOT NULL REFERENCES flow(flow_id),
    quantity DOUBLE PRECISION NOT NULL CHECK (quantity >= 0),
    quality  SMALLINT         NOT NULL DEFAULT 0,       -- 0 OK, 1 estimée/interpolée, 2 suspecte
    origin   TEXT             NOT NULL DEFAULT 'sensor'
             CHECK (origin IN ('sensor', 'simulated', 'manual', 'computed')),
    PRIMARY KEY (flow_id, ts)
);


-- =====================================================================
-- SECTION 3 — TIMESCALEDB
-- =====================================================================
-- [[TIMESCALE:BEGIN]]
CREATE EXTENSION IF NOT EXISTS timescaledb;

SELECT create_hypertable('measurement', 'ts',
                         chunk_time_interval => INTERVAL '1 month',
                         if_not_exists => TRUE);

-- Compression des données anciennes. Aucune politique de rétention : on garde
-- tout l'historique pour l'analyse à long terme.
ALTER TABLE measurement SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'flow_id',
    timescaledb.compress_orderby   = 'ts DESC'
);
SELECT add_compression_policy('measurement', INTERVAL '90 days', if_not_exists => TRUE);

-- Agrégat journalier (jours calendaires LOCAUX). À adapter si le fuseau du site
-- n'est pas Europe/Brussels. Les moyennes par semaine, mois et année sont
-- calculées par la vue v_flow_period_stats à partir de cet agrégat.
CREATE MATERIALIZED VIEW measurement_daily
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT time_bucket(INTERVAL '1 day', ts, 'Europe/Brussels') AS day_start,
       flow_id,
       SUM(quantity) AS total_quantity,
       MIN(quantity) AS min_quantity,
       MAX(quantity) AS max_quantity,
       COUNT(*)      AS samples
FROM measurement
GROUP BY day_start, flow_id
WITH NO DATA;

SELECT add_continuous_aggregate_policy('measurement_daily',
    start_offset      => INTERVAL '7 days',
    end_offset        => INTERVAL '1 hour',
    schedule_interval => INTERVAL '1 hour',
    if_not_exists     => TRUE);

-- Après un chargement massif de données (simulateur, import) :
--   CALL refresh_continuous_aggregate('measurement_daily', NULL, NULL);
-- [[TIMESCALE:END]]


-- =====================================================================
-- SECTION 4 — VUES
-- =====================================================================

-- Graphe de l'usine : une ligne par flèche, avec unité et couleur.
-- C'est la source du diagramme (nœuds = entity, flèches = cette vue).
CREATE VIEW v_flow_graph AS
SELECT f.flow_id, f.code AS flow_code, f.name AS flow_name,
       f.from_entity, fe.name AS from_name, fe.kind AS from_kind, fe.zone_code AS from_zone,
       f.to_entity,   te.name AS to_name,   te.kind AS to_kind,   te.zone_code AS to_zone,
       f.resource_code, r.name AS resource_name, r.unit, r.color,
       f.is_loss, f.measurement_mode
FROM flow f
JOIN entity   fe ON fe.code = f.from_entity
JOIN entity   te ON te.code = f.to_entity
JOIN resource r  ON r.code  = f.resource_code
WHERE f.active AND fe.active AND te.active;

-- « Instant présent » du diagramme : dernière mesure de chaque flux.
CREATE VIEW v_flow_latest AS
SELECT g.*, m.ts, m.quantity
FROM v_flow_graph g
CROSS JOIN LATERAL (
    SELECT ts, quantity
    FROM measurement
    WHERE flow_id = g.flow_id
    ORDER BY ts DESC
    LIMIT 1
) m;

-- Coût (ou revenu, en négatif) de chaque mesure, au tarif en vigueur à l'heure
-- locale. cost = NULL quand aucun tarif ne s'applique (ressources internes :
-- air, vapeur... tant qu'on ne propage pas les coûts le long de la chaîne).
-- Filtrer par ts avant d'agréger : la vue calcule à la demande.
CREATE VIEW v_flow_cost AS
SELECT m.ts, m.flow_id, f.code AS flow_code,
       f.from_entity, f.to_entity, f.resource_code, f.is_loss,
       m.quantity, p.unit_price, p.period_name, p.tariff_code,
       m.quantity * p.unit_price * CASE WHEN p.is_revenue THEN -1 ELSE 1 END AS cost
FROM measurement m
JOIN flow f ON f.flow_id = m.flow_id
CROSS JOIN site s
CROSS JOIN LATERAL (SELECT m.ts AT TIME ZONE s.timezone AS local_ts) lt
LEFT JOIN LATERAL (
    SELECT t.code AS tariff_code, t.is_revenue, tp.period_name, tp.unit_price
    FROM tariff t
    JOIN tariff_period tp ON tp.tariff_id = t.tariff_id
    WHERE t.resource_code = f.resource_code
      AND (   t.flow_id = f.flow_id
           OR (t.flow_id IS NULL AND t.entity_code = f.from_entity)
           OR (t.flow_id IS NULL AND t.entity_code IS NULL))
      AND m.ts >= t.valid_from
      AND (t.valid_to IS NULL OR m.ts < t.valid_to)
      AND EXTRACT(ISODOW FROM lt.local_ts)::smallint = ANY (tp.days_of_week)
      AND EXTRACT(HOUR   FROM lt.local_ts) >= tp.start_hour
      AND EXTRACT(HOUR   FROM lt.local_ts) <  tp.end_hour
    ORDER BY CASE WHEN t.flow_id     IS NOT NULL THEN 3
                  WHEN t.entity_code IS NOT NULL THEN 2
                  ELSE 1 END DESC,
             t.valid_from DESC
    LIMIT 1
) p ON TRUE;

-- Coût de ce que consomme chaque machine, par heure et par ressource.
-- Attention : valorise la consommation (vue « machine »). Ne pas l'additionner
-- à v_site_bill, qui représente la facture réelle (même énergie, vue « achat »).
CREATE VIEW v_entity_input_cost AS
SELECT c.ts, c.to_entity AS entity_code, c.resource_code,
       SUM(c.quantity) AS quantity, SUM(c.cost) AS cost
FROM v_flow_cost c
JOIN entity e ON e.code = c.to_entity AND e.kind = 'machine'
GROUP BY c.ts, c.to_entity, c.resource_code;

-- Facture réelle du site : flux sortant des sources (achats, injection en revenu).
-- Somme de cost = dépense nette sur la période filtrée.
CREATE VIEW v_site_bill AS
SELECT c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
FROM v_flow_cost c
JOIN entity e ON e.code = c.from_entity AND e.kind = 'source';

-- Totaux et moyennes par flux, par semaine / mois / année (calendrier local).
--   avg_daily_quantity  : quantité moyenne par jour (jours avec données)
--   avg_hourly_quantity : quantité moyenne par mesure
CREATE VIEW v_flow_period_stats AS
WITH d AS (
    SELECT (md.day_start AT TIME ZONE s.timezone)::date AS local_day,
           md.flow_id, md.total_quantity, md.samples
    FROM measurement_daily md
    CROSS JOIN site s
)
SELECT p.period,
       date_trunc(p.period, d.local_day::timestamp)::date AS period_start,
       d.flow_id,
       SUM(d.total_quantity)                          AS total_quantity,
       SUM(d.total_quantity) / COUNT(*)               AS avg_daily_quantity,
       SUM(d.total_quantity) / NULLIF(SUM(d.samples), 0) AS avg_hourly_quantity
FROM d
CROSS JOIN (VALUES ('week'), ('month'), ('year')) AS p(period)
GROUP BY p.period, date_trunc(p.period, d.local_day::timestamp), d.flow_id;

-- Rendement réel vs nominal, par jour. Le « rendement réel » ne compte que la
-- sortie utile (flux is_loss exclus) : un ratio_vs_nominal < 1 révèle des pertes
-- (fuites d'air, déperditions, encrassement...).
CREATE VIEW v_conversion_efficiency_daily AS
WITH flow_day AS (
    SELECT md.day_start, f.from_entity, f.to_entity, f.resource_code, f.is_loss, md.total_quantity
    FROM measurement_daily md
    JOIN flow f ON f.flow_id = md.flow_id
)
SELECT i.day_start, c.entity_code, c.input_resource, c.output_resource, c.nominal_ratio,
       i.qty AS input_quantity,
       o.qty AS useful_output_quantity,
       o.qty / NULLIF(i.qty, 0) AS actual_ratio,
       o.qty / NULLIF(i.qty, 0) / c.nominal_ratio AS ratio_vs_nominal
FROM conversion c
JOIN (SELECT day_start, to_entity AS entity_code, resource_code, SUM(total_quantity) AS qty
      FROM flow_day GROUP BY 1, 2, 3) i
  ON i.entity_code = c.entity_code AND i.resource_code = c.input_resource
JOIN (SELECT day_start, from_entity AS entity_code, resource_code, SUM(total_quantity) AS qty
      FROM flow_day WHERE NOT is_loss GROUP BY 1, 2, 3) o
  ON o.entity_code = c.entity_code AND o.resource_code = c.output_resource
 AND o.day_start = i.day_start;
