"""Ligne de commande : flowmon check-config | load-config | load-project | simulate [--live] | purge-simulated | evaluate | alerts evaluate|list | ingest-token create|list|revoke | status | serve | create-user | reset-password | list-users | load-docs | deepl-check."""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import getpass
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from . import audit
from .auth import store as accounts
from .auth.passwords import WeakPassword
from .auth.permissions import DEFAULT_ROLE, ROLES
from .auth.settings import AuthSettings, SettingsError
from .config import ConfigError, read_config, site_name
from .live import (DEFAULT_DAYS, DEFAULT_MARGIN, LiveSimulator, LiveUnavailable, configure_logging, default_config_paths,
                   PARTS_IGNORED_MESSAGE, SIMULATION_OFF_MESSAGE, SimulationSettingError, describe_parts, parts_requested, prepare_settings,
                   refresh_value_sources, replay_drift_history, simulation_parts, simulation_requested)
from . import alerts, projects
from . import scheduler as periodic
from .loader import LoaderError, apply_config, apply_migrations
from .simulator import (SimulationError, apply_data_gaps, drift_checkpoints, generate, generate_prices, generate_sensor_values, load_sim_config, purge_direct_measurements,
                        refresh_daily_aggregate, split_series, unsourced_measured_flows, write_manual_readings, write_measurements, write_prices,
                        write_source_values)
from .tank_sim import advance_tanks

DEFAULT_URL = "postgresql://flowmon:flowmon@127.0.0.1:5432/flowmon"


def _connect(url):
    # autocommit : les transactions sont ouvertes explicitement (et le rafraîchissement
    # de l'agrégat TimescaleDB doit se faire hors transaction).
    return psycopg.connect(url, autocommit=True)


def _print_warnings(warnings):
    for w in warnings:
        print(f"Avertissement : {w}")


# ----------------------------------------------------------------------------- check-config
def cmd_check_config(args):
    cfg = read_config(args.config)
    _print_warnings(cfg["_warnings"])
    print(f"Configuration valide : usine '{cfg['site']['code']}', {len(cfg['resources'])} ressources, "
          f"{len(cfg['entities'])} entités, {len(cfg['flows'])} flux, {len(cfg['tariffs'])} tarifs, "
          f"{len(cfg['price_series'])} série(s) de prix.")


# ----------------------------------------------------------------------------- load-config
def _site_name(cfg) -> str:
    """Nom du site en texte, comme le loader l'enregistre dans `site.name`."""
    return site_name(cfg["site"].get("name")) or cfg["site"]["code"]


def cmd_load_config(args):
    cfg = read_config(args.config)
    _print_warnings(cfg["_warnings"])
    with _connect(args.database_url) as conn:
        with conn.transaction(force_rollback=args.dry_run):
            apply_migrations(conn)
            summary = apply_config(conn, cfg, allow_site_change=args.allow_site_change)
            projects.register_default(conn, cfg["site"]["code"], _site_name(cfg), Path(args.config).name)   # projet par défaut = ce fichier
            project_results = projects.sync_project_files(conn, projects.projects_dir(args.config))

    print(("[SIMULATION, rien n'est enregistré] " if args.dry_run else "")
          + f"Configuration '{cfg['site']['code']}' chargée.")
    labels = {"resources": "ressources", "zones": "zones", "entities": "entités", "flows": "flux",
              "sensors": "capteurs", "conversions": "rendements", "tariffs": "tarifs",
              "price_series": "séries prix"}
    for key, label in labels.items():
        s = summary[key]
        print(f"  {label:<11} {s['created']} créé(s), {s['existing']} déjà présent(s)")
    for key, label in (("entities", "entités"), ("flows", "flux")):
        if summary[key]["deactivated"]:
            print(f"  {label} désactivé(s) (retiré(s) du fichier, historique conservé) : "
                  f"{', '.join(summary[key]['deactivated'])}")
        if summary[key]["reactivated"]:
            print(f"  {label} réactivé(s) : {', '.join(summary[key]['reactivated'])}")
    if summary["conversions"]["removed"]:
        print(f"  rendements supprimés : {summary['conversions']['removed']}")
    _print_warnings(summary["warnings"])
    if not summary["config_changed"]:
        print("  (fichier identique au dernier chargement)")
    for code, message in project_results:
        print(f"  projet '{code}' : {message}")


# ----------------------------------------------------------------------------- load-project
def cmd_load_project(args):
    """`flowmon load-project FICHIER` : installe (ou recharge) une usine supplémentaire depuis son fichier YAML, comme la création d'un projet dans l'interface
    mais à partir d'un fichier existant. Le fichier est copié dans le dossier des projets (FLOWMON_PROJECTS_DIR, ou --projects-dir) s'il n'y est pas déjà."""
    import shutil
    from psycopg.rows import tuple_row
    cfg = read_config(args.config)
    _print_warnings(cfg["_warnings"])
    code = cfg["site"]["code"]
    folder = projects.projects_dir(None, explicit=args.projects_dir)
    if folder is None:
        raise CliError("dossier des projets inconnu : définir FLOWMON_PROJECTS_DIR ou passer --projects-dir")
    with _connect(args.database_url) as conn:
        apply_migrations(conn)
        projects.ensure_default_project(conn)
        existing = projects.get_project(conn, code)
        if existing is not None and existing["is_default"]:
            raise CliError(f"'{code}' est le projet par défaut : le recharger avec `flowmon load-config`")
        source = Path(args.config).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{code}.yaml"
        if source != target.resolve():
            shutil.copyfile(source, target)
        if existing is not None:
            conn.row_factory = tuple_row
            with conn.transaction():
                with projects.use_schema(conn, existing["schema_name"]):
                    summary = apply_config(conn, cfg)
            print(f"Projet '{code}' rechargé" + ("" if summary["config_changed"] else " (fichier identique)") + ".")
            _print_warnings(summary["warnings"])
            return
        name = _site_name(cfg)
        if projects.name_taken(conn, name):
            raise CliError(f"une usine s'appelle déjà '{name}' (les noms sont uniques)")
        schema = projects.create_schema(conn, code, cfg["site"]["timezone"])
        conn.row_factory = tuple_row
        try:
            with conn.transaction():
                with projects.use_schema(conn, schema):
                    summary = apply_config(conn, cfg)
                conn.execute("INSERT INTO public.project (code, name, schema_name, config_file) VALUES (%s, %s, %s, %s)",
                             (code, name, schema, target.name))
        except BaseException:
            projects.drop_schema(conn, schema)
            raise
    print(f"Projet '{code}' créé ({len(cfg['flows'])} flux, {len(cfg['entities'])} entités).")
    _print_warnings(summary["warnings"])


