"""Écran 4 : coûts, tarifs et prix du marché. Les coûts ne sont jamais stockés : calculés à la lecture."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .i18n import Names, get_names
from .routes_core import latest_complete_hour
from .util import (GRANULARITIES, Period, bucket_label, bucket_sql, floor_hour, format_param, get_conn, get_site, local_iso,
                   parse_time, period_params, scenario_param, table_response)

router = APIRouter(tags=["Coûts et tarifs"])


def _cost_granularity(granularity: str = Query("total", description="total | hour | day | week | month | year")) -> str:
    if granularity != "total" and granularity not in GRANULARITIES:
        raise HTTPException(422, "`granularity` doit être total, hour, day, week, month ou year")
    return granularity


def _bucket(granularity: str, column: str = "ts") -> str:
    return "NULL::date" if granularity == "total" else bucket_sql(granularity, column)


def _label(value, granularity, tz):
    return None if granularity == "total" or value is None else bucket_label(value, granularity, tz)


@router.get("/costs/scenarios", summary="Jeux de tarifs disponibles (scénarios)")
def scenarios(conn=Depends(get_conn)):
    return conn.execute(
        """SELECT s.scenario, count(t.tariff_id) AS tariffs, min(t.valid_from) AS valid_from,
                  string_agg(DISTINCT t.code, ', ') AS tariff_codes
           FROM (SELECT 'actual'::text AS scenario UNION SELECT scenario FROM tariff) s
           LEFT JOIN tariff t ON t.scenario = s.scenario GROUP BY 1 ORDER BY (s.scenario <> 'actual'), 1""").fetchall()


@router.get("/costs/bill", summary="Facture nette du site (achats moins injection) par ressource, flux ou période")
def bill(group_by: str = Query("resource", description="resource | flow"), granularity: str = Depends(_cost_granularity),
         scenario: str = Depends(scenario_param), period: Period = Depends(period_params), fmt: str = Depends(format_param),
         conn=Depends(get_conn), site=Depends(get_site)):
    if group_by not in ("resource", "flow"):
        raise HTTPException(422, "`group_by` doit être resource ou flow")
    key = "flow_code" if group_by == "flow" else "resource_code"
    rows = conn.execute(
        f"""SELECT {_bucket(granularity)} AS b, {key} AS k, max(resource_code) AS resource, sum(quantity) AS quantity, sum(cost) AS cost,
                   count(*) FILTER (WHERE cost IS NULL) AS uncosted
            FROM v_site_bill_by_scenario WHERE scenario = %(sc)s AND ts >= %(s)s AND ts < %(e)s
            GROUP BY 1, 2 ORDER BY 1, 2""", {"sc": scenario, "s": period.start, "e": period.end, "tz": period.tz.key}).fetchall()
    out = [{"t": _label(r["b"], granularity, period.tz), group_by: r["k"], "resource": r["resource"], "quantity": r["quantity"],
            "cost": r["cost"], "uncosted_hours": r["uncosted"]} for r in rows]
    total = sum(r["cost"] for r in out if r["cost"] is not None)
    cols = (["t"] if granularity != "total" else []) + ([group_by] if group_by == "flow" else []) + ["resource", "quantity", "cost", "uncosted_hours"]
    return table_response(out, cols, fmt, {**period.meta(), "scenario": scenario, "currency": site["currency"], "net_total": total,
                                           "note": "injection du surplus = revenu (coût négatif) ; coût vide = pas de tarif sur ces heures"}, "facture")


@router.get("/costs/by-entity", summary="Coût de ce que consomme chaque machine (vue consommation, ne s'additionne pas à la facture)")
def by_entity(scenario: str = Depends(scenario_param), period: Period = Depends(period_params), fmt: str = Depends(format_param),
              conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    rows = conn.execute(
        """SELECT c.to_entity AS entity, e.name AS entity_name, c.resource_code AS resource, sum(c.quantity) AS quantity, sum(c.cost) AS cost
           FROM v_flow_cost_by_scenario c JOIN entity e ON e.code = c.to_entity AND e.kind = 'machine'
           WHERE c.scenario = %s AND c.ts >= %s AND c.ts < %s GROUP BY 1, 2, 3 ORDER BY 1, 3""", (scenario, period.start, period.end)).fetchall()
    names.add(rows, "entity", "entity", "entity_names")
    return table_response(rows, ["entity", "entity_name", "resource", "quantity", "cost"], fmt,
                          {**period.meta(), "scenario": scenario, "currency": site["currency"],
                           "note": "valorise la consommation : à ne pas additionner à la facture (même énergie, vue « achat »)"}, "cout_par_machine")


@router.get("/costs/compare", summary="Même consommation, plusieurs contrats : factures comparées")
def compare_scenarios(scenarios: str | None = Query(None, description="scénarios séparés par des virgules ; défaut : tous"),
                      granularity: str = Depends(_cost_granularity), period: Period = Depends(period_params),
                      fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site)):
    known = [r["scenario"] for r in scenarios_list(conn)]
    wanted = [s.strip() for s in scenarios.split(",") if s.strip()] if scenarios else known
    unknown = [s for s in wanted if s not in known]
    if unknown:
        raise HTTPException(404, f"scénario inconnu : {', '.join(unknown)}")
    rows = conn.execute(
        f"""SELECT {_bucket(granularity)} AS b, scenario, resource_code AS resource, sum(quantity) AS quantity, sum(cost) AS cost,
                   count(*) FILTER (WHERE cost IS NULL) AS uncosted
            FROM v_site_bill_by_scenario WHERE scenario = ANY(%(sc)s) AND ts >= %(s)s AND ts < %(e)s
            GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", {"sc": wanted, "s": period.start, "e": period.end, "tz": period.tz.key}).fetchall()
    out = [{"t": _label(r["b"], granularity, period.tz), "scenario": r["scenario"], "resource": r["resource"], "quantity": r["quantity"],
            "cost": r["cost"], "uncosted_hours": r["uncosted"]} for r in rows]
    totals = {s: sum(r["cost"] for r in out if r["scenario"] == s and r["cost"] is not None) for s in wanted}
    ref = totals[wanted[0]] if wanted else 0
    summary = [{"scenario": s, "net_total": totals[s], "difference_vs_first": totals[s] - ref} for s in wanted]
    cols = (["t"] if granularity != "total" else []) + ["scenario", "resource", "quantity", "cost", "uncosted_hours"]
    return table_response(out, cols, fmt, {**period.meta(), "currency": site["currency"], "reference": wanted[0] if wanted else None,
                                           "summary": summary}, "comparaison_contrats")


