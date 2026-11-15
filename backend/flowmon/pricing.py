"""Gestion des prix : lire où un prix est défini et sa valeur, ajouter des versions datées, tenir des séries de prix.

Un PRIX (une « ligne de prix ») = une ressource, sur une portée (tout le site, un équipement source, ou un flux), revenu ou dépense.
Il se compose de VERSIONS (table `tariff`) : à partir d'une date, selon l'un des cinq rythmes :

  fixed     une valeur datée                         (eau, polystyrène, grille annuelle)
  schedule  une grille horaire (heures pleines / creuses, week-end)
  market    une série de prix x coefficient + supplément (marché day-ahead)
  period    une valeur par période, saisie après coup (indice mensuel, estimée puis confirmée)
  delivery  le prix de chaque livraison (plein de citerne) ; dérivé, géré par flowmon/storage.py

Règles :
  * on ne réécrit jamais le passé : changer un prix = ajouter une version qui commence à une date ; la version précédente (si elle vient
    de l'application) se termine à cette date ; à portée égale la version qui a commencé le plus récemment l'emporte (voir v_flow_cost) ;
  * une version venue du fichier d'usine (`file`) ou dérivée d'une livraison (`delivery`) ne se modifie pas ici : on ajoute la suivante ;
  * une heure sans prix reste un trou (coût vide), jamais zéro.

Ce module ne dépend pas de l'API : les erreurs sont des `PricingError` (code machine, statut HTTP, message anglais).
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
import uuid
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

RHYTHMS = ("fixed", "schedule", "market", "period", "delivery")
WRITABLE = ("fixed", "schedule", "market", "period")           # les rythmes qu'on peut saisir (delivery est dérivé des pleins)
STATUSES = ("estimated", "confirmed")
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
QUANTUM = Decimal("0.000001")
MAX_PRICE = Decimal("1000000")
MAX_VALUES = 5000
HOUR = dt.timedelta(hours=1)


class PricingError(Exception):
    def __init__(self, code: str, status: int = 422, detail: str | None = None):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail or code.replace("_", " ").capitalize()


def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _one(conn, sql, params=None) -> dict | None:
    rows = _q(conn, sql, params)
    return rows[0] if rows else None


def _x(conn, sql, params=None) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


# ============================================================================ validation
def parse_when(value, tz: ZoneInfo, name: str = "valid_from") -> dt.datetime:
    """`AAAA-MM-JJ` (minuit local) ou `AAAA-MM-JJTHH:MM` (heure locale) ; la minute est ramenée à l'heure pleine."""
    if isinstance(value, dt.datetime):
        out = value if value.tzinfo else value.replace(tzinfo=tz)
    else:
        text = str(value or "").strip()
        try:
            out = (dt.datetime.combine(dt.date.fromisoformat(text), dt.time(0), tzinfo=tz) if len(text) == 10
                   else dt.datetime.fromisoformat(text))
        except ValueError:
            raise PricingError("invalid_date", 422, f"`{name}` invalide : attendu AAAA-MM-JJ ou AAAA-MM-JJTHH:MM") from None
        if out.tzinfo is None:
            out = out.replace(tzinfo=tz)
    return out.replace(minute=0, second=0, microsecond=0)


def price_value(value, name: str = "unit_price") -> Decimal:
    try:
        d = Decimal(str(value)).quantize(QUANTUM, rounding=ROUND_HALF_UP)
    except Exception:
        raise PricingError("invalid_price", 422, f"`{name}` doit être un nombre") from None
    if d < 0 or d > MAX_PRICE:
        raise PricingError("invalid_price", 422, f"`{name}` doit être compris entre 0 et {MAX_PRICE}")
    return d


