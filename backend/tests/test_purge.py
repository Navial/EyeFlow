"""Purge des données simulées : `flowmon purge-simulated` (NOTES_O.md §11.2) sur une VRAIE base de test (TEST_DATABASE_URL, base VIDÉE, nom en `_test`).

Les données simulées sont fabriquées avec les fonctions `write_*` du simulateur sur 14 jours (jamais le simulateur complet), plus quelques lignes écrites à la main
(livraison, jauge, plein, alertes) ; les lignes « réelles » (saisies par des personnes ou venues d'un capteur) sont ajoutées à part, pour les tests qui en ont besoin.
"""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest

from flowmon import audit, cli, projects, purge, storage
from flowmon.auth.store import create_user
from flowmon.config import read_config
from flowmon.live import LOCK_KEY, refresh_value_sources
from flowmon.loader import apply_config, apply_migrations
from flowmon.simulator import (generate, generate_prices, generate_sensor_values, load_sim_config, split_series, write_manual_readings, write_measurements,
                               write_prices, write_source_values)
from flowmon.tank_sim import advance_tanks

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
HOUR = dt.timedelta(hours=1)
START = dt.datetime(2026, 9, 7, tzinfo=TZ).astimezone(UTC)           # un lundi : le compteur manuel est relevé le lundi à 8 h
END = START + dt.timedelta(days=14)
NOW = dt.datetime(2027, 1, 1, tzinfo=UTC)
SALT, MAZOUT, SILO = "stock_sel", "citerne_mazout", "silo_pse_brut"
TABLES = ("audit_log alert_notification alert alert_rule site_hours site_closure flow_source_event flow_source_reading flow_source_value flow_source "
          "storage_delivery storage_gauge storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity "
          "zone price_series resource site config_load app_session app_user")
DATA_TABLES = purge.TABLES
COUNTED = (*DATA_TABLES, "tariff", "flow", "entity", "flow_source", "sensor", "site_hours", "alert_rule", "measurement_correction", "alert", "alert_notification",
           "flow_source_event", "audit_log")


def at(*args):
    return dt.datetime(*args, tzinfo=TZ).astimezone(UTC)


# ============================================================================ données
@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture
def conn(cfg):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        for (schema,) in c.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
            c.execute(f'DROP SCHEMA "{schema}" CASCADE')
        c.execute("DELETE FROM project")
        c.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, cfg)
        yield c
        for (schema,) in c.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
            c.execute(f'DROP SCHEMA "{schema}" CASCADE')                 # ne laisse pas l'usine de test aux tests suivants
        c.execute("DELETE FROM project")


def flow_id(conn, code):
    return conn.execute("SELECT flow_id FROM flow WHERE code = %s", (code,)).fetchone()[0]


def source_id(conn, code):
    return conn.execute("SELECT source_id FROM flow_source WHERE code = %s", (code,)).fetchone()[0]


