"""Écran 1 (vue d'usine) et écran 2 (détail d'un équipement)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .auth_deps import COST_KEYS, costs_visible, hide_costs
from .i18n import NO_ZONE_NAME, NO_ZONE_NAMES, Names, get_names
from .queries import ENTITY_FLOWS_COLUMNS, SERIES_COLUMNS, compute_series, entity_flow_rows, series_rows
from .routes_core import latest_complete_hour
from .util import (HOUR, Period, bucket_label, bucket_sql, floor_hour, format_param, get_conn, get_site, granularity_param,
                   local_iso, parse_time, period_params, select_flows, table_response)

router = APIRouter(tags=["Diagramme et équipements"])


def _at(conn, site, at: str | None):
    if at:
        return floor_hour(parse_time(at if len(at) > 10 else at, site["tz"], "at"))
    return latest_complete_hour(conn)


def grid_prices(conn, site, ts) -> dict:
    """Prix « réseau » de chaque ressource à l'heure `ts` : son tarif par défaut (sans entité ni flux) du scénario réel."""
    rows = conn.execute(
        """SELECT DISTINCT ON (t.resource_code) t.resource_code,
                  CASE WHEN t.series_code IS NOT NULL THEN ph.price * t.series_multiplier + t.series_adder ELSE tp.unit_price END::float8 AS price
           FROM tariff t CROSS JOIN LATERAL (SELECT %(ts)s::timestamptz AT TIME ZONE %(tz)s AS local_ts) lt
           LEFT JOIN tariff_period tp ON tp.tariff_id = t.tariff_id AND EXTRACT(ISODOW FROM lt.local_ts)::smallint = ANY (tp.days_of_week)
                AND EXTRACT(HOUR FROM lt.local_ts) >= tp.start_hour AND EXTRACT(HOUR FROM lt.local_ts) < tp.end_hour
           LEFT JOIN price_hourly ph ON ph.series_code = t.series_code AND ph.ts = %(ts)s
           WHERE t.entity_code IS NULL AND t.flow_id IS NULL AND NOT t.is_revenue
             AND %(ts)s >= t.valid_from AND (t.valid_to IS NULL OR %(ts)s < t.valid_to)
             AND (t.series_code IS NOT NULL OR tp.period_id IS NOT NULL)
           ORDER BY t.resource_code, t.valid_from DESC""", {"ts": ts, "tz": site["timezone"]}).fetchall()
    return {r["resource_code"]: r["price"] for r in rows if r["price"] is not None}


def _add_gains(conn, site, ts, edges, valued):
    """`gain` de chaque flux qui sort d'une origine, pour les ressources valorisées : ce qu'il rapporte par rapport à un
    achat au réseau. Une origine = un équipement de la zone frontière « in » ou qui ne reçoit rien (panneaux solaires, fournisseur).
    Vers la frontière « in » (injection du surplus solaire) = le revenu ; vers l'usine = l'achat évité
    (quantité x prix réseau) moins son propre coût. Le réseau lui-même rapporte 0. None ailleurs ou sans prix."""
    for e in edges:
        e["gain"] = None
    if not valued or ts is None:
        return
    rows = conn.execute("""SELECT e.code, z.boundary, EXISTS (SELECT 1 FROM flow f WHERE f.active AND f.to_entity = e.code) AS has_input
                           FROM entity e LEFT JOIN zone z ON z.code = e.zone_code""").fetchall()
    origin = {r["code"]: r["boundary"] == "in" or not r["has_input"] for r in rows}
    trade = {r["code"] for r in rows if r["boundary"] == "in"}
    grid = grid_prices(conn, site, ts)
    for e in edges:
        if e["resource"] not in valued or not origin.get(e["from_entity"]) or e["quantity"] is None or e["cost"] is None:
            continue
        if e["to_entity"] in trade:
            e["gain"] = -e["cost"]
        elif e["resource"] in grid:
            e["gain"] = e["quantity"] * grid[e["resource"]] - e["cost"]


