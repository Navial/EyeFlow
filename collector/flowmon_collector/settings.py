"""Réglages du collecteur : un fichier JSON (mode script) ou `/data/options.json` (module complémentaire HA, mêmes clés).

Clés :
  flowmon_url        adresse de flowmon, ex. "https://bepos.be" (obligatoire)
  flowmon_token      jeton d'envoi `fmi_…` (obligatoire ; ou variable d'environnement FLOWMON_INGEST_TOKEN)
  sensors            liste [{entity_id, sensor, unit?}] : entité HA -> code du capteur flowmon ; `unit` (facultatif) = unité attendue :
                     si l'entité en annonce une autre, rien n'est envoyé pour elle (le collecteur ne convertit jamais d'unité)
  interval_minutes   intervalle entre deux passages (défaut 5)
  catchup_days       profondeur maximale de rattrapage en jours (défaut 10 = rétention par défaut de l'historique HA)
  ha_url             adresse de HA, ex. "http://homeassistant.local:8123" (mode script) ; absente dans le module complémentaire :
                     proxy du Supervisor (http://supervisor/core/api) avec SUPERVISOR_TOKEN
  ha_token           jeton longue durée de l'utilisateur HA « flowmon » (ou variable HA_TOKEN) ; absent : SUPERVISOR_TOKEN
  state_file         fichier des curseurs (défaut : `flowmon_collector_state.json` à côté du fichier de réglages, donc /data en module)
  log_level          debug | info (défaut) | warning | error
Les secrets ne sont jamais journalisés (voir logs.py).
"""
from __future__ import annotations

import dataclasses
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
SUPERVISOR_API = "http://supervisor/core/api"
SUPERVISOR_WS = "ws://supervisor/core/websocket"
MAX_BATCH = 5000                       # limite de flowmon par appel
DEFAULT_INTERVAL = 5
DEFAULT_CATCHUP = 10
STATE_NAME = "flowmon_collector_state.json"
LOG_LEVELS = ("debug", "info", "warning", "error")


class ConfigError(Exception):
    """Réglage absent ou invalide : message en français, jamais de secret dedans."""


@dataclasses.dataclass(frozen=True)
class Mapping:
    entity_id: str
    sensor: str
    unit: str | None = None

    @property
    def key(self) -> str:
        """Clé du curseur : une entité peut alimenter deux capteurs flowmon, chacun a son curseur."""
        return f"{self.entity_id}|{self.sensor}"


@dataclasses.dataclass(frozen=True)
class Settings:
    flowmon_url: str
    flowmon_token: str = dataclasses.field(repr=False)
    sensors: tuple[Mapping, ...]
    ha_api: str                        # base de l'API REST de HA, sans « / » final (…/api)
    ha_ws: str                         # adresse du websocket de HA
    ha_token: str = dataclasses.field(repr=False)
    ha_mode: str                       # "supervisor" | "direct"
    interval_minutes: int = DEFAULT_INTERVAL
    catchup_days: int = DEFAULT_CATCHUP
    state_file: Path = Path(STATE_NAME)
    log_level: str = "info"
    max_batch: int = MAX_BATCH

    @property
    def secrets(self) -> tuple[str, ...]:
        return tuple(s for s in (self.flowmon_token, self.ha_token) if s)


def _int(raw: dict, key: str, default: int, low: int, high: int) -> int:
    value = raw.get(key, default)
    if value is None or value == "":
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ConfigError(f"`{key}` doit être un entier entre {low} et {high}")
    return value


def _text(raw: dict, key: str) -> str:
    value = raw.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigError(f"`{key}` doit être un texte")
    return value.strip()


