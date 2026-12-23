"""Courbes des flux sur une période."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from .auth_deps import costs_visible, error
from .queries import SERIES_COLUMNS, check_value, compute_series, series_rows
from .util import Period, format_param, get_conn, get_site, granularity_param, period_params, select_flows, table_response

router = APIRouter(tags=["Analyses"])


def flow_selector(flows: str | None = Query(None, description="codes de flux séparés par des virgules"),
                  entity: str | None = Query(None, description="flux entrant dans et/ou sortant de cette entité"),
                  zone: str | None = Query(None, description="flux touchant cette zone (et ses sous-zones)"),
                  direction: str = Query("both", description="in | out | both (pour entity et zone)"),
                  resource: str | None = Query(None, description="ressources séparées par des virgules"),
                  include_losses: bool = Query(True), conn=Depends(get_conn)) -> list[dict]:
    return select_flows(conn, flows, entity, zone, direction, resource, include_losses)


@router.get("/series", summary="Courbes de plusieurs flux (sélection par flux, entité ou zone)")
def series(selected: list[dict] = Depends(flow_selector), period: Period = Depends(period_params),
           granularity: str = Depends(granularity_param), agg: str = Query("sum", description="sum | avg (moyenne par heure)"),
           value: str = Query("quantity", description="quantity = quantités ; cost = valeur en euros au tarif (flux de ressources valorisées, rôles `finance.read`)"),
           fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site), costs: bool = Depends(costs_visible)):
    if check_value(value) == "cost" and not costs:
        raise error("forbidden")
    result = compute_series(conn, selected, period, granularity, agg, value)
    meta = {**period.meta(), "granularity": granularity, "agg": agg, "value": value}
    if value == "cost":
        meta["currency"] = site["currency"]
    if fmt == "csv":
        return table_response(series_rows(result, site["currency"] if value == "cost" else None), SERIES_COLUMNS, fmt, filename="series")
    return {"meta": meta, "series": result}