@router.get("/graph", summary="Graphe de l'usine et valeurs d'une heure (vue d'usine)")
def graph(at: str | None = Query(None, description="heure affichée (AAAA-MM-JJTHH:00, heure locale) ; défaut : dernière heure complète"),
          level: str = Query("flows", description="flows = entités et flèches ; zones = zones et flux entre zones"),
          conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names),
          costs: bool = Depends(costs_visible)):
    """Renvoie tout le graphe : le filtrage (ressources, zones, équipements, pertes) se fait côté navigateur."""
    if level not in ("flows", "zones"):
        raise HTTPException(422, "`level` doit être flows ou zones")
    tz = site["tz"]
    ts = _at(conn, site, at)
    resources = conn.execute("SELECT code, name, unit, category, color, icon, valuation FROM resource ORDER BY code").fetchall()
    zones = conn.execute("SELECT code, name, parent_code, boundary FROM zone ORDER BY code").fetchall()
    edges = conn.execute(
        """SELECT g.flow_code AS code, g.flow_name AS name, g.from_entity, g.to_entity, g.from_zone, g.to_zone, g.resource_code AS resource,
                  g.unit, g.color, g.is_loss, g.measurement_mode AS mode,
                  -- livraison déduite du niveau (mode computed) : si le niveau a été relevé cette heure-là et qu'aucun plein n'est
                  -- détecté, la livraison vaut 0 (et non « pas de donnée »)
                  COALESCE(m.quantity, CASE WHEN g.measurement_mode = 'computed' AND EXISTS (
                      SELECT 1 FROM storage_reading r WHERE r.entity_code = g.to_entity AND r.resource_code = g.resource_code
                      AND r.ts = %(ts)s) THEN 0.0 END) AS quantity, m.quality
           FROM v_flow_graph g LEFT JOIN measurement m ON m.flow_id = g.flow_id AND m.ts = %(ts)s ORDER BY g.flow_code""", {"ts": ts}).fetchall()
    # Valeur en euros (tarif réel de l'heure) des seules ressources valorisées par tarif ; NULL = pas de tarif ce jour-là.
    valued = {r["code"] for r in resources if r["valuation"] == "tariff"}
    prices = {r["flow_code"]: r for r in conn.execute(
        "SELECT flow_code, unit_price, period_name, cost FROM v_flow_cost WHERE ts = %s", (ts,)).fetchall()} if valued else {}
    for e in edges:
        p = prices.get(e["code"]) if e["resource"] in valued else None
        e["unit_price"], e["price_period"], e["cost"] = (p["unit_price"], p["period_name"], p["cost"]) if p else (None, None, None)
    _add_gains(conn, site, ts, edges, valued)
    names.add(resources, "resource")
    names.add(zones, "zone")
    base = {"at": local_iso(ts, tz), "timezone": site["timezone"], "currency": site["currency"], "level": level,
            "resources": resources, "zones": zones}
    if level == "zones":
        agg: dict[tuple, dict] = {}
        for e in edges:
            fz, tz_ = e["from_zone"] or "_none", e["to_zone"] or "_none"
            if fz == tz_:
                continue
            key = (fz, tz_, e["resource"], e["is_loss"])
            a = agg.setdefault(key, {"from_zone": fz, "to_zone": tz_, "resource": e["resource"], "unit": e["unit"], "color": e["color"],
                                     "is_loss": e["is_loss"], "quantity": None, "cost": None, "flows": 0})
            a["flows"] += 1
            if e["quantity"] is not None:
                a["quantity"] = (a["quantity"] or 0) + e["quantity"]
            if e["cost"] is not None:
                a["cost"] = (a["cost"] or 0) + e["cost"]
        nodes = [{"code": z["code"], "name": z["name"], "names": z["names"], "parent_code": z["parent_code"]} for z in zones]
        if any(k[0] == "_none" or k[1] == "_none" for k in agg):
            nodes.append({"code": "_none", "name": NO_ZONE_NAME, "names": NO_ZONE_NAMES, "parent_code": None})
        return hide_costs(costs, {**base, "nodes": nodes, "edges": list(agg.values())})
    nodes = conn.execute(
        """SELECT e.code, e.name, e.zone_code AS zone, e.display, e.description
           FROM entity e WHERE e.active ORDER BY e.code""").fetchall()
    levels = {(r["entity_code"], r["resource_code"]): r for r in conn.execute(
        "SELECT entity_code, resource_code, level, capacity FROM v_storage_level WHERE ts = %s", (ts,)).fetchall()}
    # Niveau RELEVÉ par un capteur (citerne) : il remplace le niveau calculé (entrées - sorties) qui dérive avec le temps.
    readings = {(r["entity_code"], r["resource_code"]): r["level"] for r in conn.execute(
        "SELECT entity_code, resource_code, level FROM storage_reading WHERE ts = %s", (ts,)).fetchall()}
    for n in nodes:
        # Un stock = un équipement qui a une entrée d'usage « stockage » (donc des niveaux calculés) ou des relevés de niveau.
        n["storage"] = [{"resource": res,
                         "level": readings[(ent, res)] if (ent, res) in readings else levels[(ent, res)]["level"],
                         "capacity": levels[(ent, res)]["capacity"] if (ent, res) in levels else None,
                         "measured": (ent, res) in readings}
                        for (ent, res) in sorted(set(levels) | set(readings)) if ent == n["code"]] or None
    names.add(nodes, "entity")
    for e in edges:
        e.pop("from_zone"), e.pop("to_zone")
        e["names"] = names.of("flow", e["code"])
        e["description"], e["descriptions"] = names.flow_description(e["code"])
    return hide_costs(costs, {**base, "nodes": nodes, "edges": edges})


