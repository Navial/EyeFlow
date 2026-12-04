"""Authentification côté API : erreurs, cookie de session, dépendances FastAPI.

Utilisation sur une route (ou un routeur entier, via `dependencies=[...]`) :

    @router.get("/quelque-chose")
    def route(user=Depends(require_permission("data.read"))): ...

`require_permission` est LE point d'extension pour les droits futurs : voir flowmon/auth/permissions.py.
Avec FLOWMON_AUTH=off elle laisse tout passer (et `user` vaut None).
"""
from __future__ import annotations

import functools
import logging
from dataclasses import dataclass

from fastapi import Depends, Request, Response

from ..auth import store
from ..auth.permissions import PERMISSIONS, has_permission
from ..auth.ratelimit import LoginRateLimiter, RegistrationLimiter
from ..auth.settings import AuthSettings
from ..auth.tokens import plausible_token
from .util import get_conn

log = logging.getLogger("flowmon.auth")

COOKIE_NAME = "flowmon_session"


class ApiError(Exception):
    """Erreur d'API au format du contrat : corps `{"detail": "<message anglais>", "code": "<code machine>"}`."""

    def __init__(self, status_code: int, code: str, detail: str, headers: dict[str, str] | None = None,
                 extra: dict | None = None):
        super().__init__(f"{code}: {detail}")
        self.status_code, self.code, self.detail, self.headers = status_code, code, detail, headers
        self.extra = extra or {}       # champs ajoutés au corps (ex. `errors` : liste des erreurs de configuration)


# Messages par défaut (anglais : ils peuvent s'afficher tels quels ; l'interface traduit à partir du `code`).
MESSAGES = {
    "invalid_credentials": "Invalid email or password",
    "not_authenticated": "Authentication required",
    "account_pending": "Your account is awaiting approval by an administrator",
    "account_disabled": "This account has been disabled",
    "forbidden": "You do not have permission to perform this action",
    "must_change_password": "You must change your temporary password before continuing",
    "too_many_attempts": "Too many failed attempts, please try again later",
    "auth_disabled": "Account management is unavailable while authentication is turned off",
    "too_many_registrations": "Too many registration requests from this address, please try again later",
    "registrations_full": "Registrations are temporarily closed: too many accounts are waiting for approval",
}
STATUS = {"invalid_credentials": 401, "not_authenticated": 401, "account_pending": 403, "account_disabled": 403,
          "forbidden": 403, "must_change_password": 403, "too_many_attempts": 429,
          "too_many_registrations": 429, "registrations_full": 503, "auth_disabled": 403}


def error(code: str, detail: str | None = None, *, status: int | None = None, headers: dict[str, str] | None = None) -> ApiError:
    return ApiError(status or STATUS[code], code, detail or MESSAGES[code], headers)


@dataclass
class SessionInfo:
    user: dict            # colonnes publiques de app_user (sans password_hash)
    token_hash: str


# ----------------------------------------------------------------------------- réglages et état de l'application
def auth_settings(request: Request) -> AuthSettings:
    return request.app.state.auth_settings


def login_limiter(request: Request) -> LoginRateLimiter:
    return request.app.state.login_limiter


def registration_limiter(request: Request) -> RegistrationLimiter:
    return request.app.state.registration_limiter


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ----------------------------------------------------------------------------- cookie
def set_session_cookie(response: Response, token: str, settings: AuthSettings) -> None:
    response.set_cookie(COOKIE_NAME, token, max_age=settings.session_seconds, path="/", httponly=True,
                        samesite="Lax", secure=settings.cookie_secure)


def clear_session_cookie(response: Response, settings: AuthSettings) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="Lax", secure=settings.cookie_secure)


# ----------------------------------------------------------------------------- dépendances
def optional_session(request: Request, conn=Depends(get_conn)) -> SessionInfo | None:
    """Session du cookie, ou None (pas de cookie, jeton inconnu ou expiré, authentification désactivée).

    Résultat partagé par toutes les dépendances d'une même requête (FastAPI met la dépendance en cache) : une seule
    lecture en base par requête.
    """
    if not auth_settings(request).enabled:
        return None
    token = request.cookies.get(COOKIE_NAME)
    if not plausible_token(token):
        return None
    found = store.find_session(conn, token)
    return None if found is None else SessionInfo(user=found["user"], token_hash=found["token_hash"])


def _usable(user: dict) -> None:
    """Un compte en attente ou désactivé n'a normalement pas de session ; par prudence on refuse quand même."""
    if user["status"] == "pending":
        raise error("account_pending")
    if user["status"] == "disabled":
        raise error("account_disabled")


def current_session(session: SessionInfo | None = Depends(optional_session)) -> SessionInfo:
    """Session OBLIGATOIRE (même si le mot de passe est temporaire). 401 not_authenticated sinon, y compris sans authentification."""
    if session is None:
        raise error("not_authenticated")
    _usable(session.user)
    return session


