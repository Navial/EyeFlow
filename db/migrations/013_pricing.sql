-- Migration 013 : gestion des prix (versions datées, rythmes, origine) ; fin des « scénarios » de tarifs. Idempotente. Script de PROJET.
-- MÊME contenu que db/schema.sql (tables tariff / price_series et vues de coût).
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS label      TEXT;
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS rhythm     TEXT NOT NULL DEFAULT 'fixed';
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS origin     TEXT NOT NULL DEFAULT 'file';
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS status     TEXT NOT NULL DEFAULT 'confirmed';
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS created_by INTEGER REFERENCES app_user(id) ON DELETE SET NULL;
ALTER TABLE tariff ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE price_series ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'file';

ALTER TABLE tariff DROP CONSTRAINT IF EXISTS tariff_rhythm_check;
ALTER TABLE tariff ADD CONSTRAINT tariff_rhythm_check CHECK (rhythm IN ('fixed', 'schedule', 'market', 'period', 'delivery'));
ALTER TABLE tariff DROP CONSTRAINT IF EXISTS tariff_origin_check;
ALTER TABLE tariff ADD CONSTRAINT tariff_origin_check CHECK (origin IN ('file', 'app', 'delivery'));
ALTER TABLE tariff DROP CONSTRAINT IF EXISTS tariff_status_check;
ALTER TABLE tariff ADD CONSTRAINT tariff_status_check CHECK (status IN ('estimated', 'confirmed'));
ALTER TABLE price_series DROP CONSTRAINT IF EXISTS price_series_origin_check;
ALTER TABLE price_series ADD CONSTRAINT price_series_origin_check CHECK (origin IN ('file', 'app'));

-- Reprise de l'existant : tarifs dérivés des pleins = « delivery » ; tarif indexé = « market » ; grille = « schedule » ; le reste = « fixed ».
UPDATE tariff SET origin = 'delivery', rhythm = 'delivery' WHERE origin = 'file' AND (code LIKE 'plein\_%' OR code LIKE 'achat\_%');
UPDATE tariff SET rhythm = 'market' WHERE rhythm = 'fixed' AND series_code IS NOT NULL;
UPDATE tariff t SET rhythm = 'schedule' WHERE t.rhythm = 'fixed' AND t.origin = 'file' AND t.series_code IS NULL
   AND (SELECT count(*) FROM tariff_period p WHERE p.tariff_id = t.tariff_id) > 1;

-- Fin des scénarios : les tarifs d'un scénario autre que « actual » disparaissent, les vues de coût perdent leur dimension « scénario ».
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = current_schema() AND table_name = 'tariff' AND column_name = 'scenario') THEN
        DROP VIEW IF EXISTS v_site_bill_by_scenario;
        DROP VIEW IF EXISTS v_site_bill;
        DROP VIEW IF EXISTS v_entity_input_cost;
        DROP VIEW IF EXISTS v_flow_cost;
        DROP VIEW IF EXISTS v_flow_cost_by_scenario;
        DELETE FROM tariff WHERE scenario <> 'actual';
        DROP INDEX IF EXISTS tariff_scenario_idx;
        ALTER TABLE tariff DROP COLUMN scenario;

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

        CREATE VIEW v_entity_input_cost AS
        SELECT c.ts, c.to_entity AS entity_code, c.resource_code,
               SUM(c.quantity) AS quantity, SUM(c.cost) AS cost
        FROM v_flow_cost c
        JOIN flow f   ON f.flow_id = c.flow_id AND f.usage = 'consumption' AND NOT f.is_loss
        JOIN entity e ON e.code = c.to_entity
        LEFT JOIN zone z ON z.code = e.zone_code
        WHERE z.boundary IS NULL
        GROUP BY c.ts, c.to_entity, c.resource_code;

        CREATE VIEW v_site_bill AS
        SELECT c.ts, c.flow_code, c.from_entity, c.resource_code, c.quantity, c.unit_price, c.cost
        FROM v_flow_cost c
        JOIN entity fe ON fe.code = c.from_entity LEFT JOIN zone fz ON fz.code = fe.zone_code
        JOIN entity te ON te.code = c.to_entity   LEFT JOIN zone tz ON tz.code = te.zone_code
        WHERE fz.boundary = 'in' OR tz.boundary = 'in';
    END IF;
END
$$;
