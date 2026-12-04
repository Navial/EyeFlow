-- Migration 017 : horaires de l'usine, alertes et notifications par e-mail (NOTES_M.md §5). Idempotente (voir 002_auth.sql).
-- MÊME contenu que db/schema.sql, section 10 : toute modification se fait aux deux endroits. Script de PROJET (tables propres à chaque usine) ;
-- les deux colonnes de `app_user` (table COMMUNE) sont ajoutées par un ALTER qui vise explicitement `public.app_user`.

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
CREATE TABLE IF NOT EXISTS alert_notification (
    alert_id INTEGER     NOT NULL REFERENCES alert(alert_id) ON DELETE CASCADE,
    user_id  INTEGER     NOT NULL REFERENCES app_user(id) ON DELETE CASCADE,
    sent_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    status   TEXT        NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    error    TEXT,
    PRIMARY KEY (alert_id, user_id)
);

-- Destinataires : chaque utilisateur choisit s'il reçoit les alertes par e-mail et à partir de quelle gravité (table COMMUNE à tous les projets).
ALTER TABLE public.app_user ADD COLUMN IF NOT EXISTS alert_email BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.app_user ADD COLUMN IF NOT EXISTS alert_min_severity TEXT NOT NULL DEFAULT 'warning' CHECK (alert_min_severity IN ('info', 'warning', 'critical'));