# ----------------------------------------------------------------------------- simulate
def _local_midnight_utc(text, tz):
    d = dt.date.fromisoformat(text)
    return dt.datetime.combine(d, dt.time(0), tzinfo=tz).astimezone(dt.timezone.utc)


def _local_instant_utc(text, tz):
    """`AAAA-MM-JJ` (minuit local) ou `AAAA-MM-JJ HH:MM` / `AAAA-MM-JJTHH:MM` (heure locale, ramenée à l'heure pleine) -> instant UTC."""
    text = text.strip()
    if len(text) <= 10:
        return _local_midnight_utc(text, tz)
    try:
        local = dt.datetime.fromisoformat(text.replace("T", " "))
    except ValueError:
        raise SimulationError(f"date ou heure invalide : {text!r} (attendu AAAA-MM-JJ ou AAAA-MM-JJ HH:MM)") from None
    local = local.replace(minute=0, second=0, microsecond=0, tzinfo=tz)
    return local.astimezone(dt.timezone.utc)


def _config_paths(args):
    """(configuration d'usine, paramètres du simulateur) : option, sinon variable d'environnement, sinon fichiers du dépôt."""
    default_config, default_sim = default_config_paths()
    return (args.config or os.environ.get("FLOWMON_CONFIG") or default_config,
            args.sim_config or os.environ.get("FLOWMON_SIM_CONFIG") or default_sim)


def _live_settings(args):
    """Lit les fichiers de la simulation en continu ; LiveUnavailable si impossible."""
    config, sim_config = _config_paths(args)
    return prepare_settings(config, sim_config,
                            days=DEFAULT_DAYS if args.days is None else args.days,
                            margin=dt.timedelta(seconds=args.margin),
                            parts=simulation_parts(option=args.simulate_parts))


def cmd_simulate_live(args):
    """`flowmon simulate --live` : au premier plan, rattrape le retard puis écrit chaque nouvelle heure terminée (Ctrl+C pour arrêter)."""
    if args.start or args.end:
        raise SimulationError("--live ne se combine pas avec --start / --end (la simulation suit l'horloge)")
    try:
        settings = _live_settings(args)
    except LiveUnavailable as exc:
        raise SimulationError(f"simulation en continu impossible : {exc}") from exc
    with _connect(args.database_url):       # échoue tout de suite, avec un message clair, si la base est injoignable
        pass
    configure_logging()
    simulator = LiveSimulator(args.database_url, settings)
    print(f"Simulation en continu de l'usine '{settings.cfg['site']['code']}' (Ctrl+C pour arrêter).")
    try:
        simulator.run()
    except KeyboardInterrupt:
        simulator.stop()
        print("\nArrêt demandé : simulation en continu arrêtée.")
    return 0


def cmd_simulate(args):
    if args.live:
        return cmd_simulate_live(args)
    config, sim_config = _config_paths(args)
    parts = simulation_parts(option=args.simulate_parts)          # parties facultatives (computed, stocks, prices) ; SimulationSettingError si un nom est inconnu
    cfg = read_config(config)
    sim = load_sim_config(sim_config)
    tz = ZoneInfo(cfg["site"]["timezone"])
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    end = _local_instant_utc(args.end, tz) if args.end else now
    start = _local_midnight_utc(args.start, tz) if args.start else end - dt.timedelta(days=30 if args.days is None else args.days)
    if start >= end:
        raise SimulationError("la période est vide : `start` doit précéder `end`")

    timestamps, series = generate(cfg, sim, start, end)
    prices = generate_prices(cfg, sim, start, end, with_gaps=True)[1] if "prices" in parts else {}      # partie `prices` désactivée : aucune ligne price_hourly
    direct, truth = split_series(cfg, series, computed="computed" in parts)             # flux calculés (pertes, livraisons) : directement en base ; flux mesurés : la vérité sert aux capteurs simulés
    direct = apply_data_gaps(cfg, sim, timestamps, direct)      # coupures de communication : aucune ligne pour ces heures
    sensor_values = generate_sensor_values(cfg, sim, timestamps, truth)
    with _connect(args.database_url) as conn:
        with conn.transaction():          # mesures, valeurs des capteurs, relevés, estimations et bascules ensemble
            purge_direct_measurements(conn, cfg, timestamps[0], end)        # anciennes mesures directes d'un flux qui a maintenant des sources
            rows = write_measurements(conn, timestamps, direct)
            price_rows = write_prices(conn, timestamps, prices) if prices else 0
            source_rows = write_source_values(conn, timestamps, sensor_values)
            readings = write_manual_readings(conn, cfg, sim, timestamps[0], end)
            now_utc = min(dt.datetime.now(dt.timezone.utc), end)      # « maintenant » = la fin du rejeu quand on s'arrête dans le passé (démo à date fixe)
            resolved = refresh_value_sources(conn, timestamps[0], end, now_utc, readings)
            if resolved is not None:          # historique des dérives (capteur encrassé puis recalibré) : voir live.drift_replay_steps
                replay_drift_history(conn, timestamps[0], end, now_utc, drift_checkpoints(cfg, sim))
        with conn.transaction():          # citerne : niveaux relevés, pleins détectés (rejoués depuis le début de la période)
            tanks = advance_tanks(conn, cfg, sim, reset_from=timestamps[0]) if "stocks" in parts else {}      # partie `stocks` désactivée : aucune ligne de stock
        message = refresh_daily_aggregate(conn)
        alert_summary = _backfill_alerts(conn, timestamps[0], end)
    local = lambda t: t.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    print(f"Parties simulées : {describe_parts(parts)}.")
    print(f"{rows} mesures écrites ({len(direct)} flux calculés x {len(timestamps)} heures), "
          f"du {local(timestamps[0])} au {local(timestamps[-1])} ({cfg['site']['timezone']}).")
    if truth:
        print(f"Flux à sources ({len(truth)}) : {source_rows} valeurs de capteurs simulés, "
              f"{sum(len(v) for v in readings.values())} relevé(s) d'index écrits ; valeur de référence : "
              + (", ".join(f"{k} = {v}" for k, v in resolved.items()) if resolved else "non résolue (voir flowmon.sources)") + ".")
    if prices:
        print(f"{price_rows} prix horaires écrits ({', '.join(sorted(prices))}).")
    for code, info in tanks.items():
        what = (f"{len(info['refills'])} livraison(s) saisie(s) par l'opérateur simulé et {info['gauges']} relevé(s) de jauge" if info.get("operator")
                else f"{info['readings']} relevés de niveau, {len(info['refills'])} plein(s) détecté(s)")
        print(f"Stock '{code}' : {what} "
              f"({info['auto_priced']} chiffré(s) avec un prix fictif d'historique, "
              f"{len(info['refills']) - info['auto_priced']} à chiffrer dans l'application).")
    stocks = set(tanks) | (set() if "stocks" in parts else set(sim.get("tanks") or {}))      # partie `stocks` désactivée : leurs flux d'entrée ne sont pas « sans modèle », ils sont laissés de côté
    unsimulated = [f["code"] for f in cfg["flows"] if f["code"] not in series and f["to"] not in stocks]
    if unsimulated:
        print(f"Flux sans modèle de simulation (pas de mesures fictives) : {', '.join(unsimulated)}")
    unsourced = unsourced_measured_flows(cfg, series)
    if unsourced:        # règle de la démo : pas de source, pas de valeur
        print(f"Flux mesurés SANS source (aucune valeur écrite : déclarez-leur un capteur simulé dans `sources:`) : {', '.join(unsourced)}")
    for item in cfg["price_series"]:
        if "prices" not in parts:
            print(f"Série de prix '{item['code']}' non simulée (partie `prices` désactivée) : aucun prix écrit.")
        elif item["code"] not in prices:
            print(f"Série de prix '{item['code']}' non simulée (pas de modèle dans le fichier de "
                  "simulation) : aucun prix écrit (les prix se saisissent sur l'écran Prix).")
    print(message)
    if alert_summary is not None:
        print(f"Alertes : {alert_summary['created']} créée(s), {alert_summary['resolved']} résolue(s) sur la période (historique rejoué, aucune notification).")


