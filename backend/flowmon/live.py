"""Simulation EN CONTINU : écrit chaque nouvelle heure dès qu'elle est terminée.

Une mesure d'heure `ts` est la quantité écoulée pendant [ts, ts + 1 h) : elle n'existe qu'une fois
ts + 1 h + marge <= maintenant (marge de 5 s par défaut, pour que l'horloge d'une autre machine ou d'un
capteur ne livre jamais une heure « en avance »). Le module a deux parties :

* une logique PURE, sans base ni horloge réelle (testable avec un `now` injecté) : quelle est la dernière
  heure terminée, quelles heures manquent, quand la prochaine sera prête, état exposé par l'API ;
* `LiveSimulator` : la boucle (connexion propre, verrou consultatif PostgreSQL, rattrapage par lots,
  attente de la prochaine heure pleine, nouvelle tentative après une erreur).

Déterminisme : le simulateur (simulator.py) tire chaque heure d'une graine (graine, horodatage) et calcule le
plan de production d'un jour local COMPLET à partir de la seule date (`_day_plan`). Générer une heure seule,
un jour entier ou trois mois d'un coup donne donc exactement les mêmes valeurs, y compris pour le niveau du
silo (le prémousseur verse chaque jour ce que les formeuses prélèvent ce jour-là). Rien n'est écrit pour une
heure qui n'est pas terminée. Voir tests/test_live.py.

Plusieurs processus (workers uvicorn, `flowmon simulate --live` lancé en plus du serveur...) ne doivent pas
écrire en double : un verrou consultatif PostgreSQL (`pg_try_advisory_lock`, lié à la connexion, libéré tout seul
si le processus meurt) désigne UN seul écrivain ; les autres attendent et prennent le relais. L'écriture est de
toute façon idempotente (`ON CONFLICT DO NOTHING`) : une heure déjà présente n'est jamais écrasée.

Sources de valeur (NOTES_H.md, NOTES_L.md §A) : pour un flux `measured` (dans la démo, tous ont des `sources:`), le simulateur écrit la série de chaque capteur simulé dans
`flow_source_value` (pas la vérité dans `measurement`), puis appelle `sources.refresh_all` dans la MÊME transaction, avec l'heure
courante comme `now` : le résolveur respecte ainsi le délai de grâce (un capteur muet reste « en attente » `stale_after_hours`, puis la
source suivante prend le relais et un événement s'ouvre). Chaque passe reprend aussi les dernières heures encore en attente.
Seuls les flux `computed` (pertes, livraisons) sont écrits directement dans `measurement` ; un flux `measured` sans source n'a aucune valeur.

Parties facultatives (NOTES_O.md §11.1) : `values` (les capteurs simulés, leurs relevés manuels, scénarios, incidents, trous de données) est la simulation
elle-même ; `computed` (flux de mode `computed` : pertes, rendement), `stocks` (niveaux, pleins, livraisons et jauges simulés, opérateur) et `prices`
(série de prix du marché) se désactivent par `FLOWMON_SIMULATION_PARTS` / `--simulate-parts` (voir `parse_simulation_parts`). Une partie désactivée
n'écrit AUCUNE ligne : ce qui n'a plus de valeur reste absent (jamais 0). Toute ligne écrite porte `origin = 'simulated'` (8 tables, dont les relevés d'index).

Plus tard, avec de vrais capteurs : les mesures porteront `origin = 'sensor'` à côté des `'simulated'` ; ce
module ne regarde et n'écrit que `origin = 'simulated'` et s'arrête avec le simulateur (qui est ÉTEINT PAR DÉFAUT : voir
`simulation_requested`, NOTES_O.md §9.2).
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import threading
import time
import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import psycopg
import yaml

from . import alerts
from .config import ConfigError, read_config
from .simulator import (HOUR, UTC, SimulationError, _floor_hour, _hours, apply_data_gaps, drift_checkpoints, generate, generate_prices, generate_sensor_values,
                        load_sim_config, refresh_daily_aggregate, split_series, validate_scenarios, write_manual_readings,
                        write_measurements, write_prices, write_source_values)
from .tank_sim import advance_tanks, tank_params

log = logging.getLogger("flowmon.live")

REPO_ROOT = Path(__file__).resolve().parents[2]          # backend/flowmon/live.py -> racine du dépôt
DEFAULT_CONFIG_NAME = Path("config") / "usine_demo.yaml"
DEFAULT_SIM_CONFIG_NAME = Path("config") / "usine_demo.simulation.yaml"

DEFAULT_MARGIN = dt.timedelta(seconds=5)
DEFAULT_DAYS = 60                                        # historique créé quand la base n'a aucune mesure
BATCH_HOURS = 168                                        # rattrapage : une transaction par semaine au plus
REFRESH_EVERY = dt.timedelta(hours=6)                    # agrégat journalier : au plus toutes les 6 h en régime normal
RETRY_MIN, RETRY_MAX = 30.0, 300.0                       # secondes entre deux tentatives après une erreur (x2 à chaque échec)
STANDBY_RETRY = 15.0                                     # secondes entre deux demandes de verrou quand un autre processus écrit
WAIT_SLICE = 1.0                                         # on attend par tranches d'1 s : Ctrl+C reste réactif sous Windows
LOCK_KEY = 0x666C6F776C697665                            # « flowlive » : verrou consultatif propre à la base (= à l'usine)
TRUE_WORDS = ("on", "1", "true", "yes", "oui")           # FLOWMON_SIMULATION : lancer la simulation
FALSE_WORDS = ("off", "0", "false", "no", "non")         # FLOWMON_SIMULATION : ne pas la lancer (valeur par défaut)
SIMULATION_VAR = "FLOWMON_SIMULATION"
REMOVED_LIVE_VAR = "FLOWMON_LIVE"                        # supprimée : sa seule présence est une erreur (jamais ignorée en silence)
SIMULATION_PARTS_VAR = "FLOWMON_SIMULATION_PARTS"
OPTIONAL_PARTS = ("computed", "stocks", "prices")         # parties facultatives de la simulation (`values` = la simulation elle-même, jamais facultative)
ALL_PARTS = frozenset(OPTIONAL_PARTS)
NO_PARTS_WORD = "none"
PARTS_IGNORED_MESSAGE = f" {SIMULATION_PARTS_VAR} est renseignée mais sans effet tant que la simulation est éteinte."
SIMULATION_OFF_MESSAGE = ("Simulation éteinte (par défaut) : l'API ne reçoit pas de données simulées. "
                          "Pour la lancer : --simulate ou FLOWMON_SIMULATION=on.")


class SimulationSettingError(ValueError):
    """Réglage de lancement de la simulation illisible ou supprimé (FLOWMON_SIMULATION inconnue, FLOWMON_LIVE, --no-live) : le démarrage échoue."""


class LiveUnavailable(Exception):
    """Le simulateur en continu ne peut pas démarrer (fichier introuvable, configuration incohérente...)."""


class LiveError(Exception):
    """Erreur d'exécution du simulateur en continu (base vide, autre usine...) : journalisée, nouvelle tentative plus tard."""


