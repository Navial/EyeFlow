"""Simulation du capteur de niveau d'une citerne (POC uniquement : disparaît quand le vrai capteur est branché).

Le débit de sortie (citerne -> chaudière) est déjà simulé par simulator.py et écrit en base. Ce module en déduit,
heure après heure, ce qu'un capteur de niveau relèverait :

* la citerne se vide de ce que consomme la chaudière (plus `meter_bias` : le débitmètre lit un peu trop bas, c'est ce
  que le contrôle de cohérence doit révéler) ;
* un camion la remplit un jour ouvré à `refill_hour` quand le niveau est passé sous `refill_below` (ou en urgence sous
  `emergency_below`), jusqu'à une fraction aléatoire de la capacité ;
* le relevé porte un bruit de capteur (`reading_noise`, fraction de la capacité).

Tout est déterministe : le tirage d'une heure ne dépend que de (graine, citerne, horodatage). L'état de la citerne se
reprend à partir du dernier relevé en base (le bruit de CE relevé, connu, est retiré pour retrouver le vrai niveau), si
bien qu'une simulation faite en un coup ou heure par heure donne les mêmes relevés.

Les relevés sont ensuite lus par flowmon/storage.py comme s'ils venaient d'un vrai capteur : les remplissages sont DÉTECTÉS
(rien n'est « annoncé » par le simulateur). Pour l'historique seulement, les pleins de plus de `history_days` jours reçoivent
un prix fictif (saisonnier + bruit) ; les plus récents restent à chiffrer, comme en exploitation.
"""
from __future__ import annotations

import datetime as dt
import math
import random
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

from . import storage

HOUR = dt.timedelta(hours=1)
DEFAULT_TANK = {
    "refill_below": 2500.0,               # niveau sous lequel on commande un plein (unité de la ressource)
    "emergency_below_fraction": 0.05,     # sous cette part de la capacité, livraison d'urgence tous les jours
    "refill_hour": 8,                     # heure locale de livraison
    "refill_fraction": [0.62, 0.80],      # niveau après plein, en fraction de la capacité (tirage dans l'intervalle)
    "reading_noise": 0.003,               # écart-type du bruit du capteur, en fraction de la capacité
    "meter_bias": 0.015,                  # le débitmètre de sortie lit 1,5 % de moins que la consommation réelle
    "history_days": 14,                   # pleins plus anciens : prix fictif d'historique ; plus récents : à chiffrer
    "price_base": 0.92,                   # prix fictif de l'historique, par unité
    "price_seasonal": 0.08,               # variation saisonnière relative (plus cher en hiver)
    "price_noise": 0.03,                  # variation relative d'un plein à l'autre
}


def tank_params(sim: dict, entity: str) -> dict | None:
    """Paramètres de simulation de la citerne `entity` (None = pas de modèle : un vrai capteur l'alimentera)."""
    raw = (sim.get("tanks") or {}).get(entity)
    if raw is None:
        return None
    params = {**DEFAULT_TANK, **(raw or {})}
    lo, hi = params["refill_fraction"]
    if not (0 < lo <= hi <= 1):
        raise ValueError(f"tanks.{entity}.refill_fraction doit être un intervalle dans ]0 ; 1]")
    return params


def reading_noise(seed, entity: str, ts: dt.datetime, capacity: float, params: dict) -> float:
    """Bruit du capteur à l'heure `ts` : fonction pure (graine, citerne, heure), donc retirable d'un relevé connu."""
    return random.Random(f"{seed}|tank-noise|{entity}|{ts.isoformat()}").gauss(0.0, params["reading_noise"] * capacity)


def history_price(seed, entity: str, ts: dt.datetime, params: dict) -> float:
    """Prix fictif (€/L) d'un plein d'historique : niveau de base, saisonnalité (pic mi-janvier) et bruit."""
    doy = ts.timetuple().tm_yday
    seasonal = 1.0 + params["price_seasonal"] * math.cos(2 * math.pi * (doy - 15) / 365.0)
    noise = random.Random(f"{seed}|tank-price|{entity}|{ts.isoformat()}").gauss(1.0, params["price_noise"])
    return round(params["price_base"] * seasonal * max(0.5, noise), 4)


def simulate_levels(*, seed, entity: str, params: dict, capacity: float, tz: ZoneInfo, level: float,
                    hours: list[tuple[dt.datetime, float]]) -> list[tuple[dt.datetime, float]]:
    """Fonction pure : [(heure, sortie mesurée)] + niveau initial (VRAI, sans bruit) -> [(heure, niveau relevé fin d'heure)]."""
    lo, hi = params["refill_fraction"]
    out = []
    for ts, measured in hours:
        local = ts.astimezone(tz)
        consumption = measured * (1.0 + params["meter_bias"])
        delivery = 0.0
        routine = local.hour == params["refill_hour"] and local.weekday() < 5 and level <= params["refill_below"]
        urgent = level - consumption < params["emergency_below_fraction"] * capacity
        if routine or urgent:
            target = capacity * random.Random(f"{seed}|tank|{entity}|{ts.isoformat()}").uniform(lo, hi)
            delivery = max(0.0, target - level)
        level = min(capacity, max(0.0, level + delivery - consumption))
        out.append((ts, level))
    return out


