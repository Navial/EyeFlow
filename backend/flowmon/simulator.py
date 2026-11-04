"""Simulateur de mesures horaires pour l'usine démo.

Le modèle est COHÉRENT : les flux respectent des bilans (l'électricité du tableau =
somme des consommations ; l'eau entrante = eau sortante + rejets ; le polystyrène
produit chaque jour = celui que les formeuses consomment ce jour-là, etc.), les pertes
existent (fuites d'air 24 h/24, chaleur, eau sale, rebuts) et le rendement du compresseur
se dégrade lentement. C'est ce qui permet de démontrer les diagrammes et les analyses
avant de brancher de vrais capteurs.

Déterminisme : chaque heure tire ses nombres aléatoires d'une graine dérivée de
(graine, horodatage), et la production du prémousseur se calcule sur le jour local
COMPLET : générer 30 ou 90 jours donne exactement les mêmes valeurs sur la période commune.

Le même module fabrique les prix horaires du marché de l'électricité (generate_prices) :
pointes matin et soir, creux de mi-journée plus marqué les jours de soleil et le week-end.

Ce simulateur décrit l'usine démo (ses 33 flux). Pour une autre usine, il n'a pas de
raison d'exister : les mesures viendront des capteurs.
"""
from __future__ import annotations

import copy
import datetime as dt
import math
import random
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from .config import as_date

STEAM_KWH_PER_KG = 0.627       # chaleur latente de la vapeur
FUEL_KWH_PER_L = 10.0          # pouvoir calorifique du mazout
LATITUDE, LONGITUDE = 50.85, 4.35   # Bruxelles (pour le soleil)
UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)

DEFAULTS = {
    "seed": 42,
    "closed_dates": [],
    "noise": 0.04,
    "solar": {"kwp": 99.0, "performance_ratio": 0.82},
    "prices": {},
}


class SimulationError(ValueError):
    """Le simulateur ne correspond pas à la configuration d'usine."""


def load_sim_config(path) -> dict:
    data = yaml.safe_load(Path(path).read_bytes())
    if not isinstance(data, dict):
        raise SimulationError("le fichier de simulation doit contenir un dictionnaire YAML")
    sim = copy.deepcopy(DEFAULTS)
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(sim.get(key), dict):
            sim[key].update(value)
        else:
            sim[key] = value
    for section in ("schedules", "machines", "utilities"):
        if section not in sim:
            raise SimulationError(f"section `{section}` manquante dans le fichier de simulation")
    return sim


def _floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _hours(start: dt.datetime, end: dt.datetime) -> list:
    out, ts, last = [], _floor_hour(start), _floor_hour(end)
    while ts < last:
        out.append(ts)
        ts += HOUR
    return out


def _in_schedule(local: dt.datetime, spec: dict, closed: set) -> bool:
    if local.date() in closed:
        return False
    weekday = local.isoweekday()
    ranges = spec["weekdays"] if weekday <= 5 else spec["saturday"] if weekday == 6 else spec["sunday"]
    return any(start <= local.hour < end for start, end in ranges)


def _solar_kw(ts: dt.datetime, kwp: float, pr: float, cloud: float) -> float:
    """Puissance solaire (kW) pour l'heure commençant à `ts` (UTC), ciel clair x nébulosité."""
    mid = ts + dt.timedelta(minutes=30)
    day = mid.timetuple().tm_yday
    declination = math.radians(23.45 * math.sin(math.radians(360.0 / 365.0 * (284 + day))))
    solar_time = mid.hour + mid.minute / 60 + LONGITUDE / 15
    hour_angle = math.radians(15 * (solar_time - 12))
    phi = math.radians(LATITUDE)
    sin_elevation = (math.sin(phi) * math.sin(declination)
                     + math.cos(phi) * math.cos(declination) * math.cos(hour_angle))
    if sin_elevation <= 0:
        return 0.0
    return kwp * pr * sin_elevation ** 1.15 * cloud