@router.get("/graph/hours", summary="Heures disponibles (curseur de temps de la vue d'usine)")
def graph_hours(period: Period = Depends(period_params), conn=Depends(get_conn)):
    rows = conn.execute(
        "SELECT ts, count(*) AS flows FROM measurement WHERE ts >= %s AND ts < %s GROUP BY ts ORDER BY ts LIMIT 5000",
        (period.start, period.end)).fetchall()
    return {"meta": period.meta(), "rows": [{"t": local_iso(r["ts"], period.tz), "flows": r["flows"]} for r in rows]}


def _entity_or_404(conn, code):
    e = conn.execute("SELECT code, name FROM entity WHERE code = %s", (code,)).fetchone()
    if e is None:
        raise HTTPException(404, f"entité inconnue : '{code}'")
    return e


@router.get("/entities/{code}/balance", summary="Bilan d'un équipement sur une période : entrées, sorties, pertes, rendement, coût")
def entity_balance(code: str, period: Period = Depends(period_params), conn=Depends(get_conn),
                   names: Names = Depends(get_names), show_costs: bool = Depends(costs_visible)):
    e = _entity_or_404(conn, code)
    e["names"] = names.of("entity", code)
    rows = conn.execute(
        """SELECT f.resource_code AS resource, r.unit, r.color, (f.to_entity = %(c)s) AS is_input, f.is_loss,
                  sum(m.quantity) AS total, count(DISTINCT m.ts) AS hours
           FROM flow f JOIN resource r ON r.code = f.resource_code
           JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %(s)s AND m.ts < %(e)s
           WHERE f.active AND (f.to_entity = %(c)s OR f.from_entity = %(c)s)
           GROUP BY 1, 2, 3, 4, 5 ORDER BY 1""", {"c": code, "s": period.start, "e": period.end}).fetchall()
    inputs = [r for r in rows if r["is_input"]]
    outputs = [r for r in rows if not r["is_input"] and not r["is_loss"]]
    losses = [r for r in rows if not r["is_input"] and r["is_loss"]]
    tot = lambda lst, res: sum(r["total"] for r in lst if r["resource"] == res)
    per_resource = []
    for res in sorted({r["resource"] for r in rows}):
        i, o, l = tot(inputs, res), tot(outputs, res), tot(losses, res)
        unit = next(r["unit"] for r in rows if r["resource"] == res)
        # absorbé = entrées - sorties utiles - pertes : ce que l'équipement transforme ou stocke (proche de 0 pour un simple répartiteur)
        per_resource.append({"resource": res, "unit": unit, "in": i, "out_useful": o, "loss": l,
                             "absorbed": (i - o - l) if i > 0 else None})
    efficiency = []
    for c in conn.execute("SELECT input_resource, output_resource, nominal_ratio FROM conversion WHERE entity_code = %s", (code,)).fetchall():
        i, o = tot(inputs, c["input_resource"]), tot(outputs, c["output_resource"])
        actual = o / i if i else None
        efficiency.append({"input_resource": c["input_resource"], "output_resource": c["output_resource"], "nominal_ratio": c["nominal_ratio"],
                           "input": i, "useful_output": o, "actual_ratio": actual,
                           "ratio_vs_nominal": actual / c["nominal_ratio"] if actual is not None else None})
    costs = conn.execute(
        """SELECT resource_code AS resource, sum(quantity) AS quantity, sum(cost) AS cost, count(*) FILTER (WHERE cost IS NULL) AS uncosted
           FROM v_flow_cost WHERE to_entity = %(c)s AND ts >= %(s)s AND ts < %(e)s
           GROUP BY 1 ORDER BY 1""", {"c": code, "s": period.start, "e": period.end}).fetchall()
    strip = lambda lst: [{k: v for k, v in r.items() if k not in ("is_input", "is_loss")} for r in lst]
    return hide_costs(show_costs, {"entity": e, "period": period.meta(), "hours": period.hours,
            "inputs": strip(inputs), "outputs": strip(outputs), "losses": strip(losses),
            "by_resource": per_resource, "efficiency": efficiency,
            "input_costs": costs, "input_cost_total": sum(c["cost"] for c in costs if c["cost"] is not None) if costs else None})


