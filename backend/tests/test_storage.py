"""Stocks livrés (citerne de mazout, silo de billes brutes) : niveau relevé, détection des pleins, prix (coût moyen pondéré) et cohérence niveau / débit.

La partie « pure » (simulation du niveau) ne demande pas de base ; le reste utilise TEST_DATABASE_URL (la base est vidée,
son nom doit finir par `_test`, comme dans test_api.py).
"""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest

from flowmon import storage
from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations
from flowmon.simulator import generate, load_sim_config, write_measurements
from flowmon.tank_sim import DEFAULT_TANK, advance_tanks, history_price, reading_noise, simulate_levels, tank_params

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
HOUR = dt.timedelta(hours=1)
TANK = "citerne_mazout"
SILO = "silo_pse_brut"                  # second stock livré (autre ressource : kg de polystyrène)
INTERNAL_SILO = "silo_pse"              # rempli par le prémousseur : jamais de plein
START = dt.datetime(2026, 9, 1, tzinfo=TZ).astimezone(UTC)           # mardi 1er septembre, minuit local


def params(**override):
    return {**DEFAULT_TANK, **override}


def hours_of(start, n, measured):
    return [(start + i * HOUR, measured) for i in range(n)]


# =============================================================================== simulation du niveau (pure)
def test_the_level_follows_the_consumption_and_a_truck_refills_it_below_the_threshold_on_a_weekday_at_the_set_hour():
    p = params(meter_bias=0.0)
    levels = simulate_levels(seed=1, entity=TANK, params=p, capacity=10000, tz=TZ, level=2600, hours=hours_of(START, 24, 50.0))
    by_local_hour = {ts.astimezone(TZ).hour: lv for ts, lv in levels}
    assert by_local_hour[7] == pytest.approx(2600 - 8 * 50)                       # 0 h à 7 h : 8 heures de consommation
    assert by_local_hour[8] > 6000                                                # 8 h, mardi, sous 2 500 : le camion est passé
    assert by_local_hour[9] == pytest.approx(by_local_hour[8] - 50)
    assert 0.62 * 10000 - 50 <= by_local_hour[8] <= 0.80 * 10000 + 1              # niveau visé : fraction aléatoire de la capacité


def test_no_routine_delivery_on_a_weekend_or_above_the_threshold_but_an_emergency_one_always_happens():
    saturday = dt.datetime(2026, 9, 5, tzinfo=TZ).astimezone(UTC)
    p = params(meter_bias=0.0)
    low = simulate_levels(seed=1, entity=TANK, params=p, capacity=10000, tz=TZ, level=2400, hours=hours_of(saturday, 24, 10.0))
    assert max(lv for _, lv in low) <= 2400                                      # samedi : rien ne rentre
    high = simulate_levels(seed=1, entity=TANK, params=p, capacity=10000, tz=TZ, level=4000, hours=hours_of(START, 24, 10.0))
    assert max(lv for _, lv in high) <= 4000                                     # au-dessus du seuil : rien ne rentre
    empty = simulate_levels(seed=1, entity=TANK, params=p, capacity=10000, tz=TZ, level=520, hours=hours_of(saturday, 3, 100.0))
    assert empty[0][1] > 5000                                                    # moins de 5 % : livraison d'urgence, même le samedi


def test_the_meter_reads_low_so_the_tank_empties_a_little_faster_than_the_flow_meter_says():
    levels = simulate_levels(seed=1, entity=TANK, params=params(meter_bias=0.02), capacity=10000, tz=TZ, level=5000,
                             hours=hours_of(START, 4, 100.0))
    assert levels[-1][1] == pytest.approx(5000 - 4 * 102)


def test_resuming_from_a_reading_gives_the_same_levels_as_one_long_run():
    p = params()
    hours = [(START + i * HOUR, 20.0 + (i % 7)) for i in range(24 * 12)]
    whole = simulate_levels(seed=7, entity=TANK, params=p, capacity=10000, tz=TZ, level=5000, hours=hours)
    first = simulate_levels(seed=7, entity=TANK, params=p, capacity=10000, tz=TZ, level=5000, hours=hours[:100])
    ts, level = first[-1]
    noisy = round(level + reading_noise(7, TANK, ts, 10000, p), 3)                # ce qu'on relit en base
    second = simulate_levels(seed=7, entity=TANK, params=p, capacity=10000, tz=TZ,
                             level=noisy - reading_noise(7, TANK, ts, 10000, p), hours=hours[100:])
    assert [lv for _, lv in first + second] == pytest.approx([lv for _, lv in whole], abs=0.01)


