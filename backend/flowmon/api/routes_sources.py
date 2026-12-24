"""Sources de valeur d'un flux (capteurs, estimations, relevés manuels) : lecture, édition, relevés d'index, événements, couverture.

Contrat : NOTES_H.md (§6) ; formes de réponse : frontend/src/api/types.ts (FlowSourcesResponse, FlowSource, SourceStats, SourceEvent,
FlowSourcesSeriesResponse, SourceInput, SourceReading, CoverageResponse). Aucun euro dans ces routes.

Lecture (`router`, permission `data.read`, rangé dans la boucle de `app.py`) :
* GET  /flows/{code}/sources            sources d'un flux, état calculé, statistiques de la période, événements
* GET  /flows/{code}/sources/series     séries de comparaison : référence + chaque source (heure ou jour local)
* GET  /sources/events                  événements de bascule et de dérive (`open=true` : seulement ceux en cours)
* GET  /sources/{code}/readings         relevés d'index d'une source manuelle (`params.entry` absent ou `index`)
* GET  /sources/{code}/days             quantités saisies par jour local d'une source manuelle `params.entry: day`
* GET  /coverage                        parts mesurée / estimée de la quantité de référence

Écriture (`edit_router`, permission `config.edit`) :
* POST   /sensors                        ajouter un capteur (d'un flux ou du niveau d'un stock) ; PUT /sensors/{code} le régler ; DELETE /sensors/{code} le retirer
* POST   /flows/{code}/sources          créer une source (origine `app`)
* PUT    /sources/{code}                modifier (une source du fichier modifiée ici devient `app`)
  Nom : déduit (`flowmon/source_names.py`) ; seul un capteur peut porter un nom saisi (409 `name_taken` s'il est déjà celui d'un autre capteur du MÊME flux).
* DELETE /sources/{code}                retirer (statut `retired`, les valeurs restent)
* PUT    /flows/{code}/sources/order    nouvel ordre de priorité
* POST   /sources/{code}/readings       saisir un relevé d'index ; DELETE /sources/{code}/readings/{id}

Valeur estimée du jour (NOTES_O.md §13.1) : permission `data.correct` (admin, manager), déclarée route par route sur `router` :
* PUT    /sources/{code}/days/{day}     saisir ou modifier la quantité d'un jour local (AAAA-MM-JJ, pas dans le futur) ; DELETE : la retirer

La logique de calcul (estimations, répartition des relevés, valeur de référence, événements) est dans `flowmon/sources.py` :
chaque écriture la rejoue sur la plage de données (`refresh_all`), pour le flux touché et les flux qui en dépendent.
"""
from __future__ import annotations

import datetime as dt
import importlib
import re
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt

from .. import audit, ingest, storage
from ..config import (DEFAULT_SENSOR_FACTOR, DEFAULT_SENSOR_MAX_GAP_MINUTES, DEFAULT_SENSOR_NATURE, I18N_LANGS, SENSOR_PROTOCOLS, SOURCE_CODE_RE,
                      sensor_settings_errors)
from ..live import utc_now
from ..source_names import source_names
from .auth_deps import ApiError, require_permission
from .i18n import Names, get_names
from .queries import share_of
from .routes_ingest import sensor_rows
from .util import (HOUR, Period, bucket_label, bucket_sql, data_end, get_conn, get_site, local_iso, parse_time, period_params, source_state)

router = APIRouter(tags=["Sources de valeur d'un flux"])
edit_router = APIRouter(tags=["Sources de valeur d'un flux (édition)"], dependencies=[Depends(require_permission("config.edit"))])

STATUSES = ("planned", "active", "faulty", "retired")
SENSOR_STATUSES = ("planned", "installed", "simulated", "faulty", "removed")
# Statut du matériel -> statut de la source (NOTES_H §5), et retour.
SOURCE_STATUS_OF_HARDWARE = {"installed": "active", "simulated": "active", "planned": "planned", "faulty": "faulty", "removed": "retired"}
HARDWARE_STATUS_OF_SOURCE = {"active": "installed", "planned": "planned", "faulty": "faulty", "retired": "removed"}
DEFAULT_STALE_HOURS = 3
SENSOR_SETTINGS = ("nature", "factor", "rollover", "max_gap_minutes")           # réglages de réception d'un capteur réel (NOTES_O.md §15.1)


# --------------------------------------------------------------------------- module de calcul (backend-core)
def _core():
    """Module `flowmon.sources` (calculs) : import tardif, il est écrit à part. Seam de test : les tests peuvent le remplacer."""
    return importlib.import_module("flowmon.sources")


def _invalid(*errors: str) -> ApiError:
    return ApiError(422, "source_invalid", "Invalid source", extra={"errors": list(errors)})


def _flow_or_404(conn, code: str) -> dict:
    row = conn.execute(
        """SELECT f.flow_id, f.code, f.name, f.from_entity, f.to_entity, f.resource_code AS resource, r.unit, f.measurement_mode, f.active
           FROM flow f JOIN resource r ON r.code = f.resource_code WHERE f.code = %s""", (code,)).fetchone()
    if row is None:
        raise ApiError(404, "unknown_flow", f"Unknown flow '{code}'")
    return row


SOURCE_SELECT = """SELECT s.source_id, s.code, s.flow_id, f.code AS flow_code, s.kind, s.name, s.name_i18n, s.sensor_id, s.method, s.params,
                          s.priority, s.status, s.valid_from, s.valid_to, s.stale_after_hours, s.drift_tolerance_pct, s.origin,
                          h.code AS sensor_code, h.model AS sensor_model, h.protocol AS sensor_protocol, h.status AS sensor_status,
                          h.connection AS sensor_connection, h.nature AS sensor_nature, h.factor AS sensor_factor, h.rollover AS sensor_rollover,
                          h.max_gap_minutes AS sensor_max_gap_minutes
                   FROM flow_source s JOIN flow f ON f.flow_id = s.flow_id LEFT JOIN sensor h ON h.sensor_id = s.sensor_id"""


def _target(conn, code: str) -> tuple[str, str, str]:
    """Cible du journal d'audit : la source et son nom affiché."""
    return "source", code, source_names(conn)[code]["name"]


def _source_or_404(conn, code: str) -> dict:
    row = conn.execute(SOURCE_SELECT + " WHERE s.code = %s", (code,)).fetchone()
    if row is None:
        raise ApiError(404, "unknown_source", f"Unknown source '{code}'")
    return row


# --------------------------------------------------------------------------- lecture : statistiques d'une période
def _reference_end(conn, period: Period) -> dt.datetime:
    """Fin de la période, ramenée à la fin des données : une période qui dépasse la dernière mesure (ex. « aujourd'hui » jusqu'à minuit)
    ne rend pas muette toute source."""
    end = data_end(conn)
    return period.end if end is None else min(period.end, end)


def _hours_between(a: dt.datetime, b: dt.datetime) -> int:
    return max(0, round((b - a).total_seconds() / 3600))


def _flow_payload(flow: dict, names: Names) -> dict:
    return {"code": flow["code"], "name": flow["name"], "names": names.of("flow", flow["code"]), "resource": flow["resource"],
            "unit": flow["unit"], "from_entity": flow["from_entity"], "to_entity": flow["to_entity"]}


def _event_payload(r: dict, tz, ref_end: dt.datetime, labels: dict) -> dict:
    detail = r["detail"] or {}
    return {"id": r["event_id"], "flow_code": r["flow_code"], "flow_name": r["flow_name"], "source_code": r["source_code"],
            "source_name": labels[r["source_code"]]["name"], "source_names": labels[r["source_code"]]["names"], "kind": r["kind"], "started_at": local_iso(r["started_at"], tz),
            "ended_at": local_iso(r["ended_at"], tz), "hours": _hours_between(r["started_at"], r["ended_at"] or ref_end),
            "fallback_to": detail.get("fallback_to"), "against": detail.get("against"),
            "gap_pct": detail.get("gap_pct"), "tolerance_pct": detail.get("tolerance_pct")}


EVENT_SELECT = """SELECT e.event_id, f.code AS flow_code, f.name AS flow_name, s.code AS source_code, e.kind,
                         e.started_at, e.ended_at, e.detail
                  FROM flow_source_event e JOIN flow f ON f.flow_id = e.flow_id JOIN flow_source s ON s.source_id = e.source_id"""