def _backfill_alerts(conn, start, end):
    """Historique d'alertes d'un rejeu (sans e-mail). None si la base n'a pas les tables d'alertes (migration 017 non appliquée)."""
    try:
        return alerts.backfill(conn, start, end)
    except psycopg.errors.UndefinedTable:
        print("Alertes non évaluées : tables absentes (lancer d'abord `flowmon load-config`).", file=sys.stderr)
        return None


# ----------------------------------------------------------------------------- alertes
def _alert_time(text, tz, name):
    try:
        return _local_instant_utc(text, tz)
    except (SimulationError, ValueError):
        raise CliError(f"{name} invalide : {text!r} (attendu AAAA-MM-JJ ou AAAA-MM-JJ HH:MM, heure locale de l'usine)") from None


def _site_tz(conn):
    try:
        row = conn.execute("SELECT timezone FROM site").fetchone()
    except psycopg.errors.UndefinedTable:
        raise CliError("la base n'est pas initialisée (db/schema.sql, puis flowmon load-config <fichier>)") from None
    if row is None:
        raise CliError("la base ne contient pas encore d'usine : charger d'abord la configuration (flowmon load-config <fichier>)")
    return ZoneInfo(row[0])


def _use_project(conn, code):
    """Règle `search_path` sur le projet demandé (défaut : projet par défaut) ; CliError s'il n'existe pas."""
    if not code:
        return
    project = projects.get_project(conn, code)
    if project is None:
        raise CliError(f"projet inconnu : '{code}'")
    if project["schema_name"] != "public":
        conn.execute("SELECT set_config('search_path', %s, false)", (f'"{project["schema_name"]}", public',))      # la connexion ne sert qu'à cette commande


def cmd_alerts_evaluate(args):
    """`flowmon alerts evaluate [--since DATE] [--as-of DATE HEURE]` : évalue les règles d'alerte (idempotent) et notifie les nouvelles alertes."""
    with _connect(args.database_url) as conn:
        _use_project(conn, args.project)
        tz = _site_tz(conn)
        since = _alert_time(args.since, tz, "--since") if args.since else None
        as_of = _alert_time(args.as_of, tz, "--as-of") if args.as_of else None
        try:
            summary = alerts.evaluate(conn, as_of=as_of, since=since, notify="none" if args.no_notify else "send")
        except psycopg.errors.UndefinedTable:
            raise CliError("tables d'alertes absentes : lancer d'abord `flowmon load-config <fichier>` (migration 017)") from None
    if summary["skipped"]:
        print(f"Évaluation non faite : {summary['skipped']}.")
        return 0
    print(f"Alertes évaluées jusqu'au {summary['as_of']} ({summary['hours']} heures relues) : "
          f"{summary['created']} créée(s), {summary['resolved']} résolue(s).")
    sent = summary.get("notifications")
    if sent:
        print(f"Notifications : {sent['sent']} e-mail(s) envoyé(s), {sent['skipped']} ignorée(s), {sent['failed']} en échec.")
    return 0


def cmd_evaluate(args):
    """`flowmon evaluate [--project CODE] [--hours N] [--no-notify]` : la passe de l'évaluation périodique (scheduler.py), à la main.

    Pour chaque projet (ou le seul --project) : lectures des capteurs réels rejouées et sources de valeur recalculées sur les N dernières heures
    terminées (pleins, silences, bascule d'un capteur muet), puis
    alertes (`alerts.evaluate`, idempotent). Le projet par défaut est laissé de côté si la simulation en continu tourne (elle le fait déjà).
    Pour rejouer les seules alertes sur une période choisie : `flowmon alerts evaluate --since ... --as-of ...`."""
    if args.hours < 1:
        raise CliError("--hours doit être >= 1")
    with _connect(args.database_url) as conn:
        try:
            results = periodic.run_pass(conn, now=periodic.utc_now(), hours=args.hours, project=args.project,
                                        notify="none" if args.no_notify else "send", recompute=True)
        except ValueError as exc:
            raise CliError(str(exc)) from None
    failed = 0
    for r in results:
        if r["status"] == "error":
            failed += 1
            print(f"Projet '{r['project']}' : ERREUR : {r['reason']}")
        elif r["status"] == "skipped":
            reason = {"simulation": "la simulation en continu tourne et l'évalue déjà", "no_site": "aucune usine chargée"}.get(r["reason"], r["reason"])
            print(f"Projet '{r['project']}' : ignoré ({reason}).")
        else:
            refresh, summary = r["refresh"], r["alerts"] or {}
            text = ("aucune source à recalculer" if refresh is None else
                    f"{refresh['written']} valeur(s) de référence, {refresh['events_opened']} bascule(s) ouverte(s), {refresh['events_closed']} fermée(s)")
            alert_text = (f"non évaluées ({summary['skipped']})" if summary.get("skipped") else
                          f"{summary.get('created', 0)} créée(s), {summary.get('resolved', 0)} résolue(s)")
            print(f"Projet '{r['project']}' ({args.hours} h) : sources : {text} ; alertes : {alert_text}.")
    return 1 if failed else 0