def check_periods(periods) -> list[dict]:
    """Plages horaires d'une grille : jours ISO 1-7, heures [début, fin[, sans chevauchement, couvrant les 168 heures de la semaine."""
    if not isinstance(periods, list) or not periods:
        raise PricingError("invalid_periods", 422, "Une grille horaire contient au moins une plage")
    out, covered, declared = [], set(), 0
    for p in periods:
        name = str((p or {}).get("name") or "").strip()[:40]
        days = (p or {}).get("days") or ALL_DAYS
        hours = (p or {}).get("hours")
        ok_hours = (isinstance(hours, (list, tuple)) and len(hours) == 2 and all(isinstance(h, int) for h in hours)
                    and 0 <= hours[0] < hours[1] <= 24)
        ok_days = isinstance(days, list) and days and all(isinstance(d, int) and 1 <= d <= 7 for d in days)
        if not name or not ok_hours or not ok_days:
            raise PricingError("invalid_periods", 422, "Chaque plage a un nom, des jours (1 = lundi à 7) et des heures [début, fin] avec 0 <= début < fin <= 24")
        for d in days:
            for h in range(hours[0], hours[1]):
                covered.add((d, h))
                declared += 1
        out.append({"name": name, "days": sorted(set(days)), "hours": [hours[0], hours[1]], "unit_price": price_value((p or {}).get("unit_price"))})
    if declared != len(covered):
        raise PricingError("periods_overlap", 422, "Des plages horaires se chevauchent")
    if len(covered) != 168:
        raise PricingError("periods_incomplete", 422, f"Les plages ne couvrent que {len(covered)} des 168 heures de la semaine", )
    return out


def schedule_price_at(periods: list[dict], local: dt.datetime) -> tuple[float, str] | None:
    for p in periods:
        if local.isoweekday() in p["days"] and p["hours"][0] <= local.hour < p["hours"][1]:
            return float(p["unit_price"]), p["name"]
    return None


# ============================================================================ lecture
def _scope(row: dict) -> tuple:
    return (row["resource"], row["entity"], row["flow"], bool(row["is_revenue"]))


def _versions(conn, tz: ZoneInfo, resource: str | None = None, tariff_id: int | None = None) -> list[dict]:
    rows = _q(conn, """
        SELECT t.tariff_id AS id, t.code, t.resource_code AS resource, t.entity_code AS entity, f.code AS flow, t.is_revenue,
               t.rhythm, t.origin, t.status, t.label, t.description, t.valid_from, t.valid_to, t.series_code, t.series_multiplier,
               t.series_adder, s.name AS series_name, t.updated_at, u.display_name AS created_by,
               COALESCE((SELECT json_agg(json_build_object('name', p.period_name, 'days', p.days_of_week, 'hours', json_build_array(p.start_hour, p.end_hour),
                                                           'unit_price', p.unit_price) ORDER BY p.start_hour, p.period_id)
                         FROM tariff_period p WHERE p.tariff_id = t.tariff_id), '[]'::json) AS periods
        FROM tariff t LEFT JOIN flow f ON f.flow_id = t.flow_id LEFT JOIN price_series s ON s.series_code = t.series_code
        LEFT JOIN app_user u ON u.id = t.created_by
        WHERE (%(r)s::text IS NULL OR t.resource_code = %(r)s) AND (%(i)s::int IS NULL OR t.tariff_id = %(i)s)
        ORDER BY t.resource_code, t.valid_from DESC, t.tariff_id DESC""", {"r": resource, "i": tariff_id})
    for v in rows:
        v["periods"] = [{"name": p["name"], "days": sorted(p["days"]), "hours": p["hours"], "unit_price": float(p["unit_price"])} for p in v["periods"]]
        v["series_multiplier"], v["series_adder"] = float(v["series_multiplier"]), float(v["series_adder"])
        v["_tz"] = tz
    return rows


def _covers(v: dict, at: dt.datetime) -> bool:
    return v["valid_from"] <= at and (v["valid_to"] is None or at < v["valid_to"])


def _market_price(conn, v: dict, at: dt.datetime) -> tuple[float | None, dt.datetime | None]:
    row = _one(conn, "SELECT price, ts FROM price_hourly WHERE series_code = %s AND ts <= %s ORDER BY ts DESC LIMIT 1", (v["series_code"], at))
    if row is None:
        return None, None
    return float(row["price"]) * v["series_multiplier"] + v["series_adder"], row["ts"]


def price_of(conn, v: dict, at: dt.datetime, tz: ZoneInfo) -> dict | None:
    """Prix d'une version à l'instant `at` : {unit_price, period_name, price_at} ; None quand elle n'en donne pas (série sans valeur...)."""
    if v["series_code"]:
        price, when = _market_price(conn, v, at)
        return None if price is None else {"unit_price": price, "period_name": "spot", "price_at": when}
    hit = schedule_price_at(v["periods"], at.astimezone(tz))
    return None if hit is None else {"unit_price": hit[0], "period_name": hit[1], "price_at": at}


