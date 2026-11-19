"""Cas d'usage de la démo VUS DEPUIS LA BASE (NOTES_K.md) : après 60 jours de simulation « jusqu'à maintenant » (18/11/2026 9 h 30), chaque scénario du
fichier de simulation laisse une trace précise en base et dans l'API (prix négatifs, heures sans prix, trous de données, stocks bas, relevé oublié...).

Exige une base de test (`TEST_DATABASE_URL`, base VIDÉE, nom finissant par `_test`).
"""
import datetime as dt
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
from fastapi.testclient import TestClient

from flowmon.api.app import create_app
from flowmon.auth.settings import AuthSettings
from flowmon.config import read_config
from flowmon.live import LiveSettings, LiveSimulator
from flowmon.loader import apply_config
from flowmon.simulator import load_sim_config

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
NOW = dt.datetime(2026, 11, 18, 9, 30, tzinfo=TZ)
GRID, FORMEUSE, CITERNE_OUT = "reseau_elec>tableau_elec:elec", "tableau_elec>formeuse:elec", "citerne_mazout>chaudiere:mazout"


def local(*a):
    return dt.datetime(*a, tzinfo=TZ)


@pytest.fixture(scope="module")
def conn():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    cfg = read_config(ROOT / "config" / "usine_demo.yaml")
    sim = load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("TRUNCATE storage_refill, storage_reading, flow_source_event, flow_source_reading, flow_source_value, flow_source, measurement, price_hourly, "
                  "sensor, conversion, tariff_period, tariff, flow, entity, zone, price_series, resource, site, config_load RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, cfg)
        LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, days=60, clock=lambda: NOW.astimezone(UTC))).tick(c)
        yield c


@pytest.fixture(scope="module")
def client(conn):
    logger = logging.getLogger("flowmon")              # create_app() configure ce journal (propagate=False) : on le remet en l'état pour les autres tests
    saved = (list(logger.handlers), logger.propagate, logger.level)
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False))) as c:
        yield c
    logger.handlers[:], logger.propagate, logger.level = saved


