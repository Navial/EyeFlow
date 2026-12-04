"""Corrections manuelles d'une valeur horaire (NOTES_N.md §7.4) : lire les heures d'un flux avec leur provenance, corriger, rétablir.

Principe : corriger une heure = écrire `measurement(flux, heure)` avec `origin = 'manual'`, `quality = 0` et `source_id = NULL`. Le résolveur
de sources (`sources.py`, `_resolve_flow`) traite alors la ligne comme une mesure directe et ne l'écrase jamais : il n'est PAS modifié. Les séries
des sources (`flow_source_value`) ne sont jamais touchées. La table `measurement_correction` garde la valeur d'origine, le motif et l'auteur.

Chaque écriture est UNE transaction qui englobe la mesure, la ligne de correction et l'entrée du journal d'audit (`audit.record`) : une entrée
existe si et seulement si le changement est validé. L'agrégat journalier (`measurement_daily`, TimescaleDB) se rafraîchit APRÈS la transaction
(`refresh_daily_window` : `refresh_continuous_aggregate` ne peut pas tourner dans une transaction), sur la seule fenêtre touchée.

Les erreurs métier sont des `ApiError` (code stable + message anglais), jamais une 500 :
unknown_flow 404, computed_flow 422, invalid_quantity 422, reason_required 422, invalid_time 422, hour_not_aligned 422, future_hour 422,
range_too_long 422, unknown_correction 404, not_active 409, compressed_range 409 (tranche TimescaleDB compressée qui refuse la modification).
"""
from __future__ import annotations

import datetime as dt
import logging
import math
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import audit
from .api.auth_deps import ApiError

log = logging.getLogger("flowmon.corrections")

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
MAX_RANGE_DAYS = 31
REASON_MIN, REASON_MAX = 5, 500
STATUSES = ("active", "reverted", "superseded")


# ============================================================================ outils
def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _one(conn, sql, params=None) -> dict | None:
    rows = _q(conn, sql, params)
    return rows[0] if rows else None


def _local(ts: dt.datetime | None, tz: ZoneInfo) -> str | None:
    return None if ts is None else ts.astimezone(tz).isoformat()


def get_flow(conn, code: str) -> dict:
    """Le flux et son unité ; 404 `unknown_flow` s'il n'existe pas."""
    row = _one(conn, """SELECT f.flow_id, f.code, f.name, f.resource_code AS resource, r.unit, f.measurement_mode, f.active
                        FROM flow f JOIN resource r ON r.code = f.resource_code WHERE f.code = %s""", (code,))
    if row is None:
        raise ApiError(404, "unknown_flow", f"Unknown flow '{code}'")
    return row


def is_correctable(flow: dict) -> bool:
    """Un flux `computed` (pertes, livraisons : formules de démonstration) n'a pas de valeur à corriger."""
    return flow["measurement_mode"] != "computed"


def parse_hour(value, tz: ZoneInfo) -> dt.datetime:
    """Début d'heure en UTC. Texte ISO ; sans décalage = heure LOCALE du site. L'instant doit tomber sur un début d'heure DU FUSEAU DU SITE
    (minutes, secondes = 0 à l'heure locale : pour un fuseau à demi-heure, `10:00 +00:00` est refusé s'il vaut `15:30` chez eux)."""
    if isinstance(value, dt.datetime):
        ts = value
    else:
        try:
            ts = dt.datetime.fromisoformat(str(value).strip())
        except ValueError:
            raise ApiError(422, "invalid_time", f"Invalid time '{value}' (expected an ISO 8601 date and time)") from None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=tz)
    local = ts.astimezone(tz)
    if local.minute or local.second or local.microsecond:
        raise ApiError(422, "hour_not_aligned", "The time must be the start of an hour in the factory's time zone")
    return ts.astimezone(UTC)


def check_quantity(value) -> float:
    try:
        quantity = float(value)
    except (TypeError, ValueError):
        raise ApiError(422, "invalid_quantity", "The quantity must be a number") from None
    if not math.isfinite(quantity) or quantity < 0:
        raise ApiError(422, "invalid_quantity", "The quantity must be a finite number, zero or more")
    return quantity


