"""Écran 1 (vue d'usine) et écran 2 (détail d'un équipement)."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import storage
from .auth_deps import COST_KEYS, costs_visible, error, hide_costs
from .i18n import NO_ZONE_NAME, NO_ZONE_NAMES, Names, get_names
from .queries import (ENTITY_FLOWS_COLUMNS, SERIES_COLUMNS, check_value, compute_series, entity_flow_rows, flow_cost_totals, series_rows,
                      share_of)
from .routes_core import latest_complete_hour
from .util import (HOUR, UTC, Period, bucket_label, bucket_sql, floor_hour, format_param, get_conn, get_site, granularity_param,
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
    achat au réseau. Une origine = un équipement de l'usine qui ne reçoit rien et produit lui-même (panneaux solaires). Un fournisseur
    (zone frontière « in ») ACHÈTE : l'écart entre son prix réel et le tarif n'est pas une plus-value, il n'a donc pas de gain.
    Vers la frontière « in » (injection du surplus solaire) = le revenu ; vers l'usine = l'achat évité
    (quantité x prix réseau) moins son propre coût. None ailleurs ou sans prix."""
    for e in edges:
        e["gain"] = None
    if not valued or ts is None:
        return
    rows = conn.execute("""SELECT e.code, z.boundary, EXISTS (SELECT 1 FROM flow f WHERE f.active AND f.to_entity = e.code) AS has_input
                           FROM entity e LEFT JOIN zone z ON z.code = e.zone_code""").fetchall()
    origin = {r["code"]: r["boundary"] != "in" and not r["has_input"] for r in rows}
    trade = {r["code"] for r in rows if r["boundary"] == "in"}
    grid = grid_prices(conn, site, ts)
    for e in edges:
        if e["resource"] not in valued or not origin.get(e["from_entity"]) or e["quantity"] is None or e["cost"] is None:
            continue
        if e["to_entity"] in trade:
            e["gain"] = -e["cost"]
        elif e["resource"] in grid:
            e["gain"] = e["quantity"] * grid[e["resource"]] - e["cost"]


HOUR_EDGES_SQL = """SELECT g.flow_code AS code, g.flow_name AS name, g.from_entity, g.to_entity, g.from_zone, g.to_zone, g.resource_code AS resource,
                  g.unit, g.color, g.is_loss, g.measurement_mode AS mode,
                  -- livraison déduite du niveau (mode computed) : si le niveau a été relevé cette heure-là et qu'aucun plein n'est
                  -- détecté, la livraison vaut 0 (et non « pas de donnée ») ; de même pour un stock sans capteur dès son premier relevé de jauge
                  -- (les livraisons saisies sont alors complètes : aucune saisie = aucune livraison)
                  COALESCE(m.quantity, CASE WHEN g.measurement_mode = 'computed' AND (EXISTS (
                      SELECT 1 FROM storage_reading r WHERE r.entity_code = g.to_entity AND r.resource_code = g.resource_code
                      AND r.ts = %(ts)s) OR EXISTS (
                      SELECT 1 FROM storage_gauge sg WHERE sg.entity_code = g.to_entity AND sg.resource_code = g.resource_code
                      AND sg.ts < %(ts)s + interval '1 hour')) THEN 0.0 END) AS quantity, m.quality,
                  -- provenance : type de la source de référence de l'heure (NULL = mesure directe ou pas de valeur)
                  fs.kind AS source_kind, COALESCE(m.origin = 'simulated', FALSE) AS simulated   -- valeur générée par la simulation (démo)
           FROM v_flow_graph g LEFT JOIN measurement m ON m.flow_id = g.flow_id AND m.ts = %(ts)s
                LEFT JOIN flow_source fs ON fs.source_id = m.source_id ORDER BY g.flow_code"""


def provenance(e: dict) -> dict:
    """Ajoute `estimated_share` (0..1 : part de la quantité de qualité 1 = estimée) et `source_kind` (sensor | estimate | manual | mixed | null)
    à une ligne de flux du graphe, puis retire les colonnes de travail. Une heure : 0 ou 1. Une journée : par quantité (par heures si le total est nul).
    `source_kind` vaut null pour une mesure directe (sans source) ; une journée qui mêle mesure directe et source donne `mixed` si les types diffèrent."""
    if "n_hours" in e:                                                  # cumul d'une journée
        kinds = set(e.pop("kinds") or [])
        n_direct = e.pop("n_direct")
        if kinds and n_direct:
            kinds.add("sensor")                                         # une mesure directe est une mesure de capteur
        e["source_kind"] = None if not kinds else next(iter(kinds)) if len(kinds) == 1 else "mixed"
        e["estimated_share"] = share_of(e.pop("est_quantity"), e["quantity"], e.pop("est_hours"), e.pop("n_hours"))
    else:                                                               # une heure
        e["estimated_share"] = 1.0 if e.get("quality") == 1 and e.get("quantity") is not None else 0.0
    return e