def _events(conn, tz, period: Period, ref_end, flow_id: int | None = None, open_only: bool = False) -> list[dict]:
    rows = conn.execute(
        EVENT_SELECT + """ WHERE e.started_at < %(e)s AND COALESCE(e.ended_at, 'infinity'::timestamptz) > %(s)s
                             AND (%(flow)s::int IS NULL OR e.flow_id = %(flow)s) AND (NOT %(open)s OR e.ended_at IS NULL)
                           ORDER BY e.started_at DESC, e.event_id DESC""",
        {"s": period.start, "e": period.end, "flow": flow_id, "open": open_only}).fetchall()
    labels = source_names(conn) if rows else {}
    return [_event_payload(r, tz, ref_end, labels) for r in rows]


def _flow_sources(conn, flow: dict, period: Period, tz, names: Names) -> dict:
    """La réponse de GET /flows/{code}/sources."""
    ref_end = _reference_end(conn, period)
    rows = conn.execute(SOURCE_SELECT + " WHERE s.flow_id = %s ORDER BY s.priority, s.source_id", (flow["flow_id"],)).fetchall()
    ids = [r["source_id"] for r in rows]
    p = {"ids": ids, "flow": flow["flow_id"], "s": period.start, "e": period.end, "ref_end": ref_end}
    values = {r["source_id"]: r for r in conn.execute(
        """SELECT source_id, count(*) AS hours, sum(quantity) AS total FROM flow_source_value
           WHERE source_id = ANY(%(ids)s::int[]) AND ts >= %(s)s AND ts < %(e)s GROUP BY source_id""", p).fetchall()}
    last = {r["source_id"]: r["last"] for r in conn.execute(
        """SELECT source_id, max(ts) AS last FROM flow_source_value WHERE source_id = ANY(%(ids)s::int[]) AND ts < %(ref_end)s GROUP BY source_id""", p).fetchall()}
    # Écart à la référence : sur les heures où la valeur de référence vient d'une AUTRE source (ou d'une mesure directe).
    gaps = {r["source_id"]: r for r in conn.execute(
        """SELECT v.source_id, sum(v.quantity) AS own, sum(m.quantity) AS ref, count(*) AS hours
           FROM flow_source_value v JOIN measurement m ON m.flow_id = %(flow)s AND m.ts = v.ts
           WHERE v.source_id = ANY(%(ids)s::int[]) AND v.ts >= %(s)s AND v.ts < %(e)s AND m.source_id IS DISTINCT FROM v.source_id
           GROUP BY v.source_id""", p).fetchall()}
    reference = conn.execute(
        """SELECT source_id, count(*) AS hours FROM measurement
           WHERE flow_id = %(flow)s AND ts >= %(s)s AND ts < %(e)s GROUP BY source_id""", p).fetchall()
    latest = conn.execute(
        "SELECT source_id FROM measurement WHERE flow_id = %(flow)s AND ts >= %(s)s AND ts < %(e)s ORDER BY ts DESC LIMIT 1", p).fetchone()
    open_events = {r["source_id"] for r in conn.execute(           # événements en cours à la fin de la période (pas ceux d'après, ni déjà finis)
        """SELECT source_id FROM flow_source_event WHERE flow_id = %s AND kind = 'fallback' AND started_at < %s
                  AND (ended_at IS NULL OR ended_at >= %s)""", (flow["flow_id"], ref_end, ref_end)).fetchall()}
    kinds = {r["source_id"]: r["kind"] for r in rows}
    code_of = {r["source_id"]: r["code"] for r in rows}
    ref_hours = {r["source_id"]: r["hours"] for r in reference if r["source_id"] is not None}
    # Parts des HEURES de référence par type de source, comme la carte de chaque source (« % des heures ») ; une mesure directe (sans source) compte comme « capteur ».
    by_kind = {"sensor": 0, "estimate": 0, "manual": 0}
    for r in reference:
        by_kind[kinds.get(r["source_id"], "sensor")] += r["hours"]
    total = sum(by_kind.values())
    shares = {k: v / total if total else 0.0 for k, v in by_kind.items()}
    out, labels = [], source_names(conn)
    for r in rows:
        v, g, sid = values.get(r["source_id"]), gaps.get(r["source_id"]), r["source_id"]
        state = source_state(r["status"], r["stale_after_hours"], last.get(sid), ref_end, sid in open_events)
        out.append({
            "code": r["code"], "kind": r["kind"], **labels[r["code"]],     # `name` / `names` : le nom AFFICHÉ (déduit, ou saisi pour un capteur)
            "custom_name": (r["name_i18n"] or r["name"]) if r["kind"] == "sensor" else None,
            "method": r["method"], "params": r["params"] or {}, "priority": r["priority"], "status": r["status"], "state": state,
            "relayed": sid in open_events,                         # une autre source la remplace (bascule en cours à la fin de la période)
            "valid_from": local_iso(r["valid_from"], tz),
            "valid_to": local_iso(r["valid_to"], tz), "stale_after_hours": r["stale_after_hours"],
            "drift_tolerance_pct": _tolerance_of(r), "origin": r["origin"],
            "sensor": _sensor_payload(r),
            "stats": {"hours": v["hours"] if v else 0, "total": v["total"] if v else 0.0, "reference_hours": ref_hours.get(sid, 0),
                      "gap_pct": (100.0 * (g["own"] - g["ref"]) / g["ref"]) if g and g["ref"] and g["ref"] > 0 else None,
                      "last_ts": local_iso(last.get(sid), tz)}})
    return {"flow": _flow_payload(flow, names), "period": period.meta(),
            "current_reference": code_of.get(latest["source_id"]) if latest else None,
            "reference_shares": shares, "sources": out, "events": _events(conn, tz, period, ref_end, flow["flow_id"])}


def _tolerance_of(r: dict):
    """Écart toléré de la source en % (NUMERIC -> nombre JSON) ; None = défaut (15 %), 0 = contrôle de dérive désactivé."""
    value = r["drift_tolerance_pct"]
    return None if value is None else (int(value) if value == int(value) else float(value))


def _sensor_payload(r: dict) -> dict | None:
    if r["sensor_id"] is None or r["sensor_code"] is None:
        return None
    return {"code": r["sensor_code"], "model": r["sensor_model"], "protocol": r["sensor_protocol"], "status": r["sensor_status"],
            "connection": r["sensor_connection"] or {}, "nature": r["sensor_nature"], "factor": r["sensor_factor"], "rollover": r["sensor_rollover"],
            "max_gap_minutes": r["sensor_max_gap_minutes"]}


def _default_period(conn, site) -> Period:
    end = data_end(conn) or dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    return Period(end - dt.timedelta(days=7), end, site["tz"])


def _one_source(conn, site, names: Names, code: str) -> dict:
    row = _source_or_404(conn, code)
    flow = _flow_or_404(conn, row["flow_code"])
    return next(s for s in _flow_sources(conn, flow, _default_period(conn, site), site["tz"], names)["sources"] if s["code"] == code)


@router.get("/flows/{code}/sources", summary="Sources de valeur d'un flux : état, statistiques de la période, parts de la référence, événements")
def flow_sources(code: str, period: Period = Depends(period_params), conn=Depends(get_conn), site=Depends(get_site),
                 names: Names = Depends(get_names)):
    return _flow_sources(conn, _flow_or_404(conn, code), period, site["tz"], names)