def advance_tanks(conn, cfg: dict, sim: dict, *, reset_from: dt.datetime | None = None) -> dict:
    """Complète les relevés de chaque citerne simulée jusqu'à la dernière sortie mesurée, puis détecte et chiffre (historique).

    * `reset_from` : efface d'abord relevés, remplissages et mesures de livraison à partir de cet instant (rejeu de
      `flowmon simulate`) ; sinon on reprend après le dernier relevé.
    * Sans relevé en base, le départ est la moitié de la capacité (valeur fixe) à la première sortie mesurée (base créée avant la
      citerne instrumentée : l'historique du niveau se reconstitue d'un coup).
    Retourne {citerne: {"readings": n, "refills": [ids détectés], "auto_priced": n}}. À appeler dans une transaction.
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    seed = sim.get("seed", 42)
    report = {}
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT to_entity AS code, max(max_quantity) AS capacity FROM flow
                       WHERE usage = 'storage' AND active GROUP BY to_entity ORDER BY to_entity""")
        stocks = cur.fetchall()
    for stock in stocks:
        code = stock["code"]
        params = tank_params(sim, code)
        capacity = stock["capacity"]
        if params is None or not capacity:
            continue
        capacity = float(capacity)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT DISTINCT f.resource_code FROM flow f WHERE f.from_entity = %s AND f.active ORDER BY 1""", (code,))
            resources = [r["resource_code"] for r in cur.fetchall()]
        if len(resources) != 1:
            continue
        resource = resources[0]
        if storage.refill_flow_id(conn, code, resource) is None:
            continue                          # pas de flux de livraison : pas de détection possible
        if reset_from is not None:
            _reset(conn, code, resource, reset_from)
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT ts, level FROM storage_reading WHERE entity_code = %s AND resource_code = %s
                           ORDER BY ts DESC LIMIT 1""", (code, resource))
            last = cur.fetchone()
            first_ts = None if last is None else last["ts"] + HOUR
            cur.execute("""SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                           WHERE f.from_entity = %s AND f.resource_code = %s AND (%s::timestamptz IS NULL OR m.ts >= %s)
                           GROUP BY m.ts ORDER BY m.ts""", (code, resource, first_ts, first_ts))
            hours = [(r["ts"], r["q"]) for r in cur.fetchall()]
        if not hours:
            report[code] = {"readings": 0, "refills": [], "auto_priced": 0}
            continue
        if last is None:
            level = capacity / 2
        else:
            level = max(0.0, last["level"] - reading_noise(seed, code, last["ts"], capacity, params))
        levels = simulate_levels(seed=seed, entity=code, params=params, capacity=capacity, tz=tz, level=level, hours=hours)
        rows = [(code, resource, ts, round(max(0.0, lv + reading_noise(seed, code, ts, capacity, params)), 3))
                for ts, lv in levels]
        with conn.cursor() as cur:
            cur.executemany("""INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin)
                               VALUES (%s, %s, %s, %s, 'simulated')
                               ON CONFLICT (entity_code, resource_code, ts)
                               DO UPDATE SET level = EXCLUDED.level, origin = EXCLUDED.origin""", rows)
        created = storage.detect_refills(conn, code, resource, since=hours[0][0])
        priced = _price_history(conn, seed, code, resource, params, created, data_end=hours[-1][0] + HOUR)
        storage.rebuild_fill_tariffs(conn, code, resource)
        report[code] = {"readings": len(rows), "refills": created, "auto_priced": priced}
    return report


def _reset(conn, entity: str, resource: str, since: dt.datetime) -> None:
    flow_id = storage.refill_flow_id(conn, entity, resource)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND ts >= %s", (entity, resource, since))
        cur.execute("DELETE FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND ts >= %s", (entity, resource, since))
        cur.execute("DELETE FROM measurement WHERE flow_id = %s AND origin = 'computed' AND ts >= %s", (flow_id, since))


def _price_history(conn, seed, entity: str, resource: str, params: dict, refill_ids: list[int], data_end: dt.datetime) -> int:
    """Prix fictif pour les pleins qui viennent d'être détectés ET datent de plus de `history_days` jours avant la fin des données."""
    if not refill_ids:
        return 0
    limit = data_end - dt.timedelta(days=params["history_days"])
    done = 0
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT refill_id, ts FROM storage_refill WHERE refill_id = ANY(%s) AND ts < %s", (refill_ids, limit))
        old = cur.fetchall()
    with conn.cursor() as cur:
        for r in old:
            cur.execute("""UPDATE storage_refill SET status = 'priced', unit_price = %s, priced_at = now(), origin = 'simulated'
                           WHERE refill_id = %s""", (history_price(seed, entity, r["ts"], params), r["refill_id"]))
            done += 1
        cur.execute("UPDATE storage_refill SET origin = 'simulated' WHERE refill_id = ANY(%s)", (refill_ids,))
    return done