def _next_period(v: dict, at: dt.datetime, tz: ZoneInfo) -> dict | None:
    """Prochain changement de prix d'une grille horaire (dans la semaine à venir)."""
    now = schedule_price_at(v["periods"], at.astimezone(tz))
    if now is None or len({p["unit_price"] for p in v["periods"]}) < 2:
        return None
    local = at.astimezone(tz).replace(minute=0, second=0, microsecond=0)
    for k in range(1, 24 * 8):
        t = local + dt.timedelta(hours=k)
        if v["valid_to"] is not None and t >= v["valid_to"]:
            return None
        hit = schedule_price_at(v["periods"], t)
        if hit is not None and hit[0] != now[0]:
            return {"at": t, "unit_price": hit[0], "period_name": hit[1]}
    return None


def _public(v: dict, now: dt.datetime, tz: ZoneInfo, current_id: int | None) -> dict:
    from .api.util import local_iso
    return {"id": v["id"], "code": v["code"], "rhythm": v["rhythm"], "origin": v["origin"], "status": v["status"], "label": v["label"],
            "description": v["description"], "valid_from": local_iso(v["valid_from"], tz), "valid_to": local_iso(v["valid_to"], tz) if v["valid_to"] else None,
            "editable": v["origin"] == "app", "current": v["id"] == current_id, "future": v["valid_from"] > now,
            "periods": v["periods"], "unit_price": v["periods"][0]["unit_price"] if v["periods"] and len(v["periods"]) == 1 else None,
            "series": {"code": v["series_code"], "name": v["series_name"]} if v["series_code"] else None,
            "multiplier": v["series_multiplier"] if v["series_code"] else None, "adder": v["series_adder"] if v["series_code"] else None,
            "created_by": v["created_by"], "updated_at": local_iso(v["updated_at"], tz)}


def _line(conn, scope: tuple, versions: list[dict], now: dt.datetime, tz: ZoneInfo, limit: int | None = None) -> dict:
    from .api.util import local_iso
    resource, entity, flow, revenue = scope
    ordered = sorted(versions, key=lambda v: (v["valid_from"], v["id"]), reverse=True)
    current = next((v for v in ordered if _covers(v, now)), None)
    upcoming = sorted((v for v in ordered if v["valid_from"] > now), key=lambda v: v["valid_from"])
    now_price = price_of(conn, current, now, tz) if current else None
    warnings = []
    if current is None:
        warnings.append("no_current_version")
    elif now_price is None:
        warnings.append("no_price_now")
    if current is not None and current["series_code"]:
        _, last = _market_price(conn, current, now)
        if last is not None and now - last > dt.timedelta(hours=48):
            warnings.append("series_stale")
    if current is not None and current["status"] == "estimated":
        warnings.append("estimated")
    nxt = None
    if upcoming:
        nxt = {"at": local_iso(upcoming[0]["valid_from"], tz), "reason": "new_version", "version_id": upcoming[0]["id"],
               "unit_price": (upcoming[0]["periods"][0]["unit_price"] if len(upcoming[0]["periods"]) == 1 else None)}
    elif current is not None and current["valid_to"] is not None:
        nxt = {"at": local_iso(current["valid_to"], tz), "reason": "ends", "version_id": None, "unit_price": None}
        warnings.append("ends")
    elif current is not None and current["rhythm"] == "schedule":
        step = _next_period(current, now, tz)
        if step:
            nxt = {"at": local_iso(step["at"], tz), "reason": "next_period", "version_id": None, "unit_price": step["unit_price"], "period_name": step["period_name"]}
    prices = [p["unit_price"] for p in current["periods"]] if current and current["periods"] else []
    shown = ordered if limit is None else ordered[:limit]
    return {"resource": resource, "entity": entity, "flow": flow, "is_revenue": revenue,
            "derived": all(v["origin"] == "delivery" for v in ordered), "rhythm": current["rhythm"] if current else (ordered[0]["rhythm"] if ordered else None),
            "now": None if now_price is None else {"unit_price": now_price["unit_price"], "period_name": now_price["period_name"],
                                                    "price_at": local_iso(now_price["price_at"], tz)},
            "range": {"min": min(prices), "max": max(prices)} if len(prices) > 1 else None,
            "current_version": None if current is None else current["id"], "origin": current["origin"] if current else None,
            "status": current["status"] if current else None, "next": nxt, "warnings": warnings,
            "versions_total": len(ordered), "versions": [_public(v, now, tz, current["id"] if current else None) for v in shown]}


