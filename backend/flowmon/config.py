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
FLOW_USAGES = {"consumption", "transit", "storage"}
ZONE_BOUNDARIES = {"in", "out"}
REMOVED_ENTITY_KEYS = ("kind", "type", "attributes")      # retirés le 11 nov. 2026 (NOTES_G.md)
RESOURCE_CATEGORIES = {"energy", "water", "utility", "material"}
DEFAULT_GROUP_ORDER = ("energy", "utility", "water", "material")     # ordre des groupes quand le fichier n'en dit rien (clé `groups`)
FLOW_MODES = {"measured", "estimated", "computed"}
SENSOR_PROTOCOLS = {"simulated", "manual", "modbus", "mqtt", "mbus", "api", "pulse", "other"}
SENSOR_STATUSES = {"planned", "installed", "simulated", "faulty", "removed"}
ALL_DAYS = [1, 2, 3, 4, 5, 6, 7]
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
ICON_RE = re.compile(r"^[a-z0-9-]+$")
RESOURCE_VALUATIONS = {"tariff"}
RESERVED_TARIFF_PREFIXES = ("app_", "plein_", "achat_")      # codes des tarifs créés dans l'application ou dérivés des pleins
# Langues de l'interface. Un `name` (et la `description` d'un flux) est un texte OU un dictionnaire {en:, fr:, it:}.
I18N_LANGS = ("en", "fr", "it")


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


def i18n_split(value):
    """Sépare un champ traduisible (déjà validé) en (texte, traductions).

    Un texte simple vaut pour toutes les langues : (texte, None). Un dictionnaire {en, fr, it} donne
    (texte anglais s'il est fourni, sinon le premier texte dans l'ordre en > fr > it, traductions fournies).
    Le texte reste ce que contiennent les colonnes `name` / `description` ; les traductions vont dans `*_i18n`.
    """
    if not value:
        return None, None
    if isinstance(value, dict):
        names = {lang: value[lang].strip() for lang in I18N_LANGS if lang in value}
        return names.get("en") or next(iter(names.values())), names
    return value, None


def _check_i18n(value, where, label, errors, *, required):
    """Vérifie un champ traduisible : texte non vide, ou dictionnaire de langues connues (au moins une)."""
    if value is None or value == "" or value == {}:
        if required:
            errors.append(f"{where} : `{label}` manquant")
        return
    if isinstance(value, str):
        return
    if not isinstance(value, dict):
        errors.append(f"{where} : `{label}` doit être un texte ou un dictionnaire {{en, fr, it}}")
        return
    for lang, text in value.items():
        if lang not in I18N_LANGS:
            errors.append(f"{where} : `{label}` : langue inconnue '{lang}' (attendu : {', '.join(I18N_LANGS)})")
        elif not isinstance(text, str) or not text.strip():
            errors.append(f"{where} : `{label}` : texte vide ou invalide pour la langue '{lang}'")


def _check_text(value, where, label, errors):
    """Champ qui n'est pas traduisible : un texte simple (ou absent)."""
    if value is not None and not isinstance(value, str):
        errors.append(f"{where} : `{label}` doit être un texte simple (seuls les noms et la description des flux "
                      "peuvent être traduits)")


def default_flow_code(flow: dict) -> str:
    """Code par défaut d'un flux : <origine>><destination>:<ressource>."""
    return f"{flow['from']}>{flow['to']}:{flow['resource']}"


def group_order(cfg: dict) -> list[str]:
    """Ordre d'affichage des groupes de ressources : ceux de `groups` d'abord, puis les autres dans l'ordre par défaut."""
    given = list(cfg.get("groups") or [])
    return given + [g for g in DEFAULT_GROUP_ORDER if g not in given]


def read_config(path) -> dict:
    """Lit, normalise et valide le fichier. Lève ConfigError s'il est invalide.

    Le dictionnaire retourné contient en plus `_sha256` (empreinte du fichier)
    et `_warnings` (avertissements non bloquants).
    """
    return parse_config(Path(path).read_bytes())