def check_reason(value) -> str:
    reason = (value or "").strip() if isinstance(value, str) else ""
    if len(reason) < REASON_MIN:
        raise ApiError(422, "reason_required", f"A reason of at least {REASON_MIN} characters is required")
    if len(reason) > REASON_MAX:
        raise ApiError(422, "reason_required", f"The reason is too long (at most {REASON_MAX} characters)")
    return reason


def _audit(conn, actor, action, *, project, flow, details, request):
    """Entrée du journal d'audit, dans la transaction de l'appelant (voir audit.py, NOTES_N §7.2)."""
    audit.record(conn, actor, action, project=project, target=("flow", flow["code"], audit.label_of(flow["name"]) or flow["code"]), details=details, request=request)


# ============================================================================ lecture
def list_hours(conn, flow_code: str, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> dict:
    """Une ligne PAR HEURE de [start, end[ (trous compris) avec provenance et correction active ; au plus 31 jours locaux (422 `range_too_long`).

    `start` est ramené au début d'heure UTC précédent. Pas d'euros : aucune donnée financière dans cette vue."""
    flow = get_flow(conn, flow_code)
    start = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    end = end.astimezone(UTC)
    if end <= start:
        raise ApiError(422, "invalid_range", "`from` must be before `to` (`to` is excluded)")
    # 31 jours LOCAUX (addition d'heure « du mur » dans le fuseau : un changement d'heure ne fait pas dépasser la limite).
    if end > (start.astimezone(tz) + dt.timedelta(days=MAX_RANGE_DAYS)).astimezone(UTC):
        raise ApiError(422, "range_too_long", f"The period is limited to {MAX_RANGE_DAYS} days")
    rows = _q(conn, """
        SELECT g.ts, m.quantity, m.quality, m.origin, s.code AS source_code, s.kind AS source_kind,
               c.correction_id, c.original_quantity, c.reason, c.created_at, u.display_name AS created_by_name
        FROM generate_series(%(start)s::timestamptz, %(end)s::timestamptz - interval '1 microsecond', interval '1 hour') AS g(ts)
        LEFT JOIN measurement m ON m.flow_id = %(fid)s AND m.ts = g.ts
        LEFT JOIN flow_source s ON s.source_id = m.source_id
        LEFT JOIN measurement_correction c ON c.flow_id = %(fid)s AND c.ts = g.ts AND c.status = 'active'
        LEFT JOIN app_user u ON u.id = c.created_by
        ORDER BY g.ts""", {"start": start, "end": end, "fid": flow["flow_id"]})
    return {
        "flow": flow_summary(conn, flow),
        "hours": [{
            "t": _local(r["ts"], tz), "quantity": r["quantity"], "quality": r["quality"], "origin": r["origin"],
            "source": None if r["source_code"] is None else {"code": r["source_code"], "kind": r["source_kind"]},
            "correction": None if r["correction_id"] is None else {
                "id": r["correction_id"], "original_quantity": r["original_quantity"], "reason": r["reason"],
                "by": r["created_by_name"], "at": _local(r["created_at"], tz)},
        } for r in rows],
    }


def flow_summary(conn, flow: dict, names=None) -> dict:
    from .api.i18n import Names
    names = names or Names.load(conn)
    return {"code": flow["code"], "name": flow["name"], "names": names.of("flow", flow["code"]), "unit": flow["unit"],
            "resource": flow["resource"], "computed": not is_correctable(flow), "correctable": is_correctable(flow)}


_CORRECTION_SELECT = """
    SELECT c.correction_id, c.ts, c.new_quantity, c.original_quantity, c.original_quality, c.original_origin, c.original_source_id,
           os.code AS original_source, c.reason, c.status, c.created_by, cu.display_name AS created_by_name, c.created_at,
           c.reverted_by, ru.display_name AS reverted_by_name, c.reverted_at,
           f.code AS flow_code, f.name AS flow_name, r.unit
    FROM measurement_correction c
    JOIN flow f ON f.flow_id = c.flow_id JOIN resource r ON r.code = f.resource_code
    LEFT JOIN flow_source os ON os.source_id = c.original_source_id
    LEFT JOIN app_user cu ON cu.id = c.created_by
    LEFT JOIN app_user ru ON ru.id = c.reverted_by"""


def _shape(row: dict, tz: ZoneInfo, names) -> dict:
    return {
        "id": row["correction_id"],
        "flow": {"code": row["flow_code"], "name": row["flow_name"], "names": names.of("flow", row["flow_code"]), "unit": row["unit"]},
        "t": _local(row["ts"], tz), "new_quantity": row["new_quantity"], "original_quantity": row["original_quantity"],
        "original_quality": row["original_quality"], "original_origin": row["original_origin"], "original_source": row["original_source"],
        "reason": row["reason"], "status": row["status"],
        "created_by": None if row["created_by"] is None else {"id": row["created_by"], "name": row["created_by_name"]},
        "created_at": _local(row["created_at"], tz),
        "reverted_by": None if row["reverted_by"] is None else {"id": row["reverted_by"], "name": row["reverted_by_name"]},
        "reverted_at": _local(row["reverted_at"], tz),
    }


def get_correction(conn, correction_id: int, tz: ZoneInfo, names=None) -> dict | None:
    from .api.i18n import Names
    row = _one(conn, _CORRECTION_SELECT + " WHERE c.correction_id = %s", (correction_id,))
    return None if row is None else _shape(row, tz, names or Names.load(conn))


def list_corrections(conn, tz: ZoneInfo, *, flow_code: str | None = None, start: dt.datetime | None = None, end: dt.datetime | None = None,
                     status: str | None = None, limit: int = 500) -> list[dict]:
    """Historique des corrections (le plus récent d'abord). `start` / `end` filtrent l'HEURE corrigée ([start, end[)."""
    from .api.i18n import Names
    if status is not None and status not in STATUSES:
        raise ApiError(422, "invalid_status", f"`status` must be one of: {', '.join(STATUSES)}")
    where, params = [], {"limit": limit}
    if flow_code:
        where.append("f.code = %(flow)s")
        params["flow"] = flow_code
    if start is not None:
        where.append("c.ts >= %(start)s")
        params["start"] = start
    if end is not None:
        where.append("c.ts < %(end)s")
        params["end"] = end
    if status:
        where.append("c.status = %(status)s")
        params["status"] = status
    sql = _CORRECTION_SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY c.created_at DESC, c.correction_id DESC LIMIT %(limit)s"
    names = Names.load(conn)
    return [_shape(r, tz, names) for r in _q(conn, sql, params)]


# ============================================================================ écriture
def _is_compressed_error(exc: psycopg.Error) -> bool:
    """TimescaleDB refuse UPDATE / DELETE / INSERT (avec contrainte unique) sur une tranche compressée : `feature_not_supported` (0A000)
    dont le message parle de compression (« ... as it is compressed » ; « ... compressed chunk ... »)."""
    return isinstance(exc, psycopg.errors.FeatureNotSupported) and "compress" in str(exc).lower()


def _compressed(exc: psycopg.Error) -> ApiError:
    return ApiError(409, "compressed_range", "This hour lies in a compressed (archived) period and cannot be modified with this TimescaleDB version")


def _current(conn, flow_id: int, ts: dt.datetime) -> dict | None:
    return _one(conn, "SELECT quantity, quality, origin, source_id FROM measurement WHERE flow_id = %s AND ts = %s", (flow_id, ts))


def _write_measurement(conn, flow_id: int, ts, quantity: float, quality: int, origin: str) -> None:
    """Mesure DIRECTE (`source_id` NULL) : le résolveur ne l'écrasera pas."""
    conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, quality, origin, source_id) VALUES (%s, %s, %s, %s, %s, NULL)
                    ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = EXCLUDED.quality,
                        origin = EXCLUDED.origin, source_id = NULL""", (ts, flow_id, quantity, quality, origin))


def correct(conn, actor: dict | None, flow_code: str, t, quantity, reason, tz: ZoneInfo, *, project: str | None = None, request=None,
            now: dt.datetime | None = None) -> dict:
    """Corrige la valeur de l'heure `t` du flux ; retourne `{"correction": {...}, "window": (début, fin)}` (fenêtre UTC à rafraîchir dans l'agrégat).

    Ordre des contrôles : flux inconnu, flux calculé, quantité, motif, heure (format, alignement, heure terminée). Une seule transaction :
    ligne de correction, mesure, journal. Corriger une heure déjà corrigée : l'ancienne passe `superseded`, la nouvelle garde la valeur
    D'ORIGINE initiale (jamais la valeur déjà corrigée)."""
    flow = get_flow(conn, flow_code)
    if not is_correctable(flow):
        raise ApiError(422, "computed_flow", "This flow is computed (a balance formula): its values cannot be corrected")
    quantity = check_quantity(quantity)
    reason = check_reason(reason)
    ts = parse_hour(t, tz)
    now = now or dt.datetime.now(UTC)
    if ts + HOUR > now:
        raise ApiError(422, "future_hour", "The hour is not over yet: only a completed hour can be corrected")
    try:
        with conn.transaction():
            conn.execute("SELECT 1 FROM flow WHERE flow_id = %s FOR NO KEY UPDATE", (flow["flow_id"],))    # sérialise les corrections d'un même flux
            previous = _one(conn, "SELECT * FROM measurement_correction WHERE flow_id = %s AND ts = %s AND status = 'active' FOR UPDATE",
                            (flow["flow_id"], ts))
            current = _current(conn, flow["flow_id"], ts)
            if previous is not None:
                origin = {k: previous[k] for k in ("original_quantity", "original_quality", "original_origin", "original_source_id")}
                conn.execute("UPDATE measurement_correction SET status = 'superseded' WHERE correction_id = %s", (previous["correction_id"],))
            elif current is not None:
                origin = {"original_quantity": current["quantity"], "original_quality": current["quality"],
                          "original_origin": current["origin"], "original_source_id": current["source_id"]}
            else:
                origin = {"original_quantity": None, "original_quality": None, "original_origin": None, "original_source_id": None}
            user_id = actor["id"] if actor else None
            new_id = _one(conn,
                """INSERT INTO measurement_correction (flow_id, ts, new_quantity, original_quantity, original_quality, original_origin,
                                                       original_source_id, reason, created_by)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING correction_id""",
                (flow["flow_id"], ts, quantity, origin["original_quantity"], origin["original_quality"], origin["original_origin"],
                 origin["original_source_id"], reason, user_id))["correction_id"]
            _write_measurement(conn, flow["flow_id"], ts, quantity, 0, "manual")
            before = None if current is None else current["quantity"]
            _audit(conn, actor, "data.correct", project=project, flow=flow, request=request,
                   details={"changes": {"quantity": [before, quantity]}, "hour": _local(ts, tz), "reason": reason, "correction_id": new_id})
    except psycopg.Error as exc:
        if _is_compressed_error(exc):
            raise _compressed(exc) from None
        raise
    return {"correction": get_correction(conn, new_id, tz), "window": (ts, ts + HOUR)}