def cmd_alerts_list(args):
    """`flowmon alerts list [--all]` : alertes en cours (ou toutes avec --all)."""
    with _connect(args.database_url) as conn:
        _use_project(conn, args.project)
        tz = _site_tz(conn)
        try:
            rows = conn.execute(
                """SELECT a.alert_id, a.severity, a.status, a.rule, f.code, a.entity_code, a.started_at, a.ended_at
                   FROM alert a LEFT JOIN flow f ON f.flow_id = a.flow_id
                   WHERE (%s OR a.status <> 'resolved')
                   ORDER BY CASE a.status WHEN 'resolved' THEN 1 ELSE 0 END, a.started_at DESC, a.alert_id DESC LIMIT %s""",
                (args.all, args.limit)).fetchall()
            counts = alerts.summary_counts(conn) if rows else None
        except psycopg.errors.UndefinedTable:
            raise CliError("tables d'alertes absentes : lancer d'abord `flowmon load-config <fichier>` (migration 017)") from None
    if not rows:
        print("Aucune alerte" + ("" if args.all else " en cours") + ".")
        return 0
    fmt = lambda t: "" if t is None else t.astimezone(tz).strftime("%d/%m %H:%M")      # noqa: E731
    print(f"{'id':>5}  {'gravité':<8} {'statut':<12} {'règle':<22} {'début':<12} {'fin':<12} flux / équipement")
    for alert_id, severity, status, rule, flow, entity, started, ended in rows:
        print(f"{alert_id:>5}  {severity:<8} {status:<12} {rule:<22} {fmt(started):<12} {fmt(ended):<12} {flow or entity or '-'}")
    print(f"{counts['open']} en cours dont {counts['unacknowledged']} non acquittée(s) (fuseau {tz.key}).")
    return 0


# ----------------------------------------------------------------------------- ingest-token
def cmd_ingest_token(args):
    """`flowmon ingest-token create --name NOM | list | revoke ID [--project CODE]` : jetons d'ingestion d'une usine (NOTES_O.md §15.1). Le secret n'est affiché
    qu'à la création ; seul son hachage est en base. Journal d'audit : source « cli », jamais le secret."""
    from . import ingest
    with _connect(args.database_url) as conn:
        _use_project(conn, args.project)
        tz = _site_tz(conn)
        code = args.project or audit.project_code(None, conn)
        fmt = lambda t: "-" if t is None else t.astimezone(tz).strftime("%d/%m/%Y %H:%M")      # noqa: E731
        try:
            if args.ingest_command == "create":
                name = args.name.strip()
                if not 1 <= len(name) <= ingest.NAME_MAX:
                    raise CliError(f"--name : un nom de 1 à {ingest.NAME_MAX} caractères est attendu")
                with conn.transaction():
                    token = ingest.create_token(conn, code, name, None)
                    audit.record(conn, None, "config.ingest_token_create", project=code, target=("ingest_token", token["id"], name), source="cli",
                                 details={"id": token["id"], "name": name, "prefix": token["prefix"]})
                print(f"Jeton d'ingestion n°{token['id']} « {name} » créé pour l'usine '{code}'.")
                print("Copiez-le maintenant : il ne sera plus jamais affiché (seul son hachage est conservé).")
                print(token["token"])
                return 0
            if args.ingest_command == "list":
                tokens = ingest.list_tokens(conn, code)
                if not tokens:
                    print(f"Aucun jeton d'ingestion pour l'usine '{code}'.")
                    return 0
                print(f"{'id':>4}  {'préfixe':<10} {'état':<9} {'créé':<17} {'dernier usage':<17} nom")
                for t in tokens:
                    print(f"{t['id']:>4}  {t['prefix']:<10} {'révoqué' if t['revoked_at'] else 'actif':<9} {fmt(t['created_at']):<17} {fmt(t['last_used_at']):<17} {t['name']}")
                return 0
            before = ingest.get_token(conn, code, args.id)                       # revoke
            if before is None:
                raise CliError(f"jeton n°{args.id} inconnu pour l'usine '{code}'")
            if before["revoked_at"] is not None:
                print(f"Le jeton n°{args.id} « {before['name']} » était déjà révoqué.")
                return 0
            with conn.transaction():
                ingest.revoke_token(conn, code, args.id)
                audit.record(conn, None, "config.ingest_token_revoke", project=code, target=("ingest_token", args.id, before["name"]), source="cli",
                             details={"id": args.id, "name": before["name"], "prefix": before["prefix"]})
            print(f"Jeton n°{args.id} « {before['name']} » ({before['prefix']}…) révoqué : il est désormais refusé.")
            return 0
        except psycopg.errors.UndefinedTable:
            raise CliError("table des jetons absente : lancer d'abord `flowmon load-config <fichier>` (migration 025)") from None


# ----------------------------------------------------------------------------- purge-simulated
def cmd_purge_simulated(args):
    """`flowmon purge-simulated [--project CODE] [--yes]` : supprime les données simulées d'un projet (à blanc sans --yes ; voir purge.py)."""
    from . import purge
    with _connect(args.database_url) as conn:
        _use_project(conn, args.project)
        _site_tz(conn)                                         # base ou projet non initialisé : message clair
        code = args.project or audit.project_code(None, conn)
        name = conn.execute("SELECT name FROM public.project WHERE code = %s", (code,)).fetchone()
        try:
            report = purge.purge(conn, apply=args.yes, project=code, project_name=name[0] if name else None)
        except purge.PurgeError as exc:
            raise CliError(str(exc)) from None
    for line in purge.format_report(report, code):
        print(line)
    return 0


