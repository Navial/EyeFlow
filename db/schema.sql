-- =====================================================================
-- Fixolite — Monitoring des flux d'une usine · Schéma de base (POC)
-- PostgreSQL 15+ avec l'extension TimescaleDB 2.13+
--
-- Principe : 1 installation = 1 usine = 1 base de données.
--   Section 1  Configuration (alimentée par le fichier YAML, via un loader)
--   Section 2  Mesures       (simulateur d'abord, capteurs ensuite)
--   Section 3  TimescaleDB   (hypertable, compression, agrégat journalier)
--   Section 4  Vues          (diagramme, coûts, moyennes, rendements)
--   Section 5  Comptes       (rôles, utilisateurs, sessions : authentification)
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
--   * Ce qui quitte le système (pertes) est un flux is_loss = TRUE vers une entité de la zone « sortie » (zone.boundary = 'out').
--   * Il n'y a PAS de « rôle » d'entité (source, machine, stock...) : tout est un équipement, la nature se lit dans les
--     lignes de flux (flow.usage). Retiré le 11 nov. 2026 (retours Fixolite) ; voir NOTES_G.md.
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
    -- Noms traduits {"en": ..., "fr": ..., "it": ...} (NULL = texte unique pour toutes les langues). `name` garde l'anglais
    -- s'il est fourni, sinon le texte donné. Idem pour resource, zone, entity et flow (+ description_i18n).
    -- Doit rester identique à db/migrations/003_i18n_names.sql (base déjà créée).
    name_i18n                 JSONB   CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),
    timezone                  TEXT    NOT NULL DEFAULT 'Europe/Brussels',
    currency                  CHAR(3) NOT NULL DEFAULT 'EUR',
    sampling_interval_minutes INTEGER NOT NULL DEFAULT 60 CHECK (sampling_interval_minutes > 0)
);

-- Ressource échangée : électricité, eau, air comprimé, vapeur...
-- L'unité est celle des mesures et des tarifs.
CREATE TABLE resource (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    name_i18n   JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    unit        TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT 'utility'
                CHECK (category IN ('energy', 'water', 'utility', 'material')),
    color       TEXT NOT NULL CHECK (color ~ '^#[0-9A-Fa-f]{6}$'),  -- couleur des flèches
    description TEXT,
    -- Pictogramme affiché dans l'application (nom du catalogue de l'interface : 'zap', 'droplet'...).
    -- Optionnel : sans lui, l'interface en choisit un d'après la catégorie.
    icon        TEXT CHECK (icon ~ '^[a-z0-9-]+$'),
    -- Comment la ressource est valorisée en euros en temps réel dans le diagramme :
    --   'tariff' : au tarif en vigueur (grille HP/HC ou prix du marché, voir v_flow_cost) ;
    --   NULL     : pas de valeur en euros affichée. (Plus tard : 'orders' = prix saisis par commande / livraison.)
    -- Doit rester identique à db/migrations/001_resource_icon_valuation.sql (base déjà créée).
    valuation   TEXT CHECK (valuation IN ('tariff')),
    -- Ordre d'affichage (menus, légendes) : rang dans le fichier d'usine, réécrit par le glisser-déposer de l'interface.
    -- Doit rester identique à db/migrations/007_display_order.sql (base déjà créée).
    position    INTEGER NOT NULL DEFAULT 0
);

-- Ordre d'affichage des groupes de ressources (resource.category). Les groupes sont une liste fixe ; seul leur ordre se choisit
-- (clé `groups` du fichier d'usine).
CREATE TABLE resource_group (
    code     TEXT PRIMARY KEY CHECK (code IN ('energy', 'water', 'utility', 'material')),
    position INTEGER NOT NULL DEFAULT 0
);
INSERT INTO resource_group (code, position) VALUES ('energy', 0), ('utility', 1), ('water', 2), ('material', 3);

-- Séries de prix horaires (prix du marché). Le prix est exprimé dans la devise du site PAR UNITÉ
-- de la ressource (ex. €/kWh : un prix de marché en €/MWh est divisé par 1000 à l'import, et les
-- 4 quarts d'heure du marché day-ahead sont moyennés en un prix horaire). Un tarif « indexé »
-- (tariff.series_code) lit cette série.
CREATE TABLE price_series (
    series_code   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    resource_code TEXT NOT NULL REFERENCES resource(code),
    description   TEXT,
    origin        TEXT NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'app'))     -- fichier d'usine ou créée dans l'application
);

-- Un prix par heure (début d'intervalle, comme les mesures). Un prix peut être négatif (surplus
-- de solaire sur le marché). Une heure sans prix donne un coût NULL : le trou reste visible.
CREATE TABLE price_hourly (
    series_code TEXT NOT NULL REFERENCES price_series(series_code),
    ts          TIMESTAMPTZ NOT NULL,
    price       NUMERIC(14, 6) NOT NULL,
    origin      TEXT NOT NULL DEFAULT 'api' CHECK (origin IN ('api', 'simulated', 'manual')),
    PRIMARY KEY (series_code, ts)
);

-- Hiérarchie de l'usine (usine > atelier > ...) : sert aux niveaux de zoom.
CREATE TABLE zone (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    name_i18n   JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    parent_code TEXT REFERENCES zone(code),
    description TEXT,
    -- Frontière de l'usine : 'in' = extérieur d'où l'on reçoit (réseau, fournisseurs ; reçoit aussi l'injection du surplus),
    -- 'out' = extérieur où l'on envoie (pertes, rejets, expédition). NULL = zone intérieure.
    -- Doit rester identique à db/migrations/005_no_roles.sql (base déjà créée).
    boundary    TEXT CHECK (boundary IN ('in', 'out')),
    position    INTEGER NOT NULL DEFAULT 0              -- ordre d'affichage (voir resource.position)
);

