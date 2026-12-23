"""Qualité des données."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .util import HOUR, Period, format_param, get_conn, local_iso, period_params, table_response

router = APIRouter(tags=["Qualité des données"])


# GET /sensors : voir routes_ingest.py (capteurs : statut, dernière valeur, et réglages / état de réception des capteurs réels).


@router.get("/data-quality", summary="Qualité des données : heures manquantes, mesures estimées ou suspectes, trous")
def data_quality(max_gaps: int = Query(3, ge=0, le=20, description="trous les plus longs listés par flux"),
                 period: Period = Depends(period_params), fmt: str = Depends(format_param), conn=Depends(get_conn)):
    bounds = conn.execute("SELECT min(ts) AS first, max(ts) AS last FROM measurement").fetchone()
    if bounds["first"] is None:
        raise HTTPException(404, "aucune mesure")
    start, end = max(period.start, bounds["first"]), min(period.end, bounds["last"] + HOUR)
    expected = max(0, int((end - start) / HOUR))
    rows = conn.execute(
        """SELECT f.code AS flow_code, f.resource_code AS resource, f.measurement_mode AS mode, count(m.ts) AS present,
                  count(*) FILTER (WHERE m.quality = 1) AS estimated, count(*) FILTER (WHERE m.quality = 2) AS suspect,
                  string_agg(DISTINCT m.origin, ', ') AS origins
           FROM flow f LEFT JOIN measurement m ON m.flow_id = f.flow_id AND m.ts >= %s AND m.ts < %s
           WHERE f.active GROUP BY 1, 2, 3 ORDER BY 1""", (start, end)).fetchall()
    gaps = {}
    if max_gaps and expected:
        for g in conn.execute(
            """WITH s AS (SELECT m.flow_id, m.ts, lag(m.ts) OVER (PARTITION BY m.flow_id ORDER BY m.ts) AS prev
                          FROM measurement m WHERE m.ts < %(e)s),
                    c AS (SELECT flow_id, greatest(prev + interval '1 hour', %(s)s) AS gap_from, ts AS gap_to
                          FROM s WHERE prev IS NOT NULL AND ts - prev > interval '1 hour' AND ts > %(s)s),
                    g AS (SELECT flow_id, gap_from, gap_to, (extract(epoch FROM gap_to - gap_from) / 3600)::int AS missing,
                                 row_number() OVER (PARTITION BY flow_id ORDER BY gap_to - gap_from DESC) AS rn FROM c WHERE gap_to > gap_from)
               SELECT f.code, g.gap_from, g.gap_to, g.missing FROM g JOIN flow f USING (flow_id) WHERE rn <= %(n)s ORDER BY f.code, g.gap_from""",
            {"s": start, "e": end, "n": max_gaps}).fetchall():
            gaps.setdefault(g["code"], []).append({"from": local_iso(g["gap_from"], period.tz), "to_exclusive": local_iso(g["gap_to"], period.tz),
                                                   "missing_hours": int(g["missing"])})
    for r in rows:
        r["expected"] = expected
        r["missing"] = max(0, expected - r["present"])
        r["completeness"] = None if not expected else r["present"] / expected
        r["gaps"] = gaps.get(r["flow_code"], [])
    if fmt == "csv":
        cols = ["flow_code", "resource", "mode", "expected", "present", "missing", "completeness", "estimated", "suspect", "origins"]
        return table_response(rows, cols, fmt, filename="qualite_donnees")
    return {"meta": {"from": local_iso(start, period.tz), "to": local_iso(end, period.tz), "expected_hours": expected,
                     "note": "période limitée à l'étendue des données"}, "rows": rows}