def simulate(conn, cfg, sim):
    """14 jours simulés : mesures directes (flux calculés), prix, valeurs des capteurs, relevés d'index, sources résolues, stocks (opérateur de sel, niveaux), puis
    quelques lignes simulées écrites à la main (livraison et jauge de sel, plein de mazout chiffré) et des alertes / événements / une notification."""
    ts, series = generate(cfg, sim, START, END)
    prices = generate_prices(cfg, sim, START, END)[1]
    direct, truth = split_series(cfg, series)
    write_measurements(conn, ts, direct)
    write_prices(conn, ts, prices)
    write_source_values(conn, ts, generate_sensor_values(cfg, sim, ts, truth))
    readings = write_manual_readings(conn, cfg, sim, ts[0], END)
    with conn.transaction():
        refresh_value_sources(conn, ts[0], END, NOW, readings)
        advance_tanks(conn, cfg, sim)
    storage.add_delivery(conn, SALT, "sel", at(2026, 9, 10, 10, 5), 500, 0.31, origin="simulated", now=NOW)
    storage.add_gauge(conn, SALT, "sel", at(2026, 9, 12, 8), 300, origin="simulated", now=NOW)
    # un plein de mazout détecté dans des relevés simulés, chiffré par l'historique fictif
    later = at(2026, 10, 5)
    for i, level in enumerate((3000, 3000, 8000, 8000, 8000)):
        conn.execute("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, 'mazout', %s, %s, 'simulated')",
                     (MAZOUT, later + i * HOUR, level))
    refills = storage.detect_refills(conn, MAZOUT, "mazout")
    conn.execute("UPDATE storage_refill SET status = 'priced', unit_price = 0.95, priced_at = now(), origin = 'simulated' WHERE refill_id = ANY(%s)", (refills,))
    storage.rebuild_fill_tariffs(conn, MAZOUT, "mazout")
    user = create_user(conn, email="purge-viewer@example.test", password="purge-password-1", display_name="Purge", role="viewer", status="active")
    alert = conn.execute("""INSERT INTO alert (rule, severity, flow_id, started_at, last_seen_at, dedupe_key) VALUES ('no_data', 'warning', %s, %s, %s, 'purge-test')
                            RETURNING alert_id""", (flow_id(conn, "stock_sel>adoucisseur:sel"), START, END)).fetchone()[0]
    code = next(p["code"] for p in projects.list_projects(conn) if p["is_default"])
    recipient = conn.execute("INSERT INTO alert_recipient (project, user_id) VALUES (%s, %s) RETURNING recipient_id", (code, user["id"])).fetchone()[0]
    conn.execute("INSERT INTO alert_notification (alert_id, recipient_id, status) VALUES (%s, %s, 'skipped')", (alert, recipient))
    conn.execute("""INSERT INTO flow_source_event (flow_id, source_id, kind, started_at) VALUES (%s, %s, 'fallback', %s)""",
                 (flow_id(conn, "stock_sel>adoucisseur:sel"), source_id(conn, "cpt_sel_adoucisseur"), START))


def add_real(conn):
    """Ce que le simulateur n'a pas écrit et que la purge doit laisser : une mesure de capteur, une correction manuelle d'une heure simulée, un relevé d'index saisi,
    des prix saisis (`manual` et `api`), une livraison et une jauge saisies (dans la MÊME heure qu'une livraison simulée), un plein détecté sur des relevés réels et chiffré
    par une personne."""
    f = flow_id(conn, "tableau_elec>formeuse:elec")
    conn.execute("INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, 42, 'sensor')", (START - dt.timedelta(days=5), f))
    corrected = flow_id(conn, "stock_sel>adoucisseur:sel")
    hour = at(2026, 9, 9, 6)
    assert conn.execute("UPDATE measurement SET origin = 'manual', source_id = NULL, quality = 0, quantity = 7 WHERE flow_id = %s AND ts = %s", (corrected, hour)).rowcount == 1
    conn.execute("INSERT INTO flow_source_reading (source_id, ts, index_value, origin) VALUES (%s, %s, 18000, 'manual')", (source_id(conn, "rel_eau_ville_index"), START - dt.timedelta(days=30)))
    conn.execute("INSERT INTO price_hourly (series_code, ts, price, origin) VALUES ('spot_be', %s, 0.2, 'manual'), ('spot_be', %s, 0.3, 'api')",
                 (START - dt.timedelta(days=3), START - dt.timedelta(days=2)))
    storage.add_delivery(conn, SALT, "sel", at(2026, 9, 10, 10, 40), 200, 0.4, now=NOW)
    storage.add_gauge(conn, SALT, "sel", at(2026, 9, 13, 8), 280, now=NOW)
    base = at(2026, 10, 20)
    for i, level in enumerate((2000, 2000, 7000, 7000, 7000, 7000)):
        conn.execute("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, 'polystyrene', %s, %s, 'sensor')", (SILO, base + i * HOUR, level))
    (refill,) = storage.detect_refills(conn, SILO, "polystyrene")
    storage.price_refill(conn, refill, 1.7)


def count(conn, table, where="TRUE"):
    return conn.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchone()[0]


