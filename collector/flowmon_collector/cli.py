"""Ligne de commande : `python -m flowmon_collector --config FICHIER {run|once|check}`.

* run   : boucle ; un passage tout de suite puis toutes les `interval_minutes` minutes. Une erreur n'arrête pas la boucle.
* once  : un seul passage ; code de sortie 0 si tout a été envoyé, 1 sinon.
* check : vérifie l'accès à HA et à flowmon et décrit chaque correspondance (état, unité, state_class, derniers rapports, capteur flowmon) ;
          n'envoie AUCUNE lecture. Code de sortie 0 si tout est prêt, 1 sinon.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time

from . import __version__, logs
from .collector import State, numeric, parse_ts, run_pass
from .homeassistant import HAError, HomeAssistant
from .sender import PROBE_SENSOR_REASONS, Flowmon, SendError
from .settings import ConfigError, Settings, load

UTC = dt.timezone.utc


def _clients(cfg: Settings, sleep=time.sleep):
    return HomeAssistant(cfg.ha_api, cfg.ha_ws, cfg.ha_token), Flowmon(cfg.flowmon_url, cfg.flowmon_token, sleep=sleep)


def _ago(ts, now) -> str:
    if ts is None:
        return "?"
    minutes = int((now - ts).total_seconds() // 60)
    return f"{ts.isoformat()} (il y a {minutes} min)" if minutes < 120 else f"{ts.isoformat()} (il y a {minutes // 60} h)"


def check(cfg: Settings, ha: HomeAssistant, flowmon: Flowmon, out=sys.stdout, now: dt.datetime | None = None) -> int:
    now = now or dt.datetime.now(UTC)
    problems = 0

    def say(text=""):
        print(text, file=out)

    say(f"flowmon collector {__version__}")
    say(f"Home Assistant : {ha.api} ({'proxy du Supervisor' if cfg.ha_mode == 'supervisor' else 'accès direct avec jeton'})")
    try:
        version = ha.config().get("version")
        say(f"  API REST : OK (Home Assistant {version})")
    except HAError as exc:
        say(f"  API REST : ÉCHEC ({exc})")
        problems += 1
    try:
        live = ha.live_states([m.entity_id for m in cfg.sensors])
        say("  websocket (état courant, last_reported) : OK")
    except HAError as exc:
        live = None
        say(f"  websocket : ÉCHEC ({exc}) : seuls les changements de valeur de l'historique seront envoyés")
        problems += 1

    say("")
    say("Correspondances (entité HA -> capteur flowmon) :")
    state = State(cfg.state_file)
    for m in cfg.sensors:
        say(f"- {m.entity_id} -> {m.sensor}")
        info = None if live is None else live.get(m.entity_id)
        if live is not None and info is None:
            say("    entité INCONNUE de Home Assistant")
            problems += 1
        elif info is not None:
            value = numeric(info.get("state"))
            say(f"    état : {info.get('state')!r} ({'numérique' if value is not None else 'NON numérique : rien ne serait envoyé'})")
            say(f"    unité : {info.get('unit')!r} ; state_class : {info.get('state_class')!r} ; device_class : {info.get('device_class')!r}")
            if m.unit is not None and info.get("unit") != m.unit:
                say(f"    UNITÉ INATTENDUE : {m.unit!r} attendue ; rien ne sera envoyé")
                problems += 1
            if info.get("state_class") is None:
                say("    pas de state_class : HA ne garde pas de statistiques long terme (le collecteur fonctionne quand même)")
            changed, reported = parse_ts(info.get("last_changed")), parse_ts(info.get("last_reported"))
            say(f"    dernier changement : {_ago(changed, now)}")
            say(f"    dernier rapport    : {_ago(reported, now)}")
            if reported is not None and now - reported > dt.timedelta(minutes=15):
                say("    ATTENTION : aucun rapport depuis plus de 15 min ; un capteur qui ne rapporte qu'au changement laisse des heures")
                say("    sans niveau dans flowmon (voir README, « Capteur qui ne rapporte qu'au changement »)")
        try:
            rows = ha.history(m.entity_id, now - dt.timedelta(hours=24), now)
            numeric_rows = sum(1 for r in rows if numeric(r.get("state")) is not None)
            say(f"    historique 24 h : {len(rows)} ligne(s), dont {numeric_rows} numérique(s)")
        except HAError as exc:
            say(f"    historique : ÉCHEC ({exc})")
            problems += 1
        cursor = state.cursors.get(m.key)
        say(f"    dernière lecture envoyée : {cursor.isoformat() if cursor else 'aucune (premier passage : rattrapage de ' + str(cfg.catchup_days) + ' j)'}")

    say("")
    say(f"flowmon : {cfg.flowmon_url}")
    try:
        reasons = flowmon.probe([m.sensor for m in cfg.sensors])
        say("  jeton d'envoi : accepté (sondage sans lecture valide : rien n'est écrit)")
        for code, reason in reasons.items():
            text = PROBE_SENSOR_REASONS.get(reason, f"réponse inattendue ({reason})")
            say(f"  capteur {code} : {text}")
            if reason != "bad_ts":
                problems += 1
    except SendError as exc:
        say(f"  ÉCHEC : {exc}")
        problems += 1
    say("  (unité, facteur et état d'un capteur se lisent dans flowmon sur /api/v1/sensors, avec un compte connecté :")
    say("   le jeton d'envoi ne donne accès qu'à l'envoi de lectures)")
    say("")
    say("Tout est prêt." if not problems else f"{problems} point(s) à corriger.")
    return 0 if not problems else 1


def run(cfg: Settings, ha, flowmon, once: bool, sleep=time.sleep) -> int:
    state = State(cfg.state_file)
    log = logs.log
    log.info("collecteur %s : %d correspondance(s), passage toutes les %d min, rattrapage %d j, HA %s, flowmon %s",
             __version__, len(cfg.sensors), cfg.interval_minutes, cfg.catchup_days, cfg.ha_api, cfg.flowmon_url)
    while True:
        started = time.monotonic()
        try:
            report = run_pass(cfg, ha, flowmon, state)
            ok = report.ok
        except Exception:                                   # une erreur imprévue n'arrête pas la boucle (journalisée, secrets masqués)
            log.exception("passage en erreur")
            ok = False
        if once:
            return 0 if ok else 1
        sleep(max(1.0, cfg.interval_minutes * 60 - (time.monotonic() - started)))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m flowmon_collector", description="Collecteur Home Assistant -> flowmon")
    parser.add_argument("--config", required=True, help="fichier de réglages JSON (module complémentaire : /data/options.json)")
    parser.add_argument("command", choices=("run", "once", "check"), help="run : boucle ; once : un passage ; check : vérification")
    args = parser.parse_args(argv)
    logs.setup("info")
    try:
        cfg = load(args.config)
    except ConfigError as exc:
        logs.log.error("réglages : %s", exc)
        return 2
    logs.setup(cfg.log_level, secrets=cfg.secrets)
    if cfg.flowmon_url.startswith("http://") and not any(h in cfg.flowmon_url for h in ("://localhost", "://127.0.0.1")):
        logs.log.warning("flowmon_url en http:// : le jeton circule en clair ; utiliser https://")
    ha, flowmon = _clients(cfg)
    if args.command == "check":
        return check(cfg, ha, flowmon)
    return run(cfg, ha, flowmon, once=args.command == "once")
