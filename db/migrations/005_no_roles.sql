-- Migration 005 : plus de rôle (kind), de type ni de caractéristiques libres (attributes) sur les entités.
-- Idempotente (voir 002_auth.sql) ; MÊME contenu que db/schema.sql (tables zone, entity, flow et vues) : toute modification se fait aux deux endroits.
--   * zone.boundary : frontière de l'usine ('in' = extérieur d'où l'on reçoit, 'out' = extérieur où l'on envoie) ;
--   * flow.usage / flow.max_quantity : comment l'entité de destination utilise le flux (consommation, transit, stockage) et son maximum ;
--   * les capacités et niveaux initiaux d'avant (attributes.capacity / initial_level) ne sont pas reprises : le prochain `load-config`
--     avec le fichier d'usine à jour les renseigne sur les flux (données fictives, rien à conserver).

ALTER TABLE zone ADD COLUMN IF NOT EXISTS boundary TEXT CHECK (boundary IN ('in', 'out'));
ALTER TABLE flow ADD COLUMN IF NOT EXISTS usage TEXT NOT NULL DEFAULT 'consumption' CHECK (usage IN ('consumption', 'transit', 'storage'));
ALTER TABLE flow ADD COLUMN IF NOT EXISTS max_quantity DOUBLE PRECISION CHECK (max_quantity > 0);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'entity' AND column_name = 'kind') THEN
        DROP VIEW IF EXISTS v_flow_latest;
        DROP VIEW IF EXISTS v_flow_graph;
        DROP VIEW IF EXISTS v_entity_input_cost;
        DROP VIEW IF EXISTS v_site_bill;
        DROP VIEW IF EXISTS v_site_bill_by_scenario;
        DROP VIEW IF EXISTS v_storage_level;
        ALTER TABLE entity DROP COLUMN kind, DROP COLUMN type, DROP COLUMN attributes;
    END IF;
END $$;

CREATE OR REPLACE VIEW v_flow_graph AS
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

CREATE OR REPLACE VIEW v_flow_latest AS
SELECT g.*, m.ts, m.quantity
FROM v_flow_graph g
CROSS JOIN LATERAL (
    SELECT ts, quantity
    FROM measurement
    WHERE flow_id = g.flow_id
    ORDER BY ts DESC
    LIMIT 1
) m;

CREATE OR REPLACE VIEW v_entity_input_cost AS
SELECT c.ts, c.to_entity AS entity_code, c.resource_code,
       SUM(c.quantity) AS quantity, SUM(c.cost) AS cost
FROM v_flow_cost c
JOIN flow f   ON f.flow_id = c.flow_id AND f.usage = 'consumption' AND NOT f.is_loss
JOIN entity e ON e.code = c.to_entity
LEFT JOIN zone z ON z.code = e.zone_code
WHERE z.boundary IS NULL
GROUP BY c.ts, c.to_entity, c.resource_code;

CREATE OR REPLACE VIEW v_site_bill AS
SELECT c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
FROM v_flow_cost c
JOIN entity fe ON fe.code = c.from_entity LEFT JOIN zone fz ON fz.code = fe.zone_code
JOIN entity te ON te.code = c.to_entity   LEFT JOIN zone tz ON tz.code = te.zone_code
WHERE fz.boundary = 'in' OR tz.boundary = 'in';

-- v_site_bill_by_scenario n'existe plus depuis la migration 013 : recréée seulement sur une base qui n'a pas encore reçu la 013.
DO $$
BEGIN
    IF to_regclass('v_flow_cost_by_scenario') IS NOT NULL THEN
        EXECUTE 'CREATE OR REPLACE VIEW v_site_bill_by_scenario AS
SELECT c.scenario, c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
FROM v_flow_cost_by_scenario c
JOIN entity fe ON fe.code = c.from_entity LEFT JOIN zone fz ON fz.code = fe.zone_code
JOIN entity te ON te.code = c.to_entity   LEFT JOIN zone tz ON tz.code = te.zone_code
WHERE fz.boundary = ''in'' OR tz.boundary = ''in''';
    END IF;
END
$$;

CREATE OR REPLACE VIEW v_storage_level AS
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