def restore(conn, actor: dict | None, correction_id: int, tz: ZoneInfo, *, project: str | None = None, request=None) -> dict:
    """Rétablit l'état d'origine de l'heure corrigée (statut -> `reverted`) ; retourne `{"correction": {...}, "window": (début, fin)}`.

    * la ligne d'origine avait une source : on supprime la ligne puis `sources.refresh_all` sur l'heure la reconstruit (valeur de la source) ;
    * mesure directe : on réécrit `original_quantity / quality / origin` ;
    * l'heure était un trou : on supprime la ligne (et on rejoue le résolveur si le flux a des sources : il peut avoir une valeur, désormais).
    409 `not_active` si la correction est déjà annulée ou remplacée."""
    from . import sources
    row = _one(conn, "SELECT flow_id, status FROM measurement_correction WHERE correction_id = %s", (correction_id,))
    if row is None:
        raise ApiError(404, "unknown_correction", f"Unknown correction {correction_id}")
    flow = _one(conn, """SELECT f.flow_id, f.code, f.name, f.resource_code AS resource, r.unit, f.measurement_mode, f.active
                         FROM flow f JOIN resource r ON r.code = f.resource_code WHERE f.flow_id = %s""", (row["flow_id"],))
    try:
        with conn.transaction():
            conn.execute("SELECT 1 FROM flow WHERE flow_id = %s FOR NO KEY UPDATE", (flow["flow_id"],))
            c = _one(conn, "SELECT * FROM measurement_correction WHERE correction_id = %s FOR UPDATE", (correction_id,))
            if c["status"] != "active":
                raise ApiError(409, "not_active", "This correction is no longer active (already reverted or replaced by a newer one)")
            ts = c["ts"]
            current = _current(conn, flow["flow_id"], ts)
            has_sources = _one(conn, "SELECT 1 AS x FROM flow_source WHERE flow_id = %s AND status <> 'retired' LIMIT 1", (flow["flow_id"],)) is not None
            if c["original_source_id"] is not None:
                conn.execute("DELETE FROM measurement WHERE flow_id = %s AND ts = %s", (flow["flow_id"], ts))
                sources.refresh_all(conn, ts, ts + HOUR, flow_codes=[flow["code"]])
            elif c["original_quantity"] is not None:
                _write_measurement(conn, flow["flow_id"], ts, c["original_quantity"], c["original_quality"] or 0, c["original_origin"] or "sensor")
            else:
                conn.execute("DELETE FROM measurement WHERE flow_id = %s AND ts = %s", (flow["flow_id"], ts))
                if has_sources:
                    sources.refresh_all(conn, ts, ts + HOUR, flow_codes=[flow["code"]])
            after = _current(conn, flow["flow_id"], ts)
            conn.execute("UPDATE measurement_correction SET status = 'reverted', reverted_by = %s, reverted_at = now() WHERE correction_id = %s",
                         (actor["id"] if actor else None, correction_id))
            _audit(conn, actor, "data.restore", project=project, flow=flow, request=request,
                   details={"changes": {"quantity": [None if current is None else current["quantity"], None if after is None else after["quantity"]]},
                            "hour": _local(ts, tz), "reason": c["reason"], "correction_id": correction_id})
    except psycopg.Error as exc:
        if _is_compressed_error(exc):
            raise _compressed(exc) from None
        raise
    return {"correction": get_correction(conn, correction_id, tz), "window": (ts, ts + HOUR)}