# ============================================================================ logique pure
def utc_now() -> dt.datetime:
    return dt.datetime.now(UTC)


def _check_aware(now: dt.datetime) -> None:
    if now.tzinfo is None:
        raise ValueError("`now` doit porter un fuseau horaire")


def last_complete_hour(now: dt.datetime, margin: dt.timedelta = DEFAULT_MARGIN) -> dt.datetime:
    """Début (UTC) de la dernière heure TERMINÉE : le plus grand `ts` (heure pleine) tel que ts + 1 h + marge <= now."""
    _check_aware(now)
    return _floor_hour(now - margin - HOUR)


def next_hour_due(now: dt.datetime, margin: dt.timedelta = DEFAULT_MARGIN) -> dt.datetime:
    """Prochaine échéance (UTC) à laquelle une nouvelle heure sera terminée : heure pleine suivante + marge. Toujours > now."""
    return last_complete_hour(now, margin) + 2 * HOUR + margin


def initial_start(now: dt.datetime, tz: ZoneInfo, days: int) -> dt.datetime:
    """Premier instant (UTC) d'une base sans mesure : minuit LOCAL, `days` jours avant la date locale de `now`.

    Minuit et pas « il y a N x 24 h » : le silo est équilibré par jour local, son niveau calculé (point de
    départ = `initial_level`) n'a de sens que si l'historique commence avec un jour complet.
    """
    _check_aware(now)
    first_day = now.astimezone(tz).date() - dt.timedelta(days=days)
    return dt.datetime.combine(first_day, dt.time(0), tzinfo=tz).astimezone(UTC)


def pending_hours(last_ts: dt.datetime | None, now: dt.datetime, tz: ZoneInfo, *,
                  margin: dt.timedelta = DEFAULT_MARGIN, days: int = DEFAULT_DAYS) -> list[dt.datetime]:
    """Heures (début, UTC) à générer : de la dernière mesure + 1 h à la dernière heure terminée, bornes incluses.

    `last_ts` = dernière heure simulée en base, ou None (base sans mesure : on repart de `days` jours en arrière).
    Liste vide si tout est à jour (ou si la base est en avance sur l'horloge).
    """
    latest = last_complete_hour(now, margin)
    start = initial_start(now, tz, days) if last_ts is None else _floor_hour(last_ts) + HOUR
    return _hours(start, latest + HOUR)


def split_batches(hours: list, size: int = BATCH_HOURS) -> list[list]:
    """Découpe en lots consécutifs d'au plus `size` heures (une transaction par lot)."""
    if size < 1:
        raise ValueError("la taille d'un lot doit être >= 1")
    return [hours[i:i + size] for i in range(0, len(hours), size)]


