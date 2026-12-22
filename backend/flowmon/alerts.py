"""Alertes (NOTES_M.md §4 à §5) : six règles, cycle de vie des alertes, évaluation incrémentale et rejeu d'historique.

Une alerte = un ÉPISODE (début, fin éventuelle) d'une règle sur un flux, un équipement ou un stock. Le module a trois parties :

1. LOGIQUE PURE, sans base (testable avec de simples dictionnaires) :
   * une fonction par règle (`no_data_steps`, `off_hours_steps`, `abnormal_high_steps`, `max_exceeded_steps`, `stock_low_steps`) qui transforme une série
     horaire en une suite d'états par heure (`BREACH` : la condition est vraie, `NORMAL`, `UNKNOWN` : valeur absente, `SKIP` : règle non applicable à cette heure) ;
   * `track_episodes` : le cycle de vie (ouverture après `min_hours` heures consécutives, résolution après `clear_hours` heures normales : hystérésis) ;
   * `message_of` : le message d'une alerte (clé de traduction + paramètres : jamais de texte dans la base ni dans l'API) ;
   * `merge_params`, `validate_rule_update` : réglage des règles.
   Une valeur absente n'est JAMAIS traitée comme 0 : elle vaut `UNKNOWN`, ou `SKIP` quand la règle ne peut pas juger.
2. BASE : `evaluate(conn, as_of=None, since=None)` relit les heures complètes déjà écrites, applique les règles et met les alertes d'accord avec les épisodes
   trouvés (idempotent : rejouer la même fenêtre ne crée rien de plus, une alerte est reconnue à sa règle, son sujet et sa première heure). Les alertes
   ne sont jamais supprimées ; une alerte acquittée garde son acquittement jusqu'à sa résolution. `backfill` rejoue tout l'historique d'un coup.
3. NOTIFICATIONS : `evaluate` appelle `notify.notify_new_alerts` après son enregistrement (voir notify.py).

Fenêtre d'une évaluation : [`since` - 48 h, fin[ avec, par défaut, au moins les 72 dernières heures : une alerte déjà ouverte reprend là où elle en était
(son début est lu en base), une série de `min_hours` ou `clear_hours` heures à cheval sur le début de la fenêtre est toujours vue en entier. Les références
(14 jours pour « hors ouverture », 8 semaines pour « anormalement haut ») sont lues avant la fenêtre.

Les règles d'écart entre sources (`source_fallback`, `source_drift`) ne calculent rien : elles reprennent en miroir les événements `flow_source_event`
(une alerte par événement, résolue quand l'événement se ferme).
"""
from __future__ import annotations

import datetime as dt
import logging
import statistics
from bisect import bisect_left
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from . import schedule as sched
from . import storage

log = logging.getLogger("flowmon.alerts")

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
SEVERITIES = ("info", "warning", "critical")
SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}
STATUSES = ("open", "acknowledged", "resolved")
LOCK_KEY = 0x666C6F77                            # « flow » : première clé du verrou consultatif de l'évaluation (distinct de celui de live.py) ; la seconde = le schéma du projet
CONTEXT = dt.timedelta(hours=48)                 # heures relues avant `since` pour reconnaître les séries à cheval sur la fenêtre
MIN_LOOKBACK = dt.timedelta(hours=72)            # fenêtre minimale d'une évaluation incrémentale
MAD_SCALE = 1.4826                               # MAD -> écart-type équivalent (loi normale)
REFERENCE_DAYS = 14                              # « hors ouverture » : niveau habituel = médiane des heures ouvertes des 14 jours précédents
OFF_HOURS_USUAL_FACTOR = 1.5      # garde-fou de off_hours_steps : la valeur doit aussi dépasser 1,5 x le niveau habituel hors ouverture
MIN_REFERENCE_HOURS = 24                         # ... avec au moins 24 heures ouvertes
BASELINE_WEEKS = 8                               # « anormalement haut » : mêmes (jour de semaine, heure) des 8 semaines précédentes
MIN_BASELINE_POINTS = 4                          # ... au moins 4 points

# États d'une heure pour une règle
BREACH, NORMAL, UNKNOWN, SKIP = "breach", "normal", "unknown", "skip"


def floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _hours(start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    out, t = [], floor_hour(start)
    end = floor_hour(end)
    while t < end:
        out.append(t)
        t += HOUR
    return out


# ============================================================================ définition des règles
@dataclass(frozen=True)
class Param:
    key: str
    type: str                       # "int" | "float"
    default: float
    min: float
    max: float
    unit: str = ""

    def schema(self) -> dict:
        return {"key": self.key, "type": self.type, "min": self.min, "max": self.max, "unit": self.unit}


@dataclass(frozen=True)
class RuleDef:
    code: str
    severity: str                   # gravité par défaut
    params: tuple[Param, ...] = ()
    mirror: bool = False            # règle qui reprend les événements de sources (aucun paramètre)

    def defaults(self) -> dict:
        return {p.key: p.default for p in self.params}


_CLEAR = Param("clear_hours", "int", 2, 1, 24, "h")
RULES: dict[str, RuleDef] = {r.code: r for r in (
    RuleDef("no_data", "warning", (Param("hours", "int", 3, 1, 48, "h"), Param("critical_hours", "int", 12, 1, 168, "h"), _CLEAR)),
    RuleDef("off_hours_consumption", "warning", (Param("ratio", "float", 0.35, 0.05, 1.0, "x"), Param("min_hours", "int", 2, 1, 24, "h"), _CLEAR)),
    RuleDef("abnormal_high", "warning", (Param("k", "float", 4.0, 1.0, 20.0, "x"), Param("min_hours", "int", 2, 1, 24, "h"),
                                          Param("min_excess_pct", "float", 10.0, 0.0, 200.0, "%"), _CLEAR)),
    RuleDef("max_exceeded", "warning", (Param("min_hours", "int", 1, 1, 24, "h"), _CLEAR)),
    RuleDef("stock_low", "warning", (Param("low_pct", "float", 15.0, 1.0, 90.0, "%"), _CLEAR)),
    RuleDef("source_fallback", "info", mirror=True),
    RuleDef("source_drift", "warning", mirror=True),
)}
MIRROR_RULES = tuple(code for code, r in RULES.items() if r.mirror)


class RuleError(Exception):
    """Réglage de règle invalide : `errors` liste les problèmes (messages anglais, affichés tels quels ou traduits d'après le code)."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def _coerce(param: Param, value) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value or value in (float("inf"), float("-inf")):
        raise RuleError([f"{param.key}: a number is required"])
    if param.type == "int":
        if isinstance(value, float) and not value.is_integer():
            raise RuleError([f"{param.key}: a whole number is required"])
        value = int(value)
    else:
        value = float(value)
    if not param.min <= value <= param.max:
        raise RuleError([f"{param.key}: must be between {param.min:g} and {param.max:g}"])
    return value


def merge_params(rule: str, overrides: dict | None) -> dict:
    """Paramètres EFFECTIFS d'une règle : valeurs par défaut du code + écarts enregistrés (les clés inconnues ou invalides sont ignorées)."""
    definition = RULES[rule]
    out = definition.defaults()
    for p in definition.params:
        if overrides and p.key in overrides:
            try:
                out[p.key] = _coerce(p, overrides[p.key])
            except RuleError:
                pass
    return out


def validate_rule_update(rule: str, enabled, severity, params) -> tuple[bool, str | None, dict]:
    """Valide le corps de `PUT /alerts/rules/{rule}` ; retourne (activée, gravité enregistrée, écarts de paramètres enregistrés).

    La gravité n'est enregistrée que si elle diffère de celle par défaut (NULL = défaut, et la règle garde ses montées en gravité automatiques) ;
    seuls les paramètres qui diffèrent de leur valeur par défaut sont enregistrés."""
    if rule not in RULES:
        raise RuleError([f"unknown rule: {rule}"])
    definition = RULES[rule]
    errors = []
    if not isinstance(enabled, bool):
        errors.append("enabled: true or false required")
    if severity not in SEVERITIES:
        errors.append(f"severity: one of {', '.join(SEVERITIES)}")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        errors.append("params: an object is required")
        params = {}
    known = {p.key: p for p in definition.params}
    stored: dict = {}
    for key, value in params.items():
        if key not in known:
            errors.append(f"params.{key}: unknown parameter for rule {rule}")
            continue
        try:
            value = _coerce(known[key], value)
        except RuleError as exc:
            errors.append(f"params.{exc.errors[0]}")
            continue
        if value != known[key].default:
            stored[key] = value
    if errors:
        raise RuleError(errors)
    return enabled, (None if severity == definition.severity else severity), stored


# ============================================================================ cycle de vie : épisodes
@dataclass
class Episode:
    """Un épisode d'une règle : de `started_at` (première heure concernée) à `ended_at` (première heure normale ; None = en cours)."""
    started_at: dt.datetime
    last_seen_at: dt.datetime
    ended_at: dt.datetime | None = None
    last: dict = field(default_factory=dict)        # informations de la dernière heure concernée (vide : aucune heure concernée dans la fenêtre lue)
    peak: float | None = None                       # plus grande valeur observée pendant l'épisode (dans la fenêtre lue)
    min_pct: float | None = None                    # niveau le plus bas (% de la capacité) d'un stock pendant l'épisode
    breach_hours: int = 0

    def add(self, ts: dt.datetime, info: dict | None) -> None:
        info = info or {}
        self.last_seen_at = ts
        self.last = info
        self.breach_hours += 1
        if info.get("value") is not None:
            self.peak = info["value"] if self.peak is None else max(self.peak, info["value"])
        if info.get("pct") is not None:
            self.min_pct = info["pct"] if self.min_pct is None else min(self.min_pct, info["pct"])

    @property
    def hours(self) -> int:
        """Durée en heures, de la première heure concernée à la dernière (inclus) : ne dépend pas de la fenêtre évaluée."""
        return int((self.last_seen_at - self.started_at) / HOUR) + 1


def track_episodes(steps: Iterable[tuple], *, min_hours: int, clear_hours: int, carry: dt.datetime | None = None) -> list[Episode]:
    """Cycle de vie d'une règle sur un sujet. `steps` : [(heure, état, informations)] dans l'ordre du temps.

    * ouverture : `min_hours` heures `BREACH` consécutives (une heure `NORMAL` ou `UNKNOWN` interrompt la série) ; l'épisode commence à la PREMIÈRE de ces heures ;
    * résolution : `clear_hours` heures `NORMAL` consécutives (hystérésis) ; l'épisode finit à la première de ces heures. `UNKNOWN` ne compte ni pour ni contre ;
    * `SKIP` (règle non applicable : heure ouverte, fermeture déclarée...) est neutre dans les deux sens ;
    * `carry` : début d'un épisode déjà ouvert avant la fenêtre (il continue). Si la fenêtre se termine alors qu'il est ouvert, il est rendu sans `ended_at`.
    """
    episodes: list[Episode] = []
    current = Episode(carry, carry) if carry is not None else None
    pending: list[tuple] = []
    clear_n, clear_first = 0, None
    for ts, state, info in steps:
        if state == SKIP:
            continue
        if state == UNKNOWN:
            if current is None:
                pending = []
            continue
        if state == BREACH:
            if current is not None:
                current.add(ts, info)
                clear_n, clear_first = 0, None
            else:
                pending.append((ts, info))
                if len(pending) >= min_hours:
                    current = Episode(pending[0][0], pending[0][0])
                    for t, i in pending:
                        current.add(t, i)
                    pending = []
        else:                                           # NORMAL
            if current is not None:
                if clear_n == 0:
                    clear_first = ts
                clear_n += 1
                if clear_n >= clear_hours:
                    current.ended_at = clear_first
                    episodes.append(current)
                    current, clear_n, clear_first = None, 0, None
            else:
                pending = []
    if current is not None:
        episodes.append(current)
    return episodes


# ============================================================================ règles : états heure par heure (fonctions pures)
Series = dict            # {début d'heure UTC: quantité}


def no_data_steps(series: Series, hours: list[dt.datetime], first_ts: dt.datetime | None, pending_from: dt.datetime | None = None) -> list[tuple]:
    """Règle `no_data` : le flux n'a aucune valeur pour l'heure. Avant sa toute première valeur (flux pas encore branché) : `SKIP`.
    `pending_from` : à partir de cette heure, une heure sans valeur est encore EN ATTENTE (délai de grâce `stale_after_hours` d'une source capteur ou
    manuelle suivie d'une autre source qui prendra le relais, voir sources.py) : `SKIP`, pas une absence (sinon l'épisode glisserait d'heure en heure à
    mesure que la source suivante comble les heures)."""
    out = []
    for h in hours:
        if first_ts is None or h < first_ts:
            out.append((h, SKIP, None))
        elif h in series:
            out.append((h, NORMAL, None))
        elif pending_from is not None and h >= pending_from:
            out.append((h, SKIP, None))
        else:
            out.append((h, BREACH, None))
    return out


def open_hours_between(schedule: sched.Schedule, start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    """Heures [start, end[ entièrement OUVERTES d'un jour sans fermeture ni ouverture exceptionnelle (référence du niveau habituel d'ouverture)."""
    out = []
    for h in _hours(start, end):
        if schedule.hour_state(h) == "open" and schedule.closure_on(schedule.local_day(h)) is None:
            out.append(h)
    return out


def closed_hours_between(schedule: sched.Schedule, start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    """Heures [start, end[ entièrement FERMÉES d'un jour sans fermeture ni ouverture exceptionnelle (référence du niveau habituel hors ouverture)."""
    out = []
    for h in _hours(start, end):
        if schedule.hour_state(h) == "closed" and schedule.closure_on(schedule.local_day(h)) is None:
            out.append(h)
    return out


def off_hours_steps(series: Series, hours: list[dt.datetime], schedule: sched.Schedule, ratio: float,
                    open_hours: list[dt.datetime] | None = None, closed_hours: list[dt.datetime] | None = None) -> list[tuple]:
    """Règle `off_hours_consumption` : consommation pendant une heure FERMÉE supérieure à `ratio` x le niveau habituel d'ouverture.

    Niveau habituel d'ouverture = médiane des heures ouvertes des 14 jours qui précèdent le JOUR LOCAL de l'heure évaluée (au moins 24 heures ouvertes de
    référence, sinon pas d'évaluation : `SKIP`). Sans horaires déclarés, la règle est inactive (aucun état). Une heure ouverte ou partiellement ouverte,
    un jour de fermeture déclaré (arrêt planifié) : `SKIP`. Valeur absente : `UNKNOWN`.

    Garde-fou (écart au contrat, voir NOTES_M.md §5.8) : un équipement qui tourne HABITUELLEMENT hors ouverture (chaudière, compresseur : leur socle de nuit dépasse
    déjà `ratio` x le niveau d'ouverture) ne doit pas alerter en permanence. L'heure n'est donc en infraction que si la valeur dépasse AUSSI
    `OFF_HOURS_USUAL_FACTOR` x son niveau habituel hors ouverture (médiane des heures fermées des 14 jours précédents, au moins 24 heures de référence, sinon `SKIP`).
    """
    if not schedule.declared or not hours:
        return []
    lookback = min(hours) - dt.timedelta(days=REFERENCE_DAYS + 1)
    if open_hours is None:
        open_hours = open_hours_between(schedule, lookback, max(hours) + HOUR)
    if closed_hours is None:
        closed_hours = closed_hours_between(schedule, lookback, max(hours) + HOUR)
    cache: dict[dt.date, tuple[float | None, float | None]] = {}

    def references(day: dt.date) -> tuple[float | None, float | None]:
        if day not in cache:
            midnight = dt.datetime.combine(day, dt.time(0), tzinfo=schedule.tz).astimezone(UTC)
            first = dt.datetime.combine(day - dt.timedelta(days=REFERENCE_DAYS), dt.time(0), tzinfo=schedule.tz).astimezone(UTC)
            found = []
            for pool in (open_hours, closed_hours):
                lo, hi = bisect_left(pool, first), bisect_left(pool, midnight)
                values = [series[h] for h in pool[lo:hi] if h in series]
                found.append(statistics.median(values) if len(values) >= MIN_REFERENCE_HOURS else None)
            cache[day] = (found[0], found[1])
        return cache[day]

    out = []
    for h in hours:
        day = schedule.local_day(h)
        if schedule.hour_state(h) != "closed" or schedule.is_closed_day(day):
            out.append((h, SKIP, None))
            continue
        value = series.get(h)
        if value is None:
            out.append((h, UNKNOWN, None))
            continue
        ref, usual = references(day)
        if ref is None or ref <= 0 or usual is None:
            out.append((h, SKIP, None))
            continue
        limit = ratio * ref
        out.append((h, BREACH if value > limit and value > OFF_HOURS_USUAL_FACTOR * usual else NORMAL,
                    {"value": value, "baseline": ref, "limit": limit, "usual": usual}))
    return out


def abnormal_high_steps(series: Series, hours: list[dt.datetime], tz: ZoneInfo, schedule: sched.Schedule | None, k: float,
                        min_excess_pct: float) -> list[tuple]:
    """Règle `abnormal_high` : valeur > médiane + k x MAD (MAD x 1,4826) des mêmes (jour de semaine, heure) des 8 semaines précédentes
    (au moins 4 points). Les points tombés un jour de fermeture déclaré ne servent pas de référence, et un jour de fermeture déclaré n'est pas évalué (`SKIP`).
    Au moins `min_excess_pct` % de la médiane en plus (une série quasi constante a un MAD nul : sans cette marge le moindre bruit serait une alerte).
    """
    declared = schedule is not None and schedule.declared
    out = []
    for h in hours:
        local = h.astimezone(tz)
        if declared and schedule.is_closed_day(local.date()):
            out.append((h, SKIP, None))
            continue
        value = series.get(h)
        if value is None:
            out.append((h, UNKNOWN, None))
            continue
        points = []
        for week in range(1, BASELINE_WEEKS + 1):
            past = local - dt.timedelta(weeks=week)                   # même heure d'horloge, 7 x n jours plus tôt (le changement d'heure ne décale rien)
            if declared and schedule.is_closed_day(past.date()):
                continue
            point = series.get(past.astimezone(UTC).replace(minute=0, second=0, microsecond=0))
            if point is not None:
                points.append(point)
        if len(points) < MIN_BASELINE_POINTS:
            out.append((h, SKIP, None))
            continue
        median = statistics.median(points)
        mad = statistics.median(abs(p - median) for p in points) * MAD_SCALE
        limit = median + max(k * mad, median * min_excess_pct / 100.0)
        out.append((h, BREACH if value > limit else NORMAL,
                    {"value": value, "median": median, "limit": limit}))
    return out


def max_exceeded_steps(series: Series, hours: list[dt.datetime], maximum: float) -> list[tuple]:
    """Règle `max_exceeded` : consommation horaire supérieure au `max` du flux (information du fichier d'usine, en unité de la ressource par heure)."""
    out = []
    for h in hours:
        value = series.get(h)
        if value is None:
            out.append((h, UNKNOWN, None))
        else:
            out.append((h, BREACH if value > maximum else NORMAL, {"value": value, "max": maximum}))
    return out


def stock_low_steps(levels: dict, hours: list[dt.datetime], capacity: float | None, pct: float) -> list[tuple]:
    """Règle `stock_low` : niveau (mesuré ou déduit, en fin d'heure) sous `pct` % de la capacité. Capacité inconnue : règle non applicable. Niveau absent : `UNKNOWN`."""
    if not capacity or capacity <= 0:
        return []
    limit = capacity * pct / 100.0
    out = []
    for h in hours:
        level = levels.get(h)
        if level is None:
            out.append((h, UNKNOWN, None))
        else:
            out.append((h, BREACH if level < limit else NORMAL,
                        {"level": level, "limit": limit, "capacity": capacity, "pct": level / capacity * 100.0}))
    return out


# ============================================================================ gravité, détail, message
def _round(value, digits=3):
    return None if value is None else round(float(value), digits)


def severity_for(rule: str, episode: Episode, params: dict, override: str | None, detail: dict) -> str:
    """Gravité d'un épisode : celle réglée pour la règle, sauf montée en `critical` prévue par la règle quand la gravité n'a pas été changée à la main.

    no_data : critique à `critical_hours` heures sans valeur ; stock_low : critique sous la moitié du seuil ; source_fallback : critique quand aucune autre source ne prend le relais."""
    if override is not None:
        return override
    base = RULES[rule].severity
    if rule == "no_data" and episode.hours >= params["critical_hours"]:
        return "critical"
    if rule == "stock_low" and detail.get("min_pct") is not None and detail["min_pct"] < params["low_pct"] / 2.0:
        return "critical"
    if rule == "source_fallback" and not detail.get("fallback_to"):
        return "critical"
    return base


def episode_detail(rule: str, episode: Episode, unit: str | None, params: dict, previous: dict | None = None) -> dict:
    """Faits de l'alerte (colonne `detail`). `previous` : le détail déjà enregistré (les extrêmes ne reculent jamais d'une évaluation à l'autre)."""
    previous = previous or {}
    d: dict[str, Any] = {"unit": unit, "hours": episode.hours}
    last = episode.last or {}
    peak = max([x for x in (episode.peak, previous.get("peak")) if x is not None], default=None)
    if rule == "no_data":
        d.update({"since": episode.started_at.astimezone(UTC).isoformat()})
    elif rule == "off_hours_consumption":
        d.update({"observed": _round(last.get("value")), "expected": _round(last.get("limit")), "baseline": _round(last.get("baseline")),
                  "usual": _round(last.get("usual")), "ratio": params["ratio"], "peak": _round(peak)})
    elif rule == "abnormal_high":
        d.update({"observed": _round(last.get("value")), "expected": _round(last.get("limit")), "median": _round(last.get("median")),
                  "k": params["k"], "peak": _round(peak)})
    elif rule == "max_exceeded":
        d.update({"observed": _round(last.get("value")), "expected": _round(last.get("max")), "max": _round(last.get("max")),
                  "peak": _round(peak)})
    elif rule == "stock_low":
        low = [x for x in (episode.min_pct, previous.get("min_pct")) if x is not None]
        d.update({"observed": _round(last.get("level")), "expected": _round(last.get("limit")), "capacity": _round(last.get("capacity")),
                  "pct": _round(last.get("pct"), 1), "threshold_pct": params["low_pct"], "min_pct": _round(min(low), 1) if low else None})
    return d


def message_of(rule: str, detail: dict) -> dict:
    """Message d'une alerte : `{"key": "alerts.msg.<variante>", "params": {...}}` (registre de l'interface : frontend/src/features/alerts/messages.ts).

    Le texte (en / fr / it) est dans l'interface et dans notify.py ; jamais en base. Paramètres = nombres BRUTS ; `value`, `expected`, `max`, `level`
    et `threshold` partagent l'unique `unit` (pour `stock_low`, `level` et `threshold` sont donc tous deux dans l'unité du stock). Un paramètre
    inconnu est `None` (jamais 0). Les paramètres en plus (`peak`, `baseline`, `median`, `capacity`, `pct`, `threshold_pct`, `since`, `*_names`)
    servent aux e-mails et au détail ; le front les ignore."""
    d = detail or {}
    unit = d.get("unit") or None
    if rule == "no_data":
        return {"key": "alerts.msg.no_data", "params": {"hours": d.get("hours"), "since": d.get("since")}}
    if rule == "off_hours_consumption":
        return {"key": "alerts.msg.off_hours_consumption",
                "params": {"value": d.get("observed"), "expected": d.get("expected"), "unit": unit, "hours": d.get("hours"),
                           "baseline": d.get("baseline"), "peak": d.get("peak")}}
    if rule == "abnormal_high":
        return {"key": "alerts.msg.abnormal_high",
                "params": {"value": d.get("observed"), "expected": d.get("expected"), "unit": unit, "hours": d.get("hours"),
                           "median": d.get("median"), "peak": d.get("peak")}}
    if rule == "max_exceeded":
        return {"key": "alerts.msg.max_exceeded",
                "params": {"value": d.get("observed"), "max": d.get("max"), "unit": unit, "hours": d.get("hours"), "peak": d.get("peak")}}
    if rule == "stock_low":
        return {"key": "alerts.msg.stock_low",
                "params": {"level": d.get("observed"), "threshold": d.get("expected"), "unit": unit, "capacity": d.get("capacity"),
                           "pct": d.get("pct"), "threshold_pct": d.get("threshold_pct")}}
    if rule == "source_fallback":
        params = {"source": d.get("source_name"), "source_names": d.get("source_names"), "since": d.get("since")}
        if d.get("fallback_to"):
            params.update({"other": d.get("fallback_to_name"), "other_names": d.get("fallback_to_names")})
            return {"key": "alerts.msg.source_fallback", "params": params}
        return {"key": "alerts.msg.source_none", "params": params}
    if rule == "source_drift":
        return {"key": "alerts.msg.source_drift",
                "params": {"source": d.get("source_name"), "source_names": d.get("source_names"),
                           "other": d.get("against_name"), "other_names": d.get("against_names"),
                           "gap_pct": d.get("gap_pct"), "tolerance_pct": d.get("tolerance_pct")}}
    return {"key": f"alerts.msg.{rule}", "params": d}


# ============================================================================ base de données : lecture
def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def data_end(conn) -> dt.datetime | None:
    """Fin (exclue) des données : heure qui suit la dernière mesure."""
    row = _q(conn, "SELECT max(ts) AS last FROM measurement")[0]
    return None if row["last"] is None else row["last"].astimezone(UTC) + HOUR


def rule_settings(conn) -> dict[str, dict]:
    """Réglages EFFECTIFS de chaque règle : {règle: {enabled, severity, severity_override, params, overrides, defaults}}."""
    rows = {r["rule"]: r for r in _q(conn, "SELECT rule, enabled, severity, params FROM alert_rule")}
    out = {}
    for code, definition in RULES.items():
        row = rows.get(code)
        overrides = (row["params"] if row else None) or {}
        out[code] = {"rule": code, "enabled": True if row is None else row["enabled"],
                     "severity": (row["severity"] if row and row["severity"] else definition.severity),
                     "severity_override": row["severity"] if row else None,
                     "params": merge_params(code, overrides), "overrides": overrides, "defaults": definition.defaults()}
    return out


def rule_to_api(settings: dict) -> dict:
    """Forme d'une règle dans `GET /alerts/rules`."""
    definition = RULES[settings["rule"]]
    return {"rule": settings["rule"], "enabled": settings["enabled"], "severity": settings["severity"], "params": settings["params"],
            "defaults": settings["defaults"], "param_schema": [p.schema() for p in definition.params]}


def save_rule(conn, rule: str, enabled: bool, severity: str | None, params: dict, user_id: int | None) -> dict:
    """Enregistre le réglage d'une règle (déjà validé par `validate_rule_update`) ; retourne ses réglages effectifs."""
    conn.execute("""INSERT INTO alert_rule (rule, enabled, severity, params, updated_by, updated_at) VALUES (%s, %s, %s, %s, %s, now())
                    ON CONFLICT (rule) DO UPDATE SET enabled = EXCLUDED.enabled, severity = EXCLUDED.severity, params = EXCLUDED.params,
                        updated_by = EXCLUDED.updated_by, updated_at = now()""",
                 (rule, enabled, severity, Jsonb(params), user_id))
    return rule_settings(conn)[rule]


@dataclass
class FlowInfo:
    flow_id: int
    code: str
    from_entity: str
    to_entity: str
    resource: str
    unit: str | None
    is_loss: bool
    usage: str
    mode: str
    maximum: float | None

    @property
    def entity(self) -> str:
        """Équipement concerné : celui qui PERD (origine) pour une perte, sinon celui qui reçoit le flux."""
        return self.from_entity if self.is_loss else self.to_entity


def active_flows(conn) -> list[FlowInfo]:
    return [FlowInfo(r["flow_id"], r["code"], r["from_entity"], r["to_entity"], r["resource_code"], r["unit"], r["is_loss"], r["usage"],
                     r["measurement_mode"], r["max_quantity"])
            for r in _q(conn, """SELECT f.flow_id, f.code, f.from_entity, f.to_entity, f.resource_code, r.unit, f.is_loss, f.usage,
                                        f.measurement_mode, f.max_quantity
                                 FROM flow f JOIN resource r ON r.code = f.resource_code WHERE f.active ORDER BY f.flow_id""")]


def load_series(conn, flow_ids: list[int], start: dt.datetime, end: dt.datetime) -> dict[int, Series]:
    """Mesures horaires [start, end[ de ces flux : {flux: {heure UTC: quantité}}. Les heures sans mesure sont ABSENTES (jamais 0)."""
    out: dict[int, Series] = {fid: {} for fid in flow_ids}
    if not flow_ids:
        return out
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute("SELECT flow_id, ts, quantity FROM measurement WHERE flow_id = ANY(%s) AND ts >= %s AND ts < %s", (flow_ids, start, end))
        for fid, ts, quantity in cur:
            out[fid][ts.astimezone(UTC)] = quantity
    return out


def first_measurements(conn, flow_ids: list[int]) -> dict[int, dt.datetime]:
    if not flow_ids:
        return {}
    return {r["flow_id"]: r["first"].astimezone(UTC) for r in _q(
        conn, "SELECT flow_id, min(ts) AS first FROM measurement WHERE flow_id = ANY(%s) GROUP BY flow_id", (flow_ids,))}


def watched_stocks(conn) -> list[dict]:
    """Stocks surveillés par « stock bas » : ceux qui sont LIVRÉS (alimentés depuis l'extérieur), et ceux dont un flux d'entrée déclare un seuil `low_pct` (cuve remplie
    par l'usine, ex. l'eau osmosée de la chaudière). [{entity, resource, unit, capacity, low_pct}] ; `low_pct` None = défaut de la règle."""
    rows = _q(conn, """SELECT f.to_entity AS entity, f.resource_code AS resource, r.unit, max(f.max_quantity) AS capacity, max(f.low_level_pct) AS low_pct
                       FROM flow f JOIN resource r ON r.code = f.resource_code JOIN entity e ON e.code = f.to_entity
                       WHERE f.usage = 'storage' AND f.active AND e.active GROUP BY 1, 2, 3 ORDER BY 1, 2""")
    return [{**r, "low_pct": None if r["low_pct"] is None else float(r["low_pct"])} for r in rows
            if r["low_pct"] is not None or storage.refill_flow_id(conn, r["entity"], r["resource"]) is not None]


def stock_levels(conn, entity: str, resource: str, start: dt.datetime, end: dt.datetime) -> dict[dt.datetime, float | None]:
    """Niveau en FIN de chaque heure de [start, end[ : capteur de niveau (`storage_reading`) ou niveau estimé (capteur muet, stock sans capteur) ; heure sans niveau = absente."""
    # capteur de niveau, ou niveau estimé quand le capteur est muet (dernier niveau connu + livraisons - sorties), ou niveau déduit sans capteur
    return {h.astimezone(UTC): v["level"] for h, v in storage.effective_levels(conn, entity, resource, start, end).items() if v["level"] is not None}


# ============================================================================ base de données : réconciliation des épisodes
@dataclass
class Subject:
    """Ce qu'une règle surveille : un flux (ou un stock) et sa suite d'états."""
    key: str                                  # dedupe_key
    steps: list[tuple]
    flow_id: int | None
    entity: str | None
    resource: str | None
    unit: str | None
    params: dict = field(default_factory=dict)      # paramètres propres au sujet (ex. seuil de stock bas du flux), prioritaires sur ceux de la règle


def _existing(conn, rule: str, start: dt.datetime) -> dict[str, list[dict]]:
    """Alertes de la règle qui touchent la fenêtre (non résolues, ou résolues à partir de son début), par `dedupe_key`, les plus anciennes d'abord."""
    out: dict[str, list[dict]] = {}
    for r in _q(conn, """SELECT alert_id, dedupe_key, started_at, last_seen_at, ended_at, status, severity, detail FROM alert
                         WHERE rule = %s AND (ended_at IS NULL OR ended_at >= %s) ORDER BY started_at, alert_id""", (rule, start)):
        out.setdefault(r["dedupe_key"], []).append(r)
    return out


def _utc(ts):
    return None if ts is None else ts.astimezone(UTC)


def _resolve(conn, alert_id: int, ended_at: dt.datetime, last_seen: dt.datetime | None = None, reason: str | None = None) -> None:
    conn.execute("""UPDATE alert SET status = 'resolved', ended_at = GREATEST(%s, started_at),
                        last_seen_at = COALESCE(%s, last_seen_at), detail = CASE WHEN %s::text IS NULL THEN detail ELSE detail || jsonb_build_object('resolved_by', %s::text) END
                    WHERE alert_id = %s AND status <> 'resolved'""", (ended_at, last_seen, reason, reason, alert_id))


def _reconcile_subject(conn, rule: str, subject: Subject, episodes: list[Episode], existing: list[dict], window_start: dt.datetime,
                       params: dict, override: str | None, summary: dict) -> None:
    """Met les alertes d'un sujet d'accord avec les épisodes calculés (voir l'en-tête du module)."""
    by_start = {_utc(a["started_at"]): a for a in existing}
    params = {**params, **subject.params}
    starts = {ep.started_at for ep in episodes}
    for alert in existing:                                           # alerte non résolue dans la fenêtre que plus aucun épisode ne justifie (règle réglée autrement,
        if alert["status"] != "resolved" and _utc(alert["started_at"]) not in starts and _utc(alert["started_at"]) >= window_start:    # données corrigées ou
            _resolve(conn, alert["alert_id"], _utc(alert["last_seen_at"]), reason="reevaluated")   # arrivées en retard) : résolue AVANT d'ouvrir l'épisode
            summary["resolved"] += 1                                 # qui la remplace (index unique : une seule alerte non résolue par sujet)
    for ep in episodes:                                              # ordre chronologique : on résout avant d'ouvrir la suivante (index unique)
        alert = by_start.get(ep.started_at)
        if alert is not None and alert["status"] == "resolved" and ep.ended_at is None:
            alert = None                                             # résolue (règle désactivée puis réactivée, données corrigées) alors que la condition dure : NOUVELLE alerte
        if alert is not None:
            ep.last_seen_at = max(ep.last_seen_at, _utc(alert["last_seen_at"]))
        previous = alert["detail"] if alert else None
        detail = episode_detail(rule, ep, subject.unit, params, previous)
        if previous and not ep.last:                                 # aucune heure concernée dans la fenêtre lue : on garde les faits déjà enregistrés
            detail = {**previous, "hours": detail["hours"]}
        severity = severity_for(rule, ep, params, override, detail)
        if alert is None:
            status = "open" if ep.ended_at is None else "resolved"
            conn.execute("""INSERT INTO alert (rule, severity, flow_id, entity_code, resource_code, started_at, last_seen_at, ended_at, status, dedupe_key, detail)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                         (rule, severity, subject.flow_id, subject.entity, subject.resource, ep.started_at, ep.last_seen_at, ep.ended_at, status,
                          subject.key, Jsonb(detail)))
            summary["created"] += 1
            summary["resolved"] += ep.ended_at is not None
            continue
        if alert["status"] == "resolved":
            continue                                                 # une alerte résolue est définitive (la même condition qui revient = nouvelle alerte)
        conn.execute("UPDATE alert SET severity = %s, last_seen_at = %s, detail = %s WHERE alert_id = %s",
                     (severity, max(ep.last_seen_at, _utc(alert["last_seen_at"])), Jsonb(detail), alert["alert_id"]))
        if ep.ended_at is not None:
            _resolve(conn, alert["alert_id"], ep.ended_at)
            summary["resolved"] += 1


def _resolve_orphans(conn, rule: str, live_keys: set[str], as_of: dt.datetime, summary: dict) -> None:
    """Alertes non résolues d'une règle dont le sujet n'existe plus (flux retiré, règle désactivée, stock sans capacité) : résolues à l'heure d'évaluation."""
    for r in _q(conn, "SELECT alert_id, dedupe_key FROM alert WHERE rule = %s AND status <> 'resolved'", (rule,)):
        if r["dedupe_key"] not in live_keys:
            _resolve(conn, r["alert_id"], as_of, reason="subject_gone")
            summary["resolved"] += 1


def _carry_of(existing: list[dict], window_start: dt.datetime) -> dt.datetime | None:
    """Début de l'alerte qui était déjà en cours au début de la fenêtre (la plus récente), sinon None."""
    carry = [_utc(a["started_at"]) for a in existing
             if _utc(a["started_at"]) < window_start and (a["ended_at"] is None or _utc(a["ended_at"]) >= window_start)]
    return max(carry) if carry else None


def _run_rule(conn, rule: str, subjects: list[Subject], window_start: dt.datetime, as_of: dt.datetime, params: dict, override: str | None,
              summary: dict, min_hours: int, clear_hours: int) -> None:
    existing = _existing(conn, rule, window_start)
    for subject in subjects:
        mine = existing.get(subject.key, [])
        episodes = track_episodes(subject.steps, min_hours=min_hours, clear_hours=clear_hours, carry=_carry_of(mine, window_start))
        _reconcile_subject(conn, rule, subject, episodes, mine, window_start, params, override, summary)
    _resolve_orphans(conn, rule, {s.key for s in subjects}, as_of, summary)


# ============================================================================ les règles côté base
def _subjects_no_data(conn, flows, hours, start, end, params) -> list[Subject]:
    measured = [f for f in flows if f.mode == "measured"]
    series = load_series(conn, [f.flow_id for f in measured], start, end)
    first = first_measurements(conn, [f.flow_id for f in measured])
    # Flux dont une source capteur / manuelle a une source de relais (priorité suivante) : une heure sans valeur encore dans le délai de grâce sera comblée
    # par le relais (sources._resolve_flow : en attente tant que end < h + 1 h + délai, soit h >= end - délai) ; elle n'est pas comptée comme absente.
    # Sans relais, rien ne la comblera : l'absence compte dès la première heure, comme avant.
    grace = {r["flow_id"]: r["stale"] for r in _q(conn, """SELECT w.flow_id, max(w.stale_after_hours) AS stale FROM flow_source w
                                                          WHERE w.status = 'active' AND w.kind IN ('sensor', 'manual')
                                                            AND EXISTS (SELECT 1 FROM flow_source o WHERE o.flow_id = w.flow_id AND o.status = 'active'
                                                                        AND o.priority > w.priority)
                                                          GROUP BY w.flow_id""")}
    # Flux déduit d'une sonde de niveau silencieuse mais pas en panne : il attend la prochaine lecture, qui comblera ces heures.
    from . import sources
    pending = {fid: end - hours_ * HOUR for fid, hours_ in grace.items()}
    for fid, since in sources.waiting_flows(conn).items():
        pending[fid] = min(since, pending.get(fid, since))
    return [Subject(f"no_data:{f.code}", no_data_steps(series[f.flow_id], hours, first.get(f.flow_id), pending.get(f.flow_id)),
                    f.flow_id, f.entity, f.resource, f.unit)
            for f in measured]


def _consumption_flows(flows) -> list[FlowInfo]:
    """Flux de CONSOMMATION : usage `consumption`, hors pertes et hors flux déduits d'un bilan (un transit ou un stock n'est pas une consommation)."""
    return [f for f in flows if f.usage == "consumption" and not f.is_loss and f.mode != "computed"]


def _subjects_off_hours(conn, flows, hours, start, end, params, schedule) -> list[Subject]:
    if not schedule.declared:
        return []
    chosen = _consumption_flows(flows)
    lookback = start - dt.timedelta(days=REFERENCE_DAYS + 1)
    series = load_series(conn, [f.flow_id for f in chosen], lookback, end)
    open_hours = open_hours_between(schedule, lookback, end)
    closed_hours = closed_hours_between(schedule, lookback, end)
    return [Subject(f"off_hours_consumption:{f.code}", off_hours_steps(series[f.flow_id], hours, schedule, params["ratio"], open_hours, closed_hours),
                    f.flow_id, f.entity, f.resource, f.unit) for f in chosen]


def _subjects_abnormal(conn, flows, hours, start, end, params, schedule, tz) -> list[Subject]:
    chosen = _consumption_flows(flows)
    series = load_series(conn, [f.flow_id for f in chosen], start - dt.timedelta(weeks=BASELINE_WEEKS, days=1), end)
    return [Subject(f"abnormal_high:{f.code}", abnormal_high_steps(series[f.flow_id], hours, tz, schedule, params["k"], params["min_excess_pct"]),
                    f.flow_id, f.entity, f.resource, f.unit) for f in chosen]


def _subjects_max(conn, flows, hours, start, end, params) -> list[Subject]:
    chosen = [f for f in _consumption_flows(flows) if f.maximum]
    series = load_series(conn, [f.flow_id for f in chosen], start, end)
    return [Subject(f"max_exceeded:{f.code}", max_exceeded_steps(series[f.flow_id], hours, f.maximum), f.flow_id, f.entity, f.resource, f.unit)
            for f in chosen]


def _subjects_stock(conn, hours, start, end, params) -> list[Subject]:
    out = []
    for s in watched_stocks(conn):
        pct = s["low_pct"] if s["low_pct"] is not None else params["low_pct"]
        levels = stock_levels(conn, s["entity"], s["resource"], start, end)
        out.append(Subject(f"stock_low:{s['entity']}:{s['resource']}", stock_low_steps(levels, hours, s["capacity"], pct), None, s["entity"], s["resource"],
                           s["unit"], {"low_pct": pct}))             # `low_pct` : le seuil réellement appliqué (celui du flux, sinon celui de la règle)
    return out


# ---------------------------------------------------------------------------- règles en miroir (événements de sources)
def _source_names(row) -> tuple[str | None, dict | None]:
    return row["name"] or row["code"], row["name_i18n"]


def _mirror_events(conn, since: dt.datetime) -> list[dict]:
    return _q(conn, """SELECT e.event_id, e.flow_id, e.kind, e.started_at, e.ended_at, e.detail, f.code AS flow_code, f.from_entity, f.to_entity, f.is_loss,
                              f.resource_code, r.unit, s.code AS source_code, s.name AS source_name, s.name_i18n AS source_names
                       FROM flow_source_event e JOIN flow f ON f.flow_id = e.flow_id JOIN resource r ON r.code = f.resource_code
                            JOIN flow_source s ON s.source_id = e.source_id
                       WHERE f.active AND (e.ended_at IS NULL OR e.ended_at >= %s) ORDER BY e.started_at, e.event_id""", (since,))


def _mirror(conn, settings: dict, as_of: dt.datetime, window_start: dt.datetime, summary: dict) -> None:
    """`source_fallback` et `source_drift` : une alerte par événement `flow_source_event`, résolue quand l'événement se ferme.

    Reconnue d'abord par sa clé `event:<id>`, puis par (règle, flux, source, première heure) : un rejeu d'historique qui renumérote les événements de dérive
    ne crée donc pas de doublon. Un événement qui disparaît (comblé par des valeurs retardataires) résout son alerte."""
    last_seen_open = as_of - HOUR
    names = {r["code"]: (r["name"], r["name_i18n"]) for r in _q(conn, "SELECT code, name, name_i18n FROM flow_source")}
    events = _mirror_events(conn, window_start)
    for rule in MIRROR_RULES:
        cfg = settings[rule]
        kind = "fallback" if rule == "source_fallback" else "drift"
        existing = _q(conn, """SELECT alert_id, dedupe_key, flow_id, started_at, status, detail FROM alert
                               WHERE rule = %s AND (ended_at IS NULL OR ended_at >= %s)""", (rule, window_start))
        by_key = {a["dedupe_key"]: a for a in existing}
        by_identity = {(a["flow_id"], a["detail"].get("source"), _utc(a["started_at"])): a for a in existing}
        seen: set[int] = set()
        if cfg["enabled"]:
            for e in (e for e in events if e["kind"] == kind):
                key = f"event:{e['event_id']}"
                started, ended = _utc(e["started_at"]), _utc(e["ended_at"])
                alert = by_key.get(key) or by_identity.get((e["flow_id"], e["source_code"], started))
                detail: dict[str, Any] = {"unit": e["unit"], "event_id": e["event_id"], "kind": kind, "source": e["source_code"],
                                          "source_name": e["source_name"] or e["source_code"], "source_names": e["source_names"],
                                          "since": started.isoformat(), "hours": max(1, int(((ended or as_of) - started) / HOUR))}
                raw = e["detail"] or {}
                if kind == "fallback":
                    other = raw.get("fallback_to")
                    detail.update({"fallback_to": other, "fallback_to_name": (names.get(other) or (other, None))[0] if other else None,
                                   "fallback_to_names": (names.get(other) or (None, None))[1] if other else None})
                else:
                    against = raw.get("against")
                    detail.update({"against": against, "against_name": (names.get(against) or (against, None))[0] if against else None,
                                   "against_names": (names.get(against) or (None, None))[1] if against else None,
                                   "gap_pct": raw.get("gap_pct"), "tolerance_pct": raw.get("tolerance_pct")})
                severity = severity_for(rule, Episode(started, ended or last_seen_open, ended), {}, cfg["severity_override"], detail)
                entity = e["from_entity"] if e["is_loss"] else e["to_entity"]
                last_seen = ended or last_seen_open
                if alert is None:
                    conn.execute("""INSERT INTO alert (rule, severity, flow_id, entity_code, resource_code, started_at, last_seen_at, ended_at, status, dedupe_key, detail)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                                 (rule, severity, e["flow_id"], entity, e["resource_code"], started, max(last_seen, started), ended,
                                  "resolved" if ended else "open", key, Jsonb(detail)))
                    summary["created"] += 1
                    summary["resolved"] += ended is not None
                    continue
                seen.add(alert["alert_id"])
                if alert["status"] == "resolved":
                    continue
                conn.execute("UPDATE alert SET severity = %s, last_seen_at = %s, detail = %s, dedupe_key = %s WHERE alert_id = %s",
                             (severity, max(last_seen, started), Jsonb(detail), key, alert["alert_id"]))
                if ended is not None:
                    _resolve(conn, alert["alert_id"], ended)
                    summary["resolved"] += 1
        for a in existing:                                           # alerte en cours dont l'événement n'existe plus (ou règle désactivée)
            if a["status"] != "resolved" and a["alert_id"] not in seen:
                _resolve(conn, a["alert_id"], as_of, reason="subject_gone" if cfg["enabled"] else "rule_disabled")
                summary["resolved"] += 1


# ============================================================================ évaluation
def evaluate(conn, as_of: dt.datetime | None = None, since: dt.datetime | None = None, *, notify: str = "send") -> dict:
    """Évalue les règles sur les heures complètes déjà écrites et met les alertes à jour (idempotent). Retourne un résumé.

    * `as_of` : instant d'évaluation (défaut : la fin des données). Seules les heures terminées avant `as_of` comptent.
    * `since` : première heure nouvelle (défaut : les 72 dernières heures). La fenêtre relue commence 48 h avant.
    * `notify` : `send` (e-mails aux destinataires, voir notify.py), `skip` (rejeu d'historique : marque les alertes comme traitées sans rien envoyer)
      ou `none` (ne touche pas aux notifications).
    Un verrou consultatif PostgreSQL (distinct de celui de live.py) empêche deux évaluations simultanées : la seconde ne fait rien (`skipped`).
    Une base sans tables d'alertes (migration 017 non appliquée) lève psycopg.errors.UndefinedTable : à l'appelant de la traiter.
    """
    summary = {"created": 0, "resolved": 0, "hours": 0, "skipped": None, "as_of": None}
    end = floor_hour(as_of) if as_of is not None else data_end(conn)
    if end is None:
        summary["skipped"] = "no_data"
        return summary
    first = _q(conn, "SELECT min(ts) AS first FROM measurement")[0]["first"]
    if first is None:
        summary["skipped"] = "no_data"
        return summary
    start = min(end - MIN_LOOKBACK, (floor_hour(since) - CONTEXT) if since is not None else end - MIN_LOOKBACK)
    start = max(start, floor_hour(first))
    if start >= end:
        summary["skipped"] = "empty_window"
        return summary
    hours = _hours(start, end)
    summary.update({"hours": len(hours), "as_of": end.isoformat()})
    with conn.transaction():
        if not _q(conn, "SELECT pg_try_advisory_xact_lock(%s, hashtext(current_schema())) AS got", (LOCK_KEY,))[0]["got"]:
            summary["skipped"] = "locked"
            return summary
        settings = rule_settings(conn)
        flows = active_flows(conn)
        site = _q(conn, "SELECT timezone FROM site")
        if not site:
            summary["skipped"] = "no_site"
            return summary
        tz = ZoneInfo(site[0]["timezone"])
        schedule = sched.load_schedule(conn) or sched.Schedule(tz)

        def run(rule: str, build: Callable[[dict], list[Subject]], min_key: str | None) -> None:
            cfg = settings[rule]
            subjects = build(cfg["params"]) if cfg["enabled"] else []
            _run_rule(conn, rule, subjects, start, end, cfg["params"], cfg["severity_override"], summary,
                      cfg["params"][min_key] if min_key else 1, cfg["params"]["clear_hours"])

        run("no_data", lambda p: _subjects_no_data(conn, flows, hours, start, end, p), "hours")
        run("off_hours_consumption", lambda p: _subjects_off_hours(conn, flows, hours, start, end, p, schedule), "min_hours")
        run("abnormal_high", lambda p: _subjects_abnormal(conn, flows, hours, start, end, p, schedule if schedule.declared else None, tz), "min_hours")
        run("max_exceeded", lambda p: _subjects_max(conn, flows, hours, start, end, p), "min_hours")
        run("stock_low", lambda p: _subjects_stock(conn, hours, start, end, p), None)          # une heure sous le seuil suffit
        _mirror(conn, settings, end, start, summary)
    if notify != "none":
        from . import notify as notifier
        try:
            summary["notifications"] = notifier.notify_new_alerts(conn, end, mode=notify)
        except psycopg.Error as exc:                                 # une notification ratée n'invalide jamais l'évaluation
            log.warning("notifications non traitées : %s", str(exc).splitlines()[0])
    log.info("alertes évaluées jusqu'à %s : %d créée(s), %d résolue(s)", end.isoformat(), summary["created"], summary["resolved"])
    return summary


def backfill(conn, start: dt.datetime, end: dt.datetime) -> dict:
    """Rejeu d'historique (`flowmon simulate`) : évalue d'un coup toute la période [start, end[, sans notification (alertes marquées « traitées »)."""
    return evaluate(conn, as_of=end, since=start, notify="skip")


# ============================================================================ lecture pour l'API et la ligne de commande
def summary_counts(conn) -> dict:
    """Forme de `GET /alerts/summary` : `open` = alertes en cours (ouvertes ou acquittées), `by_severity` = celles qui ne sont PAS acquittées, par gravité
    (une critique déjà acquittée ne fait plus rougir la pastille), `unacknowledged` = leur total."""
    rows = _q(conn, "SELECT severity, status, count(*) AS n FROM alert WHERE status <> 'resolved' GROUP BY severity, status")
    by = {s: 0 for s in SEVERITIES}
    ongoing = 0
    for r in rows:
        ongoing += r["n"]
        if r["status"] == "open":
            by[r["severity"]] += r["n"]
    return {"open": ongoing, "by_severity": by, "unacknowledged": sum(by.values())}
