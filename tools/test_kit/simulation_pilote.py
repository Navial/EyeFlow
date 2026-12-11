#!/usr/bin/env python3
"""Simulation de l'usine pilote : une usine COHÉRENTE (bilans d'énergie, d'eau, de matière) jouée par des capteurs.

Qui envoie quoi (voir aussi `plan`) :
  * Home Assistant (Raspberry Pi + collecteur) : le niveau de la citerne de mazout (paquet `flowmon_citerne.yaml`) et 26 capteurs simulés (paquet
    `flowmon_usine.yaml`, généré par la commande `ha-paquet`). Trois se taisent à heures fixes (« bascules » : le flux passe sur son secours ou son estimation),
    un lit 25 % trop haut (dérive). Chaque capteur est une fonction du temps : aucun état à initialiser.
  * à la main dans l'application : livraison et jauge du sel, relevé du compteur d'eau de ville (le script sait aussi les saisir).
  Pour flowmon, ce sont des relevés réels (pas de pastille « simulé »). Usine concernée : `usine_pilote`, jamais une usine cliente.

Le script lui-même sert à : générer le paquet HA (`ha-paquet`), la liste du collecteur (`collecteur`), contrôler les valeurs de HA (`valeurs-ha`), et contrôler
flowmon (`verifier`). Facultatif : `historique` / `continuer --avec-ha` rejouent ce que HA enverra (HA ne remonte pas le passé d'avant son installation,
et `continuer` remplace HA s'il est éteint).

Commandes (PowerShell, depuis la racine du dépôt ; jeton `fmi_…` de l'usine pilote dans la variable FLOWMON_INGEST_TOKEN) :
    python tools\\test_kit\\simulation_pilote.py ha-paquet > collector\\ha-simulation\\flowmon_usine.yaml
    python tools\\test_kit\\simulation_pilote.py plan | valeurs-ha | collecteur
    python tools\\test_kit\\simulation_pilote.py --url https://bepos.be --email ... --password ... verifier --hours 168
    python tools\\test_kit\\simulation_pilote.py --url https://bepos.be historique --days 7 --avec-ha --email ... --password ...      # facultatif

Bibliothèque standard seulement (Python 3.9 ou plus récent ; `pip install tzdata` sous Windows si le fuseau Europe/Brussels est introuvable).
Les valeurs sont des EXEMPLES FICTIFS. Aucun secret dans ce fichier : jeton et mot de passe viennent des options ou de l'environnement.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:                                   # pragma: no cover
    ZoneInfo = None

try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
STEP = dt.timedelta(minutes=5)
PROJECT = "usine_pilote"
CHUNK = 2000
WEEK_HOURS = 168

# Calendrier du modèle : un lundi 00:00 (heure locale « naïve ») fixé UNE FOIS POUR TOUTES : les index des capteurs en dépendent (ne jamais le changer).
EPOCH = dt.datetime(2026, 10, 5)
EPOCH_SECONDS = int((EPOCH - dt.datetime(1970, 1, 1)).total_seconds())      
TEXTURE = (1.00, 1.02, 0.99, 1.01, 0.98, 1.00, 1.02, 0.99, 1.01, 0.98, 1.00, 1.00)   # 12 pas de 5 minutes ; moyenne EXACTEMENT 1 : l'heure garde sa valeur

# ---------------------------------------------------------------------------------------------------------- usine (valeurs fictives)
CAPACITY_SILO_KG = 12000.0
SILO_KG_PER_PCT = CAPACITY_SILO_KG / 100.0            # facteur du capteur de niveau du silo (flowmon)
SILO_FILL_PCT = 90.0                                  # le camion remplit le silo à 90 %
SILO_DELIVERIES = (1 * 24 + 10, 4 * 24 + 10)          # mardi 10 h et vendredi 10 h (heure de la semaine)
AIR_PER_KWH = 9.0                                     # m3 d'air par kWh du compresseur (rendement nominal de l'usine pilote)
AIR_LEAKS = 55.0                                      # m3/h de fuites (audit ultrasons fictif) : constant, jour et nuit
SPIKE_HOW = 1 * 24 + 15                               # mardi 15 h : pic du compresseur (41,5 kWh pour un maximum déclaré de 37)
SPIKE_KWH = 41.5
FORCED_ON = (6 * 24 + 1, 6 * 24 + 5)                  # dimanche 1 h à 5 h : la formeuse reste en marche (consommation hors ouverture)
FORCED_ON_KWH = 12.0

# Capteurs de Home Assistant (stateless) : code flowmon -> (entité HA, unité, nom). L'entité est déduite du nom (HA : sans accents, minuscules, « _ »).
def slug(name: str) -> str:
    import unicodedata
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return "".join(c if c.isalnum() else "_" for c in plain).strip("_").replace("__", "_")


_HA_NAMES = {                                          # code -> (nom affiché dans HA, unité HA)
    "debitmetre_mazout": ("Débit mazout chaudière", "L/h"),
    "cpt_vapeur_formeuse": ("Débit vapeur formeuse", "kg/h"),
    "cpt_compresseur_elec": ("Énergie compresseur", "kWh"),
    "niv_silo_pse_brut": ("Niveau silo billes brutes", "%"),
    "cpt_vapeur_premousseur": ("Débit vapeur prémousseur", "kg/h"),
    "cpt_air_premousseur": ("Débit air prémousseur", "m³/h"),
    "cpt_billes_brutes_sortie": ("Débit billes brutes", "kg/h"),
    "cpt_billes_preexpansees_entree": ("Débit billes préexpansées entrée", "kg/h"),
    "cpt_billes_preexpansees_sortie": ("Débit billes préexpansées sortie", "kg/h"),
    "cpt_pesage_expedition": ("Débit expédition", "kg/h"),
    "pesage_rebuts_formeuse": ("Débit rebuts formeuse", "kg/h"),
    "cpt_sel_adoucisseur": ("Débit sel adoucisseur", "kg/h"),
    "cpt_circuit_retour": ("Débit retour circuit", "m³/h"),
    "cpt_chaudiere_elec": ("Énergie chaudière", "kWh"),
    "cpt_osmoseur_elec": ("Énergie osmoseur", "kWh"),
    "cpt_premousseur_elec": ("Énergie prémousseur", "kWh"),
    "cpt_formeuse_elec": ("Énergie formeuse", "kWh"),
    "cpt_pv_production": ("Compteur production solaire", "kWh"),
    "cpt_pv_injection": ("Compteur injection réseau", "kWh"),
    "cpt_reseau": ("Compteur réseau principal", "kWh"),
    "cpt_reseau_secours": ("Compteur réseau secours", "kWh"),
    "cpt_eau_pluie": ("Index eau de pluie", "m³"),
    "cpt_eau_douce_osmoseur": ("Index eau douce osmoseur", "m³"),
    "cpt_appoint_circuit": ("Index appoint circuit", "m³"),
    "cpt_rejet_regeneration": ("Index rejet régénération", "m³"),
    "cpt_rejet_concentrat": ("Index rejet concentrat", "m³"),
}
HA_SENSORS = {code: ("sensor." + slug(name), unit, name) for code, (name, unit) in _HA_NAMES.items()}
CITERNE = ("sensor.niveau_citerne_mazout", "%", "niv_citerne_mazout")           # déjà en place (flowmon_citerne.yaml)

# Capteurs de flux simulés par ce script : code -> (nature, clé du modèle, index de départ ; None pour un débit)
PERIODIC = {
    "debitmetre_mazout": ("rate", "mazout", None),
    "cpt_vapeur_formeuse": ("rate", "vapeur_formeuse", None),
    "cpt_compresseur_elec": ("index", "compresseur", 152340.0),
    "cpt_vapeur_premousseur": ("rate", "vapeur_premousseur", None),
    "cpt_air_premousseur": ("rate", "air_premousseur", None),
    "cpt_billes_brutes_sortie": ("rate", "billes_brutes", None),
    "cpt_billes_preexpansees_entree": ("rate", "preexp_entree", None),
    "cpt_billes_preexpansees_sortie": ("rate", "preexp_sortie", None),
    "cpt_pesage_expedition": ("rate", "expedition", None),
    "pesage_rebuts_formeuse": ("rate", "rebuts_formeuse", None),
    "cpt_sel_adoucisseur": ("rate", "sel", None),
    "cpt_circuit_retour": ("rate", "circuit", None),
    "cpt_chaudiere_elec": ("index", "chaudiere_elec", 61200.0),
    "cpt_osmoseur_elec": ("index", "osmoseur_elec", 18440.0),
    "cpt_premousseur_elec": ("index", "premousseur_elec", 20480.0),
    "cpt_formeuse_elec": ("index", "formeuse_elec", 98760.0),
    "cpt_eau_pluie": ("index", "pluie", 3120.5),
    "cpt_eau_douce_osmoseur": ("index", "douce_osmoseur", 5210.2),
    "cpt_appoint_circuit": ("index", "appoint", 880.4),
    "cpt_rejet_regeneration": ("index", "regen", 4321.5),
    "cpt_rejet_concentrat": ("index", "concentrat", 2210.7),
}
PERIODIC.update({                                      # solaire et réseau : une semaine type (météo moyenne), donc périodiques eux aussi
    "cpt_pv_production": ("index", "pv", 48210.0),
    "cpt_pv_injection": ("index", "pv_injection", 12300.0),
    "cpt_reseau": ("index", "reseau", 884120.0),
    "cpt_reseau_secours": ("index", "reseau_secours", 884130.0),
})
CITY_WATER_BASE = 18250.0                              # index du compteur d'eau de ville (relevé à la main)
CITY_WATER_SOURCE = "rel_eau_ville_index"
SALT_STOCK = "stock_sel"

# Silences (bascules) : capteur -> [(début, fin)] en heures de la semaine locale (lundi 0 h = 0). Pendant ce temps le script n'envoie RIEN pour lui.
SILENCES = {
    "cpt_reseau": [(2 * 24 + 9, 2 * 24 + 15)],                        # mercredi 9 h-15 h : le compteur de secours prend le relais
    "cpt_chaudiere_elec": [(3 * 24 + 14, 4 * 24 + 7)],                # jeudi 14 h -> vendredi 7 h : l'estimation « puissance nominale » prend le relais
    "cpt_eau_douce_osmoseur": [(0 * 24 + 10, 0 * 24 + 14)],           # lundi 10 h-14 h : l'estimation « ratio de l'eau osmosée » prend le relais
}
# Dérives : capteur -> [(début, fin, facteur)] : le capteur lit trop haut, l'écart avec l'estimation dépasse la tolérance de 15 %.
# Toute la semaine : flowmon ne juge la dérive que sur les dernières 24 h, une dérive permanente est donc visible à tout moment.
DRIFTS = {
    "cpt_air_premousseur": [(0, WEEK_HOURS, 1.25)],                    # débitmètre d'air mal étalonné : +25 % (l'estimation lit 20 % de moins)
}


# ================================================================================================================ temps
def local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("Europe/Brussels")
        except Exception:                             # tzdata absent (Windows sans paquet tzdata)
            pass
    print("Avertissement : fuseau Europe/Brussels introuvable (pip install tzdata) : décalage fixe +01:00 utilisé.")
    return dt.timezone(dt.timedelta(hours=1))


def naive_local(t: dt.datetime, tz) -> dt.datetime:
    """Heure locale de l'usine sans fuseau : ce que voit Home Assistant (`now()`), et la base de TOUT le modèle."""
    return t.astimezone(tz).replace(tzinfo=None)