def should_refresh_aggregate(dirty: bool, last_refresh: dt.datetime | None, now: dt.datetime, written_hours: int,
                             every: dt.timedelta = REFRESH_EVERY) -> bool:
    """Faut-il rafraîchir l'agrégat journalier ? Oui s'il y a du nouveau ET (jamais fait, ou gros rattrapage, ou délai écoulé).

    L'agrégat est « temps réel » (`materialized_only = false`) : lire des heures non encore matérialisées reste exact,
    le rafraîchissement ne sert qu'à garder les lectures rapides. Inutile de le faire à chaque heure.
    """
    if not dirty:
        return False
    return last_refresh is None or written_hours >= 24 or now - last_refresh >= every


def live_status(last_ts: dt.datetime | None, now: dt.datetime, tz: ZoneInfo, *, enabled: bool,
                margin: dt.timedelta = DEFAULT_MARGIN) -> dict:
    """Bloc `live` de `GET /api/v1/site`.

    * enabled : le simulateur est actif sur ce serveur (lancé par --simulate / FLOWMON_SIMULATION=on ; éteint par défaut) ;
    * mode : « simulated » (plus tard « sensor » quand de vrais capteurs alimenteront la base) ;
    * last_generated_hour : début de la dernière heure simulée en base (ISO, heure locale de l'usine), ou null ;
    * next_hour_at : prochaine échéance à laquelle une nouvelle heure sera écrite (heure pleine + marge, ISO local),
      null si le simulateur est coupé ;
    * lag_hours : nombre d'heures terminées mais pas encore en base (0 = à jour ; rattrapage en cours ou simulateur
      coupé/en panne si > 0), null si la base n'a aucune mesure simulée.
    """
    latest = last_complete_hour(now, margin)
    lag = None if last_ts is None else max(0, int((latest - last_ts) / HOUR))
    return {
        "enabled": enabled,
        "mode": "simulated",
        "last_generated_hour": None if last_ts is None else last_ts.astimezone(tz).isoformat(),
        "next_hour_at": next_hour_due(now, margin).astimezone(tz).isoformat() if enabled else None,
        "lag_hours": lag,
    }