def day_window(conn, site, ts) -> tuple[dt.datetime, dt.datetime]:
    """Journée locale (minuit à minuit) qui contient `ts`, UTC ; pour le jour en cours, arrêtée à la dernière heure complète :
    `[début, fin[` couvre les heures déjà mesurées."""
    tz = site["tz"]
    day = ts.astimezone(tz).date()
    start = dt.datetime.combine(day, dt.time(0), tzinfo=tz).astimezone(UTC)
    end = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=tz).astimezone(UTC)
    latest = latest_complete_hour(conn)
    return start, min(end, latest + HOUR) if latest is not None else end


def day_edges(conn, site, start, end, valued: set[str]) -> list[dict]:
    """Les flux sur la journée `[start, end[` : mêmes champs que pour une heure, mais en cumul. `quantity` = somme des heures mesurées
    (vide s'il n'y en a aucune), `quality` = la pire de la journée, `unit_price` = prix moyen pondéré par les quantités, `cost` = somme
    des heures tarifées (vide si aucune), `gain` = somme des gains horaires ; `price_period` est vide (la plage change dans la journée)."""
    edges = conn.execute(
        """SELECT g.flow_id, g.flow_code AS code, g.flow_name AS name, g.from_entity, g.to_entity, g.from_zone, g.to_zone, g.resource_code AS resource,
                  g.unit, g.color, g.is_loss, g.measurement_mode AS mode, sum(m.quantity) AS quantity, max(m.quality) AS quality,
                  -- provenance (voir `provenance`) : quantité et heures estimées (qualité 1), types des sources de référence
                  sum(m.quantity) FILTER (WHERE m.quality = 1) AS est_quantity, count(m.ts) AS n_hours,
                  count(m.ts) FILTER (WHERE m.quality = 1) AS est_hours, count(m.ts) FILTER (WHERE m.source_id IS NULL) AS n_direct,
                  array_agg(DISTINCT fs.kind) FILTER (WHERE fs.kind IS NOT NULL) AS kinds,
                  COALESCE(bool_or(m.origin = 'simulated'), FALSE) AS simulated          -- au moins une heure générée par la simulation (démo)
           FROM v_flow_graph g LEFT JOIN measurement m ON m.flow_id = g.flow_id AND m.ts >= %(s)s AND m.ts < %(e)s
                LEFT JOIN flow_source fs ON fs.source_id = m.source_id
           GROUP BY g.flow_id, g.flow_code, g.flow_name, g.from_entity, g.to_entity, g.from_zone, g.to_zone, g.resource_code, g.unit, g.color,
                    g.is_loss, g.measurement_mode
           ORDER BY g.flow_code""", {"s": start, "e": end}).fetchall()
    # Livraison déduite du niveau (mode computed) : un niveau relevé dans la journée sans plein détecté vaut 0 livraison, pas « pas de donnée ».
    read = {(r["entity_code"], r["resource_code"]) for r in conn.execute(
        "SELECT DISTINCT entity_code, resource_code FROM storage_reading WHERE ts >= %s AND ts < %s", (start, end)).fetchall()}
    read |= {(r["entity_code"], r["resource_code"]) for r in conn.execute(                    # stock sans capteur : dès le premier relevé de jauge
        "SELECT DISTINCT entity_code, resource_code FROM storage_gauge WHERE ts < %s", (end,)).fetchall()}
    for e in edges:
        if e["quantity"] is None and e["mode"] == "computed" and (e["to_entity"], e["resource"]) in read:
            e["quantity"] = 0.0
    ids = [e["flow_id"] for e in edges if e["resource"] in valued]
    totals = flow_cost_totals(conn, ids, start, end)
    for e in edges:
        c = totals.get(e["flow_id"]) if e["resource"] in valued else None
        e["unit_price"], e["price_period"], e["cost"] = (c["unit_price_avg"], None, c["cost"]) if c else (None, None, None)
        e["gain"] = None
    if valued:
        hourly = conn.execute(
            """SELECT ts, flow_code AS code, resource_code AS resource, from_entity, to_entity, quantity, cost
               FROM v_flow_cost WHERE ts >= %s AND ts < %s AND resource_code = ANY(%s) ORDER BY ts""", (start, end, sorted(valued))).fetchall()
        by_hour: dict[dt.datetime, list[dict]] = {}
        for r in hourly:
            by_hour.setdefault(r["ts"], []).append(r)
        gain: dict[str, float] = {}
        for ts, rows in by_hour.items():
            _add_gains(conn, site, ts, rows, valued)
            for r in rows:
                if r["gain"] is not None:
                    gain[r["code"]] = gain.get(r["code"], 0.0) + r["gain"]
        for e in edges:
            e["gain"] = gain.get(e["code"])
    for e in edges:
        e.pop("flow_id")
        provenance(e)
    return edges


