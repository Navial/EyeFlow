"""Évaluation PÉRIODIQUE sans simulateur (NOTES_O.md §17.2, O22) : sources de valeur et alertes recalculées toutes les heures, pour chaque projet.

Sans simulation, rien ne rappelait `sources.refresh_all` ni `alerts.evaluate` quand un capteur se taisait : la bascule vers la source suivante
(délai de grâce `stale_after_hours` écoulé) et les alertes n'arrivaient qu'à la prochaine écriture. Ce module lance, dans `flowmon serve`, une boucle
de fond (fil démon, même motif que live.py) qui fait une PASSE au démarrage puis à chaque heure pleine (+ la marge de live.py) :

  pour chaque projet (projet par défaut d'abord, puis les autres usines) :
    0. `ingest.settle_levels` : niveau des heures terminées depuis la dernière lecture d'une sonde qui ne parle qu'au changement ;
    1. `sources.refresh_all` sur les `hours` dernières heures terminées (48 par défaut) avec `now` = l'heure réelle : estimations, répartition des
       relevés manuels, valeur de référence, événements de bascule et de dérive ;
    2. `alerts.evaluate(as_of = fin de la fenêtre, since = début de la fenêtre)` : alertes et notifications (idempotent : une alerte déjà connue
       n'est ni recréée ni renotifiée).

Règles :
* UN seul processus fait les passes : verrou consultatif PostgreSQL de session (`LOCK_KEY`, distinct de celui de live.py et de celui d'alerts.py),
  pris par le « meneur » et gardé tant que sa connexion vit ; les autres processus attendent (`standby`) et prennent le relais s'il s'arrête.
* Si la simulation en continu tourne (dans ce processus, ou verrou de live.py tenu ailleurs), le projet par défaut (le seul qu'elle écrit) est laissé
  de côté : elle fait déjà ces deux étapes à chaque heure écrite.
* Une erreur sur un projet est journalisée et n'arrête ni les autres projets ni la boucle ; une connexion perdue est rouverte (attente croissante).
* La fenêtre ne commence jamais avant la première valeur connue du projet (mesure, ou valeur d'un capteur / d'une saisie) : un projet qui n'a jamais
  reçu de donnée ne reçoit pas d'estimations (on n'invente rien) ; ses alertes sont tout de même évaluées (elles ne trouvent rien).
* Réglage : `FLOWMON_SCHEDULER` (`on` par défaut | `off`, mêmes mots que `FLOWMON_SIMULATION` ; autre valeur = erreur au démarrage), option
  `--no-scheduler` de `flowmon serve` (l'emporte), `FLOWMON_SCHEDULER_HOURS` (fenêtre en heures, entier >= 1 ; vide = 48).
* Passe à la main : `flowmon evaluate [--project CODE] [--hours N]` (`run_pass`, sans le verrou du meneur : les deux étapes sont idempotentes et
  `alerts.evaluate` a son propre verrou de transaction).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import threading
from dataclasses import dataclass, field
from typing import Callable

import psycopg
from psycopg.rows import dict_row

from . import alerts, ingest, projects
from .live import DEFAULT_MARGIN, FALSE_WORDS, TRUE_WORDS, _close, _first_line, last_complete_hour, next_hour_due, utc_now

log = logging.getLogger("flowmon.scheduler")

HOUR = dt.timedelta(hours=1)
SCHEDULER_VAR = "FLOWMON_SCHEDULER"
HOURS_VAR = "FLOWMON_SCHEDULER_HOURS"
DEFAULT_HOURS = 48                                       # fenêtre relue à chaque passe (heures terminées)
LOCK_KEY = 0x666C6F7773636864                            # « flowschd » : verrou du meneur (live.py : « flowlive » ; alerts.py : clé double « flow » + schéma)
STANDBY_RETRY = 60.0                                     # secondes entre deux demandes de verrou quand un autre processus mène
RETRY_MIN, RETRY_MAX = 30.0, 300.0                       # secondes entre deux tentatives après une erreur de connexion (x2 à chaque échec)
WAIT_SLICE = 1.0                                         # attente par tranches d'1 s : l'arrêt reste réactif


class SchedulerSettingError(ValueError):
    """Réglage illisible (FLOWMON_SCHEDULER ou FLOWMON_SCHEDULER_HOURS) : le démarrage échoue avec un message clair."""


class ProjectUnavailable(Exception):
    """Projet inutilisable pour une passe (schéma absent) : journalisé, les autres projets continuent."""


# ============================================================================ réglages
@dataclass
class SchedulerSettings:
    """Réglages de la boucle. `clock` et `sleep` ne servent qu'aux tests."""
    hours: int = DEFAULT_HOURS
    margin: dt.timedelta = DEFAULT_MARGIN
    notify: str = "send"
    standby_retry: float = STANDBY_RETRY
    retry_min: float = RETRY_MIN
    retry_max: float = RETRY_MAX
    clock: Callable[[], dt.datetime] = utc_now
    sleep: Callable[[float], bool] | None = field(default=None, repr=False)


