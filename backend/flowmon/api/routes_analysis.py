"""Écran 3 : analyses sur une période (courbes, totaux, moyennes, comparaisons, pertes, rendements)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .auth_deps import COST_KEYS, costs_visible, error, hide_costs
from .i18n import Names, get_names
from .queries import SERIES_COLUMNS, check_value, compute_series, series_rows
from .util import (Period, floor_hour, format_param, get_conn, get_site, granularity_param, local_iso, parse_time,
                   period_params, select_flows, table_response)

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


def _totals(conn, ids, start, end) -> dict[int, dict]:
    rows = conn.execute(
        """SELECT flow_id, sum(quantity) AS total, avg(quantity) AS avg_hourly, count(*) AS hours
           FROM measurement WHERE flow_id = ANY(%s) AND ts >= %s AND ts < %s GROUP BY 1""", (ids, start, end)).fetchall()
    return {r["flow_id"]: r for r in rows}


@router.get("/totals", summary="Totaux et moyennes sur la période, par flux ou par entité")
def totals(group_by: str = Query("flow", description="flow | entity"), selected: list[dict] = Depends(flow_selector),
           period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn)):
    if group_by not in ("flow", "entity"):
        raise HTTPException(422, "`group_by` doit être flow ou entity")
    t = _totals(conn, [f["flow_id"] for f in selected], period.start, period.end)
    flows = [(f, t.get(f["flow_id"])) for f in selected]
    if group_by == "flow":
        rows = [{"flow_code": f["code"], "from_entity": f["from_entity"], "to_entity": f["to_entity"], "resource": f["resource_code"],
                 "unit": f["unit"], "is_loss": f["is_loss"], "total": x and x["total"], "avg_hourly": x and x["avg_hourly"],
                 "hours": x["hours"] if x else 0} for f, x in flows]
        cols = ["flow_code", "from_entity", "to_entity", "resource", "unit", "is_loss", "total", "avg_hourly", "hours"]
    else:
        acc: dict[tuple, dict] = {}
        for f, x in flows:
            if x is None:
                continue
            for entity, direction in ((f["from_entity"], "out"), (f["to_entity"], "in")):
                key = (entity, f["resource_code"], direction, f["is_loss"] if direction == "out" else False)
                a = acc.setdefault(key, {"entity": entity, "resource": f["resource_code"], "unit": f["unit"], "direction": direction,
                                         "is_loss": key[3], "total": 0.0})
                a["total"] += x["total"]
        rows = sorted(acc.values(), key=lambda r: (r["entity"], r["direction"], r["resource"]))
        cols = ["entity", "direction", "resource", "unit", "is_loss", "total"]
    return table_response(rows, cols, fmt, {**period.meta(), "group_by": group_by,
                                            "note": "les flux d'une même ressource peuvent se répéter d'une entité à l'autre : ne pas additionner entités différentes"},
                          "totaux")


@router.get("/stats/periods", summary="Moyennes par semaine, mois ou année (agrégat journalier)")
def stats_periods(period_kind: str = Query("month", alias="period", description="week | month | year"),
                  selected: list[dict] = Depends(flow_selector), period: Period = Depends(period_params),
                  fmt: str = Depends(format_param), conn=Depends(get_conn)):
    if period_kind not in ("week", "month", "year"):
        raise HTTPException(422, "`period` doit être week, month ou year")
    ids = [f["flow_id"] for f in selected]
    codes = {f["flow_id"]: f for f in selected}
    start_d, end_d = period.start.astimezone(period.tz).date(), period.end.astimezone(period.tz).date()
    rows = conn.execute(
        """SELECT period_start, flow_id, total_quantity, avg_daily_quantity, avg_hourly_quantity
           FROM v_flow_period_stats WHERE period = %s AND flow_id = ANY(%s) AND period_start >= date_trunc(%s, %s::timestamp)::date
             AND period_start < %s ORDER BY period_start, flow_id""", (period_kind, ids, period_kind, start_d, end_d)).fetchall()
    out = [{"period_start": r["period_start"].isoformat(), "flow_code": codes[r["flow_id"]]["code"], "resource": codes[r["flow_id"]]["resource_code"],
            "unit": codes[r["flow_id"]]["unit"], "total": r["total_quantity"], "avg_daily": r["avg_daily_quantity"],
            "avg_hourly": r["avg_hourly_quantity"]} for r in rows]
    return table_response(out, ["period_start", "flow_code", "resource", "unit", "total", "avg_daily", "avg_hourly"], fmt,
                          {**period.meta(), "period": period_kind, "note": "la première et la dernière période peuvent être partielles"}, "moyennes")


@router.get("/compare", summary="Comparaison de deux périodes, flux par flux")
def compare(a_from: str, a_to: str, b_from: str, b_to: str, selected: list[dict] = Depends(flow_selector),
            fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    pa = (parse_time(a_from, tz, "a_from"), parse_time(a_to, tz, "a_to"))
    pb = (parse_time(b_from, tz, "b_from"), parse_time(b_to, tz, "b_to"))
    if pa[0] >= pa[1] or pb[0] >= pb[1]:
        raise HTTPException(422, "chaque période doit avoir un début avant sa fin (fin exclue)")
    ids = [f["flow_id"] for f in selected]
    ta, tb = _totals(conn, ids, *pa), _totals(conn, ids, *pb)
    rows = []
    for f in selected:
        a, b = ta.get(f["flow_id"]), tb.get(f["flow_id"])
        avg_a, avg_b = a and a["avg_hourly"], b and b["avg_hourly"]
        rows.append({"flow_code": f["code"], "resource": f["resource_code"], "unit": f["unit"], "total_a": a and a["total"], "total_b": b and b["total"],
                     "avg_hourly_a": avg_a, "avg_hourly_b": avg_b, "hours_a": a["hours"] if a else 0, "hours_b": b["hours"] if b else 0,
                     "delta_avg_hourly": None if avg_a is None or avg_b is None else avg_b - avg_a,
                     "delta_pct": None if not avg_a or avg_b is None else (avg_b - avg_a) / avg_a * 100})
    cols = ["flow_code", "resource", "unit", "total_a", "total_b", "avg_hourly_a", "avg_hourly_b", "hours_a", "hours_b", "delta_avg_hourly", "delta_pct"]
    meta = {"a": {"from": local_iso(pa[0], tz), "to": local_iso(pa[1], tz)}, "b": {"from": local_iso(pb[0], tz), "to": local_iso(pb[1], tz)},
            "note": "comparer les moyennes par heure : les deux périodes peuvent avoir des durées différentes ; delta = B - A"}
    return table_response(rows, cols, fmt, meta, "comparaison")


@router.get("/sankey", summary="Flux agrégés d'une ressource sur la période (diagramme de Sankey)")
def sankey(resource: str = Query(..., description="une ressource (les unités ne se mélangent pas)"), include_losses: bool = True,
           period: Period = Depends(period_params), conn=Depends(get_conn), names_: Names = Depends(get_names)):
    res = conn.execute("SELECT code, name, unit, color FROM resource WHERE code = %s", (resource,)).fetchone()
    if res is None:
        raise HTTPException(404, f"ressource inconnue : '{resource}'")
    links = conn.execute(
        f"""SELECT f.code, f.from_entity AS source, f.to_entity AS target, f.is_loss, sum(m.quantity) AS value
            FROM flow f JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %s AND m.ts < %s
            WHERE f.active AND f.resource_code = %s {'' if include_losses else 'AND NOT f.is_loss'}
            GROUP BY 1, 2, 3, 4 HAVING sum(m.quantity) > 0 ORDER BY 1""", (period.start, period.end, resource)).fetchall()
    names = {r["code"]: r for r in conn.execute("SELECT code, name, zone_code FROM entity").fetchall()}
    used = sorted({l["source"] for l in links} | {l["target"] for l in links})
    return {"meta": {**period.meta(), "resource": {**res, "names": names_.of("resource", res["code"])}},
            "nodes": [{"code": c, "name": names[c]["name"], "names": names_.of("entity", c), "zone": names[c]["zone_code"]} for c in used],
            "links": links}


@router.get("/losses", summary="Pertes sur la période, par flux, avec leur part des entrées de l'équipement")
def losses(period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn),
           names: Names = Depends(get_names), show_costs: bool = Depends(costs_visible)):
    rows = conn.execute(
        """SELECT f.code AS flow_code, f.from_entity, fe.name AS from_name, f.to_entity, f.resource_code AS resource, r.unit,
                  sum(m.quantity) AS total
           FROM flow f JOIN entity fe ON fe.code = f.from_entity JOIN resource r ON r.code = f.resource_code
           JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %s AND m.ts < %s
           WHERE f.active AND f.is_loss GROUP BY 1, 2, 3, 4, 5, 6 ORDER BY 7 DESC""", (period.start, period.end)).fetchall()
    inputs = {(r["entity"], r["resource"]): r["q"] for r in conn.execute(
        """SELECT f.to_entity AS entity, f.resource_code AS resource, sum(m.quantity) AS q FROM flow f
           JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %s AND m.ts < %s WHERE f.active GROUP BY 1, 2""",
        (period.start, period.end)).fetchall()}
    costs = {r["flow_code"]: r["cost"] for r in conn.execute(
        """SELECT flow_code, sum(cost) AS cost FROM v_flow_cost WHERE is_loss AND ts >= %s AND ts < %s GROUP BY 1""",
        (period.start, period.end)).fetchall()}
    for r in rows:
        i = inputs.get((r["from_entity"], r["resource"]))
        r["share_of_entity_input"] = r["total"] / i if i else None
        r["cost"] = costs.get(r["flow_code"])
    names.add(rows, "entity", "from_entity", "from_names")
    cols = ["flow_code", "from_entity", "from_name", "to_entity", "resource", "unit", "total", "share_of_entity_input", "cost"]
    if not show_costs:
        cols = [c for c in cols if c not in COST_KEYS]
        rows = hide_costs(False, rows)
    return table_response(rows, cols, fmt, {**period.meta(),
                                            "note": "share_of_entity_input vide quand l'équipement ne reçoit pas cette ressource ; cost vide sans tarif"}, "pertes")


@router.get("/efficiency", summary="Rendement réel contre nominal, par jour (dérive, fuites, encrassement)")
def efficiency(entity: str | None = None, period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn)):
    rows = conn.execute(
        """SELECT (day_start AT TIME ZONE %(tz)s)::date AS day, entity_code AS entity, input_resource, output_resource, nominal_ratio,
                  input_quantity, useful_output_quantity, actual_ratio, ratio_vs_nominal
           FROM v_conversion_efficiency_daily
           WHERE day_start >= %(s)s AND day_start < %(e)s AND (%(ent)s::text IS NULL OR entity_code = %(ent)s) AND input_quantity > 0
           ORDER BY 1, 2""", {"tz": period.tz.key, "s": period.start, "e": period.end, "ent": entity}).fetchall()
    for r in rows:
        r["day"] = r["day"].isoformat()
    cols = ["day", "entity", "input_resource", "output_resource", "nominal_ratio", "input_quantity", "useful_output_quantity", "actual_ratio", "ratio_vs_nominal"]
    return table_response(rows, cols, fmt, {**period.meta(), "note": "jours calendaires locaux"}, "rendements")
