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
    valuation   TEXT CHECK (valuation IN ('tariff'))
);

-- Séries de prix horaires (prix du marché). Le prix est exprimé dans la devise du site PAR UNITÉ
-- de la ressource (ex. €/kWh : un prix de marché en €/MWh est divisé par 1000 à l'import, et les
-- 4 quarts d'heure du marché day-ahead sont moyennés en un prix horaire). Un tarif « indexé »
-- (tariff.series_code) lit cette série.
CREATE TABLE price_series (
    series_code   TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    resource_code TEXT NOT NULL REFERENCES resource(code),
    description   TEXT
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
    description TEXT
);

-- Nœud du graphe.
--   source        : produit ou fournit (panneau solaire, réseau, eau de ville, pluie...)
--   machine       : consomme et/ou produit (chaudière, compresseur, formeuse...)
--   distribution  : simple répartiteur sans transformation (tableau électrique)
--   storage       : stock tampon (silo, cuve) : son niveau = entrées - sorties (voir v_storage_level) ;
--                   attributes.capacity et attributes.initial_level (dans l'unité de la ressource)
--   sink          : sortie du système (pertes, égout) ou livraison (expédition)
CREATE TABLE entity (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    name_i18n   JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    kind        TEXT NOT NULL CHECK (kind IN ('source', 'machine', 'distribution', 'storage', 'sink')),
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
    name_i18n        JSONB CHECK (name_i18n IS NULL OR jsonb_typeof(name_i18n) = 'object'),   -- voir site.name_i18n
    is_loss          BOOLEAN NOT NULL DEFAULT FALSE,
    measurement_mode TEXT NOT NULL DEFAULT 'measured'
                     CHECK (measurement_mode IN ('measured', 'estimated', 'computed')),
    description      TEXT,
    description_i18n JSONB CHECK (description_i18n IS NULL OR jsonb_typeof(description_i18n) = 'object'),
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
-- Scénarios : 'actual' donne la facture réelle. Tout autre scénario est un jeu de tarifs
-- alternatif (ex. contrat dynamique) : à portée égale il remplace les tarifs 'actual', et ce
-- qu'il ne redéfinit pas reste celui de 'actual' (voir v_flow_cost_by_scenario).
CREATE TABLE tariff (
    tariff_id     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE,
    resource_code TEXT NOT NULL REFERENCES resource(code),
    entity_code   TEXT REFERENCES entity(code),
    flow_id       INTEGER REFERENCES flow(flow_id),
    is_revenue    BOOLEAN NOT NULL DEFAULT FALSE,       -- TRUE : le montant est un revenu (coût négatif)
    scenario      TEXT NOT NULL DEFAULT 'actual',
    series_code   TEXT REFERENCES price_series(series_code),
    series_multiplier NUMERIC(14, 6) NOT NULL DEFAULT 1,
    series_adder      NUMERIC(14, 6) NOT NULL DEFAULT 0,
    valid_from    TIMESTAMPTZ NOT NULL,
    valid_to      TIMESTAMPTZ,                          -- NULL = en vigueur
    description   TEXT,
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
CREATE INDEX ON tariff (scenario);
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

-- Coût (ou revenu, en négatif) de chaque mesure, pour chaque SCÉNARIO de tarifs, au prix en
-- vigueur à l'heure locale. cost = NULL quand aucun tarif ne s'applique (ressources internes :
-- air, vapeur... tant qu'on ne propage pas les coûts) ou quand le prix horaire d'un tarif
-- indexé manque. Filtrer par ts avant d'agréger : la vue calcule à la demande.
-- Choix du tarif, par ordre de priorité : portée la plus précise (flux > entité source >
-- ressource), puis tarif du scénario demandé avant celui de 'actual', puis le plus récent.
CREATE VIEW v_flow_cost_by_scenario AS
SELECT sc.scenario, m.ts, m.flow_id, f.code AS flow_code,
       f.from_entity, f.to_entity, f.resource_code, f.is_loss,
       m.quantity, p.unit_price, p.period_name, p.tariff_code,
       m.quantity * p.unit_price * CASE WHEN p.is_revenue THEN -1 ELSE 1 END AS cost
FROM measurement m
JOIN flow f ON f.flow_id = m.flow_id
CROSS JOIN site s
CROSS JOIN (SELECT 'actual'::text AS scenario UNION SELECT scenario FROM tariff) sc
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
      AND t.scenario IN ('actual', sc.scenario)
      AND (   t.flow_id = f.flow_id
           OR (t.flow_id IS NULL AND t.entity_code = f.from_entity)
           OR (t.flow_id IS NULL AND t.entity_code IS NULL))
      AND m.ts >= t.valid_from
      AND (t.valid_to IS NULL OR m.ts < t.valid_to)
      AND (t.series_code IS NOT NULL OR tp.period_id IS NOT NULL)
    ORDER BY CASE WHEN t.flow_id     IS NOT NULL THEN 3
                  WHEN t.entity_code IS NOT NULL THEN 2
                  ELSE 1 END DESC,
             (t.scenario = sc.scenario) DESC,
             t.valid_from DESC
    LIMIT 1
) p ON TRUE;

-- Coût réel : le scénario 'actual'.
CREATE VIEW v_flow_cost AS
SELECT ts, flow_id, flow_code, from_entity, to_entity, resource_code, is_loss,
       quantity, unit_price, period_name, tariff_code, cost
FROM v_flow_cost_by_scenario
WHERE scenario = 'actual';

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

-- Même facture pour chaque scénario : comparer deux contrats sur la même consommation.
--   SELECT scenario, round(sum(cost)) FROM v_site_bill_by_scenario WHERE ts >= ... GROUP BY 1;
CREATE VIEW v_site_bill_by_scenario AS
SELECT c.scenario, c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
FROM v_flow_cost_by_scenario c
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

-- Niveau de chaque stock (silo, cuve) : niveau initial + cumul des (entrées - sorties).
-- Le niveau initial est attributes.initial_level (0 par défaut), compté à la première mesure en
-- base. Sans capteur de niveau, ce cumul peut dériver avec le temps : recaler au besoin.
CREATE VIEW v_storage_level AS
WITH net AS (
    SELECT m.ts, e.code AS entity_code, f.resource_code,
           SUM(CASE WHEN f.to_entity = e.code THEN m.quantity ELSE -m.quantity END) AS net_change
    FROM entity e
    JOIN flow f ON f.to_entity = e.code OR f.from_entity = e.code
    JOIN measurement m ON m.flow_id = f.flow_id
    WHERE e.kind = 'storage'
    GROUP BY m.ts, e.code, f.resource_code
)
SELECT n.ts, n.entity_code, n.resource_code, n.net_change,
       COALESCE((e.attributes->>'initial_level')::double precision, 0)
         + SUM(n.net_change) OVER (PARTITION BY n.entity_code, n.resource_code ORDER BY n.ts) AS level,
       (e.attributes->>'capacity')::double precision AS capacity
FROM net n
JOIN entity e ON e.code = n.entity_code;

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
