"""Stocks avec capteur de niveau (citerne de mazout) : remplissages à chiffrer et cohérence niveau / débit.

* GET  /storage/refills                     liste des remplissages détectés (finance.read : elle porte les prix) ;
* POST /storage/refills/{id}/price          saisir (ou corriger) le prix d'un plein (finance.edit) ;
* POST /storage/refills/{id}/dismiss        « ce n'est pas une livraison » (finance.edit) ;
* GET  /storage/{code}/consistency          niveau relevé contre sortie mesurée (data.read, pas d'euros).

La logique est dans flowmon/storage.py ; ici seulement l'accès, la validation et la forme des réponses.
"""
from __future__ import annotations

from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .. import storage
from .auth_deps import require_permission
from .i18n import Names, get_names
from .util import Period, floor_hour, get_conn, get_site, local_iso, period_params

router = APIRouter(tags=["Stocks et remplissages"])
finance_read = [Depends(require_permission("finance.read"))]


class PriceBody(BaseModel):
    """Le prix du plein : par unité (€/L) OU montant total de la facture (le prix par unité s'en déduit)."""
    model_config = ConfigDict(extra="forbid")
    unit_price: float | None = Field(None, gt=0, le=100000)
    total_price: float | None = Field(None, gt=0, le=100000000)


def _row(r: dict, tz, names: Names, units: dict) -> dict:
    unit_price = r["unit_price"]
    return {"id": r["refill_id"], "entity": r["entity_code"], "entity_name": r["entity_name"],
            "entity_names": names.of("entity", r["entity_code"]), "resource": r["resource_code"],
            "unit": units.get(r["resource_code"]), "t": local_iso(r["ts"], tz), "quantity": round(r["quantity"], 1), "hours": r["hours"],
            "level_before": r["level_before"], "level_after": r["level_after"], "status": r["status"],
            "unit_price": unit_price, "total_price": None if unit_price is None else round(unit_price * r["quantity"], 2),
            "priced_at": local_iso(r["priced_at"], tz) if r["priced_at"] else None, "priced_by": r["priced_by"],
            "simulated": r["origin"] == "simulated"}


def _rows(conn, site, names, status=None, entity=None, limit=200, refill_id=None) -> list[dict]:
    tz = ZoneInfo(site["timezone"])
    units = {r["code"]: r["unit"] for r in conn.execute("SELECT code, unit FROM resource").fetchall()}
    return [_row(r, tz, names, units) for r in storage.list_refills(conn, status, entity, limit, refill_id)]


@router.get("/storage/refills", dependencies=finance_read, summary="Remplissages détectés (citerne) et leur prix")
def refills(status: str | None = Query(None, description="pending | priced | dismissed (vide = tous)"),
            entity: str | None = Query(None), limit: int = Query(200, ge=1, le=1000),
            conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    if status not in (None, "pending", "priced", "dismissed"):
        raise HTTPException(422, "`status` doit être pending, priced ou dismissed")
    pending = conn.execute("SELECT count(*) AS n FROM storage_refill WHERE status = 'pending'").fetchone()["n"]
    return {"meta": {"currency": site["currency"], "pending": pending}, "rows": _rows(conn, site, names, status, entity, limit)}


def _change(conn, site, names, refill_id: int, action):
    with conn.transaction():
        try:
            action()
        except storage.StorageError as exc:
            code = str(exc)
            if code == "unknown_refill":
                raise HTTPException(404, "Unknown refill") from None
            raise HTTPException(422, "Invalid price") from None
    return _rows(conn, site, names, refill_id=refill_id)[0]


@router.post("/storage/refills/{refill_id}/price", summary="Saisir (ou corriger) le prix d'un plein")
def price(refill_id: int, body: PriceBody, user=Depends(require_permission("finance.edit")),
          conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    if (body.unit_price is None) == (body.total_price is None):
        raise HTTPException(422, "Give either `unit_price` or `total_price`")
    unit = body.unit_price
    if unit is None:
        refill = conn.execute("SELECT quantity FROM storage_refill WHERE refill_id = %s", (refill_id,)).fetchone()
        if refill is None:
            raise HTTPException(404, "Unknown refill")
        unit = body.total_price / refill["quantity"]
    return _change(conn, site, names, refill_id,
                   lambda: storage.price_refill(conn, refill_id, unit, user["id"] if user else None))


@router.post("/storage/refills/{refill_id}/dismiss", summary="Ce n'est pas une livraison : ne plus demander de prix")
def dismiss(refill_id: int, user=Depends(require_permission("finance.edit")),
            conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    return _change(conn, site, names, refill_id,
                   lambda: storage.dismiss_refill(conn, refill_id, user["id"] if user else None))


@router.get("/storage/{code}/consistency", summary="Niveau relevé contre sortie mesurée (cohérence des deux capteurs)")
def consistency(code: str, period: Period = Depends(period_params), conn=Depends(get_conn)):
    if conn.execute("SELECT 1 FROM entity WHERE code = %s", (code,)).fetchone() is None:
        raise HTTPException(404, f"entité inconnue : {code}")
    if not conn.execute("SELECT 1 FROM flow WHERE to_entity = %s AND usage = 'storage' AND active", (code,)).fetchone():
        raise HTTPException(422, f"'{code}' n'est pas un stock (aucune entrée d'usage « stockage »)")
    resources = [r["resource_code"] for r in conn.execute(
        "SELECT DISTINCT resource_code FROM storage_reading WHERE entity_code = %s", (code,)).fetchall()]
    if not resources:
        return {"meta": {**period.meta(), "entity": code}, "available": False}
    resource = resources[0]
    unit = conn.execute("SELECT unit FROM resource WHERE code = %s", (resource,)).fetchone()["unit"]
    result = storage.consistency(conn, code, resource, floor_hour(period.start), period.end, period.tz)
    return {"meta": {**period.meta(), "entity": code, "resource": resource, "unit": unit}, "available": True, **result}