def _day_weather(seed, local_date: dt.date):
    """(ensoleillement, part d'eau de pluie dans l'eau brute) pour un jour donné.

    L'ensoleillement va de ~0,1 (couvert) à 1 (ciel dégagé).
    """
    r = random.Random(f"{seed}|weather|{local_date.isoformat()}")
    u = r.random()
    if u < 0.35:
        cloud = r.uniform(0.08, 0.30)           # couvert
    elif u < 0.75:
        cloud = r.uniform(0.40, 0.70)           # variable
    else:
        cloud = r.uniform(0.80, 1.00)           # dégagé
    if cloud < 0.35:
        rain_share = r.uniform(0.30, 0.70)      # il pleut : la cuve de pluie fournit
    elif cloud < 0.75:
        rain_share = r.uniform(0.00, 0.30)
    else:
        rain_share = 0.0
    return cloud, rain_share


def _day_plan(seed, sim, tz, local_date: dt.date, closed: set) -> dict:
    """Plan de production d'un jour local COMPLET : {heure UTC: (charge formeuse, conso, production)}.

    conso = polystyrène pré-expansé que les formeuses puisent dans les silos (kg) ;
    production = ce que le prémousseur y verse (kg). Sur le jour, production = consommation :
    les silos bougent dans la journée mais reviennent à leur niveau de départ.
    """
    def midnight(d):
        return dt.datetime.combine(d, dt.time(0), tzinfo=tz).astimezone(UTC)

    hours = _hours(midnight(local_date), midnight(local_date + dt.timedelta(days=1)))
    f = sim["machines"]["formeuse"]
    loads, cons, weights = {}, {}, {}
    for t in hours:
        local = t.astimezone(tz)
        load = 0.0
        if _in_schedule(local, sim["schedules"]["formeuse"], closed):
            r = random.Random(f"{seed}|load|formeuse|{t.isoformat()}")
            load = min(1.0, max(0.2, r.gauss(f["load_mean"], f["load_std"])))
        loads[t] = load
        n = max(0.0, random.Random(f"{seed}|pse|{t.isoformat()}").gauss(1.0, sim["noise"]))
        cons[t] = f["pse_kg_full"] * load * n
        w = 0.0
        if _in_schedule(local, sim["schedules"]["premousseur"], closed):
            w = max(0.3, random.Random(f"{seed}|load|premousseur|{t.isoformat()}").gauss(1.0, 0.12))
        weights[t] = w
    total, wsum = sum(cons.values()), sum(weights.values())
    return {t: (loads[t], cons[t], total * weights[t] / wsum if wsum > 0 else 0.0) for t in hours}


