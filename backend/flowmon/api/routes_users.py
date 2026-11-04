"""Administration des comptes (permission `users.manage`, donc rôle admin) : validation, rôles, désactivation, mot de passe."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from ..auth import store
from ..auth.permissions import permissions_for, role_sort_key
from .auth_deps import require_permission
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


class UserPatch(BaseModel):
    role: str | None = Field(None, max_length=50)                     # code de rôle (invalid_role s'il est inconnu)
    status: Literal["active", "disabled"] | None = None               # approuver un compte en attente : POST .../approve


@router.get("/users", summary="Liste des comptes (filtre ?status=pending|active|disabled), les plus anciens d'abord")
def list_users(status: Literal["pending", "active", "disabled"] | None = Query(None), conn=Depends(get_conn)):
    return {"users": [admin_user_payload(u) for u in store.list_users(conn, status)]}


@router.post("/users/{user_id}/approve", summary="Valide un compte en attente (pending -> active)")
@account_errors
def approve(user_id: int, conn=Depends(get_conn), actor: dict | None = Depends(require_permission("users.manage"))):
    return {"user": admin_user_payload(store.approve_user(conn, user_id, actor["id"] if actor else None))}


@router.post("/users/{user_id}/reject", status_code=204, response_class=Response,
             summary="Refuse une inscription : supprime le compte en attente")
@account_errors
def reject(user_id: int, conn=Depends(get_conn)):
    store.reject_user(conn, user_id)
    return Response(status_code=204)


@router.patch("/users/{user_id}", summary="Change le rôle et/ou active/désactive un compte (désactiver coupe ses sessions)")
@account_errors
def patch_user(user_id: int, body: UserPatch, conn=Depends(get_conn),
               actor: dict | None = Depends(require_permission("users.manage"))):
    changes = body.model_dump(exclude_none=True)
    return {"user": admin_user_payload(store.update_user(conn, user_id, changes, actor["id"] if actor else None))}


@router.post("/users/{user_id}/reset-password",
             summary="Mot de passe temporaire (affiché UNE fois) ; l'utilisateur devra le changer, ses sessions sont coupées")
@account_errors
def reset_password(user_id: int, conn=Depends(get_conn)):
    return {"temporary_password": store.reset_password(conn, user_id)}


@router.get("/roles", summary="Rôles et permissions de chacun")
def roles(conn=Depends(get_conn)):
    rows = conn.execute("SELECT code, label FROM role").fetchall()
    rows.sort(key=lambda r: role_sort_key(r["code"]))
    return {"roles": [{"code": r["code"], "label": r["label"], "permissions": permissions_for(r["code"])} for r in rows]}
