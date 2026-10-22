"""Lecture et validation du fichier de configuration d'une usine (YAML).

Le fichier décrit TOUTE l'usine (ressources, zones, entités, flux, rendements,
tarifs, capteurs). Rien n'est écrit en base ici : `read_config` lit, normalise et
valide ; `loader.apply_config` charge ensuite le résultat en base.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

SUPPORTED_VERSION = 1
ENTITY_KINDS = {"source", "machine", "distribution", "sink"}
RESOURCE_CATEGORIES = {"energy", "water", "utility", "material"}
FLOW_MODES = {"measured", "estimated", "computed"}
SENSOR_PROTOCOLS = {"simulated", "manual", "modbus", "mqtt", "mbus", "api", "pulse", "other"}
SENSOR_STATUSES = {"planned", "installed", "simulated", "faulty", "removed"}
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class ConfigError(Exception):
    """Configuration invalide : le message liste toutes les erreurs trouvées."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("Configuration invalide :\n" + "\n".join(f"  - {e}" for e in self.errors))


def as_date(value):
    """Convertit une valeur YAML (date ou texte AAAA-MM-JJ) en date, sinon None."""
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def default_flow_code(flow: dict) -> str:
    """Code par défaut d'un flux : <origine>><destination>:<ressource>."""
    return f"{flow['from']}>{flow['to']}:{flow['resource']}"


