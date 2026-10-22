"""Ligne de commande : flowmon check-config | load-config | simulate | status."""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import psycopg

from .config import ConfigError, read_config
from .loader import LoaderError, apply_config
from .simulator import (SimulationError, generate, load_sim_config, refresh_daily_aggregate,
                        write_measurements)

DEFAULT_URL = "postgresql://flowmon:flowmon@localhost:5432/flowmon"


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
          f"{len(cfg['entities'])} entités, {len(cfg['flows'])} flux, {len(cfg['tariffs'])} tarifs.")


# ----------------------------------------------------------------------------- load-config
def cmd_load_config(args):
    cfg = read_config(args.config)
    _print_warnings(cfg["_warnings"])
    with _connect(args.database_url) as conn:
        with conn.transaction(force_rollback=args.dry_run):
            summary = apply_config(conn, cfg, allow_site_change=args.allow_site_change)

    print(("[SIMULATION, rien n'est enregistré] " if args.dry_run else "")
          + f"Configuration '{cfg['site']['code']}' chargée.")
    labels = {"resources": "ressources", "zones": "zones", "entities": "entités", "flows": "flux",
              "sensors": "capteurs", "conversions": "rendements", "tariffs": "tarifs"}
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


# ----------------------------------------------------------------------------- simulate
def _local_midnight_utc(text, tz):
    d = dt.date.fromisoformat(text)
    return dt.datetime.combine(d, dt.time(0), tzinfo=tz).astimezone(dt.timezone.utc)


def cmd_simulate(args):
    cfg = read_config(args.config)
    sim = load_sim_config(args.sim_config)
    tz = ZoneInfo(cfg["site"]["timezone"])
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    end = _local_midnight_utc(args.end, tz) if args.end else now
    start = _local_midnight_utc(args.start, tz) if args.start else end - dt.timedelta(days=args.days)
    if start >= end:
        raise SimulationError("la période est vide : `start` doit précéder `end`")

    timestamps, series = generate(cfg, sim, start, end)
    with _connect(args.database_url) as conn:
        rows = write_measurements(conn, timestamps, series)
        message = refresh_daily_aggregate(conn)
    local = lambda t: t.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    print(f"{rows} mesures écrites ({len(series)} flux x {len(timestamps)} heures), "
          f"du {local(timestamps[0])} au {local(timestamps[-1])} ({cfg['site']['timezone']}).")
    print(message)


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
        print(f"Configuration : {n_res} ressources, {n_ent} entités actives ({n_ent_off} désactivées), "
              f"{n_flow} flux actifs ({n_flow_off} désactivés), {n_tar} tarifs, {n_sen} capteurs")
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
    return 0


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

    p = sub.add_parser("simulate", help="génère des mesures horaires fictives et les écrit en base")
    p.add_argument("--config", required=True, help="configuration d'usine (YAML)")
    p.add_argument("--sim-config", required=True, help="paramètres du simulateur (YAML)")
    p.add_argument("--days", type=int, default=30, help="nombre de jours avant la fin (défaut : 30)")
    p.add_argument("--start", help="premier jour local AAAA-MM-JJ (remplace --days)")
    p.add_argument("--end", help="jour local AAAA-MM-JJ exclu (défaut : maintenant)")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("status", help="résume le contenu de la base")
    p.set_defaults(func=cmd_status)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except (ConfigError, LoaderError, SimulationError) as exc:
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