@functools.cache
def permission_flag(permission: str):
    """Dépendance qui répond True/False : la personne a-t-elle `permission` ? Sert aux routes ouvertes à tous les rôles dont
    la réponse change selon le droit (euros retirés, contenu complet réservé). Sans authentification (développement) : True.
    Ne remplace pas `require_permission` : la session est exigée en amont par `data.read`."""
    if permission not in PERMISSIONS:
        raise ValueError(f"permission inconnue : {permission!r} (voir PERMISSIONS dans flowmon/auth/permissions.py)")

    def dependency(request: Request, session: SessionInfo | None = Depends(optional_session)) -> bool:
        if not auth_settings(request).enabled:
            return True
        return session is not None and has_permission(session.user["role"], permission)

    dependency.__name__ = "flag_" + permission.replace(".", "_")
    return dependency


# Permissions qui ne s'ouvrent JAMAIS à tout le monde, même sans authentification (développement) : gestion des comptes et journal d'audit.
ACCOUNT_PERMISSIONS = frozenset({"users.manage", "audit.read"})

costs_visible = permission_flag("finance.read")

# Champs d'une réponse qui portent des euros ou des prix : retirés pour un rôle sans `finance.read`.
COST_KEYS = frozenset({"cost", "unit_price", "price_period", "gain", "unit_price_avg", "uncosted_hours", "input_costs", "input_cost_total"})


def hide_costs(visible: bool, data):
    """Renvoie `data` tel quel si les coûts sont visibles ; sinon une copie sans les champs d'euros (`COST_KEYS`) et avec
    `valuation` à None (l'interface n'offre alors pas le mode euros). Récursif sur dictionnaires et listes."""
    if visible:
        return data
    if isinstance(data, dict):
        return {k: (None if k == "valuation" else hide_costs(False, v)) for k, v in data.items() if k not in COST_KEYS}
    if isinstance(data, list):
        return [hide_costs(False, v) for v in data]
    return data


@functools.cache
def require_permission(permission: str):
    """Dépendance qui exige `permission` : 401 sans session, 403 must_change_password (mot de passe temporaire), 403 forbidden.

    Retourne l'utilisateur (dict) ou None quand l'authentification est désactivée. Le nom est validé tout de suite : une
    faute de frappe fait échouer le démarrage de l'application, pas une requête.
    """
    if permission not in PERMISSIONS:
        raise ValueError(f"permission inconnue : {permission!r} (voir PERMISSIONS dans flowmon/auth/permissions.py)")

    def dependency(request: Request, session: SessionInfo | None = Depends(optional_session)) -> dict | None:
        if not auth_settings(request).enabled:
            if permission in ACCOUNT_PERMISSIONS:
                raise error("auth_disabled")        # sans authentification il n'y a pas de comptes : on ne laisse personne les créer ni les modifier
            return None
        if session is None:
            raise error("not_authenticated")
        _usable(session.user)
        if session.user["must_change_password"]:
            raise error("must_change_password")
        if not has_permission(session.user["role"], permission):
            raise error("forbidden")
        return session.user

    dependency.__name__ = "require_" + permission.replace(".", "_")
    return dependency


# ----------------------------------------------------------------------------- jeton d'ingestion (NOTES_O.md §15.1)
# Authentification des capteurs / collecteurs par `Authorization: Bearer <jeton>`, SANS cookie ni compte : le jeton désigne l'usine. Réservé à
# POST /ingest/readings (api/routes_ingest.py) ; le reste de l'API ne l'accepte jamais, et l'authentification par cookie ci-dessus n'en dépend pas.
@dataclass
class IngestSession:
    conn: object          # connexion du pool, `search_path` réglé sur l'usine du jeton
    token: dict           # {token_id, project, name} : jamais le secret


def bearer_token(request: Request) -> str | None:
    """Valeur de `Authorization: Bearer <jeton>`, ou None (en-tête absent ou d'un autre type)."""
    scheme, _, value = (request.headers.get("authorization") or "").partition(" ")
    return value.strip() or None if scheme.lower() == "bearer" else None


def invalid_token() -> ApiError:
    """Réponse unique pour un jeton absent, mal formé, inconnu ou révoqué : aucun détail ne permet de les distinguer."""
    return ApiError(401, "invalid_token", "Invalid or missing ingestion token", headers={"WWW-Authenticate": "Bearer"})


def ingest_session(request: Request):
    """Dépendance (générateur) : authentifie le jeton, puis cède une connexion réglée sur l'usine du jeton (le paramètre `?project=` est ignoré)."""
    from .. import ingest, projects
    from ..live import utc_now
    now = getattr(request.app.state, "clock", utc_now)()
    with request.app.state.pool.connection() as conn:
        token = ingest.authenticate(conn, bearer_token(request), now)
        project = None if token is None else projects.get_project(conn, token["project"])
        if token is None or project is None:
            raise invalid_token()
        request.state.project = project
        schema = project["schema_name"]
        if schema == "public":
            yield IngestSession(conn, token)
            return
        conn.execute("SELECT set_config('search_path', %s, false)", (f'"{schema}", public',))
        try:
            yield IngestSession(conn, token)
        finally:
            try:
                conn.execute("RESET search_path")
            except Exception:              # connexion cassée : le pool l'écartera
                conn.close()
