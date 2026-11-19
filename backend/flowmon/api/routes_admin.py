"""Écran 5 : configuration (lecture seule), capteurs, qualité des données."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from .auth_deps import error, permission_flag
from .i18n import Names, get_names
from .util import HOUR, Period, floor_hour, format_param, get_conn, get_site, local_iso, period_params, table_response

router = APIRouter(tags=["Configuration et données"])


@router.get("/config", summary="Configuration de l'usine chargée (lecture seule)")
def config(full: bool = Query(False, description="renvoyer aussi le contenu complet du dernier chargement"),
           conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names),
           can_edit: bool = Depends(permission_flag("config.edit"))):
    if full and not can_edit:
        # Le contenu complet du fichier d'usine (tarifs, hypothèses, capteurs...) est réservé à ceux qui peuvent modifier la configuration.
        raise error("forbidden")
    tz = site["tz"]
    row = conn.execute("SELECT id, loaded_at, sha256, content FROM config_load ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        raise HTTPException(404, "aucune configuration chargée")
    out = {"site": {**{k: site[k] for k in ("code", "name", "timezone", "currency", "sampling_interval_minutes")},
                    "names": names.of("site", site["code"])},
           "loaded_at": local_iso(row["loaded_at"], tz), "sha256": row["sha256"], "id": row["id"]}
    if full:
        out["content"] = row["content"]
    return out


@router.get("/config/loads", summary="Historique des chargements de configuration")
def config_loads(conn=Depends(get_conn), site=Depends(get_site)):
    rows = conn.execute("SELECT id, loaded_at, left(sha256, 12) AS sha FROM config_load ORDER BY id DESC LIMIT 100").fetchall()
    for r in rows:
        r["loaded_at"] = local_iso(r["loaded_at"], site["tz"])
    return rows


@router.get("/sensors", summary="Capteurs : statut, protocole, fraîcheur de la dernière valeur")
def sensors(conn=Depends(get_conn), site=Depends(get_site)):
    rows = conn.execute(
        """SELECT s.code, s.model, s.protocol, s.status, s.installed_at, s.notes, f.code AS flow_code, f.measurement_mode,
                  s.entity_code AS level_entity, s.resource_code AS level_resource, lm.last_ts, lm.last_origin
           FROM sensor s LEFT JOIN flow f ON f.flow_id = s.flow_id
           LEFT JOIN LATERAL (
               (SELECT ts AS last_ts, origin AS last_origin FROM measurement WHERE flow_id = s.flow_id ORDER BY ts DESC LIMIT 1)
               UNION ALL
               (SELECT ts, origin FROM storage_reading WHERE entity_code = s.entity_code AND resource_code = s.resource_code ORDER BY ts DESC LIMIT 1)
               ORDER BY last_ts DESC LIMIT 1) lm ON TRUE
           ORDER BY s.code""").fetchall()
    now = conn.execute("SELECT now() AS n").fetchone()["n"]
    for r in rows:
        r["installed_at"] = r["installed_at"].isoformat() if r["installed_at"] else None
        r["hours_since_last"] = None if r["last_ts"] is None else max(0.0, round((now - r["last_ts"]).total_seconds() / 3600, 1))
        r["last_ts"] = local_iso(r["last_ts"], site["tz"])
    return rows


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