def snapshot(conn):
    return {t: count(conn, t) for t in COUNTED}


def simulated_left(conn):
    return {t: count(conn, t, "origin = 'simulated'") for t in DATA_TABLES}


# ============================================================================ à blanc
def test_the_dry_run_counts_exactly_what_a_real_run_deletes_and_changes_nothing(conn, cfg, sim):
    simulate(conn, cfg, sim)
    add_real(conn)
    before = snapshot(conn)
    sim_rows = simulated_left(conn)
    assert all(n > 0 for n in sim_rows.values()), sim_rows
    tariffs = conn.execute("SELECT code, valid_from, valid_to FROM tariff ORDER BY code").fetchall()
    report = purge.purge(conn)
    assert report["apply"] is False and report["aggregate"] is None
    assert {t: report["deleted"][t] for t in DATA_TABLES} == sim_rows and {t: report["before"][t]["rows"] for t in DATA_TABLES} == sim_rows
    assert snapshot(conn) == before and simulated_left(conn) == sim_rows                       # ni lignes, ni journal d'audit
    assert conn.execute("SELECT code, valid_from, valid_to FROM tariff ORDER BY code").fetchall() == tariffs
    text = "\n".join(purge.format_report(report, "demo"))
    assert "À BLANC" in text and "--yes" in text and all(t in text for t in DATA_TABLES)
    real = purge.purge(conn, apply=True)                                                       # la vraie exécution supprime exactement ce qu'annonçait le blanc
    assert real["deleted"] == report["deleted"]


# ============================================================================ exécution
def test_yes_deletes_only_the_simulated_lines_and_keeps_everything_a_person_or_a_sensor_wrote(conn, cfg, sim):
    simulate(conn, cfg, sim)
    add_real(conn)
    config_before = {t: count(conn, t) for t in ("flow", "entity", "flow_source", "sensor", "site_hours", "alert_rule", "measurement_correction")}
    users_before = count(conn, "app_user")
    keep = {
        "storage_reading": count(conn, "storage_reading", "origin <> 'simulated'"), "storage_delivery": count(conn, "storage_delivery", "origin <> 'simulated'"),
        "storage_gauge": count(conn, "storage_gauge", "origin <> 'simulated'"), "storage_refill": count(conn, "storage_refill", "origin <> 'simulated'"),
        "flow_source_reading": count(conn, "flow_source_reading", "origin <> 'simulated'"), "price_hourly": count(conn, "price_hourly", "origin <> 'simulated'"),
    }
    assert keep == {"storage_reading": 6, "storage_delivery": 1, "storage_gauge": 1, "storage_refill": 1, "flow_source_reading": 1, "price_hourly": 2}
    report = purge.purge(conn, apply=True, project="demo", project_name="Démo")
    assert report["apply"] is True and sum(report["deleted"].values()) > 0 and report["aggregate"]
    assert simulated_left(conn) == {t: 0 for t in DATA_TABLES}
    for table, n in keep.items():
        assert count(conn, table) == n, table
    assert {t: count(conn, t) for t in config_before} == config_before and count(conn, "app_user") == users_before        # configuration et comptes
    # mesures : la mesure du capteur, la correction manuelle, la livraison saisie (computed) et le plein détecté sur des relevés réels
    left = dict(conn.execute("SELECT origin, count(*) FROM measurement GROUP BY origin").fetchall())
    assert set(left) <= {"sensor", "manual", "computed"} and left["sensor"] == 1 and left["manual"] == 1
    assert conn.execute("SELECT quantity FROM measurement WHERE origin = 'manual'").fetchone()[0] == 7
    # plus aucune valeur issue des sources (estimations, relevés répartis, références) : tout venait du simulé
    assert count(conn, "flow_source_value") == 0 and count(conn, "measurement", "source_id IS NOT NULL") == 0