# ----------------------------------------------------------------------------- status
def cmd_status(args):
    with _connect(args.database_url) as conn, conn.cursor() as cur:
        try:
            cur.execute("SELECT code, name, timezone FROM site")
        except psycopg.errors.UndefinedTable:
            print("Le schéma n'est pas installé dans cette base (voir db/schema.sql).")
            return 1
        site = cur.fetchone()
        if site is None:
            print("Base vide : aucune configuration chargée (flowmon load-config).")
            return 0
        print(f"Usine : {site[1]} ({site[0]}), fuseau {site[2]}")

        def one(sql):
            cur.execute(sql)
            return cur.fetchone()

        n_res = one("SELECT count(*) FROM resource")[0]
        n_ent, n_ent_off = one("SELECT count(*) FILTER (WHERE active), count(*) FILTER (WHERE NOT active) FROM entity")
        n_flow, n_flow_off = one("SELECT count(*) FILTER (WHERE active), count(*) FILTER (WHERE NOT active) FROM flow")
        n_tar = one("SELECT count(*) FROM tariff")[0]
        n_sen = one("SELECT count(*) FROM sensor")[0]
        n_ser = one("SELECT count(*) FROM price_series")[0]
        print(f"Configuration : {n_res} ressources, {n_ent} entités actives ({n_ent_off} désactivées), "
              f"{n_flow} flux actifs ({n_flow_off} désactivés), {n_tar} tarifs, {n_ser} série(s) de prix, "
              f"{n_sen} capteurs")
        last = one("SELECT loaded_at, left(sha256, 10) FROM config_load ORDER BY id DESC LIMIT 1")
        if last:
            print(f"Dernier chargement de configuration : {last[0]:%Y-%m-%d %H:%M} (empreinte {last[1]})")

        count, first, latest = one("SELECT count(*), min(ts), max(ts) FROM measurement")
        if count == 0:
            print("Mesures : aucune (flowmon simulate ...)")
        else:
            tz = ZoneInfo(site[2])
            fmt = lambda t: t.astimezone(tz).strftime("%Y-%m-%d %H:%M")
            print(f"Mesures : {format(count, ',').replace(',', ' ')} lignes, du {fmt(first)} au {fmt(latest)}")
            by_origin = one("SELECT string_agg(origin || ' : ' || n, ', ' ORDER BY origin) "
                            "FROM (SELECT origin, count(*) AS n FROM measurement GROUP BY origin) t")[0]
            print(f"  origine des mesures -> {by_origin}")

        cur.execute("SELECT s.series_code, count(h.ts), min(h.ts), max(h.ts) FROM price_series s "
                    "LEFT JOIN price_hourly h USING (series_code) GROUP BY s.series_code ORDER BY 1")
        for code, n, first_p, last_p in cur.fetchall():
            if n == 0:
                print(f"Prix '{code}' : aucun")
            else:
                tz = ZoneInfo(site[2])
                fmt = lambda t: t.astimezone(tz).strftime("%Y-%m-%d %H:%M")
                print(f"Prix '{code}' : {format(n, ',').replace(',', ' ')} heures, du {fmt(first_p)} au {fmt(last_p)}")
    return 0


# ----------------------------------------------------------------------------- serve
def cmd_serve(args):
    import uvicorn

    # Simulation ÉTEINTE par défaut (NOTES_O.md §9.2). Réglages supprimés ou illisibles : le démarrage échoue AVANT tout le reste.
    if args.no_live:
        raise CliError("l'option --no-live n'existe plus : la simulation est éteinte par défaut. "
                       "Pour la lancer : flowmon serve --simulate (ou FLOWMON_SIMULATION=on).")
    simulate = simulation_requested(flag=args.simulate)
    simulation_parts(option=args.simulate_parts)                     # SimulationSettingError si un nom est inconnu (même simulation éteinte : jamais ignoré en silence)
    evaluation = periodic.settings_from_env(disabled=args.no_scheduler)      # SchedulerSettingError si FLOWMON_SCHEDULER(_HOURS) est illisible

    from .api.app import AUTH_OFF_WARNING, create_app
    auth = AuthSettings.from_env()                       # SettingsError si une variable FLOWMON_* est illisible
    if args.no_auth:
        auth = dataclasses.replace(auth, enabled=False)
    try:  # une base créée avant une évolution du schéma reçoit les colonnes manquantes (sans perte de données)
        with _connect(args.database_url) as conn:
            apply_migrations(conn)
    except psycopg.Error as exc:
        print(f"Avertissement : migrations non appliquées ({str(exc).splitlines()[0]})")
    if not auth.enabled:
        bar = "!" * 78
        print(f"\n{bar}\n!! {AUTH_OFF_WARNING}\n{bar}\n", file=sys.stderr)
        if args.host not in ("127.0.0.1", "localhost", "::1"):
            print(f"!! EN PLUS, l'API écoute sur {args.host} : elle est ouverte à tout le réseau, sans mot de passe.\n",
                  file=sys.stderr)
    else:
        print("Authentification activée (créer le premier admin : flowmon create-user --email ... --role admin).")

    # Simulation en continu : seulement sur demande (--simulate ou FLOWMON_SIMULATION=on). Un fichier introuvable ou invalide ne doit jamais empêcher l'API de démarrer.
    live = None
    if not simulate:
        print(SIMULATION_OFF_MESSAGE + (PARTS_IGNORED_MESSAGE if parts_requested(option=args.simulate_parts) else ""))
    else:
        try:
            live = _live_settings(args)
            print(f"Simulation en continu activée (usine '{live.cfg['site']['code']}', marge {args.margin:g} s) : "
                  "rattrapage au démarrage puis une heure de plus à chaque heure pleine. Les valeurs écrites sont marquées 'simulated'. "
                  f"Parties simulées : {describe_parts(live.parts)}. "
                  "Pour l'éteindre : relancer sans --simulate et sans FLOWMON_SIMULATION=on.")
        except LiveUnavailable as exc:
            print(f"Avertissement : simulation en continu demandée mais désactivée, l'API démarre sans elle ({exc}). "
                  "Indique les fichiers avec --config et --sim-config.")
    # Édition depuis l'interface (permission config.edit) : sur le même fichier d'usine que la simulation.
    # Un fichier invalide n'empêche pas l'API de démarrer : elle reste alors en lecture seule.
    config_path = _config_paths(args)[0]
    try:
        read_config(config_path)
        print(f"Édition depuis l'interface : activée, fichier {config_path}")
    except (ConfigError, OSError) as exc:
        config_path = None
        print(f"Avertissement : édition depuis l'interface désactivée ({str(exc).splitlines()[0]}).")
    if evaluation is None:
        print("Évaluation périodique coupée (--no-scheduler ou FLOWMON_SCHEDULER=off) : sans simulation, ni bascule des capteurs muets ni alerte "
              "tant qu'aucune donnée n'arrive (passe à la main : flowmon evaluate).")
    else:
        print(f"Évaluation périodique activée : sources et alertes de chaque projet au démarrage puis à chaque heure pleine "
              f"(fenêtre de {evaluation.hours} h ; FLOWMON_SCHEDULER=off ou --no-scheduler pour la couper).")
    print(f"API sur http://{args.host}:{args.port}  (documentation interactive : /docs)")
    uvicorn.run(create_app(args.database_url, live=live, auth=auth, config_path=config_path, scheduler=evaluation),
                host=args.host, port=args.port, log_level="info")


