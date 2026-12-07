-- Migration 024 : réception de relevés bruts de capteurs réels (NOTES_O.md §15.1). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 15 : toute modification se fait aux deux endroits. Script de PROJET (table propre à chaque usine ;
-- NE PAS l'ajouter à GLOBAL_MIGRATIONS).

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