def test_delivery_tariffs_and_computed_measurements_are_rebuilt_from_what_is_left(conn, cfg, sim):
    simulate(conn, cfg, sim)
    add_real(conn)
    assert count(conn, "tariff", "origin = 'delivery'") >= 6
    manual = conn.execute("SELECT delivery_id FROM storage_delivery WHERE origin = 'manual'").fetchone()[0]
    refill = conn.execute("SELECT refill_id FROM storage_refill WHERE origin = 'detected'").fetchone()[0]
    delivery_flow = storage.refill_flow_id(conn, SALT, "sel")
    hour = at(2026, 9, 10, 10)
    assert conn.execute("SELECT quantity FROM measurement WHERE flow_id = %s AND ts = %s", (delivery_flow, hour)).fetchone()[0] == 700      # 500 simulés + 200 saisis, même heure
    purge.purge(conn, apply=True)
    codes = {r[0] for r in conn.execute("SELECT code FROM tariff WHERE origin = 'delivery'")}
    assert codes == {f"plein_d{manual}", f"achat_d{manual}", f"plein_{refill}", f"achat_{refill}"}
    assert float(conn.execute("SELECT p.unit_price FROM tariff t JOIN tariff_period p USING (tariff_id) WHERE t.code = %s", (f"achat_d{manual}",)).fetchone()[0]) == pytest.approx(0.4)
    assert conn.execute("SELECT quantity FROM measurement WHERE flow_id = %s AND ts = %s AND origin = 'computed'", (delivery_flow, hour)).fetchone()[0] == 200
    code_of = lambda fid: conn.execute("SELECT code FROM flow WHERE flow_id = %s", (fid,)).fetchone()[0]      # noqa: E731
    computed = dict(conn.execute("SELECT f.code, count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE m.origin = 'computed' GROUP BY f.code").fetchall())
    assert computed == {code_of(delivery_flow): 1, code_of(storage.refill_flow_id(conn, SILO, "polystyrene")): 1}     # la livraison saisie et le plein réel, une heure chacun
    assert count(conn, "tariff", "code LIKE 'plein\\_%%' AND entity_code = 'citerne_mazout'") == 0        # le plein de mazout simulé n'a laissé aucun tarif


def test_alerts_and_events_are_kept_and_listed_while_real_measurements_remain(conn, cfg, sim):
    simulate(conn, cfg, sim)
    add_real(conn)
    kept = {t: count(conn, t) for t in ("alert", "alert_notification", "flow_source_event")}
    assert all(n > 0 for n in kept.values())
    report = purge.purge(conn, apply=True)
    assert report["derived"]["alerts"] == "kept"
    assert count(conn, "alert") == kept["alert"] and count(conn, "alert_notification") == kept["alert_notification"]
    assert count(conn, "flow_source_event") <= kept["flow_source_event"]                                  # l'événement de bascule est recalculé par le résolveur, jamais supprimé en bloc
    text = "\n".join(purge.format_report(report, "demo"))
    assert "À EXAMINER" in text and "alerts list --all" in text


def test_alerts_and_events_are_deleted_when_nothing_real_is_left(conn, cfg, sim):
    simulate(conn, cfg, sim)
    conn.execute("INSERT INTO price_hourly (series_code, ts, price, origin) VALUES ('spot_be', %s, 0.2, 'manual')", (START - dt.timedelta(days=3),))          # une saisie ne compte pas
    assert all(count(conn, t) > 0 for t in ("alert", "alert_notification", "flow_source_event"))
    report = purge.purge(conn, apply=True)
    assert report["derived"]["alerts"] == "deleted"
    assert all(count(conn, t) == 0 for t in ("alert", "alert_notification", "flow_source_event", "measurement", "flow_source_value"))
    assert count(conn, "price_hourly") == 1
    assert count(conn, "tariff", "origin = 'delivery'") == 0
    text = "\n".join(purge.format_report(report, "demo"))
    assert "À EXAMINER" not in text and "plus aucune mesure d'une autre origine" in text