def format_hour(ts: dt.datetime, tz: ZoneInfo) -> str:
    """« 2026-11-02 14:00 » (heure locale). Le jour du retour à l'heure d'hiver, 02:00 existe deux fois : on précise le décalage."""
    local = ts.astimezone(tz)
    text = local.strftime("%Y-%m-%d %H:%M")
    if local.replace(fold=1 - local.fold).utcoffset() != local.utcoffset():
        offset = local.utcoffset()
        minutes = int(offset.total_seconds() // 60)
        text += f" (UTC{'+' if minutes >= 0 else '-'}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d})"
    return text


def simulation_requested(env=None, flag: bool = False) -> bool:
    """La simulation en continu est-elle demandée ? ÉTEINTE PAR DÉFAUT (NOTES_O.md §9.2).

    * `FLOWMON_SIMULATION` : absente ou vide = non ; `on`, `1`, `true`, `yes`, `oui` = oui ; `off`, `0`, `false`, `no`, `non` = non
      (casse et espaces ignorés) ; toute autre valeur lève `SimulationSettingError` (jamais d'interprétation silencieuse).
    * `flag` : l'option `--simulate` de `flowmon serve` ; elle l'emporte sur la variable (qui doit tout de même être lisible).
    * `FLOWMON_LIVE` (ancienne variable) : si elle est présente, quelle que soit sa valeur, `SimulationSettingError` : un ancien
      réglage ne doit pas être ignoré en silence.
    """
    env = os.environ if env is None else env
    if REMOVED_LIVE_VAR in env:
        raise SimulationSettingError(
            f"la variable {REMOVED_LIVE_VAR} n'existe plus : la simulation est éteinte par défaut. Pour la lancer, utiliser "
            f"{SIMULATION_VAR}=on (ou flowmon serve --simulate) ; retirer {REMOVED_LIVE_VAR} de l'environnement ou du fichier .env.")
    raw = str(env.get(SIMULATION_VAR, "")).strip().lower()
    if raw and raw not in TRUE_WORDS and raw not in FALSE_WORDS:
        raise SimulationSettingError(
            f"{SIMULATION_VAR}={env.get(SIMULATION_VAR)!r} n'est pas reconnue : valeurs acceptées {', '.join(TRUE_WORDS)} (lancer la simulation) "
            f"ou {', '.join(FALSE_WORDS)} (l'éteindre, valeur par défaut).")
    return bool(flag) or raw in TRUE_WORDS


def parse_simulation_parts(raw) -> frozenset[str]:
    """Parties FACULTATIVES de la simulation à écrire, d'après `FLOWMON_SIMULATION_PARTS` / `--simulate-parts` (NOTES_O.md §11.1).

    Liste séparée par des virgules, casse et espaces ignorés : `computed` (flux calculés), `stocks` (niveaux, pleins, livraisons, jauges),
    `prices` (prix du marché). Absent ou vide = toutes ; `none` (seul) = aucune. Tout autre nom, y compris `values` (la simulation elle-même,
    jamais facultative) ou `none` mêlé à d'autres noms, lève `SimulationSettingError` (jamais ignoré en silence).
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        return ALL_PARTS
    names = [name.strip().lower() for name in text.split(",")]
    names = [name for name in names if name]
    if names == [NO_PARTS_WORD]:
        return frozenset()
    bad = [name for name in names if name not in ALL_PARTS]
    if NO_PARTS_WORD in names and len(names) > 1:
        raise SimulationSettingError(f"{NO_PARTS_WORD!r} (aucune partie facultative) ne se combine pas avec d'autres noms : {text!r}.")
    if bad or not names:
        extra = " `values` est la simulation elle-même : elle n'est jamais facultative." if "values" in bad else ""
        raise SimulationSettingError(
            f"partie(s) de simulation inconnue(s) : {', '.join(repr(b) for b in bad) or repr(text)} ; parties facultatives acceptées : "
            f"{', '.join(OPTIONAL_PARTS)} (liste séparée par des virgules ; {NO_PARTS_WORD!r} = aucune ; vide = toutes).{extra}")
    return frozenset(names)


def simulation_parts(env=None, option=None) -> frozenset[str]:
    """Parties facultatives actives : l'option `--simulate-parts` (si donnée) l'emporte sur `FLOWMON_SIMULATION_PARTS`. Voir `parse_simulation_parts`."""
    env = os.environ if env is None else env
    return parse_simulation_parts(option if option is not None else env.get(SIMULATION_PARTS_VAR))


def parts_requested(env=None, option=None) -> bool:
    """Une liste de parties est-elle renseignée (option ou variable non vide) ? Sert à dire qu'elle est sans effet quand la simulation est éteinte."""
    env = os.environ if env is None else env
    return bool(str(option if option is not None else env.get(SIMULATION_PARTS_VAR, "")).strip())


def describe_parts(parts: frozenset[str]) -> str:
    """Texte du message de démarrage : « values + computed, stocks, prices » (les parties facultatives actives, dans l'ordre fixe)."""
    active = [name for name in OPTIONAL_PARTS if name in parts]
    return "values" + (" + " + ", ".join(active) if active else " seulement")


def default_config_paths() -> tuple[Path, Path]:
    """(configuration d'usine, paramètres du simulateur) par défaut : ceux du dépôt, quel que soit le dossier courant.

    On cherche d'abord depuis la racine du dépôt (là où se trouve ce paquet), puis depuis le dossier courant
    (paquet installé hors dépôt). Fonctionne de la même façon sous Windows et Linux (pathlib).
    """
    for base in (REPO_ROOT, Path.cwd()):
        config, sim = base / DEFAULT_CONFIG_NAME, base / DEFAULT_SIM_CONFIG_NAME
        if config.is_file() and sim.is_file():
            return config, sim
    return REPO_ROOT / DEFAULT_CONFIG_NAME, REPO_ROOT / DEFAULT_SIM_CONFIG_NAME


def configure_logging(level: int = logging.INFO) -> None:
    """Un affichage lisible pour les messages `flowmon.*` (console du serveur ou de `simulate --live`). Idempotent."""
    logger = logging.getLogger("flowmon")
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False


# ============================================================================ réglages
@dataclass
class LiveSettings:
    """Tout ce qu'il faut pour simuler : configuration d'usine et de simulation DÉJÀ lues, plus les réglages de la boucle.

    `clock` et `sleep` ne servent qu'aux tests (horloge simulée, attente instantanée).
    """
    cfg: dict
    sim: dict
    days: int = DEFAULT_DAYS
    margin: dt.timedelta = DEFAULT_MARGIN
    batch_hours: int = BATCH_HOURS
    refresh_every: dt.timedelta = REFRESH_EVERY
    retry_min: float = RETRY_MIN
    retry_max: float = RETRY_MAX
    standby_retry: float = STANDBY_RETRY
    clock: Callable[[], dt.datetime] = utc_now
    sleep: Callable[[float], bool] | None = field(default=None, repr=False)
    parts: frozenset = ALL_PARTS                      # parties facultatives écrites (`computed`, `stocks`, `prices`) ; défaut : toutes


def prepare_settings(config_path, sim_config_path, *, days: int = DEFAULT_DAYS,
                     margin: dt.timedelta = DEFAULT_MARGIN, **options) -> LiveSettings:
    """Lit et vérifie les deux fichiers. Lève LiveUnavailable (message clair) si la simulation ne peut pas démarrer."""
    if days < 0:
        raise LiveUnavailable("--days doit être >= 0")
    if margin < dt.timedelta(0):
        raise LiveUnavailable("la marge ne peut pas être négative")
    try:
        cfg = read_config(config_path)
        sim = load_sim_config(sim_config_path)
        # Essai à blanc : une heure suffit pour voir si le modèle correspond aux flux de la configuration.
        generate(cfg, sim, dt.datetime(2026, 1, 5, 10, tzinfo=UTC), dt.datetime(2026, 1, 5, 11, tzinfo=UTC))
        validate_scenarios(cfg, sim)             # incidents, météo, coupures, prix, capteurs simulés : une erreur de fichier se voit tout de suite
        for stock in sim.get("tanks") or {}:
            tank_params(sim, stock)              # retards de livraison, pleins partiels : idem
    except FileNotFoundError as exc:
        raise LiveUnavailable(f"fichier introuvable : {exc.filename}") from exc
    except (ConfigError, SimulationError, ValueError) as exc:
        raise LiveUnavailable(str(exc)) from exc
    except (yaml.YAMLError, OSError, KeyError, TypeError) as exc:
        raise LiveUnavailable(f"fichier illisible ({type(exc).__name__} : {exc})") from exc
    return LiveSettings(cfg=cfg, sim=sim, days=days, margin=margin, **options)


def settings_from_env(env=None) -> LiveSettings | None:
    """Réglages d'après les variables d'environnement, pour `app_factory` (uvicorn --workers N ...). None = pas de simulation.

    Éteinte par défaut : FLOWMON_SIMULATION=on pour la lancer (SimulationSettingError si la valeur est inconnue ou si l'ancienne
    FLOWMON_LIVE est présente). Puis FLOWMON_CONFIG, FLOWMON_SIM_CONFIG, FLOWMON_LIVE_DAYS, FLOWMON_LIVE_MARGIN (secondes).
    """
    env = os.environ if env is None else env
    configure_logging()
    requested = simulation_requested(env)
    parts = simulation_parts(env)                 # SimulationSettingError si un nom est inconnu, même simulation éteinte (jamais ignoré en silence)
    if not requested:
        log.info(SIMULATION_OFF_MESSAGE + (PARTS_IGNORED_MESSAGE if parts_requested(env) else ""))
        return None
    default_config, default_sim = default_config_paths()
    try:
        settings = prepare_settings(env.get("FLOWMON_CONFIG") or default_config, env.get("FLOWMON_SIM_CONFIG") or default_sim,
                                    days=int(env.get("FLOWMON_LIVE_DAYS") or DEFAULT_DAYS),
                                    margin=dt.timedelta(seconds=float(env.get("FLOWMON_LIVE_MARGIN") or DEFAULT_MARGIN.total_seconds())),
                                    parts=parts)
        log.info("Simulation en continu : parties simulées : %s.", describe_parts(parts))
        return settings
    except (LiveUnavailable, ValueError) as exc:
        log.warning("simulation en continu désactivée, l'API démarre sans elle : %s", exc)
        return None


# ============================================================================ base de données
def last_simulated_hour(conn) -> dt.datetime | None:
    """Début de la dernière heure simulée en base (les mesures de capteurs, plus tard, ne comptent pas).

    Accepte une connexion à lignes-tuples (simulateur) comme à lignes-dictionnaires (pool de l'API).
    """
    row = conn.execute("SELECT max(ts) AS ts FROM measurement WHERE origin = 'simulated'").fetchone()
    return row["ts"] if isinstance(row, dict) else row[0]


def drift_replay_steps(first: dt.datetime, end: dt.datetime, now: dt.datetime, checkpoints) -> list[tuple]:
    """Passes à rejouer après un rattrapage de [first, end[ : [(début, fin, `now` à utiliser, codes de flux)].

    Les événements de DÉRIVE sont un constat « maintenant » sur les dernières 24 h (sources._sync_drift) : seule la simulation en continu les voit
    s'ouvrir et se fermer. Un rattrapage fait d'un coup (60 jours de départ, `flowmon simulate`) laisse la même trace aux instants où l'état d'un capteur
    simulé change (recalibrage : `simulator.drift_checkpoints`, [(instant, flux)]) :
      * pour chaque point de contrôle de la plage, on rejoue ce seul flux sur les 3 jours qui précèdent, avec cet instant pour `now` (le constat de l'époque).
        Seul ce flux est rejoué : un constat fait dans le passé verrait des relevés d'index postérieurs, et les estimations calées sur un relevé manuel
        paraîtraient dériver ;
      * puis un dernier passage de ces flux avec l'heure réelle, pour que leur état d'aujourd'hui soit celui du calcul normal.
    À appeler APRÈS le calcul normal de toute la plage (les entrées des estimations sont alors en base). Sans point de contrôle dans la plage : rien.
    """
    replayed = sorted((c, f) for c, f in checkpoints if first < c <= end and c < now)
    steps = [(max(first, c - dt.timedelta(days=3)), c, c, [f]) for c, f in replayed]
    if replayed:
        steps.append((max(first, replayed[-1][0] - dt.timedelta(days=3)), end, now, sorted({f for _, f in replayed})))
    return steps


def replay_drift_history(conn, first: dt.datetime, end: dt.datetime, now: dt.datetime, checkpoints) -> int:
    """Exécute `drift_replay_steps` ; retourne le nombre de passes. À appeler dans une transaction, après `refresh_value_sources` de la même plage."""
    try:
        from . import sources
    except ImportError:
        return 0
    steps = drift_replay_steps(_floor_hour(first), end, now, checkpoints)
    if steps:             # rejouer ne doit rien dupliquer : les épisodes de dérive de ces flux, sur la plage rejouée, sont reconstruits (ils se déduisent des valeurs)
        replayed = sorted({code for *_, flows in steps for code in flows})
        conn.execute("""DELETE FROM flow_source_event WHERE kind = 'drift' AND started_at >= %s
                        AND flow_id IN (SELECT flow_id FROM flow WHERE code = ANY(%s))""", (min(step[0] for step in steps), replayed))
    for window_start, window_end, step_now, flows in steps:
        sources.refresh_all(conn, window_start, window_end, now=step_now, flow_codes=flows)
    return len(steps)


def refresh_value_sources(conn, start: dt.datetime, end: dt.datetime, now: dt.datetime, new_readings: dict | None = None) -> dict | None:
    """Estimations, relevés manuels et bascules : `sources.refresh_all` sur la plage [start, end[ écrite, avec `now` = l'heure simulée (délai de grâce).

    À appeler dans la transaction qui vient d'écrire les mesures et les valeurs des capteurs. La plage est élargie : en arrière de
    (délai de grâce le plus long + 2 h) pour reprendre les heures d'un capteur muet restées « en attente » (elles basculent dès que l'échéance est
    passée), et de 9 jours avant un nouveau relevé d'index (la consommation de l'intervalle précédent et le profil qui s'en déduit changent). Jamais
    avant la première mesure en base (sans mesure : jamais avant `start`). Sans aucune source en base : rien à faire (None).
    """
    try:
        from . import sources
    except ImportError:
        log.warning("flowmon.sources introuvable : les sources de valeur ne sont pas résolues")
        return None
    if not sources.source_flow_codes(conn):
        return None
    grace = conn.execute("SELECT coalesce(max(stale_after_hours), 3) FROM flow_source WHERE status <> 'retired'").fetchone()[0]
    first = start - dt.timedelta(hours=int(grace) + 2)
    if new_readings:
        first = min(first, min(min(times) for times in new_readings.values()) - dt.timedelta(days=9))
    oldest = conn.execute("SELECT min(ts) FROM measurement").fetchone()[0]
    # Base sans aucune mesure (première plage écrite, ou partie `computed` désactivée : aucune mesure directe n'a posé de plancher) : la plage commence à `start`,
    # sinon les estimations (profil horaire...) et la répartition d'un relevé d'index écriraient des valeurs AVANT le début de la simulation.
    first = max(first, start if oldest is None else oldest)
    return sources.refresh_all(conn, _floor_hour(first), end, now=now)


# ============================================================================ boucle
class LiveSimulator:
    """Écrit en base, heure après heure, les mesures simulées de l'usine (voir l'en-tête du module)."""

    def __init__(self, database_url: str, settings: LiveSettings):
        self.url = database_url
        self.s = settings
        self.tz = ZoneInfo(settings.cfg["site"]["timezone"])
        self.site_code = settings.cfg["site"]["code"]
        self.clock = settings.clock
        self._stop = threading.Event()
        self._sleep = settings.sleep or self._stop.wait
        self._thread: threading.Thread | None = None
        self._last_refresh: dt.datetime | None = None
        self._dirty = False
        self.status = "created"       # created | starting | standby | running | error | stopped
        self.last_error: str | None = None
        self.hours_written = 0        # compteur depuis le démarrage (tests, diagnostic)

    def reload_config(self, cfg: dict) -> None:
        """Nouvelle configuration d'usine (modifiée depuis l'interface), prise en compte au prochain lot.
        Un flux ajouté n'a pas de modèle (pas simulé) ; un flux retiré n'est plus écrit (il est désactivé en base)."""
        self.s = dataclasses.replace(self.s, cfg=cfg)

    # ------------------------------------------------------------------ une passe
    def tick(self, conn) -> int:
        """Écrit toutes les heures terminées qui manquent (rattrapage compris). Retourne leur nombre.

        Appelée par la boucle une fois par heure ; testable seule avec une connexion et une horloge injectée.
        """
        now = self.clock()
        last = last_simulated_hour(conn)
        hours = pending_hours(last, now, self.tz, margin=self.s.margin, days=self.s.days)
        if not hours:
            self._advance_tanks(conn)         # rattrape aussi le niveau d'une citerne ajoutée à une base déjà remplie
            return 0
        batches = split_batches(hours, self.s.batch_hours)
        if len(hours) > 1:
            origin = (f"base sans mesure simulée : départ {self.s.days} jours en arrière" if last is None
                      else f"dernière heure en base : {format_hour(last, self.tz)}")
            log.info("rattrapage de %d heures (du %s au %s, %s ; %s)", len(hours), format_hour(hours[0], self.tz),
                     format_hour(hours[-1], self.tz), self.site_tz_name, origin)
        started, done, rows_total, prices_total = time.monotonic(), 0, 0, 0
        for batch in batches:
            if self._stop.is_set():
                log.info("arrêt demandé : rattrapage interrompu après %d heures (le reste sera fait au prochain démarrage)", done)
                break
            rows, price_rows = self._write_batch(conn, batch)
            done += len(batch)
            rows_total += rows
            prices_total += price_rows
            self.hours_written += len(batch)
            self._dirty = True
            if len(hours) == 1:
                log.info("heure %s écrite (%d mesures%s)", format_hour(batch[0], self.tz), rows,
                         f", {price_rows} prix" if price_rows else "")
            elif len(batches) > 1 and done < len(hours):
                log.info("  ... %d / %d heures", done, len(hours))
        if len(hours) > 1 and done:
            log.info("rattrapage terminé : %d heures, %d mesures%s, en %.1f s", done, rows_total,
                     f" et {prices_total} prix" if prices_total else "", time.monotonic() - started)
        if done:
            self._replay_drifts(conn, hours[0], hours[done - 1] + HOUR)
        self._advance_tanks(conn)
        if done:
            self._evaluate_alerts(conn, hours[0], hours[done - 1] + HOUR)
        self._maybe_refresh_aggregate(conn, done)
        return done

    def _evaluate_alerts(self, conn, first: dt.datetime, end: dt.datetime) -> None:
        """Alertes pour les heures qui viennent d'être écrites (voir alerts.py) ; une erreur ici n'arrête jamais les mesures."""
        try:
            summary = alerts.evaluate(conn, as_of=end, since=first)
        except psycopg.Error as exc:      # y compris base sans la migration 017 : journalisé, les mesures continuent
            log.warning("alertes non évaluées : %s", _first_line(exc))
            return
        if summary.get("created") or summary.get("resolved"):
            log.info("alertes : %d créée(s), %d résolue(s)", summary["created"], summary["resolved"])

    def _replay_drifts(self, conn, first: dt.datetime, end: dt.datetime) -> None:
        """Historique des dérives d'un rattrapage (voir `drift_replay_steps`) ; une erreur ici n'arrête pas les mesures."""
        try:
            with conn.transaction():
                replay_drift_history(conn, first, end, self.clock(), drift_checkpoints(self.s.cfg, self.s.sim))
        except (psycopg.Error, SimulationError) as exc:
            log.warning("historique des dérives non rejoué : %s", _first_line(exc))

    def _advance_tanks(self, conn) -> None:
        """Niveau de la citerne et pleins détectés pour les heures écrites. Une erreur ici n'arrête pas les mesures : journalisée,
        et la passe suivante repart du dernier relevé en base. Partie `stocks` désactivée : rien n'est écrit (ni niveau, ni plein, ni livraison, ni jauge)."""
        if "stocks" not in self.s.parts:
            return
        try:
            with conn.transaction():
                report = advance_tanks(conn, self.s.cfg, self.s.sim)
        except (psycopg.Error, ValueError, SimulationError) as exc:
            log.warning("niveau de citerne non mis à jour : %s", _first_line(exc))
            return
        for code, info in report.items():
            if info["refills"]:
                log.info("citerne '%s' : %d plein(s) détecté(s)%s", code, len(info["refills"]),
                         f" ({info['auto_priced']} chiffré(s) en historique)" if info["auto_priced"] else " : prix à saisir")

    @property
    def site_tz_name(self) -> str:
        return self.tz.key

    def _write_batch(self, conn, batch: list[dt.datetime]) -> tuple[int, int]:
        start, end = batch[0], batch[-1] + HOUR
        # strict=False : un flux simulé retiré depuis l'interface est laissé de côté au lieu d'arrêter la simulation.
        timestamps, series = generate(self.s.cfg, self.s.sim, start, end, strict=False)
        prices = generate_prices(self.s.cfg, self.s.sim, start, end, with_gaps=True)[1] if "prices" in self.s.parts else {}      # partie `prices` désactivée : aucune ligne price_hourly
        if timestamps != batch:           # ne devrait jamais arriver : on ne l'écrit pas plutôt que d'écrire de travers
            raise LiveError("les heures générées ne correspondent pas aux heures demandées")
        direct, truth = split_series(self.s.cfg, series, computed="computed" in self.s.parts)       # flux calculés (pertes, livraisons) : directement dans `measurement` ; flux mesurés : la vérité reste ici (capteurs simulés)
        direct = apply_data_gaps(self.s.cfg, self.s.sim, timestamps, direct)      # coupures de communication : aucune ligne pour ces heures
        sensor_values = generate_sensor_values(self.s.cfg, self.s.sim, timestamps, truth)
        with conn.transaction():          # un lot est écrit en entier (mesures + prix + sources) ou pas du tout
            rows = write_measurements(conn, timestamps, direct, overwrite=False)
            price_rows = write_prices(conn, timestamps, prices, overwrite=False) if prices else 0
            rows += write_source_values(conn, timestamps, sensor_values, overwrite=False)
            new_readings = write_manual_readings(conn, self.s.cfg, self.s.sim, start, end)
            self._refresh_sources(conn, start, end, new_readings)
        return rows, price_rows

    def _refresh_sources(self, conn, start: dt.datetime, end: dt.datetime, new_readings: dict) -> None:
        refresh_value_sources(conn, start, end, self.clock(), new_readings)

    def _maybe_refresh_aggregate(self, conn, written_hours: int) -> None:
        now = self.clock()
        if not should_refresh_aggregate(self._dirty, self._last_refresh, now, written_hours, self.s.refresh_every):
            return
        try:
            message = refresh_daily_aggregate(conn)
        except psycopg.Error as exc:      # sans gravité : on réessaiera à la prochaine heure
            log.warning("rafraîchissement de l'agrégat journalier impossible : %s", _first_line(exc))
            return
        self._dirty, self._last_refresh = False, now
        log.info("%s", message)

    # ------------------------------------------------------------------ vérifications
    def _check_site(self, conn) -> None:
        row = conn.execute("SELECT code FROM site").fetchone()
        if row is None:
            raise LiveError("la base ne contient pas encore d'usine : charger d'abord la configuration "
                            "(flowmon load-config <fichier>)")
        if row[0] != self.site_code:
            raise LiveError(f"la base contient l'usine '{row[0]}' mais la configuration de simulation décrit "
                            f"'{self.site_code}' : simulation refusée")

    @staticmethod
    def _try_lock(conn) -> bool:
        return bool(conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0])

    # ------------------------------------------------------------------ attente
    def _wait_until(self, target: dt.datetime) -> None:
        """Attend l'instant `target` (horloge de la simulation) par tranches courtes ; rendu dès qu'un arrêt est demandé."""
        while not self._stop.is_set():
            remaining = (target - self.clock()).total_seconds()
            if remaining <= 0:
                return
            self._sleep(min(remaining, WAIT_SLICE))

    def _wait_for(self, seconds: float) -> None:
        self._wait_until(self.clock() + dt.timedelta(seconds=seconds))

    # ------------------------------------------------------------------ boucle
    def run(self) -> None:
        """Boucle complète : verrou, rattrapage, attente de l'heure pleine suivante, et ainsi de suite jusqu'à `stop()`.

        Ne lève jamais d'exception ordinaire (journalisée, nouvelle tentative avec attente croissante) ;
        KeyboardInterrupt (Ctrl+C au premier plan) traverse et la connexion est fermée proprement.
        """
        self.status = "starting"
        conn, leader, delay = None, False, self.s.retry_min
        try:
            while not self._stop.is_set():
                try:
                    if conn is None or conn.closed:
                        conn, leader = psycopg.connect(self.url, autocommit=True, application_name="flowmon-live"), False
                    if not leader:
                        if not self._try_lock(conn):
                            if self.status != "standby":
                                log.info("un autre processus génère déjà les heures (verrou consultatif PostgreSQL) : "
                                         "ce processus attend et prendra le relais s'il s'arrête")
                            self.status = "standby"
                            self._wait_for(self.s.standby_retry)
                            continue
                        leader = True
                        log.info("simulation en continu active (usine '%s', marge %g s)", self.site_code,
                                 self.s.margin.total_seconds())
                    self._check_site(conn)
                    self.tick(conn)
                    self.status, self.last_error, delay = "running", None, self.s.retry_min
                    self._wait_until(next_hour_due(self.clock(), self.s.margin))
                except Exception as exc:                       # jamais fatal : on journalise et on réessaie
                    self.status, self.last_error = "error", _first_line(exc)
                    if isinstance(exc, (psycopg.Error, SimulationError, LiveError)):
                        log.warning("simulation en continu : %s (nouvelle tentative dans %d s)", _first_line(exc), delay)
                    else:
                        log.exception("simulation en continu : erreur inattendue (nouvelle tentative dans %d s)", delay)
                    _close(conn)
                    conn, leader = None, False
                    self._wait_for(delay)
                    delay = min(delay * 2, self.s.retry_max)
        finally:
            _close(conn)                                        # libère aussi le verrou consultatif
            self.status = "stopped"
            log.info("simulation en continu arrêtée")

    # ------------------------------------------------------------------ fil d'arrière-plan (serveur)
    def start_background(self) -> None:
        """Lance `run()` dans un fil daemon (démarré par l'application FastAPI) : ne retient jamais l'arrêt du serveur."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self.run, name="flowmon-live", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Demande l'arrêt et attend la fin du fil (au plus `timeout` s ; une tranche d'attente dure 1 s au plus)."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()
    return text[0] if text else type(exc).__name__


def _close(conn) -> None:
    if conn is not None:
        try:
            conn.close()
        except Exception:                                       # connexion déjà cassée : rien à faire
            pass
