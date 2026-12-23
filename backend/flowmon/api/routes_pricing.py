"""Gestion des prix : où chaque prix est défini, sa valeur, son historique ; ajout de versions datées ; séries de prix.

Lecture : `finance.read` (tous les rôles sauf ouvrier). Écriture : `finance.edit` (administrateur, responsable).
La logique est dans flowmon/pricing.py ; ici seulement l'accès, la validation et la forme des réponses.

* GET    /pricing/overview                 chaque ressource : valorisée ou non, prix actuel de chaque ligne de prix, prochain changement
* GET    /pricing/resources/{code}         détail d'une ressource : lignes de prix avec toutes leurs versions, portées possibles, séries
* GET    /pricing/curve                    prix effectif d'une ligne de prix, jour par jour
* POST   /pricing/versions                 ajouter une version (fixed, schedule, market, period)
* PUT    /pricing/versions/{id}            corriger une version saisie dans l'application
* DELETE /pricing/versions/{id}            la supprimer
* GET    /pricing/series                   séries de prix
* POST   /pricing/series                   créer une série ; PUT / DELETE /pricing/series/{code}
* GET    /pricing/series/{code}/values     valeurs jour par jour ; PUT : saisir des valeurs à la main
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import audit, pricing
from .auth_deps import ApiError, require_permission
from .i18n import Names, get_names
from .util import get_conn, get_site, local_iso

router = APIRouter(tags=["Prix"])
edit = Depends(require_permission("finance.edit"))


def _run(conn, action):
    """Exécute l'écriture dans une transaction ; une erreur métier devient une erreur d'API au format du contrat."""
    try:
        with conn.transaction():
            return action()
    except pricing.PricingError as exc:
        raise ApiError(exc.status, exc.code, exc.detail) from None


class PeriodIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=40)
    days: list[int] = Field(default_factory=lambda: list(pricing.ALL_DAYS))
    hours: list[int] = Field(min_length=2, max_length=2)
    unit_price: float


class VersionContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rhythm: str
    valid_from: str
    valid_to: str | None = None
    status: str = "confirmed"
    label: str | None = Field(None, max_length=120)
    description: str | None = Field(None, max_length=500)
    unit_price: float | None = None                    # fixed, period
    periods: list[PeriodIn] | None = None              # schedule
    series: str | None = None                          # market
    multiplier: float | None = None
    adder: float | None = None

    def content(self) -> dict:
        return {**self.model_dump(exclude={"periods"}), "periods": [p.model_dump() for p in self.periods] if self.periods is not None else None}


class VersionIn(VersionContent):
    resource: str
    entity: str | None = None
    flow: str | None = None
    is_revenue: bool = False


# Journal d'audit (NOTES_N.md §7.2) : champs d'une version de prix et d'une série qui entrent dans `details.changes`.
VERSION_FIELDS = ("rhythm", "status", "label", "description", "valid_from", "valid_to", "series_code", "series_multiplier", "series_adder", "periods")
SERIES_FIELDS = ("name", "description")
MAX_VALUES_SHOWN = 50


def _snapshot(conn, tz, version_id: int) -> dict | None:
    found = pricing._versions(conn, tz, tariff_id=version_id)
    return found[0] if found else None


def _version_details(snap: dict | None, changes: dict) -> dict:
    scope = snap or {}
    return {"resource": scope.get("resource"), "entity": scope.get("entity"), "flow": scope.get("flow"), "is_revenue": scope.get("is_revenue"),
            "changes": changes}


def _version_target(version_id: int, snap: dict | None) -> tuple:
    return ("price_version", str(version_id), (snap or {}).get("label") or (snap or {}).get("resource"))


def _site_now(site) -> dt.datetime:
    return dt.datetime.now(site["tz"]).replace(minute=0, second=0, microsecond=0)


@router.get("/pricing/overview", summary="Toutes les ressources : prix actuel de chaque ligne de prix et prochain changement")
def overview(conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    tz, now = site["tz"], _site_now(site)
    resources = conn.execute(
        """SELECT r.code, r.name, r.unit, r.category, r.color, r.icon, r.valuation FROM resource r
           LEFT JOIN resource_group g ON g.code = r.category WHERE r.active
           ORDER BY COALESCE(g.position, 99), r.category, r.position, r.code""").fetchall()
    by_resource: dict[str, list[dict]] = {}
    for ln in pricing.lines(conn, tz, now, limit=0):
        by_resource.setdefault(ln["resource"], []).append(ln)
    stocks = pricing.deliverable(conn)
    for r in resources:
        r["names"] = names.of("resource", r["code"])
        r["lines"] = by_resource.get(r["code"], [])
        for ln in r["lines"]:
            ln["entity_names"] = names.of("entity", ln["entity"]) if ln["entity"] else None
            ln["flow_names"] = names.of("flow", ln["flow"]) if ln["flow"] else None
        r["priced"] = bool(r["lines"])
        r["deliverable"] = stocks.get(r["code"], [])
    return {"meta": {"currency": site["currency"], "now": local_iso(now, tz)}, "resources": resources}


@router.get("/pricing/resources/{code}", summary="Détail d'une ressource : lignes de prix et versions, portées possibles, séries")
def resource_detail(code: str, conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    tz, now = site["tz"], _site_now(site)
    r = conn.execute("SELECT code, name, unit, category, color, icon, valuation FROM resource WHERE code = %s", (code,)).fetchone()
    if r is None:
        raise ApiError(404, "unknown_resource", f"Unknown resource '{code}'")
    r["names"] = names.of("resource", code)
    ls = pricing.lines(conn, tz, now, resource=code, limit=40)
    for ln in ls:
        ln["entity_names"] = names.of("entity", ln["entity"]) if ln["entity"] else None
        ln["flow_names"] = names.of("flow", ln["flow"]) if ln["flow"] else None
        ln["entity_name"] = conn.execute("SELECT name FROM entity WHERE code = %s", (ln["entity"],)).fetchone()["name"] if ln["entity"] else None
    options = pricing.scope_options(conn, code)
    for e in options["entities"]:
        e["names"] = names.of("entity", e["code"])
    for f in options["flows"]:
        f["from_names"], f["to_names"] = names.of("entity", f["from_entity"]), names.of("entity", f["to_entity"])
    series = [s for s in pricing.series_list(conn, tz, now) if s["resource"] == code]
    return {"meta": {"currency": site["currency"], "now": local_iso(now, tz)}, "resource": r, "lines": ls, "scope": options,
            "deliverable": pricing.deliverable(conn).get(code, []), "series": series}


@router.get("/pricing/curve", summary="Prix effectif d'une ligne de prix, jour par jour (moyenne, minimum, maximum)")
def curve(resource: str, entity: str | None = None, flow: str | None = None, is_revenue: bool = False,
          start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
          conn=Depends(get_conn), site=Depends(get_site)):
    tz, now = site["tz"], _site_now(site)
    e = pricing.parse_when(end, tz, "to") if end else now + dt.timedelta(days=1)
    s = pricing.parse_when(start, tz, "from") if start else e - dt.timedelta(days=60)
    try:
        rows = pricing.curve(conn, {"resource": resource, "entity": entity, "flow": flow, "is_revenue": is_revenue}, s, e, tz)
    except pricing.PricingError as exc:
        raise ApiError(exc.status, exc.code, exc.detail) from None
    return {"meta": {"from": local_iso(s, tz), "to": local_iso(e, tz), "currency": site["currency"]}, "rows": rows}


@router.post("/pricing/versions", status_code=201, summary="Ajouter une version de prix à partir d'une date")
def add_version(body: VersionIn, request: Request, user=edit, conn=Depends(get_conn), site=Depends(get_site)):
    data = {**body.content(), "resource": body.resource, "entity": body.entity, "flow": body.flow, "is_revenue": body.is_revenue}
    project = audit.project_code(request, conn)

    def action():
        version_id = pricing.create_version(conn, data, site["tz"], user["id"] if user else None)
        snap = _snapshot(conn, site["tz"], version_id)
        audit.record(conn, user, "config.price_version_add", project=project, target=_version_target(version_id, snap), request=request,
                     details=_version_details(snap, audit.added(snap, VERSION_FIELDS)))
        return version_id
    return {"id": _run(conn, action)}


@router.put("/pricing/versions/{version_id}", summary="Corriger une version saisie dans l'application")
def change_version(version_id: int, body: VersionContent, request: Request, user=edit, conn=Depends(get_conn), site=Depends(get_site)):
    project = audit.project_code(request, conn)

    def action():
        before = _snapshot(conn, site["tz"], version_id)
        pricing.update_version(conn, version_id, body.content(), site["tz"])
        after = _snapshot(conn, site["tz"], version_id)
        changes = audit.diff(before, after, VERSION_FIELDS)
        if changes:
            audit.record(conn, user, "config.price_version_edit", project=project, target=_version_target(version_id, after), request=request,
                         details=_version_details(after, changes))
    _run(conn, action)
    return {"id": version_id}


@router.delete("/pricing/versions/{version_id}", status_code=204, summary="Supprimer une version saisie dans l'application")
def remove_version(version_id: int, request: Request, user=edit, conn=Depends(get_conn), site=Depends(get_site)):
    project = audit.project_code(request, conn)

    def action():
        before = _snapshot(conn, site["tz"], version_id)
        pricing.delete_version(conn, version_id)
        audit.record(conn, user, "config.price_version_delete", project=project, target=_version_target(version_id, before), request=request,
                     details=_version_details(before, audit.diff(before, None, VERSION_FIELDS)))
    _run(conn, action)


# --------------------------------------------------------------------------- séries
class SeriesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=120)
    resource: str
    description: str | None = Field(None, max_length=300)


class SeriesChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, max_length=120)
    description: str | None = Field(None, max_length=300)


class ValueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: str
    price: float


class ValuesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    granularity: str = "day"
    values: list[ValueIn]


@router.get("/pricing/series", summary="Séries de prix (prix du marché, indices) et leurs dernières valeurs")
def series(conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    rows = pricing.series_list(conn, site["tz"], _site_now(site))
    return {"meta": {"currency": site["currency"]}, "rows": names.add(rows, "resource", "resource", "resource_names")}


@router.post("/pricing/series", status_code=201, summary="Créer une série de prix (les valeurs se saisissent ensuite, ou arrivent d'un connecteur)")
def add_series(body: SeriesIn, request: Request, user=edit, conn=Depends(get_conn)):
    project = audit.project_code(request, conn)

    def action():
        code = pricing.create_series(conn, body.name, body.resource, body.description)
        row = pricing._series(conn, code)
        audit.record(conn, user, "config.price_series_add", project=project, target=("price_series", code, row["name"]), request=request,
                     details={"resource": body.resource, "changes": audit.added(row, SERIES_FIELDS)})
        return code
    return {"code": _run(conn, action)}


@router.put("/pricing/series/{code}", summary="Renommer une série créée dans l'application")
def change_series(code: str, body: SeriesChange, request: Request, user=edit, conn=Depends(get_conn)):
    project = audit.project_code(request, conn)

    def action():
        before = pricing._series(conn, code)
        pricing.update_series(conn, code, body.name, body.description)
        after = pricing._series(conn, code)
        changes = audit.diff(before, after, SERIES_FIELDS)
        if changes:
            audit.record(conn, user, "config.price_series_edit", project=project, target=("price_series", code, after["name"]), request=request,
                         details={"resource": after["resource_code"], "changes": changes})
    _run(conn, action)
    return {"code": code}


@router.delete("/pricing/series/{code}", status_code=204, summary="Supprimer une série créée dans l'application (si aucun prix ne l'utilise)")
def remove_series(code: str, request: Request, user=edit, conn=Depends(get_conn)):
    project = audit.project_code(request, conn)

    def action():
        before = pricing._series(conn, code)
        pricing.delete_series(conn, code)
        audit.record(conn, user, "config.price_series_delete", project=project, target=("price_series", code, before["name"]), request=request,
                     details={"resource": before["resource_code"], "changes": audit.diff(before, None, SERIES_FIELDS)})
    _run(conn, action)


@router.get("/pricing/series/{code}/values", summary="Valeurs d'une série, jour par jour")
def values(code: str, start: str | None = Query(None, alias="from"), end: str | None = Query(None, alias="to"),
           conn=Depends(get_conn), site=Depends(get_site)):
    tz, now = site["tz"], _site_now(site)
    e = pricing.parse_when(end, tz, "to") if end else now + dt.timedelta(days=1)
    s = pricing.parse_when(start, tz, "from") if start else e - dt.timedelta(days=60)
    try:
        rows = pricing.series_values(conn, code, s, e, tz)
    except pricing.PricingError as exc:
        raise ApiError(exc.status, exc.code, exc.detail) from None
    return {"meta": {"from": local_iso(s, tz), "to": local_iso(e, tz), "currency": site["currency"]}, "rows": rows}


@router.put("/pricing/series/{code}/values", summary="Saisir des prix à la main (un prix par jour ou par heure)")
def put_values(code: str, body: ValuesIn, request: Request, user=edit, conn=Depends(get_conn), site=Depends(get_site)):
    project = audit.project_code(request, conn)

    def action():
        n = pricing.write_series_values(conn, code, body.granularity, [v.model_dump() for v in body.values], site["tz"])
        series = pricing._series(conn, code)
        audit.record(conn, user, "config.price_values_edit", project=project, target=("price_series", code, series["name"]), request=request,
                     details={"granularity": body.granularity, "count": len(body.values),
                              "values": [v.model_dump() for v in body.values[:MAX_VALUES_SHOWN]]})
        return n
    return {"written": _run(conn, action)}
