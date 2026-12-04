"""Journal d'audit en lecture seule (NOTES_N.md §7.2) : permission `audit.read` (admin), routeur à enregistrer dans `app.py` SANS préfixe
supplémentaire que `/api/v1` (les chemins portent déjà `/admin`).

* GET /admin/audit          filtres `from` <= ts < `to`, `category`, `action`, `actor` (id), `project` (code, ou `none` = actions communes),
                            `q` (texte dans l'e-mail ou le nom de l'auteur, le libellé de la cible), `limit` (1..200, 50) et `before`
                            (curseur : `audit_id` du dernier élément reçu) ; du plus récent au plus ancien.
* GET /admin/audit/facets   valeurs possibles des listes de filtres, lues dans le journal lui-même (comptes et projets supprimés compris).

Le serveur n'envoie PAS de phrase : l'interface la construit depuis `action`, `target` et `details` (clés i18n `audit.action.<code>`).
Ici `?project=` est un FILTRE, pas le choix d'un projet : `util.get_conn` l'ignore sur ce chemin (`AUDIT_PATH`).
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query

from ..audit import CATEGORIES
from .auth_deps import ApiError, require_permission
from .util import UTC, get_conn

router = APIRouter(prefix="/admin", tags=["Journal d'audit"], dependencies=[Depends(require_permission("audit.read"))])

DEFAULT_LIMIT, MAX_LIMIT = 50, 200


def _utc_iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _instant(text: str | None, name: str) -> dt.datetime | None:
    """Instant ISO (un instant sans décalage est lu en UTC) ; 422 `invalid_date` sinon."""
    if text in (None, ""):
        return None
    try:
        value = dt.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(422, "invalid_date", f"`{name}`: expected an ISO date-time (e.g. 2026-11-23T08:00:00Z)") from None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _like(text: str) -> str:
    """Motif ILIKE « contient » : % _ et \\ saisis par la personne sont des caractères ordinaires."""
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _row(r: dict) -> dict:
    actor = None if (r["actor_id"], r["actor_email"], r["actor_name"]) == (None, None, None) else \
        {"id": r["actor_id"], "email": r["actor_email"], "name": r["actor_name"]}
    target = None if r["target_type"] is None else {"type": r["target_type"], "code": r["target_code"], "label": r["target_label"]}
    return {"id": r["audit_id"], "ts": _utc_iso(r["ts"]), "actor": actor, "source": r["source"], "category": r["category"],
            "action": r["action"], "project": r["project_code"], "target": target, "details": r["details"], "ip": r["ip"]}


@router.get("/audit", summary="Journal d'audit : qui a fait quoi, quand (permission audit.read)")
def list_audit(start: str | None = Query(None, alias="from", description="instant ISO, inclus"),
               end: str | None = Query(None, alias="to", description="instant ISO, exclu"),
               category: str | None = Query(None, description="auth | account | config | data"),
               action: str | None = Query(None, description="code d'action exact (ex. config.price_version_add)"),
               actor: int | None = Query(None, description="identifiant du compte auteur"),
               project: str | None = Query(None, description="code du projet, ou `none` = actions communes (comptes)"),
               q: str | None = Query(None, max_length=100, description="texte dans l'e-mail ou le nom de l'auteur, ou le libellé de la cible"),
               limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
               before: int | None = Query(None, ge=1, description="curseur : `id` du dernier élément reçu"),
               conn=Depends(get_conn)):
    if category is not None and category not in CATEGORIES:
        raise ApiError(422, "invalid_category", f"`category` must be one of: {', '.join(CATEGORIES)}")
    where, params = ["TRUE"], {}
    for name, column, op, value in (("from", "ts", ">=", _instant(start, "from")), ("to", "ts", "<", _instant(end, "to"))):
        if value is not None:
            where.append(f"{column} {op} %({name}_)s")
            params[name + "_"] = value
    for column, value in (("category", category), ("action", action), ("actor_id", actor)):
        if value is not None:
            where.append(f"{column} = %({column})s")
            params[column] = value
    if project is not None:
        if project == "none":
            where.append("project_code IS NULL")
        else:
            where.append("project_code = %(project)s")
            params["project"] = project
    if q is not None and q.strip():
        where.append("(actor_email ILIKE %(q)s OR actor_name ILIKE %(q)s OR target_label ILIKE %(q)s)")
        params["q"] = _like(q.strip())
    if before is not None:
        where.append("audit_id < %(before)s")
        params["before"] = before
    rows = conn.execute(
        f"""SELECT audit_id, ts, actor_id, actor_email, actor_name, source, category, action, project_code, target_type, target_code,
                   target_label, details, ip
            FROM public.audit_log WHERE {' AND '.join(where)} ORDER BY audit_id DESC LIMIT %(n)s""", {**params, "n": limit + 1}).fetchall()
    page = rows[:limit]
    return {"rows": [_row(r) for r in page], "next_before": page[-1]["audit_id"] if len(rows) > limit else None}


@router.get("/audit/facets", summary="Valeurs des listes de filtres du journal : auteurs, projets, actions présentes (permission audit.read)")
def facets(conn=Depends(get_conn)):
    actors = conn.execute(
        """SELECT DISTINCT ON (actor_id) actor_id AS id, actor_email AS email, actor_name AS name
           FROM public.audit_log WHERE actor_id IS NOT NULL ORDER BY actor_id, audit_id DESC""").fetchall()
    actors.sort(key=lambda a: ((a["name"] or a["email"] or "").lower(), a["id"]))
    projects = conn.execute(
        """SELECT l.code, COALESCE(p.name, l.code) AS name
           FROM (SELECT DISTINCT project_code AS code FROM public.audit_log WHERE project_code IS NOT NULL) l
                LEFT JOIN public.project p ON p.code = l.code ORDER BY lower(COALESCE(p.name, l.code)), l.code""").fetchall()
    actions = [r["action"] for r in conn.execute("SELECT DISTINCT action FROM public.audit_log ORDER BY action").fetchall()]
    return {"actors": actors, "projects": projects, "actions": actions}
