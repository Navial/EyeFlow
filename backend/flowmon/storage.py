"""Stocks avec capteur de niveau (citerne de mazout) : remplissages détectés, prix du plein, cohérence niveau / débit.

Ce module ne dépend ni de la simulation ni de l'API : il lit les relevés de niveau (`storage_reading`) et les mesures de
sortie (`measurement`), exactement comme il le fera avec de vrais capteurs.

1. DÉTECTION (`detect_refills`). Pour chaque heure : livré = (niveau fin - niveau début) + sortie mesurée pendant l'heure
   - autres entrées mesurées. Au-dessus du seuil (3 % de la capacité du stock, voir `refill_min`, au-delà du bruit
   du capteur), c'est un remplissage ; des heures consécutives forment un seul remplissage. Il est créé « à chiffrer »
   (`pending`) et la quantité livrée est écrite comme mesure du flux d'entrée du stock (celui dont `mode: computed`).
   La détection n'a lieu que pour un stock qui a un tel flux d'entrée : c'est ce qui dit « ici, une hausse de niveau est
   une livraison ». Un silo rempli par un flux mesuré (le prémousseur) n'est pas concerné.

2. PRIX (`price_refill`, `rebuild_fill_tariffs`). Le prix saisi (par litre) n'est stocké que dans `storage_refill`. Les
   coûts, eux, restent CALCULÉS par les vues existantes : on en dérive deux tarifs ordinaires, jamais édités à la main.
   * `plein_<id>`  portée entité (le stock) : prix MOYEN PONDÉRÉ du stock juste après ce plein, valable jusqu'au plein
     suivant. Il valorise ce que le stock fournit aux équipements (la chaudière) : méthode du coût moyen pondéré.
   * `achat_<id>`  portée flux (la livraison) : le prix payé, pour la facture du site (l'argent sort au moment du plein).
   Un plein non chiffré n'a pas de tarif (coût vide, comme toute heure sans tarif) ; il ne change pas le prix moyen.

3. COHÉRENCE (`consistency`). Sur les heures sans remplissage, la baisse du niveau doit être égale à la sortie mesurée.
   L'écart cumulé révèle un débitmètre qui dérive, une fuite ou un vol.

Les fonctions travaillent avec n'importe quelle connexion psycopg (lignes-tuples ou dictionnaires) et n'ouvrent pas de
transaction : à l'appelant d'en ouvrir une quand plusieurs écritures doivent aller ensemble.
"""
from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

HOUR = dt.timedelta(hours=1)
DEFAULT_REFILL_MIN_FRACTION = 0.03        # hausse minimale d'une heure pour parler de remplissage : 3 % de la capacité
FALLBACK_REFILL_MIN = 1.0                 # sans capacité connue
CONSISTENCY_OK = 0.03                     # écart relatif toléré (3 %)
CONSISTENCY_WARNING = 0.08                # au-delà de 8 % : alerte
CONSISTENCY_MIN_FLOW = 50.0               # volume sorti sous lequel on ne juge pas (bruit)
DERIVED_PREFIXES = ("plein_", "achat_")   # codes des tarifs dérivés, entièrement gérés par ce module


class StorageError(Exception):
    """Opération refusée (remplissage inconnu, prix invalide...)."""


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


# ============================================================================ configuration d'un stock
def refill_flow_id(conn, entity: str, resource: str) -> int | None:
    """Flux d'entrée « livraison » du stock : celui de mode `computed` qui y arrive avec cette ressource."""
    row = _one(conn, """SELECT flow_id FROM flow WHERE to_entity = %s AND resource_code = %s AND active
                        AND measurement_mode = 'computed' ORDER BY flow_id LIMIT 1""", (entity, resource))
    return row["flow_id"] if row else None


def capacity_of(conn, entity: str, resource: str) -> float | None:
    """Capacité du stock : le `max_quantity` de son entrée d'usage « stockage » pour cette ressource (None = non donnée)."""
    row = _one(conn, """SELECT max(max_quantity) AS capacity FROM flow
                        WHERE to_entity = %s AND resource_code = %s AND usage = 'storage' AND active""", (entity, resource))
    return row["capacity"] if row else None


def refill_min(capacity: float | None) -> float:
    """Hausse minimale du niveau, en une heure, pour parler de plein : 3 % de la capacité (valeur fixe en code)."""
    return float(capacity) * DEFAULT_REFILL_MIN_FRACTION if capacity else FALLBACK_REFILL_MIN