def scheduler_requested(env=None, disabled: bool = False) -> bool:
    """L'évaluation périodique est-elle demandée ? ALLUMÉE PAR DÉFAUT.

    `FLOWMON_SCHEDULER` : absente ou vide = oui ; `on`, `1`, `true`, `yes`, `oui` = oui ; `off`, `0`, `false`, `no`, `non` = non (casse et espaces ignorés) ;
    toute autre valeur lève `SchedulerSettingError`, même avec `disabled` (jamais ignorée en silence). `disabled` = option `--no-scheduler` (l'emporte).
    """
    env = os.environ if env is None else env
    raw = str(env.get(SCHEDULER_VAR, "")).strip().lower()
    if raw and raw not in TRUE_WORDS and raw not in FALSE_WORDS:
        raise SchedulerSettingError(
            f"{SCHEDULER_VAR}={env.get(SCHEDULER_VAR)!r} n'est pas reconnue : valeurs acceptées {', '.join(TRUE_WORDS)} (évaluation périodique, valeur "
            f"par défaut) ou {', '.join(FALSE_WORDS)} (la couper).")
    return not disabled and raw not in FALSE_WORDS


def window_hours(env=None) -> int:
    """`FLOWMON_SCHEDULER_HOURS` : entier >= 1 ; absente ou vide = 48. Autre valeur : `SchedulerSettingError`."""
    env = os.environ if env is None else env
    raw = str(env.get(HOURS_VAR, "")).strip()
    if not raw:
        return DEFAULT_HOURS
    try:
        hours = int(raw)
    except ValueError:
        hours = 0
    if hours < 1:
        raise SchedulerSettingError(f"{HOURS_VAR}={env.get(HOURS_VAR)!r} : nombre entier d'heures attendu (>= 1 ; vide = {DEFAULT_HOURS}).")
    return hours


def settings_from_env(env=None, disabled: bool = False) -> SchedulerSettings | None:
    """Réglages d'après l'environnement (`flowmon serve`, `app_factory`). None = évaluation périodique coupée. Les deux variables sont lues (et
    vérifiées) même quand elle est coupée."""
    env = os.environ if env is None else env
    requested = scheduler_requested(env, disabled)
    hours = window_hours(env)
    return SchedulerSettings(hours=hours) if requested else None


# ============================================================================ une passe
def pass_window(now: dt.datetime, hours: int, margin: dt.timedelta = DEFAULT_MARGIN) -> tuple[dt.datetime, dt.datetime]:
    """[début, fin[ (UTC) des `hours` dernières heures TERMINÉES à `now` (même définition que live.py : ts + 1 h + marge <= now)."""
    if hours < 1:
        raise ValueError("la fenêtre doit compter au moins une heure")
    end = last_complete_hour(now, margin) + HOUR
    return end - hours * HOUR, end


def _one(conn, query, params=()):
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(query, params).fetchall()
    return rows[0] if rows else None


def first_known_hour(conn) -> dt.datetime | None:
    """Première heure où le projet a une valeur : mesure, ou valeur d'un capteur / d'une saisie (pas une estimation calculée, ni la valeur de
    référence qu'elle a produite). None : aucune."""
    from . import sources
    return sources.first_real_hour(conn)


def _schema_exists(conn, schema: str) -> bool:
    return _one(conn, "SELECT 1 AS x FROM pg_namespace WHERE nspname = %s", (schema,)) is not None