def _storage_levels(conn, site, level_ts) -> dict[str, list[dict]]:
    """Niveau de chaque stock à l'heure `level_ts` (fin d'heure) : {équipement: [{resource, level, capacity, measured, estimated, source, since}]}.

    Un stock = un équipement qui a une entrée d'usage « stockage ». Trois façons de connaître son niveau (flowmon/storage.py `level_mode`) :
    * `sensor`  : relevé d'un capteur de niveau (citerne, silo livré...) -> `measured: true` ; sans relevé à cette heure (capteur muet ou jamais reçu), le niveau est DÉDUIT
      du dernier niveau connu (capteur ou relevé de jauge) + livraisons - sorties : `estimated: true`, `since`, `base` (`sensor` | `gauge`) ; sans point de départ, pas de niveau ;
    * `deduced` : stock livré SANS capteur -> dernier relevé de jauge + livraisons saisies - sorties mesurées, `estimated: true` (≈) ; sans relevé de jauge, pas de niveau ;
    * sinon (stock rempli par un équipement) : niveau calculé entrées - sorties de `v_storage_level` (comme avant).
    """
    if level_ts is None:
        levels, readings = {}, {}
    else:
        levels = {(r["entity_code"], r["resource_code"]): r for r in conn.execute(
            "SELECT entity_code, resource_code, level, capacity FROM v_storage_level WHERE ts = %s", (level_ts,)).fetchall()}
        readings = {(r["entity_code"], r["resource_code"]): r["level"] for r in conn.execute(
            "SELECT entity_code, resource_code, level FROM storage_reading WHERE ts = %s", (level_ts,)).fetchall()}
    stocks = {(r["to_entity"], r["resource_code"]) for r in conn.execute(
        "SELECT DISTINCT to_entity, resource_code FROM flow WHERE usage = 'storage' AND active").fetchall()} | set(levels) | set(readings)
    out: dict[str, list[dict]] = {}
    hour = None if level_ts is None else floor_hour(level_ts)
    for (ent, res) in sorted(stocks):
        mode = storage.level_mode(conn, ent, res)
        capacity = levels[(ent, res)]["capacity"] if (ent, res) in levels else storage.capacity_of(conn, ent, res)
        item = {"resource": res, "level": None, "capacity": capacity, "measured": False, "estimated": False, "source": "computed", "since": None, "base": None}
        read = mode == "sensor" and hour is not None and storage.level_track(conn, ent, res, hour, hour + HOUR).get(hour, {}).get("kind") == storage.READ
        if read and readings.get((ent, res)) is not None:
            item.update(level=readings[(ent, res)], measured=True, source="sensor")
        elif mode == "sensor":
            # capteur muet ou jamais reçu : dernier niveau connu (capteur ou jauge) + livraisons - sorties, ≈ ; sans point de départ, pas de niveau
            got = None if hour is None else storage.effective_levels(conn, ent, res, hour, hour + HOUR).get(hour)
            item.update(level=None if got is None else got["level"], estimated=got is not None and got["level"] is not None, source="sensor",
                        since=None if got is None else local_iso(got["since"], site["tz"]), base=None if got is None else got["base"])
        elif mode == "deduced":
            got = None if hour is None else storage.deduced_levels(conn, ent, res, hour, hour + HOUR).get(hour)
            item.update(level=None if got is None else got["level"], estimated=got is not None and got["level"] is not None, source="deduced",
                        since=None if got is None else local_iso(got["since"], site["tz"]), base="gauge")
        elif (ent, res) in levels:
            item["level"] = levels[(ent, res)]["level"]
        out.setdefault(ent, []).append(item)
    return out


