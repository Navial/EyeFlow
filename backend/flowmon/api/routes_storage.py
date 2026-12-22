"""Stocks livrés (citerne, silo...) : remplissages détectés, livraisons saisies, relevés de jauge, niveau et cohérence.

Avec capteur de niveau :
* GET  /storage/refills                     pleins détectés ET livraisons saisies (finance.read : la liste porte les prix) ;
* POST /storage/refills/{id}/price          saisir (ou corriger) le prix d'un plein détecté (finance.edit) ;
* POST /storage/refills/{id}/dismiss        « ce n'est pas une livraison » (finance.edit) ;
* GET  /storage/{code}/consistency          niveau relevé contre sortie mesurée (data.read, pas d'euros) ; `resource` si le stock en a plusieurs.
Sans capteur de niveau (NOTES_L.md §B), ou pour une livraison que le capteur n'a pas vue :
* GET/POST /storage/{code}/deliveries       livraisons saisies : lecture finance.read, saisie finance.edit ;
* POST /storage/{code}/deliveries/{id}/price  prix d'une livraison saisie (finance.edit) ; DELETE .../{id} : supprimer (finance.edit) ;
* GET/POST /storage/{code}/gauges           relevés de jauge (stock sans capteur) : lecture finance.read, saisie finance.edit ; DELETE .../{id} ;
* GET  /storage/{code}/state                comment le niveau est connu (capteur / déduit), dernier relevé, dernière livraison (data.read, pas d'euros).
Le niveau lui-même est servi par `/graph` et `/storage/{code}/level` (routes_graph.py), avec l'indicateur `estimated` quand il est déduit.

La logique est dans flowmon/storage.py ; ici seulement l'accès, la validation et la forme des réponses.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import audit, sources, storage
from .auth_deps import ApiError, require_permission
from .i18n import Names, get_names
from .util import Period, floor_hour, get_conn, get_site, local_iso, parse_time, period_params

router = APIRouter(tags=["Stocks et remplissages"])
finance_read = [Depends(require_permission("finance.read"))]


class PriceBody(BaseModel):
    """Le prix du plein : par unité (€/L) OU montant total de la facture (le prix par unité s'en déduit)."""
    model_config = ConfigDict(extra="forbid")
    unit_price: float | None = Field(None, gt=0, le=100000)
    total_price: float | None = Field(None, gt=0, le=100000000)


# Erreurs de storage.py -> (statut HTTP, détail anglais). Le `code` stable est le message de l'exception.
STORAGE_ERRORS = {
    "unknown_refill": (404, "Unknown refill"),
    "unknown_delivery": (404, "Unknown delivery"),
    "unknown_gauge": (404, "Unknown gauge reading"),
    "invalid_price": (422, "Invalid price"),
    "invalid_quantity": (422, "The quantity must be a positive number"),
    "invalid_level": (422, "The level must be a number of 0 or more"),
    "level_above_capacity": (422, "The level is above the capacity of the stock"),
    "future_instant": (422, "The date and time cannot be in the future"),
    "not_a_delivered_stock": (422, "This stock is not filled by deliveries from outside the plant"),
    "delivery_exists": (409, "A delivery is already entered at this exact time"),
    "gauge_exists": (409, "A gauge reading is already entered at this exact time"),
    "refill_exists": (409, "A refill detected by the level sensor already covers this hour: enter its price instead of adding a delivery"),
}


def _storage_error(exc: storage.StorageError) -> ApiError:
    code = str(exc)
    status, detail = STORAGE_ERRORS.get(code, (422, code))
    return ApiError(status, code, detail)


def _row(r: dict, tz, names: Names, units: dict) -> dict:
    unit_price = r["unit_price"]
    return {"id": r["refill_id"], "kind": "refill", "entity": r["entity_code"], "entity_name": r["entity_name"],
            "entity_names": names.of("entity", r["entity_code"]), "resource": r["resource_code"],
            "unit": units.get(r["resource_code"]), "t": local_iso(r["ts"], tz), "quantity": round(r["quantity"], 1), "hours": r["hours"],
            "level_before": r["level_before"], "level_after": r["level_after"], "status": r["status"],
            "unit_price": unit_price, "total_price": None if unit_price is None else round(unit_price * r["quantity"], 2),
            "priced_at": local_iso(r["priced_at"], tz) if r["priced_at"] else None, "priced_by": r["priced_by"],
            "simulated": r["origin"] == "simulated", "entered_by": None}


def _delivery_row(r: dict, tz, names: Names, units: dict) -> dict:
    """Une livraison saisie, sous la même forme qu'un plein détecté (`kind: delivery`) : la liste des « Pleins et livraisons » les mêle."""
    unit_price = r["unit_price"]
    return {"id": r["delivery_id"], "kind": "delivery", "entity": r["entity_code"], "entity_name": r["entity_name"],
            "entity_names": names.of("entity", r["entity_code"]), "resource": r["resource_code"],
            "unit": units.get(r["resource_code"]), "t": local_iso(r["ts"], tz), "quantity": round(r["quantity"], 1), "hours": 1,
            "level_before": None, "level_after": None, "status": "pending" if unit_price is None else "priced",
            "unit_price": unit_price, "total_price": None if unit_price is None else round(unit_price * r["quantity"], 2),
            "priced_at": local_iso(r["priced_at"], tz) if r["priced_at"] else None, "priced_by": r["priced_by"],
            "simulated": r["origin"] == "simulated", "entered_by": r["created_by"]}


def _units(conn) -> dict:
    return {r["code"]: r["unit"] for r in conn.execute("SELECT code, unit FROM resource").fetchall()}


def _rows(conn, site, names, status=None, entity=None, limit=200, refill_id=None) -> list[dict]:
    tz = ZoneInfo(site["timezone"])
    units = _units(conn)
    return [_row(r, tz, names, units) for r in storage.list_refills(conn, status, entity, limit, refill_id)]


def _delivery_rows(conn, site, names, status=None, entity=None, limit=200, delivery_id=None) -> list[dict]:
    tz = ZoneInfo(site["timezone"])
    units = _units(conn)
    return [_delivery_row(r, tz, names, units) for r in storage.list_deliveries(conn, status, entity, limit, delivery_id)]


@router.get("/storage/refills", dependencies=finance_read, summary="Pleins détectés (capteur de niveau) et livraisons saisies, avec leur prix")
def refills(status: str | None = Query(None, description="pending | priced | dismissed (vide = tous ; dismissed = pleins détectés écartés)"),
            entity: str | None = Query(None), limit: int = Query(200, ge=1, le=1000),
            conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    if status not in (None, "pending", "priced", "dismissed"):
        raise HTTPException(422, "`status` doit être pending, priced ou dismissed")
    pending = (conn.execute("SELECT count(*) AS n FROM storage_refill WHERE status = 'pending'").fetchone()["n"]
               + conn.execute("SELECT count(*) AS n FROM storage_delivery WHERE unit_price IS NULL").fetchone()["n"])
    rows = _rows(conn, site, names, status, entity, limit)
    if status != "dismissed":
        rows += _delivery_rows(conn, site, names, status, entity, limit)
    rows.sort(key=lambda r: (dt.datetime.fromisoformat(r["t"]), r["kind"], r["id"]), reverse=True)
    return {"meta": {"currency": site["currency"], "pending": pending}, "rows": rows[:limit]}


def _change(conn, site, names, refill_id: int, action):
    """`action()` s'exécute dans la transaction (le journal d'audit aussi : voir `_refill_audit`)."""
    with conn.transaction():
        try:
            action()
        except storage.StorageError as exc:
            raise _storage_error(exc) from None
    return _rows(conn, site, names, refill_id=refill_id)[0]


def _refill_audit(conn, user, request, name: str, refill_id: int, refill: dict | None, *, unit_price=None, priced: bool = False) -> None:
    """Journal d'un plein détecté : prix saisi (`changes.unit_price`) ou « ce n'est pas une livraison »."""
    refill = refill or conn.execute("SELECT entity_code, resource_code, ts, quantity, unit_price, status FROM storage_refill WHERE refill_id = %s", (refill_id,)).fetchone()
    details = {"entity": refill["entity_code"], "resource": refill["resource_code"], "t": refill["ts"], "quantity": refill["quantity"]}
    if priced:
        details["changes"] = {"unit_price": [refill["unit_price"], unit_price]}
    else:
        details["changes"] = {"status": [refill["status"], "dismissed"]}
    audit.record(conn, user, name, project=audit.project_code(request, conn), target=("refill", str(refill_id), refill["entity_code"]),
                 details=details, request=request)


@router.post("/storage/refills/{refill_id}/price", summary="Saisir (ou corriger) le prix d'un plein")
def price(refill_id: int, body: PriceBody, request: Request, user=Depends(require_permission("finance.edit")),
          conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    if (body.unit_price is None) == (body.total_price is None):
        raise HTTPException(422, "Give either `unit_price` or `total_price`")
    unit = body.unit_price
    if unit is None:
        refill = conn.execute("SELECT quantity FROM storage_refill WHERE refill_id = %s", (refill_id,)).fetchone()
        if refill is None:
            raise HTTPException(404, "Unknown refill")
        unit = body.total_price / refill["quantity"]

    def action():
        before = conn.execute("SELECT entity_code, resource_code, ts, quantity, unit_price, status FROM storage_refill WHERE refill_id = %s", (refill_id,)).fetchone()
        done = storage.price_refill(conn, refill_id, unit, user["id"] if user else None)
        _refill_audit(conn, user, request, "config.refill_price", refill_id, before, unit_price=done["unit_price"], priced=True)
    return _change(conn, site, names, refill_id, action)


@router.post("/storage/refills/{refill_id}/dismiss", summary="Ce n'est pas une livraison : ne plus demander de prix")
def dismiss(refill_id: int, request: Request, user=Depends(require_permission("finance.edit")),
            conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    def action():
        before = conn.execute("SELECT entity_code, resource_code, ts, quantity, unit_price, status FROM storage_refill WHERE refill_id = %s", (refill_id,)).fetchone()
        storage.dismiss_refill(conn, refill_id, user["id"] if user else None)
        start = storage.floor_hour(before["ts"])                       # la consommation déduite du niveau ne compte plus cette livraison
        end = min(start + (storage.DISMISSED_SPIKE_HOURS + 24) * storage.HOUR, storage.floor_hour(dt.datetime.now(dt.timezone.utc)))
        sources.refresh_stock(conn, before["entity_code"], before["resource_code"], start, end)
        _refill_audit(conn, user, request, "config.refill_dismiss", refill_id, before)
    return _change(conn, site, names, refill_id, action)


# ============================================================================ stock : résolution du code et de la ressource
def _stock_resource(conn, code: str, resource: str | None) -> str:
    """Ressource du stock `code` : celle demandée, sinon l'unique ressource stockée. 404 équipement inconnu, 422 pas un stock / ressource à préciser."""
    if conn.execute("SELECT 1 FROM entity WHERE code = %s", (code,)).fetchone() is None:
        raise ApiError(404, "unknown_entity", f"Unknown entity '{code}'")
    stored = storage.stock_resources(conn, code)
    if not stored:
        raise ApiError(422, "not_a_stock", f"'{code}' is not a stock (no input with usage 'storage')")
    if resource is None:
        if len(stored) > 1:
            raise ApiError(422, "resource_required", f"'{code}' stores several resources ({', '.join(stored)}): give `resource`")
        return stored[0]
    if resource not in stored:
        raise ApiError(422, "unknown_resource", f"'{code}' does not store the resource '{resource}'")
    return resource


def _instant(text: str, site) -> dt.datetime:
    try:
        return parse_time(text, site["tz"], "t")
    except HTTPException:
        raise ApiError(422, "invalid_instant", f"Invalid date and time: '{text}' (expected an ISO date-time such as 2026-11-18T08:30)") from None


class DeliveryBody(BaseModel):
    """Une livraison reçue : instant, quantité (unité de la ressource), prix par unité facultatif (absent = à chiffrer, jamais 0)."""
    model_config = ConfigDict(extra="forbid")
    t: str = Field(min_length=10, max_length=40)
    quantity: float = Field(gt=0, le=1_000_000_000)
    unit_price: float | None = Field(None, gt=0, le=100000)
    resource: str | None = None


class GaugeBody(BaseModel):
    """Un relevé de jauge : instant et niveau lu (unité de la ressource)."""
    model_config = ConfigDict(extra="forbid")
    t: str = Field(min_length=10, max_length=40)
    level: float = Field(ge=0, le=1_000_000_000)
    resource: str | None = None


class DeliveryPriceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_price: float = Field(gt=0, le=100000)


# ============================================================================ livraisons saisies
@router.get("/storage/{code}/deliveries", dependencies=finance_read, summary="Livraisons saisies d'un stock (la plus récente d'abord)")
def deliveries(code: str, resource: str | None = Query(None), limit: int = Query(200, ge=1, le=1000),
               conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    _stock_resource(conn, code, resource)
    return {"meta": {"currency": site["currency"], "entity": code}, "rows": _delivery_rows(conn, site, names, None, code, limit)}


@router.post("/storage/{code}/deliveries", status_code=201, summary="Saisir une livraison reçue (stock sans capteur, ou livraison non détectée)")
def add_delivery(code: str, body: DeliveryBody, request: Request, user=Depends(require_permission("finance.edit")),
                 conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    resource = _stock_resource(conn, code, body.resource)
    ts = _instant(body.t, site)
    with conn.transaction():
        try:
            row = storage.add_delivery(conn, code, resource, ts, body.quantity, body.unit_price, user["id"] if user else None)
        except storage.StorageError as exc:
            raise _storage_error(exc) from None
        audit.record(conn, user, "config.delivery_add", project=audit.project_code(request, conn), target=("delivery", str(row["delivery_id"]), code),
                     details={"entity": code, "resource": resource, "t": row["ts"], "quantity": row["quantity"], "unit_price": row["unit_price"]}, request=request)
    return _delivery_rows(conn, site, names, delivery_id=row["delivery_id"])[0]


@router.post("/storage/{code}/deliveries/{delivery_id}/price", summary="Saisir (ou corriger) le prix par unité d'une livraison saisie")
def price_delivery(code: str, delivery_id: int, body: DeliveryPriceBody, request: Request, user=Depends(require_permission("finance.edit")),
                   conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    _delivery_of(conn, code, delivery_id)
    with conn.transaction():
        try:
            before = conn.execute("SELECT unit_price::float AS unit_price FROM storage_delivery WHERE delivery_id = %s", (delivery_id,)).fetchone()
            done = storage.price_delivery(conn, delivery_id, body.unit_price, user["id"] if user else None)
        except storage.StorageError as exc:
            raise _storage_error(exc) from None
        audit.record(conn, user, "config.delivery_price", project=audit.project_code(request, conn), target=("delivery", str(delivery_id), code), request=request,
                     details={"entity": code, "resource": done["resource_code"], "t": done["ts"], "quantity": done["quantity"],
                              "changes": {"unit_price": [None if before is None else before["unit_price"], done["unit_price"]]}})
    return _delivery_rows(conn, site, names, delivery_id=delivery_id)[0]


@router.delete("/storage/{code}/deliveries/{delivery_id}", status_code=204, dependencies=[Depends(require_permission("finance.edit"))],
               summary="Supprimer une livraison saisie par erreur")
def delete_delivery(code: str, delivery_id: int, request: Request, conn=Depends(get_conn), user=Depends(require_permission("finance.edit"))):
    _delivery_of(conn, code, delivery_id)
    with conn.transaction():
        try:
            gone = storage.delete_delivery(conn, delivery_id)
        except storage.StorageError as exc:
            raise _storage_error(exc) from None
        audit.record(conn, user, "config.delivery_delete", project=audit.project_code(request, conn), target=("delivery", str(delivery_id), code), request=request,
                     details={"entity": code, "resource": gone["resource_code"], "t": gone["ts"], "quantity": gone["quantity"], "unit_price": gone["unit_price"]})


def _delivery_of(conn, code: str, delivery_id: int) -> dict:
    row = conn.execute("SELECT entity_code FROM storage_delivery WHERE delivery_id = %s", (delivery_id,)).fetchone()
    if row is None or row["entity_code"] != code:
        raise ApiError(404, "unknown_delivery", f"Unknown delivery {delivery_id} for '{code}'")
    return row


# ============================================================================ relevés de jauge
def _gauge_row(r: dict, tz, names: Names, units: dict) -> dict:
    return {"id": r["gauge_id"], "entity": r["entity_code"], "entity_name": r["entity_name"], "entity_names": names.of("entity", r["entity_code"]),
            "resource": r["resource_code"], "unit": units.get(r["resource_code"]), "t": local_iso(r["ts"], tz), "level": r["level"],
            "simulated": r["origin"] == "simulated", "entered_by": r["created_by"]}


def _gauge_rows(conn, site, names, entity=None, limit=200, gauge_id=None) -> list[dict]:
    tz, units = ZoneInfo(site["timezone"]), _units(conn)
    return [_gauge_row(r, tz, names, units) for r in storage.list_gauges(conn, entity, limit, gauge_id)]


@router.get("/storage/{code}/gauges", dependencies=finance_read, summary="Relevés de jauge d'un stock sans capteur (le plus récent d'abord)")
def gauges(code: str, resource: str | None = Query(None), limit: int = Query(200, ge=1, le=1000),
           conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    _stock_resource(conn, code, resource)
    return {"meta": {"entity": code}, "rows": _gauge_rows(conn, site, names, code, limit)}


@router.post("/storage/{code}/gauges", status_code=201, summary="Saisir un relevé de jauge : il recale le niveau déduit d'un stock sans capteur")
def add_gauge(code: str, body: GaugeBody, request: Request, user=Depends(require_permission("finance.edit")),
              conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    resource = _stock_resource(conn, code, body.resource)
    ts = _instant(body.t, site)
    with conn.transaction():
        try:
            row = storage.add_gauge(conn, code, resource, ts, body.level, user["id"] if user else None)
        except storage.StorageError as exc:
            raise _storage_error(exc) from None
        audit.record(conn, user, "config.gauge_add", project=audit.project_code(request, conn), target=("gauge", str(row["gauge_id"]), code), request=request,
                     details={"entity": code, "resource": resource, "t": row["ts"], "level": row["level"]})
    return _gauge_rows(conn, site, names, gauge_id=row["gauge_id"])[0]


@router.delete("/storage/{code}/gauges/{gauge_id}", status_code=204, dependencies=[Depends(require_permission("finance.edit"))],
               summary="Supprimer un relevé de jauge saisi par erreur")
def delete_gauge(code: str, gauge_id: int, request: Request, conn=Depends(get_conn), user=Depends(require_permission("finance.edit"))):
    row = conn.execute("SELECT entity_code FROM storage_gauge WHERE gauge_id = %s", (gauge_id,)).fetchone()
    if row is None or row["entity_code"] != code:
        raise ApiError(404, "unknown_gauge", f"Unknown gauge reading {gauge_id} for '{code}'")
    with conn.transaction():
        gone = storage.delete_gauge(conn, gauge_id)
        audit.record(conn, user, "config.gauge_delete", project=audit.project_code(request, conn), target=("gauge", str(gauge_id), code), request=request,
                     details={"entity": code, "resource": gone["resource_code"], "t": gone["ts"], "level": gone["level"]})


# ============================================================================ liste des stocks
@router.get("/storage/stocks", summary="Les stocks de l'usine et la façon dont leur niveau est connu (liste des formulaires de saisie)")
def stocks(conn=Depends(get_conn), names: Names = Depends(get_names)):
    """Un stock = un équipement qui a une entrée d'usage « stockage », par ressource stockée. `mode` : sensor (capteur de niveau),
    deduced (livré sans capteur : niveau déduit, ≈), null (rempli par un équipement) ; `delivered` : une livraison peut y être saisie."""
    units = _units(conn)
    rows = conn.execute("""SELECT DISTINCT f.to_entity AS entity, e.name AS entity_name, f.resource_code AS resource
                           FROM flow f JOIN entity e ON e.code = f.to_entity WHERE f.usage = 'storage' AND f.active AND e.active
                           ORDER BY e.name, f.resource_code""").fetchall()
    out = []
    for r in rows:
        info = storage.stock_state(conn, r["entity"], r["resource"])
        sensor = info["sensor"]
        out.append({"entity": r["entity"], "entity_name": r["entity_name"], "entity_names": names.of("entity", r["entity"]),
                    "resource": r["resource"], "unit": units.get(r["resource"]), "capacity": info["capacity"], "mode": info["mode"],
                    "delivered": info["delivered"], "sensor_state": info["sensor_state"],
                    "sensor": None if sensor is None else {"code": sensor["code"], "model": sensor["model"]}})
    return {"rows": out}


# ============================================================================ état et cohérence
@router.get("/storage/{code}/state", summary="Comment le niveau d'un stock est connu : capteur, déduit, dernier relevé de jauge, dernière livraison")
def state(code: str, resource: str | None = Query(None, description="ressource du stock (vide = l'unique ressource stockée)"),
          conn=Depends(get_conn), site=Depends(get_site)):
    resource = _stock_resource(conn, code, resource)
    tz = ZoneInfo(site["timezone"])
    info = storage.stock_state(conn, code, resource)
    sensor, gauge, delivery = info["sensor"], info["last_gauge"], info["last_delivery"]
    return {"entity": code, "resource": resource, "unit": _units(conn).get(resource), "capacity": info["capacity"],
            "mode": info["mode"], "delivered": info["delivered"], "sensor_state": info["sensor_state"],
            "sensor": None if sensor is None else {"code": sensor["code"], "model": sensor["model"], "protocol": sensor["protocol"], "status": sensor["status"]},
            "last_gauge": None if gauge is None else {"t": local_iso(gauge["ts"], tz), "level": gauge["level"]},
            "last_delivery": None if delivery is None else {"t": local_iso(delivery["ts"], tz), "quantity": round(delivery["quantity"], 1), "kind": delivery["kind"]}}


@router.get("/storage/{code}/consistency", summary="Recoupement du niveau et de la sortie mesurée (capteur de niveau) ou du niveau déduit et de la jauge (sans capteur)")
def consistency(code: str, period: Period = Depends(period_params), resource: str | None = Query(None, description="ressource du stock (vide = la première relevée)"),
                conn=Depends(get_conn)):
    if conn.execute("SELECT 1 FROM entity WHERE code = %s", (code,)).fetchone() is None:
        raise HTTPException(404, f"entité inconnue : {code}")
    if not conn.execute("SELECT 1 FROM flow WHERE to_entity = %s AND usage = 'storage' AND active", (code,)).fetchone():
        raise HTTPException(422, f"'{code}' n'est pas un stock (aucune entrée d'usage « stockage »)")
    stored = storage.stock_resources(conn, code)
    read = [r["resource_code"] for r in conn.execute("SELECT DISTINCT resource_code FROM storage_reading WHERE entity_code = %s", (code,)).fetchall()]
    if resource is not None and resource not in stored and resource not in read:
        raise HTTPException(422, f"'{code}' n'a pas de niveau relevé pour la ressource '{resource}'")
    chosen = resource or sorted(read or stored)[0]
    unit = conn.execute("SELECT unit FROM resource WHERE code = %s", (chosen,)).fetchone()["unit"]
    mode = storage.level_mode(conn, code, chosen)
    meta = {**period.meta(), "entity": code, "resource": chosen, "unit": unit, "mode": mode}
    if mode == "sensor":
        if chosen not in read:
            return {"meta": {**period.meta(), "entity": code}, "available": False, "mode": mode}
        result = storage.consistency(conn, code, chosen, floor_hour(period.start), period.end, period.tz)
        return {"meta": meta, "available": True, **result}
    if mode == "deduced":
        has_gauge = conn.execute("SELECT 1 FROM storage_gauge WHERE entity_code = %s AND resource_code = %s", (code, chosen)).fetchone() is not None
        if not has_gauge:
            return {"meta": meta, "available": False, "mode": mode}
        result = storage.gauge_consistency(conn, code, chosen, floor_hour(period.start), period.end)
        for g in result["gauges"]:
            g["t"] = local_iso(g.pop("ts"), period.tz)
        return {"meta": meta, "available": True, **result}
    return {"meta": {**period.meta(), "entity": code}, "available": False, "mode": mode}