def one(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


@needs_db
def test_the_history_covers_sixty_days_up_to_the_last_finished_hour(conn):
    first, last = conn.execute("SELECT min(ts), max(ts) FROM measurement").fetchone()
    assert last == local(2026, 11, 18, 8).astimezone(UTC) and first <= local(2026, 9, 19, 14).astimezone(UTC)


@needs_db
def test_the_market_price_is_negative_on_the_sunny_sunday_and_peaks_on_the_peak_day(conn):
    negative = conn.execute("SELECT ts FROM price_hourly WHERE series_code = 'spot_be' AND price < 0 ORDER BY ts").fetchall()
    assert [r[0] for r in negative] == [local(2026, 11, 15, h).astimezone(UTC) for h in range(9, 17)]
    peak = conn.execute("""SELECT max(price) FROM price_hourly WHERE series_code = 'spot_be' AND ts >= %s AND ts < %s""",
                        (local(2026, 11, 12, 16).astimezone(UTC), local(2026, 11, 12, 21).astimezone(UTC))).fetchone()[0]
    others = one(conn, "SELECT max(price) FROM price_hourly WHERE series_code = 'spot_be' AND (ts < %s OR ts >= %s)",
                 local(2026, 11, 12, 16).astimezone(UTC), local(2026, 11, 12, 21).astimezone(UTC))
    assert peak > 0.3 and peak > others and peak > 3 * one(conn, "SELECT avg(price) FROM price_hourly WHERE series_code = 'spot_be'")


@needs_db
def test_six_hours_have_no_market_price_so_their_electricity_has_no_cost_never_zero(conn):
    begin, end = local(2026, 11, 10, 14).astimezone(UTC), local(2026, 11, 10, 20).astimezone(UTC)
    assert one(conn, "SELECT count(*) FROM price_hourly WHERE series_code = 'spot_be' AND ts >= %s AND ts < %s", begin, end) == 0
    assert one(conn, "SELECT count(*) FROM price_hourly WHERE series_code = 'spot_be' AND ts IN (%s, %s)", begin - dt.timedelta(hours=1), end) == 2
    rows = conn.execute("SELECT quantity, unit_price, cost FROM v_flow_cost WHERE flow_code = %s AND ts >= %s AND ts < %s", (GRID, begin, end)).fetchall()
    assert len(rows) == 6 and all(q > 0 and price is None and cost is None for q, price, cost in rows)
    edge = conn.execute("SELECT quantity, unit_price, cost FROM v_flow_cost WHERE flow_code = %s AND ts IN (%s, %s) ORDER BY ts",
                        (GRID, local(2026, 11, 15, 9).astimezone(UTC), local(2026, 11, 15, 16).astimezone(UTC))).fetchall()
    assert len(edge) == 2 and all(q > 0 and price < 0 and cost < 0 for q, price, cost in edge)       # prix du marché + marge du contrat < 0 : l'électricité « rapporte »
    midday = conn.execute("SELECT max(quantity) FROM v_flow_cost WHERE flow_code = %s AND ts >= %s AND ts < %s",
                          (GRID, local(2026, 11, 15, 10).astimezone(UTC), local(2026, 11, 15, 16).astimezone(UTC))).fetchone()[0]
    assert midday == 0                                                              # au milieu : le solaire couvre tout, le réseau ne fournit rien


@needs_db
def test_the_tariff_changes_on_the_first_of_november_and_the_history_keeps_its_old_price(conn):
    before = conn.execute("SELECT tariff_code, unit_price FROM v_flow_cost WHERE flow_code = %s AND ts = %s", (GRID, local(2026, 10, 30, 10).astimezone(UTC))).fetchone()
    after = conn.execute("SELECT tariff_code, unit_price FROM v_flow_cost WHERE flow_code = %s AND ts = %s", (GRID, local(2026, 11, 2, 10).astimezone(UTC))).fetchone()
    assert before[0] == "elec_2026" and float(before[1]) == pytest.approx(0.28)             # vendredi, heures pleines
    assert after[0] == "elec_dynamique_2026" and 0.02 < float(after[1]) < 0.6


@needs_db
def test_the_communication_gap_leaves_a_hole_in_the_flows_but_not_in_the_tracked_stocks(conn):
    begin, end = local(2026, 10, 23, 14).astimezone(UTC), local(2026, 10, 23, 18).astimezone(UTC)
    n = lambda flow: one(conn, "SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.ts >= %s AND m.ts < %s", flow, begin, end)
    assert n(GRID) == 0 and n(FORMEUSE) == 0                                          # ni capteurs ni mesures directes pendant 4 h
    assert n(CITERNE_OUT) == 4                                                        # la sortie qui sert à calculer le niveau de la citerne reste écrite
    assert n("compresseur>formeuse:air") == 4                                          # air : le ratio n'a plus d'entrée, l'estimation à débit fixe prend le relais
    assert one(conn, """SELECT s.code FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                        WHERE f.code = 'compresseur>formeuse:air' AND m.ts = %s""", begin) == "est_air_formeuse_fixe"
    assert one(conn, "SELECT count(*) FROM measurement WHERE ts >= %s AND ts < %s", begin - dt.timedelta(hours=1), begin) > 20       # juste avant : tout le monde répond


@needs_db
def test_the_present_instant_lags_behind_while_the_osmosis_flows_have_not_reported(conn, client):
    site = client.get("/api/v1/site").json()["measurements"]
    assert site["last"] == "2026-11-18T08:00:00+01:00" and site["current_hour"] == "2026-11-18T07:00:00+01:00"     # 8 h manque pour 2 flux : le diagramme reste à 7 h
    assert one(conn, "SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE m.ts = %s AND f.code IN ('tableau_elec>osmoseur:elec', 'osmoseur>egout:eau_sale')",
               local(2026, 11, 18, 8).astimezone(UTC)) == 0


@needs_db
def test_the_citerne_is_below_its_order_threshold_with_a_priced_history_and_one_pending_refill(conn):
    level = one(conn, "SELECT level FROM storage_reading WHERE entity_code = 'citerne_mazout' ORDER BY ts DESC LIMIT 1")
    assert level < 2500                                                                 # sous le seuil de commande : livraison en retard
    rows = conn.execute("SELECT ts, quantity, status, unit_price FROM storage_refill WHERE entity_code = 'citerne_mazout' ORDER BY ts").fetchall()
    assert [r[2] for r in rows].count("pending") == 1 and [r[2] for r in rows].count("priced") >= 4
    pending = next(r for r in rows if r[2] == "pending")
    assert pending[0] == local(2026, 11, 13, 8).astimezone(UTC) and pending[3] is None
    assert 2200 < pending[1] < 2800                                                    # plein PARTIEL : 46 % de la capacité (5 000 L)


@needs_db
def test_the_silo_nearly_ran_dry_during_the_late_delivery_and_an_emergency_truck_came_early(conn):
    low = one(conn, "SELECT min(level) FROM storage_reading WHERE entity_code = 'silo_pse_brut' AND ts >= %s AND ts < %s",
              local(2026, 10, 30).astimezone(UTC), local(2026, 11, 2).astimezone(UTC))
    assert low < 1500
    truck = one(conn, "SELECT ts FROM storage_refill WHERE entity_code = 'silo_pse_brut' AND ts >= %s AND ts < %s ORDER BY ts LIMIT 1",
                local(2026, 10, 30).astimezone(UTC), local(2026, 11, 2).astimezone(UTC))
    assert truck.astimezone(TZ).hour != 14                                              # hors horaire normal (14 h) : livraison d'urgence
    assert one(conn, "SELECT count(*) FROM storage_refill WHERE entity_code = 'silo_pse_brut' AND status = 'pending'") == 3          # 3 pleins récents à chiffrer


@needs_db
def test_level_versus_flowmeter_warns_on_the_tank_and_is_fine_on_the_silo(client):
    tank = client.get("/api/v1/storage/citerne_mazout/consistency?from=2026-10-19&to=2026-11-18").json()
    silo = client.get("/api/v1/storage/silo_pse_brut/consistency?from=2026-10-19&to=2026-11-18").json()
    assert tank["status"] == "warning" and 3 < abs(tank["difference_pct"]) <= 8
    assert silo["status"] == "ok" and abs(silo["difference_pct"]) < 3


@needs_db
def test_the_forgotten_monday_reading_leaves_the_manual_source_in_fallback_since_the_9th(conn):
    times = [r[0].astimezone(TZ) for r in conn.execute("""SELECT r.ts FROM flow_source_reading r JOIN flow_source s USING (source_id)
                                                           WHERE s.code = 'rel_eau_ville_index' ORDER BY r.ts""")]
    assert local(2026, 11, 9, 8) in times and local(2026, 11, 16, 8) not in times and times[-1] == local(2026, 11, 9, 8)
    event = conn.execute("""SELECT e.started_at, e.ended_at, e.detail->>'fallback_to' FROM flow_source_event e JOIN flow_source s USING (source_id)
                            WHERE s.code = 'rel_eau_ville_index' AND e.kind = 'fallback' ORDER BY e.started_at DESC LIMIT 1""").fetchone()
    assert event[0] == local(2026, 11, 9, 8).astimezone(UTC) and event[1] is None and event[2] == "est_eau_ville_fixe"


@needs_db
def test_the_late_sensor_has_no_value_before_its_installation_and_the_faulty_one_never_has_any(conn):
    first = one(conn, "SELECT min(v.ts) FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_air_premousseur'")
    assert first == local(2026, 10, 28, 0).astimezone(UTC)
    assert one(conn, "SELECT count(*) FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_circuit_aller'") == 0
    before = one(conn, """SELECT s.code FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                          WHERE f.code = 'compresseur>premousseur:air' AND m.ts = %s""", local(2026, 10, 20, 10).astimezone(UTC))
    after = one(conn, """SELECT s.code FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                         WHERE f.code = 'compresseur>premousseur:air' AND m.ts = %s""", local(2026, 11, 3, 10).astimezone(UTC))
    assert before == "est_air_premousseur_ratio" and after == "cpt_air_premousseur"      # 100 % estimé avant la pose, mesuré après


@needs_db
def test_the_incidents_show_in_the_stored_measurements(conn):
    def total(flow, begin, end):
        return one(conn, "SELECT coalesce(sum(m.quantity), 0) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.ts >= %s AND m.ts < %s",
                   flow, begin.astimezone(UTC), end.astimezone(UTC))
    assert total("silo_pse>formeuse:polystyrene_preexpanse", local(2026, 11, 6, 8), local(2026, 11, 6, 18)) == 0           # panne de la formeuse
    assert total("compresseur>fuites_air:air", local(2026, 11, 14), local(2026, 11, 14, 4)) > 4 * 70                         # grosse fuite d'air la nuit
    assert total("compresseur>fuites_air:air", local(2026, 11, 16), local(2026, 11, 16, 4)) < 4 * 50                         # réparée
    for air in ("compresseur>fuites_air:air", "compresseur>premousseur:air"):
        assert total(air, local(2026, 11, 7, 14), local(2026, 11, 8, 18)) == 0                                              # compresseur en maintenance
    assert total("compresseur>formeuse:air", local(2026, 11, 7, 14), local(2026, 11, 8, 18)) < 100                          # (l'estimation par ratio garde un peu d'air : formeuse au repos)


@needs_db
def test_replaying_the_simulation_over_the_same_days_does_not_duplicate_the_drift_history(conn):
    """Le rejeu en ligne de commande reconstruit l'historique des dérives (capteur d'eau douce encrassé puis recalibré) sans le dédoubler."""
    from flowmon.cli import main
    sql = """SELECT s.code, e.started_at, e.ended_at FROM flow_source_event e JOIN flow_source s USING (source_id)
             WHERE e.kind = 'drift' AND s.code = 'est_eau_douce_ratio'"""
    args = ["--database-url", URL, "simulate", "--start", "2026-11-02", "--end", "2026-11-18"]
    assert main(args) == 0
    first = conn.execute(sql).fetchall()
    assert len(first) == 1 and first[0][1] == local(2026, 11, 5, 8).astimezone(UTC) and first[0][2] == local(2026, 11, 14, 9).astimezone(UTC)
    assert main(args) == 0 and main(args) == 0
    assert conn.execute(sql).fetchall() == first