def _refresh(conn, start: dt.datetime, end: dt.datetime, now: dt.datetime) -> dict | None:
    """Étape 1 : sources de valeur. None = rien à faire (aucune source, ou projet sans aucune donnée)."""
    from . import sources
    if not sources.source_flow_codes(conn):
        return None
    first = first_known_hour(conn)
    if first is None:
        return None
    first = max(start, alerts.floor_hour(first))
    if first >= end:
        return None
    return sources.refresh_all(conn, first, end, now=now)


def evaluate_project(conn, project: dict, *, now: dt.datetime, hours: int, margin: dt.timedelta = DEFAULT_MARGIN, notify: str = "send",
                     recompute: bool = False) -> dict:
    """Passe sur UN projet (connexion en autocommit, `search_path` réglé ici puis rétabli). Lève en cas d'erreur (à l'appelant de la journaliser).
    `recompute` : rejoue aussi les lectures des capteurs réels sur la fenêtre (pleins, niveaux, silences), à la main après une mise à jour de l'application."""
    start, end = pass_window(now, hours, margin)
    schema = project["schema_name"]
    if schema != "public" and not _schema_exists(conn, schema):
        raise ProjectUnavailable(f"schéma '{schema}' introuvable")
    result = {"project": project["code"], "status": "done", "reason": None, "refresh": None, "alerts": None,
              "from": start.isoformat(), "to": end.isoformat()}
    with projects.use_schema(conn, schema):
        if _one(conn, "SELECT 1 AS x FROM site") is None:
            return {**result, "status": "skipped", "reason": "no_site"}
        with conn.transaction():
            ingest.settle_levels(conn, now)
            if recompute:
                ingest.recompute_window(conn, start, now)
        result["refresh"] = _refresh(conn, start, end, now)
        result["alerts"] = alerts.evaluate(conn, as_of=end, since=start, notify=notify)
    return result


def simulation_running(conn, local: bool = False) -> bool:
    """La simulation en continu écrit-elle le projet par défaut ? `local` = elle est lancée dans ce processus ; sinon on regarde son verrou
    consultatif (tenu par un autre processus). `conn` doit être sur le schéma `public`."""
    return bool(local) or projects.simulation_lock_held(conn)


def run_pass(conn, *, now: dt.datetime, hours: int = DEFAULT_HOURS, margin: dt.timedelta = DEFAULT_MARGIN, project: str | None = None,
             notify: str = "send", local_simulation: bool = False, recompute: bool = False) -> list[dict]:
    """Une passe : chaque projet (ou le seul `project`), l'un après l'autre. Retourne un résultat par projet :
    {"project", "status": done | skipped | error, "reason", "refresh", "alerts", "from", "to"}.

    Une erreur sur un projet est rangée dans son résultat (`error`, message d'une ligne) et la passe continue ; une connexion cassée, elle, remonte
    (rien d'autre ne peut se faire). `project` inconnu : ValueError.
    """
    rows = projects.list_projects(conn)
    if project is not None:
        rows = [r for r in rows if r["code"] == project]
        if not rows:
            raise ValueError(f"projet inconnu : '{project}'")
    out = []
    for row in rows:
        if row["schema_name"] == "public" and simulation_running(conn, local_simulation):
            out.append({"project": row["code"], "status": "skipped", "reason": "simulation", "refresh": None, "alerts": None})
            log.info("évaluation périodique : projet '%s' laissé à la simulation en continu (elle évalue déjà chaque heure écrite)", row["code"])
            continue
        try:
            result = evaluate_project(conn, row, now=now, hours=hours, margin=margin, notify=notify, recompute=recompute)
        except Exception as exc:                          # un projet en erreur n'arrête pas les autres
            if conn.closed or conn.broken:
                raise
            out.append({"project": row["code"], "status": "error", "reason": _first_line(exc), "refresh": None, "alerts": None})
            log.warning("évaluation périodique : projet '%s' en erreur : %s", row["code"], _first_line(exc))
            continue
        out.append(result)
        _log_result(result)
    return out


