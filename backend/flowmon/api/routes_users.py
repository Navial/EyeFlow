"""Administration des comptes (permission `users.manage`, donc rôle admin) : validation, création, édition, rôles, désactivation,
mot de passe, suppression et sessions. Chaque changement est journalisé (`account.*`, NOTES_N §7.2) dans la même transaction."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from .. import audit
from ..auth import store
from ..auth.permissions import DEFAULT_ROLE, permissions_for, role_sort_key
from .auth_deps import ApiError, SessionInfo, optional_session, require_permission
from .routes_auth import account_errors
from .util import get_conn

router = APIRouter(prefix="/admin", tags=["Administration des comptes"],
                   dependencies=[Depends(require_permission("users.manage"))])

ADMIN_USER_FIELDS = ("id", "email", "display_name", "role", "status", "language", "created_at", "approved_at",
                     "last_login_at", "must_change_password")


def admin_user_payload(user: dict) -> dict:
    """Forme d'un utilisateur dans /admin/users (dates en UTC, pour ne pas dépendre du fuseau de la connexion)."""
    out = {k: user[k] for k in ADMIN_USER_FIELDS}
    for k in ("created_at", "approved_at", "last_login_at"):
        if isinstance(out[k], dt.datetime):
            out[k] = out[k].astimezone(dt.timezone.utc).isoformat()
    return out


def _target(user: dict) -> tuple[str, str, str]:
    return ("user", str(user["id"]), user["email"])


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(dt.timezone.utc).isoformat()


class UserPatch(BaseModel):
    role: str | None = Field(None, max_length=50)                     # code de rôle (invalid_role s'il est inconnu)
    status: Literal["active", "disabled"] | None = None               # approuver un compte en attente : POST .../approve
    display_name: str | None = Field(None, max_length=400)           # même validation que l'inscription (invalid_display_name)
    email: str | None = Field(None, max_length=320)                  # invalid_email / email_taken ; coupe les sessions du compte


class UserCreate(BaseModel):
    email: str = Field(max_length=320)
    display_name: str = Field(max_length=400)
    role: str = Field(DEFAULT_ROLE, max_length=50)
    language: Literal["en", "fr", "it"] | None = None


@router.get("/users", summary="Liste des comptes (filtre ?status=pending|active|disabled), les plus anciens d'abord")
def list_users(status: Literal["pending", "active", "disabled"] | None = Query(None), conn=Depends(get_conn)):
    return {"users": [admin_user_payload(u) for u in store.list_users(conn, status)]}


@router.post("/users", status_code=201,
             summary="Crée un compte ACTIF avec un mot de passe temporaire (affiché UNE fois, à changer à la première connexion)")