# ----------------------------------------------------------------------------- comptes
class CliError(Exception):
    """Erreur d'usage affichée telle quelle (« Erreur : ... »), code de sortie 1."""


def _account_message(exc: Exception, email: str | None = None) -> str:
    """Erreurs de comptes (messages anglais pensés pour l'API) -> messages français pour la ligne de commande."""
    if isinstance(exc, WeakPassword):
        return "mot de passe refusé : 8 caractères au moins (256 au plus)"
    return {accounts.InvalidEmail: f"adresse e-mail invalide : {email!r}",
            accounts.InvalidName: "nom d'affichage invalide (1 à 100 caractères)",
            accounts.InvalidRole: f"rôle inconnu (choisir parmi : {', '.join(ROLES)})",
            accounts.EmailTaken: f"un compte existe déjà pour {email}",
            accounts.UserNotFound: f"aucun compte pour {email}"}.get(type(exc), str(exc))


def _connect_accounts(url):
    """Connexion pour les commandes de comptes : applique d'abord les migrations (idempotentes), donc 002_auth sur une vieille base."""
    conn = _connect(url)
    try:
        apply_migrations(conn)
    except psycopg.errors.UndefinedTable:
        conn.close()
        raise CliError("la base n'est pas initialisée (db/schema.sql, puis flowmon load-config)") from None
    return conn


def cmd_create_user(args):
    password = args.password
    if password is None:                                     # demandé sans écho, avec confirmation
        try:
            password = getpass.getpass("Mot de passe : ")
            again = getpass.getpass("Confirmer le mot de passe : ")
        except (EOFError, KeyboardInterrupt):
            raise CliError("saisie du mot de passe interrompue (terminal non interactif ? utiliser --password)") from None
        if again != password:
            raise CliError("les deux saisies du mot de passe diffèrent")
    with _connect_accounts(args.database_url) as conn:
        if args.if_missing and accounts.get_user_by_email(conn, args.email) is not None:
            print(f"Le compte {args.email.strip().lower()} existe déjà : rien à faire.")    # relance d'un déploiement : ne touche à rien
            return
        try:
            with conn.transaction():                          # création + journal d'audit (source « cli », sans auteur)
                user = accounts.create_user(conn, email=args.email, password=password, display_name=args.name, role=args.role,
                                            status="active")
                audit.record(conn, None, "account.create", target=("user", str(user["id"]), user["email"]),
                             details={"role": user["role"], "language": user["language"]}, source="cli")
        except (accounts.AccountError, WeakPassword) as exc:
            raise CliError(_account_message(exc, args.email)) from None
    print(f"Compte créé et actif : {user['email']} ({user['display_name']}), rôle {user['role']}.")
    if args.password is not None:
        print("Astuce : un mot de passe passé en argument reste visible dans l'historique du terminal ; "
              "sans --password il est demandé sans écho.")


def cmd_reset_password(args):
    with _connect_accounts(args.database_url) as conn:
        user = accounts.get_user_by_email(conn, args.email)
        if user is None:
            raise CliError(_account_message(accounts.UserNotFound(), args.email))
        with conn.transaction():
            temporary = accounts.reset_password(conn, user["id"])
            audit.record(conn, None, "account.reset_password", target=("user", str(user["id"]), user["email"]), source="cli")
    print(f"Mot de passe temporaire de {user['email']} (à communiquer, affiché une seule fois) :\n\n    {temporary}\n")
    print("L'utilisateur devra le changer à sa prochaine connexion ; ses sessions en cours sont fermées.")
    if user["status"] != "active":
        print(f"Attention : le compte est '{user['status']}' ({'en attente de validation' if user['status'] == 'pending' else 'désactivé'}), "
              "il ne pourra pas se connecter tant qu'un admin ne l'aura pas activé.")