def test_history_prices_are_deterministic_plausible_and_dearer_in_winter():
    p = params()
    jan, jul = dt.datetime(2026, 1, 15, 8, tzinfo=UTC), dt.datetime(2026, 7, 15, 8, tzinfo=UTC)
    assert history_price(1, TANK, jan, p) == history_price(1, TANK, jan, p)
    assert 0.6 < history_price(1, TANK, jul, p) < 1.2
    assert sum(history_price(s, TANK, jan, p) for s in range(40)) > sum(history_price(s, TANK, jul, p) for s in range(40))


def test_simulation_parameters_are_validated():
    assert tank_params({"tanks": {}}, TANK) is None
    with pytest.raises(ValueError):
        tank_params({"tanks": {TANK: {"refill_fraction": [0.9, 0.5]}}}, TANK)


# =============================================================================== base de données
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
TABLES = ("storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone "
          "price_series resource site config_load app_session app_user")


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture
def conn(cfg, sim):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        c.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, cfg)
        yield c


def fill(conn, cfg, sim, days, start=START, stock=TANK):
    ts, series = generate(cfg, sim, start, start + dt.timedelta(days=days))
    write_measurements(conn, ts, series)
    with conn.transaction():
        return advance_tanks(conn, cfg, sim)[stock]


def refills(conn, stock=TANK):
    return conn.execute("""SELECT refill_id, ts, quantity, hours, level_before, status, unit_price::float, origin
                           FROM storage_refill WHERE entity_code = %s ORDER BY ts""", (stock,)).fetchall()


def all_pending(conn):
    """Tous les pleins de tous les stocks à chiffrer, tarifs dérivés effacés (les tests chiffrent ensuite à la main)."""
    conn.execute("UPDATE storage_refill SET status = 'pending', unit_price = NULL")
    with conn.transaction():
        for stock, resource in ((TANK, "mazout"), (SILO, "polystyrene")):
            storage.rebuild_fill_tariffs(conn, stock, resource)


@needs_db
def test_readings_and_refills_are_produced_then_the_oldest_are_priced_as_history_and_the_recent_ones_wait(conn, cfg, sim):
    report = fill(conn, cfg, sim, 40)
    assert report["readings"] == 40 * 24 and len(report["refills"]) >= 3
    rows = refills(conn)
    assert [r[0] for r in rows] == report["refills"]
    limit = START + dt.timedelta(days=40) - dt.timedelta(days=14)
    for r in rows:
        assert r[7] == "simulated" and r[3] == 1                                  # une livraison = une heure
        assert (r[5] == "priced") == (r[1] < limit), r                           # historique chiffré, plein récent à chiffrer
        assert 3000 < r[2] < 8000
    assert rows[-1][5] == "pending"
    # chaque plein est devenu la mesure du flux de livraison, et seulement lui
    delivered = conn.execute("""SELECT count(*), sum(quantity) FROM measurement m JOIN flow f USING (flow_id)
                                WHERE f.to_entity = %s AND m.origin = 'computed'""", (TANK,)).fetchone()
    assert delivered[0] == len(rows) and delivered[1] == pytest.approx(sum(r[2] for r in rows))
    assert report["auto_priced"] == sum(1 for r in rows if r[5] == "priced")


@needs_db
def test_running_again_or_in_two_steps_gives_exactly_the_same_readings(conn, cfg, sim):
    fill(conn, cfg, sim, 30)
    whole = conn.execute("SELECT ts, level FROM storage_reading WHERE entity_code = %s ORDER BY ts", (TANK,)).fetchall()
    whole_refills = [(r[1], round(r[2], 3)) for r in refills(conn)]
    conn.execute("TRUNCATE storage_refill, storage_reading, measurement RESTART IDENTITY")
    fill(conn, cfg, sim, 12)                                                      # 12 premiers jours...
    fill(conn, cfg, sim, 30)                                                      # ...puis la suite (reprise après le dernier relevé)
    assert [(ts, pytest.approx(lv, abs=0.01)) for ts, lv in whole] == conn.execute(
        "SELECT ts, level FROM storage_reading WHERE entity_code = %s ORDER BY ts", (TANK,)).fetchall()
    assert [(r[1], round(r[2], 3)) for r in refills(conn)] == whole_refills
    with conn.transaction():
        again = advance_tanks(conn, cfg, sim)[TANK]                               # rien de neuf : rien n'est écrit
    assert again["readings"] == 0 and again["refills"] == []