def tracked_stocks(conn) -> list[dict]:
    """Stocks qui ont des relevés de niveau ET un flux de livraison : [{entity, resource}]."""
    rows = _q(conn, """SELECT DISTINCT r.entity_code AS entity, r.resource_code AS resource
                       FROM storage_reading r JOIN entity e ON e.code = r.entity_code WHERE e.active ORDER BY 1, 2""")
    return [r for r in rows if refill_flow_id(conn, r["entity"], r["resource"]) is not None]


# ============================================================================ détection
def _outflows(conn, entity: str, resource: str, start, end) -> dict:
    rows = _q(conn, """SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                       WHERE f.from_entity = %s AND f.resource_code = %s AND m.ts >= %s AND m.ts < %s GROUP BY m.ts""",
              (entity, resource, start, end))
    return {r["ts"]: r["q"] for r in rows}


def _other_inflows(conn, entity: str, resource: str, start, end) -> dict:
    rows = _q(conn, """SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                       WHERE f.to_entity = %s AND f.resource_code = %s AND f.measurement_mode <> 'computed'
                         AND m.ts >= %s AND m.ts < %s GROUP BY m.ts""", (entity, resource, start, end))
    return {r["ts"]: r["q"] for r in rows}


def detect_refills(conn, entity: str, resource: str, since: dt.datetime | None = None) -> list[int]:
    """Cherche les remplissages dans les relevés depuis `since` (None = tout) ; retourne les identifiants des NOUVEAUX.

    Idempotente : un remplissage déjà connu (même heure de départ) n'est jamais recréé ni modifié (son prix est conservé).
    """
    flow_id = refill_flow_id(conn, entity, resource)
    if flow_id is None:
        return []
    threshold = refill_min(capacity_of(conn, entity, resource))
    lower = None if since is None else since - HOUR
    rows = _q(conn, """SELECT ts, level FROM storage_reading WHERE entity_code = %s AND resource_code = %s
                       AND (%s::timestamptz IS NULL OR ts >= %s) ORDER BY ts""", (entity, resource, lower, lower))
    if len(rows) < 2:
        return []
    start, end = rows[0]["ts"], rows[-1]["ts"] + HOUR
    outs, ins = _outflows(conn, entity, resource, start, end), _other_inflows(conn, entity, resource, start, end)

    hours = []                                   # heures de remplissage : (ts, livré, niveau avant, niveau après)
    for prev, cur in zip(rows, rows[1:]):
        if cur["ts"] - prev["ts"] != HOUR or (since is not None and cur["ts"] < since):
            continue
        delivered = (cur["level"] - prev["level"]) + outs.get(cur["ts"], 0.0) - ins.get(cur["ts"], 0.0)
        if delivered >= threshold:
            hours.append((cur["ts"], delivered, prev["level"], cur["level"]))

    runs: list[list] = []                        # heures consécutives = un seul remplissage
    for h in hours:
        if runs and h[0] - runs[-1][-1][0] == HOUR:
            runs[-1].append(h)
        else:
            runs.append([h])

    created = []
    for run in runs:
        ts, quantity = run[0][0], sum(h[1] for h in run)
        existing = _one(conn, "SELECT status FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND ts = %s",
                        (entity, resource, ts))
        if existing is None:
            row = _one(conn, """INSERT INTO storage_refill (entity_code, resource_code, ts, quantity, hours, level_before, level_after)
                                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING refill_id""",
                       (entity, resource, ts, quantity, len(run), run[0][2], run[-1][3]))
            created.append(row["refill_id"])
        elif existing["status"] == "dismissed":
            continue                             # « ce n'est pas une livraison » : on ne réécrit rien
        for h in run:                            # la livraison devient la mesure du flux d'entrée (jamais celle d'un vrai capteur)
            _x(conn, """INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, %s, 'computed')
                        ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = 0
                        WHERE measurement.origin = 'computed'""", (h[0], flow_id, h[1]))
    return created