def _hour_flows(ts, local, sim, cloud, rain_share, rng, months, plan):
    """Toutes les quantités (par heure) d'une heure, clés = (origine, destination, ressource)."""
    sigma = sim["noise"]

    def noise(s=sigma):
        return max(0.0, rng.gauss(1.0, s))

    u = sim["utilities"]
    load_f, pse_cons, pse_prod = plan
    mf, mp = sim["machines"]["formeuse"], sim["machines"]["premousseur"]

    # --- formeuse (tirée par sa charge) et circuit d'eau avec le radiateur
    elec_f = (mf["elec_idle"] * (1.0 if load_f > 0 else 0.1) + (mf["elec_full"] - mf["elec_idle"]) * load_f) * noise()
    vapeur_f = mf["vapeur_full"] * load_f * noise()
    air_f = mf["air_full"] * load_f * noise()
    aller = mf["circuit_full"] * load_f * noise()
    retour = aller * (1.0 - u["circuit_loss"] * noise(0.2))
    makeup = aller - retour                       # l'adoucisseur compense ce qui se perd dans le circuit
    finished = min(pse_cons, pse_cons * mf["yield"] * noise(0.005))
    scrap_f = pse_cons - finished                 # rebuts de moulage

    # --- prémousseur (tiré par la production du jour, proportionnel au moment)
    vapeur_p = mp["vapeur_per_kg"] * pse_prod * noise()
    air_p = mp["air_per_kg"] * pse_prod * noise()
    elec_p = (mp["elec_idle"] * (1.0 if pse_prod > 0 else 0.1) + mp["elec_per_kg"] * pse_prod) * noise()
    raw_in = pse_prod / mp["yield"]               # billes brutes consommées
    waste_p = raw_in - pse_prod

    # --- chaudière
    b = u["boiler"]
    steam = vapeur_f + vapeur_p
    fuel = steam / b["steam_kg_per_litre"] + b["standby_litre_per_h"] * noise()
    elec_b = (b["elec_base"] + b["elec_per_kg"] * steam) * noise()
    feedwater = steam / 1000.0 * b["feedwater_factor"]          # m3 d'eau osmosée
    heat_b = max(0.0, fuel * FUEL_KWH_PER_L - steam * STEAM_KWH_PER_KG)

    # --- compresseur (les fuites tournent aussi la nuit et le dimanche)
    c = u["compressor"]
    leak = c["leak_m3_per_h"] * (1.0 + c["leak_growth_per_month"] * months) * noise(0.05)
    production = air_f + air_p + leak
    elec_c = (production / c["air_m3_per_kwh"] + c["elec_idle"]) * noise(0.02)
    heat_c = 0.9 * elec_c

    # --- osmoseur
    o = u["osmosis"]
    if feedwater > 0:
        osm_in = max(feedwater, feedwater / (o["recovery"] * noise(0.02)))
        elec_o = (o["elec_per_m3"] * osm_in + o["elec_idle"]) * noise()
    else:
        osm_in, elec_o = 0.0, 0.0
    reject = osm_in - feedwater

    # --- adoucisseur
    softened = osm_in + makeup
    waste = u["softener"]["regen_fraction"] * softened * noise(0.1)
    raw = softened + waste
    rain = rain_share * raw
    city = raw - rain

    heat_f = 0.25 * vapeur_f * STEAM_KWH_PER_KG + 0.5 * elec_f
    heat_p = 0.30 * vapeur_p * STEAM_KWH_PER_KG + 0.5 * elec_p

    # --- électricité : solaire d'abord, réseau pour le reste, surplus injecté
    total_elec = elec_c + elec_b + elec_o + elec_p + elec_f
    pv = _solar_kw(ts, sim["solar"]["kwp"], sim["solar"]["performance_ratio"], cloud) * noise(0.05)
    self_use = min(pv, total_elec)
    injection = pv - self_use
    grid = total_elec - self_use

    return {
        ("panneau_solaire", "tableau_elec", "elec"): self_use,
        ("panneau_solaire", "reseau_elec", "elec"): injection,
        ("reseau_elec", "tableau_elec", "elec"): grid,
        ("tableau_elec", "compresseur", "elec"): elec_c,
        ("tableau_elec", "chaudiere", "elec"): elec_b,
        ("tableau_elec", "osmoseur", "elec"): elec_o,
        ("tableau_elec", "premousseur", "elec"): elec_p,
        ("tableau_elec", "formeuse", "elec"): elec_f,
        ("citerne_mazout", "chaudiere", "mazout"): fuel,
        ("chaudiere", "formeuse", "vapeur"): vapeur_f,
        ("chaudiere", "premousseur", "vapeur"): vapeur_p,
        ("compresseur", "formeuse", "air"): air_f,
        ("compresseur", "premousseur", "air"): air_p,
        ("fournisseur_pse", "premousseur", "polystyrene"): raw_in,
        ("premousseur", "silo_pse", "polystyrene_preexpanse"): pse_prod,
        ("silo_pse", "formeuse", "polystyrene_preexpanse"): pse_cons,
        ("formeuse", "expedition", "produit_fini"): finished,
        ("eau_ville", "adoucisseur", "eau_brute"): city,
        ("eau_pluie", "adoucisseur", "eau_brute"): rain,
        ("adoucisseur", "osmoseur", "eau_douce"): osm_in,
        ("adoucisseur", "radiateur", "eau_douce"): makeup,
        ("osmoseur", "chaudiere", "eau_osmosee"): feedwater,
        ("radiateur", "formeuse", "eau_douce"): aller,
        ("formeuse", "radiateur", "eau_douce"): retour,
        ("adoucisseur", "egout", "eau_sale"): waste,
        ("osmoseur", "egout", "eau_sale"): reject,
        ("compresseur", "fuites_air", "air"): leak,
        ("compresseur", "pertes_chaleur", "chaleur"): heat_c,
        ("chaudiere", "pertes_chaleur", "chaleur"): heat_b,
        ("formeuse", "pertes_chaleur", "chaleur"): heat_f,
        ("premousseur", "pertes_chaleur", "chaleur"): heat_p,
        ("premousseur", "dechets_matiere", "polystyrene"): waste_p,
        ("formeuse", "dechets_matiere", "polystyrene_preexpanse"): scrap_f,
    }


