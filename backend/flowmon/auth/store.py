"""Accès à la base pour les comptes et les sessions (partagé par l'API et la ligne de commande).

Toutes les fonctions prennent une connexion psycopg ouverte (peu importe sa fabrique de lignes : on demande des dict ici)
et ne valident rien de HTTP. Les erreurs métier sont des exceptions de ce module ; l'API les traduit en codes machine
(`email_taken`, `last_admin`...) et la ligne de commande en messages français.
"""
from __future__ import annotations

import re
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .passwords import check_password_policy, generate_temporary_password, hash_password
from .permissions import DEFAULT_ROLE, ROLES
from .tokens import hash_token, new_token

LANGUAGES = ("en", "fr", "it")
USER_STATUSES = ("pending", "active", "disabled")
SESSION_TOUCH_SECONDS = 60          # `last_seen_at` n'est réécrit qu'une fois par minute au plus (pas une écriture par requête)

# Colonnes publiques d'un utilisateur (jamais password_hash).
USER_COLUMNS = ("id, email, display_name, role, status, language, must_change_password, created_at, approved_at, "
                "last_login_at")
_U = ", ".join(f"u.{c.strip()}" for c in USER_COLUMNS.split(","))

_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$")
MAX_EMAIL_LENGTH = 254
MAX_NAME_LENGTH = 100
MAX_USER_AGENT_LENGTH = 200         # `app_session.user_agent` est tronqué (un navigateur peut envoyer un texte très long)
MAX_IP_LENGTH = 64                  # largement assez pour une adresse IPv6 (45 caractères au plus)


class AccountError(Exception):
    """Base des erreurs métier de ce module."""


class InvalidEmail(AccountError): ...
class InvalidName(AccountError): ...
class InvalidRole(AccountError): ...
class EmailTaken(AccountError): ...
class UserNotFound(AccountError): ...
class LastAdmin(AccountError): ...
class InvalidState(AccountError): ...      # ex. approuver un compte qui n'est pas en attente
class SelfDelete(AccountError): ...        # un administrateur ne supprime pas son propre compte
class SessionNotFound(AccountError): ...   # session inconnue, ou qui n'appartient pas à ce compte


# ----------------------------------------------------------------------------- validation
def normalize_email(raw: str) -> str:
    """Minuscules, sans espaces autour. Vérifie seulement la FORME (pas de vérification d'adresse, décision du client)."""
    email = (raw or "").strip().lower()
    if len(email) > MAX_EMAIL_LENGTH or not _EMAIL_RE.match(email):
        raise InvalidEmail("Invalid email address")
    return email


def normalize_name(raw: str | None, fallback_email: str | None = None) -> str:
    name = " ".join((raw or "").split())            # espaces superflus et retours à la ligne supprimés
    if not name and fallback_email:
        name = fallback_email.split("@")[0]
    if not name or len(name) > MAX_NAME_LENGTH:
        raise InvalidName(f"Display name is required and must be at most {MAX_NAME_LENGTH} characters")
    return name


def check_role(role: str) -> str:
    if role not in ROLES:
        raise InvalidRole(f"Unknown role {role!r}")
    return role


def _rows(conn) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


# ----------------------------------------------------------------------------- utilisateurs
def get_user(conn, user_id: int) -> dict | None:
    with _rows(conn) as cur:
        return cur.execute(f"SELECT {USER_COLUMNS} FROM app_user WHERE id = %s", (user_id,)).fetchone()


def get_user_by_email(conn, email: str) -> dict | None:
    """Utilisateur AVEC son `password_hash` (pour la connexion et la ligne de commande)."""
    with _rows(conn) as cur:
        return cur.execute(f"SELECT {USER_COLUMNS}, password_hash FROM app_user WHERE email = %s",
                           (email.strip().lower(),)).fetchone()


def list_users(conn, status: str | None = None) -> list[dict]:
    where, params = ("WHERE status = %s", (status,)) if status else ("", ())
    with _rows(conn) as cur:
        return cur.execute(f"SELECT {USER_COLUMNS} FROM app_user {where} ORDER BY created_at, id", params).fetchall()


