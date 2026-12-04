"""Vue « Données » : valeurs horaires brutes d'un flux avec leur provenance, correction avec motif, rétablissement (NOTES_N.md §7.4).

Lecture (permission `data.read`, rangé dans la boucle de `app.py`) :
* GET  /data/hours?flow=&from=&to=           une ligne PAR HEURE (trous compris), 31 jours au plus (422 `range_too_long`)
* GET  /data/corrections?flow=&from=&to=&status=   historique des corrections de l'usine, le plus récent d'abord

Écriture (permission `data.correct` : admin et manager) :
* POST /data/corrections                     `{flow, t, quantity, reason}` -> 201 `{correction}`
* POST /data/corrections/{id}/restore        rétablit l'état d'origine -> `{correction}`

Aucun euro dans ces routes. Toute la logique (transaction, journal d'audit, erreurs métier) est dans `flowmon/corrections.py` ;
après la transaction, la route rafraîchit l'agrégat journalier sur la fenêtre touchée (TimescaleDB seulement).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict

from .. import audit, corrections
from .auth_deps import ApiError, require_permission
from .util import get_conn, get_site, parse_time

router = APIRouter(tags=["Données horaires et corrections"])
_can_correct = Depends(require_permission("data.correct"))


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    flow: str
    t: str                     # début de l'heure : ISO, sans décalage = heure locale du site
    quantity: float            # NaN / infini / négatif : refusés par `corrections.check_quantity` (invalid_quantity)
    reason: str


def _time(text: str, tz, name: str):
    from fastapi import HTTPException
    try:
        return parse_time(text, tz, name)
    except HTTPException as exc:
        raise ApiError(422, "invalid_time", str(exc.detail)) from None


@router.get("/data/hours")
def hours(flow: str = Query(..., description="code du flux"), from_: str = Query(..., alias="from", description="début inclus : AAAA-MM-JJ ou ISO"),
          to: str = Query(..., description="fin exclue"), conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    start, end = _time(from_, tz, "from"), _time(to, tz, "to")
    result = corrections.list_hours(conn, flow, start, end, tz)
    result["from"], result["to"] = start.astimezone(tz).isoformat(), end.astimezone(tz).isoformat()
    return result


@router.get("/data/corrections")
def list_corrections(flow: str | None = Query(None), from_: str | None = Query(None, alias="from", description="heure corrigée >= (AAAA-MM-JJ ou ISO)"),
                     to: str | None = Query(None, description="heure corrigée < "), status: str | None = Query(None, description="active | reverted | superseded"),
                     limit: int = Query(500, ge=1, le=1000), conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    start = _time(from_, tz, "from") if from_ else None
    end = _time(to, tz, "to") if to else None
    if flow:
        corrections.get_flow(conn, flow)                      # 404 unknown_flow plutôt qu'une liste vide
    return {"corrections": corrections.list_corrections(conn, tz, flow_code=flow, start=start, end=end, status=status, limit=limit)}


def _after(conn, result: dict, tz) -> dict:
    """Après la transaction (la connexion est hors transaction) : agrégat journalier de la fenêtre touchée."""
    corrections.refresh_daily_window(conn, *result["window"], tz)
    return {"correction": result["correction"]}


@router.post("/data/corrections", status_code=201)
def create_correction(body: CorrectionIn, request: Request, user=_can_correct, conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    result = corrections.correct(conn, user, body.flow, body.t, body.quantity, body.reason, tz, project=audit.project_code(request, conn), request=request)
    return _after(conn, result, tz)


@router.post("/data/corrections/{correction_id}/restore")
def restore_correction(correction_id: int, request: Request, user=_can_correct, conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    result = corrections.restore(conn, user, correction_id, tz, project=audit.project_code(request, conn), request=request)
    return _after(conn, result, tz)
