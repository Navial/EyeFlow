"""Simulation du capteur de niveau d'une citerne (POC uniquement : disparaît quand le vrai capteur est branché).

Le débit de sortie (citerne -> chaudière) est déjà simulé par simulator.py et écrit en base. Ce module en déduit,
heure après heure, ce qu'un capteur de niveau relèverait :

* la citerne se vide de ce que consomme la chaudière (plus `meter_bias` : le débitmètre lit un peu trop bas, c'est ce
  que le contrôle de cohérence doit révéler) ;
* un camion la remplit un jour ouvré à `refill_hour` quand le niveau est passé sous `refill_below` (ou en urgence sous
  `emergency_below`), jusqu'à une fraction aléatoire de la capacité ;
* livraison TARDIVE (`delays`) : pendant ces dates le camion ne vient pas (grève, retard du fournisseur) ; le niveau continue de baisser, sous le seuil de
  commande, jusqu'à la première livraison permise (ou l'urgence sous `emergency_below_fraction`) ;
* plein PARTIEL (`refill_overrides`) : à une date donnée la livraison ne remonte le niveau qu'à une fraction précise de la capacité ;
* le relevé porte un bruit de capteur (`reading_noise`, fraction de la capacité).

Tout est déterministe : le tirage d'une heure ne dépend que de (graine, citerne, horodatage). L'état de la citerne se
reprend à partir du dernier relevé en base (le bruit de CE relevé, connu, est retiré pour retrouver le vrai niveau), si
bien qu'une simulation faite en un coup ou heure par heure donne les mêmes relevés.

Stock SANS capteur de niveau (`operator: true`, NOTES_L.md §B) : même modèle physique (le niveau VRAI se déduit de la sortie mesurée), mais rien n'est relevé
chaque heure. Un « opérateur » simulé saisit ce qu'une personne saisirait : chaque LIVRAISON (heure de `refill_hour` + `delivery_minute` minutes, quantité
de la palette `delivery_quantity`, prix fictif d'historique comme pour les pleins) et un RELEVÉ DE JAUGE par mois (`gauge` : jour du mois, heure, bruit de lecture,
arrondi) plus un relevé de départ. Le niveau affiché est alors déduit (dernier relevé + livraisons - sorties) et l'écart au relevé suivant donne le recoupement.
Le niveau vrai se recalcule depuis la première sortie mesurée à chaque passage (fonction pure) : une simulation en un coup ou heure par heure donne les mêmes saisies.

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
from .config import as_date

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
    # --- stock SANS capteur de niveau (un opérateur saisit livraisons et relevés de jauge) ---
    "operator": False,                    # True : pas de relevé horaire ; livraisons et jauge saisies par un opérateur simulé
    "delivery_quantity": None,            # quantité fixe d'une livraison (palette) ; None = tirage de `refill_fraction`
    "delivery_minute": 15,                # minute de saisie de la livraison dans l'heure `refill_hour`
    "start_fraction": 0.5,                # niveau vrai de départ, en fraction de la capacité (premier relevé de jauge)
    "gauge": {"day_of_month": 1, "hour": 8, "noise": 0.008, "round_to": 10.0},   # jauge mensuelle : jour, heure locale, bruit (fraction de la capacité), arrondi de lecture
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
    gauge = {**DEFAULT_TANK["gauge"], **((raw or {}).get("gauge") or {})}
    if not (isinstance(gauge["day_of_month"], int) and 1 <= gauge["day_of_month"] <= 28 and isinstance(gauge["hour"], int) and 0 <= gauge["hour"] <= 23
            and isinstance(gauge["noise"], (int, float)) and gauge["noise"] >= 0 and isinstance(gauge["round_to"], (int, float)) and gauge["round_to"] > 0):
        raise ValueError(f"tanks.{entity}.gauge : `day_of_month` (1..28), `hour` (0..23), `noise` (>= 0) et `round_to` (> 0) attendus")
    params["gauge"] = gauge
    quantity = params.get("delivery_quantity")
    if quantity is not None and not (isinstance(quantity, (int, float)) and not isinstance(quantity, bool) and quantity > 0):
        raise ValueError(f"tanks.{entity}.delivery_quantity doit être un nombre positif")
    if not (isinstance(params["start_fraction"], (int, float)) and 0 < params["start_fraction"] <= 1):
        raise ValueError(f"tanks.{entity}.start_fraction doit être dans ]0 ; 1]")
    if not (isinstance(params["delivery_minute"], int) and 0 <= params["delivery_minute"] <= 59):
        raise ValueError(f"tanks.{entity}.delivery_minute doit être un entier de 0 à 59")
    delays = []
    for i, item in enumerate(params.get("delays") or []):
        begin, end = as_date(item.get("from")) if isinstance(item, dict) else None, as_date(item.get("until")) if isinstance(item, dict) else None
        if begin is None or end is None or end <= begin:
            raise ValueError(f"tanks.{entity}.delays[{i}] : `from` et `until` (AAAA-MM-JJ, until exclu, après from) obligatoires")
        delays.append((begin, end))
    overrides = {}
    for i, item in enumerate(params.get("refill_overrides") or []):
        day, fraction = as_date(item.get("date")) if isinstance(item, dict) else None, item.get("fraction") if isinstance(item, dict) else None
        if day is None or not isinstance(fraction, (int, float)) or isinstance(fraction, bool) or not 0 < fraction <= 1:
            raise ValueError(f"tanks.{entity}.refill_overrides[{i}] : `date` (AAAA-MM-JJ) et `fraction` dans ]0 ; 1] obligatoires")
        overrides[day] = float(fraction)
    params["delays"], params["refill_overrides"] = delays, overrides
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
    return [(ts, lv) for ts, lv, _ in simulate_levels_detail(seed=seed, entity=entity, params=params, capacity=capacity, tz=tz, level=level, hours=hours)]


def simulate_levels_detail(*, seed, entity: str, params: dict, capacity: float, tz: ZoneInfo, level: float,
                           hours: list[tuple[dt.datetime, float]]) -> list[tuple[dt.datetime, float, float]]:
    """Comme `simulate_levels`, avec la quantité LIVRÉE pendant l'heure : [(heure, niveau fin d'heure, livraison)].

    `delivery_quantity` (palette) remplace le tirage de `refill_fraction`, dans la limite de la capacité (sauf plein partiel imposé par `refill_overrides`)."""
    lo, hi = params["refill_fraction"]
    quantity = params.get("delivery_quantity")
    out = []
    for ts, measured in hours:
        local = ts.astimezone(tz)
        consumption = measured * (1.0 + params["meter_bias"])
        delivery = 0.0
        late = any(a <= local.date() < b for a, b in params.get("delays", ()))
        routine = local.hour == params["refill_hour"] and local.weekday() < 5 and level <= params["refill_below"] and not late
        urgent = level - consumption < params["emergency_below_fraction"] * capacity
        if routine or urgent:
            fraction = random.Random(f"{seed}|tank|{entity}|{ts.isoformat()}").uniform(lo, hi)
            override = params.get("refill_overrides", {}).get(local.date())
            if quantity and override is None:
                delivery = max(0.0, min(float(quantity), capacity - level))
            else:
                delivery = max(0.0, capacity * (fraction if override is None else override) - level)
        level = min(capacity, max(0.0, level + delivery - consumption))
        out.append((ts, level, delivery))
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
        if params["operator"]:
            report[code] = _advance_operator(conn, seed=seed, code=code, resource=resource, params=params, capacity=capacity, tz=tz, reset_from=reset_from)
            continue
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
        rows = [(code, resource, ts, round(max(0.0, lv + reading_noise(seed, code, ts, capacity, params)), 6))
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


# ============================================================================ stock sans capteur : l'opérateur simulé
FAR_FUTURE = dt.datetime(2999, 1, 1, tzinfo=dt.timezone.utc)


def gauge_reading(seed, entity: str, ts: dt.datetime, true_level: float, capacity: float, params: dict) -> float:
    """Ce que l'opérateur lit sur la jauge à l'instant `ts` : niveau vrai + bruit de lecture (déterministe), arrondi, dans [0 ; capacité]."""
    g = params["gauge"]
    noise = random.Random(f"{seed}|tank-gauge|{entity}|{ts.isoformat()}").gauss(0.0, g["noise"] * capacity)
    step = float(g["round_to"])
    return min(capacity, max(0.0, round((true_level + noise) / step) * step))


def operator_events(*, seed, entity: str, params: dict, capacity: float, tz: ZoneInfo,
                    hours: list[tuple[dt.datetime, float]]) -> tuple[list[tuple[dt.datetime, float]], list[tuple[dt.datetime, float]]]:
    """Fonction pure : ce qu'un opérateur saisit pour un stock sans capteur. Retourne (livraisons [(instant, quantité)], jauges [(instant, niveau lu)]).

    Livraison : saisie `delivery_minute` minutes après le début de l'heure où le camion a vidé sa cargaison. Jauge : au départ (début de la première
    heure), puis le `day_of_month` de chaque mois à l'heure `gauge.hour` (heure locale) ; le niveau lu est le niveau vrai à cet instant."""
    detail = simulate_levels_detail(seed=seed, entity=entity, params=params, capacity=capacity, tz=tz,
                                    level=capacity * params["start_fraction"], hours=hours)
    g = params["gauge"]
    deliveries, gauges = [], []
    level_before = capacity * params["start_fraction"]
    for i, (ts, level_end, delivery) in enumerate(detail):
        local = ts.astimezone(tz)
        if delivery > 0:
            deliveries.append((ts + dt.timedelta(minutes=params["delivery_minute"]), round(delivery, 3)))
        if i == 0 or (local.day == g["day_of_month"] and local.hour == g["hour"]):
            gauges.append((ts, gauge_reading(seed, entity, ts, level_before, capacity, params)))
        level_before = level_end
    return deliveries, gauges