def scenarios_list(conn):
    return conn.execute("SELECT 'actual'::text AS scenario UNION SELECT scenario FROM tariff ORDER BY 1").fetchall()


@router.get("/tariffs", summary="Tarifs : plages horaires, validité, scénario, indexation")
def tariffs(scenario: str | None = None, conn=Depends(get_conn), site=Depends(get_site)):
    tz = site["tz"]
    rows = conn.execute(
        """SELECT t.tariff_id, t.code, t.scenario, t.resource_code AS resource, r.unit, t.entity_code AS entity, f.code AS flow_code, t.is_revenue,
                  t.series_code, t.series_multiplier, t.series_adder, t.valid_from, t.valid_to, t.description
           FROM tariff t JOIN resource r ON r.code = t.resource_code LEFT JOIN flow f ON f.flow_id = t.flow_id
           WHERE (%(sc)s::text IS NULL OR t.scenario = %(sc)s) ORDER BY t.scenario <> 'actual', t.resource_code, t.valid_from, t.code""",
        {"sc": scenario}).fetchall()
    periods = conn.execute("SELECT tariff_id, period_name AS name, days_of_week AS days, start_hour, end_hour, unit_price FROM tariff_period ORDER BY tariff_id, start_hour").fetchall()
    for t in rows:
        t["periods"] = [{k: v for k, v in p.items() if k != "tariff_id"} for p in periods if p["tariff_id"] == t["tariff_id"]]
        t["valid_from"], t["valid_to"] = local_iso(t["valid_from"], tz), local_iso(t["valid_to"], tz)
        t["kind"] = "indexed" if t["series_code"] else "fixed"
        del t["tariff_id"]
    return {"currency": site["currency"], "tariffs": rows}


