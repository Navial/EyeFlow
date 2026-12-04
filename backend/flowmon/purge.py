"""Purge des données SIMULÉES d'un projet : `flowmon purge-simulated [--project CODE] [--yes]` (NOTES_O.md §11.2).

Le simulateur marque tout ce qu'il écrit `origin = 'simulated'` ; cette commande retire ces lignes d'une base qui contient (ou a contenu) la démonstration,
sans toucher à ce qu'une personne ou un vrai capteur a écrit.

Tables purgées (lignes `origin = 'simulated'` seulement) : `measurement`, `flow_source_value`, `flow_source_reading`, `price_hourly`, `storage_reading`,
`storage_refill`, `storage_delivery`, `storage_gauge`.

Jamais touchés : la configuration (flux, capteurs, sources, équipements, horaires, règles d'alerte), les corrections manuelles de valeurs horaires, les relevés
d'index, livraisons, jauges et prix saisis par des personnes (une livraison ou un plein dont une personne a saisi le prix n'est plus `simulated`), les comptes
et le journal d'audit.

Puis les DÉRIVÉS sont remis en état, dans la MÊME transaction :
* tarifs `plein_*` / `achat_*` des stocks concernés (`storage.rebuild_fill_tariffs`) ;
* mesures `computed` des flux de livraison des heures dont la livraison ou le plein simulé a disparu (`storage._write_delivery_measurement` : une livraison saisie
  par une personne dans la même heure garde sa mesure, un plein détecté qui reste aussi) ;
* valeurs dérivées des sources, sur la période purgée (début de la première ligne purgée de `measurement` / `flow_source_value` / `flow_source_reading`,
  fin de la dernière) : les estimations (`flow_source_value` d'origine `computed`) sont SUPPRIMÉES, pas recalculées (une estimation à débit fixe ou à profil
  n'a besoin d'aucune mesure : la recalculer ferait réapparaître de la « donnée » là où il n'y en a pas) ; la répartition des relevés d'index des sources qui
  avaient des relevés simulés est refaite avec les relevés restants (`sources.refresh_manual`) ; puis les mesures de référence (`measurement` avec `source_id`)
  dont la valeur de source n'existe plus sont supprimées. Conséquence à connaître : si des données réelles recouvrent cette période, les estimations qui en
  dépendaient sont à recalculer depuis l'application (modifier la source) ;
* `flow_source_event`, `alert`, `alert_notification` : supprimés SEULEMENT s'il ne reste, après la purge, aucune mesure d'origine autre que `simulated`
  (donc aucune donnée réelle dans le projet) ; sinon laissés en place et signalés « à examiner ».

L'agrégat journalier TimescaleDB est rafraîchi APRÈS la validation (`refresh_continuous_aggregate` refuse de tourner dans une transaction).

À blanc (défaut) : la purge est EXÉCUTÉE dans une transaction qui est ensuite ANNULÉE : les nombres affichés sont donc exactement ceux d'une vraie exécution
(et une erreur de la base, par exemple un bloc TimescaleDB compressé, apparaît dès le mode à blanc). Rien n'est enregistré, pas même le journal d'audit.
`--yes` : même exécution, validée ; entrée d'audit `data.purge_simulated` (acteur NULL, source `cli`) dans la même transaction. Elle exige que la simulation
en continu ne tourne pas sur cette base (verrou consultatif de `live.py`), sinon elle réécrirait aussitôt ce qui vient d'être supprimé.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import tuple_row

from . import audit, sources, storage
from .live import LOCK_KEY
from .simulator import refresh_daily_aggregate

HOUR = dt.timedelta(hours=1)
UTC = dt.timezone.utc

# Les 8 tables de données qui portent une origine `simulated` (toutes ont une colonne `ts`).
TABLES = ("measurement", "flow_source_value", "flow_source_reading", "price_hourly",
          "storage_reading", "storage_refill", "storage_delivery", "storage_gauge")
STORAGE_TABLES = ("storage_reading", "storage_refill", "storage_delivery", "storage_gauge")
SOURCE_TABLES = ("measurement", "flow_source_value", "flow_source_reading")     # période à recalculer côté sources
DERIVED_TABLES = ("flow_source_event", "alert", "alert_notification")


class PurgeError(Exception):
    """Purge impossible ou annulée ; le message est celui que la commande affiche."""


# ----------------------------------------------------------------------------- requêtes
def _rows(conn, sql, params=()) -> list[tuple]:
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _scalar(conn, sql, params=()):
    return _rows(conn, sql, params)[0][0]


def _count(conn, table: str, where: str = "TRUE") -> int:
    return _scalar(conn, f"SELECT count(*) FROM {table} WHERE {where}")


def count_simulated(conn) -> dict[str, dict]:
    """Par table : `{"rows": n, "first": ts | None, "last": ts | None}` pour les lignes `origin = 'simulated'`.
    PurgeError si la colonne d'origine d'une table manque (migration 022 pas appliquée)."""
    out = {}
    for table in TABLES:
        try:
            with conn.transaction():
                n, first, last = _rows(conn, f"SELECT count(*), min(ts), max(ts) FROM {table} WHERE origin = 'simulated'")[0]
        except psycopg.errors.UndefinedColumn:
            raise PurgeError(f"la colonne `origin` de {table} manque : base pas à jour, lancer d'abord `flowmon load-config <fichier>` "
                             "(migration 022_reading_origin.sql)") from None
        except psycopg.errors.UndefinedTable:
            raise PurgeError(f"la table {table} n'existe pas : la base n'est pas initialisée (db/schema.sql, puis `flowmon load-config <fichier>`)") from None
        out[table] = {"rows": n, "first": first, "last": last}
    return out


def _site_timezone(conn) -> ZoneInfo:
    rows = _rows(conn, "SELECT timezone FROM site LIMIT 1")
    return ZoneInfo(rows[0][0]) if rows else UTC


# ----------------------------------------------------------------------------- dérivés
def _touched_stocks(conn) -> dict[tuple[str, str], set[dt.datetime]]:
    """Stocks (entité, ressource) qui ont des lignes simulées, avec les heures dont le flux de livraison peut porter une mesure `computed` issue d'elles :
    l'heure d'une livraison saisie, les heures couvertes par un plein détecté."""
    stocks: dict[tuple[str, str], set[dt.datetime]] = {}
    for table in ("storage_reading", "storage_gauge"):
        for entity, resource in _rows(conn, f"SELECT DISTINCT entity_code, resource_code FROM {table} WHERE origin = 'simulated'"):
            stocks.setdefault((entity, resource), set())
    for entity, resource, ts in _rows(conn, "SELECT entity_code, resource_code, ts FROM storage_delivery WHERE origin = 'simulated'"):
        stocks.setdefault((entity, resource), set()).add(storage.floor_hour(ts))
    for entity, resource, ts, hours in _rows(conn, "SELECT entity_code, resource_code, ts, hours FROM storage_refill WHERE origin = 'simulated'"):
        stocks.setdefault((entity, resource), set()).update(storage.floor_hour(ts) + HOUR * k for k in range(hours))
    return stocks


def _fix_delivery_measurements(conn, entity: str, resource: str, hours: set[dt.datetime]) -> None:
    """Après la suppression : la mesure `computed` du flux de livraison de chaque heure est refaite d'après les livraisons restantes (ou retirée),
    sauf si un plein détecté qui reste couvre cette heure (sa mesure est la sienne)."""
    for hour in sorted(hours):
        covered = _rows(conn, """SELECT 1 FROM storage_refill WHERE entity_code = %s AND resource_code = %s AND status <> 'dismissed'
                                 AND ts <= %s AND ts + hours * interval '1 hour' > %s""", (entity, resource, hour, hour))
        if not covered:
            storage._write_delivery_measurement(conn, entity, resource, hour)


def _delete_simulated(conn) -> dict[str, int]:
    deleted = {}
    for table in TABLES:
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {table} WHERE origin = 'simulated'")
            deleted[table] = cur.rowcount
    return deleted


def _execute(conn, before: dict[str, dict], project: str | None, project_name: str | None, apply: bool) -> dict:
    """La purge elle-même, À L'INTÉRIEUR de la transaction de l'appelant. Retourne `{"deleted": {...}, "derived": {...}}`."""
    if not any(info["rows"] for info in before.values()):
        return {"deleted": {t: 0 for t in TABLES}, "derived": {}}                  # rien de simulé : on ne touche à rien (ni alertes, ni tarifs)
    stocks = _touched_stocks(conn)
    derived = {
        "tariffs_before": _count(conn, "tariff", "origin = 'delivery'"),
        "computed_before": _count(conn, "measurement", "origin = 'computed' AND source_id IS NULL"),
        "reference_before": _count(conn, "measurement", "source_id IS NOT NULL"),
        "source_values_before": _count(conn, "flow_source_value"),
        **{f"{t}_before": _count(conn, t) for t in DERIVED_TABLES},
    }
    window = [(before[t]["first"], before[t]["last"]) for t in SOURCE_TABLES if before[t]["rows"]]
    manual_sources = [code for (code,) in _rows(conn, """SELECT DISTINCT s.code FROM flow_source_reading r JOIN flow_source s USING (source_id)
                                                          WHERE r.origin = 'simulated' ORDER BY 1""")]

    deleted = _delete_simulated(conn)

    for (entity, resource), hours in sorted(stocks.items()):
        if hours and storage.refill_flow_id(conn, entity, resource) is not None:
            _fix_delivery_measurements(conn, entity, resource, hours)
        storage.rebuild_fill_tariffs(conn, entity, resource)
    derived["stocks"] = len(stocks)

    if window:
        start = min(a for a, _ in window)
        end = max(b for _, b in window) + HOUR
        conn.execute("DELETE FROM flow_source_value WHERE origin = 'computed' AND quality = 1 AND ts >= %s AND ts < %s", (start, end))      # estimations
        for code in manual_sources:                                                                      # relevés restants (réels) : répartition refaite
            sources.refresh_manual(conn, code)
        conn.execute("""DELETE FROM measurement m WHERE m.source_id IS NOT NULL AND m.ts >= %s AND m.ts < %s
                        AND NOT EXISTS (SELECT 1 FROM flow_source_value v WHERE v.source_id = m.source_id AND v.ts = m.ts AND v.quality < 2)""", (start, end))

    derived.update(
        tariffs_after=_count(conn, "tariff", "origin = 'delivery'"),
        computed_after=_count(conn, "measurement", "origin = 'computed' AND source_id IS NULL"),
        reference_after=_count(conn, "measurement", "source_id IS NOT NULL"),
        source_values_after=_count(conn, "flow_source_value"),
    )
    real_left = bool(_scalar(conn, "SELECT EXISTS (SELECT 1 FROM measurement WHERE origin <> 'simulated')"))
    if real_left:
        derived["alerts"] = "kept"
    else:
        for table in ("alert_notification", "alert", "flow_source_event"):       # la notification d'abord (clé étrangère)
            conn.execute(f"DELETE FROM {table}")
        derived["alerts"] = "deleted"
    derived.update({f"{t}_after": _count(conn, t) for t in DERIVED_TABLES})

    total = sum(deleted.values())
    changed = total > 0
    if apply and changed:
        audit.record(conn, None, "data.purge_simulated", project=project, target=("project", project, project_name), source="cli",
                     details={"count": total, "rows": deleted, "stocks": derived["stocks"], "alerts": derived["alerts"]})
    return {"deleted": deleted, "derived": derived}


# ----------------------------------------------------------------------------- point d'entrée
def purge(conn, *, apply: bool = False, project: str | None = None, project_name: str | None = None) -> dict:
    """Purge (ou simule la purge) des données simulées du projet vers lequel `conn` pointe (`search_path` déjà réglé ; connexion en autocommit).

    Retourne le rapport : `{"apply", "before": {table: {rows, first, last}}, "deleted", "derived", "unsigned_readings", "timezone", "aggregate"}`.
    Erreur de la base pendant la transaction : tout est annulé, `PurgeError` (rien n'a été supprimé).
    """
    before = count_simulated(conn)
    unsigned = _scalar(conn, "SELECT count(*) FROM flow_source_reading WHERE origin = 'simulated' AND created_by IS NULL")
    locked = False
    if apply:
        locked = bool(_scalar(conn, "SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)))
        if not locked:
            raise PurgeError("la simulation en continu tourne sur cette base (verrou pris par un autre processus) : l'arrêter d'abord "
                             "(serveur sans `--simulate`, FLOWMON_SIMULATION=off), sinon elle réécrirait aussitôt les lignes supprimées")
    try:
        try:
            with conn.transaction(force_rollback=not apply):
                result = _execute(conn, before, project, project_name, apply)
        except psycopg.Error as exc:
            detail = " ".join(str(exc).split())
            raise PurgeError(f"{'purge' if apply else 'purge à blanc'} annulée, rien n'a été modifié : {detail} "
                             "(blocs TimescaleDB compressés ? décompresser la période, puis relancer)") from None
        aggregate = None
        if apply:
            try:
                aggregate = refresh_daily_aggregate(conn)
            except psycopg.Error as exc:
                aggregate = ("ATTENTION : la purge est validée, mais l'agrégat journalier n'a pas pu être rafraîchi "
                             f"({' '.join(str(exc).split())}) ; relancer `flowmon purge-simulated --yes` pour le refaire")
    finally:
        if locked:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    return {"apply": apply, "before": before, **result, "unsigned_readings": unsigned, "timezone": _site_timezone(conn), "aggregate": aggregate}


# ----------------------------------------------------------------------------- affichage
def format_report(report: dict, project: str | None = None) -> list[str]:
    """Lignes de texte du compte rendu (identiques à blanc et en exécution, au vocabulaire près)."""
    apply, tz = report["apply"], report["timezone"]
    before, deleted, d = report["before"], report["deleted"], report["derived"]
    fmt = lambda ts: "-" if ts is None else ts.astimezone(tz).strftime("%Y-%m-%d %H:%M")      # noqa: E731
    total = sum(deleted.values())
    label = f" du projet '{project}'" if project else ""
    lines = [("Purge des données simulées" + label + (" : EXÉCUTÉE." if apply else " : À BLANC, rien n'a été supprimé (ajouter --yes pour exécuter)."))]
    lines.append(f"Lignes `origin = 'simulated'` {'supprimées' if apply else 'qui seraient supprimées'} (périodes en heure locale de l'usine, {tz.key}) :")
    width = max(len(t) for t in TABLES)
    for table in TABLES:
        info = before[table]
        period = f"du {fmt(info['first'])} au {fmt(info['last'])}" if info["rows"] else ""
        lines.append(f"  {table:<{width}}  {info['rows']:>9}  {period}".rstrip())
    lines.append(f"  {'total':<{width}}  {total:>9}")
    if total == 0:
        lines.append("Aucune ligne simulée : rien à supprimer (la configuration, les saisies et le journal d'audit ne sont jamais touchés).")
    else:
        lines.append("Dérivés remis en état :")
        lines.append(f"  tarifs de livraison (plein_*, achat_*) : {d['tariffs_before']} -> {d['tariffs_after']} ({d['stocks']} stock(s) recalculé(s))")
        lines.append(f"  mesures calculées des livraisons (origin = 'computed') : {d['computed_before']} -> {d['computed_after']}")
        lines.append(f"  valeurs de sources (estimations supprimées, relevés répartis refaits) : {d['source_values_before']} -> {d['source_values_after']} ; "
                     f"mesures de référence issues d'une source : {d['reference_before']} -> {d['reference_after']}")
        names = {"flow_source_event": "événements de sources (bascules, dérives)", "alert": "alertes", "alert_notification": "notifications d'alerte"}
        if d["alerts"] == "deleted":
            lines.append("  plus aucune mesure d'une autre origine dans le projet : " + ", ".join(
                f"{names[t]} {d[t + '_before']} -> {d[t + '_after']}" for t in DERIVED_TABLES))
        else:
            lines.append("  des mesures d'une autre origine restent dans le projet : LAISSÉS EN PLACE, À EXAMINER (ils peuvent venir de la simulation) : " + ", ".join(
                f"{names[t]} {d[t + '_after']}" for t in DERIVED_TABLES) + " (voir `flowmon alerts list --all`)")
    if report["unsigned_readings"]:
        lines.append(f"Avertissement : {report['unsigned_readings']} relevé(s) d'index marqué(s) `simulated` n'ont pas d'auteur. La migration 022 a repris ainsi tout relevé sans auteur "
                     "d'une base qui contient des mesures simulées : celui d'une personne dont le compte a été supprimé serait supprimé avec les autres.")
    if apply:
        lines.append(report["aggregate"] or "")
        lines.append("Journal d'audit : `data.purge_simulated` (source cli)." if total else "Rien n'a changé : pas d'entrée dans le journal d'audit.")
    return [line for line in lines if line]