@router.get("/entities/{code}/flows", summary="Flux entrants et sortants d'un équipement sur la période, avec valeur en euros (vue Sankey)")
def entity_flows(code: str, period: Period = Depends(period_params),
                 fmt: str = Depends(format_param), conn=Depends(get_conn), names: Names = Depends(get_names),
                 costs: bool = Depends(costs_visible)):
    """Une ligne par flux actif qui touche l'entité (`direction` in = arrive, out = sort, pertes comprises `is_loss`), avec la quantité
    totalisée sur la période et, pour les seules ressources valorisées par tarif (électricité), le coût au tarif en vigueur
    (négatif = revenu) et le prix moyen. Un flux sans aucune mesure sur la période est absent."""
    e = _entity_or_404(conn, code)
    e["names"] = names.of("entity", code)
    rows = hide_costs(costs, entity_flow_rows(conn, code, period, names))
    if fmt == "csv":
        columns = ENTITY_FLOWS_COLUMNS if costs else [c for c in ENTITY_FLOWS_COLUMNS if c not in COST_KEYS]
        return table_response(rows, columns, fmt, filename=f"{code}_flux")
    if fmt != "json":
        raise HTTPException(422, "`format` doit être json ou csv")
    return {"entity": e, "period": period.meta(), "hours": period.hours, "rows": rows}


@router.get("/entities/{code}/series", summary="Courbes des flux entrants et sortants d'un équipement")
def entity_series(code: str, direction: str = "both", resource: str | None = None, include_losses: bool = True, agg: str = "sum",
                  period: Period = Depends(period_params), granularity: str = Depends(granularity_param),
                  fmt: str = Depends(format_param), conn=Depends(get_conn)):
    _entity_or_404(conn, code)
    flows = select_flows(conn, entity=code, direction=direction, resource=resource, include_losses=include_losses)
    series = compute_series(conn, flows, period, granularity, agg)
    if fmt == "csv":
        return table_response(series_rows(series), SERIES_COLUMNS, fmt, filename=f"{code}_series")
    return {"meta": {**period.meta(), "granularity": granularity, "agg": agg, "entity": code}, "series": series}


@router.get("/storage/{code}/level", summary="Niveau calculé d'un stock (silo) dans le temps")
def storage_level(code: str, period: Period = Depends(period_params), granularity: str = Depends(granularity_param),
                  fmt: str = Depends(format_param), conn=Depends(get_conn)):
    e = _entity_or_404(conn, code)
    if not conn.execute("SELECT 1 FROM flow WHERE to_entity = %s AND usage = 'storage' AND active", (code,)).fetchone():
        raise HTTPException(422, f"'{code}' n'est pas un stock (aucune entrée d'usage « stockage »)")
    bucket = bucket_sql(granularity, "ts")
    rows = conn.execute(
        f"""SELECT {bucket} AS b, resource_code AS resource, min(level) AS level_min, max(level) AS level_max,
                   (array_agg(level ORDER BY ts DESC))[1] AS level_end, sum(net_change) AS net_change, max(capacity) AS capacity
            FROM v_storage_level WHERE entity_code = %(c)s AND ts >= %(s)s AND ts < %(e)s GROUP BY 1, 2 ORDER BY 1""",
        {"c": code, "s": period.start, "e": period.end, "tz": period.tz.key}).fetchall()
    out = [{"t": bucket_label(r["b"], granularity, period.tz), "resource": r["resource"], "level": r["level_end"],
            "level_min": r["level_min"], "level_max": r["level_max"], "net_change": r["net_change"], "capacity": r["capacity"]} for r in rows]
    cols = ["t", "resource", "level", "level_min", "level_max", "net_change", "capacity"]
    return table_response(out, cols, fmt, {**period.meta(), "granularity": granularity, "entity": code,
                                           "note": "niveau calculé (entrées - sorties), non mesuré"}, f"{code}_niveau")