# ============================================================================ audit
def test_the_run_is_audited_in_the_same_transaction_without_actor_and_a_dry_run_is_not(conn, cfg, sim):
    simulate(conn, cfg, sim)
    purge.purge(conn, project="demo", project_name="Démo")
    assert count(conn, "audit_log") == 0
    report = purge.purge(conn, apply=True, project="demo", project_name="Démo")
    (row,) = conn.execute("SELECT actor_id, actor_email, source, category, action, project_code, target_type, target_code, target_label, details, ip FROM audit_log").fetchall()
    assert row[:4] == (None, None, "cli", "data") and row[4:9] == ("data.purge_simulated", "demo", "project", "demo", "Démo") and row[10] is None
    details = row[9]
    assert details["count"] == sum(report["deleted"].values()) and details["rows"] == report["deleted"] and details["alerts"] == "deleted"
    assert not any(w in str(details).lower() for w in audit.FORBIDDEN_KEY_WORDS)


def test_a_failure_rolls_everything_back_including_the_audit_entry(conn, cfg, sim, monkeypatch):
    simulate(conn, cfg, sim)
    before = snapshot(conn)

    def boom(*a, **k):                                     # après les suppressions : tout doit être annulé
        raise psycopg.errors.InternalError("bloc compressé (simulé)")
    monkeypatch.setattr(purge.storage, "rebuild_fill_tariffs", boom)
    with pytest.raises(purge.PurgeError, match="rien n'a été modifié.*bloc compressé"):
        purge.purge(conn, apply=True, project="demo")
    assert snapshot(conn) == before


# ============================================================================ deuxième exécution, indicateur « Données simulées »
def test_a_second_run_finds_nothing_and_the_simulated_flag_falls_to_false(conn, cfg, sim):
    simulate(conn, cfg, sim)
    flagged = lambda: bool(conn.execute("SELECT " + " OR ".join(f"EXISTS (SELECT 1 FROM {t} WHERE origin = 'simulated')" for t in DATA_TABLES)).fetchone()[0])      # noqa: E731
    assert flagged() is True
    purge.purge(conn, apply=True, project="demo")
    assert flagged() is False
    from flowmon.api import routes_edit
    if hasattr(routes_edit, "has_simulated_data"):                                                           # la requête de GET /site/settings
        with psycopg.connect(URL, autocommit=True, row_factory=psycopg.rows.dict_row) as c:
            assert routes_edit.has_simulated_data(c) is False
    mark = count(conn, "audit_log")
    again = purge.purge(conn, apply=True, project="demo")
    assert sum(again["deleted"].values()) == 0 and again["derived"] == {} and again["aggregate"]
    assert count(conn, "audit_log") == mark                                                                  # rien n'a changé : rien à journaliser
    assert "rien à supprimer" in "\n".join(purge.format_report(again, "demo"))


def test_nothing_simulated_means_nothing_touched_even_alerts(conn, cfg):
    conn.execute("INSERT INTO alert (rule, severity, started_at, last_seen_at, dedupe_key) VALUES ('no_data', 'info', %s, %s, 'k')", (START, END))
    report = purge.purge(conn, apply=True, project="demo")
    assert sum(report["deleted"].values()) == 0 and count(conn, "alert") == 1


# ============================================================================ avertissement sur les relevés sans auteur
def test_the_warning_counts_simulated_readings_without_an_author(conn, cfg, sim):
    simulate(conn, cfg, sim)
    n = count(conn, "flow_source_reading", "origin = 'simulated' AND created_by IS NULL")
    assert n >= 2
    report = purge.purge(conn)
    assert report["unsigned_readings"] == n
    assert f"{n} relevé(s) d'index" in "\n".join(purge.format_report(report, "demo"))


# ============================================================================ verrou de la simulation en continu
def test_an_apply_is_refused_while_the_live_simulation_holds_its_lock_but_a_dry_run_is_not(conn, cfg, sim):
    simulate(conn, cfg, sim)
    before = snapshot(conn)
    with psycopg.connect(URL, autocommit=True) as other:
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
        assert purge.purge(conn)["apply"] is False
        with pytest.raises(purge.PurgeError, match="simulation en continu"):
            purge.purge(conn, apply=True)
        assert snapshot(conn) == before
    assert purge.purge(conn, apply=True)["apply"] is True                                                    # le verrou libéré : la purge passe, et ne garde pas le sien
    with psycopg.connect(URL, autocommit=True) as other:
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]