def parse_config(raw: bytes) -> dict:
    """Comme `read_config`, sur le contenu du fichier (sert à valider une modification faite depuis l'interface avant de l'écrire)."""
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
    cfg["groups"] = list(cfg.get("groups") or [])
    for key in ("resources", "price_series", "zones", "entities", "flows", "conversions", "tariffs"):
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
            f.setdefault("usage", "consumption")
            f.setdefault("mode", "measured")
        flows.append(f)
    cfg["flows"] = flows

    tariffs = []
    cfg["_ignored_scenario_tariffs"] = []
    for t in cfg["tariffs"]:
        if isinstance(t, dict):
            t = dict(t)
            if t.get("scenario") not in (None, "actual"):             # comparaison de contrats retirée : tarif ignoré (avertissement à la validation)
                cfg["_ignored_scenario_tariffs"].append(str(t.get("code")))
                continue
            t.pop("scenario", None)
            t.setdefault("multiplier", 1)
            t.setdefault("adder", 0)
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
    _check_i18n(site.get("name"), "site", "name", errors, required=False)
    if site.get("timezone"):
        try:
            ZoneInfo(site["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            err(f"site.timezone : fuseau inconnu '{site['timezone']}'")
    interval = site["sampling_interval_minutes"]
    if not isinstance(interval, int) or isinstance(interval, bool) or interval <= 0:
        err("site.sampling_interval_minutes : entier positif attendu")

    # --- groupes de ressources (ordre d'affichage)
    if not all(isinstance(g, str) for g in cfg["groups"]) or any(g not in RESOURCE_CATEGORIES for g in cfg["groups"]):
        err(f"groups : liste de groupes attendue parmi {', '.join(sorted(RESOURCE_CATEGORIES))}")
    elif len(set(cfg["groups"])) != len(cfg["groups"]):
        err("groups : un groupe est cité deux fois")

    # --- ressources
    resources = _index(cfg["resources"], "resources", errors)
    for code, r in resources.items():
        _check_i18n(r.get("name"), f"ressource '{code}'", "name", errors, required=True)
        _check_text(r.get("description"), f"ressource '{code}'", "description", errors)
        if not r.get("unit"):
            err(f"ressource '{code}' : `unit` manquante")
        if r.get("category", "utility") not in RESOURCE_CATEGORIES:
            err(f"ressource '{code}' : category '{r.get('category')}' invalide "
                f"(attendu : {', '.join(sorted(RESOURCE_CATEGORIES))})")
        if not COLOR_RE.match(str(r.get("color", ""))):
            err(f"ressource '{code}' : couleur invalide '{r.get('color')}' (format #RRGGBB)")
        if r.get("icon") is not None and not ICON_RE.match(str(r["icon"])):
            err(f"ressource '{code}' : icon invalide '{r['icon']}' (minuscules, chiffres et tirets, ex. 'zap')")
        if r.get("valuation") is not None and r["valuation"] not in RESOURCE_VALUATIONS:
            err(f"ressource '{code}' : valuation '{r['valuation']}' invalide "
                f"(attendu : {', '.join(sorted(RESOURCE_VALUATIONS))}, ou absent)")

    # --- séries de prix (prix horaires du marché, lus par les tarifs indexés)
    series = _index(cfg["price_series"], "price_series", errors)
    for code, s in series.items():
        if not s.get("name"):
            err(f"série de prix '{code}' : `name` manquant")
        _check_text(s.get("name"), f"série de prix '{code}'", "name", errors)
        _check_text(s.get("description"), f"série de prix '{code}'", "description", errors)
        if s.get("resource") not in resources:
            err(f"série de prix '{code}' : ressource inconnue '{s.get('resource')}'")

    # --- zones
    zones = _index(cfg["zones"], "zones", errors)
    for code, z in zones.items():
        _check_i18n(z.get("name"), f"zone '{code}'", "name", errors, required=True)
        _check_text(z.get("description"), f"zone '{code}'", "description", errors)
        parent = z.get("parent")
        if parent is not None and parent not in zones:
            err(f"zone '{code}' : parent inconnu '{parent}'")
        if z.get("boundary") is not None and z["boundary"] not in ZONE_BOUNDARIES:
            err(f"zone '{code}' : boundary '{z['boundary']}' invalide (attendu : in, out, ou absent)")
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
        _check_i18n(e.get("name"), f"entité '{code}'", "name", errors, required=True)
        _check_text(e.get("description"), f"entité '{code}'", "description", errors)
        for key in REMOVED_ENTITY_KEYS:
            if key in e:
                err(f"entité '{code}' : `{key}` n'existe plus (plus de rôle, de type ni de caractéristiques : "
                    f"la nature d'un équipement se lit dans ses flux, voir `usage` et `max` des flux)")
        if e.get("zone") is not None and e["zone"] not in zones:
            err(f"entité '{code}' : zone inconnue '{e['zone']}'")
        if "display" in e and not isinstance(e["display"], dict):
            err(f"entité '{code}' : `display` doit être un dictionnaire")
        icon = (e.get("display") or {}).get("icon") if isinstance(e.get("display"), dict) else None
        if icon is not None and not ICON_RE.match(str(icon)):
            err(f"entité '{code}' : display.icon invalide '{icon}' (minuscules, chiffres et tirets, ex. 'boiler')")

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
        _check_i18n(f.get("name"), f"flux '{code}'", "name", errors, required=False)
        _check_i18n(f.get("description"), f"flux '{code}'", "description", errors, required=False)
        touched.update(x for x in (src, dst) if x in entities)
        if src is not None and src == dst:
            err(f"flux '{code}' : origine et destination identiques")
        if not isinstance(f.get("loss"), bool):
            err(f"flux '{code}' : `loss` doit valoir true ou false")
        if f.get("usage") not in FLOW_USAGES:
            err(f"flux '{code}' : usage '{f.get('usage')}' invalide (attendu : {', '.join(sorted(FLOW_USAGES))})")
        if f.get("max") is not None:
            if not _is_number(f["max"]) or f["max"] <= 0:
                err(f"flux '{code}' : `max` doit être un nombre positif (consommation maximale par heure, ou capacité du stock)")
            elif f.get("usage") == "transit":
                err(f"flux '{code}' : `max` n'a pas de sens pour un flux en transit")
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
    capacity_given = {}
    for code, f in flows.items():
        if f.get("usage") == "storage" and f.get("max") is not None:
            key = (f.get("to"), f.get("resource"))
            if key in capacity_given:
                err(f"flux '{code}' : la capacité du stock '{key[0]}' ({key[1]}) est déjà donnée par '{capacity_given[key]}' : "
                    f"plusieurs entrées « stockage » d'une même ressource alimentent le même stock, la capacité n'est donnée qu'une fois")
            capacity_given[key] = code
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
        if str(code).startswith(RESERVED_TARIFF_PREFIXES):
            err(f"{where} : le code ne peut pas commencer par {' / '.join(RESERVED_TARIFF_PREFIXES)} (réservé aux prix saisis dans l'application)")
        if t.get("series"):
            if t["series"] not in series:
                err(f"{where} : série de prix inconnue '{t['series']}'")
            elif t.get("resource") != series[t["series"]].get("resource"):
                err(f"{where} : la ressource '{t.get('resource')}' diffère de celle de la série "
                    f"'{t['series']}' ('{series[t['series']].get('resource')}')")
            if not _is_number(t.get("multiplier")) or t["multiplier"] < 0:
                err(f"{where} : `multiplier` doit être un nombre positif ou nul")
            if not _is_number(t.get("adder")):
                err(f"{where} : `adder` doit être un nombre")
        elif "multiplier" in t and t["multiplier"] != 1 or "adder" in t and t["adder"] != 0:
            err(f"{where} : `multiplier` et `adder` n'ont de sens qu'avec une série de prix (`series`)")
        valid_from = as_date(t.get("valid_from"))
        valid_to = as_date(t.get("valid_to")) if t.get("valid_to") is not None else None
        if valid_from is None:
            err(f"{where} : `valid_from` manquante ou invalide (AAAA-MM-JJ)")
        if t.get("valid_to") is not None and valid_to is None:
            err(f"{where} : `valid_to` invalide (AAAA-MM-JJ)")
        if valid_from and valid_to and valid_to <= valid_from:
            err(f"{where} : `valid_to` doit être postérieure à `valid_from`")
        if valid_from:
            scope = (t.get("resource"), t.get("entity"), t.get("flow"), bool(t.get("is_revenue")))
            scopes.setdefault(scope, []).append((valid_from, valid_to, code))

        periods = t.get("periods") or []
        if t.get("series"):
            if periods:
                err(f"{where} : `series` (tarif indexé) et `periods` (plages fixes) sont exclusifs")
        elif not periods:
            err(f"{where} : ni plage horaire (`periods`) ni série de prix (`series`)")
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

    if cfg.get("_ignored_scenario_tariffs"):
        warnings.append("tarifs de scénario ignorés (la comparaison de contrats n'existe plus ; supprimez-les du fichier) : "
                        + ", ".join(cfg["_ignored_scenario_tariffs"]))
    for (resource, entity, flow, _revenue), items in scopes.items():
        items.sort(key=lambda x: x[0])
        for (f1, t1, c1), (f2, _, c2) in zip(items, items[1:]):
            if t1 is None or f2 < t1:
                warnings.append(f"tarifs '{c1}' et '{c2}' : périodes de validité qui se chevauchent "
                                f"(même portée : {resource}/{entity or flow or 'défaut'})")

    return errors, warnings