def read_config(path) -> dict:
    """Lit, normalise et valide le fichier. Lève ConfigError s'il est invalide.

    Le dictionnaire retourné contient en plus `_sha256` (empreinte du fichier)
    et `_warnings` (avertissements non bloquants).
    """
    raw = Path(path).read_bytes()
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigError([f"YAML illisible : {exc}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError(["le fichier doit contenir un dictionnaire YAML"])
    cfg = normalize(data)
    errors, warnings = validate(cfg)
    if errors:
        raise ConfigError(errors)
    cfg["_sha256"] = hashlib.sha256(raw).hexdigest()
    cfg["_warnings"] = warnings
    return cfg


def normalize(data: dict) -> dict:
    """Applique les valeurs par défaut (listes vides, code des flux, jours des tarifs...)."""
    cfg = dict(data)
    for key in ("resources", "zones", "entities", "flows", "conversions", "tariffs"):
        cfg[key] = list(cfg.get(key) or [])
    site = dict(cfg.get("site") or {})
    site.setdefault("currency", "EUR")
    site.setdefault("sampling_interval_minutes", 60)
    cfg["site"] = site

    flows = []
    for f in cfg["flows"]:
        if isinstance(f, dict):
            f = dict(f)
            if not f.get("code") and all(k in f for k in ("from", "to", "resource")):
                f["code"] = default_flow_code(f)
            f.setdefault("loss", False)
            f.setdefault("mode", "measured")
        flows.append(f)
    cfg["flows"] = flows

    tariffs = []
    for t in cfg["tariffs"]:
        if isinstance(t, dict):
            t = dict(t)
            periods = []
            for p in t.get("periods") or []:
                if isinstance(p, dict):
                    p = dict(p)
                    p.setdefault("days", list(ALL_DAYS))
                periods.append(p)
            t["periods"] = periods
        tariffs.append(t)
    cfg["tariffs"] = tariffs
    return cfg


def _index(items, label, errors):
    """Indexe une liste d'éléments par `code` en signalant manquants et doublons."""
    index = {}
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"{label}[{i}] : doit être un dictionnaire")
            continue
        code = item.get("code")
        if not code or not isinstance(code, str):
            errors.append(f"{label}[{i}] : `code` manquant")
        elif code in index:
            errors.append(f"{label} : code '{code}' en double")
        else:
            index[code] = item
    return index


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate(cfg: dict):
    """Retourne (erreurs, avertissements). Une configuration est chargeable sans erreur."""
    errors, warnings = [], []
    err = errors.append

    if cfg.get("version") != SUPPORTED_VERSION:
        err(f"version : {cfg.get('version')!r} non supportée (attendu {SUPPORTED_VERSION})")

    # --- site
    site = cfg["site"]
    for key in ("code", "name", "timezone"):
        if not site.get(key):
            err(f"site.{key} : valeur manquante")
    if site.get("timezone"):
        try:
            ZoneInfo(site["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            err(f"site.timezone : fuseau inconnu '{site['timezone']}'")
    interval = site["sampling_interval_minutes"]
    if not isinstance(interval, int) or isinstance(interval, bool) or interval <= 0:
        err("site.sampling_interval_minutes : entier positif attendu")

    # --- ressources
    resources = _index(cfg["resources"], "resources", errors)
    for code, r in resources.items():
        if not r.get("name"):
            err(f"ressource '{code}' : `name` manquant")
        if not r.get("unit"):
            err(f"ressource '{code}' : `unit` manquante")
        if r.get("category", "utility") not in RESOURCE_CATEGORIES:
            err(f"ressource '{code}' : category '{r.get('category')}' invalide "
                f"(attendu : {', '.join(sorted(RESOURCE_CATEGORIES))})")
        if not COLOR_RE.match(str(r.get("color", ""))):
            err(f"ressource '{code}' : couleur invalide '{r.get('color')}' (format #RRGGBB)")

    # --- zones
    zones = _index(cfg["zones"], "zones", errors)
    for code, z in zones.items():
        if not z.get("name"):
            err(f"zone '{code}' : `name` manquant")
        parent = z.get("parent")
        if parent is not None and parent not in zones:
            err(f"zone '{code}' : parent inconnu '{parent}'")
    for code in zones:
        seen, current = set(), code
        while current is not None and current in zones:
            if current in seen:
                err(f"zones : cycle de parents autour de '{code}'")
                break
            seen.add(current)
            current = zones[current].get("parent")

    # --- entités
    entities = _index(cfg["entities"], "entities", errors)
    for code, e in entities.items():
        if not e.get("name"):
            err(f"entité '{code}' : `name` manquant")
        if e.get("kind") not in ENTITY_KINDS:
            err(f"entité '{code}' : kind '{e.get('kind')}' invalide "
                f"(attendu : {', '.join(sorted(ENTITY_KINDS))})")
        if e.get("zone") is not None and e["zone"] not in zones:
            err(f"entité '{code}' : zone inconnue '{e['zone']}'")
        for key in ("attributes", "display"):
            if key in e and not isinstance(e[key], dict):
                err(f"entité '{code}' : `{key}` doit être un dictionnaire")

    # --- flux (et capteurs déclarés dans les flux)
    flows = _index(cfg["flows"], "flows", errors)
    touched = set()
    sensor_codes = set()
    for code, f in flows.items():
        src, dst, res = f.get("from"), f.get("to"), f.get("resource")
        for label, value, known in (("origine", src, entities), ("destination", dst, entities),
                                    ("ressource", res, resources)):
            if value not in known:
                err(f"flux '{code}' : {label} inconnue '{value}'")
        touched.update(x for x in (src, dst) if x in entities)
        if src is not None and src == dst:
            err(f"flux '{code}' : origine et destination identiques")
        if not isinstance(f.get("loss"), bool):
            err(f"flux '{code}' : `loss` doit valoir true ou false")
        elif f["loss"] and dst in entities and entities[dst].get("kind") != "sink":
            err(f"flux '{code}' : un flux de perte doit aller vers une entité de kind 'sink' "
                f"('{dst}' est de kind '{entities[dst].get('kind')}')")
        if src in entities and entities[src].get("kind") == "sink":
            err(f"flux '{code}' : '{src}' est une sortie du système (sink), elle ne peut pas être une origine")
        if f.get("mode") not in FLOW_MODES:
            err(f"flux '{code}' : mode '{f.get('mode')}' invalide (attendu : {', '.join(sorted(FLOW_MODES))})")
        sensor = f.get("sensor")
        if sensor is not None:
            if not isinstance(sensor, dict) or not sensor.get("code"):
                err(f"flux '{code}' : le capteur doit être un dictionnaire avec un `code`")
            else:
                if sensor["code"] in sensor_codes:
                    err(f"capteur '{sensor['code']}' en double")
                sensor_codes.add(sensor["code"])
                if sensor.get("protocol") not in SENSOR_PROTOCOLS:
                    err(f"capteur '{sensor['code']}' : protocole '{sensor.get('protocol')}' invalide")
                if sensor.get("status", "planned") not in SENSOR_STATUSES:
                    err(f"capteur '{sensor['code']}' : statut '{sensor.get('status')}' invalide")
                if "connection" in sensor and not isinstance(sensor["connection"], dict):
                    err(f"capteur '{sensor['code']}' : `connection` doit être un dictionnaire")
    for code in entities:
        if code not in touched:
            warnings.append(f"entité '{code}' : reliée à aucun flux")

    # --- rendements nominaux
    seen_conv = set()
    for i, c in enumerate(cfg["conversions"]):
        where = f"conversions[{i}]"
        if not isinstance(c, dict):
            err(f"{where} : doit être un dictionnaire")
            continue
        if c.get("entity") not in entities:
            err(f"{where} : entité inconnue '{c.get('entity')}'")
        for key in ("input", "output"):
            if c.get(key) not in resources:
                err(f"{where} : ressource `{key}` inconnue '{c.get(key)}'")
        if not _is_number(c.get("nominal_ratio")) or c["nominal_ratio"] <= 0:
            err(f"{where} : `nominal_ratio` doit être un nombre positif")
        triple = (c.get("entity"), c.get("input"), c.get("output"))
        if triple in seen_conv:
            err(f"{where} : rendement en double {triple}")
        seen_conv.add(triple)
        if c.get("entity") in entities:
            has_in = any(f.get("to") == c["entity"] and f.get("resource") == c.get("input") for f in flows.values())
            has_out = any(f.get("from") == c["entity"] and f.get("resource") == c.get("output") and not f.get("loss")
                          for f in flows.values())
            if not (has_in and has_out):
                warnings.append(f"{where} : '{c['entity']}' n'a pas de flux d'entrée '{c.get('input')}' "
                                f"et de flux de sortie utile '{c.get('output')}' : rendement inutilisable")

    # --- tarifs
    tariffs = _index(cfg["tariffs"], "tariffs", errors)
    scopes = {}
    for code, t in tariffs.items():
        where = f"tarif '{code}'"
        if t.get("resource") not in resources:
            err(f"{where} : ressource inconnue '{t.get('resource')}'")
        if t.get("entity") and t.get("flow"):
            err(f"{where} : `entity` et `flow` sont exclusifs (un tarif a une seule portée)")
        if t.get("entity") and t["entity"] not in entities:
            err(f"{where} : entité inconnue '{t['entity']}'")
        if t.get("flow") and t["flow"] not in flows:
            err(f"{where} : flux inconnu '{t['flow']}'")
        if not isinstance(t.get("is_revenue", False), bool):
            err(f"{where} : `is_revenue` doit valoir true ou false")
        valid_from = as_date(t.get("valid_from"))
        valid_to = as_date(t.get("valid_to")) if t.get("valid_to") is not None else None
        if valid_from is None:
            err(f"{where} : `valid_from` manquante ou invalide (AAAA-MM-JJ)")
        if t.get("valid_to") is not None and valid_to is None:
            err(f"{where} : `valid_to` invalide (AAAA-MM-JJ)")
        if valid_from and valid_to and valid_to <= valid_from:
            err(f"{where} : `valid_to` doit être postérieure à `valid_from`")
        if valid_from:
            scope = (t.get("resource"), t.get("entity"), t.get("flow"))
            scopes.setdefault(scope, []).append((valid_from, valid_to, code))

        periods = t.get("periods") or []
        if not periods:
            err(f"{where} : aucune plage horaire (`periods`)")
        covered, declared = set(), 0
        for j, p in enumerate(periods):
            pw = f"{where}, plage {j + 1}"
            if not isinstance(p, dict):
                err(f"{pw} : doit être un dictionnaire")
                continue
            hours, days = p.get("hours"), p.get("days")
            if not p.get("name"):
                err(f"{pw} : `name` manquant")
            if not _is_number(p.get("unit_price")) or p["unit_price"] < 0:
                err(f"{pw} : `unit_price` doit être un nombre positif ou nul")
            ok_hours = (isinstance(hours, list) and len(hours) == 2 and all(isinstance(h, int) for h in hours)
                        and 0 <= hours[0] < hours[1] <= 24)
            ok_days = isinstance(days, list) and days and all(isinstance(d, int) and 1 <= d <= 7 for d in days)
            if not ok_hours:
                err(f"{pw} : `hours` doit être [début, fin] avec 0 <= début < fin <= 24 "
                    "(une plage qui passe minuit s'écrit en deux lignes)")
            if not ok_days:
                err(f"{pw} : `days` doit contenir des jours ISO de 1 (lundi) à 7 (dimanche)")
            if ok_hours and ok_days:
                for d in days:
                    for h in range(hours[0], hours[1]):
                        covered.add((d, h))
                        declared += 1
        if periods and all(isinstance(p, dict) for p in periods):
            if declared != len(covered):
                err(f"{where} : des plages horaires se chevauchent")
            elif len(covered) != 168:
                err(f"{where} : les plages ne couvrent que {len(covered)} des 168 heures de la semaine")

    for (resource, entity, flow), items in scopes.items():
        items.sort(key=lambda x: x[0])
        for (f1, t1, c1), (f2, _, c2) in zip(items, items[1:]):
            if t1 is None or f2 < t1:
                warnings.append(f"tarifs '{c1}' et '{c2}' : périodes de validité qui se chevauchent "
                                f"(même portée : {resource}/{entity or flow or 'défaut'})")

    return errors, warnings