def from_naive_local(loc: dt.datetime, tz) -> dt.datetime:
    return loc.replace(tzinfo=tz).astimezone(UTC)


def hours_of_week(loc: dt.datetime) -> tuple[int, int, float]:
    """(semaines depuis l'origine, heure de la semaine 0..167, fraction de l'heure) : MÊME calcul que le gabarit de Home Assistant."""
    seconds = (loc - EPOCH).total_seconds()
    week = int(seconds // 604800)
    inside = seconds % 604800
    return week, int(inside // 3600), (inside % 3600) / 3600.0


def hour_label(how: float) -> str:
    day = ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")[int(how // 24)]
    return f"{day} {int(how % 24):02d} h"


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).replace(microsecond=0).isoformat()


# ================================================================================================================ modèle de la semaine
def _wob(how: int, k: float) -> float:
    """Variation déterministe de ±3 % selon l'heure de la semaine."""
    return 1.0 + 0.03 * math.sin(how * 1.7 + k)


# ================================================================================================================ solaire
PV_WEATHER = 0.55                                      # ensoleillement moyen (0,1 à 1) de la semaine type


def _weather(day: dt.date) -> float:
    """Ensoleillement du jour (0,1 à 1) : pseudo-aléatoire déterministe."""
    x = math.sin(day.toordinal() * 12.9898) * 43758.5453
    u = abs(x) - math.floor(abs(x))
    return 0.1 + 0.9 * u * u


def pv_kwh(hour_start: dt.datetime, weather: float | None = None) -> float:
    """Production solaire (kWh) de l'heure : 99 kWc, saison, météo du jour, cloche d'ensoleillement."""
    doy = hour_start.timetuple().tm_yday
    season = math.cos(2 * math.pi * (doy + 10) / 365.0)
    length = 12.25 - 4.35 * season                                     # durée du jour (h) : ~8 h en décembre, ~16,6 h en juin
    peak = 0.585 - 0.265 * season                                      # fraction de la puissance crête à midi par ciel clair
    mid = hour_start.hour + 0.5
    x = (mid - (12.0 - length / 2.0)) / length
    if not 0.0 < x < 1.0:
        return 0.0
    return round(99.0 * peak * (_weather(hour_start.date()) if weather is None else weather) * math.sin(math.pi * x) ** 1.2, 3)


def week_quantities(how: int) -> dict:
    """Quantités de l'heure `how` de la semaine, dans l'unité de chaque capteur (kWh, m3, kg, L par heure). Les bilans sont exacts par construction."""
    wd, hr = divmod(how, 24)
    work = wd < 5
    boil = work and 4 <= hr < 22                      # chaudière, osmoseur : horaires d'ouverture
    form = work and 6 <= hr < 22                      # formeuse
    pre = work and 4 <= hr < 16                       # prémousseur
    w1 = _wob(how, 1.0) if pre else 1.0               # facteur de la ligne « billes » (prémousseur)
    w2 = _wob(how, 2.0) if form else 1.0              # facteur de la ligne « pièces » (formeuse)
    q = {}
    # --- matière : tout découle du débit de billes brutes (prémousseur) et du débit vers la formeuse
    q["billes_brutes"] = 234.3 * w1 if pre else 0.0
    q["preexp_entree"] = 0.99 * q["billes_brutes"]                       # 1 % de pertes de matière au prémousseur
    q["preexp_sortie"] = 174.0 * w2 if form else 0.0
    q["expedition"] = 0.97 * q["preexp_sortie"]                          # 3 % de rebuts à la formeuse
    q["rebuts_formeuse"] = 0.03 * q["preexp_sortie"]
    # --- vapeur et mazout
    q["mazout"] = 32.0 if boil else 0.0                                  # débit EXACTEMENT celui de la citerne simulée par Home Assistant
    q["vapeur_formeuse"] = 264.0 * w2 if form else 0.0
    q["vapeur_premousseur"] = 120.0 * w1 if pre else 0.0
    # --- air comprimé et électricité
    air_formeuse = 115.0 * w2 if form else 0.0
    q["air_premousseur"] = 82.0 * w1 if pre else 0.0
    q["compresseur"] = (AIR_LEAKS + air_formeuse + q["air_premousseur"]) / AIR_PER_KWH
    if how == SPIKE_HOW:
        q["compresseur"] = SPIKE_KWH
    q["chaudiere_elec"] = (4.4 if boil else 3.0) * _wob(how, 3.0)
    q["osmoseur_elec"] = (2.4 if boil else 0.15) * _wob(how, 4.0)
    q["premousseur_elec"] = 14.5 * w1 if pre else 0.8
    q["formeuse_elec"] = 22.0 * w2 if form else 1.2
    if FORCED_ON[0] <= how < FORCED_ON[1]:
        q["formeuse_elec"] = FORCED_ON_KWH
    # --- eau (m3/h) : l'osmoseur alimente la chaudière (0,368 m3/h de vapeur à remplacer) avec 73 % de rendement
    q["douce_osmoseur"] = 0.504 if boil else 0.0
    q["concentrat"] = 0.136 if boil else 0.0
    q["appoint"] = 0.03 if form else 0.0
    regen = wd in (0, 2, 4) and hr == 5                                  # régénération de l'adoucisseur lundi, mercredi, vendredi à 5 h
    q["regen"] = 0.9 if regen else 0.0
    q["sel"] = 14.0 if regen else 0.0                                    # kg de sel par régénération
    q["pluie"] = 0.20 if boil else 0.0
    q["circuit"] = 2.9 * w2 if form else 0.0
    q["ville"] = q["douce_osmoseur"] + q["appoint"] + q["regen"] - q["pluie"]
    # --- solaire (journée type de décembre, météo moyenne) : le solaire alimente d'abord l'usine, le surplus part sur le réseau
    load = q["compresseur"] + q["chaudiere_elec"] + q["osmoseur_elec"] + q["premousseur_elec"] + q["formeuse_elec"]
    pv = pv_kwh(dt.datetime(2026, 12, 10, hr), PV_WEATHER)
    used = min(pv, load)
    q["pv"] = used
    q["pv_injection"] = pv - used
    q["reseau"] = load - used
    q["reseau_secours"] = (load - used) * 1.004                          # compteur de secours : lit 0,4 % de plus
    return q


def _build_tables() -> dict:
    keys = list(week_quantities(0))
    rows = [week_quantities(h) for h in range(WEEK_HOURS)]
    return {k: [round(r[k], 4) for r in rows] for k in keys}              # tables ARRONDIES : Python et Home Assistant lisent les mêmes nombres


TABLE = _build_tables()


def _cumulative(values: list[float]) -> list[float]:
    out, total = [0.0], 0.0
    for v in values:
        total += v
        out.append(round(total, 6))                  # arrondi comme dans le gabarit de HA : mêmes nombres des deux côtés
    return out


CUM = {k: _cumulative(v) for k, v in TABLE.items()}           # CUM[k][how] = quantité de la semaine avant l'heure `how` ; CUM[k][168] = total de la semaine
WEEK_TOTAL = {k: c[WEEK_HOURS] for k, c in CUM.items()}


def silo_level_pct(how: int, frac: float) -> float:
    """Niveau du silo de billes brutes (%) : plein à 90 % à chaque livraison, puis consommation du prémousseur."""
    pos = how + frac
    consumed = CUM["billes_brutes"][how] + frac * TABLE["billes_brutes"][how]
    last = max((d for d in SILO_DELIVERIES if d <= pos), default=None)
    if last is None:                                    # dernière livraison = celle de la semaine précédente
        base = CUM["billes_brutes"][SILO_DELIVERIES[-1]] - WEEK_TOTAL["billes_brutes"]
    else:
        base = CUM["billes_brutes"][last]
    return round(SILO_FILL_PCT - (consumed - base) / SILO_KG_PER_PCT, 3)


# ================================================================================================================ valeur d'un capteur
def silent(code: str, how: float) -> bool:
    return any(a <= how < b for a, b in SILENCES.get(code, ()))


def drift(code: str, how: float) -> float:
    for a, b, factor in DRIFTS.get(code, ()):
        if a <= how < b:
            return factor
    return 1.0


def value_at(code: str, t: dt.datetime, tz) -> float | None:
    """Valeur envoyée par le capteur `code` à l'instant `t` (UTC), ou None s'il se tait à ce moment."""
    loc = naive_local(t, tz)
    week, how, frac = hours_of_week(loc)
    if silent(code, how + frac):
        return None
    if code == "niv_silo_pse_brut":
        return silo_level_pct(how, frac)
    nature, key, base = PERIODIC[code]
    if nature == "rate":
        return round(TABLE[key][how] * TEXTURE[loc.minute // 5] * drift(code, how + frac), 3)
    return round(base + week * WEEK_TOTAL[key] + CUM[key][how] + frac * TABLE[key][how], 3)


def city_water_index(loc: dt.datetime) -> float:
    week, how, frac = hours_of_week(loc)
    return round(CITY_WATER_BASE + week * WEEK_TOTAL["ville"] + CUM["ville"][how] + frac * TABLE["ville"][how], 3)


def salt_consumed(a: dt.datetime, b: dt.datetime) -> float:
    """Sel (kg) consommé entre deux heures locales (naïves)."""
    def cum(loc):
        week, how, frac = hours_of_week(loc)
        return week * WEEK_TOTAL["sel"] + CUM["sel"][how] + frac * TABLE["sel"][how]
    return cum(b) - cum(a)


def sim_codes(with_ha: bool) -> list[str]:
    return (list(PERIODIC) + ["niv_silo_pse_brut"]) if with_ha else []


def readings_between(codes, start: dt.datetime, end: dt.datetime, tz) -> list[dict]:
    """Lectures toutes les 5 minutes pour chaque capteur de `codes`, de `start` (arrondi au pas) à `end` inclus."""
    t = start.astimezone(UTC).replace(second=0, microsecond=0)
    t -= dt.timedelta(minutes=t.minute % 5)
    if t < start.astimezone(UTC):
        t += STEP
    out = []
    while t <= end:
        for code in codes:
            v = value_at(code, t, tz)
            if v is not None:
                out.append({"sensor": code, "ts": iso(t), "value": v})
        t += STEP
    return out


# ================================================================================================================ Home Assistant : paquet généré
def _fmt(values) -> str:
    return "[" + ", ".join(f"{v:g}" if v == int(v) else repr(round(v, 6)) for v in values) + "]"


def _prelude(indent: str) -> str:
    lines = [
        "{%- set L = now().timestamp() + now().utcoffset().total_seconds() - " + str(EPOCH_SECONDS) + " -%}",
        "{%- set wk = (L // 604800) | int -%}",
        "{%- set how = ((L % 604800) // 3600) | int -%}",
        "{%- set frac = (L % 3600) / 3600 -%}",
    ]
    return "\n".join(indent + line for line in lines)


def ha_template_rate(key: str, indent: str, factor: float = 1.0) -> str:
    mult = "" if factor == 1.0 else f" * {factor!r}"
    return "\n".join([
        _prelude(indent),
        indent + "{%- set Q = " + _fmt(TABLE[key]) + " -%}",
        indent + "{%- set TEX = " + _fmt(TEXTURE) + " -%}",
        indent + "{{ (Q[how] * TEX[(now().minute // 5) % 12]" + mult + ") | round(3) }}",
    ])


def ha_availability(code: str, indent: str) -> str | None:
    """Gabarit « disponible » : faux pendant les silences (bascules) ; HA met alors le capteur « indisponible » et le collecteur n'envoie rien."""
    if code not in SILENCES:
        return None
    cond = " or ".join(f"(how >= {a} and how < {b})" for a, b in SILENCES[code])
    return "\n".join([_prelude(indent), indent + "{{ not (" + cond + ") }}"])


def whole_week_drift(code: str) -> float:
    for a, b, f in DRIFTS.get(code, ()):
        if (a, b) != (0, WEEK_HOURS):
            raise ValueError(f"{code} : le paquet HA ne gère que les dérives de toute la semaine")
        return f
    return 1.0


def ha_template_index(key: str, base: float, indent: str) -> str:
    return "\n".join([
        _prelude(indent),
        indent + "{%- set Q = " + _fmt(TABLE[key]) + " -%}",
        indent + "{%- set C = " + _fmt(CUM[key][:WEEK_HOURS]) + " -%}",
        indent + "{{ (" + repr(base) + " + wk * " + repr(WEEK_TOTAL[key]) + " + C[how] + frac * Q[how]) | round(3) }}",
    ])


def ha_template_silo(indent: str) -> str:
    cum = CUM["billes_brutes"]
    return "\n".join([
        _prelude(indent),
        indent + "{%- set Q = " + _fmt(TABLE["billes_brutes"]) + " -%}",
        indent + "{%- set C = " + _fmt(cum[:WEEK_HOURS]) + " -%}",
        indent + "{%- set pos = how + frac -%}",
        indent + "{%- set eaten = C[how] + frac * Q[how] -%}",
        indent + "{%- if pos >= " + str(SILO_DELIVERIES[1]) + " -%}{% set base = C[" + str(SILO_DELIVERIES[1]) + "] -%}",
        indent + "{%- elif pos >= " + str(SILO_DELIVERIES[0]) + " -%}{% set base = C[" + str(SILO_DELIVERIES[0]) + "] -%}",
        indent + "{%- else -%}{% set base = C[" + str(SILO_DELIVERIES[1]) + "] - " + repr(WEEK_TOTAL["billes_brutes"]) + " -%}{% endif -%}",
        indent + "{{ (" + repr(SILO_FILL_PCT) + " - (eaten - base) / " + repr(SILO_KG_PER_PCT) + ") | round(3) }}",
    ])


def ha_package() -> str:
    pad = " " * 10
    rows = "\n".join(f"#   {ent:<42} {unit:<5} {code}" for code, (ent, unit, _n) in HA_SENSORS.items())
    head = f"""# =====================================================================
# Home Assistant : les {len(HA_SENSORS)} capteurs simulés de l'usine pilote flowmon (paquet « packages ») — FICHIER GÉNÉRÉ, ne pas modifier à la main.
# Régénérer : python tools/test_kit/simulation_pilote.py ha-paquet > collector/ha-simulation/flowmon_usine.yaml
#
# Chaque capteur est une FONCTION DU TEMPS (heure locale de HA) : aucun état, rien à initialiser, rien à perdre au redémarrage.
# Une usine cohérente (bilans d'énergie, d'eau et de matière) sur une semaine type. Trois capteurs se taisent à heures fixes (« indisponible » : le flux
# passe sur son secours ou son estimation) et un lit 25 % trop haut (dérive). Un rapport toutes les 5 minutes. Le fuseau de HA doit être Europe/Brussels.
# Valeurs : EXEMPLES FICTIFS. Rien de secret ici.
#   entité HA                                  unité code flowmon
{rows}
# =====================================================================

template:
  - triggers:
      - trigger: time_pattern
        minutes: "/5"
    sensor:
"""
    blocks = []
    for code, (entity, unit, name) in HA_SENSORS.items():
        uid = "flowmon_" + entity.split(".", 1)[1]
        lines = [f'      - name: "{name}"', f"        unique_id: {uid}", f'        unit_of_measurement: "{unit}"']
        avail = ha_availability(code, pad)
        if code == "niv_silo_pse_brut":
            lines.append("        state_class: measurement")
            body = ha_template_silo(pad)
        else:
            nature, key, base = PERIODIC[code]
            if nature == "index":
                lines.append("        state_class: total_increasing")
                lines.append("        device_class: " + ("energy" if unit == "kWh" else "water"))
                body = ha_template_index(key, base, pad)
            else:
                lines.append("        state_class: measurement")
                body = ha_template_rate(key, pad, whole_week_drift(code))
        if avail:
            lines += ["        availability: >-", avail]
        lines += ["        state: >-", body]
        blocks.append("\n".join(lines))
    return head + "\n".join(blocks) + "\n"


def collector_sensors() -> list[dict]:
    """Correspondances du collecteur : la citerne (déjà en place) et les capteurs du paquet."""
    out = [{"entity_id": CITERNE[0], "sensor": CITERNE[2], "unit": CITERNE[1]}]
    out += [{"entity_id": e, "sensor": code, "unit": unit} for code, (e, unit, _name) in HA_SENSORS.items()]
    return out


# ================================================================================================================ HTTP
class Api:
    def __init__(self, base: str, token: str | None, project: str):
        self.base, self.token, self.project, self.cookie = base.rstrip("/"), token, project, None

    def call(self, method: str, path: str, body=None, auth: str = "session", query: bool = True):
        if auth == "session" and query:
            path += ("&" if "?" in path else "?") + urllib.parse.urlencode({"project": self.project})
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "flowmon-simulation-pilote")
        if auth == "token" and self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if auth == "session" and self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, raw, headers = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            status, raw, headers = exc.code, exc.read(), exc.headers
        except urllib.error.URLError as exc:
            sys.exit(f"Erreur : API injoignable à {self.base} ({exc.reason}).")
        for value in headers.get_all("Set-Cookie") or []:
            first = value.split(";", 1)[0]
            if first.startswith("flowmon_session="):
                self.cookie = first
        text = raw.decode("utf-8", errors="replace")
        try:
            return status, json.loads(text) if text else None
        except ValueError:
            return status, text

    def login(self, email: str, password: str) -> None:
        status, _ = self.call("POST", "/api/v1/auth/login", {"email": email, "password": password}, query=False)
        if status != 200 or not self.cookie:
            sys.exit(f"Erreur : connexion refusée ({status}). Vérifier --email / --password (compte actif, rôle responsable ou admin).")

    def get(self, path: str, **params):
        status, body = self.call("GET", path + ("?" + urllib.parse.urlencode(params) if params else ""))
        if status != 200:
            sys.exit(f"Erreur : GET {path} : {status} {json.dumps(body)[:200] if not isinstance(body, str) else body[:200]}")
        return body

    def send(self, readings: list[dict]) -> dict:
        total = {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": []}
        for i in range(0, len(readings), CHUNK):
            status, body = self.call("POST", "/api/v1/ingest/readings", {"readings": readings[i:i + CHUNK]}, auth="token")
            if status == 401:
                sys.exit("Erreur : jeton refusé (401) : inconnu, révoqué, ou créé pour une autre usine (--project usine_pilote).")
            if status != 200:
                sys.exit(f"Erreur : envoi refusé {status} {json.dumps(body)[:300] if not isinstance(body, str) else body[:300]}")
            for key in ("accepted", "duplicates", "updated"):
                total[key] += body[key]
            total["rejected"] += [{**r, "index": r["index"] + i} for r in body["rejected"]]
        return total


def summarize(total: dict) -> str:
    text = f"acceptées {total['accepted']}, déjà connues {total['duplicates']}, corrigées {total['updated']}, refusées {len(total['rejected'])}"
    if total["rejected"]:
        reasons = {}
        for r in total["rejected"]:
            reasons[(r.get("sensor"), r.get("reason"))] = reasons.get((r.get("sensor"), r.get("reason")), 0) + 1
        text += " (" + ", ".join(f"{s} : {why} x{n}" for (s, why), n in sorted(reasons.items(), key=str)[:5]) + ")"
    return text


def connect(args) -> Api:
    api = Api(args.url, args.token, args.project)
    return api


def login_if_asked(api: Api, args) -> bool:
    if args.sans_compte:                                # serveur lancé sans authentification (développement) : rien à ouvrir
        return True
    if args.email:
        api.login(args.email, args.password or "")
        return True
    return False


# ================================================================================================================ saisies à la main
def manual_post(api: Api, label: str, path: str, body: dict) -> bool:
    status, answer = api.call("POST", path, body)
    if status in (200, 201):
        return True
    code = ""
    if isinstance(answer, dict):
        detail = answer.get("detail", answer)
        code = str(detail.get("code") if isinstance(detail, dict) else detail)
    if code in ("reading_exists", "delivery_exists", "gauge_exists"):
        return True
    print(f"    {label} : REFUSÉ {status} {code}")
    return False


def city_water_readings(api: Api, tz, start: dt.datetime, now: dt.datetime) -> int:
    """Un relevé du compteur d'eau de ville chaque jour à 6 h 00 (heure locale), de `start` à maintenant."""
    day = naive_local(start, tz).date()
    done, wanted = 0, 0
    while True:
        loc = dt.datetime.combine(day, dt.time(6, 0))
        ts = from_naive_local(loc, tz)
        if ts > now:
            break
        if ts >= start:
            wanted += 1
            done += manual_post(api, f"relevé du {loc:%d/%m}", f"/api/v1/sources/{CITY_WATER_SOURCE}/readings", {"ts": iso(ts), "index_value": city_water_index(loc)})
        day += dt.timedelta(days=1)
    return done if done == wanted else -1


def salt_entries(api: Api, tz, start: dt.datetime, now: dt.datetime) -> str:
    """Une jauge de départ, une livraison de 500 kg (palette) et une jauge de contrôle : le stock de sel est un stock SANS capteur."""
    status, rows = api.call("GET", f"/api/v1/storage/{SALT_STOCK}/deliveries")
    if status == 200 and isinstance(rows, dict) and rows.get("rows"):
        return "déjà saisies (rien ajouté)"
    first = naive_local(start, tz).replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1)
    delivery = dt.datetime.combine(first.date() + dt.timedelta(days=1), dt.time(9, 0))
    check = naive_local(now, tz).replace(minute=0, second=0, microsecond=0) - dt.timedelta(hours=1)
    if check <= delivery + dt.timedelta(hours=2):
        return "période trop courte pour la livraison de sel (au moins 3 jours)"
    level0 = 300.0
    level_check = level0 - salt_consumed(first, delivery) + 500.0 - salt_consumed(delivery, check)
    ok = manual_post(api, "jauge de départ", f"/api/v1/storage/{SALT_STOCK}/gauges", {"t": first.isoformat(timespec="minutes"), "level": level0})
    ok &= manual_post(api, "livraison de sel", f"/api/v1/storage/{SALT_STOCK}/deliveries",
                      {"t": delivery.isoformat(timespec="minutes"), "quantity": 500.0, "unit_price": 0.31})
    ok &= manual_post(api, "jauge de contrôle", f"/api/v1/storage/{SALT_STOCK}/gauges", {"t": check.isoformat(timespec="minutes"), "level": round(level_check / 5.0) * 5.0})
    return f"jauge {level0:g} kg, livraison de 500 kg le {delivery:%d/%m %H:%M}, jauge de contrôle {round(level_check / 5.0) * 5.0:g} kg" if ok else "voir les refus ci-dessus"


# ================================================================================================================ commandes
def need_token(args) -> None:
    if not args.token:
        sys.exit("Erreur : jeton obligatoire : variable FLOWMON_INGEST_TOKEN ou --token fmi_... "
                 "(créer : flowmon ingest-token create --name simulation --project usine_pilote).")


def cmd_historique(args) -> int:
    need_token(args)
    tz = local_tz()
    api = connect(args)
    now = dt.datetime.now(UTC).replace(microsecond=0)
    start = now.replace(minute=0, second=0) - dt.timedelta(days=args.days)
    codes = sim_codes(args.avec_ha)
    print(f"Période : {start.astimezone(tz):%a %d/%m %H:%M} -> maintenant {now.astimezone(tz):%a %d/%m %H:%M} (heure de l'usine), un relevé toutes les 5 minutes.")
    batch = readings_between(codes, start, now, tz)
    total = api.send(batch)
    print(f"{len(codes)} capteurs simulés{' (dont les 4 de Home Assistant, rejoués)' if args.avec_ha else ''} : {len(batch)} lectures -> {summarize(total)}")
    if args.avec_citerne:
        citerne = _citerne_history(now, args.days, args.niveau_depart, tz)
        total = api.send(citerne)
        print(f"Niveau de la citerne (jeu de Home Assistant rejoué, départ {args.niveau_depart:g} %) : {len(citerne)} lectures -> {summarize(total)}")
    if login_if_asked(api, args):
        n = city_water_readings(api, tz, start, now)
        print("Relevés du compteur d'eau de ville (6 h chaque jour) : " + ("tous enregistrés" if n >= 0 else "certains refusés, voir ci-dessus"))
        print("Sel (stock sans capteur) : " + salt_entries(api, tz, start, now))
    else:
        print("Saisies à la main sautées (sans --email / --password) : l'eau de ville reste sur ses estimations, le stock de sel sans livraison.")
    print("\nSuite : sur le serveur `flowmon evaluate --project usine_pilote --hours 200` (bascules et alertes tout de suite), puis `verifier`, puis `continuer`.")
    return 1 if any(r for r in [total["rejected"]]) else 0


def _citerne_history(now, days, start_level, tz):
    import essai_pilote                                # même dossier ; jeu de la citerne de HA (collector/ha-simulation/flowmon_citerne.yaml)
    samples, events = essai_pilote.simulate(now, days, start_level, tz)
    essai_pilote.show_events(events, tz)
    return [{"sensor": CITERNE[2], "ts": iso(t), "value": v} for t, v in samples]


def cmd_continuer(args) -> int:
    need_token(args)
    tz = local_tz()
    api = connect(args)
    logged = login_if_asked(api, args)
    codes = sim_codes(args.avec_ha)
    now = dt.datetime.now(UTC)
    since = now - dt.timedelta(hours=args.rattrapage_heures)
    total = api.send(readings_between(codes, since, now, tz))
    print(f"[{now.astimezone(tz):%d/%m %H:%M}] rattrapage de {args.rattrapage_heures} h : {summarize(total)}")
    last_day = None
    print("En marche (Ctrl+C pour arrêter). Un envoi toutes les 5 minutes ; chaque envoi reprend les 30 dernières minutes (les doublons sont sans effet).")
    try:
        while True:
            time.sleep(max(1.0, 300 - (time.time() % 300) + 5))                 # 5 secondes après chaque quart d'heure de 5 minutes
            now = dt.datetime.now(UTC)
            total = api.send(readings_between(codes, now - dt.timedelta(minutes=30), now, tz))
            loc = naive_local(now, tz)
            print(f"[{loc:%d/%m %H:%M}] {summarize(total)}")
            if logged and loc.hour >= 6 and last_day != loc.date():
                if city_water_readings(api, tz, from_naive_local(dt.datetime.combine(loc.date(), dt.time(6, 0)), tz), now) >= 0:
                    last_day = loc.date()
    except KeyboardInterrupt:
        print("\nArrêté.")
    return 0


def cmd_plan(args) -> int:
    print("QUI ENVOIE QUOI (usine pilote) : tout passe par Home Assistant + le collecteur\n")
    print(f"  {CITERNE[0]:<42} {CITERNE[1]:<5} {CITERNE[2]:<32} (déjà en place : flowmon_citerne.yaml)")
    for code, (entity, unit, name) in HA_SENSORS.items():
        extra = []
        if code in SILENCES:
            extra.append("BASCULE : indisponible " + ", ".join(f"{hour_label(a)} -> {hour_label(b)}" for a, b in SILENCES[code]))
        if code in DRIFTS:
            extra.append("DÉRIVE : " + ", ".join(("toute la semaine" if (a, b) == (0, WEEK_HOURS) else f"{hour_label(a)} -> {hour_label(b)}") + f" x{f:g}" for a, b, f in DRIFTS[code]))
        print(f"  {entity:<42} {unit:<5} {code:<32} {' ; '.join(extra)}")
    print("\nÀ la main dans l'application : livraison et jauge du stock de sel (stock sans capteur) ; relevé du compteur d'eau de ville (source manuelle).")
    print("Jamais d'envoi : cpt_eau_osmosee (statut « prévu »), cpt_circuit_aller (statut « en défaut »).")
    return 0


def cmd_valeurs_ha(args) -> int:
    tz = local_tz()
    now = dt.datetime.now(UTC).replace(microsecond=0)
    now -= dt.timedelta(seconds=now.second)
    now -= dt.timedelta(minutes=now.minute % 5)
    print(f"Valeurs attendues à {naive_local(now, tz):%a %d/%m %H:%M} (heure de l'usine) :")
    for code, (entity, unit, _name) in HA_SENSORS.items():
        v = value_at(code, now, tz)
        print(f"  {entity:<42} {v if v is not None else 'indisponible (bascule)'} {unit}")
    print("Comparer avec Outils de développement > États dans HA (à 5 minutes près pour les débits, à quelques millièmes pour l'index).")
    return 0


def cmd_ha_paquet(args) -> int:
    sys.stdout.write(ha_package())
    return 0


def cmd_collecteur(args) -> int:
    if args.yaml:                                                       # même forme que dans collector/ha-simulation/README.md (module HA)
        print("sensors:")
        for m in collector_sensors():
            print(f"  - entity_id: {m['entity_id']}\n    sensor: {m['sensor']}\n    unit: \"{m['unit']}\"")
    else:
        print(json.dumps({"sensors": collector_sensors()}, indent=2, ensure_ascii=False))
    return 0


def cmd_verifier(args) -> int:
    from verifier_pilote import run                    # contrôles dans un fichier à part (même dossier)
    return run(args, Api, local_tz())


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8000", help="adresse de l'API (défaut : http://127.0.0.1:8000)")
    p.add_argument("--token", default=os.environ.get("FLOWMON_INGEST_TOKEN"), help="jeton d'envoi fmi_... (ou variable FLOWMON_INGEST_TOKEN)")
    p.add_argument("--project", default=PROJECT, help=f"code de l'usine (défaut : {PROJECT})")
    p.add_argument("--email", default=os.environ.get("FLOWMON_EMAIL"), help="compte responsable ou admin (saisies à la main, vérification)")
    p.add_argument("--password", default=os.environ.get("FLOWMON_PASSWORD"))
    p.add_argument("--sans-compte", action="store_true", help="serveur sans authentification (développement local) : saisies à la main sans connexion")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("historique", help="envoie l'historique des derniers jours (relevés toutes les 5 minutes)")
    h.add_argument("--days", type=int, default=7, help="jours d'historique (défaut 7, de 1 à 30)")
    h.add_argument("--avec-ha", action="store_true", help="rejoue les capteurs du paquet Home Assistant sur les derniers jours (HA ne remonte pas le passé d'avant son installation)")
    h.add_argument("--avec-citerne", action="store_true", help="rejoue aussi le niveau de la citerne (SEULEMENT si Home Assistant ne l'a jamais envoyé)")
    h.add_argument("--niveau-depart", type=float, default=30.0, help="niveau de départ de la citerne rejouée, en %% (défaut 30)")
    h.set_defaults(func=cmd_historique)
    c = sub.add_parser("continuer", help="reste ouvert : envoie les nouveaux relevés toutes les 5 minutes (à laisser tourner sur une machine allumée)")
    c.add_argument("--avec-ha", action="store_true", help="envoie les capteurs du paquet HA à la place de HA (seulement si HA ne les envoie pas)")
    c.add_argument("--rattrapage-heures", type=int, default=48, help="au démarrage, renvoie les N dernières heures (défaut 48 : couvre un arrêt)")
    c.set_defaults(func=cmd_continuer)
    v = sub.add_parser("verifier", help="contrôle ce que flowmon affiche (flux fonctionnels, pertes, bascules, alertes, stocks)")
    v.add_argument("--hours", type=int, default=72, help="fenêtre de contrôle en heures (défaut 72)")
    v.set_defaults(func=cmd_verifier)
    sub.add_parser("plan", help="qui envoie quoi (entités HA, bascules, dérive)").set_defaults(func=cmd_plan)
    sub.add_parser("valeurs-ha", help="valeurs que les capteurs du paquet HA doivent afficher maintenant").set_defaults(func=cmd_valeurs_ha)
    sub.add_parser("ha-paquet", help="écrit le paquet Home Assistant (YAML) sur la sortie").set_defaults(func=cmd_ha_paquet)
    col = sub.add_parser("collecteur", help="écrit la liste `sensors` du collecteur (27 entités HA)")
    col.add_argument("--yaml", action="store_true", help="en YAML (configuration du module HA) au lieu de JSON (fichier du collecteur)")
    col.set_defaults(func=cmd_collecteur)
    args = p.parse_args(argv)
    if getattr(args, "days", 7) is not None and args.cmd == "historique" and not 1 <= args.days <= 30:
        p.error("--days : entre 1 et 30")
    if args.email and not args.password:
        p.error("--password est obligatoire avec --email")
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
