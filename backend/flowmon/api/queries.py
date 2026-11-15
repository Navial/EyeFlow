"""Requêtes partagées entre plusieurs routes."""
from __future__ import annotations

from fastapi import HTTPException

from .i18n import Names
from .util import Period, bucket_label, bucket_sql


def compute_series(conn, flows: list[dict], period: Period, granularity: str, agg: str = "sum") -> list[dict]:
    """Une série par flux : [{t, v, hours}]. `sum` = quantité cumulée du pas ; `avg` = quantité moyenne par heure."""
    if agg not in ("sum", "avg"):
        raise HTTPException(422, "`agg` doit être sum ou avg")
    if not flows:
        return []
    fn = "sum" if agg == "sum" else "avg"
    bucket = bucket_sql(granularity)
    rows = conn.execute(
        f"""SELECT m.flow_id, {bucket} AS b, {fn}(m.quantity) AS v, count(*) AS hours
            FROM measurement m
            WHERE m.flow_id = ANY(%(ids)s) AND m.ts >= %(start)s AND m.ts < %(end)s
            GROUP BY 1, 2 ORDER BY 2""",
        {"ids": [f["flow_id"] for f in flows], "start": period.start, "end": period.end, "tz": period.tz.key}).fetchall()
    names = Names.load(conn)
    by_flow: dict[int, list] = {f["flow_id"]: [] for f in flows}
    for r in rows:
        by_flow[r["flow_id"]].append({"t": bucket_label(r["b"], granularity, period.tz), "v": r["v"], "hours": r["hours"]})
    return [{"flow_code": f["code"], "flow_name": f["name"], "flow_names": names.of("flow", f["code"]),
             "from_entity": f["from_entity"], "to_entity": f["to_entity"],
             "resource": f["resource_code"], "unit": f["unit"], "color": f["color"], "is_loss": f["is_loss"],
             "usage": f["usage"], "points": by_flow[f["flow_id"]]} for f in flows]


def series_rows(series: list[dict]) -> list[dict]:
    """Format long (une ligne par point) pour le CSV."""
    return [{"t": p["t"], "flow_code": s["flow_code"], "resource": s["resource"], "unit": s["unit"],
             "is_loss": s["is_loss"], "value": p["v"], "hours": p["hours"]} for s in series for p in s["points"]]


SERIES_COLUMNS = ["t", "flow_code", "resource", "unit", "is_loss", "value", "hours"]


# --------------------------------------------------------------------------- flux d'une entité (vue « par équipement » : Sankey)
ENTITY_FLOWS_COLUMNS = ["flow_code", "direction", "from_entity", "from_name", "to_entity", "to_name", "resource", "unit", "is_loss",
                        "total", "hours", "cost", "unit_price_avg", "uncosted_hours"]


def assemble_entity_flows(code: str, flows: list[dict], costs: dict[int, dict], valued: set[str], names: Names) -> list[dict]:
    """Lignes de `/entities/{code}/flows` à partir des totaux par flux (SQL) et des coûts par flux. Pure : testable sans base.

    - `direction` : "in" si le flux ARRIVE dans l'entité (elle est la destination), "out" s'il en SORT (pertes comprises, `is_loss`).
    - `cost` / `unit_price_avg` / `uncosted_hours` : seulement pour les ressources valorisées par tarif (`valued`) ; None sinon,
      et None aussi quand aucun tarif ne s'applique sur la période. `cost` est signé (négatif = revenu, ex. injection solaire).
    - Ordre : entrées puis sorties, flux utiles avant pertes, puis ressource, puis code du flux (stable d'un appel à l'autre).
    """
    rows = []
    for f in flows:
        c = costs.get(f["flow_id"]) if f["resource"] in valued else None
        rows.append({
            "flow_code": f["flow_code"], "direction": "in" if f["to_entity"] == code else "out",
            "from_entity": f["from_entity"], "from_name": f["from_name"], "from_names": names.of("entity", f["from_entity"]),
            "to_entity": f["to_entity"], "to_name": f["to_name"], "to_names": names.of("entity", f["to_entity"]),
            "resource": f["resource"], "unit": f["unit"], "is_loss": f["is_loss"], "usage": f["usage"], "max_quantity": f["max_quantity"],
            "total": f["total"], "hours": f["hours"],
            "cost": c["cost"] if c else None, "unit_price_avg": c["unit_price_avg"] if c else None,
            "uncosted_hours": c["uncosted_hours"] if c else None,
        })
    rows.sort(key=lambda r: (r["direction"] != "in", r["is_loss"], r["resource"], r["flow_code"]))
    return rows


def entity_flow_rows(conn, code: str, period: Period, names: Names) -> list[dict]:
    """Flux actifs qui touchent l'entité, totalisés sur la période (seuls les flux ayant au moins une mesure y figurent)."""
    flows = conn.execute(
        """SELECT f.flow_id, f.code AS flow_code, f.from_entity, fe.name AS from_name, f.to_entity, te.name AS to_name,
                  f.resource_code AS resource, r.unit, f.is_loss, f.usage, f.max_quantity,
                  sum(m.quantity) AS total, count(*) AS hours
           FROM flow f JOIN entity fe ON fe.code = f.from_entity JOIN entity te ON te.code = f.to_entity
           JOIN resource r ON r.code = f.resource_code
           JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %(s)s AND m.ts < %(e)s
           WHERE f.active AND (f.from_entity = %(c)s OR f.to_entity = %(c)s)
           GROUP BY f.flow_id, f.code, f.from_entity, fe.name, f.to_entity, te.name, f.resource_code, r.unit, f.is_loss, f.usage, f.max_quantity""",
        {"c": code, "s": period.start, "e": period.end}).fetchall()
    valued = {r["code"] for r in conn.execute("SELECT code FROM resource WHERE valuation = 'tariff'").fetchall()}
    ids = [f["flow_id"] for f in flows if f["resource"] in valued]
    costs: dict[int, dict] = {}
    if ids:
        # Prix moyen pondéré par les quantités des heures tarifées ; sans quantité (usine à l'arrêt) : moyenne simple des prix.
        costs = {r["flow_id"]: r for r in conn.execute(
            """SELECT flow_id, sum(cost) AS cost, count(*) FILTER (WHERE unit_price IS NULL) AS uncosted_hours,
                      CASE WHEN sum(quantity) FILTER (WHERE unit_price IS NOT NULL) > 0
                           THEN sum(quantity * unit_price) FILTER (WHERE unit_price IS NOT NULL) / sum(quantity) FILTER (WHERE unit_price IS NOT NULL)
                           ELSE avg(unit_price) END AS unit_price_avg
               FROM v_flow_cost
               WHERE flow_id = ANY(%(ids)s) AND ts >= %(s)s AND ts < %(e)s GROUP BY flow_id""",
            {"ids": ids, "s": period.start, "e": period.end}).fetchall()}
    return assemble_entity_flows(code, flows, costs, valued, names)
