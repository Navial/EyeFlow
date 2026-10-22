"""Simulateur de mesures horaires pour l'usine démo.

Le modèle est COHÉRENT : les flux respectent des bilans (l'électricité du tableau =
somme des consommations ; l'eau entrante = eau sortante + rejets ; etc.), les
pertes existent (fuites d'air 24 h/24, chaleur, eau sale) et le rendement du
compresseur se dégrade lentement. C'est ce qui permet de démontrer les diagrammes
et les analyses avant de brancher de vrais capteurs.

Déterminisme : chaque heure tire ses nombres aléatoires d'une graine dérivée de
(graine, horodatage), donc générer 30 ou 90 jours donne exactement les mêmes valeurs
sur la période commune.

Ce simulateur décrit l'usine démo (ses 25 flux). Pour une autre usine, il n'a pas de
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

DEFAULTS = {
    "seed": 42,
    "closed_dates": [],
    "noise": 0.04,
    "solar": {"kwp": 99.0, "performance_ratio": 0.82},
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
    """(nébulosité, part d'eau de pluie dans l'eau brute) pour un jour donné."""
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


def _hour_flows(ts, local, sim, cloud, rain_share, rng, months):
    """Toutes les quantités (par heure) d'une heure, clés = (origine, destination, ressource)."""
    sigma = sim["noise"]

    def noise(s=sigma):
        return max(0.0, rng.gauss(1.0, s))

    closed = {as_date(d) for d in sim["closed_dates"]}
    u = sim["utilities"]

    def load(name):
        if not _in_schedule(local, sim["schedules"][name], closed):
            return 0.0
        m = sim["machines"][name]
        return min(1.0, max(0.2, rng.gauss(m["load_mean"], m["load_std"])))

    # --- machines de production
    mf, mp = sim["machines"]["formeuse"], sim["machines"]["premousseur"]
    lf, lp = load("formeuse"), load("premousseur")
    elec_f = (mf["elec_idle"] * (1.0 if lf > 0 else 0.1) + (mf["elec_full"] - mf["elec_idle"]) * lf) * noise()
    vapeur_f = mf["vapeur_full"] * lf * noise()
    air_f = mf["air_full"] * lf * noise()
    aller = mf["circuit_full"] * lf * noise()
    retour = aller * (1.0 - u["circuit_loss"] * noise(0.2))
    makeup = aller - retour                       # l'adoucisseur compense ce qui se perd dans le circuit
    elec_p = (mp["elec_idle"] * (1.0 if lp > 0 else 0.1) + (mp["elec_full"] - mp["elec_idle"]) * lp) * noise()
    vapeur_p = mp["vapeur_full"] * lp * noise()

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
    production = air_f + leak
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
    }


def generate(cfg: dict, sim: dict, start: dt.datetime, end: dt.datetime):
    """Génère les mesures horaires de [start, end[ (arrondis à l'heure, UTC).

    Retourne (horodatages, {code du flux: [quantités]}). Lève SimulationError si le
    modèle ne produit pas exactement les flux de la configuration.
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    flow_by_key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}
    epoch = as_date(sim["utilities"]["compressor"]["drift_epoch"])
    seed = sim["seed"]

    timestamps, ts = [], _floor_hour(start)
    last = _floor_hour(end)
    while ts < last:
        timestamps.append(ts)
        ts += dt.timedelta(hours=1)

    series = {code: [] for code in flow_by_key.values()}
    weather = {}
    for i, ts in enumerate(timestamps):
        local = ts.astimezone(tz)
        if local.date() not in weather:
            weather[local.date()] = _day_weather(seed, local.date())
        cloud, rain_share = weather[local.date()]
        months = (local.date() - epoch).days / 30.44
        rng = random.Random(f"{seed}|{ts.isoformat()}")
        flows = _hour_flows(ts, local, sim, cloud, rain_share, rng, months)
        if i == 0:
            missing, extra = set(flow_by_key) - set(flows), set(flows) - set(flow_by_key)
            if missing or extra:
                raise SimulationError(
                    "le simulateur ne correspond pas à la configuration d'usine : "
                    f"flux sans modèle {sorted(missing)} ; flux simulés absents de la config {sorted(extra)}")
        for key, quantity in flows.items():
            series[flow_by_key[key]].append(round(quantity, 4))
    return timestamps, series


def write_measurements(conn, timestamps, series, origin="simulated") -> int:
    """Écrit les séries en base (upsert) et retourne le nombre de lignes."""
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
        cur.executemany(
            """INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, %s, %s)
               ON CONFLICT (flow_id, ts) DO UPDATE
               SET quantity = EXCLUDED.quantity, origin = EXCLUDED.origin, quality = 0""", rows)
    return len(rows)


def refresh_daily_aggregate(conn) -> str:
    """Rafraîchit l'agrégat journalier TimescaleDB. Retourne un message d'information."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'")
        if cur.fetchone() is None:
            return "TimescaleDB absent : `measurement_daily` est une vue ordinaire, rien à rafraîchir"
        cur.execute("CALL refresh_continuous_aggregate('measurement_daily', NULL, NULL)")
    return "agrégat journalier `measurement_daily` rafraîchi"