@account_errors
def create_account(body: UserCreate, request: Request, conn=Depends(get_conn),
                   actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user, temporary = store.create_account(conn, email=body.email, display_name=body.display_name, role=body.role,
                                               language=body.language, approver_id=actor["id"] if actor else None)
        audit.record(conn, actor, "account.create", target=_target(user),
                     details={"role": user["role"], "language": user["language"]}, request=request)
    return {"user": admin_user_payload(user), "temporary_password": temporary}


@router.post("/users/{user_id}/approve", summary="Valide un compte en attente (pending -> active)")
@account_errors
def approve(user_id: int, request: Request, conn=Depends(get_conn),
            actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user, changed = store.approve_user_changed(conn, user_id, actor["id"] if actor else None)
        if changed:                                           # déjà actif (validation simultanée) : rien de changé, rien à journaliser
            audit.record(conn, actor, "account.approve", target=_target(user),
                         details={"changes": {"status": ["pending", "active"]}}, request=request)
    return {"user": admin_user_payload(user)}


@router.post("/users/{user_id}/reject", status_code=204, response_class=Response,
             summary="Refuse une inscription : supprime le compte en attente")
@account_errors
def reject(user_id: int, request: Request, conn=Depends(get_conn),
           actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user = store.reject_user(conn, user_id)
        audit.record(conn, actor, "account.reject", target=_target(user), request=request)
    return Response(status_code=204)


@router.patch("/users/{user_id}",
              summary="Modifie nom, e-mail, rôle et/ou statut (désactiver ou changer l'e-mail coupe les sessions du compte)")
@account_errors
def patch_user(user_id: int, body: UserPatch, request: Request, conn=Depends(get_conn),
               actor: dict | None = Depends(require_permission("users.manage")),
               session: SessionInfo | None = Depends(optional_session)):
    changes = body.model_dump(exclude_none=True)
    with conn.transaction():
        # Un administrateur qui change SON PROPRE e-mail garde sa session courante (sinon il serait déconnecté en pleine action).
        user, events = store.apply_account_changes(conn, user_id, changes, actor["id"] if actor else None,
                                                   keep_token_hash=session.token_hash if session else None)
        for action, details in events:                        # un événement par changement : edit, role_change, disable / enable
            audit.record(conn, actor, action, target=_target(user), details=details, request=request)
    return {"user": admin_user_payload(user)}


@router.delete("/users/{user_id}", status_code=204, response_class=Response,
               summary="Supprime un compte DÉSACTIVÉ (jamais soi-même) ; `confirm` = e-mail du compte")
@account_errors
def delete_account(user_id: int, request: Request,
                   confirm: str | None = Query(None, max_length=320, description="doit être l'e-mail du compte à supprimer"),
                   conn=Depends(get_conn), actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user = store.check_deletable(conn, user_id, actor["id"] if actor else None)       # 404, 409 self_delete, 409 invalid_state
        if (confirm or "").strip().lower() != user["email"]:
            raise ApiError(422, "confirm_mismatch", "`confirm` must be the email address of the account to delete")
        store.delete_user(conn, user_id, actor["id"] if actor else None)
        audit.record(conn, actor, "account.delete", target=_target(user),
                     details={"role": user["role"], "display_name": user["display_name"]}, request=request)
    return Response(status_code=204)


@router.post("/users/{user_id}/reset-password",
             summary="Mot de passe temporaire (affiché UNE fois) ; l'utilisateur devra le changer, ses sessions sont coupées")
@account_errors
def reset_password(user_id: int, request: Request, conn=Depends(get_conn),
                   actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user = store.get_user(conn, user_id)
        if user is None:
            raise store.UserNotFound("User not found")
        temporary = store.reset_password(conn, user_id)
        audit.record(conn, actor, "account.reset_password", target=_target(user), request=request)   # jamais le mot de passe lui-même
    return {"temporary_password": temporary}


# ----------------------------------------------------------------------------- sessions d'un compte
@router.get("/users/{user_id}/sessions",
            summary="Sessions ouvertes d'un compte (identifiant opaque, jamais le hachage du jeton) ; `current` = la session de l'appelant")
@account_errors
def list_sessions(user_id: int, conn=Depends(get_conn), session: SessionInfo | None = Depends(optional_session)):
    rows = store.list_sessions(conn, user_id, session.token_hash if session else None)
    return [{"id": r["id"], "created_at": _iso(r["created_at"]), "last_seen_at": _iso(r["last_seen_at"]),
             "expires_at": _iso(r["expires_at"]), "ip": r["ip"], "user_agent": r["user_agent"], "current": r["current"]}
            for r in rows]


@router.delete("/users/{user_id}/sessions", status_code=204, response_class=Response,
               summary="Force la déconnexion du compte : supprime TOUTES ses sessions")
@account_errors
def revoke_all_sessions(user_id: int, request: Request, conn=Depends(get_conn),
                        actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user = store.get_user(conn, user_id)
        if user is None:
            raise store.UserNotFound("User not found")
        count = store.delete_user_sessions(conn, user_id)
        if count:                                             # aucune session = rien de changé, rien à journaliser
            audit.record(conn, actor, "account.session_revoke", target=_target(user),
                         details={"scope": "all", "count": count}, request=request)
    return Response(status_code=204)


@router.delete("/users/{user_id}/sessions/{session_id}", status_code=204, response_class=Response,
               summary="Force la déconnexion d'UNE session (identifiant opaque donné par la liste)")
@account_errors
def revoke_session(user_id: int, session_id: str, request: Request, conn=Depends(get_conn),
                   actor: dict | None = Depends(require_permission("users.manage"))):
    with conn.transaction():
        user = store.get_user(conn, user_id)
        if user is None:
            raise store.UserNotFound("User not found")
        store.revoke_session(conn, user_id, session_id)
        audit.record(conn, actor, "account.session_revoke", target=_target(user),
                     details={"scope": "one", "count": 1}, request=request)
    return Response(status_code=204)


@router.get("/roles", summary="Rôles et permissions de chacun")
def roles(conn=Depends(get_conn)):
    rows = conn.execute("SELECT code, label FROM role").fetchall()
    rows.sort(key=lambda r: role_sort_key(r["code"]))
    return {"roles": [{"code": r["code"], "label": r["label"], "permissions": permissions_for(r["code"])} for r in rows]}