# ============================================================================ migration 022 absente
def test_a_missing_origin_column_is_a_clear_error(conn):
    conn.execute("ALTER TABLE flow_source_reading DROP COLUMN origin")
    try:
        with pytest.raises(purge.PurgeError, match="flow_source_reading.*migration 022"):
            purge.purge(conn)
    finally:
        conn.execute("ALTER TABLE flow_source_reading ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'manual' CHECK (origin IN ('manual', 'simulated'))")


# ============================================================================ commande et projets
def run_cli(*args):
    return cli.main(["--database-url", URL, *args])


def test_the_command_is_a_dry_run_unless_yes_is_given(conn, cfg, sim, capsys):
    simulate(conn, cfg, sim)
    before = snapshot(conn)
    assert run_cli("purge-simulated") == 0
    out = capsys.readouterr().out
    assert "À BLANC" in out and "measurement" in out and snapshot(conn) == before
    assert run_cli("purge-simulated", "--yes") == 0
    out = capsys.readouterr().out
    assert "EXÉCUTÉE" in out and "data.purge_simulated" in out and simulated_left(conn) == {t: 0 for t in DATA_TABLES}
    assert conn.execute("SELECT project_code FROM audit_log WHERE action = 'data.purge_simulated'").fetchone()[0] == cfg["site"]["code"]


def test_an_unknown_project_is_a_clear_error_and_nothing_is_deleted(conn, cfg, sim, capsys):
    simulate(conn, cfg, sim)
    before = snapshot(conn)
    assert run_cli("purge-simulated", "--project", "nexiste_pas", "--yes") == 1
    assert "projet inconnu : 'nexiste_pas'" in capsys.readouterr().err
    assert snapshot(conn) == before


def test_a_project_is_purged_alone_and_the_default_project_is_left_alone(conn, cfg, sim, capsys):
    simulate(conn, cfg, sim)
    projects.ensure_default_project(conn)
    projects.create_schema(conn, "autre", "Europe/Brussels")
    conn.execute("INSERT INTO project (code, name, schema_name, config_file) VALUES ('autre', 'Autre usine', 'p_autre', NULL)")
    with projects.use_schema(conn, "p_autre"):
        conn.execute("INSERT INTO site (code, name, timezone, currency) VALUES ('autre', 'Autre usine', 'Europe/Brussels', 'EUR')")
        conn.execute("INSERT INTO resource (code, name, unit, color) VALUES ('elec', 'Elec', 'kWh', '#ffcc00')")
        conn.execute("INSERT INTO price_series (series_code, name, resource_code) VALUES ('s', 'S', 'elec')")
        conn.execute("INSERT INTO price_hourly (series_code, ts, price, origin) VALUES ('s', %s, 0.1, 'simulated'), ('s', %s, 0.2, 'manual')", (START, START + HOUR))
    default_before = snapshot(conn)
    assert run_cli("purge-simulated", "--project", "autre") == 0
    assert "À BLANC" in capsys.readouterr().out
    assert run_cli("purge-simulated", "--project", "autre", "--yes") == 0
    out = capsys.readouterr().out
    assert "projet 'autre'" in out and "price_hourly" in out
    with projects.use_schema(conn, "p_autre"):
        assert [float(p) for (p,) in conn.execute("SELECT price FROM price_hourly")] == [0.2]
        assert count(conn, "price_hourly") == 1 and count(conn, "price_hourly", "origin = 'simulated'") == 0
    after = snapshot(conn)
    assert {k: v for k, v in after.items() if k != "audit_log"} == {k: v for k, v in default_before.items() if k != "audit_log"}     # le projet par défaut n'a pas bougé
    assert conn.execute("SELECT project_code, target_label FROM audit_log WHERE action = 'data.purge_simulated'").fetchall() == [("autre", "Autre usine")]