@router.get("/flows/{code}/sources/series", summary="Séries de comparaison : valeur de référence et série de chaque source (heure ou jour local)")
def flow_sources_series(code: str, granularity: str = Query("hour", description="hour | day"), period: Period = Depends(period_params),
                        conn=Depends(get_conn)):
    if granularity not in ("hour", "day"):
        raise HTTPException(422, "`granularity` doit être hour ou day")
    flow = _flow_or_404(conn, code)
    p = {"flow": flow["flow_id"], "s": period.start, "e": period.end, "tz": period.tz.key}
    point = lambda r: {"t": bucket_label(r["b"], granularity, period.tz), "v": r["v"], "hours": r["hours"], "estimated": r["estimated"]}
    # `source` : la source utilisée par l'application (celle qui donne le plus d'heures de la case) ; null = valeur enregistrée directement ou corrigée.
    reference = [{**point(r), "source": r["source"] or None} for r in conn.execute(
        f"""SELECT {bucket_sql(granularity, 'ts')} AS b, sum(quantity) AS v, count(*) AS hours, count(*) FILTER (WHERE quality = 1) AS estimated,
                   mode() WITHIN GROUP (ORDER BY COALESCE((SELECT s.code FROM flow_source s WHERE s.source_id = measurement.source_id), '')) AS source
            FROM measurement WHERE flow_id = %(flow)s AND ts >= %(s)s AND ts < %(e)s GROUP BY 1 ORDER BY 1""", p).fetchall()]
    sources = conn.execute("SELECT source_id, code, status FROM flow_source WHERE flow_id = %s ORDER BY priority, source_id", (flow["flow_id"],)).fetchall()
    points: dict[int, list] = {s["source_id"]: [] for s in sources}
    for r in conn.execute(
            f"""SELECT source_id, {bucket_sql(granularity, 'ts')} AS b, sum(quantity) AS v, count(*) AS hours,
                       count(*) FILTER (WHERE quality = 1) AS estimated FROM flow_source_value
                WHERE source_id = ANY(%(ids)s::int[]) AND ts >= %(s)s AND ts < %(e)s GROUP BY 1, 2 ORDER BY 2""",
            {**p, "ids": list(points)}).fetchall():
        points[r["source_id"]].append(point(r))
    return {"flow": {"code": flow["code"], "unit": flow["unit"]}, "period": period.meta(), "granularity": granularity, "reference": reference,
            "sources": [{"code": s["code"], "points": points[s["source_id"]]} for s in sources if s["status"] != "retired" or points[s["source_id"]]]}


@router.get("/sources/events", summary="Événements de bascule (une source prioritaire n'a plus fourni de valeur) ; open=true : ceux en cours")
def source_events(open: bool = Query(False, description="seulement les événements en cours"),  # noqa: A002
                  period: Period = Depends(period_params), conn=Depends(get_conn), site=Depends(get_site)):
    return _events(conn, site["tz"], period, _reference_end(conn, period), None, open)


@router.get("/sources/{code}/readings", summary="Relevés d'index d'une source manuelle (du plus récent au plus ancien)")
def readings(code: str, conn=Depends(get_conn), site=Depends(get_site)):
    source = _source_or_404(conn, code)
    if source["kind"] != "manual":
        raise ApiError(422, "not_manual", "Readings only exist for manual sources")
    if _is_day_entry(source):
        raise ApiError(422, "not_index_entry", "This manual source takes daily values, not meter index readings")
    return [_reading_payload(r, site["tz"]) for r in conn.execute(
        "SELECT reading_id, ts, index_value FROM flow_source_reading WHERE source_id = %s ORDER BY ts DESC, reading_id DESC",
        (source["source_id"],)).fetchall()]


def _reading_payload(r: dict, tz) -> dict:
    return {"id": r["reading_id"], "ts": local_iso(r["ts"], tz), "index_value": r["index_value"]}


# --------------------------------------------------------------------------- valeur estimée du jour (NOTES_O.md §13.1)
def _is_day_entry(source: dict) -> bool:
    return (source["params"] or {}).get("entry") == "day"


def _day_source_or_error(conn, code: str) -> dict:
    """Source manuelle dont la saisie est une quantité par jour (`params.entry: day`), sinon 404 / 422."""
    source = _source_or_404(conn, code)
    if source["kind"] != "manual":
        raise ApiError(422, "not_manual", "Daily values only exist for manual sources")
    if not _is_day_entry(source):
        raise ApiError(422, "not_day_entry", "This manual source takes meter index readings, not daily values")
    return source


def _day_payload(r: dict) -> dict:
    return {"day": r["day"].isoformat(), "quantity": r["quantity"]}


@router.get("/sources/{code}/days", summary="Quantités saisies par jour local d'une source manuelle `entry: day` (du plus récent au plus ancien)")
def source_days(code: str, conn=Depends(get_conn)):
    source = _day_source_or_error(conn, code)
    return [_day_payload(r) for r in conn.execute(
        "SELECT day, quantity FROM flow_source_day WHERE source_id = %s ORDER BY day DESC", (source["source_id"],)).fetchall()]


def _parse_day(text: str) -> dt.date:
    try:
        if len(text) != 10:
            raise ValueError(text)
        return dt.date.fromisoformat(text)
    except ValueError:
        raise _invalid(f"`day` : une date est attendue (AAAA-MM-JJ, jour local de l'usine), pas '{text[:30]}'") from None


@router.put("/sources/{code}/days/{day}", summary="Saisir ou modifier la quantité estimée d'un jour local (répartie sur les heures du jour ; pas de jour futur)")
def put_source_day(code: str, day: str, body: DayIn, request: Request, user=Depends(require_permission("data.correct")), conn=Depends(get_conn),
                   site=Depends(get_site)):
    source = _day_source_or_error(conn, code)
    flow = _flow_or_404(conn, source["flow_code"])
    the_day = _parse_day(day)
    today = getattr(request.app.state, "clock", utc_now)().astimezone(site["tz"]).date()
    if the_day > today:
        raise _invalid(f"`day` : {the_day.isoformat()} est dans le futur (aujourd'hui : {today.isoformat()}, jour local de l'usine)")
    project = audit.project_code(request, conn)
    before = conn.execute("SELECT quantity FROM flow_source_day WHERE source_id = %s AND day = %s", (source["source_id"], the_day)).fetchone()
    if before is not None and before["quantity"] == body.quantity:
        return _day_payload({"day": the_day, "quantity": body.quantity})                    # rien ne change : rien à recalculer ni à journaliser

    def work():
        conn.execute(
            """INSERT INTO flow_source_day (source_id, day, quantity, created_by) VALUES (%s, %s, %s, %s)
               ON CONFLICT (source_id, day) DO UPDATE SET quantity = EXCLUDED.quantity, updated_at = now()""",
            (source["source_id"], the_day, body.quantity, user["id"] if user else None))
        audit.record(conn, user, "config.source_day_set", project=project, target=_target(conn, code), request=request,
                     details={"flow": flow["code"], "day": the_day, "changes": {"quantity": [None if before is None else before["quantity"], body.quantity]}})
    _write(request, conn, flow, work, manual=code)
    return _day_payload({"day": the_day, "quantity": body.quantity})


@router.delete("/sources/{code}/days/{day}", status_code=204, summary="Retirer la quantité saisie pour un jour local (ses heures n'ont plus de valeur manuelle)")
def delete_source_day(code: str, day: str, request: Request, user=Depends(require_permission("data.correct")), conn=Depends(get_conn)):
    source = _day_source_or_error(conn, code)
    flow = _flow_or_404(conn, source["flow_code"])
    the_day = _parse_day(day)
    before = conn.execute("SELECT quantity FROM flow_source_day WHERE source_id = %s AND day = %s", (source["source_id"], the_day)).fetchone()
    if before is None:
        raise ApiError(404, "unknown_day", f"No value entered for {the_day.isoformat()} on source '{code}'")
    project = audit.project_code(request, conn)

    def work():
        conn.execute("DELETE FROM flow_source_day WHERE source_id = %s AND day = %s", (source["source_id"], the_day))
        audit.record(conn, user, "config.source_day_delete", project=project, target=_target(conn, code), request=request,
                     details={"flow": flow["code"], "day": the_day, "changes": {"quantity": [before["quantity"], None]}})
    _write(request, conn, flow, work, manual=code)


@router.get("/coverage", summary="Taux de couverture : parts mesurée et estimée de la quantité de référence (par ressource aussi)")
def coverage(period: Period = Depends(period_params), conn=Depends(get_conn), names: Names = Depends(get_names)):
    """Une ressource a une unité : les quantités de ressources différentes ne s'additionnent pas. La part globale est donc la moyenne,
    à poids égal, des parts de chaque ressource. Les flux déduits d'un bilan (`mode: computed`) ne sont ni mesurés ni estimés : exclus.
    « Estimée » = qualité 1 ; tout le reste (qualité 0, y compris un flux sans source déclarée) = mesuré."""
    rows = conn.execute(
        """SELECT r.code, r.name, sum(m.quantity) AS q, sum(m.quantity) FILTER (WHERE m.quality = 1) AS est,
                  count(*) AS n, count(*) FILTER (WHERE m.quality = 1) AS est_n
           FROM measurement m JOIN flow f ON f.flow_id = m.flow_id JOIN resource r ON r.code = f.resource_code
           WHERE f.active AND f.measurement_mode <> 'computed' AND m.ts >= %s AND m.ts < %s
           GROUP BY r.code, r.name ORDER BY r.code""", (period.start, period.end)).fetchall()
    by_resource = []
    for r in rows:
        est = share_of(r["est"], r["q"], r["est_n"], r["n"])
        by_resource.append({"resource": r["code"], "name": r["name"], "names": names.of("resource", r["code"]),
                            "measured_share": 1.0 - est, "estimated_share": est})
    est_all = sum(r["estimated_share"] for r in by_resource) / len(by_resource) if by_resource else 0.0
    return {"period": period.meta(), "measured_share": (1.0 - est_all) if by_resource else 0.0, "estimated_share": est_all,
            "by_resource": by_resource}