def _http_url(value: str, key: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ConfigError(f"`{key}` doit être une adresse http:// ou https:// (reçu : {value!r})")
    return value.rstrip("/")


def _mappings(raw) -> tuple[Mapping, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("`sensors` doit lister au moins une correspondance {entity_id, sensor}")
    out, seen = [], set()
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ConfigError(f"`sensors` n° {i} : objet {{entity_id, sensor}} attendu")
        entity = _text(item, "entity_id").lower()
        code = _text(item, "sensor")
        unit = _text(item, "unit") or None
        if not ENTITY_RE.match(entity):
            raise ConfigError(f"`sensors` n° {i} : entity_id invalide {entity!r} (forme attendue : sensor.niveau_citerne)")
        if not code or len(code) > 100:
            raise ConfigError(f"`sensors` n° {i} : code du capteur flowmon (`sensor`) manquant")
        mapping = Mapping(entity, code, unit)
        if mapping.key in seen:
            raise ConfigError(f"`sensors` n° {i} : correspondance {entity} -> {code} en double")
        seen.add(mapping.key)
        out.append(mapping)
    return tuple(out)


def load(path: str | os.PathLike, env: dict | None = None) -> Settings:
    """Lit et valide le fichier de réglages. `env` : variables d'environnement (défaut : os.environ)."""
    env = os.environ if env is None else env
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"fichier de réglages introuvable : {path}") from None
    except (OSError, ValueError) as exc:
        raise ConfigError(f"fichier de réglages illisible ({path}) : {exc}") from None
    if not isinstance(raw, dict):
        raise ConfigError("le fichier de réglages doit contenir un objet JSON")

    flowmon_url = _text(raw, "flowmon_url")
    if not flowmon_url:
        raise ConfigError("`flowmon_url` manquant (ex. https://bepos.be)")
    flowmon_url = _http_url(flowmon_url, "flowmon_url")
    token = _text(raw, "flowmon_token") or env.get("FLOWMON_INGEST_TOKEN", "").strip()
    if not token:
        raise ConfigError("jeton d'envoi manquant : `flowmon_token` ou variable FLOWMON_INGEST_TOKEN")
    if not token.startswith("fmi_"):
        raise ConfigError("`flowmon_token` doit être un jeton d'envoi flowmon (il commence par fmi_)")

    ha_url = _text(raw, "ha_url")
    ha_token = _text(raw, "ha_token") or env.get("HA_TOKEN", "").strip()
    supervisor_token = env.get("SUPERVISOR_TOKEN", "").strip()
    if ha_url:
        ha_url = _http_url(ha_url, "ha_url")
        if ha_url.endswith("/api"):
            ha_url = ha_url[:-4]
        if not ha_token:
            raise ConfigError("`ha_url` donné sans jeton : `ha_token` (jeton longue durée de l'utilisateur HA « flowmon ») ou variable HA_TOKEN")
        ws = ("wss" if ha_url.startswith("https") else "ws") + ha_url[ha_url.index(":"):] + "/api/websocket"
        ha_api, ha_ws, mode = ha_url + "/api", ws, "direct"
    elif ha_token:                     # module complémentaire avec le jeton d'un utilisateur : HA joignable sous le nom `homeassistant`
        ha_api, ha_ws, mode = "http://homeassistant:8123/api", "ws://homeassistant:8123/api/websocket", "direct"
    elif supervisor_token:
        ha_api, ha_ws, ha_token, mode = SUPERVISOR_API, SUPERVISOR_WS, supervisor_token, "supervisor"
    else:
        raise ConfigError("accès à Home Assistant manquant : `ha_url` + `ha_token` (mode script) ou module complémentaire (SUPERVISOR_TOKEN)")

    state = _text(raw, "state_file")
    state_file = Path(state) if state else path.resolve().parent / STATE_NAME
    level = (_text(raw, "log_level") or "info").lower()
    if level not in LOG_LEVELS:
        raise ConfigError(f"`log_level` : une de {', '.join(LOG_LEVELS)}")
    return Settings(flowmon_url=flowmon_url, flowmon_token=token, sensors=_mappings(raw.get("sensors")), ha_api=ha_api, ha_ws=ha_ws,
                    ha_token=ha_token, ha_mode=mode, interval_minutes=_int(raw, "interval_minutes", DEFAULT_INTERVAL, 1, 60),
                    catchup_days=_int(raw, "catchup_days", DEFAULT_CATCHUP, 1, 30), state_file=state_file, log_level=level)