@needs_db
def test_pricing_a_refill_derives_the_weighted_average_price_of_the_stock(conn, cfg, sim):
    fill(conn, cfg, sim, 25)                                                      # aucun historique (< 14 jours de recul impossible)
    all_pending(conn)                                                             # tout à chiffrer, à la main
    assert conn.execute("SELECT count(*) FROM tariff WHERE code LIKE 'plein\\_%' OR code LIKE 'achat\\_%'").fetchone()[0] == 0
    rows = refills(conn)
    first, second = rows[0], rows[1]
    with conn.transaction():
        done = storage.price_refill(conn, first[0], 1.00, user_id=None)
    assert done["status"] == "priced" and float(done["unit_price"]) == 1.0
    stock_before = first[4]                                                       # niveau avant le plein
    baseline = 0.95                                                               # mazout_2026 (stock de départ du fichier d'usine)
    expected_1 = (stock_before * baseline + first[2] * 1.00) / (stock_before + first[2])
    tariff = lambda code: conn.execute("""SELECT t.valid_from, t.valid_to, t.entity_code, t.flow_id, p.unit_price::float
                                          FROM tariff t JOIN tariff_period p USING (tariff_id) WHERE t.code = %s""", (code,)).fetchone()
    plein, achat = tariff(f"plein_{first[0]}"), tariff(f"achat_{first[0]}")
    assert plein[4] == pytest.approx(expected_1, abs=1e-5) and plein[2] == TANK and plein[3] is None and plein[0] == first[1]
    assert achat[4] == pytest.approx(1.00) and achat[2] is None and achat[3] is not None and achat[1] == first[1] + HOUR
    with conn.transaction():
        storage.price_refill(conn, second[0], 0.80)
    expected_2 = (second[4] * expected_1 + second[2] * 0.80) / (second[4] + second[2])
    assert tariff(f"plein_{second[0]}")[4] == pytest.approx(expected_2, abs=1e-5)
    # la chaudière consomme au prix moyen du stock, la facture du site compte le plein au prix payé
    hour = second[1] + 5 * HOUR
    cost = conn.execute("""SELECT v.unit_price::float FROM v_flow_cost v JOIN flow f USING (flow_id)
                           WHERE f.code = 'citerne_mazout>chaudiere:mazout' AND v.ts = %s""", (hour,)).fetchone()
    assert cost[0] == pytest.approx(expected_2, abs=1e-5)
    bill = conn.execute("""SELECT quantity, cost FROM v_site_bill WHERE resource_code = 'mazout'
                           AND ts = %s""", (second[1],)).fetchone()
    assert bill[1] == pytest.approx(second[2] * 0.80)
    # corriger le premier prix recalcule toute la chaîne
    with conn.transaction():
        storage.price_refill(conn, first[0], 0.90)
    assert tariff(f"achat_{first[0]}")[4] == pytest.approx(0.90)
    assert tariff(f"plein_{second[0]}")[4] != pytest.approx(expected_2, abs=1e-5)


@needs_db
def test_an_unpriced_refill_has_no_tariff_and_does_not_move_the_average(conn, cfg, sim):
    fill(conn, cfg, sim, 25)
    all_pending(conn)
    rows = refills(conn)
    with conn.transaction():
        storage.price_refill(conn, rows[1][0], 0.70)                              # le 2e est chiffré, pas le 1er
    codes = {c for (c,) in conn.execute("SELECT code FROM tariff WHERE code LIKE 'plein\\_%' OR code LIKE 'achat\\_%'")}
    assert codes == {f"plein_{rows[1][0]}", f"achat_{rows[1][0]}"}
    avg = conn.execute("SELECT p.unit_price::float FROM tariff t JOIN tariff_period p USING (tariff_id) WHERE t.code = %s",
                       (f"plein_{rows[1][0]}",)).fetchone()[0]
    expected = (rows[1][4] * 0.95 + rows[1][2] * 0.70) / (rows[1][4] + rows[1][2])
    assert avg == pytest.approx(expected, abs=1e-5)                              # le plein non chiffré n'a pas bougé la moyenne de départ
    unpriced = conn.execute("""SELECT v.cost FROM v_site_bill v WHERE resource_code = 'mazout'
                               AND ts = %s""", (rows[0][1],)).fetchone()
    assert unpriced[0] is None                                                   # coût vide : à chiffrer