# =========================================================================== écriture
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SensorIn(_In):
    code: str | None = Field(None, description="si donné : le code de la source (le matériel porte le code de sa source)")
    model: str | None = Field(None, max_length=120)
    protocol: str | None = Field(None, max_length=30)
    status: str | None = Field(None, max_length=20, description="statut du MATÉRIEL : planned | installed | simulated | faulty | removed")
    connection: dict | None = None
    # Réception des lectures d'un capteur réel (NOTES_O.md §15.1) ; null = valeur par défaut (rollover : aucun rebouclage).
    nature: str | None = Field(None, max_length=10, description="`index` (compteur cumulatif, défaut) | `rate` (débit ou puissance instantanés)")
    factor: StrictInt | StrictFloat | None = Field(None, description="multiplicateur > 0 de la valeur de l'heure (défaut 1)")
    rollover: StrictInt | StrictFloat | None = Field(None, description="valeur de rebouclage d'un compteur d'index (> 0), null = aucun")
    max_gap_minutes: StrictInt | None = Field(None, description="écart maximal (minutes, entier >= 1) entre deux lectures ; défaut 15")


class SourceChange(_In):
    """Corps de PUT /sources/{code} : seuls les champs présents changent (`null` explicite vide name, names, valid_from, valid_to)."""
    code: str | None = Field(None, max_length=60)
    kind: str | None = None
    name: str | None = Field(None, max_length=120, description="capteur seulement (facultatif) ; ignoré pour les autres types, dont le nom est déduit")
    names: dict[str, str] | None = None
    method: str | None = None
    params: dict | None = None
    priority: int | None = Field(None, ge=1, le=100000)
    status: str | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    stale_after_hours: int | None = Field(None, ge=1, le=100000)
    drift_tolerance_pct: StrictInt | StrictFloat | None = Field(None, description="écart toléré (%) avant une alerte de dérive : null = défaut (15), 0 = pas de contrôle, sinon 1..100")
    sensor: SensorIn | None = None


class SourceIn(SourceChange):
    """Corps de POST /flows/{code}/sources (= SourceInput du front)."""
    kind: str


class OrderIn(_In):
    codes: list[str] = Field(min_length=1, max_length=200)


class ReadingIn(_In):
    ts: str
    index_value: float = Field(ge=0, allow_inf_nan=False)


class DayIn(_In):
    quantity: float = Field(ge=0, allow_inf_nan=False)


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_")


def _parse_when(text, tz, name: str, errors: list[str], date_only: bool = False):
    if text in (None, ""):
        return None
    try:
        when = parse_time(str(text), tz, name)
    except HTTPException as exc:
        errors.append(f"`{name}` : {exc.detail}")
        return None
    if date_only and when.astimezone(tz).time() != dt.time(0):
        errors.append(f"`{name}` : une date est attendue (AAAA-MM-JJ, fuseau de l'usine)")
        return None
    return when


def _entry_of_row(row: dict) -> dict:
    """Une source de la base, au format d'une entrée `sources:` du fichier d'usine (NOTES_H §5), plus les dates déjà analysées."""
    return {"code": row["code"], "kind": row["kind"], "name": row["name"], "names": row["name_i18n"], "method": row["method"],
            "params": dict(row["params"] or {}), "priority": row["priority"], "status": row["status"], "valid_from": row["valid_from"],
            "valid_to": row["valid_to"], "stale_after_hours": row["stale_after_hours"], "drift_tolerance_pct": _tolerance_of(row),
            "sensor": None if row["sensor_id"] is None else {"model": row["sensor_model"], "protocol": row["sensor_protocol"],
                                                              "status": row["sensor_status"], "connection": dict(row["sensor_connection"] or {}),
                                                              "nature": row["sensor_nature"], "factor": row["sensor_factor"],
                                                              "rollover": row["sensor_rollover"], "max_gap_minutes": row["sensor_max_gap_minutes"]}}


def _merge(entry: dict, body: SourceChange, tz, errors: list[str]) -> dict:
    """`entry` + les champs présents du corps. Les erreurs de forme sont ajoutées à `errors`."""
    out = {**entry, "sensor": None if entry.get("sensor") is None else dict(entry["sensor"])}
    given = body.model_fields_set
    if "code" in given and body.code is not None and entry.get("code") not in (None, body.code):
        errors.append("`code` : le code d'une source ne se change pas")
    if "kind" in given and body.kind != entry.get("kind"):
        if entry.get("kind") is not None:
            errors.append("`kind` : le type d'une source ne se change pas")
        out["kind"] = body.kind
    for key in ("method", "priority", "stale_after_hours"):
        if key in given and getattr(body, key) is not None:
            out[key] = getattr(body, key)
    if "drift_tolerance_pct" in given:                       # null explicite = retour au défaut
        out["drift_tolerance_pct"] = body.drift_tolerance_pct
    if "params" in given and body.params is not None:
        if entry.get("code") is not None and entry.get("kind") == "manual" and (body.params.get("entry") or "index") != (entry["params"].get("entry") or "index"):
            errors.append("`params.entry` : le mode de saisie d'une source manuelle ne se change pas (index cumulé ou quantité par jour)")
        out["params"] = body.params
    if out["kind"] == "sensor" and "name" in given:
        out["name"] = body.name.strip() if body.name and body.name.strip() else None
    if out["kind"] == "sensor" and "names" in given:
        names = {k: v.strip() for k, v in (body.names or {}).items() if isinstance(v, str) and v.strip()}
        bad = [k for k in names if k not in I18N_LANGS]
        if bad:
            errors.append(f"`names` : langue inconnue '{bad[0]}' (attendu : {', '.join(I18N_LANGS)})")
        out["names"] = names or None
        if "name" not in given:
            out["name"] = names.get("en") or next(iter(names.values()), None)
    for key in ("valid_from", "valid_to"):
        if key in given:
            out[key] = _parse_when(getattr(body, key), tz, key, errors, date_only=True)
    if "status" in given and body.status is not None:
        if body.status not in STATUSES:
            errors.append(f"`status` : doit être l'un de {', '.join(STATUSES)}")
        out["status"] = body.status
    if body.sensor is not None:
        s = body.sensor
        if s.code is not None and entry.get("code") is not None and s.code != entry["code"]:
            errors.append("`sensor.code` : le matériel porte le code de la source")
        merged = out["sensor"] or {"model": None, "protocol": None, "status": None, "connection": {}}
        for key in ("model", "protocol", "connection"):
            if key in s.model_fields_set:
                merged[key] = getattr(s, key) if key != "connection" else (s.connection or {})
        for key in SENSOR_SETTINGS:                                  # nature, factor, rollover, max_gap_minutes (null = défaut ; validés dans `_config_errors`)
            if key in s.model_fields_set:
                merged[key] = getattr(s, key)
        if "status" in s.model_fields_set and s.status is not None:
            if s.status not in SENSOR_STATUSES:
                errors.append(f"`sensor.status` : doit être l'un de {', '.join(SENSOR_STATUSES)}")
            elif "status" in given and body.status is not None and SOURCE_STATUS_OF_HARDWARE[s.status] != body.status:
                errors.append("`status` et `sensor.status` se contredisent")
            else:
                merged["status"] = s.status
                out["status"] = SOURCE_STATUS_OF_HARDWARE[s.status]
        out["sensor"] = merged
    return out


def _sync_hardware_status(entry: dict) -> None:
    """Le statut du matériel suit celui de la source (le sens inverse est fait dans `_merge`) : défaut `installed` (ou `simulated`)."""
    sensor = entry.get("sensor")
    if sensor is None:
        return
    if sensor.get("status") is None or SOURCE_STATUS_OF_HARDWARE.get(sensor["status"]) != entry["status"]:
        if entry["status"] == "active":
            sensor["status"] = "simulated" if sensor.get("protocol") == "simulated" else "installed"
        elif entry["status"] in HARDWARE_STATUS_OF_SOURCE:
            sensor["status"] = HARDWARE_STATUS_OF_SOURCE[entry["status"]]