def generate(cfg: dict, sim: dict, start: dt.datetime, end: dt.datetime, *, strict: bool = True):
    """Génère les mesures horaires de [start, end[ (arrondis à l'heure, UTC).

    Retourne (horodatages, {code du flux: [quantités]}). Un flux de la configuration sans modèle (machine ajoutée
    depuis l'interface) n'est pas simulé : il est absent du résultat. Un flux simulé absent de la configuration (retiré
    depuis l'interface) lève SimulationError si `strict` (les bilans seraient faux), sinon il est laissé de côté
    (simulation en continu : elle ne doit pas s'arrêter pour autant).
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    flow_by_key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}
    epoch = as_date(sim["utilities"]["compressor"]["drift_epoch"])
    closed = {as_date(d) for d in sim["closed_dates"]}
    seed = sim["seed"]

    timestamps = _hours(start, end)
    series = {}
    weather, plans = {}, {}
    for i, ts in enumerate(timestamps):
        local = ts.astimezone(tz)
        day = local.date()
        if day not in weather:
            weather[day] = _day_weather(seed, day)
            plans[day] = _day_plan(seed, sim, tz, day, closed)
        cloud, rain_share = weather[day]
        months = (day - epoch).days / 30.44
        rng = random.Random(f"{seed}|{ts.isoformat()}")
        flows = _hour_flows(ts, local, sim, cloud, rain_share, rng, months, plans[day][ts])
        if i == 0:
            extra = set(flows) - set(flow_by_key)
            if extra and strict:
                raise SimulationError(
                    "le simulateur ne correspond pas à la configuration d'usine : "
                    f"flux simulés absents de la config {sorted(extra)}")
            series = {flow_by_key[key]: [] for key in flows if key in flow_by_key}
        for key, quantity in flows.items():
            if key in flow_by_key:
                series[flow_by_key[key]].append(round(quantity, 4))
    return timestamps, series


def generate_prices(cfg: dict, sim: dict, start: dt.datetime, end: dt.datetime):
    """Prix horaires simulés de [start, end[ pour les séries de prix de la configuration.

    Retourne (horodatages, {code de série: [prix]}). Une série sans modèle dans le fichier de
    simulation est ignorée (elle sera alimentée par un connecteur).
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    seed = sim["seed"]
    timestamps = _hours(start, end)
    out = {}
    for series in cfg["price_series"]:
        p = (sim.get("prices") or {}).get(series["code"])
        if p is None:
            continue
        if len(p["shape"]) != 24:
            raise SimulationError(f"prices.{series['code']}.shape doit contenir 24 valeurs (une par heure)")
        day_factor = {}
        values = []
        for ts in timestamps:
            local = ts.astimezone(tz)
            day = local.date()
            if day not in day_factor:
                r = random.Random(f"{seed}|price|{series['code']}|{day.isoformat()}")
                day_factor[day] = math.exp(r.gauss(0.0, p["day_sigma"]))
            sun, _ = _day_weather(seed, day)
            doy = day.timetuple().tm_yday
            level = p["level_base"] + p["seasonal_amplitude"] * math.cos(
                2 * math.pi * (doy - p["seasonal_peak_doy"]) / 365.0)
            solar_shape = min(1.0, _solar_kw(ts, 1.0, 1.0, 1.0))
            dip = 1.0 - p["solar_dip_depth"] * sun * solar_shape
            weekend = p["weekend_factor"] if local.isoweekday() >= 6 else 1.0
            r = random.Random(f"{seed}|price|{series['code']}|{ts.isoformat()}")
            price = level * day_factor[day] * p["shape"][local.hour] * weekend * dip + r.gauss(0.0, p["hour_noise"])
            values.append(round(price, 5))
        out[series["code"]] = values
    return timestamps, out


def write_measurements(conn, timestamps, series, origin="simulated", overwrite=True) -> int:
    """Écrit les séries en base et retourne le nombre de lignes soumises.

    `overwrite=True` (défaut, rejeu de `flowmon simulate`) : upsert. `overwrite=False` (simulateur en continu,
    voir live.py) : `ON CONFLICT DO NOTHING`, donc idempotent et sans jamais écraser une mesure existante
    (par exemple une vraie mesure de capteur sur la même heure).
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT code, flow_id FROM flow WHERE active")
        ids = dict(cur.fetchall())
        missing = sorted(set(series) - set(ids))
        if missing:
            raise SimulationError(
                f"{len(missing)} flux absents de la base (ex. {', '.join(missing[:3])}). "
                "Charge d'abord la configuration : flowmon load-config <fichier>.")
        rows = [(ts, ids[code], quantity, origin)
                for code, quantities in series.items() for ts, quantity in zip(timestamps, quantities)]
        on_conflict = ("DO UPDATE SET quantity = EXCLUDED.quantity, origin = EXCLUDED.origin, quality = 0"
                       if overwrite else "DO NOTHING")
        cur.executemany(
            f"""INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, %s, %s)
                ON CONFLICT (flow_id, ts) {on_conflict}""", rows)
    return len(rows)


def write_prices(conn, timestamps, prices, origin="simulated", overwrite=True) -> int:
    """Écrit les prix horaires en base et retourne le nombre de lignes soumises (`overwrite` : voir write_measurements)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT series_code FROM price_series")
        known = {c for (c,) in cur.fetchall()}
        missing = sorted(set(prices) - known)
        if missing:
            raise SimulationError(
                f"séries de prix absentes de la base : {', '.join(missing)}. "
                "Charge d'abord la configuration : flowmon load-config <fichier>.")
        rows = [(code, ts, price, origin)
                for code, values in prices.items() for ts, price in zip(timestamps, values)]
        on_conflict = "DO UPDATE SET price = EXCLUDED.price, origin = EXCLUDED.origin" if overwrite else "DO NOTHING"
        cur.executemany(
            f"""INSERT INTO price_hourly (series_code, ts, price, origin) VALUES (%s, %s, %s, %s)
                ON CONFLICT (series_code, ts) {on_conflict}""",
            rows)
    return len(rows)


def refresh_daily_aggregate(conn) -> str:
    """Rafraîchit l'agrégat journalier TimescaleDB. Retourne un message d'information."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'")
        if cur.fetchone() is None:
            return "TimescaleDB absent : `measurement_daily` est une vue ordinaire, rien à rafraîchir"
        cur.execute("CALL refresh_continuous_aggregate('measurement_daily', NULL, NULL)")
    return "agrégat journalier `measurement_daily` rafraîchi"
