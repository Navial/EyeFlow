"""Facture. Les coûts ne sont jamais stockés : calculés à la lecture."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .util import (GRANULARITIES, Period, bucket_label, bucket_sql, format_param, get_conn, get_site, period_params, table_response)

router = APIRouter(tags=["Coûts et tarifs"])


def _cost_granularity(granularity: str = Query("total", description="total | hour | day | week | month | year")) -> str:
    if granularity != "total" and granularity not in GRANULARITIES:
        raise HTTPException(422, "`granularity` doit être total, hour, day, week, month ou year")
    return granularity


def _bucket(granularity: str, column: str = "ts") -> str:
    return "NULL::date" if granularity == "total" else bucket_sql(granularity, column)


def _amount_share(estimated, total) -> float:
    """Part (0..1) d'un montant calculée sur des quantités estimées (montants en valeur absolue : un revenu compte comme une dépense)."""
    return min(1.0, (estimated or 0.0) / total) if total and total > 0 else 0.0


def _label(value, granularity, tz):
    return None if granularity == "total" or value is None else bucket_label(value, granularity, tz)


@router.get("/costs/bill", summary="Facture nette du site (achats moins injection) par ressource, flux ou période")
def bill(group_by: str = Query("resource", description="resource | flow"), granularity: str = Depends(_cost_granularity),
         period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn), site=Depends(get_site)):
    if group_by not in ("resource", "flow"):
        raise HTTPException(422, "`group_by` doit être resource ou flow")
    key = "flow_code" if group_by == "flow" else "resource_code"
    # Provenance : la vue de la facture n'a pas la qualité, on la lit dans `measurement` (clé primaire flux + heure). Part estimée = part du
    # MONTANT (valeur absolue du coût) dont la quantité est de qualité 1 (estimée ou répartie).
    rows = conn.execute(
        f"""SELECT {_bucket(granularity, 'sb.ts')} AS b, sb.{key} AS k, max(sb.resource_code) AS resource, sum(sb.quantity) AS quantity, sum(sb.cost) AS cost,
                   count(*) FILTER (WHERE sb.cost IS NULL) AS uncosted, sum(abs(sb.cost)) AS abs_cost,
                   sum(abs(sb.cost)) FILTER (WHERE m.quality = 1) AS abs_estimated
            FROM v_site_bill sb JOIN flow f ON f.code = sb.flow_code JOIN measurement m ON m.flow_id = f.flow_id AND m.ts = sb.ts
            WHERE sb.ts >= %(s)s AND sb.ts < %(e)s
            GROUP BY 1, 2 ORDER BY 1, 2""", {"s": period.start, "e": period.end, "tz": period.tz.key}).fetchall()
    out = [{"t": _label(r["b"], granularity, period.tz), group_by: r["k"], "resource": r["resource"], "quantity": r["quantity"],
            "cost": r["cost"], "uncosted_hours": r["uncosted"], "estimated_share": _amount_share(r["abs_estimated"], r["abs_cost"])} for r in rows]
    total = sum(r["cost"] for r in out if r["cost"] is not None)
    cols = (["t"] if granularity != "total" else []) + ([group_by] if group_by == "flow" else []) + ["resource", "quantity", "cost", "uncosted_hours"]
    return table_response(out, cols, fmt, {**period.meta(), "currency": site["currency"], "net_total": total,
                                           "estimated_share": _amount_share(sum(r["abs_estimated"] or 0 for r in rows), sum(r["abs_cost"] or 0 for r in rows)),
                                           "note": "injection du surplus = revenu (coût négatif) ; coût vide = pas de tarif sur ces heures"}, "facture")