def _iso_date(value, tz) -> str | None:
    return None if value is None else value.astimezone(tz).date().isoformat()


def _yaml_entry(entry: dict, tz) -> dict:
    """Une source au format d'une entrée `sources:` du fichier d'usine (NOTES_H §5) : c'est ce que `value_sources_config_errors` attend."""
    out = {"code": entry.get("code"), "kind": entry.get("kind"), "priority": entry.get("priority"), "stale_after_hours": entry.get("stale_after_hours")}
    if entry.get("drift_tolerance_pct") is not None:
        out["drift_tolerance_pct"] = entry["drift_tolerance_pct"]
    name = entry.get("names") or entry.get("name")
    if name:
        out["name"] = name
    for key in ("valid_from", "valid_to"):
        if entry.get(key) is not None:
            out[key] = _iso_date(entry[key], tz)
    if entry.get("kind") == "sensor":
        s = entry.get("sensor") or {}
        out.update({"protocol": s.get("protocol"), "model": s.get("model"), "connection": s.get("connection") or {},
                    "status": s.get("status") or HARDWARE_STATUS_OF_SOURCE.get(entry.get("status"), "installed")})
        out.update({k: s[k] for k in SENSOR_SETTINGS if s.get(k) is not None})
    else:
        out["status"] = entry.get("status")
        out["params"] = entry.get("params")
        if entry.get("method") is not None:
            out["method"] = entry["method"]
    return out


def _config_errors(conn, flow: dict, entry: dict, tz) -> list[str]:
    """Erreurs de la source `entry` : MÊMES règles que la validation du fichier d'usine (`flowmon.sources.value_sources_config_errors`),
    appliquées à toute l'usine (les autres sources de la base y figurent, pour les codes uniques, les ancres et les cycles) ;
    seules les erreurs que cette source ajoute sont renvoyées."""
    flows: dict[str, dict] = {r["code"]: {"code": r["code"], "from": r["from_entity"], "to": r["to_entity"], "resource": r["resource_code"],
                                           "mode": r["measurement_mode"], "usage": r["usage"], "sources": []}
                              for r in conn.execute("SELECT code, from_entity, to_entity, resource_code, measurement_mode, usage FROM flow").fetchall()}
    for r in conn.execute(SOURCE_SELECT + " ORDER BY s.priority, s.source_id").fetchall():
        if r["code"] != entry.get("_own_code"):
            flows[r["flow_code"]]["sources"].append(_yaml_entry(_entry_of_row(r), tz))
    baseline = _core().value_sources_config_errors({"flows": list(flows.values())})
    flows[flow["code"]]["sources"].append(_yaml_entry(entry, tz))
    errors = list(_core().value_sources_config_errors({"flows": list(flows.values())}))
    for known in baseline:                                         # les défauts déjà présents (autres flux) ne sont pas ceux de cette source
        if known in errors:
            errors.remove(known)
    code = entry.get("code")
    if isinstance(code, str) and conn.execute(          # capteur du raccourci `sensor:` (celui d'une source porte le code de sa source : doublon déjà signalé)
            "SELECT 1 FROM sensor s WHERE s.code = %s AND NOT EXISTS (SELECT 1 FROM flow_source x WHERE x.sensor_id = s.sensor_id)", (code,)).fetchone():
        errors.append(f"source '{code}' : ce code est déjà celui d'un capteur de l'usine")
    if entry.get("kind") == "sensor" and not (entry.get("sensor") or {}).get("protocol"):
        errors.append("capteur : `sensor.protocol` obligatoire")
    if entry.get("kind") == "sensor":                              # mêmes règles que le fichier d'usine (flowmon.config.sensor_settings_errors)
        errors += sensor_settings_errors(entry.get("sensor") or {}, f"source '{code}' : `sensor`" if code else "`sensor`")
    return errors


def _validate(conn, flow: dict, entry: dict, errors: list[str], tz) -> None:
    """Valide l'entrée (`errors` : celles de la forme, déjà trouvées) ; lève 422 `source_invalid` avec la liste complète."""
    errors += _config_errors(conn, flow, entry, tz)
    if errors:
        raise _invalid(*errors)


def _name_forms(name, names) -> set[str]:
    """Toutes les formes de comparaison d'un nom de source (texte simple et traductions) : sans casse ni espaces en début / fin."""
    texts = [name] + list((names or {}).values())
    return {unicodedata.normalize("NFC", t).strip().casefold() for t in texts if isinstance(t, str) and t.strip()}


def _check_name_unique(conn, flow: dict, entry: dict, own_id: int | None = None, before: set[str] | None = None) -> None:
    """Refuse (409 `name_taken`) le nom saisi d'un capteur, déjà porté par un AUTRE capteur non retiré du MÊME flux (toutes langues confondues). Deux flux peuvent avoir
    des sources de même nom. Comme pour les éléments de l'usine, une forme que la source porte déjà (`before`) est acceptée : un doublon hérité du
    fichier ne bloque pas une modification qui ne change pas le nom."""
    wanted = _name_forms(entry.get("name"), entry.get("names")) - (before or set())
    if entry["kind"] != "sensor" or not wanted:
        return
    for r in conn.execute("SELECT source_id, code, name, name_i18n FROM flow_source WHERE flow_id = %s AND kind = 'sensor' AND status <> 'retired'", (flow["flow_id"],)).fetchall():
        if r["source_id"] != own_id and wanted & _name_forms(r["name"], r["name_i18n"]):
            raise ApiError(409, "name_taken", f"name already used by source '{r['code']}' of this flow", extra={"other": r["code"]})


def _recompute(request: Request, conn, flow_codes: list[str], manual: str | None = None) -> None:
    """Rejoue les calculs (estimations, répartition des relevés, valeur de référence, événements) sur toute la plage de données,
    pour les flux touchés (`refresh_all` recalcule aussi les flux dont une estimation lit un flux demandé)."""
    window = conn.execute("SELECT min(ts) AS first, max(ts) AS last FROM measurement").fetchone()
    if window["first"] is None:
        return
    core = _core()
    now = getattr(request.app.state, "clock", utc_now)()
    if manual is not None:
        core.refresh_manual(conn, manual)
    first = core.first_real_hour(conn)                         # rien n'est calculé avant la première donnée réelle de l'usine
    if first is None:
        return
    start = max(window["first"], first)
    if start < window["last"] + HOUR:
        core.refresh_all(conn, start, window["last"] + HOUR, now=now, flow_codes=flow_codes)


def _write(request: Request, conn, flow: dict, work, manual: str | None = None):
    """Exécute l'écriture `work()` puis le recalcul dans UNE transaction : tout ou rien."""
    with conn.transaction():
        result = work()
        _recompute(request, conn, [flow["code"]], manual)
    return result


def _save_sensor(conn, flow: dict, entry: dict, sensor_id: int | None) -> int:
    s = entry["sensor"]
    settings = (s.get("nature") or DEFAULT_SENSOR_NATURE, s.get("factor") if s.get("factor") is not None else DEFAULT_SENSOR_FACTOR, s.get("rollover"),
                s.get("max_gap_minutes") or DEFAULT_SENSOR_MAX_GAP_MINUTES)
    if sensor_id is None:
        return conn.execute(
            """INSERT INTO sensor (code, flow_id, model, protocol, connection, status, nature, factor, rollover, max_gap_minutes)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING sensor_id""",
            (entry["code"], flow["flow_id"], s.get("model"), s["protocol"], Jsonb(s.get("connection") or {}), s["status"], *settings)).fetchone()["sensor_id"]
    conn.execute("""UPDATE sensor SET model = %s, protocol = %s, connection = %s, status = %s, nature = %s, factor = %s, rollover = %s, max_gap_minutes = %s
                    WHERE sensor_id = %s""",
                 (s.get("model"), s["protocol"], Jsonb(s.get("connection") or {}), s["status"], *settings, sensor_id))
    return sensor_id


# Journal d'audit (NOTES_N.md §7.2) : champs d'une source qui entrent dans `details.changes`. JAMAIS `sensor.connection` (adresse, identifiants du capteur).
SOURCE_FIELDS = ("kind", "name", "names", "method", "params", "priority", "status", "valid_from", "valid_to", "stale_after_hours",
                 "drift_tolerance_pct", "sensor_model", "sensor_protocol", "sensor_status", "sensor_nature", "sensor_factor", "sensor_rollover",
                 "sensor_max_gap_minutes")