def create_user(conn, *, email: str, password: str, display_name: str | None = None, role: str = DEFAULT_ROLE,
                status: str = "pending", language: str | None = None, must_change_password: bool = False,
                approved_by: int | None = None) -> dict:
    """Crée un compte. `status='active'` fixe aussi `approved_at` (compte créé directement par un admin ou la CLI).

    Lève `InvalidEmail`, `InvalidName`, `InvalidRole`, `WeakPassword` (du module passwords) ou `EmailTaken`.
    """
    email = normalize_email(email)
    name = normalize_name(display_name, fallback_email=email)
    check_role(role)
    if status not in USER_STATUSES or language not in (None, *LANGUAGES):
        raise ValueError("statut ou langue invalide")
    check_password_policy(password)
    password_hash = hash_password(password)
    try:
        with _rows(conn) as cur:
            return cur.execute(
                f"""INSERT INTO app_user (email, display_name, password_hash, role, status, language, must_change_password,
                                          approved_at, approved_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, CASE WHEN %s = 'active' THEN now() END, %s)
                    RETURNING {USER_COLUMNS}""",
                (email, name, password_hash, role, status, language, must_change_password, status, approved_by)).fetchone()
    except psycopg.errors.UniqueViolation:
        raise EmailTaken("An account with this email already exists") from None


def record_login(conn, user_id: int) -> None:
    conn.execute("UPDATE app_user SET last_login_at = now() WHERE id = %s", (user_id,))


def update_profile(conn, user_id: int, changes: dict[str, Any]) -> dict:
    """Modifie la langue et/ou le nom d'affichage (seules les clés présentes sont écrites ; language=None l'efface)."""
    sets, params = [], []
    if "language" in changes:
        if changes["language"] not in (None, *LANGUAGES):
            raise ValueError("langue invalide")
        sets.append("language = %s")
        params.append(changes["language"])
    if "display_name" in changes:
        sets.append("display_name = %s")
        params.append(normalize_name(changes["display_name"]))
    if sets:
        conn.execute(f"UPDATE app_user SET {', '.join(sets)} WHERE id = %s", (*params, user_id))
    user = get_user(conn, user_id)
    if user is None:
        raise UserNotFound("User not found")
    return user


def set_password(conn, user_id: int, new_password: str, *, must_change: bool = False,
                 keep_token_hash: str | None = None) -> None:
    """Change le mot de passe et supprime les sessions de l'utilisateur, sauf `keep_token_hash` (la session courante)."""
    check_password_policy(new_password)
    password_hash = hash_password(new_password)
    with conn.transaction():
        conn.execute("UPDATE app_user SET password_hash = %s, must_change_password = %s WHERE id = %s",
                     (password_hash, must_change, user_id))
        delete_user_sessions(conn, user_id, except_token_hash=keep_token_hash)


def reset_password(conn, user_id: int) -> str:
    """Mot de passe temporaire (retourné UNE fois), à changer à la prochaine connexion ; toutes les sessions sont coupées."""
    if get_user(conn, user_id) is None:
        raise UserNotFound("User not found")
    temporary = generate_temporary_password()
    set_password(conn, user_id, temporary, must_change=True)
    return temporary


# ----------------------------------------------------------------------------- actions d'administration
def approve_user(conn, user_id: int, approver_id: int | None) -> dict:
    """pending -> active. Déjà actif : sans effet (deux admins qui valident en même temps). Désactivé : refusé."""
    return approve_user_changed(conn, user_id, approver_id)[0]


