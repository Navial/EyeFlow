-- Migration 026 : destinataires des alertes par e-mail, par usine (NOTES_O.md, étape 6b). Idempotente (voir 002_auth.sql). Script GLOBAL : exécuté une fois, dans `public` (voir GLOBAL_MIGRATIONS dans
-- flowmon/projects.py). MÊME contenu que db/schema.sql (bloc entre [[GLOBAL:BEGIN]] et [[GLOBAL:END]], avant `audit_log`) : toute modification se fait aux deux endroits.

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