# ============================================================================ prix
def _baseline_price(conn, entity: str, resource: str, ts) -> float | None:
    """Prix en vigueur avant tout plein chiffré : tarif d'entité « normal » (écrit dans le fichier d'usine), moyenne de ses plages."""
    row = _one(conn, """SELECT avg(p.unit_price)::float AS price FROM tariff t JOIN tariff_period p USING (tariff_id)
                        WHERE t.entity_code = %s AND t.resource_code = %s 
                          AND t.origin <> 'delivery' AND t.valid_from <= %s AND (t.valid_to IS NULL OR t.valid_to > %s)
                        GROUP BY t.tariff_id, t.valid_from ORDER BY t.valid_from DESC LIMIT 1""", (entity, resource, ts, ts))
    return row["price"] if row else None


def rebuild_fill_tariffs(conn, entity: str, resource: str) -> int:
    """Recalcule tous les tarifs dérivés d'un stock à partir des prix saisis. Retourne le nombre de pleins valorisés.

    Coût moyen pondéré : après un plein de q unités à p, avec un stock avant plein de s valant m en moyenne,
    la nouvelle moyenne est (s x m + q x p) / (s + q). Sans prix de départ (m inconnu), c'est p.
    """
    flow_id = refill_flow_id(conn, entity, resource)
    _x(conn, "DELETE FROM tariff WHERE entity_code = %s AND resource_code = %s AND code LIKE 'plein\\_%%'", (entity, resource))
    if flow_id is not None:
        _x(conn, "DELETE FROM tariff WHERE flow_id = %s AND code LIKE 'achat\\_%%'", (flow_id,))
    refills = _q(conn, """SELECT * FROM storage_refill WHERE entity_code = %s AND resource_code = %s ORDER BY ts""", (entity, resource))
    average, count = None, 0
    for r in refills:
        if average is None:
            average = _baseline_price(conn, entity, resource, r["ts"])
        if r["status"] != "priced":
            continue                             # sans prix : ne change pas la moyenne et n'a pas de tarif
        price = float(r["unit_price"])
        before = max(0.0, r["level_before"] or 0.0)
        average = price if average is None or before <= 0 else (before * average + r["quantity"] * price) / (before + r["quantity"])
        local = r["ts"].isoformat(timespec="minutes")
        for code, entity_code, fid, unit, valid_to, text in (
            (f"plein_{r['refill_id']}", entity, None, average, None, f"Prix moyen du stock après le plein du {local}"),
            (f"achat_{r['refill_id']}", None, flow_id, price, r["ts"] + HOUR * r["hours"], f"Prix payé pour le plein du {local}"),
        ):
            if code.startswith("achat_") and flow_id is None:
                continue
            row = _one(conn, """INSERT INTO tariff (code, resource_code, entity_code, flow_id, valid_from, valid_to, description, rhythm, origin)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, 'delivery', 'delivery') RETURNING tariff_id""",
                       (code, resource, entity_code, fid, r["ts"], valid_to, text))
            _x(conn, """INSERT INTO tariff_period (tariff_id, period_name, start_hour, end_hour, unit_price)
                        VALUES (%s, 'unique', 0, 24, %s)""", (row["tariff_id"], round(unit, 6)))
        count += 1
    return count


def _refill_or_error(conn, refill_id: int) -> dict:
    row = _one(conn, "SELECT * FROM storage_refill WHERE refill_id = %s", (refill_id,))
    if row is None:
        raise StorageError("unknown_refill")
    return row


def price_refill(conn, refill_id: int, unit_price: float, user_id: int | None = None, *, origin_note: str | None = None) -> dict:
    """Enregistre le prix par unité d'un plein (ou le corrige), puis recalcule les tarifs dérivés du stock."""
    if not isinstance(unit_price, (int, float)) or isinstance(unit_price, bool) or not math.isfinite(unit_price) or unit_price <= 0:
        raise StorageError("invalid_price")
    if unit_price > 1_000_000:
        raise StorageError("invalid_price")
    refill = _refill_or_error(conn, refill_id)
    # origin = 'detected' : un prix saisi par une personne n'est plus un prix fictif d'historique (l'étiquette « fictif » disparaît).
    _x(conn, """UPDATE storage_refill SET status = 'priced', unit_price = %s, priced_by = %s, priced_at = now(), origin = 'detected'
                WHERE refill_id = %s""", (round(float(unit_price), 6), user_id, refill_id))
    rebuild_fill_tariffs(conn, refill["entity_code"], refill["resource_code"])
    return _refill_or_error(conn, refill_id)