def _log_result(result: dict) -> None:
    if result["status"] == "skipped":
        log.info("évaluation périodique : projet '%s' ignoré (%s)", result["project"], result["reason"])
        return
    refresh, summary = result["refresh"], result["alerts"] or {}
    sources_text = ("sources : rien à recalculer" if refresh is None else
                    f"sources : {refresh['written']} valeur(s) de référence, {refresh['events_opened']} bascule(s) ouverte(s), "
                    f"{refresh['events_closed']} fermée(s)")
    alerts_text = (f"alertes : non évaluées ({summary['skipped']})" if summary.get("skipped") else
                   f"alertes : {summary.get('created', 0)} créée(s), {summary.get('resolved', 0)} résolue(s)")
    log.info("évaluation périodique : projet '%s' (%s -> %s) : %s ; %s", result["project"], result["from"], result["to"], sources_text, alerts_text)


# ============================================================================ boucle
class Scheduler:
    """Boucle de fond de `flowmon serve` (voir l'en-tête du module). `simulation_active` : la simulation en continu tourne-t-elle dans ce processus ?"""

    def __init__(self, database_url: str, settings: SchedulerSettings, simulation_active: Callable[[], bool] = lambda: False):
        self.url = database_url
        self.s = settings
        self.clock = settings.clock
        self.simulation_active = simulation_active
        self._stop = threading.Event()
        self._sleep = settings.sleep or self._stop.wait
        self._thread: threading.Thread | None = None
        self.status = "created"          # created | starting | standby | running | error | stopped
        self.last_error: str | None = None
        self.passes = 0                  # passes faites depuis le démarrage (tests, diagnostic)
        self.last_results: list[dict] = []

    @staticmethod
    def _try_lock(conn) -> bool:
        return bool(conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0])

    def _wait_until(self, target: dt.datetime) -> None:
        while not self._stop.is_set():
            remaining = (target - self.clock()).total_seconds()
            if remaining <= 0:
                return
            self._sleep(min(remaining, WAIT_SLICE))

    def _wait_for(self, seconds: float) -> None:
        self._wait_until(self.clock() + dt.timedelta(seconds=seconds))

    def tick(self, conn) -> list[dict]:
        """Une passe avec l'heure de la boucle (testable seule)."""
        results = run_pass(conn, now=self.clock(), hours=self.s.hours, margin=self.s.margin, notify=self.s.notify,
                           local_simulation=bool(self.simulation_active()))
        self.passes += 1
        self.last_results = results
        return results

    def run(self) -> None:
        """Verrou du meneur, passe, attente de l'heure pleine suivante, et ainsi de suite jusqu'à `stop()`. Ne lève jamais d'exception ordinaire."""
        self.status = "starting"
        conn, leader, delay = None, False, self.s.retry_min
        try:
            while not self._stop.is_set():
                try:
                    if conn is None or conn.closed:
                        conn = psycopg.connect(self.url, autocommit=True, application_name="flowmon-scheduler", options="-c jit=off")
                        leader = False
                    if not leader:
                        if not self._try_lock(conn):
                            if self.status != "standby":
                                log.info("évaluation périodique : un autre processus fait déjà les passes (verrou consultatif PostgreSQL) : "
                                         "ce processus attend et prendra le relais s'il s'arrête")
                            self.status = "standby"
                            self._wait_for(self.s.standby_retry)
                            continue
                        leader = True
                        log.info("évaluation périodique active : sources et alertes de chaque projet, toutes les heures (fenêtre de %d h)", self.s.hours)
                    self.tick(conn)
                    self.status, self.last_error, delay = "running", None, self.s.retry_min
                    self._wait_until(next_hour_due(self.clock(), self.s.margin))
                except Exception as exc:                  # jamais fatal : journalisé, nouvelle tentative
                    self.status, self.last_error = "error", _first_line(exc)
                    if isinstance(exc, psycopg.Error):
                        log.warning("évaluation périodique : %s (nouvelle tentative dans %d s)", _first_line(exc), delay)
                    else:
                        log.exception("évaluation périodique : erreur inattendue (nouvelle tentative dans %d s)", delay)
                    _close(conn)
                    conn, leader = None, False
                    self._wait_for(delay)
                    delay = min(delay * 2, self.s.retry_max)
        finally:
            _close(conn)                                  # libère aussi le verrou du meneur
            self.status = "stopped"
            log.info("évaluation périodique arrêtée")

    def start_background(self) -> None:
        """Lance `run()` dans un fil démon (application FastAPI) : ne retient jamais l'arrêt du serveur."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self.run, name="flowmon-scheduler", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Demande l'arrêt et attend la fin du fil (au plus `timeout` s ; une passe en cours se termine d'abord)."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)