@router.get("/graph", summary="Graphe de l'usine et valeurs d'une heure ou d'une journée (vue d'usine)")
def graph(at: str | None = Query(None, description="heure affichée (AAAA-MM-JJTHH:00, heure locale) ; défaut : dernière heure complète"),
          level: str = Query("flows", description="flows = entités et flèches ; zones = zones et flux entre zones"),
          span: str = Query("hour", description="hour = l'heure `at` ; day = cumul de la journée locale qui contient `at` (le jour en cours : depuis minuit jusqu'à la dernière heure complète)"),
          conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names),
          costs: bool = Depends(costs_visible)):
    """Renvoie tout le graphe : le filtrage (ressources, zones, équipements, pertes) se fait côté navigateur."""
    if level not in ("flows", "zones"):
        raise HTTPException(422, "`level` doit être flows ou zones")
    if span not in ("hour", "day"):
        raise HTTPException(422, "`span` doit être hour ou day")
    tz = site["tz"]
    ts = _at(conn, site, at)
    resources = conn.execute("SELECT code, name, unit, category, color, icon, valuation FROM resource ORDER BY code").fetchall()
    zones = conn.execute("SELECT code, name, parent_code, boundary FROM zone ORDER BY code").fetchall()
    valued = {r["code"] for r in resources if r["valuation"] == "tariff"}
    day = span == "day" and ts is not None
    if day:
        start, end = day_window(conn, site, ts)
        edges = day_edges(conn, site, start, end, valued)
        hours = conn.execute("SELECT count(DISTINCT ts) AS n, max(ts) AS last FROM measurement WHERE ts >= %s AND ts < %s", (start, end)).fetchone()
        level_ts = hours["last"] or ts            # niveaux des stocks : ceux de la dernière heure de la journée
    else:
        edges = [provenance(e) for e in conn.execute(HOUR_EDGES_SQL, {"ts": ts}).fetchall()]
        level_ts = ts
        # Valeur en euros (tarif réel de l'heure) des seules ressources valorisées par tarif ; NULL = pas de tarif ce jour-là.
        prices = {r["flow_code"]: r for r in conn.execute(
            "SELECT flow_code, unit_price, period_name, cost FROM v_flow_cost WHERE ts = %s", (ts,)).fetchall()} if valued else {}
        for e in edges:
            p = prices.get(e["code"]) if e["resource"] in valued else None
            e["unit_price"], e["price_period"], e["cost"] = (p["unit_price"], p["period_name"], p["cost"]) if p else (None, None, None)
        _add_gains(conn, site, ts, edges, valued)
    names.add(resources, "resource")
    names.add(zones, "zone")
    base = {"at": local_iso(start if day else ts, tz), "timezone": site["timezone"], "currency": site["currency"], "level": level,
            "span": "day" if day else "hour", "resources": resources, "zones": zones}
    if day:
        # `to` : fin (exclue) des heures cumulées ; `hours` : nombre d'heures mesurées dans la journée.
        base.update({"to": local_iso(end, tz), "hours": hours["n"]})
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
    stocks_by_entity = _storage_levels(conn, site, level_ts)
    for n in nodes:
        n["storage"] = stocks_by_entity.get(n["code"]) or None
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
                  value: str = Query("quantity", description="quantity | cost (valeur en euros, rôles `finance.read`)"),
                  period: Period = Depends(period_params), granularity: str = Depends(granularity_param),
                  fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site), costs: bool = Depends(costs_visible)):
    _entity_or_404(conn, code)
    if check_value(value) == "cost" and not costs:
        raise error("forbidden")
    flows = select_flows(conn, entity=code, direction=direction, resource=resource, include_losses=include_losses)
    series = compute_series(conn, flows, period, granularity, agg, value)
    if fmt == "csv":
        return table_response(series_rows(series, site["currency"] if value == "cost" else None), SERIES_COLUMNS, fmt, filename=f"{code}_series")
    meta = {**period.meta(), "granularity": granularity, "agg": agg, "entity": code, "value": value}
    if value == "cost":
        meta["currency"] = site["currency"]
    return {"meta": meta, "series": series}