@router.get("/tariffs/effective", summary="Prix en vigueur pour un flux à une heure donnée")
def tariff_effective(flow: str, at: str | None = None, scenario: str = Depends(scenario_param), conn=Depends(get_conn), site=Depends(get_site)):
    ts = floor_hour(parse_time(at, site["tz"], "at")) if at else latest_complete_hour(conn)
    if ts is None:
        raise HTTPException(404, "aucune donnée")
    if conn.execute("SELECT 1 FROM flow WHERE code = %s", (flow,)).fetchone() is None:
        raise HTTPException(404, f"flux inconnu : '{flow}'")
    row = conn.execute(
        """SELECT t.code AS tariff_code, t.scenario, t.is_revenue, COALESCE(tp.period_name, 'spot') AS period_name,
                  CASE WHEN t.series_code IS NOT NULL THEN ph.price * t.series_multiplier + t.series_adder ELSE tp.unit_price END AS unit_price
           FROM flow f CROSS JOIN LATERAL (SELECT %(ts)s::timestamptz AT TIME ZONE %(tz)s AS local_ts) lt
           JOIN tariff t ON t.resource_code = f.resource_code
           LEFT JOIN tariff_period tp ON tp.tariff_id = t.tariff_id AND EXTRACT(ISODOW FROM lt.local_ts)::smallint = ANY (tp.days_of_week)
                AND EXTRACT(HOUR FROM lt.local_ts) >= tp.start_hour AND EXTRACT(HOUR FROM lt.local_ts) < tp.end_hour
           LEFT JOIN price_hourly ph ON ph.series_code = t.series_code AND ph.ts = date_trunc('hour', %(ts)s::timestamptz AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
           WHERE f.code = %(flow)s AND t.scenario IN ('actual', %(sc)s)
             AND (t.flow_id = f.flow_id OR (t.flow_id IS NULL AND t.entity_code = f.from_entity) OR (t.flow_id IS NULL AND t.entity_code IS NULL))
             AND %(ts)s >= t.valid_from AND (t.valid_to IS NULL OR %(ts)s < t.valid_to) AND (t.series_code IS NOT NULL OR tp.period_id IS NOT NULL)
           ORDER BY CASE WHEN t.flow_id IS NOT NULL THEN 3 WHEN t.entity_code IS NOT NULL THEN 2 ELSE 1 END DESC, (t.scenario = %(sc)s) DESC, t.valid_from DESC
           LIMIT 1""", {"ts": ts, "tz": site["timezone"], "flow": flow, "sc": scenario}).fetchone()
    return {"flow": flow, "at": local_iso(ts, site["tz"]), "scenario": scenario, "currency": site["currency"], "tariff": row}


@router.get("/prices", summary="Prix horaires du marché (séries de prix)")
def prices(series: str | None = None, granularity: str = Query("hour", description="hour | day | week | month"),
           period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site)):
    all_series = conn.execute("SELECT s.series_code, s.name, s.resource_code AS resource, r.unit FROM price_series s JOIN resource r ON r.code = s.resource_code ORDER BY 1").fetchall()
    if series is None:
        if len(all_series) != 1:
            raise HTTPException(422, "`series` obligatoire : " + ", ".join(s["series_code"] for s in all_series) if all_series else "aucune série de prix")
        series = all_series[0]["series_code"]
    meta_s = next((s for s in all_series if s["series_code"] == series), None)
    if meta_s is None:
        raise HTTPException(404, f"série inconnue : '{series}'")
    if granularity not in ("hour", "day", "week", "month"):
        raise HTTPException(422, "`granularity` doit être hour, day, week ou month")
    bucket = bucket_sql(granularity, "ts")
    rows = conn.execute(
        f"""SELECT {bucket} AS b, avg(price) AS price, min(price) AS price_min, max(price) AS price_max, count(*) AS hours
            FROM price_hourly WHERE series_code = %(sc)s AND ts >= %(s)s AND ts < %(e)s GROUP BY 1 ORDER BY 1""",
        {"sc": series, "s": period.start, "e": period.end, "tz": period.tz.key}).fetchall()
    out = [{"t": bucket_label(r["b"], granularity, period.tz), "price": r["price"], "price_min": r["price_min"], "price_max": r["price_max"], "hours": r["hours"]} for r in rows]
    return table_response(out, ["t", "price", "price_min", "price_max", "hours"], fmt,
                          {**period.meta(), "series": meta_s, "granularity": granularity, "currency": site["currency"],
                           "note": "prix du marché hors marge, réseau et taxes ; le tarif indexé y ajoute multiplier et adder"}, f"prix_{series}")