-- Nœud du graphe (un « équipement » : réseau, machine, cuve, sortie... sans rôle prédéfini).
CREATE TABLE entity (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    name_i18n   JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    zone_code   TEXT REFERENCES zone(code),
    description TEXT,                                   -- documentation de l'équipement (mini-Markdown, une seule langue)
    display     JSONB NOT NULL DEFAULT '{}',            -- aide au dessin (x, y, icône...)
    active      BOOLEAN NOT NULL DEFAULT TRUE,
    retired_at  TIMESTAMPTZ,
    position    INTEGER NOT NULL DEFAULT 0              -- ordre d'affichage (voir resource.position)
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
    name_i18n        JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    is_loss          BOOLEAN NOT NULL DEFAULT FALSE,
    measurement_mode TEXT NOT NULL DEFAULT 'measured'
                     CHECK (measurement_mode IN ('measured', 'estimated', 'computed')),
    description      TEXT,
    description_i18n JSONB CHECK (description_i18n IS NULL OR jsonb_typeof(description_i18n) = 'object'),
    -- Comment l'entité DE DESTINATION utilise ce flux (son « Input ») :
    --   consumption : elle le consomme (défaut) ; transit : il traverse sans être consommé (tableau, circuit d'eau) ;
    --   storage : il alimente un stock (niveau = entrées « stockage » - sorties, voir v_storage_level).
    -- max_quantity : consommation maximale par heure (consumption) ou capacité du stock (storage), dans l'unité de la
    -- ressource. Plusieurs entrées « stockage » d'une même ressource alimentent le MÊME stock ; la capacité n'est donnée qu'une fois.
    -- Doit rester identique à db/migrations/005_no_roles.sql (base déjà créée).
    usage            TEXT NOT NULL DEFAULT 'consumption' CHECK (usage IN ('consumption', 'transit', 'storage')),
    max_quantity     DOUBLE PRECISION CHECK (max_quantity > 0),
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
-- Le plus précis gagne ; à portée égale, le tarif du scénario demandé, puis le plus récent (valid_from).
--
-- Deux façons de fixer le prix :
--   * plages horaires fixes : lignes de tariff_period (heures pleines / creuses, week-end...)
--   * tarif INDEXÉ : series_code renseigné ; prix = prix de la série x series_multiplier + series_adder
--     (l'ajout couvre marge du fournisseur, réseau et taxes) ; pas de ligne tariff_period.
--
-- Un tarif = UNE VERSION d'un prix : à partir de `valid_from` (jusqu'à `valid_to`, vide = en vigueur) pour une ressource, sur
-- une portée (tout le site, un équipement source, ou un flux). Changer un prix, c'est ajouter une version : l'historique n'est jamais réécrit.
-- À portée égale la version qui a commencé le plus récemment (et couvre l'heure) l'emporte.
--   rhythm : fixed (valeur datée) | schedule (grille horaire HP/HC) | market (série de prix + coefficient) |
--            period (valeur par période, ex. indice mensuel) | delivery (prix de chaque livraison, dérivé des pleins)
--   origin : file (fichier d'usine) | app (saisi dans l'application) | delivery (dérivé, géré par flowmon/storage.py)
--   status : estimated (provisoire, en attente de la facture) | confirmed
CREATE TABLE tariff (
    tariff_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE,
    resource_code TEXT NOT NULL REFERENCES resource(code),
    entity_code   TEXT REFERENCES entity(code),
    flow_id       INTEGER REFERENCES flow(flow_id),
    is_revenue    BOOLEAN NOT NULL DEFAULT FALSE,       -- TRUE : le montant est un revenu (coût négatif)
    series_code   TEXT REFERENCES price_series(series_code),
    series_multiplier NUMERIC(14, 6) NOT NULL DEFAULT 1,
    series_adder      NUMERIC(14, 6) NOT NULL DEFAULT 0,
    valid_from    TIMESTAMPTZ NOT NULL,
    valid_to      TIMESTAMPTZ,                          -- NULL = en vigueur
    description   TEXT,
    label         TEXT,                                 -- nom lisible (« Contrat Engie 2026 »)
    rhythm        TEXT NOT NULL DEFAULT 'fixed' CHECK (rhythm IN ('fixed', 'schedule', 'market', 'period', 'delivery')),
    origin        TEXT NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'app', 'delivery')),
    status        TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('estimated', 'confirmed')),
    created_by    INTEGER,                              -- clé étrangère vers app_user ajoutée plus bas (app_user est créé après, dans le bloc GLOBAL)
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (entity_code IS NULL OR flow_id IS NULL),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);

-- Prix par plage horaire (heures pleines / creuses, week-end...). Absent pour un tarif indexé.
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
-- ou un équipement ne modifie jamais ce schéma.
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
       f.from_entity, fe.name AS from_name, fe.zone_code AS from_zone,
       f.to_entity,   te.name AS to_name,   te.zone_code AS to_zone,
       f.resource_code, r.name AS resource_name, r.unit, r.color,
       f.is_loss, f.measurement_mode, f.usage, f.max_quantity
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