def lines(conn, tz: ZoneInfo, now: dt.datetime, resource: str | None = None, limit: int | None = None) -> list[dict]:
    groups: dict[tuple, list[dict]] = {}
    for v in _versions(conn, tz, resource):
        groups.setdefault(_scope(v), []).append(v)
    out = [_line(conn, scope, items, now, tz, limit) for scope, items in groups.items()]
    # du plus général au plus précis : site, équipement, flux ; dépenses avant revenus
    out.sort(key=lambda ln: (ln["resource"], ln["flow"] is not None, ln["entity"] is not None, ln["is_revenue"], ln["entity"] or "", ln["flow"] or ""))
    return out


def deliverable(conn) -> dict[str, list[dict]]:
    """Stocks dont les livraisons sont détectées (flux d'entrée calculé) : rythme « par livraison » possible pour leur ressource."""
    rows = _q(conn, """SELECT DISTINCT f.resource_code AS resource, e.code AS entity, e.name AS entity_name,
                              (SELECT count(*) FROM storage_refill r WHERE r.entity_code = e.code AND r.resource_code = f.resource_code AND r.status = 'pending') AS pending
                       FROM flow f JOIN entity e ON e.code = f.to_entity
                       WHERE f.active AND f.measurement_mode = 'computed' ORDER BY 1, 2""")
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["resource"], []).append({"entity": r["entity"], "entity_name": r["entity_name"], "pending": r["pending"]})
    return out


def scope_options(conn, resource: str) -> dict:
    """Où peut s'appliquer un prix de cette ressource : équipements dont sortent des flux, flux précis."""
    flows = _q(conn, """SELECT f.code, f.from_entity, fe.name AS from_name, f.to_entity, te.name AS to_name
                        FROM flow f JOIN entity fe ON fe.code = f.from_entity JOIN entity te ON te.code = f.to_entity
                        WHERE f.resource_code = %s AND f.active AND NOT f.is_loss ORDER BY fe.name, te.name""", (resource,))
    sources, seen = [], set()
    for f in flows:
        if f["from_entity"] not in seen:
            seen.add(f["from_entity"])
            sources.append({"code": f["from_entity"], "name": f["from_name"]})
    return {"entities": sources, "flows": flows}


# ============================================================================ écriture
def _scope_of(conn, body: dict) -> tuple[str, str | None, int | None, str | None, bool]:
    resource = body.get("resource")
    if _one(conn, "SELECT 1 FROM resource WHERE code = %s", (resource,)) is None:
        raise PricingError("unknown_resource", 404, f"Unknown resource '{resource}'")
    entity, flow = body.get("entity") or None, body.get("flow") or None
    if entity and flow:
        raise PricingError("invalid_scope", 422, "`entity` et `flow` sont exclusifs")
    if entity and _one(conn, "SELECT 1 FROM entity WHERE code = %s", (entity,)) is None:
        raise PricingError("unknown_entity", 404, f"Unknown entity '{entity}'")
    flow_id = None
    if flow:
        row = _one(conn, "SELECT flow_id, resource_code FROM flow WHERE code = %s", (flow,))
        if row is None or row["resource_code"] != resource:
            raise PricingError("unknown_flow", 404, f"Unknown flow '{flow}' for resource '{resource}'")
        flow_id = row["flow_id"]
    return resource, entity, flow_id, flow, bool(body.get("is_revenue"))