@router.get("/storage/{code}/level", summary="Niveau d'un stock dans le temps : relevé par le capteur, déduit (≈) ou calculé")
def storage_level(code: str, period: Period = Depends(period_params), granularity: str = Depends(granularity_param),
                  fmt: str = Depends(format_param), resource: str | None = Query(None, description="ressource du stock (vide = la première)"),
                  conn=Depends(get_conn)):
    """Selon `storage.level_mode` : `sensor` = relevés du capteur de niveau ; `deduced` = niveau déduit (jauge + livraisons - sorties), `estimated: true` ;
    sinon niveau calculé entrées - sorties (stock rempli par un équipement), comme avant. `net_change` = variation du niveau dans la période."""
    e = _entity_or_404(conn, code)
    if not conn.execute("SELECT 1 FROM flow WHERE to_entity = %s AND usage = 'storage' AND active", (code,)).fetchone():
        raise HTTPException(422, f"'{code}' n'est pas un stock (aucune entrée d'usage « stockage »)")
    stored = storage.stock_resources(conn, code)
    if resource is not None and resource not in stored:
        raise HTTPException(422, f"'{code}' ne stocke pas la ressource '{resource}'")
    resource = resource or stored[0]
    mode = storage.level_mode(conn, code, resource)
    params = {"c": code, "r": resource, "s": period.start, "e": period.end, "tz": period.tz.key}
    bucket = bucket_sql(granularity, "ts")
    capacity = storage.capacity_of(conn, code, resource)
    if mode in ("sensor", "deduced"):
        # série horaire (niveau en fin d'heure) + une heure avant la période pour la variation de la première heure ;
        # `flag` : l'heure est estimée (capteur muet ou stock sans capteur), donc en pointillés
        # Affichage : un silence en cours prolonge la dernière lecture (estimée) jusqu'à la dernière heure terminée.
        until = floor_hour(dt.datetime.now(dt.timezone.utc))
        got = {h: v for h, v in storage.effective_levels(conn, code, resource, floor_hour(period.start) - HOUR, period.end, hold_until=until).items()
               if v["level"] is not None}
        hourly = {h: v["level"] for h, v in got.items()}
        stamps = sorted(h for h in hourly if h >= period.start)
        levels = [hourly[h] for h in stamps]
        changes = [hourly[h] - hourly[h - HOUR] if (h - HOUR) in hourly else None for h in stamps]
        flags = [bool(got[h]["estimated"]) for h in stamps]
        rows = conn.execute(
            f"""SELECT {bucket} AS b, min(level) AS level_min, max(level) AS level_max, (array_agg(level ORDER BY ts DESC))[1] AS level_end,
                       (array_agg(flag ORDER BY ts DESC))[1] AS flag_end, (array_agg(since ORDER BY ts DESC))[1] AS since_end, sum(change) AS net_change
                FROM unnest(%(ts)s::timestamptz[], %(lv)s::float8[], %(ch)s::float8[], %(fl)s::boolean[], %(si)s::timestamptz[]) AS t(ts, level, change, flag, since) GROUP BY 1 ORDER BY 1""",
            {"tz": period.tz.key, "ts": stamps, "lv": levels, "ch": changes, "fl": flags, "si": [got[h]["since"] for h in stamps]}).fetchall()
        out = [{"t": bucket_label(r["b"], granularity, period.tz), "resource": resource, "level": r["level_end"], "level_min": r["level_min"],
                "level_max": r["level_max"], "net_change": r["net_change"], "capacity": capacity, "estimated": bool(r["flag_end"]),
                "since": local_iso(r["since_end"], period.tz)} for r in rows]
        estimated = any(flags)
        note = ("niveau relevé par le capteur de niveau" if mode == "sensor" and not estimated
                else "niveau relevé par le capteur de niveau, estimé quand le capteur n'a rien envoyé (`since` : dernière lecture)" if mode == "sensor"
                else "niveau déduit (dernier relevé de jauge + livraisons - sorties mesurées), estimé")
    else:
        rows = conn.execute(
            f"""SELECT {bucket} AS b, resource_code AS resource, min(level) AS level_min, max(level) AS level_max,
                       (array_agg(level ORDER BY ts DESC))[1] AS level_end, sum(net_change) AS net_change, max(capacity) AS capacity
                FROM v_storage_level WHERE entity_code = %(c)s AND resource_code = %(r)s AND ts >= %(s)s AND ts < %(e)s GROUP BY 1, 2 ORDER BY 1""",
            params).fetchall()
        out = [{"t": bucket_label(r["b"], granularity, period.tz), "resource": r["resource"], "level": r["level_end"],
                "level_min": r["level_min"], "level_max": r["level_max"], "net_change": r["net_change"], "capacity": r["capacity"],
                "estimated": False, "since": None} for r in rows]
        estimated = False
        note = "niveau calculé (entrées - sorties), non mesuré"
    cols = ["t", "resource", "level", "level_min", "level_max", "net_change", "capacity", "estimated", "since"]
    return table_response(out, cols, fmt, {**period.meta(), "granularity": granularity, "entity": code, "resource": resource, "mode": mode,
                                           "estimated": estimated, "note": note}, f"{code}_niveau")