def dismiss_refill(conn, refill_id: int, user_id: int | None = None) -> dict:
    """« Ce n'est pas une livraison » (fausse alerte, transfert interne) : plus de question, plus de coût, et la quantité
    livrée détectée est retirée des mesures du flux d'entrée."""
    refill = _refill_or_error(conn, refill_id)
    _x(conn, """UPDATE storage_refill SET status = 'dismissed', unit_price = NULL, priced_by = %s, priced_at = now()
                WHERE refill_id = %s""", (user_id, refill_id))
    flow_id = refill_flow_id(conn, refill["entity_code"], refill["resource_code"])
    if flow_id is not None:
        _x(conn, """DELETE FROM measurement WHERE flow_id = %s AND origin = 'computed' AND ts >= %s AND ts < %s""",
           (flow_id, refill["ts"], refill["ts"] + HOUR * refill["hours"]))
    rebuild_fill_tariffs(conn, refill["entity_code"], refill["resource_code"])
    return _refill_or_error(conn, refill_id)


def list_refills(conn, status: str | None = None, entity: str | None = None, limit: int = 200,
                 refill_id: int | None = None) -> list[dict]:
    return _q(conn, """SELECT r.refill_id, r.entity_code, e.name AS entity_name, r.resource_code, r.ts, r.quantity, r.hours,
                              r.level_before, r.level_after, r.status, r.unit_price::float AS unit_price, r.priced_at,
                              u.display_name AS priced_by, r.origin
                       FROM storage_refill r JOIN entity e ON e.code = r.entity_code LEFT JOIN app_user u ON u.id = r.priced_by
                       WHERE (%(s)s::text IS NULL OR r.status = %(s)s) AND (%(e)s::text IS NULL OR r.entity_code = %(e)s)
                         AND (%(i)s::int IS NULL OR r.refill_id = %(i)s)
                       ORDER BY r.ts DESC LIMIT %(n)s""", {"s": status, "e": entity, "n": limit, "i": refill_id})


# ============================================================================ cohérence niveau / débit
def consistency(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime, tz: ZoneInfo) -> dict:
    """Compare, sur [start, end[, la baisse du niveau relevé à la sortie mesurée (heures sans remplissage seulement).

    `difference` = baisse du niveau - sortie mesurée : positif = le stock a perdu plus que ce que le débitmètre a vu.
    """
    readings = _q(conn, """SELECT ts, level FROM storage_reading WHERE entity_code = %s AND resource_code = %s
                           AND ts >= %s AND ts < %s ORDER BY ts""", (entity, resource, start - HOUR, end))
    outs = _outflows(conn, entity, resource, start, end)
    spans = [(r["ts"], r["ts"] + HOUR * r["hours"]) for r in _q(
        conn, """SELECT ts, hours FROM storage_refill WHERE entity_code = %s AND resource_code = %s
                 AND ts < %s AND ts + hours * interval '1 hour' > %s""", (entity, resource, end, start))]
    days: dict[dt.date, list[float]] = {}
    hours = 0
    for prev, cur in zip(readings, readings[1:]):
        ts = cur["ts"]
        if ts < start or ts - prev["ts"] != HOUR or ts not in outs or any(a <= ts < b for a, b in spans):
            continue
        d = days.setdefault(ts.astimezone(tz).date(), [0.0, 0.0])
        d[0] += prev["level"] - cur["level"]
        d[1] += outs[ts]
        hours += 1
    drop, out = sum(d[0] for d in days.values()), sum(d[1] for d in days.values())
    diff = drop - out
    pct = diff / out if out > 0 else None
    if out < CONSISTENCY_MIN_FLOW or pct is None:
        status = "unknown"
    elif abs(pct) <= CONSISTENCY_OK:
        status = "ok"
    elif abs(pct) <= CONSISTENCY_WARNING:
        status = "warning"
    else:
        status = "alert"
    return {"hours": hours, "level_drop": drop, "flow_out": out, "difference": diff,
            "difference_pct": None if pct is None else pct * 100.0, "status": status,
            "tolerance_pct": CONSISTENCY_OK * 100.0, "alert_pct": CONSISTENCY_WARNING * 100.0,
            "days": [{"date": day.isoformat(), "level_drop": v[0], "flow_out": v[1], "difference": v[0] - v[1]}
                     for day, v in sorted(days.items())]}