def _audit_view(entry: dict) -> dict:
    """Copie JSON de l'entrée d'une source, limitée à la liste blanche `SOURCE_FIELDS` (le capteur à plat : modèle, protocole, statut)."""
    sensor = entry.get("sensor") or {}
    flat = {**entry, "sensor_model": sensor.get("model"), "sensor_protocol": sensor.get("protocol"), "sensor_status": sensor.get("status"),
            "sensor_nature": (sensor.get("nature") or DEFAULT_SENSOR_NATURE) if sensor else None,
            "sensor_factor": (sensor.get("factor") if sensor.get("factor") is not None else DEFAULT_SENSOR_FACTOR) if sensor else None,
            "sensor_rollover": sensor.get("rollover"),
            "sensor_max_gap_minutes": (sensor.get("max_gap_minutes") or DEFAULT_SENSOR_MAX_GAP_MINUTES) if sensor else None}
    return audit.jsonable({f: flat.get(f) for f in SOURCE_FIELDS})


def _generate_code(conn, flow: dict, entry: dict) -> str:
    prefix = {"sensor": "cpt", "estimate": "est", "manual": "rel"}.get(entry["kind"], "src")
    base = f"{prefix}_{_slug(entry.get('name') or flow['code'])}"[:50].rstrip("_")
    n, code = 1, base
    while conn.execute("SELECT 1 FROM flow_source WHERE code = %(c)s UNION ALL SELECT 1 FROM sensor WHERE code = %(c)s", {"c": code}).fetchone():
        n += 1
        code = f"{base}_{n}"
    return code


@edit_router.post("/flows/{code}/sources", status_code=201, summary="Créer une source de valeur pour un flux (capteur, estimation ou relevés manuels)")
def create_source(code: str, body: SourceIn, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn),
                  site=Depends(get_site), names: Names = Depends(get_names)):
    flow = _flow_or_404(conn, code)
    project = audit.project_code(request, conn)
    errors: list[str] = []
    entry = _merge({"code": None, "kind": None, "name": None, "names": None, "method": None, "params": {}, "priority": None, "status": "active",
                    "valid_from": None, "valid_to": None, "stale_after_hours": DEFAULT_STALE_HOURS, "drift_tolerance_pct": None,
                    "sensor": None}, body, site["tz"], errors)
    entry["code"] = body.code
    if entry["kind"] == "sensor":
        entry["sensor"] = entry["sensor"] or {"model": None, "protocol": None, "status": None, "connection": {}}
        if body.sensor is not None and body.sensor.code is not None:
            if body.code is not None and body.sensor.code != body.code:
                errors.append("`sensor.code` : le matériel porte le code de la source")
            entry["code"] = body.code or body.sensor.code
    elif body.sensor is not None:
        errors.append("`sensor` : réservé aux sources de type capteur")
    if entry["code"] is None:
        entry["code"] = _generate_code(conn, flow, entry)
    if entry["priority"] is None:
        entry["priority"] = conn.execute("SELECT COALESCE(max(priority), 0) + 1 AS n FROM flow_source WHERE flow_id = %s AND status <> 'retired'",
                                         (flow["flow_id"],)).fetchone()["n"]
    if entry["kind"] == "sensor":
        _sync_hardware_status(entry)
    _validate(conn, flow, entry, errors, site["tz"])
    _check_name_unique(conn, flow, entry)

    def work():
        sensor_id = _save_sensor(conn, flow, entry, None) if entry["kind"] == "sensor" else None
        conn.execute(
            """INSERT INTO flow_source (code, flow_id, kind, name, name_i18n, sensor_id, method, params, priority, status, valid_from, valid_to,
                                        stale_after_hours, drift_tolerance_pct, origin, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'app', %s)""",
            (entry["code"], flow["flow_id"], entry["kind"], entry["name"], Jsonb(entry["names"]) if entry["names"] else None, sensor_id,
             entry["method"] if entry["kind"] == "estimate" else None, Jsonb(entry["params"]), entry["priority"], entry["status"],
             entry["valid_from"], entry["valid_to"], entry["stale_after_hours"], entry["drift_tolerance_pct"], user["id"] if user else None))
        audit.record(conn, user, "config.source_add", project=project, target=_target(conn, entry["code"]), request=request,
                     details={"flow": flow["code"], "changes": audit.added(_audit_view(entry), SOURCE_FIELDS)})
    _write(request, conn, flow, work, manual=entry["code"] if entry["kind"] == "manual" else None)
    return _one_source(conn, site, names, entry["code"])


@edit_router.put("/sources/{code}", summary="Modifier une source (champs absents inchangés ; une source du fichier modifiée ici devient une source de l'application)")
def update_source(code: str, body: SourceChange, request: Request, conn=Depends(get_conn), site=Depends(get_site),
                  names: Names = Depends(get_names), user=Depends(require_permission("config.edit"))):
    row = _source_or_404(conn, code)
    flow = _flow_or_404(conn, row["flow_code"])
    project = audit.project_code(request, conn)
    errors: list[str] = []
    entry = _entry_of_row(row)
    before = _audit_view(entry)                      # copie : la fusion ci-dessous ne doit pas la modifier
    entry = _merge(entry, body, site["tz"], errors)
    entry["_own_code"], entry["_sensor_id"] = code, row["sensor_id"]
    if row["kind"] == "sensor":
        _sync_hardware_status(entry)
    elif body.sensor is not None:
        errors.append("`sensor` : réservé aux sources de type capteur")
    _validate(conn, flow, entry, errors, site["tz"])
    _check_name_unique(conn, flow, entry, row["source_id"], _name_forms(row["name"], row["name_i18n"]))

    def work():
        sensor_id = _save_sensor(conn, flow, entry, row["sensor_id"]) if row["kind"] == "sensor" else None
        conn.execute(
            """UPDATE flow_source SET name = %s, name_i18n = %s, sensor_id = %s, method = %s, params = %s, priority = %s, status = %s,
                      valid_from = %s, valid_to = %s, stale_after_hours = %s, drift_tolerance_pct = %s, origin = 'app', updated_at = now()
                      WHERE source_id = %s""",
            (entry["name"], Jsonb(entry["names"]) if entry["names"] else None, sensor_id, entry["method"] if row["kind"] == "estimate" else None,
             Jsonb(entry["params"]), entry["priority"], entry["status"], entry["valid_from"], entry["valid_to"], entry["stale_after_hours"],
             entry["drift_tolerance_pct"], row["source_id"]))
        if row["kind"] == "sensor" and _reception_changed(row, entry):               # les lectures reçues sont relues avec les nouveaux réglages
            ingest.recompute_sensors(conn, [sensor_id], getattr(request.app.state, "clock", utc_now)())
        if entry["status"] != "active":
            _close_open_events(conn, row["source_id"])
        changes = audit.diff(before, _audit_view(entry), SOURCE_FIELDS)
        if changes:
            audit.record(conn, user, "config.source_edit", project=project, target=_target(conn, code), request=request,
                         details={"flow": flow["code"], "changes": changes})
    _write(request, conn, flow, work, manual=code if row["kind"] == "manual" else None)
    return _one_source(conn, site, names, code)


def _reception_changed(row: dict, entry: dict) -> bool:
    """Les réglages de réception (nature, facteur, rebouclage, écart maximal) du capteur ont-ils changé ? Si oui, ses valeurs horaires sont recalculées."""
    s = entry.get("sensor") or {}
    old = ingest.Settings(row["sensor_nature"] or DEFAULT_SENSOR_NATURE, float(row["sensor_factor"] if row["sensor_factor"] is not None else DEFAULT_SENSOR_FACTOR),
                          None if row["sensor_rollover"] is None else float(row["sensor_rollover"]), row["sensor_max_gap_minutes"] or DEFAULT_SENSOR_MAX_GAP_MINUTES)
    new = ingest.Settings(s.get("nature") or DEFAULT_SENSOR_NATURE, float(s["factor"] if s.get("factor") is not None else DEFAULT_SENSOR_FACTOR),
                          None if s.get("rollover") is None else float(s["rollover"]), s.get("max_gap_minutes") or DEFAULT_SENSOR_MAX_GAP_MINUTES)
    return old != new


def _close_open_events(conn, source_id: int) -> None:
    """Une source retirée, en panne déclarée ou planifiée n'est plus « muette » : son événement de bascule en cours se termine."""
    conn.execute("""UPDATE flow_source_event SET ended_at = COALESCE((SELECT max(ts) + interval '1 hour' FROM measurement), now())
                    WHERE source_id = %s AND ended_at IS NULL""", (source_id,))