@needs_db
def test_dismissing_a_refill_removes_its_delivery_and_its_tariffs_and_it_is_never_asked_again(conn, cfg, sim):
    fill(conn, cfg, sim, 25)
    all_pending(conn)
    target = refills(conn)[0]
    with conn.transaction():
        storage.price_refill(conn, target[0], 0.9)
        out = storage.dismiss_refill(conn, target[0])
    assert out["status"] == "dismissed" and out["unit_price"] is None
    assert conn.execute("SELECT count(*) FROM tariff WHERE code IN (%s, %s)", (f"plein_{target[0]}", f"achat_{target[0]}")).fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM measurement m JOIN flow f USING (flow_id)
                           WHERE f.to_entity = %s AND m.ts = %s""", (TANK, target[1])).fetchone()[0] == 0
    with conn.transaction():
        assert storage.detect_refills(conn, TANK, "mazout") == []                # rejouer la détection ne le ressuscite pas
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.to_entity = %s AND m.ts = %s",
                        (TANK, target[1])).fetchone()[0] == 0
    assert [r["status"] for r in storage.list_refills(conn, status="dismissed")] == ["dismissed"]


@needs_db
def test_invalid_prices_and_unknown_refills_are_refused(conn, cfg, sim):
    fill(conn, cfg, sim, 25)
    first = refills(conn)[0][0]
    for bad in (0, -1, 0.0, float("nan"), float("inf"), "0,9", True, 10 ** 7):
        with pytest.raises(storage.StorageError):
            storage.price_refill(conn, first, bad)
    with pytest.raises(storage.StorageError):
        storage.price_refill(conn, 9999, 0.9)
    with pytest.raises(storage.StorageError):
        storage.dismiss_refill(conn, 9999)


@needs_db
def test_reloading_the_factory_file_keeps_the_derived_tariffs_and_does_not_warn_about_them(conn, cfg, sim):
    fill(conn, cfg, sim, 25)
    with conn.transaction():
        storage.price_refill(conn, refills(conn)[0][0], 0.9)
    with conn.transaction():
        summary = apply_config(conn, cfg)
    assert conn.execute("SELECT count(*) FROM tariff WHERE code LIKE 'plein\\_%'").fetchone()[0] >= 1
    assert not [w for w in summary["warnings"] if "plein_" in w or "achat_" in w]


@needs_db
def test_a_refill_over_several_hours_is_one_refill_and_a_small_rise_is_not_a_refill(conn, cfg, sim):
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=2))
    write_measurements(conn, ts, series)
    out = {r[0]: r[1] for r in conn.execute("""SELECT m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id)
                                               WHERE f.from_entity = %s""", (TANK,))}
    level, rows = 5000.0, []
    for i, t in enumerate(ts):
        rise = {10: 2000.0, 11: 1500.0, 20: 150.0}.get(i, 0.0)                  # 2 h de remplissage, puis une hausse de 150 L (< 3 %)
        level += rise - out[t]
        rows.append((TANK, "mazout", t, level))
    conn.cursor().executemany("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, %s, %s, %s, 'sensor')", rows)
    with conn.transaction():
        created = storage.detect_refills(conn, TANK, "mazout")
    assert len(created) == 1
    got = refills(conn)[0]
    assert got[1] == ts[10] and got[3] == 2 and got[2] == pytest.approx(3500.0)
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.to_entity = %s", (TANK,)).fetchone()[0] == 2


@needs_db
def test_the_consistency_check_accepts_the_small_meter_bias_and_raises_an_alert_on_a_large_gap(conn, cfg, sim):
    fill(conn, cfg, sim, 30)
    end = START + dt.timedelta(days=30)
    ok = storage.consistency(conn, TANK, "mazout", START, end, TZ)
    assert ok["status"] == "warning" and 3.0 < ok["difference_pct"] <= 8.0        # le débitmètre de la démo lit 6 % trop bas (cas d'usage « écart niveau/débitmètre », NOTES_K.md)
    assert ok["flow_out"] > 5000 and ok["hours"] > 600
    assert ok["difference"] == pytest.approx(ok["level_drop"] - ok["flow_out"])
    assert sum(d["flow_out"] for d in ok["days"]) == pytest.approx(ok["flow_out"])
    conn.execute("""UPDATE measurement SET quantity = quantity * 0.8 WHERE flow_id = (SELECT flow_id FROM flow WHERE from_entity = %s)""", (TANK,))
    bad = storage.consistency(conn, TANK, "mazout", START, end, TZ)
    assert bad["status"] == "alert" and bad["difference_pct"] > 15
    quiet = storage.consistency(conn, TANK, "mazout", START, START + HOUR, TZ)
    assert quiet["status"] == "unknown"                                          # trop peu de volume pour juger


@needs_db
def test_a_tank_with_no_simulation_model_or_no_delivery_flow_is_left_alone(conn, cfg, sim):
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=3))
    write_measurements(conn, ts, series)
    no_model = {k: v for k, v in sim.items() if k != "tanks"}
    with conn.transaction():
        assert advance_tanks(conn, cfg, no_model) == {}
    assert conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == 0


# =============================================================================== tout stock livré, quelle que soit la ressource
@needs_db
def test_every_delivered_stock_gets_its_refills_whatever_the_resource_and_the_internal_silo_gets_none(conn, cfg, sim):
    assert {(s["entity"], s["resource"]) for s in storage.tracked_stocks(conn)} == set()          # pas encore de relevé
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=40))
    write_measurements(conn, ts, series)
    with conn.transaction():
        report = advance_tanks(conn, cfg, sim)
    assert set(report) == {TANK, SILO, "stock_sel"}                                               # silo_pse (interne) n'a pas de modèle de livraison ; stock_sel : opérateur (livraisons + jauge)
    assert {(s["entity"], s["resource"]) for s in storage.tracked_stocks(conn)} == {(TANK, "mazout"), (SILO, "polystyrene")}
    rows = refills(conn, SILO)
    assert len(rows) >= 2 and all(r[7] == "simulated" and 0 < r[2] <= 12000 for r in rows)       # kg, pas des litres
    assert conn.execute("SELECT count(*) FROM storage_refill WHERE entity_code = %s", (INTERNAL_SILO,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM storage_reading WHERE entity_code = %s", (INTERNAL_SILO,)).fetchone()[0] == 0
    # chaque stock a ses propres tarifs dérivés, dans sa propre ressource
    stock_tariffs = {(r[0], r[1]) for r in conn.execute("SELECT entity_code, resource_code FROM tariff WHERE origin = 'delivery' AND entity_code IS NOT NULL")}
    assert stock_tariffs == {(TANK, "mazout"), (SILO, "polystyrene"), ("stock_sel", "sel")}
    flow_tariffs = {r[0] for r in conn.execute("""SELECT f.to_entity FROM tariff t JOIN flow f USING (flow_id) WHERE t.origin = 'delivery'""")}
    assert flow_tariffs == {TANK, SILO, "stock_sel"}
    # le plein du silo devient la mesure de son flux de livraison (fournisseur → silo), et seulement la sienne
    delivered = conn.execute("""SELECT count(*), sum(m.quantity) FROM measurement m JOIN flow f USING (flow_id)
                                WHERE f.to_entity = %s AND f.resource_code = 'polystyrene' AND m.origin = 'computed'""", (SILO,)).fetchone()
    assert delivered[0] == len(rows) and delivered[1] == pytest.approx(sum(r[2] for r in rows))
    # un plein du silo se chiffre comme celui de la citerne (en €/kg)
    pending = [r for r in rows if r[5] == "pending"]
    assert pending
    with conn.transaction():
        out = storage.price_refill(conn, pending[0][0], 1.72)
    assert out["status"] == "priced" and float(out["unit_price"]) == pytest.approx(1.72)


@needs_db
def test_a_stock_filled_by_another_equipment_never_records_a_refill_even_if_its_inflow_is_marked_computed(conn, cfg, sim):
    """Le cas du silo de stockage : son niveau monte parce que le prémousseur produit, pas parce qu'un camion livre."""
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=3))
    write_measurements(conn, ts, series)
    assert storage.refill_flow_id(conn, INTERNAL_SILO, "polystyrene_preexpanse") is None
    rise = [(INTERNAL_SILO, "polystyrene_preexpanse", t, 1000.0 + (2000.0 if i >= 10 else 0.0)) for i, t in enumerate(ts)]
    conn.cursor().executemany("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, %s, %s, %s, 'sensor')", rise)
    with conn.transaction():
        assert storage.detect_refills(conn, INTERNAL_SILO, "polystyrene_preexpanse") == []           # forte hausse, mais pas de livraison possible
    conn.execute("UPDATE flow SET measurement_mode = 'computed' WHERE to_entity = %s AND from_entity = 'premousseur'", (INTERNAL_SILO,))
    assert storage.refill_flow_id(conn, INTERNAL_SILO, "polystyrene_preexpanse") is None            # déduit du niveau, mais vient d'un équipement interne
    with conn.transaction():
        assert storage.detect_refills(conn, INTERNAL_SILO, "polystyrene_preexpanse") == []
    assert conn.execute("SELECT count(*) FROM storage_refill").fetchone()[0] == 0
    assert INTERNAL_SILO not in {s["entity"] for s in storage.tracked_stocks(conn)}
    # contrôle positif : la même hausse sur le silo livré par le fournisseur (zone frontière) est bien un plein
    conn.execute("DELETE FROM storage_reading")
    out = {r[0]: float(r[1]) for r in conn.execute("""SELECT m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id)
                                               WHERE f.from_entity = %s""", (SILO,))}
    level, rows = 9000.0, []
    for i, t in enumerate(ts):
        level += (3000.0 if i == 10 else 0.0) - out.get(t, 0.0)
        rows.append((SILO, "polystyrene", t, level))
    conn.cursor().executemany("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, %s, %s, %s, 'sensor')", rows)
    with conn.transaction():
        assert len(storage.detect_refills(conn, SILO, "polystyrene")) == 1


