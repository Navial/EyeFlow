-- Migration 002 : comptes, rôles et sessions (authentification).
-- Idempotente : `flowmon load-config` et `flowmon serve` l'appliquent automatiquement ; une base neuve a déjà ces
-- tables via db/schema.sql (section 5, MÊME contenu : toute modification se fait aux deux endroits).
-- Les permissions de chaque rôle ne sont PAS en base : elles sont déclarées dans le code (flowmon/auth/permissions.py).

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