def _content(conn, body: dict, tz: ZoneInfo) -> dict:
    rhythm = body.get("rhythm")
    if rhythm not in WRITABLE:
        raise PricingError("invalid_rhythm", 422, "`rhythm` doit être fixed, schedule, market ou period (delivery est dérivé des pleins)")
    status = body.get("status") or "confirmed"
    if status not in STATUSES:
        raise PricingError("invalid_status", 422, "`status` doit être estimated ou confirmed")
    valid_from = parse_when(body.get("valid_from"), tz)
    valid_to = parse_when(body.get("valid_to"), tz, "valid_to") if body.get("valid_to") else None
    if valid_to is not None and valid_to <= valid_from:
        raise PricingError("invalid_dates", 422, "`valid_to` doit être postérieure à `valid_from`")
    out = {"rhythm": rhythm, "status": status, "valid_from": valid_from, "valid_to": valid_to, "periods": [], "series": None,
           "multiplier": Decimal(1), "adder": Decimal(0), "label": (str(body.get("label") or "").strip()[:120] or None),
           "description": (str(body.get("description") or "").strip()[:500] or None)}
    if rhythm in ("fixed", "period"):
        out["periods"] = [{"name": "unique", "days": ALL_DAYS, "hours": [0, 24], "unit_price": price_value(body.get("unit_price"))}]
        if rhythm == "period" and valid_to is None:
            raise PricingError("period_needs_end", 422, "Un prix par période a une date de fin")
    elif rhythm == "schedule":
        out["periods"] = check_periods(body.get("periods"))
    else:
        code = body.get("series")
        series = _one(conn, "SELECT series_code, resource_code FROM price_series WHERE series_code = %s", (code,))
        if series is None:
            raise PricingError("unknown_series", 404, f"Unknown price series '{code}'")
        if series["resource_code"] != body.get("resource"):
            raise PricingError("series_resource_mismatch", 422, "La série de prix n'est pas celle de cette ressource")
        out["series"] = code
        out["multiplier"] = price_value(1 if body.get("multiplier") is None else body.get("multiplier"), "multiplier")
        try:
            out["adder"] = Decimal(str(0 if body.get("adder") is None else body.get("adder"))).quantize(QUANTUM)
        except Exception:
            raise PricingError("invalid_price", 422, "`adder` doit être un nombre") from None
    return out


_SAME_LINE = """t.resource_code = %(r)s AND t.entity_code IS NOT DISTINCT FROM %(e)s AND t.flow_id IS NOT DISTINCT FROM %(f)s AND t.is_revenue = %(rev)s"""


def _place(conn, scope: tuple, content: dict, exclude: int | None) -> dt.datetime | None:
    """Range une version dans l'historique : elle se termine là où la suivante commence ; la précédente (saisie dans l'application) se termine ici."""
    resource, entity, flow_id, _flow, revenue = scope
    p = {"r": resource, "e": entity, "f": flow_id, "rev": revenue, "from": content["valid_from"], "x": exclude}
    later = _one(conn, f"SELECT min(valid_from) AS at FROM tariff t WHERE {_SAME_LINE} AND t.valid_from > %(from)s AND (%(x)s::int IS NULL OR t.tariff_id <> %(x)s)", p)["at"]
    valid_to = content["valid_to"]
    if later is not None and (valid_to is None or valid_to > later):
        valid_to = later
    _x(conn, f"""UPDATE tariff t SET valid_to = %(from)s, updated_at = now()
                 WHERE {_SAME_LINE} AND t.origin = 'app' AND t.valid_from < %(from)s AND (t.valid_to IS NULL OR t.valid_to > %(from)s)
                   AND (%(x)s::int IS NULL OR t.tariff_id <> %(x)s)""", p)
    return valid_to


def _write_periods(conn, tariff_id: int, periods: list[dict]) -> None:
    _x(conn, "DELETE FROM tariff_period WHERE tariff_id = %s", (tariff_id,))
    for p in periods:
        _x(conn, """INSERT INTO tariff_period (tariff_id, period_name, days_of_week, start_hour, end_hour, unit_price)
                    VALUES (%s, %s, %s, %s, %s, %s)""", (tariff_id, p["name"], p["days"], p["hours"][0], p["hours"][1], p["unit_price"]))