def approve_user_changed(conn, user_id: int, approver_id: int | None) -> tuple[dict, bool]:
    """Comme `approve_user`, et dit si le compte vient VRAIMENT de passer en attente -> actif (pour le journal d'audit :
    deux validations simultanées ne produisent qu'une entrée)."""
    changed = False
    with conn.transaction(), _rows(conn) as cur:
        row = cur.execute("SELECT status FROM app_user WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
        if row is None:
            raise UserNotFound("User not found")
        if row["status"] == "disabled":
            raise InvalidState("A disabled account cannot be approved; re-enable it instead")
        if row["status"] == "pending":
            cur.execute("UPDATE app_user SET status = 'active', approved_at = now(), approved_by = %s WHERE id = %s",
                        (approver_id, user_id))
            changed = True
    return get_user(conn, user_id), changed


def reject_user(conn, user_id: int) -> dict:
    """Supprime un compte en attente (jamais un compte déjà validé : on le désactive à la place). Retourne le compte supprimé."""
    with conn.transaction(), _rows(conn) as cur:
        row = cur.execute(f"SELECT {USER_COLUMNS} FROM app_user WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
        if row is None:
            raise UserNotFound("User not found")
        if row["status"] != "pending":
            raise InvalidState("Only a pending account can be rejected; disable an active account instead")
        cur.execute("DELETE FROM app_user WHERE id = %s", (user_id,))
    return row


def update_user(conn, user_id: int, changes: dict[str, Any], actor_id: int | None) -> dict:
    """Rôle et/ou statut (`active` | `disabled`) d'un compte. Garde-fou : il reste toujours un admin actif (`LastAdmin`).

    Les admins actifs sont verrouillés pendant le contrôle : deux admins qui se rétrogradent en même temps ne peuvent
    pas, ensemble, supprimer le dernier administrateur.
    """
    new_role = changes.get("role")
    new_status = changes.get("status")
    if new_role is not None:
        check_role(new_role)
    if new_status is not None and new_status not in ("active", "disabled"):
        raise ValueError("statut invalide")
    with conn.transaction(), _rows(conn) as cur:
        admins = {r["id"] for r in cur.execute(
            "SELECT id FROM app_user WHERE role = 'admin' AND status = 'active' ORDER BY id FOR UPDATE").fetchall()}
        row = cur.execute("SELECT role, status FROM app_user WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
        if row is None:
            raise UserNotFound("User not found")
        role, status = new_role or row["role"], new_status or row["status"]
        if user_id in admins and (role != "admin" or status != "active") and len(admins) <= 1:
            raise LastAdmin("There must always be at least one active administrator")
        cur.execute(
            """UPDATE app_user SET role = %s, status = %s,
                      approved_at = CASE WHEN %s = 'active' AND approved_at IS NULL THEN now() ELSE approved_at END,
                      approved_by = CASE WHEN %s = 'active' AND approved_at IS NULL THEN %s ELSE approved_by END
               WHERE id = %s""", (role, status, status, status, actor_id, user_id))
        if status == "disabled":
            delete_user_sessions(conn, user_id)
    return get_user(conn, user_id)


# ----------------------------------------------------------------------------- création, édition et suppression par un admin
def create_account(conn, *, email: str, display_name: str, role: str, language: str | None = None,
                   approver_id: int | None = None) -> tuple[dict, str]:
    """Compte créé par un administrateur : ACTIF, avec un mot de passe temporaire (retourné UNE fois) à changer à la première
    connexion. Le nom est obligatoire (pas de valeur de repli, comme à l'inscription)."""
    name = normalize_name(display_name)
    temporary = generate_temporary_password()
    user = create_user(conn, email=email, password=temporary, display_name=name, role=role, status="active",
                       language=language, must_change_password=True, approved_by=approver_id)
    return user, temporary


def edit_fields(conn, user_id: int, *, display_name: str | None = None, email: str | None = None,
                keep_token_hash: str | None = None) -> tuple[dict, dict[str, list]]:
    """Modifie le nom d'affichage et/ou l'e-mail (même validation que l'inscription). Retourne (compte, {champ: [ancien, nouveau]})
    avec les seuls champs qui changent VRAIMENT. Changer l'e-mail coupe les sessions du compte (l'ancien identifiant ne doit plus
    servir), sauf `keep_token_hash` (la session de l'administrateur qui modifie SON propre compte).
    Lève `InvalidName`, `InvalidEmail`, `EmailTaken`, `UserNotFound`."""
    new_name = None if display_name is None else normalize_name(display_name)
    new_email = None if email is None else normalize_email(email)
    changes: dict[str, list] = {}
    with conn.transaction():
        with _rows(conn) as cur:
            # Même ordre de verrous que `update_user` (admins actifs par id, PUIS le compte) : sinon deux modifications simultanées
            # peuvent se bloquer mutuellement (interblocage).
            cur.execute("SELECT id FROM app_user WHERE role = 'admin' AND status = 'active' ORDER BY id FOR UPDATE")
            before = cur.execute(f"SELECT {USER_COLUMNS} FROM app_user WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
            if before is None:
                raise UserNotFound("User not found")
            if new_name is not None and new_name != before["display_name"]:
                changes["display_name"] = [before["display_name"], new_name]
            if new_email is not None and new_email != before["email"]:
                changes["email"] = [before["email"], new_email]
            if changes:
                try:
                    cur.execute("UPDATE app_user SET display_name = %s, email = %s WHERE id = %s",
                                (new_name if "display_name" in changes else before["display_name"],
                                 new_email if "email" in changes else before["email"], user_id))
                except psycopg.errors.UniqueViolation:
                    raise EmailTaken("An account with this email already exists") from None
        if "email" in changes:
            delete_user_sessions(conn, user_id, except_token_hash=keep_token_hash)
    return get_user(conn, user_id), changes


def apply_account_changes(conn, user_id: int, changes: dict[str, Any], actor_id: int | None,
                          keep_token_hash: str | None = None) -> tuple[dict, list[tuple[str, dict]]]:
    """PATCH d'un compte : nom, e-mail, rôle, statut, en UNE transaction. Retourne (compte, événements d'audit) où chaque
    événement est (code d'action, details) : UN par changement, dans l'ordre `account.edit`, `account.role_change`, puis
    `account.disable` / `account.enable` / `account.approve` (statut). Rien n'est écrit si l'un des changements est refusé.
    """
    role, status = changes.get("role"), changes.get("status")
    if role is not None:
        check_role(role)
    if status is not None and status not in ("active", "disabled"):
        raise ValueError("statut invalide")
    events: list[tuple[str, dict]] = []
    with conn.transaction():
        before = get_user(conn, user_id)
        if before is None:
            raise UserNotFound("User not found")
        after, edits = before, {}
        if "display_name" in changes or "email" in changes:
            after, edits = edit_fields(conn, user_id, display_name=changes.get("display_name"), email=changes.get("email"),
                                       keep_token_hash=keep_token_hash if actor_id == user_id else None)
        if edits:
            events.append(("account.edit", {"changes": edits}))
        if (role is not None and role != before["role"]) or (status is not None and status != before["status"]):
            after = update_user(conn, user_id, {"role": role, "status": status}, actor_id)
            if after["role"] != before["role"]:
                events.append(("account.role_change", {"changes": {"role": [before["role"], after["role"]]}}))
            if after["status"] != before["status"]:
                action = ("account.disable" if after["status"] == "disabled"
                          else "account.enable" if before["status"] == "disabled" else "account.approve")
                events.append((action, {"changes": {"status": [before["status"], after["status"]]}}))
    return after, events


def check_deletable(conn, user_id: int, actor_id: int | None) -> dict:
    """Verrouille le compte et vérifie qu'on peut le supprimer : il existe (`UserNotFound`), ce n'est pas l'appelant
    (`SelfDelete`) et il est désactivé (`InvalidState`). À appeler dans la même transaction que `delete_user`."""
    with _rows(conn) as cur:
        user = cur.execute(f"SELECT {USER_COLUMNS} FROM app_user WHERE id = %s FOR UPDATE", (user_id,)).fetchone()
    if user is None:
        raise UserNotFound("User not found")
    if actor_id is not None and user_id == actor_id:
        raise SelfDelete("You cannot delete your own account")
    if user["status"] != "disabled":
        raise InvalidState("Only a disabled account can be deleted; disable it first")
    return user


def delete_user(conn, user_id: int, actor_id: int | None) -> dict:
    """Supprime un compte DÉSACTIVÉ (jamais soi-même). Les sessions partent en cascade ; `created_by`, `priced_by`, `ack_user`...
    passent à NULL (clés étrangères `ON DELETE SET NULL`) : l'historique reste, sans nom. Retourne le compte supprimé."""
    with conn.transaction():
        user = check_deletable(conn, user_id, actor_id)
        conn.execute("DELETE FROM app_user WHERE id = %s", (user_id,))
    return user


# ----------------------------------------------------------------------------- sessions
def create_session(conn, user_id: int, hours: int, *, ip: str | None = None, user_agent: str | None = None) -> str:
    """Ouvre une session et retourne le JETON (valeur du cookie). En base : son hachage seulement, plus un identifiant opaque
    (`session_id`, généré par la base), l'IP et le navigateur (tronqué à 200 caractères) affichés aux administrateurs."""
    token = new_token()
    ua = user_agent.replace("\x00", "")[:MAX_USER_AGENT_LENGTH] if user_agent else None
    conn.execute(
        """INSERT INTO app_session (token_hash, user_id, expires_at, ip, user_agent)
           VALUES (%s, %s, now() + make_interval(hours => %s), %s, %s)""",
        (hash_token(token), user_id, hours, ip[:MAX_IP_LENGTH] if ip else None, ua or None))
    return token


def find_session(conn, token: str) -> dict | None:
    """Session valide du jeton, avec son utilisateur : {"token_hash", "user": {...}}. Expirée : supprimée et None."""
    token_hash = hash_token(token)
    with _rows(conn) as cur:
        row = cur.execute(
            f"""SELECT s.token_hash, s.expires_at, (now() - s.last_seen_at > make_interval(secs => %s)) AS stale, {_U}
                FROM app_session s JOIN app_user u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.expires_at > now()""", (SESSION_TOUCH_SECONDS, token_hash)).fetchone()
        if row is None:
            cur.execute("DELETE FROM app_session WHERE token_hash = %s AND expires_at <= now()", (token_hash,))
            return None
        if row.pop("stale"):
            cur.execute("UPDATE app_session SET last_seen_at = now() WHERE token_hash = %s", (token_hash,))
    row.pop("token_hash")
    row.pop("expires_at")
    return {"token_hash": token_hash, "user": row}


def delete_session(conn, token_hash: str) -> None:
    conn.execute("DELETE FROM app_session WHERE token_hash = %s", (token_hash,))


def delete_user_sessions(conn, user_id: int, except_token_hash: str | None = None) -> int:
    """Supprime les sessions d'un compte (sauf `except_token_hash`). Retourne le nombre de sessions supprimées."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM app_session WHERE user_id = %s AND (%s::text IS NULL OR token_hash <> %s::text)",
                    (user_id, except_token_hash, except_token_hash))
        return cur.rowcount


def list_sessions(conn, user_id: int, current_token_hash: str | None = None) -> list[dict]:
    """Sessions NON expirées d'un compte, la plus récemment active d'abord. `id` = `session_id` (opaque). `current` : c'est la
    session de l'appelant (`current_token_hash`, comparé en SQL : le hachage ne sort jamais de la base). Lève `UserNotFound`."""
    if get_user(conn, user_id) is None:
        raise UserNotFound("User not found")
    with _rows(conn) as cur:
        return cur.execute(
            """SELECT session_id AS id, created_at, last_seen_at, expires_at, ip, user_agent,
                      coalesce(token_hash = %s::text, FALSE) AS current
               FROM app_session WHERE user_id = %s AND expires_at > now()
               ORDER BY last_seen_at DESC, created_at DESC, session_id""", (current_token_hash, user_id)).fetchall()


def revoke_session(conn, user_id: int, session_id: str) -> dict:
    """Supprime UNE session du compte (par son identifiant opaque) : la personne est déconnectée. Retourne {"id", "ip", "user_agent"}.
    Lève `UserNotFound` / `SessionNotFound` (aussi quand la session existe mais appartient à un autre compte)."""
    if get_user(conn, user_id) is None:
        raise UserNotFound("User not found")
    with _rows(conn) as cur:
        row = cur.execute("DELETE FROM app_session WHERE user_id = %s AND session_id = %s RETURNING session_id AS id, ip, user_agent",
                          (user_id, session_id)).fetchone()
    if row is None:
        raise SessionNotFound("Session not found")
    return row


def purge_expired_sessions(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("DELETE FROM app_session WHERE expires_at <= now()")
        return cur.rowcount