@edit_router.delete("/sources/{code}", status_code=204, summary="Retirer une source (statut « retired » ; ses valeurs sont conservées)")
def retire_source(code: str, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    row = _source_or_404(conn, code)
    flow = _flow_or_404(conn, row["flow_code"])
    project = audit.project_code(request, conn)

    def work():
        conn.execute("UPDATE flow_source SET status = 'retired', updated_at = now() WHERE source_id = %s", (row["source_id"],))
        if row["sensor_id"] is not None:
            conn.execute("UPDATE sensor SET status = 'removed' WHERE sensor_id = %s", (row["sensor_id"],))
        _close_open_events(conn, row["source_id"])
        audit.record(conn, user, "config.source_delete", project=project, target=_target(conn, code), request=request,
                     details={"flow": flow["code"], "kind": row["kind"], "changes": {"status": [row["status"], "retired"]}})
    if row["status"] != "retired":
        _write(request, conn, flow, work)


@edit_router.put("/flows/{code}/sources/order", summary="Nouvel ordre de priorité des sources d'un flux (priorités 1..n)")
def order_sources(code: str, body: OrderIn, request: Request, conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names),
                  user=Depends(require_permission("config.edit"))):
    flow = _flow_or_404(conn, code)
    project = audit.project_code(request, conn)
    live = conn.execute("SELECT source_id, code, status FROM flow_source WHERE flow_id = %s AND status <> 'retired' ORDER BY priority, source_id",
                        (flow["flow_id"],)).fetchall()
    by_code = {s["code"]: s for s in live}
    errors = []
    if len(set(body.codes)) != len(body.codes):
        errors.append("`codes` : un code ne doit apparaître qu'une fois")
    errors += [f"`codes` : '{c}' n'est pas une source en service de ce flux" for c in body.codes if c not in by_code]
    errors += [f"`codes` : la source '{s['code']}' manque (toutes les sources actives et planifiées doivent être listées)"
               for s in live if s["status"] in ("active", "planned") and s["code"] not in body.codes]
    if errors:
        raise _invalid(*errors)
    final = body.codes + [s["code"] for s in live if s["code"] not in body.codes]            # les sources en panne non listées suivent

    def work():
        for rank, c in enumerate(final, 1):
            conn.execute("UPDATE flow_source SET priority = %s, updated_at = now() WHERE source_id = %s", (rank, by_code[c]["source_id"]))
        previous = [s["code"] for s in live]
        if previous != final:
            audit.record(conn, user, "config.source_reorder", project=project, target=("flow", flow["code"], None), request=request,
                         details={"flow": flow["code"], "changes": {"order": [previous, final]}})
    _write(request, conn, flow, work)
    return _flow_sources(conn, flow, _default_period(conn, site), site["tz"], names)


@edit_router.post("/sources/{code}/readings", status_code=201, summary="Saisir un relevé d'index (compteur cumulé) d'une source manuelle")
def add_reading(code: str, body: ReadingIn, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn),
                site=Depends(get_site)):
    source = _manual_or_error(conn, code)
    flow = _flow_or_404(conn, source["flow_code"])
    project = audit.project_code(request, conn)
    errors: list[str] = []
    ts = _parse_when(body.ts, site["tz"], "ts", errors)
    if ts is None and not errors:
        errors.append("`ts` : obligatoire")
    if errors:
        raise _invalid(*errors)
    if conn.execute("SELECT 1 FROM flow_source_reading WHERE source_id = %s AND ts = %s", (source["source_id"], ts)).fetchone():
        raise ApiError(422, "reading_exists", "A reading already exists at this instant: delete it first")

    def work():
        row = conn.execute(
            "INSERT INTO flow_source_reading (source_id, ts, index_value, created_by) VALUES (%s, %s, %s, %s) RETURNING reading_id, ts, index_value",
            (source["source_id"], ts, body.index_value, user["id"] if user else None)).fetchone()
        audit.record(conn, user, "config.reading_add", project=project, target=_target(conn, code), request=request,
                     details={"flow": flow["code"], "reading_id": row["reading_id"], "ts": row["ts"], "index_value": row["index_value"]})
        return row
    return _reading_payload(_write(request, conn, flow, work, manual=code), site["tz"])