# ============================================================================ agrégat journalier
def refresh_daily_window(conn, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> bool:
    """Rafraîchit l'agrégat continu `measurement_daily` sur les JOURS LOCAUX qui contiennent [start, end[ (et non tout l'historique, comme
    `simulator.refresh_daily_aggregate`). TimescaleDB seulement : sans lui `measurement_daily` est une vue ordinaire, rien à faire.

    À appeler APRÈS la transaction, connexion hors transaction (`refresh_continuous_aggregate` l'interdit) : sinon elle ne fait rien.
    Retourne True si un rafraîchissement a eu lieu. Un échec est journalisé sans faire échouer l'appel (la correction est déjà validée :
    la politique horaire de l'agrégat rattrape)."""
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        log.warning("agrégat journalier non rafraîchi : la connexion est dans une transaction")
        return False
    first = start.astimezone(tz).date()
    last = (end.astimezone(tz) - dt.timedelta(microseconds=1)).date()
    begin = dt.datetime.combine(first, dt.time(0), tzinfo=tz).astimezone(UTC)
    finish = dt.datetime.combine(last + dt.timedelta(days=1), dt.time(0), tzinfo=tz).astimezone(UTC)
    try:
        if _one(conn, "SELECT 1 AS x FROM pg_extension WHERE extname = 'timescaledb'") is None:
            return False
        if _one(conn, "SELECT 1 AS x FROM timescaledb_information.continuous_aggregates WHERE view_name = 'measurement_daily' "
                      "AND view_schema = current_schema()") is None:
            return False
        conn.execute("CALL refresh_continuous_aggregate('measurement_daily', %s, %s)", (begin, finish))
        return True
    except psycopg.Error:
        log.exception("rafraîchissement de l'agrégat journalier impossible")
        return False