def _reset_operator(conn, entity: str, resource: str, since: dt.datetime) -> None:
    """Rejeu : retire les saisies SIMULÉES depuis `since` (celles d'une vraie personne restent) et refait la mesure du flux de livraison de ces heures."""
    flow_id = storage.refill_flow_id(conn, entity, resource)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND origin = 'simulated' AND ts >= %s", (entity, resource, since))
        cur.execute("DELETE FROM storage_gauge WHERE entity_code = %s AND resource_code = %s AND origin = 'simulated' AND ts >= %s", (entity, resource, since))
        cur.execute("DELETE FROM measurement WHERE flow_id = %s AND origin = 'computed' AND ts >= %s", (flow_id, since))
        cur.execute("SELECT DISTINCT date_trunc('hour', ts) AS h FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND ts >= %s",
                    (entity, resource, since))
        kept = [r[0] for r in cur.fetchall()]
    for hour in kept:
        storage._write_delivery_measurement(conn, entity, resource, hour)


def _advance_operator(conn, *, seed, code: str, resource: str, params: dict, capacity: float, tz: ZoneInfo, reset_from: dt.datetime | None) -> dict:
    """Complète les saisies de l'opérateur simulé jusqu'à la dernière sortie mesurée (voir `operator_events`) : livraisons (prix fictif d'historique pour les
    anciennes, à chiffrer pour les récentes) et relevés de jauge. Ne recrée jamais une saisie antérieure à la dernière saisie simulée (une livraison supprimée à la main reste supprimée)."""
    if reset_from is not None:
        _reset_operator(conn, code, resource, reset_from)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT m.ts, sum(m.quantity) AS q FROM measurement m JOIN flow f USING (flow_id)
                       WHERE f.from_entity = %s AND f.resource_code = %s GROUP BY m.ts ORDER BY m.ts""", (code, resource))
        hours = [(r["ts"], r["q"]) for r in cur.fetchall()]
        cur.execute("SELECT max(ts) AS t FROM storage_delivery WHERE entity_code = %s AND resource_code = %s AND origin = 'simulated'", (code, resource))
        last_delivery = cur.fetchone()["t"]
        cur.execute("SELECT max(ts) AS t FROM storage_gauge WHERE entity_code = %s AND resource_code = %s AND origin = 'simulated'", (code, resource))
        last_gauge = cur.fetchone()["t"]
    report = {"readings": 0, "refills": [], "auto_priced": 0, "operator": True, "gauges": 0}
    if not hours:
        return report
    deliveries, gauges = operator_events(seed=seed, entity=code, params=params, capacity=capacity, tz=tz, hours=hours)
    limit = hours[-1][0] + HOUR - dt.timedelta(days=params["history_days"])
    with conn.cursor(row_factory=dict_row) as cur:
        for ts, quantity in deliveries:
            if last_delivery is not None and ts <= last_delivery:
                continue
            price = history_price(seed, code, ts, params) if ts < limit else None
            cur.execute("""INSERT INTO storage_delivery (entity_code, resource_code, ts, quantity, unit_price, priced_at, origin)
                           VALUES (%s, %s, %s, %s, %s, CASE WHEN %s::numeric IS NULL THEN NULL ELSE now() END, 'simulated')
                           ON CONFLICT (entity_code, resource_code, ts) DO NOTHING RETURNING delivery_id""", (code, resource, ts, quantity, price, price))
            row = cur.fetchone()
            if row is not None:
                report["refills"].append(row["delivery_id"])
                report["auto_priced"] += 0 if price is None else 1
                storage._write_delivery_measurement(conn, code, resource, storage.floor_hour(ts))
        for ts, level in gauges:
            if last_gauge is not None and ts <= last_gauge:
                continue
            cur.execute("""INSERT INTO storage_gauge (entity_code, resource_code, ts, level, origin) VALUES (%s, %s, %s, %s, 'simulated')
                           ON CONFLICT (entity_code, resource_code, ts) DO NOTHING RETURNING gauge_id""", (code, resource, ts, level))
            if cur.fetchone() is not None:
                report["gauges"] += 1
    report["readings"] = report["gauges"]
    storage.rebuild_fill_tariffs(conn, code, resource)
    return report