def create_version(conn, body: dict, tz: ZoneInfo, user_id: int | None) -> int:
    """Ajoute une version de prix (origine « app ») ; la ressource devient valorisée en euros. Retourne l'identifiant."""
    resource, entity, flow_id, flow, revenue = scope = _scope_of(conn, body)
    c = _content(conn, body, tz)
    valid_to = _place(conn, scope, c, None)
    code = f"app_{uuid.uuid4().hex[:8]}"
    row = _one(conn, """INSERT INTO tariff (code, resource_code, entity_code, flow_id, is_revenue, series_code, series_multiplier, series_adder,
                                             valid_from, valid_to, description, label, rhythm, origin, status, created_by)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'app', %s, %s) RETURNING tariff_id""",
               (code, resource, entity, flow_id, revenue, c["series"], c["multiplier"], c["adder"], c["valid_from"], valid_to,
                c["description"], c["label"], c["rhythm"], c["status"], user_id))
    _write_periods(conn, row["tariff_id"], c["periods"])
    _x(conn, "UPDATE resource SET valuation = 'tariff' WHERE code = %s AND valuation IS DISTINCT FROM 'tariff'", (resource,))
    return row["tariff_id"]


def _editable(conn, version_id: int) -> dict:
    row = _one(conn, "SELECT * FROM tariff WHERE tariff_id = %s", (version_id,))
    if row is None:
        raise PricingError("unknown_version", 404, "Unknown price version")
    if row["origin"] != "app":
        raise PricingError("version_not_editable", 409, "Cette version vient du fichier d'usine ou d'une livraison : ajoutez-en une nouvelle à partir d'une date")
    return row


def update_version(conn, version_id: int, body: dict, tz: ZoneInfo) -> None:
    """Corrige une version saisie dans l'application (la ressource et la portée ne changent pas : supprimer et recréer)."""
    row = _editable(conn, version_id)
    flow = _one(conn, "SELECT code FROM flow WHERE flow_id = %s", (row["flow_id"],)) if row["flow_id"] else None
    full = {**body, "resource": row["resource_code"], "entity": row["entity_code"], "flow": flow["code"] if flow else None,
            "is_revenue": row["is_revenue"]}
    scope = _scope_of(conn, full)
    c = _content(conn, full, tz)
    valid_to = _place(conn, scope, c, version_id)
    _x(conn, """UPDATE tariff SET series_code = %s, series_multiplier = %s, series_adder = %s, valid_from = %s, valid_to = %s, description = %s,
                                  label = %s, rhythm = %s, status = %s, updated_at = now() WHERE tariff_id = %s""",
       (c["series"], c["multiplier"], c["adder"], c["valid_from"], valid_to, c["description"], c["label"], c["rhythm"], c["status"], version_id))
    _write_periods(conn, version_id, c["periods"])


def delete_version(conn, version_id: int) -> None:
    """Supprime une version saisie dans l'application ; la précédente reprend sa place (sinon le prix aurait un trou)."""
    row = _editable(conn, version_id)
    _x(conn, f"""UPDATE tariff t SET valid_to = %(to)s, updated_at = now()
                 WHERE {_SAME_LINE} AND t.origin = 'app' AND t.valid_to = %(from)s AND t.tariff_id <> %(x)s""",
       {"r": row["resource_code"], "e": row["entity_code"], "f": row["flow_id"], "rev": row["is_revenue"], "from": row["valid_from"],
        "to": row["valid_to"], "x": version_id})
    _x(conn, "DELETE FROM tariff WHERE tariff_id = %s", (version_id,))