-- Coût (ou revenu, en négatif) de chaque mesure, au prix en
-- vigueur à l'heure locale. cost = NULL quand aucun tarif ne s'applique (ressources internes :
-- air, vapeur... tant qu'on ne propage pas les coûts) ou quand le prix horaire d'un tarif
-- indexé manque. Filtrer par ts avant d'agréger : la vue calcule à la demande.
-- Choix du tarif, par ordre de priorité : portée la plus précise (flux > entité source >
-- ressource), puis la version qui a commencé le plus récemment.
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
    SELECT t.code AS tariff_code, t.is_revenue,
           COALESCE(tp.period_name, 'spot') AS period_name,
           CASE WHEN t.series_code IS NOT NULL
                THEN ph.price * t.series_multiplier + t.series_adder
                ELSE tp.unit_price END AS unit_price
    FROM tariff t
    LEFT JOIN tariff_period tp
           ON tp.tariff_id = t.tariff_id
          AND EXTRACT(ISODOW FROM lt.local_ts)::smallint = ANY (tp.days_of_week)
          AND EXTRACT(HOUR   FROM lt.local_ts) >= tp.start_hour
          AND EXTRACT(HOUR   FROM lt.local_ts) <  tp.end_hour
    LEFT JOIN price_hourly ph
           ON ph.series_code = t.series_code
          AND ph.ts = date_trunc('hour', m.ts AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
    WHERE t.resource_code = f.resource_code
      AND (   t.flow_id = f.flow_id
           OR (t.flow_id IS NULL AND t.entity_code = f.from_entity)
           OR (t.flow_id IS NULL AND t.entity_code IS NULL))
      AND m.ts >= t.valid_from
      AND (t.valid_to IS NULL OR m.ts < t.valid_to)
      AND (t.series_code IS NOT NULL OR tp.period_id IS NOT NULL)
    ORDER BY CASE WHEN t.flow_id     IS NOT NULL THEN 3
                  WHEN t.entity_code IS NOT NULL THEN 2
                  ELSE 1 END DESC,
             t.valid_from DESC
    LIMIT 1
) p ON TRUE;

-- Coût de ce que consomme chaque équipement, par heure et par ressource.
-- Attention : valorise la consommation (vue « équipement »). Ne pas l'additionner
-- à v_site_bill, qui représente la facture réelle (même énergie, vue « achat »).
CREATE VIEW v_entity_input_cost AS
SELECT c.ts, c.to_entity AS entity_code, c.resource_code,
       SUM(c.quantity) AS quantity, SUM(c.cost) AS cost
FROM v_flow_cost c
JOIN flow f   ON f.flow_id = c.flow_id AND f.usage = 'consumption' AND NOT f.is_loss
JOIN entity e ON e.code = c.to_entity
LEFT JOIN zone z ON z.code = e.zone_code
WHERE z.boundary IS NULL
GROUP BY c.ts, c.to_entity, c.resource_code;

-- Facture réelle du site : flux échangés avec une zone frontière « in » (achats ; injection du surplus en revenu).
-- Somme de cost = dépense nette sur la période filtrée.
CREATE VIEW v_site_bill AS
SELECT c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
FROM v_flow_cost c
JOIN entity fe ON fe.code = c.from_entity LEFT JOIN zone fz ON fz.code = fe.zone_code
JOIN entity te ON te.code = c.to_entity   LEFT JOIN zone tz ON tz.code = te.zone_code
WHERE fz.boundary = 'in' OR tz.boundary = 'in';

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

-- Niveau de chaque stock (silo, cuve) : niveau initial + cumul des (entrées - sorties).
-- Un stock = (entité, ressource) qui a au moins une entrée d'usage « stockage » ; sa capacité est le max_quantity de cette entrée.
-- Le niveau initial est fixé en dur à la moitié de la capacité (0 sans capacité), compté à la première mesure en
-- base. Sans capteur de niveau, ce cumul peut dériver avec le temps : recaler au besoin.
CREATE VIEW v_storage_level AS
WITH stock AS (
    SELECT to_entity AS entity_code, resource_code, max(max_quantity) AS capacity
    FROM flow WHERE active AND usage = 'storage' GROUP BY 1, 2
), net AS (
    SELECT m.ts, s.entity_code, s.resource_code,
           SUM(CASE WHEN f.to_entity = s.entity_code THEN m.quantity ELSE -m.quantity END) AS net_change
    FROM stock s
    JOIN flow f ON f.resource_code = s.resource_code
               AND ((f.to_entity = s.entity_code AND f.usage = 'storage') OR f.from_entity = s.entity_code)
    JOIN measurement m ON m.flow_id = f.flow_id
    GROUP BY m.ts, s.entity_code, s.resource_code
)
SELECT n.ts, n.entity_code, n.resource_code, n.net_change,
       COALESCE(0.5 * s.capacity, 0)
         + SUM(n.net_change) OVER (PARTITION BY n.entity_code, n.resource_code ORDER BY n.ts) AS level,
       s.capacity
FROM net n
JOIN stock s ON s.entity_code = n.entity_code AND s.resource_code = n.resource_code;

-- [[GLOBAL:BEGIN]]  (tables communes à tous les projets : elles restent dans le schéma `public` ; voir flowmon/projects.py)
-- Extensions de la recherche (documentation) : communes à la base, installées dans `public` (db/migrations/008_wiki_extensions.sql).
CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;
CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;
-- =====================================================================
-- SECTION 5 — COMPTES ET AUTHENTIFICATION (identique à db/migrations/002_auth.sql)
-- =====================================================================
-- Hors TimescaleDB : tables ordinaires. Les permissions de chaque rôle sont déclarées dans le code
-- (flowmon/auth/permissions.py), pas en base.

-- Rôles : le code est référencé par app_user.role ; le libellé est en anglais (traduit côté interface).
CREATE TABLE IF NOT EXISTS role (
    code  TEXT PRIMARY KEY CHECK (code ~ '^[a-z]+$'),
    label TEXT NOT NULL
);
INSERT INTO role (code, label) VALUES
    ('admin',   'Administrator'),
    ('manager', 'Manager'),
    ('ouvrier', 'Worker'),
    ('viewer',  'Viewer')
ON CONFLICT (code) DO NOTHING;

-- Utilisateurs. `pending` = inscrit mais pas encore validé par un admin ; `disabled` = accès coupé.
-- L'e-mail est stocké en minuscules (contrainte, pas seulement convention). password_hash : voir flowmon/auth/passwords.py
-- (format `scrypt$n$r$p$sel$hash`). must_change_password : mot de passe temporaire à changer à la prochaine connexion.
CREATE TABLE IF NOT EXISTS app_user (
    id                   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email                TEXT        NOT NULL UNIQUE CHECK (email = lower(email)),
    display_name         TEXT        NOT NULL,
    password_hash        TEXT        NOT NULL,
    role                 TEXT        NOT NULL DEFAULT 'viewer' REFERENCES role(code),
    status               TEXT        NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'disabled')),
    language             TEXT        CHECK (language IN ('en', 'fr', 'it')),     -- NULL = pas de préférence enregistrée
    must_change_password BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    approved_at          TIMESTAMPTZ,
    approved_by          INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    last_login_at        TIMESTAMPTZ
);

