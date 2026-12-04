"""Authentification : inscription, connexion, session, profil, mot de passe, et GET /health (route ouverte).

Contrat complet : NOTES_B.md. Rappel : les erreurs d'authentification ont la forme {"detail": "<anglais>", "code": "<code>"}.
"""
from __future__ import annotations

import functools
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .. import audit
from ..auth import store
from ..auth.passwords import WeakPassword, dummy_hash, verify_password
from ..auth.permissions import DEFAULT_ROLE, permissions_for
from ..auth.ratelimit import LoginRateLimiter, RegistrationLimiter
from ..auth.settings import AuthSettings
from .auth_deps import (ApiError, SessionInfo, auth_settings, clear_session_cookie, client_ip, current_session, error,
                        login_limiter, optional_session, registration_limiter, set_session_cookie)
from .util import get_conn

router = APIRouter(prefix="/auth", tags=["Authentification"])
health_router = APIRouter(tags=["Socle"])

Language = Literal["en", "fr", "it"]


# ----------------------------------------------------------------------------- formats d'entrée
class RegisterBody(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)
    display_name: str = Field(max_length=400)
    language: Language | None = None


class LoginBody(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class ProfileBody(BaseModel):
    language: Language | None = None          # présent et null = effacer la préférence ; absent = ne pas toucher
    display_name: str | None = Field(None, max_length=400)


class ChangePasswordBody(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


# ----------------------------------------------------------------------------- formats de sortie
def me_payload(user: dict) -> dict:
    """Forme de GET /auth/me (et de `user` dans les réponses de connexion et de PATCH /auth/me)."""
    return {"id": user["id"], "email": user["email"], "display_name": user["display_name"], "role": user["role"],
            "status": user["status"], "language": user["language"], "must_change_password": user["must_change_password"],
            "permissions": permissions_for(user["role"])}


def _account_error(exc: store.AccountError) -> ApiError:
    """Erreurs métier de la couche base -> codes du contrat (+ codes ajoutés : invalid_email, invalid_display_name, invalid_state, self_delete)."""
    table = {store.InvalidEmail: (422, "invalid_email"), store.InvalidName: (422, "invalid_display_name"),
             store.InvalidRole: (422, "invalid_role"), store.EmailTaken: (409, "email_taken"),
             store.UserNotFound: (404, "not_found"), store.LastAdmin: (409, "last_admin"),
             store.InvalidState: (409, "invalid_state"), store.SelfDelete: (409, "self_delete"),
             store.SessionNotFound: (404, "not_found")}
    status, code = table[type(exc)]
    return ApiError(status, code, str(exc))


def account_errors(func):
    """Décorateur : traduit WeakPassword et les erreurs de `store` en ApiError (utilisé par les routes de comptes)."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except WeakPassword as exc:
            raise ApiError(422, "weak_password", str(exc)) from None
        except store.AccountError as exc:
            raise _account_error(exc) from None
    return wrapper


# ----------------------------------------------------------------------------- routes
@health_router.get("/health", summary="Santé de l'API (route ouverte) et mode d'authentification")
def health(request: Request):
    """`auth` vaut "on" ou "off" (FLOWMON_AUTH=off) : l'interface s'en sert pour savoir s'il faut afficher la connexion."""
    mode = "on" if auth_settings(request).enabled else "off"
    try:
        with request.app.state.pool.connection(timeout=3) as conn:
            conn.execute("SELECT 1")
    except Exception:  # noqa: BLE001 : toute panne de base = 503, sans détail technique pour un appelant anonyme
        return JSONResponse({"status": "error", "database": False, "auth": mode}, status_code=503)
    return {"status": "ok", "database": True, "auth": mode}


@router.post("/register", status_code=201, summary="Inscription libre : crée un compte « en attente » (ne connecte pas)")
@account_errors
def register(body: RegisterBody, request: Request, conn=Depends(get_conn),
             limiter: RegistrationLimiter = Depends(registration_limiter)):
    # Deux freins contre le remplissage de la liste d'attente : un débit par adresse IP (toute demande compte, réussie ou non),
    # puis un plafond de comptes en attente de validation (au-delà, un administrateur doit d'abord traiter la file).
    wait = limiter.hit(client_ip(request))
    if wait:
        raise error("too_many_registrations", headers={"Retry-After": str(wait)})
    pending = conn.execute("SELECT count(*) AS n FROM app_user WHERE status = 'pending'").fetchone()["n"]
    if pending >= request.app.state.max_pending:
        raise error("registrations_full")
    name = store.normalize_name(body.display_name)          # obligatoire ici (la CLI, elle, a une valeur de repli)
    with conn.transaction():
        user = store.create_user(conn, email=body.email, password=body.password, display_name=name, role=DEFAULT_ROLE,
                                 status="pending", language=body.language)
        audit.record(conn, None, "account.register", target=("user", str(user["id"]), user["email"]),
                     details={"language": body.language}, request=request)
    return {"status": "pending"}


def _journal_refused_login(conn, request: Request, user: dict, action: str, details: dict) -> None:
    """Connexion refusée sur un compte existant. Personne n'est authentifié : pas d'auteur (`actor` NULL), le compte visé est la cible
    (ainsi le filtre « actions de X » du journal ne montre pas les tentatives d'un tiers sur le compte de X)."""
    with conn.transaction():
        audit.record(conn, None, action, target=("user", str(user["id"]), user["email"]), details=details, request=request)


@router.post("/login", summary="Connexion : pose le cookie de session")
def login(body: LoginBody, request: Request, response: Response, conn=Depends(get_conn),
          settings: AuthSettings = Depends(auth_settings), limiter: LoginRateLimiter = Depends(login_limiter),
          previous: SessionInfo | None = Depends(optional_session)):
    email = body.email.strip().lower()
    key = limiter.key(client_ip(request), email)
    wait = limiter.retry_after(key)
    if wait:
        raise error("too_many_attempts", headers={"Retry-After": str(wait)})
    user = store.get_user_by_email(conn, email)
    # On vérifie TOUJOURS un hachage (factice si l'e-mail est inconnu) : même durée, rien ne révèle l'existence du compte.
    password_ok = verify_password(body.password, user["password_hash"] if user else dummy_hash())
    if user is None or not password_ok:
        limiter.record_failure(key)
        if user is not None:             # compte EXISTANT seulement : un e-mail inconnu n'écrit rien (sinon n'importe qui remplit le journal)
            _journal_refused_login(conn, request, user, "auth.login_failed", {})
        raise error("invalid_credentials")
    limiter.record_success(key)
    # Mot de passe correct : seulement maintenant on révèle l'état du compte.
    if user["status"] in ("pending", "disabled"):
        _journal_refused_login(conn, request, user, "auth.login_blocked", {"reason": user["status"]})
        raise error("account_pending" if user["status"] == "pending" else "account_disabled")
    user.pop("password_hash")
    with conn.transaction():
        store.purge_expired_sessions(conn)
        if previous is not None:                              # nouvelle session = nouveau jeton (pas de fixation de session)
            store.delete_session(conn, previous.token_hash)
        token = store.create_session(conn, user["id"], settings.session_hours, ip=client_ip(request),
                                     user_agent=request.headers.get("user-agent"))
        store.record_login(conn, user["id"])
        audit.record(conn, user, "auth.login", request=request)
    set_session_cookie(response, token, settings)
    return {"user": me_payload(user)}


@router.post("/logout", status_code=204, response_class=Response, summary="Déconnexion : supprime la session et le cookie")
def logout(conn=Depends(get_conn), settings: AuthSettings = Depends(auth_settings),
           session: SessionInfo | None = Depends(optional_session)):
    if session is not None:
        store.delete_session(conn, session.token_hash)
    response = Response(status_code=204)
    clear_session_cookie(response, settings)
    return response


@router.get("/me", summary="Utilisateur connecté (401 not_authenticated sinon, et toujours en mode FLOWMON_AUTH=off)")
def me(session: SessionInfo = Depends(current_session)):
    return me_payload(session.user)


@router.patch("/me", summary="Change la langue (en|fr|it|null) et/ou le nom d'affichage")
@account_errors
def update_me(body: ProfileBody, conn=Depends(get_conn), session: SessionInfo = Depends(current_session)):
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    if changes.get("display_name", "") is None:
        del changes["display_name"]                           # display_name: null = ne pas toucher (il est obligatoire)
    return {"user": me_payload(store.update_profile(conn, session.user["id"], changes))}


def check_account_password(conn, request: Request, user: dict, password: str, limiter: LoginRateLimiter) -> None:
    """Revérifie le mot de passe du compte connecté (`user` = celui de la session) : change-password et suppression d'un projet.

    429 `too_many_attempts` (+ `Retry-After`) si le couple (IP, e-mail) est bloqué ; 401 `invalid_credentials` si le mot de passe est
    faux (l'échec compte pour le blocage, partagé avec la connexion) ; sinon remet le compteur à zéro. Le mot de passe n'est jamais journalisé.
    """
    key = limiter.key(client_ip(request), user["email"])
    wait = limiter.retry_after(key)
    if wait:
        raise error("too_many_attempts", headers={"Retry-After": str(wait)})
    row = store.get_user_by_email(conn, user["email"])
    if row is None or not verify_password(password, row["password_hash"]):
        limiter.record_failure(key)
        raise error("invalid_credentials", "Current password is incorrect")
    limiter.record_success(key)


@router.post("/change-password", status_code=204, response_class=Response,
             summary="Change le mot de passe (efface must_change_password, coupe les AUTRES sessions)")
@account_errors
def change_password(body: ChangePasswordBody, request: Request, conn=Depends(get_conn),
                    session: SessionInfo = Depends(current_session),
                    limiter: LoginRateLimiter = Depends(login_limiter)):
    user = session.user
    check_account_password(conn, request, user, body.current_password, limiter)
    if body.new_password == body.current_password:
        raise ApiError(422, "weak_password", "The new password must differ from the current one")
    with conn.transaction():
        store.set_password(conn, user["id"], body.new_password, must_change=False, keep_token_hash=session.token_hash)
        audit.record(conn, user, "auth.password_change", request=request)
    return Response(status_code=204)