@edit_router.delete("/sources/{code}/readings/{reading_id}", status_code=204, summary="Supprimer un relevé d'index")
def delete_reading(code: str, reading_id: int, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    source = _manual_or_error(conn, code)
    flow = _flow_or_404(conn, source["flow_code"])
    reading = conn.execute("SELECT ts, index_value FROM flow_source_reading WHERE reading_id = %s AND source_id = %s", (reading_id, source["source_id"])).fetchone()
    if reading is None:
        raise ApiError(404, "unknown_reading", f"Unknown reading {reading_id} for source '{code}'")
    project = audit.project_code(request, conn)

    def work():
        conn.execute("DELETE FROM flow_source_reading WHERE reading_id = %s", (reading_id,))
        audit.record(conn, user, "config.reading_delete", project=project, target=_target(conn, code), request=request,
                     details={"flow": flow["code"], "reading_id": reading_id, "ts": reading["ts"], "index_value": reading["index_value"]})
    _write(request, conn, flow, work, manual=code)


def _manual_or_error(conn, code: str) -> dict:
    source = _source_or_404(conn, code)
    if source["kind"] != "manual":
        raise ApiError(422, "not_manual", "Readings only exist for manual sources")
    if _is_day_entry(source):
        raise ApiError(422, "not_index_entry", "This manual source takes daily values, not meter index readings")
    return source


# =========================================================================== capteurs (Administration > Capteurs)
# Un capteur d'un FLUX est porté par une source de type capteur : ces routes appellent celles des sources (mêmes règles, même journal `config.source_*`).
# Un capteur du NIVEAU d'un stock n'a pas de source : il est écrit ici (origine `app` : le rechargement du fichier d'usine n'y touche plus).
SENSOR_CHOICES = ("installed", "faulty")                   # états qu'on choisit à la main ; « retiré » = DELETE
SENSOR_AUDIT = ("model", "protocol", "status", "nature", "factor", "rollover", "max_gap_minutes")


class SensorPatch(_In):
    """Corps de PUT /sensors/{code} : seuls les champs présents changent (`null` explicite = valeur par défaut pour les réglages de réception)."""
    model: str | None = Field(None, max_length=120)
    protocol: str | None = Field(None, max_length=30)
    status: str | None = Field(None, max_length=20, description="installed | faulty")
    nature: str | None = Field(None, max_length=10, description="capteur de flux seulement : `index` | `rate`")
    factor: StrictInt | StrictFloat | None = Field(None, description="multiplicateur > 0 (défaut 1)")
    rollover: StrictInt | StrictFloat | None = Field(None, description="capteur de flux d'index seulement : valeur de rebouclage (> 0)")
    max_gap_minutes: StrictInt | None = Field(None, description="écart maximal (minutes, entier >= 1, défaut 15) entre la fin d'une heure et la lecture qui la porte")


class SensorCreate(SensorPatch):
    """Corps de POST /sensors : `code` + ce que le capteur mesure (`flow`, OU `entity` [+ `resource`] pour le niveau d'un stock)."""
    code: str = Field(max_length=60)
    flow: str | None = Field(None, description="code du flux mesuré")
    entity: str | None = Field(None, description="code du stock dont le capteur relève le niveau")
    resource: str | None = Field(None, description="ressource du stock (inutile s'il n'en stocke qu'une)")


def _sensor_or_404(conn, code: str) -> dict:
    row = conn.execute("""SELECT sensor_id, code, flow_id, entity_code, resource_code, model, protocol, status, nature, factor, rollover, max_gap_minutes, origin
                          FROM sensor WHERE code = %s""", (code,)).fetchone()
    if row is None:
        raise ApiError(404, "unknown_sensor", f"Unknown sensor '{code}'")
    return row


def _sensor_form_errors(body: SensorPatch, level: bool) -> list[str]:
    """Erreurs de forme communes à l'ajout et à la modification : état, protocole, réglages de réception (mêmes règles que le fichier d'usine)."""
    given, errors = body.model_fields_set, []
    if "status" in given and body.status not in SENSOR_CHOICES:
        errors.append(f"`status` : doit être l'un de {', '.join(SENSOR_CHOICES)}")
    if "protocol" in given and body.protocol not in SENSOR_PROTOCOLS:
        errors.append(f"`protocol` : doit être l'un de {', '.join(sorted(SENSOR_PROTOCOLS))}")
    if level:
        errors += [f"`{k}` : ne s'applique pas au niveau d'un stock (seuls `factor` et `max_gap_minutes` règlent sa réception)" for k in ("nature", "rollover") if k in given]
    errors += sensor_settings_errors({k: getattr(body, k) for k in ("nature", "factor", "rollover", "max_gap_minutes") if k in given}, "capteur")
    return errors


def _sensor_view(row: dict) -> dict:
    return {k: row.get(k) for k in SENSOR_AUDIT}


def _sensor_in(body: SensorPatch, **forced) -> SensorIn:
    given = {k: getattr(body, k) for k in SENSOR_AUDIT if k in body.model_fields_set}
    return SensorIn(**{**given, **forced})


def _one_sensor(request: Request, conn, site, names: Names, code: str) -> dict:
    return next(r for r in sensor_rows(request, conn, site, names) if r["code"] == code)


@edit_router.post("/sensors", status_code=201, summary="Ajouter un capteur : d'un flux, ou du niveau d'un stock")
def create_sensor(body: SensorCreate, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn), site=Depends(get_site),
                  names: Names = Depends(get_names)):
    if (body.flow is None) == (body.entity is None):
        raise _invalid("`flow` ou `entity` : donner l'un des deux (ce que le capteur mesure : un flux, ou le niveau d'un stock)")
    errors = _sensor_form_errors(body, level=body.entity is not None)
    if not SOURCE_CODE_RE.match(body.code):
        errors.append("`code` : lettres, chiffres, '_', '-' et '.' seulement, sans espace")
    if errors:
        raise _invalid(*errors)
    protocol = body.protocol or "other"
    if body.flow is not None:                                       # capteur d'un flux = une source de type capteur
        create_source(body.flow, SourceIn(kind="sensor", code=body.code, sensor=_sensor_in(body, protocol=protocol)), request, user, conn, site, names)
        return _one_sensor(request, conn, site, names, body.code)

    entity = conn.execute("SELECT code, name FROM entity WHERE code = %s AND active", (body.entity,)).fetchone()
    if entity is None:
        raise ApiError(404, "unknown_entity", f"Unknown stock '{body.entity}'")
    stored = storage.stock_resources(conn, entity["code"])
    if not stored:
        raise _invalid(f"`entity` : '{entity['code']}' n'est pas un stock (aucun flux d'entrée d'usage « stockage »)")
    resource = body.resource or (stored[0] if len(stored) == 1 else None)
    if resource is None:
        raise _invalid(f"`resource` : '{entity['code']}' stocke plusieurs ressources ({', '.join(stored)}) : préciser laquelle")
    if resource not in stored:
        raise _invalid(f"`resource` : '{resource}' n'est pas stockée par '{entity['code']}' ({', '.join(stored)})")
    if conn.execute("SELECT 1 FROM sensor WHERE code = %(c)s UNION ALL SELECT 1 FROM flow_source WHERE code = %(c)s", {"c": body.code}).fetchone():
        raise ApiError(409, "code_taken", f"Code '{body.code}' is already used by a sensor or a source", extra={"code": body.code})
    other = conn.execute("SELECT code FROM sensor WHERE entity_code = %s AND resource_code = %s AND status <> 'removed'", (entity["code"], resource)).fetchone()
    if other is not None:
        raise ApiError(409, "stock_has_sensor", f"Stock '{entity['code']}' already has the level sensor '{other['code']}'", extra={"other": other["code"]})
    project = audit.project_code(request, conn)
    row = {"model": body.model, "protocol": protocol, "status": body.status or "installed", "nature": None, "rollover": None,
           "factor": body.factor, "max_gap_minutes": body.max_gap_minutes}

    def work():
        conn.execute(
            """INSERT INTO sensor (code, flow_id, entity_code, resource_code, model, protocol, connection, status, nature, factor, rollover, max_gap_minutes, origin)
               VALUES (%s, NULL, %s, %s, %s, %s, '{}', %s, %s, %s, NULL, %s, 'app')""",
            (body.code, entity["code"], resource, row["model"], protocol, row["status"], DEFAULT_SENSOR_NATURE,
             DEFAULT_SENSOR_FACTOR if body.factor is None else body.factor, body.max_gap_minutes or DEFAULT_SENSOR_MAX_GAP_MINUTES))
        audit.record(conn, user, "config.sensor_add", project=project, target=("sensor", body.code, body.model or body.code), request=request,
                     details={"level": {"entity": entity["code"], "resource": resource}, "changes": audit.added(row, SENSOR_AUDIT)})
    with conn.transaction():
        work()
    return _one_sensor(request, conn, site, names, body.code)


@edit_router.put("/sensors/{code}", summary="Régler un capteur (modèle, protocole, état, réglages de réception) ; champs absents inchangés")
def update_sensor(code: str, body: SensorPatch, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn),
                  site=Depends(get_site), names: Names = Depends(get_names)):
    row = _sensor_or_404(conn, code)
    level = row["flow_id"] is None
    errors = _sensor_form_errors(body, level)
    if errors:
        raise _invalid(*errors)
    if row["status"] == "removed":
        raise ApiError(409, "sensor_removed", f"Sensor '{code}' has been removed")
    source = None if level else conn.execute(
        "SELECT code FROM flow_source WHERE sensor_id = %s AND kind = 'sensor' AND status <> 'retired' ORDER BY priority, source_id LIMIT 1", (row["sensor_id"],)).fetchone()
    if source is not None:                                           # capteur d'un flux : la route de sa source (recalcul des flux, événements, journal)
        update_source(source["code"], SourceChange(sensor=_sensor_in(body)), request, conn, site, names, user)
        return _one_sensor(request, conn, site, names, code)

    merged = {**row, **{k: getattr(body, k) for k in SENSOR_AUDIT if k in body.model_fields_set}}
    if "factor" in body.model_fields_set and body.factor is None:                      # null = valeur par défaut
        merged["factor"] = DEFAULT_SENSOR_FACTOR
    if "max_gap_minutes" in body.model_fields_set and body.max_gap_minutes is None:
        merged["max_gap_minutes"] = DEFAULT_SENSOR_MAX_GAP_MINUTES
    project = audit.project_code(request, conn)
    before = _sensor_view(row)
    changed = ingest.Settings(row["nature"] or DEFAULT_SENSOR_NATURE, float(row["factor"]), None, row["max_gap_minutes"]) \
        != ingest.Settings(row["nature"] or DEFAULT_SENSOR_NATURE, float(merged["factor"]), None, merged["max_gap_minutes"])

    def work():
        conn.execute("""UPDATE sensor SET model = %s, protocol = %s, status = %s, factor = %s, max_gap_minutes = %s, origin = 'app' WHERE sensor_id = %s""",
                     (merged["model"], merged["protocol"], merged["status"], merged["factor"], merged["max_gap_minutes"], row["sensor_id"]))
        if changed:                                                  # les lectures reçues sont relues avec les nouveaux réglages
            ingest.recompute_sensors(conn, [row["sensor_id"]], getattr(request.app.state, "clock", utc_now)())
        changes = audit.diff(before, _sensor_view(merged), SENSOR_AUDIT)
        if changes:
            audit.record(conn, user, "config.sensor_edit", project=project, target=("sensor", code, merged["model"] or code), request=request,
                         details={"changes": changes})
    with conn.transaction():
        work()
    return _one_sensor(request, conn, site, names, code)


@edit_router.delete("/sensors/{code}", status_code=204, summary="Retirer un capteur (statut « retiré » : ses lectures et valeurs sont conservées)")
def remove_sensor(code: str, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn)):
    row = _sensor_or_404(conn, code)
    if row["status"] == "removed":
        return
    source = None if row["flow_id"] is None else conn.execute(
        "SELECT code FROM flow_source WHERE sensor_id = %s AND kind = 'sensor' AND status <> 'retired' ORDER BY priority, source_id LIMIT 1", (row["sensor_id"],)).fetchone()
    if source is not None:
        return retire_source(source["code"], request, conn, user)             # source retirée + matériel retiré + journal `config.source_delete`
    project = audit.project_code(request, conn)
    with conn.transaction():
        conn.execute("UPDATE sensor SET status = 'removed', origin = 'app' WHERE sensor_id = %s", (row["sensor_id"],))
        audit.record(conn, user, "config.sensor_delete", project=project, target=("sensor", code, row["model"] or code), request=request,
                     details={"changes": {"status": [row["status"], "removed"]}})