-- Sessions : seul le hachage SHA-256 (hexadécimal) du jeton du cookie est stocké, jamais le jeton lui-même.
CREATE TABLE IF NOT EXISTS app_session (
    token_hash   TEXT        PRIMARY KEY,
    user_id      INTEGER     NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at   TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS app_session_user_idx    ON app_session (user_id);
CREATE INDEX IF NOT EXISTS app_session_expires_idx ON app_session (expires_at);

-- `session_id` : identifiant OPAQUE d'une session, exposé par l'API d'administration (jamais `token_hash`, qui dérive du jeton du cookie).
-- Les sessions déjà ouvertes en reçoivent un à l'ajout de la colonne (valeur par défaut volatile : une valeur par ligne).
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS session_id TEXT NOT NULL DEFAULT gen_random_uuid()::text;
CREATE UNIQUE INDEX IF NOT EXISTS app_session_session_id_key ON app_session (session_id);
-- IP du visiteur au moment de la connexion et navigateur (tronqué à 200 caractères par l'application) ; NULL pour les sessions antérieures.
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS ip TEXT;
ALTER TABLE app_session ADD COLUMN IF NOT EXISTS user_agent TEXT;

-- Projets (usines) : un projet = un schéma PostgreSQL qui contient toutes les tables de configuration et de mesures.
-- Le projet par défaut (is_default) est le schéma `public` (les tables d'avant les projets). Identique à db/migrations/006_projects.sql.
CREATE TABLE IF NOT EXISTS project (
    code        TEXT        PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{0,29}$'),
    name        TEXT        NOT NULL,
    schema_name TEXT        NOT NULL UNIQUE CHECK (schema_name = 'public' OR schema_name ~ '^p_[a-z][a-z0-9_]{0,29}$'),
    config_file TEXT,
    is_default  BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  INTEGER     REFERENCES app_user(id) ON DELETE SET NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS project_one_default ON project (is_default) WHERE is_default;
-- Images de la documentation (migration 010) : communes à tous les projets (même adresse partout).
CREATE TABLE IF NOT EXISTS wiki_image (
    id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name         TEXT        NOT NULL,
    content_type TEXT        NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg', 'image/gif', 'image/webp')),
    data         BYTEA       NOT NULL,
    sha256       TEXT        NOT NULL UNIQUE,
    created_by   INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- Jetons d'ingestion (NOTES_O.md §15.1) : un par collecteur ou usage, au niveau de l'USINE (`project` = code du projet). Le secret (`fmi_` + 32 octets aléatoires en
-- base64 « URL-safe ») n'est affiché qu'à la création et n'est JAMAIS stocké : seul son SHA-256 l'est (haute entropie : pas de sel). `prefix` (8 premiers caractères)
-- sert à reconnaître un jeton dans la liste. Un jeton révoqué (`revoked_at`) ne s'efface pas : il reste dans la liste, refusé. Supprimer l'usine supprime ses jetons.
CREATE TABLE IF NOT EXISTS ingest_token (
    token_id     INTEGER     GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project      TEXT        NOT NULL REFERENCES project(code) ON DELETE CASCADE,
    name         TEXT        NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 80),
    prefix       TEXT        NOT NULL,
    token_hash   TEXT        NOT NULL UNIQUE,
    created_by   INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ,
    revoked_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ingest_token_prefix_idx  ON ingest_token (prefix);
CREATE INDEX IF NOT EXISTS ingest_token_project_idx ON ingest_token (project, created_at DESC);
-- Destinataires des alertes par e-mail (Administration > Notifications) : une liste PAR USINE (`project` = code du projet), tenue par un administrateur. Un destinataire est
-- soit un COMPTE (`user_id` : son nom, son adresse et sa langue sont ceux du compte ; un compte désactivé ne reçoit rien), soit une ADRESSE LIBRE (`email` + `language`).
-- `min_severity` : gravité minimale des alertes reçues. Supprimer le compte, l'usine ou la ligne supprime le destinataire (et l'historique de ses envois).
-- Reprend les anciens réglages personnels (`app_user.alert_email` / `alert_min_severity`, supprimés ensuite) pour chaque usine existante, une seule fois (les colonnes n'existent plus après).
CREATE TABLE IF NOT EXISTS alert_recipient (
    recipient_id INTEGER     GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project      TEXT        NOT NULL REFERENCES project(code) ON DELETE CASCADE,
    user_id      INTEGER     REFERENCES app_user(id) ON DELETE CASCADE,
    email        TEXT        CHECK (email IS NULL OR (email = lower(btrim(email)) AND length(email) BETWEEN 3 AND 254 AND position('@' IN email) > 1)),
    language     TEXT        CHECK (language IN ('fr', 'en', 'it')),
    min_severity TEXT        NOT NULL DEFAULT 'warning' CHECK (min_severity IN ('info', 'warning', 'critical')),
    created_by   INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((user_id IS NULL) <> (email IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS alert_recipient_user_idx  ON alert_recipient (project, user_id) WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS alert_recipient_email_idx ON alert_recipient (project, email) WHERE email IS NOT NULL;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'app_user' AND column_name = 'alert_email') THEN
        EXECUTE 'INSERT INTO alert_recipient (project, user_id, min_severity)
                 SELECT p.code, u.id, u.alert_min_severity FROM app_user u CROSS JOIN project p WHERE u.alert_email
                 ON CONFLICT DO NOTHING';
        ALTER TABLE app_user DROP COLUMN alert_email;
        ALTER TABLE app_user DROP COLUMN IF EXISTS alert_min_severity;
    END IF;
END
$$;
-- Qui a fait quoi, quand, sur quelle usine, avec l'ancienne et la nouvelle valeur. Table COMMUNE à tous les projets, en AJOUT SEUL : le déclencheur
-- ci-dessous refuse UPDATE et DELETE (TRUNCATE reste possible : nettoyage des bases de test). Un superutilisateur PostgreSQL peut le contourner : c'est une
-- protection contre l'erreur et l'abus applicatif, pas contre un administrateur de base.
-- `actor_id` et `project_code` n'ont VOLONTAIREMENT pas de clé étrangère : un compte ou un projet supprimé ne doit pas toucher au journal (un
-- ON DELETE SET NULL serait un UPDATE, refusé par le déclencheur) ; `actor_email` et `actor_name` sont des copies prises au moment de l'action.
CREATE TABLE IF NOT EXISTS audit_log (
    audit_id     BIGINT      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor_id     INTEGER,                                     -- NULL = pas d'auteur (CLI, API sans authentification)
    actor_email  TEXT,
    actor_name   TEXT,
    source       TEXT        NOT NULL DEFAULT 'api' CHECK (source IN ('api', 'cli')),
    category     TEXT        NOT NULL CHECK (category IN ('auth', 'account', 'config', 'data')),
    action       TEXT        NOT NULL,                        -- code stable du catalogue (flowmon/audit.py : ACTIONS)
    project_code TEXT,                                        -- NULL = action commune (comptes)
    target_type  TEXT,
    target_code  TEXT,
    target_label TEXT,
    details      JSONB       NOT NULL DEFAULT '{}'::jsonb,    -- {"changes": {"champ": [ancien, nouveau]}} + paramètres utiles à la phrase affichée ; jamais de secret
    ip           TEXT                                         -- NULL pour la CLI
);
CREATE INDEX IF NOT EXISTS audit_log_ts_idx       ON audit_log (ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_category_idx ON audit_log (category, ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_actor_idx    ON audit_log (actor_id, ts DESC);
CREATE INDEX IF NOT EXISTS audit_log_project_idx  ON audit_log (project_code, ts DESC);

CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log est en ajout seul : % refusé', TG_OP USING ERRCODE = 'restrict_violation';
END;
$$;
CREATE OR REPLACE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
-- [[GLOBAL:END]]

-- Clé étrangère de tariff.created_by (hors du bloc GLOBAL : elle vise la table commune `app_user`, de `public`, visible depuis chaque schéma de projet).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'tariff'::regclass AND conname = 'tariff_created_by_fkey') THEN
        ALTER TABLE tariff ADD CONSTRAINT tariff_created_by_fkey FOREIGN KEY (created_by) REFERENCES app_user(id) ON DELETE SET NULL;
    END IF;
END
$$;

-- Migrations déjà appliquées à CE schéma (utile aux schémas de projet ; le schéma `public` rejoue tout, les scripts étant idempotents).
CREATE TABLE IF NOT EXISTS schema_migration (
    name       TEXT        PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- =====================================================================
-- SECTION 6 — NIVEAUX RELEVÉS ET REMPLISSAGES (identique à db/migrations/004_storage_refills.sql)
-- =====================================================================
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
-- Arborescence (migration 011) : page parente, ordre parmi les pages sœurs, nom stable des pages livrées avec l'application.
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS parent_id INTEGER REFERENCES wiki_page(id) ON DELETE SET NULL;
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0;
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS slug TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS wiki_page_slug_idx ON wiki_page (slug) WHERE slug IS NOT NULL;
-- Fiche d'un équipement (migration 012) : code de l'équipement dont la page est la description (au plus une page par équipement).
ALTER TABLE wiki_page ADD COLUMN IF NOT EXISTS entity_code TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS wiki_page_entity_idx ON wiki_page (entity_code) WHERE entity_code IS NOT NULL;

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
    seed_hash  TEXT,
    PRIMARY KEY (page_id, lang)
);
ALTER TABLE wiki_translation ADD COLUMN IF NOT EXISTS seed_hash TEXT;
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

-- =====================================================================
-- SECTION 8 — SOURCES DE VALEUR D'UN FLUX (identique à db/migrations/014_value_sources.sql + 015_drift_tolerance.sql ; voir NOTES_H.md)
-- =====================================================================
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
    method            TEXT        CONSTRAINT flow_source_method_check                                -- kind = estimate ; `stock_balance` : migration 029
                                  CHECK (method IN ('fixed_rate', 'flow_ratio', 'nominal_power', 'hourly_profile', 'stock_balance')),
    params            JSONB       NOT NULL DEFAULT '{}',
    priority          INTEGER     NOT NULL DEFAULT 100,                                       -- plus petit = prioritaire
    status            TEXT        NOT NULL DEFAULT 'active' CHECK (status IN ('planned', 'active', 'faulty', 'retired')),
    valid_from        TIMESTAMPTZ,
    valid_to          TIMESTAMPTZ,
    stale_after_hours INTEGER     NOT NULL DEFAULT 3 CHECK (stale_after_hours >= 1),         -- délai accordé à un capteur avant de basculer sur la source suivante
    drift_tolerance_pct NUMERIC   CONSTRAINT flow_source_drift_tolerance_check                -- migration 015 : écart toléré avec la source de comparaison (NULL = 15 %, 0 = pas de contrôle, sinon 1..100)
                                  CHECK (drift_tolerance_pct IS NULL OR drift_tolerance_pct = 0 OR (drift_tolerance_pct >= 1 AND drift_tolerance_pct <= 100)),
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
-- C'est la matière des alertes (l'écran d'alertes viendra plus tard) ; `drift` = écart entre deux sources (NOTES_H.md §11.1, tolérance : migration 015).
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

-- =====================================================================
-- SECTION 9 — STOCKS SANS CAPTEUR : LIVRAISONS SAISIES, RELEVÉS DE JAUGE, CAPTEUR DE NIVEAU DÉCLARÉ (identique à db/migrations/016_storage_deliveries.sql ; voir NOTES_L.md §B)
-- =====================================================================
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

-- =====================================================================
-- SECTION 10 — HORAIRES DE L'USINE, ALERTES, NOTIFICATIONS (identique à db/migrations/017_alerts.sql ; voir NOTES_M.md §5)
-- =====================================================================
-- Horaires d'ouverture hebdomadaires, en heures LOCALES du site (`site.timezone`), fin exclue. Plusieurs intervalles par jour possibles ;
-- pas de passage de minuit (un poste de nuit s'écrit en deux intervalles sur deux jours, « 22:00 » -> « 24:00 » puis « 00:00 » -> « 06:00 »).
-- Aucune ligne = horaires NON déclarés : les règles qui en dépendent sont inactives (jamais « toujours fermé »).
CREATE TABLE IF NOT EXISTS site_hours (
    hours_id   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    weekday    SMALLINT NOT NULL CHECK (weekday BETWEEN 1 AND 7),            -- ISO : 1 = lundi ... 7 = dimanche
    start_time TIME     NOT NULL,
    end_time   TIME     NOT NULL,                                           -- '24:00' accepté (fin de journée) ; fin exclue
    CHECK (start_time < end_time)
);
CREATE INDEX IF NOT EXISTS site_hours_weekday_idx ON site_hours (weekday, start_time);

-- Fermetures (`closed` : arrêt planifié, jour férié, congés) et ouvertures exceptionnelles (`open` : le site est ouvert toute la journée). Dates incluses.
-- `origin` : le fichier d'usine n'écrase jamais ce qui a été enregistré dans l'application (voir `site.schedule_origin`).
CREATE TABLE IF NOT EXISTS site_closure (
    closure_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    date_from  DATE NOT NULL,
    date_to    DATE NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL DEFAULT 'closed' CHECK (kind IN ('closed', 'open')),
    origin     TEXT NOT NULL DEFAULT 'file' CHECK (origin IN ('file', 'app')),
    CHECK (date_from <= date_to)
);
-- `file` : horaires et fermetures viennent du fichier d'usine (rechargés à chaque `load-config`) ; `app` : enregistrés dans l'application, le fichier n'y touche plus.
ALTER TABLE site ADD COLUMN IF NOT EXISTS schedule_origin TEXT NOT NULL DEFAULT 'file' CHECK (schedule_origin IN ('file', 'app'));

-- Seuil de « stock bas » (en % de la capacité) d'un stock livré, porté par l'entrée d'usage `storage` (YAML : `low_pct`). NULL = seuil par défaut de la règle (15 %).
ALTER TABLE flow ADD COLUMN IF NOT EXISTS low_level_pct NUMERIC CHECK (low_level_pct > 0 AND low_level_pct < 100);

-- Alertes. Une alerte = un épisode (début, fin) d'une règle sur un flux / un équipement / un stock. Jamais supprimée (historique d'audit).
--   status      : open -> (acknowledged) -> resolved ; résolue automatiquement quand la règle n'est plus vraie pendant `clear_hours` heures consécutives.
--   dedupe_key  : `<règle>:<flux>` (ou `<règle>:<stock>:<ressource>`), `event:<id>` pour les alertes qui reprennent un événement de source ; unique TANT QUE l'alerte n'est pas résolue.
--   started_at  : première heure concernée ; last_seen_at : dernière heure où la condition était vraie ; ended_at : première heure où elle ne l'est plus.
--   detail      : faits de l'alerte (valeur mesurée, valeur attendue, unité...) ; le message affiché est calculé par l'API (clé de traduction + paramètres), jamais stocké.
--   ack_*       : acquittement (`ack_name` garde le nom si le compte est supprimé ou si l'authentification est coupée : NULL) ; notified_at : e-mails traités.
CREATE TABLE IF NOT EXISTS alert (
    alert_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rule          TEXT        NOT NULL,
    severity      TEXT        NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    flow_id       INTEGER     REFERENCES flow(flow_id),
    entity_code   TEXT        REFERENCES entity(code),
    resource_code TEXT        REFERENCES resource(code),
    started_at    TIMESTAMPTZ NOT NULL,
    last_seen_at  TIMESTAMPTZ NOT NULL,
    ended_at      TIMESTAMPTZ,
    status        TEXT        NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
    dedupe_key    TEXT        NOT NULL,
    detail        JSONB       NOT NULL DEFAULT '{}',
    ack_user      INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    ack_name      TEXT,
    ack_at        TIMESTAMPTZ,
    ack_comment   TEXT,
    notified_at   TIMESTAMPTZ,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status = 'resolved') = (ended_at IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS alert_open_key_idx ON alert (dedupe_key) WHERE status <> 'resolved';
CREATE INDEX IF NOT EXISTS alert_started_idx ON alert (started_at DESC);
CREATE INDEX IF NOT EXISTS alert_status_idx  ON alert (status, severity);
CREATE INDEX IF NOT EXISTS alert_flow_idx    ON alert (flow_id);

-- Réglage des règles : les valeurs par défaut sont dans le code (flowmon/alerts.py) ; une ligne n'existe que si quelqu'un a changé quelque chose
-- (`params` ne contient que les écarts, `severity` NULL = gravité par défaut de la règle).
CREATE TABLE IF NOT EXISTS alert_rule (
    rule       TEXT        PRIMARY KEY,
    enabled    BOOLEAN     NOT NULL DEFAULT TRUE,
    severity   TEXT        CHECK (severity IN ('info', 'warning', 'critical')),
    params     JSONB       NOT NULL DEFAULT '{}',
    updated_by INTEGER     REFERENCES app_user(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Notifications par e-mail : une ligne par (alerte, destinataire) ; `skipped` = pas d'envoi (SMTP non configuré, rejeu d'historique) ; `failed` est retenté.
-- Le destinataire (`alert_recipient`, table COMMUNE : un compte ou une adresse libre, par usine) est choisi dans Administration > Notifications (migration 026).
CREATE TABLE IF NOT EXISTS alert_notification (
    alert_id     INTEGER     NOT NULL REFERENCES alert(alert_id) ON DELETE CASCADE,
    recipient_id INTEGER     NOT NULL REFERENCES public.alert_recipient(recipient_id) ON DELETE CASCADE,
    sent_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    status       TEXT        NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    error        TEXT,
    PRIMARY KEY (alert_id, recipient_id)
);

-- =====================================================================
-- SECTION 11 — DESCRIPTION DE L'USINE (identique à db/migrations/018_site_description.sql ; voir NOTES_N.md §2)
-- =====================================================================
-- Description libre de l'usine (mini-Markdown, <= 5000 caractères, UNE seule langue comme la description d'un équipement). NULL = aucune.
-- Clé YAML `site.description` ; modifiable depuis « Paramètres de l'usine » (PATCH /site).
ALTER TABLE site ADD COLUMN IF NOT EXISTS description TEXT;

-- =====================================================================
-- SECTION 12 — CORRECTIONS DE VALEURS HORAIRES (identique à db/migrations/021_measurement_correction.sql ; voir NOTES_N.md §7.4)
-- =====================================================================
-- Corrections manuelles d'une valeur horaire (NOTES_N.md §7.4). Corriger une heure = écrire `measurement(flux, heure)` avec origin = 'manual',
-- quality = 0 et source_id NULL (mesure directe : le résolveur de sources ne l'écrase jamais) ; cette table garde la valeur d'origine, le motif
-- et l'auteur. Jamais supprimée (historique), même si le flux est désactivé.
--   status : active = la correction en vigueur ; reverted = annulée (état d'origine rétabli) ; superseded = remplacée par une correction plus récente.
--   original_* : état de la ligne `measurement` AVANT la première correction de l'heure (NULL = l'heure n'avait pas de valeur : trou comblé) ;
--   une nouvelle correction de la même heure recopie les `original_*` de la précédente (jamais la valeur déjà corrigée).
CREATE TABLE IF NOT EXISTS measurement_correction (
    correction_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    flow_id            INTEGER          NOT NULL REFERENCES flow(flow_id),
    ts                 TIMESTAMPTZ      NOT NULL,                          -- début de l'heure corrigée
    new_quantity       DOUBLE PRECISION NOT NULL CHECK (new_quantity >= 0),
    original_quantity  DOUBLE PRECISION,
    original_quality   SMALLINT,
    original_origin    TEXT,
    original_source_id INTEGER,                                            -- sans clé étrangère : la source peut être supprimée plus tard
    reason             TEXT             NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
    status             TEXT             NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'reverted', 'superseded')),
    created_by         INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at         TIMESTAMPTZ      NOT NULL DEFAULT now(),
    reverted_by        INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    reverted_at        TIMESTAMPTZ
);
-- Une seule correction active par flux et par heure.
CREATE UNIQUE INDEX IF NOT EXISTS measurement_correction_active_idx ON measurement_correction (flow_id, ts) WHERE status = 'active';
CREATE INDEX IF NOT EXISTS measurement_correction_flow_idx ON measurement_correction (flow_id, ts DESC);
CREATE INDEX IF NOT EXISTS measurement_correction_created_idx ON measurement_correction (created_at DESC);

-- =====================================================================
-- SECTION 13 — ORIGINE DES RELEVÉS D'INDEX MANUELS (identique à db/migrations/022_reading_origin.sql ; voir NOTES_O.md §11)
-- =====================================================================
-- Origine d'un relevé d'index d'une source manuelle (NOTES_O.md §11) : `manual` = saisi par une personne, `simulated` = écrit par le simulateur de la démo.
-- Sans cette colonne, la commande `flowmon purge-simulated` ne pourrait pas distinguer les relevés simulés des vrais.
-- Reprise des lignes existantes : un relevé sans auteur (`created_by` NULL) dans une base qui contient des mesures simulées est considéré comme simulé
-- (le simulateur n'écrit jamais d'auteur). Seul cas d'erreur possible : le relevé d'une personne dont le compte a été supprimé ; la commande de purge
-- affiche ses comptes avant de supprimer quoi que ce soit.
ALTER TABLE flow_source_reading ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated'));
UPDATE flow_source_reading SET origin = 'simulated'
 WHERE origin = 'manual' AND created_by IS NULL AND EXISTS (SELECT 1 FROM measurement WHERE origin = 'simulated');

-- =====================================================================
-- SECTION 14 — VALEUR ESTIMÉE DU JOUR SAISIE PAR L'UTILISATEUR (identique à db/migrations/023_source_day.sql ; voir NOTES_O.md §13.1)
-- =====================================================================
-- Quantité estimée PAR JOUR LOCAL, saisie à la main pour une source manuelle `params.entry = 'day'` (NOTES_O.md §13.1). Elle est répartie sur les heures
-- du jour (changement d'heure compris) dans `flow_source_value` (origin 'manual', qualité 1 : valeur estimée) ; un jour sans ligne ne produit rien (jamais 0).
--   day    : jour de l'usine (date locale, fuseau du site) ; quantity : total du jour dans l'unité de la ressource (>= 0).
--   origin : `manual` = saisi par une personne ; `simulated` est réservé (le simulateur n'écrit rien ici, la règle « on n'invente rien » l'interdit).
CREATE TABLE IF NOT EXISTS flow_source_day (
    source_id  INTEGER          NOT NULL REFERENCES flow_source(source_id) ON DELETE CASCADE,
    day        DATE             NOT NULL,
    quantity   DOUBLE PRECISION NOT NULL CHECK (quantity >= 0),
    created_by INTEGER          REFERENCES app_user(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
    origin     TEXT             NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated')),
    PRIMARY KEY (source_id, day)
);

-- =====================================================================
-- SECTION 15 — LECTURES BRUTES DES CAPTEURS RÉELS (identique à db/migrations/024_sensor_reading.sql ; voir NOTES_O.md §15.1)
-- =====================================================================
-- Réglages d'un capteur RÉEL qui envoie ses lectures brutes (NOTES_O.md §15.1), appliqués par `flowmon/ingest.py` :
--   nature          : `index` = compteur cumulatif (la quantité d'une heure = index de fin - index de début) ; `rate` = grandeur par heure (débit, puissance :
--                     moyenne pondérée dans le temps, valeur maintenue jusqu'à la lecture suivante).
--   factor          : multiplicateur (> 0) de la valeur de l'heure, pour passer à l'unité de la ressource (ex. 0,001 : Wh -> kWh).
--   rollover        : valeur à laquelle un compteur d'index revient à zéro (NULL = aucun) ; toute baisse de l'index est alors lue comme un rebouclage.
--   max_gap_minutes : écart maximal toléré entre une borne d'heure et la lecture qui la porte (index), ou entre deux lectures (rate) ; au-delà, l'heure n'a PAS de valeur.
-- Capteur de niveau d'un stock (`entity_code`, NOTES_O.md §17.1) : seuls `factor` et `max_gap_minutes` s'appliquent (niveau de fin d'heure = dernière lecture
-- dans ]fin - max_gap, fin] x factor, écrit dans `storage_reading`) ; `nature` et `rollover` sont sans objet.
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS nature TEXT NOT NULL DEFAULT 'index' CONSTRAINT sensor_nature_check CHECK (nature IN ('index', 'rate'));
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS factor DOUBLE PRECISION NOT NULL DEFAULT 1
    CONSTRAINT sensor_factor_check CHECK (factor > 0 AND factor < 'Infinity'::float8);
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS rollover DOUBLE PRECISION
    CONSTRAINT sensor_rollover_check CHECK (rollover IS NULL OR (rollover > 0 AND rollover < 'Infinity'::float8));
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS max_gap_minutes INTEGER NOT NULL DEFAULT 15 CONSTRAINT sensor_max_gap_minutes_check CHECK (max_gap_minutes >= 1);

-- Lectures brutes reçues par `POST /ingest/readings`, à la cadence du capteur. `ts` = instant de la lecture (UTC, précision : la seconde ; la fraction de seconde est
-- ignorée), `value` = valeur envoyée (finie ; jamais négative pour un index), `received_at` = instant de réception (ou de la dernière correction de la valeur).
-- Une seule valeur par (capteur, instant) : renvoyer la même valeur ne change rien, une autre valeur corrige. Aucune adresse IP n'est conservée.
-- Les valeurs horaires qui en sont tirées vont dans `flow_source_value` (origin `sensor`, qualité 0), jamais directement dans `measurement` ;
-- celles d'un capteur de niveau vont dans `storage_reading` (origin `sensor`).
CREATE TABLE IF NOT EXISTS sensor_reading (
    sensor_id   INTEGER          NOT NULL REFERENCES sensor(sensor_id) ON DELETE CASCADE,
    ts          TIMESTAMPTZ      NOT NULL,
    value       DOUBLE PRECISION NOT NULL CHECK (value > '-Infinity'::float8 AND value < 'Infinity'::float8),
    received_at TIMESTAMPTZ      NOT NULL DEFAULT now(),
    PRIMARY KEY (sensor_id, ts)
);

-- Avec TimescaleDB (production), la table devient une hypertable comme `measurement` ; sans l'extension (base de développement ou de test) cette instruction ne fait rien.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN
        PERFORM create_hypertable('sensor_reading', 'ts', chunk_time_interval => INTERVAL '1 month', if_not_exists => TRUE);
    END IF;
END
$$;

-- =====================================================================
-- SECTION 16 — ORIGINE D'UN CAPTEUR (identique à db/migrations/028_sensor_origin.sql)
-- =====================================================================
-- `file` = déclaré par le fichier d'usine, `app` = créé ou modifié dans l'application. Un capteur `app` n'est JAMAIS modifié ni retiré par le rechargement du
-- fichier d'usine (même règle que `flow_source.origin`). Sert aux capteurs de niveau d'un stock ; ceux d'un flux sont portés par leur source.
ALTER TABLE sensor ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'file' CONSTRAINT sensor_origin_check CHECK (origin IN ('file', 'app'));

-- =====================================================================
-- SECTION 17 — RESSOURCES ET ZONES RETIRÉES DU PROJET (identique à db/migrations/030_hidden_items.sql)
-- =====================================================================
-- Comme `entity.active` et `flow.active` : ce qui n'est plus dans le fichier est masqué, jamais effacé. La facture des mois passés a encore besoin du nom de la
-- ressource et de la frontière (`boundary`) de la zone.
ALTER TABLE resource ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE zone     ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
