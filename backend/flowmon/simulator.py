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

Sources de valeur (NOTES_H.md, NOTES_L.md §A) : pour un flux `measured` (dans la démo, tous ont des `sources:`), la quantité générée ici est la
VÉRITÉ PHYSIQUE ; elle n'est jamais écrite telle quelle. Chaque capteur simulé actif du flux écrit SA série dans `flow_source_value`
(vérité x (1 + biais) + petit bruit, tous deux déterministes ; une panne simulée = pas de valeur), puis le résolveur
(`flowmon.sources.refresh_all`) écrit la valeur de référence dans `measurement`. Les estimations, elles, sont calculées par le
résolveur à partir des AUTRES flux, jamais de la vérité. Seuls les flux `computed` (pertes, livraisons : valeur déduite d'un bilan, pas de capteur)
sont écrits directement dans `measurement` ; un flux `measured` SANS source ne reçoit aucune valeur (voir `split_series`, `unsourced_measured_flows`).
Les relevés d'index d'un compteur manuel sont eux aussi générés ici (`manual_readings` du fichier de simulation).

Scénarios datés (NOTES_K.md) : le fichier de simulation peut planifier des INCIDENTS (`incidents:` : panne, charge réduite, rendement dégradé,
fuite d'air, veille anormale de la chaudière, consommation électrique anormale), des JOURNÉES MÉTÉO imposées (`weather:`), des événements de prix
(`prices.<série>.events` : pic, prix négatifs, trou de valeurs), des TROUS DE DONNÉES (`data_gaps:` : coupure de communication), des changements de
biais d'un capteur (`bias_changes`), des relevés manuels oubliés (`skip`). Tout est une fonction PURE de (graine, date, fichier de simulation) :
générer une heure, un jour ou deux mois d'un coup donne les mêmes valeurs, et les bilans (masse, énergie) restent vrais, incident compris.

Ce simulateur décrit l'usine démo (ses 35 flux). Pour une autre usine, il n'a pas de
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
    "sensors": {},               # capteurs simulés des flux à sources (biais, bruit, pannes) : voir sensor_models
    "manual_readings": {},       # relevés d'index générés pour les sources manuelles : voir manual_reading_times
    "incidents": [],             # incidents de production et anomalies d'énergie datés : voir parse_incidents
    "weather": {},               # journées météo imposées : voir weather_overrides
    "data_gaps": [],             # coupures de communication : voir parse_data_gaps
    "weekly_startup": {},        # démarrage du lundi matin de la chaudière : voir _startup_extra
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


def weather_overrides(sim: dict) -> dict:
    """Journées météo IMPOSÉES du fichier de simulation : {date locale: {"sun": 0..1, "rain_share": 0..1 (facultatif)}}.

    `weather.overrides` : clé = date (AAAA-MM-JJ), valeur = { sun: ensoleillement (0,1 couvert ... 1 dégagé), rain_share: part d'eau de pluie }.
    Sans `rain_share`, la part de pluie est celle que le tirage aurait donnée pour cet ensoleillement (couvert = il pleut). L'ensoleillement
    imposé sert au solaire ET au creux de prix de mi-journée (generate_prices) : les deux restent cohérents.
    """
    raw = ((sim.get("weather") or {}).get("overrides")) or {}
    cache = sim.get("_weather_cache")
    if cache is not None and cache[0] is raw:
        return cache[1]
    out = {}
    for key, spec in raw.items():
        day = as_date(key)
        if day is None or not isinstance(spec, dict) or not isinstance(spec.get("sun"), (int, float)) or not 0 <= spec["sun"] <= 1:
            raise SimulationError(f"weather.overrides : `{key}` doit être une date avec `sun` entre 0 et 1")
        rain = spec.get("rain_share")
        if rain is not None and (not isinstance(rain, (int, float)) or not 0 <= rain <= 1):
            raise SimulationError(f"weather.overrides.{key} : `rain_share` doit être entre 0 et 1")
        out[day] = {"sun": float(spec["sun"]), "rain_share": None if rain is None else float(rain)}
    sim["_weather_cache"] = (raw, out)
    return out


def _day_weather(seed, local_date: dt.date, overrides: dict | None = None):
    """(ensoleillement, part d'eau de pluie dans l'eau brute) pour un jour donné.

    L'ensoleillement va de ~0,1 (couvert) à 1 (ciel dégagé). `overrides` (voir weather_overrides) impose la météo de certains jours ;
    le tirage aléatoire est quand même consommé dans le même ordre, pour que les autres jours ne changent pas.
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
    forced = (overrides or {}).get(local_date)
    if forced is not None:
        cloud = forced["sun"]
        if forced["rain_share"] is not None:
            rain_share = forced["rain_share"]
        elif cloud < 0.35:
            rain_share = max(rain_share, 0.30)
        elif cloud >= 0.75:
            rain_share = 0.0
    return cloud, rain_share


# ============================================================================ incidents datés (NOTES_K.md)
INCIDENT_TYPES = ("stop", "reduced", "degraded", "leak", "standby", "extra_load")
INCIDENT_MACHINES = {
    "stop": ("formeuse", "compresseur"),
    "reduced": ("formeuse",),
    "degraded": ("formeuse", "premousseur"),
    "leak": ("compresseur",),
    "standby": ("chaudiere",),
    "extra_load": ("formeuse", "premousseur", "compresseur", "chaudiere", "osmoseur"),
}


def _span(item: dict, where: str, tz) -> tuple[dt.datetime, dt.datetime]:
    """(début, fin) UTC d'une plage datée du fichier de simulation : `from` + `hours`, ou `from` + `until`."""
    if "from" not in item:
        raise SimulationError(f"{where} : `from` (AAAA-MM-JJ HH:MM, heure locale) obligatoire")
    begin = _parse_local(item["from"], tz)
    if item.get("hours") is not None:
        if not isinstance(item["hours"], (int, float)) or isinstance(item["hours"], bool) or item["hours"] <= 0:
            raise SimulationError(f"{where} : `hours` doit être un nombre positif")
        return begin, begin + dt.timedelta(hours=item["hours"])
    if item.get("until") is not None:
        finish = _parse_local(item["until"], tz)
        if finish <= begin:
            raise SimulationError(f"{where} : `until` doit suivre `from`")
        return begin, finish
    raise SimulationError(f"{where} : `hours` ou `until` obligatoire")


def _positive(item: dict, key: str, where: str, *, upper: float | None = None, strict: bool = True) -> float:
    value = item.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0 or (strict and value <= 0) or (upper is not None and value > upper):
        limit = f" et <= {upper:g}" if upper is not None else ""
        raise SimulationError(f"{where} : `{key}` doit être un nombre {'> 0' if strict else '>= 0'}{limit}")
    return float(value)


def parse_incidents(sim: dict, tz) -> list[dict]:
    """Incidents planifiés (`incidents:` du fichier de simulation) -> liste de dicts triés par début, avec `begin` / `end` en UTC.

    Champs communs : `code` (unique), `label` (texte libre, repris dans NOTES_K.md), `machine`, `type`, `from` (AAAA-MM-JJ HH:MM, heure locale)
    et `hours` (durée) OU `until` (AAAA-MM-JJ HH:MM). Selon le `type` :
      stop        formeuse | compresseur : arrêt complet. Un arrêt du compresseur coupe aussi l'air : formeuses et prémousseur sont arrêtés (cascade) ;
      reduced     formeuse : `load_factor` (0..1) multiplie la charge pendant la plage ;
      degraded    formeuse | prémousseur : `yield` (0..1) remplace le rendement ; `steam_factor` (facultatif, > 0) multiplie la vapeur de la formeuse (billes humides) ;
      leak        compresseur : `extra_m3_per_h` de fuite en plus (la fuite normale continue) ;
      standby     chaudière : `extra_litre_per_h` de mazout en plus en permanence (veille anormale), `extra_elec_per_h` facultatif ;
      extra_load  `extra_kwh_per_h` d'électricité en plus sur l'équipement ; `only_idle: true` = seulement quand il ne produit pas (nuit, week-end, férié) ;
                  `hours_of_day: [début, fin[` = seulement dans cette plage horaire locale (peut passer minuit : [22, 6]).
    Tout est fonction de l'horodatage : générer une heure ou deux mois donne les mêmes valeurs. Erreur de fichier -> SimulationError.
    """
    raw = sim.get("incidents") or []
    cache = sim.get("_incident_cache")
    if cache is not None and cache[0] is raw and cache[1] == tz:
        return cache[2]
    if not isinstance(raw, list):
        raise SimulationError("`incidents` doit être une liste")
    out, codes = [], set()
    for i, item in enumerate(raw):
        where = f"incidents[{i}]" + (f" ({item.get('code')})" if isinstance(item, dict) and item.get("code") else "")
        if not isinstance(item, dict):
            raise SimulationError(f"{where} : doit être un dictionnaire")
        code = item.get("code")
        if not isinstance(code, str) or not code or code in codes:
            raise SimulationError(f"{where} : `code` obligatoire et unique")
        codes.add(code)
        kind, machine = item.get("type"), item.get("machine")
        if kind not in INCIDENT_TYPES:
            raise SimulationError(f"{where} : `type` doit être {', '.join(INCIDENT_TYPES)}")
        if machine not in INCIDENT_MACHINES[kind]:
            raise SimulationError(f"{where} : un incident `{kind}` concerne {' ou '.join(INCIDENT_MACHINES[kind])}, pas '{machine}'")
        begin, end = _span(item, where, tz)
        inc = {"code": code, "label": item.get("label") or code, "type": kind, "machine": machine, "begin": begin, "end": end}
        if kind == "reduced":
            inc["load_factor"] = _positive(item, "load_factor", where, upper=1.0, strict=False)
        elif kind == "degraded":
            inc["yield"] = _positive(item, "yield", where, upper=1.0)
            inc["steam_factor"] = _positive(item, "steam_factor", where) if item.get("steam_factor") is not None else 1.0
        elif kind == "leak":
            inc["extra_m3_per_h"] = _positive(item, "extra_m3_per_h", where)
        elif kind == "standby":
            inc["extra_litre_per_h"] = _positive(item, "extra_litre_per_h", where)
            inc["extra_elec_per_h"] = _positive(item, "extra_elec_per_h", where, strict=False) if item.get("extra_elec_per_h") is not None else 0.0
        elif kind == "extra_load":
            inc["extra_kwh_per_h"] = _positive(item, "extra_kwh_per_h", where)
            inc["only_idle"] = bool(item.get("only_idle", False))
            hod = item.get("hours_of_day")
            if hod is not None and not (isinstance(hod, list) and len(hod) == 2 and all(isinstance(h, int) and 0 <= h <= 24 for h in hod) and hod[0] != hod[1]):
                raise SimulationError(f"{where} : `hours_of_day` doit être [début, fin] (heures entières 0..24)")
            inc["hours_of_day"] = tuple(hod) if hod else None
        out.append(inc)
    out.sort(key=lambda inc: (inc["begin"], inc["code"]))
    sim["_incident_cache"] = (raw, tz, out)
    return out


def _active(incidents: list, machine: str, kinds: tuple, ts: dt.datetime) -> list:
    return [inc for inc in incidents if inc["machine"] == machine and inc["type"] in kinds and inc["begin"] <= ts < inc["end"]]


def compressor_down(incidents: list, ts: dt.datetime) -> bool:
    return bool(_active(incidents, "compresseur", ("stop",), ts))


def formeuse_blocked(incidents: list, ts: dt.datetime) -> bool:
    """La formeuse ne peut pas produire : sa propre panne, ou l'arrêt du compresseur (plus d'air comprimé)."""
    return bool(_active(incidents, "formeuse", ("stop",), ts)) or compressor_down(incidents, ts)


def premousseur_blocked(incidents: list, ts: dt.datetime) -> bool:
    return compressor_down(incidents, ts)


def _in_hours_of_day(hod, hour: int) -> bool:
    if hod is None:
        return True
    a, b = hod
    return a <= hour < b if a < b else (hour >= a or hour < b)


def extra_electricity(incidents: list, machine: str, ts: dt.datetime, local_hour: int, idle: bool) -> float:
    """kWh en plus d'un incident `extra_load` sur `machine` à l'heure `ts`."""
    total = 0.0
    for inc in _active(incidents, machine, ("extra_load",), ts):
        if inc["only_idle"] and not idle:
            continue
        if _in_hours_of_day(inc["hours_of_day"], local_hour):
            total += inc["extra_kwh_per_h"]
    return total


def _startup_extra(sim: dict, local: dt.datetime, closed: set) -> tuple[float, float]:
    """(litres de mazout, kWh) de plus pour le démarrage du lundi matin de la chaudière (remise en température après le week-end).

    `weekly_startup: { weekday: 1, hours: [5, 7], extra_litre_per_h: 22, extra_elec_per_h: 4 }` ; rien si le lundi est férié (usine fermée).
    """
    spec = sim.get("weekly_startup") or {}
    if not spec or local.isoweekday() != int(spec.get("weekday", 1)) or local.date() in closed:
        return 0.0, 0.0
    a, b = spec.get("hours", [5, 7])
    if not a <= local.hour < b:
        return 0.0, 0.0
    return float(spec.get("extra_litre_per_h", 0.0)), float(spec.get("extra_elec_per_h", 0.0))


def _day_plan(seed, sim, tz, local_date: dt.date, closed: set) -> dict:
    """Plan de production d'un jour local COMPLET : {heure UTC: (charge formeuse, conso, production)}.

    conso = polystyrène pré-expansé que les formeuses puisent dans les silos (kg) ;
    production = ce que le prémousseur y verse (kg). Sur le jour, production = consommation :
    les silos bougent dans la journée mais reviennent à leur niveau de départ.

    Incidents (parse_incidents) : une panne de la formeuse (ou l'arrêt du compresseur) met sa charge à 0, une charge réduite la multiplie ;
    l'arrêt du compresseur bloque aussi le prémousseur. La production du jour se répartit alors sur ses heures libres : le bilan du jour tient.
    Le plan d'un jour ne dépend que de (graine, date, incidents) : les nombres aléatoires sont tirés comme sans incident.
    """
    def midnight(d):
        return dt.datetime.combine(d, dt.time(0), tzinfo=tz).astimezone(UTC)

    incidents = parse_incidents(sim, tz)
    hours = _hours(midnight(local_date), midnight(local_date + dt.timedelta(days=1)))
    f = sim["machines"]["formeuse"]
    loads, cons, weights, blocked = {}, {}, {}, {}
    for t in hours:
        local = t.astimezone(tz)
        load = 0.0
        if _in_schedule(local, sim["schedules"]["formeuse"], closed):
            r = random.Random(f"{seed}|load|formeuse|{t.isoformat()}")
            load = min(1.0, max(0.2, r.gauss(f["load_mean"], f["load_std"])))
            if formeuse_blocked(incidents, t):
                load = 0.0
            else:
                for inc in _active(incidents, "formeuse", ("reduced",), t):
                    load *= inc["load_factor"]
        loads[t] = load
        n = max(0.0, random.Random(f"{seed}|pse|{t.isoformat()}").gauss(1.0, sim["noise"]))
        cons[t] = f["pse_kg_full"] * load * n
        w = 0.0
        blocked[t] = premousseur_blocked(incidents, t)
        if _in_schedule(local, sim["schedules"]["premousseur"], closed):
            w = max(0.3, random.Random(f"{seed}|load|premousseur|{t.isoformat()}").gauss(1.0, 0.12))
            if blocked[t]:
                w = 0.0
        weights[t] = w
    total, wsum = sum(cons.values()), sum(weights.values())
    if wsum <= 0 and total > 0:                   # le prémousseur est bloqué pendant tous ses horaires : il rattrape sur les heures libres du jour
        free = [t for t in hours if not blocked[t]]
        if not free:
            raise SimulationError(f"incident incohérent le {local_date} : le prémousseur est arrêté toute la journée alors que les formeuses produisent")
        weights = {t: (1.0 if t in free else 0.0) for t in hours}
        wsum = float(len(free))
    return {t: (loads[t], cons[t], total * weights[t] / wsum if wsum > 0 else 0.0) for t in hours}


def _hour_flows(ts, local, sim, cloud, rain_share, rng, months, plan, incidents=(), closed=frozenset()):
    """Toutes les quantités (par heure) d'une heure, clés = (origine, destination, ressource)."""
    sigma = sim["noise"]

    def noise(s=sigma):
        return max(0.0, rng.gauss(1.0, s))

    u = sim["utilities"]
    load_f, pse_cons, pse_prod = plan
    mf, mp = sim["machines"]["formeuse"], sim["machines"]["premousseur"]
    degraded_f = _active(incidents, "formeuse", ("degraded",), ts)
    degraded_p = _active(incidents, "premousseur", ("degraded",), ts)
    yield_f = degraded_f[-1]["yield"] if degraded_f else mf["yield"]
    yield_p = degraded_p[-1]["yield"] if degraded_p else mp["yield"]
    steam_factor = 1.0
    for inc in degraded_f:
        steam_factor *= inc["steam_factor"]

    # --- formeuse (tirée par sa charge) et circuit d'eau avec le radiateur
    elec_f = (mf["elec_idle"] * (1.0 if load_f > 0 else 0.1) + (mf["elec_full"] - mf["elec_idle"]) * load_f) * noise()
    elec_f += extra_electricity(incidents, "formeuse", ts, local.hour, load_f <= 0)
    vapeur_f = mf["vapeur_full"] * load_f * steam_factor * noise()
    air_f = mf["air_full"] * load_f * noise()
    aller = mf["circuit_full"] * load_f * noise()
    retour = aller * (1.0 - u["circuit_loss"] * noise(0.2))
    makeup = aller - retour                       # l'adoucisseur compense ce qui se perd dans le circuit
    finished = min(pse_cons, pse_cons * yield_f * noise(0.005))
    scrap_f = pse_cons - finished                 # rebuts de moulage

    # --- prémousseur (tiré par la production du jour, proportionnel au moment)
    vapeur_p = mp["vapeur_per_kg"] * pse_prod * noise()
    air_p = mp["air_per_kg"] * pse_prod * noise()
    elec_p = (mp["elec_idle"] * (1.0 if pse_prod > 0 else 0.1) + mp["elec_per_kg"] * pse_prod) * noise()
    elec_p += extra_electricity(incidents, "premousseur", ts, local.hour, pse_prod <= 0)
    raw_in = pse_prod / yield_p                   # billes brutes consommées
    waste_p = raw_in - pse_prod

    # --- chaudière
    b = u["boiler"]
    steam = vapeur_f + vapeur_p
    start_litre, start_elec = _startup_extra(sim, local, closed)
    standby_extra, standby_elec = 0.0, 0.0
    for inc in _active(incidents, "chaudiere", ("standby",), ts):
        standby_extra += inc["extra_litre_per_h"]
        standby_elec += inc["extra_elec_per_h"]
    fuel = steam / b["steam_kg_per_litre"] + b["standby_litre_per_h"] * noise() + start_litre + standby_extra
    elec_b = (b["elec_base"] + b["elec_per_kg"] * steam) * noise() + start_elec + standby_elec
    elec_b += extra_electricity(incidents, "chaudiere", ts, local.hour, steam <= 0)
    feedwater = steam / 1000.0 * b["feedwater_factor"]          # m3 d'eau osmosée
    heat_b = max(0.0, fuel * FUEL_KWH_PER_L - steam * STEAM_KWH_PER_KG)

    # --- compresseur (les fuites tournent aussi la nuit et le dimanche ; à l'arrêt, plus d'air ni de fuite)
    c = u["compressor"]
    if compressor_down(incidents, ts):
        if air_f > 0 or air_p > 0:
            raise SimulationError(f"incident incohérent à {ts.isoformat()} : le compresseur est arrêté alors que l'air est demandé")
        leak, production, elec_c = 0.0, 0.0, c["elec_idle"] * 0.1 * noise(0.02)
    else:
        leak = c["leak_m3_per_h"] * (1.0 + c["leak_growth_per_month"] * months) * noise(0.05)
        for inc in _active(incidents, "compresseur", ("leak",), ts):
            leak += inc["extra_m3_per_h"] * noise(0.05)
        production = air_f + air_p + leak
        elec_c = (production / c["air_m3_per_kwh"] + c["elec_idle"]) * noise(0.02)
    elec_c += extra_electricity(incidents, "compresseur", ts, local.hour, air_f + air_p <= 0)
    heat_c = 0.9 * elec_c

    # --- osmoseur
    o = u["osmosis"]
    if feedwater > 0:
        osm_in = max(feedwater, feedwater / (o["recovery"] * noise(0.02)))
        elec_o = (o["elec_per_m3"] * osm_in + o["elec_idle"]) * noise()
    else:
        osm_in, elec_o = 0.0, 0.0
    elec_o += extra_electricity(incidents, "osmoseur", ts, local.hour, feedwater <= 0)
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

    # --- sel de régénération de l'adoucisseur (stock livré SANS capteur de niveau, NOTES_L.md §B) : proportionnel à l'eau adoucie produite.
    # Tirage fait en dernier : il ne décale aucune autre valeur. Absent du fichier de simulation = pas de flux de sel.
    salt_rate = u["softener"].get("salt_kg_per_m3")
    salt = {("stock_sel", "adoucisseur", "sel"): salt_rate * softened * noise(0.08)} if salt_rate else {}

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
        ("silo_pse_brut", "premousseur", "polystyrene"): raw_in,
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
        **salt,
    }


def validate_scenarios(cfg: dict, sim: dict) -> None:
    """Lit toutes les sections « scénario » du fichier de simulation (incidents, météo, coupures, prix, capteurs) : SimulationError au moindre défaut.

    Appelée au démarrage de la simulation en continu : une faute de frappe dans une date se voit tout de suite, pas à l'heure concernée.
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    parse_incidents(sim, tz)
    weather_overrides(sim)
    parse_data_gaps(cfg, sim, tz)
    for series in cfg["price_series"]:
        p = (sim.get("prices") or {}).get(series["code"])
        if p is not None:
            price_events(p, series["code"], tz)
            price_gaps(sim, series["code"], tz)
    sensor_models(cfg, sim)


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
    incidents = parse_incidents(sim, tz)
    overrides = weather_overrides(sim)

    timestamps = _hours(start, end)
    series = {}
    weather, plans = {}, {}
    for i, ts in enumerate(timestamps):
        local = ts.astimezone(tz)
        day = local.date()
        if day not in weather:
            weather[day] = _day_weather(seed, day, overrides)
            plans[day] = _day_plan(seed, sim, tz, day, closed)
        cloud, rain_share = weather[day]
        months = (day - epoch).days / 30.44
        rng = random.Random(f"{seed}|{ts.isoformat()}")
        flows = _hour_flows(ts, local, sim, cloud, rain_share, rng, months, plans[day][ts], incidents, closed)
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


def price_events(p: dict, series_code: str, tz) -> list[dict]:
    """Événements de prix datés d'une série (`prices.<série>.events`) : [{date, type, hours, ...}].

      peak      { date, type: peak, factor: 2.6, hours: [16, 21] }  : le prix de ces heures est multiplié (journée de pic) ;
      negative  { date, type: negative, depth: 0.07, hours: [10, 16] } : prix NÉGATIFS (surplus d'énergie renouvelable, dimanche ensoleillé) :
                le prix vaut -depth x (0,35 à 1 selon l'heure, le plus bas au milieu de la plage), en €/kWh.
    """
    out = []
    for i, item in enumerate(p.get("events") or []):
        where = f"prices.{series_code}.events[{i}]"
        day = as_date(item.get("date")) if isinstance(item, dict) else None
        hours = item.get("hours") if isinstance(item, dict) else None
        if day is None or item.get("type") not in ("peak", "negative"):
            raise SimulationError(f"{where} : `date` (AAAA-MM-JJ) et `type` (peak | negative) obligatoires")
        if not (isinstance(hours, list) and len(hours) == 2 and all(isinstance(h, int) for h in hours) and 0 <= hours[0] < hours[1] <= 24):
            raise SimulationError(f"{where} : `hours` doit être [début, fin] avec 0 <= début < fin <= 24")
        event = {"date": day, "type": item["type"], "hours": (hours[0], hours[1])}
        if item["type"] == "peak":
            event["factor"] = _positive(item, "factor", where)
        else:
            event["depth"] = _positive(item, "depth", where)
        out.append(event)
    return out


def price_gaps(sim: dict, series_code: str, tz) -> list[tuple]:
    """Plages (début, fin) UTC où la série n'a AUCUNE valeur (`prices.<série>.gaps` : { from, hours | until }) : heures « sans prix »."""
    p = (sim.get("prices") or {}).get(series_code) or {}
    return [_span(item, f"prices.{series_code}.gaps[{i}]", tz) for i, item in enumerate(p.get("gaps") or [])]


def generate_prices(cfg: dict, sim: dict, start: dt.datetime, end: dt.datetime, *, with_gaps: bool = False):
    """Prix horaires simulés de [start, end[ pour les séries de prix de la configuration.

    Retourne (horodatages, {code de série: [prix]}). Une série sans modèle dans le fichier de
    simulation est ignorée (elle sera alimentée par un connecteur). Les ÉVÉNEMENTS de prix (pic, prix négatifs) font partie du prix ;
    les TROUS (`gaps`) ne sont posés que si `with_gaps` : la valeur de ces heures est alors `None` (rien à écrire en base).
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    seed = sim["seed"]
    overrides = weather_overrides(sim)
    timestamps = _hours(start, end)
    out = {}
    for series in cfg["price_series"]:
        p = (sim.get("prices") or {}).get(series["code"])
        if p is None:
            continue
        if len(p["shape"]) != 24:
            raise SimulationError(f"prices.{series['code']}.shape doit contenir 24 valeurs (une par heure)")
        events = price_events(p, series["code"], tz)
        gaps = price_gaps(sim, series["code"], tz) if with_gaps else []
        day_factor = {}
        values = []
        for ts in timestamps:
            local = ts.astimezone(tz)
            day = local.date()
            if day not in day_factor:
                r = random.Random(f"{seed}|price|{series['code']}|{day.isoformat()}")
                day_factor[day] = math.exp(r.gauss(0.0, p["day_sigma"]))
            sun, _ = _day_weather(seed, day, overrides)
            doy = day.timetuple().tm_yday
            level = p["level_base"] + p["seasonal_amplitude"] * math.cos(
                2 * math.pi * (doy - p["seasonal_peak_doy"]) / 365.0)
            solar_shape = min(1.0, _solar_kw(ts, 1.0, 1.0, 1.0))
            dip = 1.0 - p["solar_dip_depth"] * sun * solar_shape
            weekend = p["weekend_factor"] if local.isoweekday() >= 6 else 1.0
            r = random.Random(f"{seed}|price|{series['code']}|{ts.isoformat()}")
            price = level * day_factor[day] * p["shape"][local.hour] * weekend * dip + r.gauss(0.0, p["hour_noise"])
            for e in events:
                if e["date"] == day and e["hours"][0] <= local.hour < e["hours"][1]:
                    if e["type"] == "peak":
                        price *= e["factor"]
                    else:
                        a, b = e["hours"]
                        bell = math.sin(math.pi * (local.hour - a + 0.5) / (b - a))
                        price = -e["depth"] * (0.35 + 0.65 * bell) + r.gauss(0.0, p["hour_noise"] * 0.3)
            if any(begin <= ts < finish for begin, finish in gaps):
                values.append(None)
            else:
                values.append(round(price, 5))
        out[series["code"]] = values
    return timestamps, out


# ============================================================================ sources de valeur (capteurs simulés, relevés manuels)
SIMULATED_HARDWARE = {"simulated", "installed"}       # statut du matériel d'un capteur qui, dans la démo, est alimenté par le simulateur
INACTIVE_HARDWARE = {"planned", "faulty", "removed"}   # jamais de valeur : pas posé, en défaut, retiré


def tank_fed_flows(cfg: dict, sim: dict) -> set:
    """Flux qui vident un stock dont le niveau est simulé (`tanks:`) : citerne -> chaudière, silo de billes -> prémousseur.

    Le niveau du stock se déduit de ces mesures (tank_sim.py) : une coupure de communication ne peut pas les effacer sans fausser le niveau, ils restent écrits.
    """
    stocks = set((sim.get("tanks") or {}))
    return {f["code"] for f in cfg["flows"] if f["from"] in stocks}


def parse_data_gaps(cfg: dict, sim: dict, tz) -> list[dict]:
    """Coupures de communication planifiées (`data_gaps:`) -> [{code, label, begin, end, flows: {codes}}] (UTC).

    { code, label, from: "AAAA-MM-JJ HH:MM", hours | until, flows: all | [codes de flux] }. Pendant la coupure : aucune mesure n'est écrite pour ces flux
    (flux sans source : trou ; flux à sources : capteurs muets, les estimations prennent le relais). `all` = tous les flux simulés sauf ceux qui vident un
    stock suivi par un capteur de niveau (voir tank_fed_flows). Les valeurs vraies existent quand même (bilans, niveaux) : seule leur remontée manque.
    """
    out, codes = [], set()
    known = {f["code"] for f in cfg["flows"]}
    for i, item in enumerate(sim.get("data_gaps") or []):
        where = f"data_gaps[{i}]"
        if not isinstance(item, dict) or not item.get("code") or item["code"] in codes:
            raise SimulationError(f"{where} : `code` obligatoire et unique")
        codes.add(item["code"])
        begin, end = _span(item, where, tz)
        flows = item.get("flows", "all")
        if flows == "all":
            chosen = {c for c in known if c not in tank_fed_flows(cfg, sim)}
        elif isinstance(flows, list) and flows and all(c in known for c in flows):
            chosen = set(flows)
        else:
            raise SimulationError(f"{where} : `flows` doit valoir all ou lister des codes de flux de l'usine")
        out.append({"code": item["code"], "label": item.get("label") or item["code"], "begin": begin, "end": end, "flows": chosen})
    return out


def apply_data_gaps(cfg: dict, sim: dict, timestamps: list, series: dict) -> dict:
    """Copie de `series` ({flux: [quantités]}) avec `None` aux heures de coupure de communication : rien à écrire en base pour ces heures."""
    tz = ZoneInfo(cfg["site"]["timezone"])
    gaps = parse_data_gaps(cfg, sim, tz)
    if not gaps:
        return series
    out = {}
    for code, values in series.items():
        windows = [(g["begin"], g["end"]) for g in gaps if code in g["flows"]]
        out[code] = values if not windows else [None if any(b <= ts < e for b, e in windows) else v for ts, v in zip(timestamps, values)]
    return out


def sourced_flows(cfg: dict) -> dict:
    """{code du flux: [sources]} pour les flux de la configuration qui ont au moins une source (`sources:`)."""
    return {f["code"]: list(f["sources"]) for f in cfg["flows"]
            if isinstance(f, dict) and f.get("code") and isinstance(f.get("sources"), list) and f["sources"]}


def is_simulated_sensor(source: dict) -> bool:
    """Un capteur ACTIF alimenté par le simulateur : protocole `simulated`, ou matériel `simulated` / `installed` (la démo n'a pas de vrai matériel)."""
    if source.get("kind") != "sensor":
        return False
    status = source.get("status")
    if status in INACTIVE_HARDWARE:
        return False
    return source.get("protocol") == "simulated" or status in SIMULATED_HARDWARE


def _parse_local(value, tz) -> dt.datetime:
    """Instant UTC d'une date-heure du fichier de simulation (texte `AAAA-MM-JJ HH:MM`, date ou datetime ; sans fuseau = heure locale du site)."""
    if isinstance(value, dt.datetime):
        moment = value
    elif isinstance(value, dt.date):
        moment = dt.datetime.combine(value, dt.time(0))
    else:
        try:
            moment = dt.datetime.fromisoformat(str(value).strip())
        except ValueError as exc:
            raise SimulationError(f"date-heure illisible dans le fichier de simulation : {value!r} (attendu AAAA-MM-JJ HH:MM)") from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment.astimezone(UTC)


def sensor_models(cfg: dict, sim: dict) -> dict:
    """Modèle de chaque capteur simulé : {code de la source: {flow, bias, noise, outages: [(début, fin|None)], random}}.

    Paramètres lus dans `sensors:` du fichier de simulation (clé = code de la source) :
      bias    écart systématique relatif (0,02 = lit 2 % de trop) ; noise  écart-type relatif du bruit (tiré de (graine, capteur, heure)) ;
      outages pannes explicites : { from: "AAAA-MM-JJ HH:MM", hours: N } ou { from, until } ; SANS `hours` ni `until` : muet jusqu'à nouvel ordre ;
      random_outages : { probability_per_day: p, hours: [min, max] } : chaque jour local, une panne de min..max h (entre 6 h et 22 h)
                       est tirée de (graine, capteur, date), donc la même quel que soit le lot demandé ;
      bias_changes : [{ from: "AAAA-MM-JJ HH:MM", bias: x }] : à partir de cet instant le biais vaut x (capteur recalibré, ou qui se dérègle) ;
      `valid_from` / `valid_to` de la SOURCE dans le fichier d'usine : un capteur n'existe pas avant sa pose ni après son retrait (aucune valeur hors validité).
      `data_gaps` (coupures de communication, voir parse_data_gaps) rendent aussi les capteurs muets.
    Un code absent de la configuration (flux retiré depuis l'interface) est ignoré.
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    models = {}
    gaps = [(g["begin"], g["end"], g["flows"]) for g in parse_data_gaps(cfg, sim, tz)]
    for flow_code, sources in sourced_flows(cfg).items():
        for source in sources:
            if not is_simulated_sensor(source):
                continue
            code = source["code"]
            params = (sim.get("sensors") or {}).get(code) or {}
            bias, noise = params.get("bias", 0.0), params.get("noise", 0.0)
            if not isinstance(bias, (int, float)) or not isinstance(noise, (int, float)) or noise < 0 or bias <= -1:
                raise SimulationError(f"sensors.{code} : `bias` (> -1) et `noise` (>= 0) doivent être des nombres")
            outages = []
            for item in params.get("outages") or []:
                if not isinstance(item, dict) or "from" not in item:
                    raise SimulationError(f"sensors.{code}.outages : chaque panne doit avoir un `from`")
                begin = _parse_local(item["from"], tz)
                if item.get("hours") is not None:
                    if not isinstance(item["hours"], (int, float)) or item["hours"] <= 0:
                        raise SimulationError(f"sensors.{code}.outages : `hours` doit être un nombre positif")
                    finish = begin + dt.timedelta(hours=item["hours"])
                elif item.get("until") is not None:
                    finish = _parse_local(item["until"], tz)
                else:
                    finish = None
                outages.append((begin, finish))
            rnd = params.get("random_outages")
            if rnd is not None:
                lo, hi = (rnd.get("hours") or [2, 5]) if isinstance(rnd, dict) else (0, 0)
                p = rnd.get("probability_per_day") if isinstance(rnd, dict) else None
                if not isinstance(p, (int, float)) or not 0 <= p <= 1 or not (1 <= lo <= hi <= 16):
                    raise SimulationError(f"sensors.{code}.random_outages : `probability_per_day` (0..1) et `hours: [min, max]` (1..16) attendus")
            changes = []
            for j, item in enumerate(params.get("bias_changes") or []):
                new_bias = item.get("bias") if isinstance(item, dict) else None
                if not isinstance(item, dict) or "from" not in item or not isinstance(new_bias, (int, float)) or isinstance(new_bias, bool) or new_bias <= -1:
                    raise SimulationError(f"sensors.{code}.bias_changes[{j}] : `from` (AAAA-MM-JJ HH:MM) et `bias` (> -1) obligatoires")
                changes.append((_parse_local(item["from"], tz), float(new_bias)))
            changes.sort()
            valid_from = _parse_local(source["valid_from"], tz) if source.get("valid_from") is not None else None
            valid_to = _parse_local(source["valid_to"], tz) if source.get("valid_to") is not None else None
            models[code] = {"flow": flow_code, "bias": float(bias), "bias_changes": changes, "noise": float(noise), "outages": outages,
                            "random": rnd, "valid_from": valid_from, "valid_to": valid_to, "gaps": gaps}
    return models


def _random_outage_hours(seed, code: str, local_date: dt.date, rnd: dict) -> range | None:
    """Heures locales de la panne tirée au hasard pour ce jour (ou None) : fonction pure de (graine, capteur, date)."""
    r = random.Random(f"{seed}|outage|{code}|{local_date.isoformat()}")
    if r.random() >= rnd["probability_per_day"]:
        return None
    lo, hi = rnd.get("hours") or [2, 5]
    length = r.randint(lo, hi)
    first = r.randint(6, max(6, 22 - length))
    return range(first, first + length)


def sensor_bias_at(model: dict, ts: dt.datetime) -> float:
    """Biais du capteur à l'heure `ts` : celui du dernier `bias_changes` atteint, sinon le biais de départ."""
    bias = model["bias"]
    for begin, new_bias in model.get("bias_changes", ()):
        if ts >= begin:
            bias = new_bias
    return bias


def sensor_is_mute(model: dict, seed, code: str, ts: dt.datetime, tz) -> bool:
    """Vrai si le capteur simulé ne donne aucune valeur pour l'heure commençant à `ts` (panne simulée, hors validité, coupure de communication)."""
    if model.get("valid_from") is not None and ts < model["valid_from"]:
        return True
    if model.get("valid_to") is not None and ts >= model["valid_to"]:
        return True
    if any(begin <= ts < finish for begin, finish, _flows in model.get("gaps", ()) if model["flow"] in _flows):
        return True
    for begin, finish in model["outages"]:
        if ts >= begin and (finish is None or ts < finish):
            return True
    if model["random"] is not None:
        local = ts.astimezone(tz)
        hours = _random_outage_hours(seed, code, local.date(), model["random"])
        if hours is not None and local.hour in hours:
            return True
    return False


DRIFT_CHECK_DELAY = dt.timedelta(hours=25)       # la détection de dérive regarde 24 h : un changement de biais n'est visible qu'une journée entière après


def drift_checkpoints(cfg: dict, sim: dict) -> list:
    """[(instant UTC, code du flux)] où l'état d'un capteur simulé change (`bias_changes`) + 25 h : une journée entière après, la dérive est constatée (ou résolue).

    Un rattrapage d'historique (live.refresh_value_sources) y rejoue le calcul des sources du flux avec cet instant pour « maintenant », comme l'aurait fait la
    simulation en continu : une dérive s'ouvre après l'encrassement d'un capteur et se ferme après son recalibrage.
    """
    out = []
    for model in sensor_models(cfg, sim).values():
        for begin, _ in model.get("bias_changes", ()):
            out.append((begin + DRIFT_CHECK_DELAY, model["flow"]))
    return sorted(out)


def _is_computed(flow: dict) -> bool:
    return flow.get("mode") == "computed"


def unsourced_measured_flows(cfg: dict, series: dict | None = None) -> list[str]:
    """Flux `measured` SANS aucune source (ni capteur, ni estimation, ni relevé), parmi ceux du modèle (`series`) ou de toute la configuration.

    Règle de la démo (NOTES_L.md §A) : un tel flux n'a pas de valeur. Le simulateur n'en écrit aucune ; la liste sert à le dire (CLI).
    """
    sourced = sourced_flows(cfg)
    return [f["code"] for f in cfg["flows"] if not _is_computed(f) and f["code"] not in sourced and (series is None or f["code"] in series)]


def split_series(cfg: dict, series: dict, *, computed: bool = True) -> tuple[dict, dict]:
    """Sépare la sortie de `generate` : (séries à écrire DIRECTEMENT dans `measurement`, vérité des flux à sources).

    Directement : seulement les flux `computed` (pertes, livraisons : valeur déduite d'un bilan, aucune source possible). Un flux `measured`
    n'est JAMAIS écrit sans source : s'il en a, sa vérité reste ici (les capteurs simulés en tirent leur série) ; sinon il est laissé de côté
    (pas de valeur plutôt qu'une valeur sans origine : `unsourced_measured_flows`).
    `computed=False` (partie `computed` de la simulation désactivée, NOTES_O.md §11.1) : aucune série directe, ces flux restent sans valeur.
    """
    sourced = sourced_flows(cfg)
    direct = {f["code"] for f in cfg["flows"] if computed and _is_computed(f) and f["code"] not in sourced}
    return ({c: v for c, v in series.items() if c in direct}, {c: v for c, v in series.items() if c in sourced})


def generate_sensor_values(cfg: dict, sim: dict, timestamps: list, truth: dict) -> dict:
    """Valeurs des capteurs simulés : {code de la source: [valeur | None par heure]} (None = capteur muet, aucune ligne à écrire).

    valeur = vérité x (1 + biais + bruit), bruit tiré de (graine, capteur, horodatage) : mêmes valeurs en lot ou heure par heure.
    """
    tz = ZoneInfo(cfg["site"]["timezone"])
    seed = sim["seed"]
    out = {}
    for code, model in sensor_models(cfg, sim).items():
        quantities = truth.get(model["flow"])
        if quantities is None:
            continue
        values = []
        for ts, quantity in zip(timestamps, quantities):
            if sensor_is_mute(model, seed, code, ts, tz):
                values.append(None)
                continue
            gauss = random.Random(f"{seed}|sensor|{code}|{ts.isoformat()}").gauss(0.0, model["noise"]) if model["noise"] else 0.0
            values.append(round(max(0.0, quantity * (1.0 + sensor_bias_at(model, ts) + gauss)), 4))
        out[code] = values
    return out


def manual_sources(cfg: dict, sim: dict) -> dict:
    """{code de la source manuelle: (code du flux, paramètres de `manual_readings`)} pour les sources manuelles que le simulateur relève."""
    out = {}
    for flow_code, sources in sourced_flows(cfg).items():
        for source in sources:
            spec = (sim.get("manual_readings") or {}).get(source.get("code"))
            if source.get("kind") == "manual" and spec is not None:
                out[source["code"]] = (flow_code, spec)
    return out


def _reading_schedule(spec: dict, tz):
    """(première date de relevé, jour de la semaine, heure) d'après `manual_readings` : `epoch` = date du premier relevé, ou la première date suivante qui tombe ce jour-là."""
    weekday, hour = int(spec.get("weekday", 1)), int(spec.get("hour", 8))
    if not 1 <= weekday <= 7 or not 0 <= hour <= 23 or spec.get("epoch") is None:
        raise SimulationError("manual_readings : `epoch` (date) obligatoire, `weekday` 1..7, `hour` 0..23")
    day = as_date(spec["epoch"])
    return day + dt.timedelta(days=(weekday - day.isoweekday()) % 7), hour


def first_reading_time(spec: dict, tz) -> dt.datetime:
    day, hour = _reading_schedule(spec, tz)
    return dt.datetime.combine(day, dt.time(hour), tzinfo=tz).astimezone(UTC)


def manual_reading_times(spec: dict, tz, start: dt.datetime, end: dt.datetime) -> list:
    """Instants (UTC) des relevés hebdomadaires dont la plage [start, end] a besoin : le dernier relevé <= start (il couvre le début) puis tous ceux <= end.

    Relevé = `weekday` (ISO, défaut 1 = lundi) à `hour` (heure locale, défaut 8), à partir de `epoch`. Fonction pure : ne dépend ni de la base ni de la plage choisie.
    """
    day, hour = _reading_schedule(spec, tz)
    skipped = {as_date(d) for d in spec.get("skip") or []}            # relevés OUBLIÉS (jamais faits) : le suivant couvre un intervalle plus long
    times = []
    while True:
        moment = dt.datetime.combine(day, dt.time(hour), tzinfo=tz).astimezone(UTC)
        if moment > _floor_hour(end):
            break
        if day not in skipped:
            times.append(moment)
        day += dt.timedelta(days=7)
    before = [t for t in times if t <= _floor_hour(start)]
    return times if not before else times[times.index(before[-1]):]


def manual_indices(cfg: dict, sim: dict, source_code: str, times: list) -> dict:
    """Index CUMULÉ du compteur aux instants `times` : {instant: index}. index = index de départ + vérité cumulée depuis le premier relevé.

    Calculé depuis le premier relevé (`epoch`), toujours de la même façon : la valeur d'un relevé ne dépend ni de la plage générée ni de l'heure du calcul.
    """
    flow_code, spec = manual_sources(cfg, sim)[source_code]
    tz = ZoneInfo(cfg["site"]["timezone"])
    first = first_reading_time(spec, tz)
    last = max(times)
    start_index, decimals = float(spec.get("start_index", 0.0)), int(spec.get("decimals", 1))
    if last <= first:
        return {t: round(start_index, decimals) for t in times}
    stamps, series = generate(cfg, sim, first, last, strict=False)
    values = series.get(flow_code)
    if values is None:
        return {}
    cumulative, total = [0.0], 0.0
    for v in values:
        total += v
        cumulative.append(total)
    return {t: round(start_index + cumulative[max(0, int((t - first) / HOUR))], decimals) for t in times if t >= first}


def write_manual_readings(conn, cfg: dict, sim: dict, start: dt.datetime, end: dt.datetime) -> dict:
    """Écrit les relevés d'index manquants des sources manuelles simulées pour la plage [start, end] ; retourne {source: [instants NOUVEAUX]}.

    Un relevé déjà en base (même saisi à la main dans l'application) n'est jamais modifié. À appeler dans la transaction de la plage.
    """
    out = {}
    manual = manual_sources(cfg, sim)
    if not manual:
        return out
    tz = ZoneInfo(cfg["site"]["timezone"])
    with conn.cursor() as cur:
        cur.execute("SELECT code, source_id FROM flow_source WHERE code = ANY(%s)", (list(manual),))
        ids = dict(cur.fetchall())
        missing = sorted(set(manual) - set(ids))
        if missing:
            raise SimulationError(f"sources absentes de la base : {', '.join(missing)}. Charge d'abord la configuration : flowmon load-config <fichier>.")
        for code, (_, spec) in manual.items():
            wanted = manual_reading_times(spec, tz, start, end)
            cur.execute("SELECT ts FROM flow_source_reading WHERE source_id = %s AND ts = ANY(%s)", (ids[code], wanted))
            have = {row[0] for row in cur.fetchall()}
            todo = [t for t in wanted if t not in have]
            if not todo:
                continue
            indices = manual_indices(cfg, sim, code, todo)
            for t in todo:
                if t in indices:
                    cur.execute("""INSERT INTO flow_source_reading (source_id, ts, index_value, origin) VALUES (%s, %s, %s, 'simulated')
                                   ON CONFLICT (source_id, ts) DO NOTHING""", (ids[code], t, indices[t]))
                    out.setdefault(code, []).append(t)
    return out


def write_source_values(conn, timestamps, values, origin="simulated", overwrite=True) -> int:
    """Écrit les séries des capteurs simulés dans `flow_source_value` (qualité 0) et retourne le nombre de lignes. Une valeur `None` n'écrit rien.

    `overwrite=True` (rejeu de `flowmon simulate`) : les anciennes valeurs simulées de la plage sont d'abord effacées (une panne ajoutée
    ou retirée dans le fichier de simulation est donc bien rejouée), puis upsert. `False` (simulation en continu) : `ON CONFLICT DO NOTHING`.
    """
    if not values:
        return 0
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT code, source_id FROM flow_source WHERE code = ANY(%s)", (list(values),))
        ids = dict(cur.fetchall())
        missing = sorted(set(values) - set(ids))
        if missing:
            raise SimulationError(f"sources absentes de la base : {', '.join(missing)}. Charge d'abord la configuration : flowmon load-config <fichier>.")
        if overwrite and timestamps:
            cur.execute("DELETE FROM flow_source_value WHERE source_id = ANY(%s) AND origin = %s AND ts >= %s AND ts <= %s",
                        (list(ids.values()), origin, timestamps[0], timestamps[-1]))
        rows = [(ids[code], ts, quantity, origin) for code, quantities in values.items()
                for ts, quantity in zip(timestamps, quantities) if quantity is not None]
        on_conflict = "DO UPDATE SET quantity = EXCLUDED.quantity, quality = 0, origin = EXCLUDED.origin" if overwrite else "DO NOTHING"
        cur.executemany(f"""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin) VALUES (%s, %s, %s, 0, %s)
                            ON CONFLICT (source_id, ts) {on_conflict}""", [(i, t, q, o) for i, t, q, o in rows])
    return len(rows)


def purge_direct_measurements(conn, cfg: dict, start: dt.datetime, end: dt.datetime) -> int:
    """Rejeu de `flowmon simulate` : efface les anciennes mesures DIRECTES simulées (`source_id IS NULL`) des flux `measured`.

    Règle de la démo (NOTES_L.md §A) : un flux mesuré n'a de valeur que par ses sources. Une base créée avant (sans sources, ou avant que tous les
    flux mesurés en aient) contient la vérité de ces flux dans `measurement` ; le résolveur n'écrase jamais une mesure directe, il faut donc la
    retirer pour que la valeur de référence vienne des capteurs simulés. Les flux `computed` (pertes, livraisons) gardent leurs lignes ; les mesures
    d'une autre origine (vraie mesure de capteur) ne sont pas touchées.
    """
    codes = [f["code"] for f in cfg["flows"] if not _is_computed(f)]
    if not codes:
        return 0
    with conn.cursor() as cur:
        cur.execute("""DELETE FROM measurement m USING flow f WHERE f.flow_id = m.flow_id AND f.code = ANY(%s)
                       AND m.source_id IS NULL AND m.origin = 'simulated' AND m.ts >= %s AND m.ts < %s""", (codes, start, end))
        return cur.rowcount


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
                for code, quantities in series.items() for ts, quantity in zip(timestamps, quantities) if quantity is not None]   # None = coupure de communication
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
                for code, values in prices.items() for ts, price in zip(timestamps, values) if price is not None]    # None = trou (heure sans prix)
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