@needs_db
def test_a_stock_with_a_delivery_and_an_internal_inflow_only_records_the_excess_as_a_refill(conn, cfg, sim):
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=2))
    write_measurements(conn, ts, series)
    flow_id = conn.execute("""INSERT INTO flow (code, from_entity, to_entity, resource_code, name, measurement_mode, usage)
                              VALUES ('retour_billes', 'premousseur', %s, 'polystyrene', 'Billes recyclées', 'measured', 'consumption')
                              RETURNING flow_id""", (SILO,)).fetchone()[0]
    conn.cursor().executemany("INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, 500, 'sensor')", [(t, flow_id) for t in ts])
    out = {r[0]: float(r[1]) for r in conn.execute("""SELECT m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id)
                                               WHERE f.from_entity = %s""", (SILO,))}
    level, rows = 7000.0, []
    for i, t in enumerate(ts):
        level += 500.0 - out.get(t, 0.0) + (3500.0 if i == 12 else 0.0)                          # 500 kg/h de retour interne en continu + un camion
        rows.append((SILO, "polystyrene", t, level))
    conn.cursor().executemany("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES (%s, %s, %s, %s, 'sensor')", rows)
    with conn.transaction():
        created = storage.detect_refills(conn, SILO, "polystyrene")
    assert len(created) == 1                                                                      # le retour interne seul (4 % de la capacité) n'en fait pas un
    got = refills(conn, SILO)[0]
    assert got[1] == ts[12] and got[2] == pytest.approx(3500.0)                                   # seul l'excédent compte, pas les 500 kg/h


@needs_db
def test_the_consistency_check_works_for_the_second_resource(conn, cfg, sim):
    fill(conn, cfg, sim, 20)
    end = START + dt.timedelta(days=20)
    res = storage.consistency(conn, SILO, "polystyrene", START, end, TZ)
    assert res["status"] in ("ok", "warning", "alert") and res["flow_out"] > 1000 and res["hours"] > 300