def cmd_list_users(args):
    with _connect_accounts(args.database_url) as conn:
        users = accounts.list_users(conn)
    if not users:
        print("Aucun compte. Créer le premier admin : flowmon create-user --email ... --role admin")
        return
    local = lambda t: "jamais" if t is None else t.astimezone().strftime("%Y-%m-%d %H:%M")
    rows = [("ID", "E-MAIL", "NOM", "RÔLE", "STATUT", "LANGUE", "DERNIÈRE CONNEXION (heure locale)")]
    rows += [(str(u["id"]), u["email"], u["display_name"], u["role"], u["status"] + ("*" if u["must_change_password"] else ""),
              u["language"] or "-", local(u["last_login_at"])) for u in users]
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    for i, r in enumerate(rows):
        print("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
        if i == 0:
            print("  ".join("-" * w for w in widths))
    counts = {s: sum(1 for u in users if u["status"] == s) for s in accounts.USER_STATUSES}
    print(f"\n{len(users)} compte(s) : {counts['active']} actif(s), {counts['pending']} en attente, {counts['disabled']} désactivé(s)."
          + ("  (* = doit changer son mot de passe)" if any(u["must_change_password"] for u in users) else ""))


# ----------------------------------------------------------------------------- load-docs
def cmd_load_docs(args):
    from psycopg.rows import dict_row
    from . import wiki, wiki_seed, wiki_translate
    langs = tuple(x.strip() for x in (args.translate or "").split(",") if x.strip())
    if any(x not in ("en", "fr", "it") for x in langs):
        raise CliError("--translate attend des langues parmi en, fr, it (séparées par des virgules)")
    if langs and not wiki_translate.available():
        raise CliError("--translate demande une clé DeepL : DEEPL_KEY dans .env ou FLOWMON_DEEPL_KEY (vérification : flowmon deepl-check)")
    folder = Path(args.folder) if args.folder else wiki_seed.FOLDER
    try:
        wiki_seed.scan(folder)
    except wiki_seed.SeedError as exc:
        raise CliError(str(exc)) from None
    with psycopg.connect(args.database_url, autocommit=True, row_factory=dict_row) as conn:
        apply_migrations(conn)
        projects.ensure_default_project(conn)
        targets = projects.list_projects(conn)
        if args.project:
            targets = [p for p in targets if p["code"] == args.project]
            if not targets:
                raise CliError(f"projet inconnu : '{args.project}'")
        print(f"Documentation chargée depuis {folder} :")
        for project in targets:
            try:
                with projects.use_schema(conn, project["schema_name"]):
                    report = wiki_seed.load(conn, folder, force=args.force, translate=langs)
                    adopted = wiki.adopt_entity_descriptions(conn)
            except (wiki_seed.SeedError, wiki_translate.TranslationError) as exc:
                raise CliError(f"{project['name']} : {exc}") from None
            _print_docs_report(project["name"], report, adopted)


def _print_docs_report(name, report, adopted):
    print(f"{name} : {len(report.created)} page(s)/version(s) créée(s), {len(report.updated)} mise(s) à jour, {report.unchanged} identique(s), {report.images} image(s).")
    if adopted:
        print(f"  fiches d'équipement créées à partir des descriptions du fichier d'usine : {', '.join(adopted)}")
    if report.translated:
        print(f"  traduites automatiquement : {', '.join(report.translated)}")
    for label in report.kept:
        print(f"  conservée (modifiée dans l'application, pas écrasée) : {label}   [--force pour la remplacer]")
    _print_warnings(report.warnings)


# ----------------------------------------------------------------------------- deepl-check
def cmd_deepl_check(args):
    from . import wiki_translate
    key = wiki_translate.deepl_key()
    if not key:
        raise CliError("FLOWMON_DEEPL_KEY est vide. Mets DEEPL_KEY=... dans le fichier .env (voir env.prod.example), puis relance.")
    print(f"Clé DeepL détectée ({'offre gratuite, api-free.deepl.com' if key.endswith(':fx') else 'offre payante, api.deepl.com'}).")
    try:
        result = wiki_translate.check(key)
    except wiki_translate.TranslationError as exc:
        raise CliError(str(exc)) from None
    print(f"Consommation : {result['used']} / {result['limit']} caractères ce mois-ci.")
    print(f"Traduction d'essai : « Bonjour **le monde** » -> « {result['sample'].replace('<keep>', '').replace('</keep>', '')} »")
    print("DeepL fonctionne.")


# ----------------------------------------------------------------------------- main
def build_parser():
    parser = argparse.ArgumentParser(prog="flowmon", description="Monitoring des flux d'une usine")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", DEFAULT_URL),
                        help="URL de la base (défaut : variable DATABASE_URL, sinon la base du docker-compose)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check-config", help="valide un fichier de configuration d'usine (sans base de données)")
    p.add_argument("config")
    p.set_defaults(func=cmd_check_config)

    p = sub.add_parser("load-config", help="charge la configuration d'usine en base (idempotent)")
    p.add_argument("config")
    p.add_argument("--dry-run", action="store_true", help="montre ce qui changerait sans rien enregistrer")
    p.add_argument("--allow-site-change", action="store_true",
                   help="autorise à charger une usine différente de celle déjà présente en base")
    p.set_defaults(func=cmd_load_config)

    p = sub.add_parser("load-project", help="installe (ou recharge) une usine supplémentaire depuis son fichier YAML (projet distinct, sa propre base de mesures)")
    p.add_argument("config")
    p.add_argument("--projects-dir", help="dossier des fichiers de projets (défaut : FLOWMON_PROJECTS_DIR)")
    p.set_defaults(func=cmd_load_project)

    p = sub.add_parser("simulate", help="génère des mesures horaires fictives et les écrit en base")
    _add_live_options(p)
    p.add_argument("--live", action="store_true",
                   help="reste au premier plan : rattrape le retard puis écrit chaque nouvelle heure terminée (Ctrl+C pour arrêter)")
    p.add_argument("--days", type=int, default=None,
                   help="nombre de jours avant la fin (défaut : 30) ; avec --live : historique créé si la base n'a aucune mesure (défaut : 60)")
    p.add_argument("--start", help="premier jour local AAAA-MM-JJ (remplace --days)")
    p.add_argument("--end", help="jour local AAAA-MM-JJ exclu (défaut : maintenant)")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("evaluate", help="passe d'évaluation à la main : sources de valeur (bascule des capteurs muets) puis alertes, pour chaque projet")
    p.add_argument("--project", help="code du projet (défaut : tous les projets)")
    p.add_argument("--hours", type=int, default=periodic.DEFAULT_HOURS,
                   help=f"dernières heures terminées recalculées (défaut : {periodic.DEFAULT_HOURS})")
    p.add_argument("--no-notify", action="store_true", help="ne traite pas les notifications par e-mail")
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser("alerts", help="alertes : évaluer les règles, lister")
    alerts_sub = p.add_subparsers(dest="alerts_command", required=True)
    q = alerts_sub.add_parser("evaluate", help="évalue les règles d'alerte sur les dernières heures de données (idempotent) et notifie les nouvelles alertes")
    q.add_argument("--since", help="relit les règles à partir de ce jour local AAAA-MM-JJ [HH:MM] (défaut : les 72 dernières heures)")
    q.add_argument("--as-of", dest="as_of", help="évalue jusqu'à cet instant local AAAA-MM-JJ [HH:MM] exclu (défaut : fin des données)")
    q.add_argument("--no-notify", action="store_true", help="ne traite pas les notifications par e-mail")
    q.add_argument("--project", help="code du projet (défaut : projet par défaut)")
    q.set_defaults(func=cmd_alerts_evaluate)
    q = alerts_sub.add_parser("list", help="liste les alertes en cours (--all : toutes, résolues comprises)")
    q.add_argument("--all", action="store_true", help="inclut les alertes résolues")
    q.add_argument("--limit", type=int, default=50, help="nombre de lignes au plus (défaut : 50)")
    q.add_argument("--project", help="code du projet (défaut : projet par défaut)")
    q.set_defaults(func=cmd_alerts_list)

    p = sub.add_parser("ingest-token", help="jetons d'ingestion des capteurs réels (POST /ingest/readings) : create, list, revoke")
    ingest_sub = p.add_subparsers(dest="ingest_command", required=True)
    q = ingest_sub.add_parser("create", help="crée un jeton (affiché UNE seule fois ; seul son hachage est conservé)")
    q.add_argument("--name", required=True, help="collecteur ou usage du jeton (affiché dans la liste)")
    q = ingest_sub.add_parser("list", help="liste les jetons de l'usine (jamais le secret)")
    q = ingest_sub.add_parser("revoke", help="révoque un jeton : il est refusé dès maintenant")
    q.add_argument("id", type=int, help="numéro du jeton (colonne id de `list`)")
    for q in ingest_sub.choices.values():
        q.add_argument("--project", help="code du projet (défaut : projet par défaut)")
    p.set_defaults(func=cmd_ingest_token)

    p = sub.add_parser("purge-simulated", help="supprime les données simulées d'un projet (à blanc par défaut : --yes pour exécuter)")
    p.add_argument("--project", help="code du projet (défaut : projet par défaut)")
    p.add_argument("--yes", action="store_true", help="exécute la suppression (sans cette option : compte rendu à blanc, rien n'est supprimé)")
    p.set_defaults(func=cmd_purge_simulated)

    p = sub.add_parser("status", help="résume le contenu de la base")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("serve", help="démarre l'API ; documentation sur /docs ; la simulation en continu est éteinte par défaut (--simulate pour la lancer)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    _add_live_options(p)
    p.add_argument("--simulate", action="store_true",
                   help="lance la simulation en continu avec l'API (éteinte par défaut ; équivalent : variable FLOWMON_SIMULATION=on, l'option l'emporte)")
    p.add_argument("--no-live", action="store_true", help=argparse.SUPPRESS)      # supprimée : refusée avec un message clair par cmd_serve
    p.add_argument("--days", type=int, default=None,
                   help="historique créé par la simulation si la base n'a aucune mesure (défaut : 60)")
    p.add_argument("--no-auth", action="store_true",
                   help="DÉVELOPPEMENT SEULEMENT : désactive l'authentification (équivaut à FLOWMON_AUTH=off)")
    p.add_argument("--no-scheduler", action="store_true",
                   help="coupe l'évaluation périodique (sources et alertes de chaque projet, toutes les heures ; allumée par défaut ; équivalent : FLOWMON_SCHEDULER=off)")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("create-user", help="crée un compte ACTIF (c'est ainsi qu'on crée le premier admin)")
    p.add_argument("--email", required=True)
    p.add_argument("--name", help="nom d'affichage (défaut : la partie de l'e-mail avant @)")
    p.add_argument("--role", choices=ROLES, default=DEFAULT_ROLE, help=f"défaut : {DEFAULT_ROLE}")
    p.add_argument("--password", help="déconseillé (visible dans l'historique du terminal) ; sans cette option il est demandé sans écho")
    p.add_argument("--if-missing", action="store_true",
                   help="ne rien faire (succès) si le compte existe déjà : pour les scripts de déploiement, relançables")
    p.set_defaults(func=cmd_create_user)

    p = sub.add_parser("reset-password", help="génère un mot de passe temporaire (à changer à la prochaine connexion)")
    p.add_argument("--email", required=True)
    p.set_defaults(func=cmd_reset_password)

    p = sub.add_parser("load-docs", help="charge les pages de documentation livrées avec l'application (idempotent, ne remplace jamais un texte modifié)")
    p.add_argument("--project", help="code du projet (défaut : toutes les usines)")
    p.add_argument("--force", action="store_true", help="remplace aussi les pages modifiées ou déplacées dans l'application")
    p.add_argument("--translate", metavar="LANGUES", help="complète par traduction automatique DeepL, par ex. en,it")
    p.add_argument("--folder", help="dossier des pages (défaut : celui livré avec flowmon)")
    p.set_defaults(func=cmd_load_docs)

    p = sub.add_parser("deepl-check", help="vérifie la clé DeepL (FLOWMON_DEEPL_KEY) : consommation et traduction d'essai")
    p.set_defaults(func=cmd_deepl_check)

    p = sub.add_parser("list-users", help="liste les comptes (rôle, statut, dernière connexion)")
    p.set_defaults(func=cmd_list_users)
    return parser


def _margin_default():
    try:
        return float(os.environ.get("FLOWMON_LIVE_MARGIN") or DEFAULT_MARGIN.total_seconds())
    except ValueError:
        return DEFAULT_MARGIN.total_seconds()


def _add_live_options(p):
    """Options communes à `simulate` et `serve` pour les fichiers de configuration et la marge."""
    config, sim = default_config_paths()
    p.add_argument("--config", default=None,
                   help=f"configuration d'usine (YAML) ; défaut : variable FLOWMON_CONFIG, sinon {config}".replace("%", "%%"))
    p.add_argument("--sim-config", default=None,
                   help=f"paramètres du simulateur (YAML) ; défaut : variable FLOWMON_SIM_CONFIG, sinon {sim}".replace("%", "%%"))
    p.add_argument("--margin", type=float, default=_margin_default(),
                   help="secondes d'attente après la fin d'une heure avant de l'écrire (défaut : 5 ; variable FLOWMON_LIVE_MARGIN)")
    p.add_argument("--simulate-parts", default=None, metavar="LISTE",
                   help="parties FACULTATIVES de la simulation à écrire, séparées par des virgules : computed (flux calculés), stocks (niveaux, pleins, livraisons, "
                        "jauges), prices (prix du marché) ; défaut : toutes ; 'none' = aucune ; l'option l'emporte sur la variable FLOWMON_SIMULATION_PARTS. "
                        "Les mesures des capteurs simulés (values) sont toujours écrites ; sans effet si la simulation est éteinte")


_DOTENV_KEYS = {"DEEPL_KEY": "FLOWMON_DEEPL_KEY", "PUBLIC_URL": "FLOWMON_PUBLIC_URL", "SMTP_HOST": "FLOWMON_SMTP_HOST", "SMTP_PORT": "FLOWMON_SMTP_PORT",
                "SMTP_USER": "FLOWMON_SMTP_USER", "SMTP_PASSWORD": "FLOWMON_SMTP_PASSWORD", "SMTP_FROM": "FLOWMON_SMTP_FROM",
                "SMTP_STARTTLS": "FLOWMON_SMTP_STARTTLS"}      # seules variables lues dans .env (le reste passe par docker compose ou le terminal)


def load_dotenv(start=None):
    """Lit DEEPL_KEY (et les réglages d'e-mail PUBLIC_URL, SMTP_*) dans le fichier .env du dépôt (ignoré par git), sans jamais écraser une variable déjà définie.
    Cherche dans le dossier courant puis ses parents proches : `flowmon ...` fonctionne depuis la racine ou depuis backend/."""
    here = Path(start or Path.cwd()).resolve()
    for folder in (here, *list(here.parents)[:3]):
        path = folder / ".env"
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            name, sep, value = line.partition("=")
            target = _DOTENV_KEYS.get(name.strip())
            value = value.strip().strip("'\"")
            if sep and target and value and not os.environ.get(target):
                os.environ[target] = value
        return path
    return None


def main(argv=None):
    load_dotenv()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except (ConfigError, LoaderError, SimulationError, CliError, SettingsError, SimulationSettingError, periodic.SchedulerSettingError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except psycopg.OperationalError as exc:
        print(f"Connexion à la base impossible : {exc}\n"
              "La base est-elle démarrée (docker compose up -d) ? L'URL est-elle correcte (DATABASE_URL) ?",
              file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"Fichier introuvable : {exc.filename}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