def curve(conn, scope: dict, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> list[dict]:
    """Prix effectif d'une ligne, jour par jour (moyenne, minimum, maximum) : les heures sans prix sont comptées à part."""
    if (end - start) > dt.timedelta(days=400) or end <= start:
        raise PricingError("invalid_period", 422, "La période doit être comprise entre 1 heure et 400 jours")
    flow_id = None
    if scope.get("flow"):
        row = _one(conn, "SELECT flow_id FROM flow WHERE code = %s", (scope["flow"],))
        if row is None:
            raise PricingError("unknown_flow", 404, "Unknown flow")
        flow_id = row["flow_id"]
    rows = _q(conn, """
        WITH h AS (SELECT g AS ts FROM generate_series(%(s)s::timestamptz, %(e)s::timestamptz - interval '1 hour', interval '1 hour') g)
        SELECT (h.ts AT TIME ZONE %(tz)s)::date AS day, avg(p.unit_price) AS avg, min(p.unit_price) AS min, max(p.unit_price) AS max,
               count(p.unit_price) AS priced, count(*) AS hours
        FROM h CROSS JOIN LATERAL (SELECT h.ts AT TIME ZONE %(tz)s AS local_ts) lt
        LEFT JOIN LATERAL (
            SELECT CASE WHEN t.series_code IS NOT NULL THEN ph.price * t.series_multiplier + t.series_adder ELSE tp.unit_price END AS unit_price
            FROM tariff t
            LEFT JOIN tariff_period tp ON tp.tariff_id = t.tariff_id AND EXTRACT(ISODOW FROM lt.local_ts)::smallint = ANY (tp.days_of_week)
                  AND EXTRACT(HOUR FROM lt.local_ts) >= tp.start_hour AND EXTRACT(HOUR FROM lt.local_ts) < tp.end_hour
            LEFT JOIN price_hourly ph ON ph.series_code = t.series_code AND ph.ts = h.ts
            WHERE t.resource_code = %(r)s AND t.entity_code IS NOT DISTINCT FROM %(en)s AND t.flow_id IS NOT DISTINCT FROM %(f)s
              AND t.is_revenue = %(rev)s AND h.ts >= t.valid_from AND (t.valid_to IS NULL OR h.ts < t.valid_to)
              AND (t.series_code IS NOT NULL OR tp.period_id IS NOT NULL)
            ORDER BY t.valid_from DESC LIMIT 1
        ) p ON TRUE
        GROUP BY 1 ORDER BY 1""", {"s": start, "e": end, "tz": tz.key, "r": scope["resource"], "en": scope.get("entity") or None,
                                   "f": flow_id, "rev": bool(scope.get("is_revenue"))})
    return [{"day": r["day"].isoformat(), "avg": None if r["avg"] is None else float(r["avg"]), "min": None if r["min"] is None else float(r["min"]),
             "max": None if r["max"] is None else float(r["max"]), "priced_hours": r["priced"], "hours": r["hours"]} for r in rows]


# ============================================================================ séries de prix
def _slug(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")[:24] or "serie"


def series_list(conn, tz: ZoneInfo, now: dt.datetime) -> list[dict]:
    from .api.util import local_iso
    rows = _q(conn, """
        SELECT s.series_code AS code, s.name, s.resource_code AS resource, s.description, s.origin,
               (SELECT count(*) FROM price_hourly h WHERE h.series_code = s.series_code) AS points,
               (SELECT min(ts) FROM price_hourly h WHERE h.series_code = s.series_code) AS first_at,
               (SELECT max(ts) FROM price_hourly h WHERE h.series_code = s.series_code) AS last_at,
               (SELECT count(*) FROM tariff t WHERE t.series_code = s.series_code) AS used_by
        FROM price_series s ORDER BY s.resource_code, s.name""")
    for r in rows:
        last = _one(conn, "SELECT price, origin FROM price_hourly WHERE series_code = %s ORDER BY ts DESC LIMIT 1", (r["code"],))
        r["last_price"] = float(last["price"]) if last else None
        r["last_origin"] = last["origin"] if last else None
        r["first_at"], r["last_at"] = (local_iso(r["first_at"], tz) if r["first_at"] else None), (local_iso(r["last_at"], tz) if r["last_at"] else None)
        r["stale"] = bool(last) and (r["last_at"] is not None) and (now - dt.datetime.fromisoformat(r["last_at"])) > dt.timedelta(hours=48)
    return rows


def create_series(conn, name: str, resource: str, description: str | None) -> str:
    name = (name or "").strip()
    if not name or len(name) > 120:
        raise PricingError("invalid_name", 422, "Donnez un nom (120 caractères au plus)")
    if _one(conn, "SELECT 1 FROM resource WHERE code = %s", (resource,)) is None:
        raise PricingError("unknown_resource", 404, f"Unknown resource '{resource}'")
    base = f"app_{_slug(name)}"
    code, n = base, 1
    while _one(conn, "SELECT 1 FROM price_series WHERE series_code = %s", (code,)):
        n += 1
        code = f"{base}_{n}"
    _x(conn, "INSERT INTO price_series (series_code, name, resource_code, description, origin) VALUES (%s, %s, %s, %s, 'app')",
       (code, name, resource, (description or "").strip()[:300] or None))
    return code


def _series(conn, code: str) -> dict:
    row = _one(conn, "SELECT * FROM price_series WHERE series_code = %s", (code,))
    if row is None:
        raise PricingError("unknown_series", 404, f"Unknown price series '{code}'")
    return row


def update_series(conn, code: str, name: str | None, description: str | None) -> None:
    row = _series(conn, code)
    if row["origin"] != "app":
        raise PricingError("series_not_editable", 409, "Cette série vient du fichier d'usine")
    new_name = (name if name is not None else row["name"]).strip()
    if not new_name or len(new_name) > 120:
        raise PricingError("invalid_name", 422, "Donnez un nom (120 caractères au plus)")
    _x(conn, "UPDATE price_series SET name = %s, description = %s WHERE series_code = %s",
       (new_name, row["description"] if description is None else (description.strip()[:300] or None), code))


def delete_series(conn, code: str) -> None:
    row = _series(conn, code)
    if row["origin"] != "app":
        raise PricingError("series_not_editable", 409, "Cette série vient du fichier d'usine")
    if _one(conn, "SELECT 1 FROM tariff WHERE series_code = %s LIMIT 1", (code,)):
        raise PricingError("series_in_use", 409, "Cette série sert à un prix : retirez d'abord ce prix")
    _x(conn, "DELETE FROM price_hourly WHERE series_code = %s", (code,))
    _x(conn, "DELETE FROM price_series WHERE series_code = %s", (code,))


def series_values(conn, code: str, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> list[dict]:
    """Valeurs d'une série, jour par jour (moyenne, minimum, maximum, origine de la dernière valeur)."""
    _series(conn, code)
    rows = _q(conn, """SELECT (ts AT TIME ZONE %(tz)s)::date AS day, avg(price) AS avg, min(price) AS min, max(price) AS max, count(*) AS hours,
                              bool_or(origin = 'manual') AS manual
                       FROM price_hourly WHERE series_code = %(c)s AND ts >= %(s)s AND ts < %(e)s GROUP BY 1 ORDER BY 1""",
              {"tz": tz.key, "c": code, "s": start, "e": end})
    return [{"day": r["day"].isoformat(), "avg": float(r["avg"]), "min": float(r["min"]), "max": float(r["max"]), "hours": r["hours"], "manual": r["manual"]}
            for r in rows]


def write_series_values(conn, code: str, granularity: str, values: list[dict], tz: ZoneInfo) -> int:
    """Saisit des prix à la main : `hour` = un prix pour l'heure donnée ; `day` = le même prix pour les 24 heures du jour local."""
    _series(conn, code)
    if granularity not in ("hour", "day"):
        raise PricingError("invalid_granularity", 422, "`granularity` doit être hour ou day")
    if not values or len(values) > MAX_VALUES:
        raise PricingError("invalid_values", 422, f"Entre 1 et {MAX_VALUES} valeurs")
    rows: dict[dt.datetime, Decimal] = {}
    for v in values:
        price = Decimal(str(v.get("price"))).quantize(QUANTUM) if v.get("price") is not None else None
        if price is None:
            raise PricingError("invalid_price", 422, "Chaque valeur a un prix")
        if abs(price) > MAX_PRICE:
            raise PricingError("invalid_price", 422, "Prix hors limites")
        start = parse_when(v.get("t"), tz, "t")
        if granularity == "hour":
            rows[start.astimezone(dt.timezone.utc)] = price
        else:
            day = start.date()
            first = dt.datetime.combine(day, dt.time(0), tzinfo=tz).astimezone(dt.timezone.utc)
            last = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=tz).astimezone(dt.timezone.utc)
            t = first
            while t < last:
                rows[t] = price
                t += HOUR
    for ts, price in rows.items():
        _x(conn, """INSERT INTO price_hourly (series_code, ts, price, origin) VALUES (%s, %s, %s, 'manual')
                    ON CONFLICT (series_code, ts) DO UPDATE SET price = EXCLUDED.price, origin = 'manual'""", (code, ts, price))
    return len(rows)
