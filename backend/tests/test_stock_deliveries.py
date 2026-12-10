"""Stocks : capteur de niveau déclaré, livraisons saisies, niveau déduit, relevé de jauge (NOTES_L.md §B).

Les tests de configuration ne demandent pas de base ; les autres utilisent TEST_DATABASE_URL (base vidée, nom en `_test`).
"""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml

from flowmon import storage
from flowmon.config import ConfigError, normalize, read_config, validate
from flowmon.loader import apply_config, apply_migrations
from flowmon.simulator import generate, load_sim_config, write_measurements
from flowmon.tank_sim import advance_tanks

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "config" / "usine_demo.yaml"
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
HOUR = dt.timedelta(hours=1)
SALT, SALT_FLOW = "stock_sel", "stock_sel>adoucisseur:sel"
START = dt.datetime(2026, 9, 1, tzinfo=TZ).astimezone(UTC)


def utc(*a):
    return dt.datetime(*a, tzinfo=UTC)


# =============================================================================== configuration (sans base)
def errors_after(mutator):
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    mutator(raw)
    return validate(normalize(raw))[0]


def entity(raw, code):
    return next(e for e in raw["entities"] if e["code"] == code)


def test_the_demo_declares_a_level_sensor_on_the_two_delivered_tanks_and_none_on_the_salt_stock():
    cfg = read_config(DEMO)
    declared = {e["code"]: e["level_sensor"] for e in cfg["entities"] if e.get("level_sensor")}
    assert set(declared) == {"citerne_mazout", "silo_pse_brut"} and all(s["protocol"] == "simulated" for s in declared.values())
    assert "level_sensor" not in next(e for e in cfg["entities"] if e["code"] == SALT)
    assert cfg["_warnings"] == []


@pytest.mark.parametrize("change, text", [
    (lambda e: e["level_sensor"].update(protocol="telepathie"), "protocole 'telepathie' invalide"),
    (lambda e: e["level_sensor"].update(status="cassé"), "statut 'cassé' invalide"),
    (lambda e: e["level_sensor"].update(code="cpt_chaudiere_elec"), "déjà celui d'un autre capteur"),
    (lambda e: e["level_sensor"].update(connection="ouvert"), "`connection` doit être un dictionnaire"),
    (lambda e: e["level_sensor"].update(resource="elec"), "n'est pas stockée"),
    (lambda e: e.update(level_sensor="oui"), "doit être un dictionnaire avec un `code`"),
])
def test_a_level_sensor_is_checked(change, text):
    def mutate(raw):
        change(entity(raw, "citerne_mazout"))
    assert any(text in e for e in errors_after(mutate))


def test_a_level_sensor_on_something_that_is_not_a_stock_is_refused():
    def mutate(raw):
        entity(raw, "chaudiere")["level_sensor"] = {"code": "niv_chaudiere", "protocol": "modbus"}
    assert any("n'est pas un stock" in e for e in errors_after(mutate))


def test_two_level_sensors_cannot_share_a_code():
    def mutate(raw):
        entity(raw, "silo_pse_brut")["level_sensor"]["code"] = "niv_citerne_mazout"
    assert any("déjà celui d'un autre capteur" in e for e in errors_after(mutate))


def test_a_level_sensor_is_allowed_in_a_skeleton_without_flows():
    """Les équipements repris dans un nouveau projet viennent sans leurs flux : le capteur attend, il n'est pas une erreur."""
    def mutate(raw):
        raw["flows"] = []
        raw["tariffs"] = []
        raw["conversions"] = []
    assert errors_after(mutate) == []


# =============================================================================== base de données
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
TABLES = ("storage_delivery storage_gauge storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone "
          "price_series resource site config_load app_session app_user")


@pytest.fixture(scope="module")
def cfg():
    return read_config(DEMO)


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture
def conn(cfg):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        c.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, cfg)
        yield c


@pytest.fixture
def data(conn, cfg, sim):
    """Dix jours de mesures (sans l'opérateur simulé : les livraisons et relevés sont ceux que le test saisit)."""
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=10))
    write_measurements(conn, ts, series)
    return conn


def outflow(conn, a, b):
    return conn.execute("""SELECT COALESCE(sum(m.quantity), 0) FROM measurement m JOIN flow f USING (flow_id)
                           WHERE f.code = %s AND m.ts >= %s AND m.ts < %s""", (SALT_FLOW, a, b)).fetchone()[0]


@needs_db
def test_the_migration_and_the_declaration_create_the_level_sensors(conn):
    rows = {r[0]: r for r in conn.execute("SELECT code, flow_id, entity_code, resource_code, protocol, status FROM sensor WHERE entity_code IS NOT NULL")}
    assert set(rows) == {"niv_citerne_mazout", "niv_silo_pse_brut"}
    assert rows["niv_citerne_mazout"][1:4] == (None, "citerne_mazout", "mazout") and rows["niv_silo_pse_brut"][3] == "polystyrene"
    assert storage.level_mode(conn, "citerne_mazout", "mazout") == "sensor" and storage.level_mode(conn, SALT, "sel") == "deduced"
    assert storage.level_mode(conn, "silo_pse", "polystyrene_preexpanse") is None
    with pytest.raises(psycopg.errors.CheckViolation):                       # un capteur vise un flux OU un équipement
        conn.execute("INSERT INTO sensor (code, flow_id, entity_code, resource_code, protocol, status) VALUES ('x', NULL, NULL, NULL, 'modbus', 'installed')")


@needs_db
def test_the_migration_can_be_replayed_and_a_level_sensor_removed_from_the_file_goes_back_to_the_deduced_level(conn, cfg):
    sql = (ROOT / "db" / "migrations" / "016_storage_deliveries.sql").read_text(encoding="utf-8")
    conn.execute(sql)
    conn.execute(sql)
    apply_migrations(conn)
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    del entity(raw, "citerne_mazout")["level_sensor"]
    with conn.transaction():
        apply_config(conn, normalize(raw) | {"_sha256": "1" * 64, "_warnings": []})
    assert storage.level_mode(conn, "citerne_mazout", "mazout") == "deduced"
    assert conn.execute("SELECT status FROM sensor WHERE code = 'niv_citerne_mazout'").fetchone()[0] == "removed"


@needs_db
def test_without_any_gauge_reading_the_level_of_a_stock_without_sensor_is_unknown(data):
    assert storage.deduced_levels(data, SALT, "sel", START, START + 48 * HOUR) == {}
    assert storage.level_at(data, SALT, "sel", START + 5 * HOUR) is None
    assert storage.gauge_consistency(data, SALT, "sel", START, START + 48 * HOUR)["status"] == "unknown"


@needs_db
def test_the_level_is_the_gauge_plus_the_deliveries_minus_the_measured_outflow_and_a_new_gauge_recalibrates_it(data):
    t0 = START + 10 * HOUR + dt.timedelta(minutes=30)                         # relevé à 10 h 30 : l'heure du relevé n'est comptée qu'à moitié
    storage.add_gauge(data, SALT, "sel", t0, 500, now=utc(2026, 12, 1))
    storage.add_delivery(data, SALT, "sel", START + 20 * HOUR + dt.timedelta(minutes=15), 200, now=utc(2026, 12, 1))
    h10, h11 = START + 10 * HOUR, START + 11 * HOUR
    half = float(data.execute("SELECT m.quantity FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.ts = %s", (SALT_FLOW, h10)).fetchone()[0]) / 2
    assert storage.level_at(data, SALT, "sel", h10) == pytest.approx(500 - half)
    assert storage.level_at(data, SALT, "sel", h11) == pytest.approx(500 - half - outflow(data, h11, h11 + HOUR))
    before = storage.level_at(data, SALT, "sel", START + 19 * HOUR)
    after = storage.level_at(data, SALT, "sel", START + 20 * HOUR)
    assert after == pytest.approx(before + 200 - outflow(data, START + 20 * HOUR, START + 21 * HOUR))
    assert storage.level_at(data, SALT, "sel", START + 5 * HOUR) is None      # avant le premier relevé : pas de niveau
    # un nouveau relevé recale : le niveau repart de la valeur lue
    storage.add_gauge(data, SALT, "sel", START + 40 * HOUR, 123, now=utc(2026, 12, 1))
    assert storage.level_at(data, SALT, "sel", START + 40 * HOUR) == pytest.approx(123 - outflow(data, START + 40 * HOUR, START + 41 * HOUR))


@needs_db
def test_a_missing_measurement_interrupts_the_deduction_until_the_next_gauge_and_nothing_is_ever_negative(data):
    storage.add_gauge(data, SALT, "sel", START + 2 * HOUR, 300, now=utc(2026, 12, 1))
    data.execute("DELETE FROM measurement m USING flow f WHERE f.flow_id = m.flow_id AND f.code = %s AND m.ts = %s", (SALT_FLOW, START + 30 * HOUR))
    assert storage.level_at(data, SALT, "sel", START + 29 * HOUR) is not None
    assert storage.level_at(data, SALT, "sel", START + 30 * HOUR) is None and storage.level_at(data, SALT, "sel", START + 50 * HOUR) is None
    storage.add_gauge(data, SALT, "sel", START + 60 * HOUR, 100, now=utc(2026, 12, 1))
    assert storage.level_at(data, SALT, "sel", START + 60 * HOUR) is not None
    storage.add_gauge(data, SALT, "sel", START + 61 * HOUR, 0, now=utc(2026, 12, 1))                     # citerne vide : 0 est un relevé valable
    assert all(v["level"] is None or v["level"] >= 0 for v in storage.deduced_levels(data, SALT, "sel", START, START + 240 * HOUR).values())


@needs_db
def test_the_gauge_check_measures_the_gap_between_what_was_deduced_and_what_was_read(data):
    a, b, c = START + 24 * HOUR, START + 72 * HOUR, START + 120 * HOUR
    storage.add_gauge(data, SALT, "sel", a, 700, now=utc(2026, 12, 1))
    exact = 700 - float(outflow(data, a, b))
    storage.add_gauge(data, SALT, "sel", b, exact, now=utc(2026, 12, 1))
    storage.add_gauge(data, SALT, "sel", c, exact - float(outflow(data, b, c)) - 60, now=utc(2026, 12, 1))     # 60 kg de moins que prévu
    out = storage.gauge_consistency(data, SALT, "sel", a, c + HOUR)
    first, second = out["gauges"]
    assert first["difference"] == pytest.approx(0, abs=1e-6) and second["difference"] == pytest.approx(60, abs=1e-6)
    assert second["difference_pct"] == pytest.approx(60 / float(outflow(data, b, c)) * 100)
    assert out["status"] in ("ok", "warning", "alert") and out["mode"] == "gauge"
    assert out["difference"] == pytest.approx(60) and out["flow_out"] == pytest.approx(float(outflow(data, a, c)))


@needs_db
def test_a_delivery_replaces_the_flow_measurement_of_its_hour_and_a_delivery_without_price_waits_for_one(data):
    flow = data.execute("SELECT flow_id FROM flow WHERE code = 'fournisseur_sel>stock_sel:sel'").fetchone()[0]
    d = storage.add_delivery(data, SALT, "sel", START + 30 * HOUR + dt.timedelta(minutes=20), 500, now=utc(2026, 12, 1))
    assert d["unit_price"] is None
    assert float(data.execute("SELECT quantity FROM measurement WHERE flow_id = %s AND ts = %s", (flow, START + 30 * HOUR)).fetchone()[0]) == 500
    assert data.execute("SELECT count(*) FROM tariff WHERE origin = 'delivery' AND code LIKE %s", (f"%_d{d['delivery_id']}",)).fetchone()[0] == 0     # pas de prix, pas de tarif
    storage.add_delivery(data, SALT, "sel", START + 30 * HOUR + dt.timedelta(minutes=50), 100, now=utc(2026, 12, 1))                              # même heure, autre instant
    assert float(data.execute("SELECT quantity FROM measurement WHERE flow_id = %s AND ts = %s", (flow, START + 30 * HOUR)).fetchone()[0]) == 600
    priced = storage.price_delivery(data, d["delivery_id"], 0.4)
    assert float(priced["unit_price"]) == pytest.approx(0.4)
    assert data.execute("SELECT count(*) FROM tariff WHERE origin = 'delivery' AND code LIKE %s", (f"%_d{d['delivery_id']}",)).fetchone()[0] >= 1
    for bad in (0, -1, float("nan"), True):
        with pytest.raises(storage.StorageError, match="invalid_price"):
            storage.price_delivery(data, d["delivery_id"], bad)
    storage.delete_delivery(data, d["delivery_id"])
    assert float(data.execute("SELECT quantity FROM measurement WHERE flow_id = %s AND ts = %s", (flow, START + 30 * HOUR)).fetchone()[0]) == 100


@needs_db
def test_the_weighted_average_price_uses_the_deduced_level_before_each_delivery(data):
    storage.add_gauge(data, SALT, "sel", START + 1 * HOUR, 200, now=utc(2026, 12, 1))
    first = storage.add_delivery(data, SALT, "sel", START + 24 * HOUR, 300, unit_price=0.30, now=utc(2026, 12, 1))
    level = storage.level_before_delivery(data, SALT, "sel", START + 72 * HOUR)
    second = storage.add_delivery(data, SALT, "sel", START + 72 * HOUR, 400, unit_price=0.45, now=utc(2026, 12, 1))
    before_first = storage.level_before_delivery(data, SALT, "sel", START + 24 * HOUR)
    rows = data.execute("""SELECT t.code, p.unit_price::float FROM tariff t JOIN tariff_period p USING (tariff_id)
                           WHERE t.origin = 'delivery' AND t.entity_code = %s ORDER BY t.valid_from""", (SALT,)).fetchall()
    assert [r[0] for r in rows][:1] == [f"plein_d{first['delivery_id']}"]
    average_1 = (before_first * 0.30 + 300 * 0.30) / (before_first + 300) if before_first else 0.30
    assert rows[0][1] == pytest.approx(average_1)
    average_2 = (level * average_1 + 400 * 0.45) / (level + 400)
    assert rows[1][1] == pytest.approx(average_2)
    assert float(second["unit_price"]) == pytest.approx(0.45)


@needs_db
def test_the_errors_of_the_entry_are_stable_codes(data):
    now = utc(2026, 12, 1)
    with pytest.raises(storage.StorageError, match="not_a_delivered_stock"):
        storage.add_gauge(data, "silo_pse", "polystyrene_preexpanse", START, 100, now=now)
    with pytest.raises(storage.StorageError, match="not_a_delivered_stock"):
        storage.add_delivery(data, "silo_pse", "polystyrene_preexpanse", START, 100, now=now)
    for level, code in ((-1, "invalid_level"), (float("inf"), "invalid_level"), (1000, "level_above_capacity")):
        with pytest.raises(storage.StorageError, match=code):
            storage.add_gauge(data, SALT, "sel", START, level, now=now)
    with pytest.raises(storage.StorageError, match="future_instant"):
        storage.add_gauge(data, SALT, "sel", now + dt.timedelta(days=2), 10, now=now)
    for q in (0, -3, None):
        with pytest.raises(storage.StorageError, match="invalid_quantity"):
            storage.add_delivery(data, SALT, "sel", START, q, now=now)
    with pytest.raises(storage.StorageError, match="invalid_price"):
        storage.add_delivery(data, SALT, "sel", START, 10, unit_price=0, now=now)
    storage.add_delivery(data, SALT, "sel", START, 10, now=now)
    with pytest.raises(storage.StorageError, match="delivery_exists"):
        storage.add_delivery(data, SALT, "sel", START, 10, now=now)
    with pytest.raises(storage.StorageError, match="unknown_gauge"):
        storage.delete_gauge(data, 999)
    with pytest.raises(storage.StorageError, match="unknown_delivery"):
        storage.delete_delivery(data, 999)


# =============================================================================== opérateur simulé (livraisons et jauge mensuelle du sel)
def snapshot(conn):
    deliveries = conn.execute("SELECT ts, quantity, unit_price::float, origin FROM storage_delivery WHERE entity_code = %s ORDER BY ts", (SALT,)).fetchall()
    gauges = conn.execute("SELECT ts, level, origin FROM storage_gauge WHERE entity_code = %s ORDER BY ts", (SALT,)).fetchall()
    return deliveries, gauges


@needs_db
def test_the_simulated_operator_delivers_and_reads_the_gauge_once_a_month_and_never_runs_the_stock_dry(conn, cfg, sim):
    ts, series = generate(cfg, sim, START, START + dt.timedelta(days=75))
    write_measurements(conn, ts, series)
    with conn.transaction():
        report = advance_tanks(conn, cfg, sim)
    deliveries, gauges = snapshot(conn)
    assert report[SALT]["operator"] is True and len(deliveries) >= 2 and all(d[3] == "simulated" and 0 < d[1] <= 800 for d in deliveries)
    assert len(gauges) >= 2 and all(g[2] == "simulated" and 0 <= g[1] <= 800 for g in gauges)
    assert {g[0].astimezone(TZ).day for g in gauges[1:]} == {1}                    # une fois par mois, le 1er
    levels = [v["level"] for v in storage.deduced_levels(conn, SALT, "sel", START, START + 75 * 24 * HOUR).values() if v["level"] is not None]
    assert levels and min(levels) >= 0 and max(levels) <= 800 * 1.05
    assert any(d[2] is not None for d in deliveries)                                                         # les anciennes ont un prix fictif d'historique
    assert all(d[2] is None or d[2] > 0 for d in deliveries)                                                 # jamais 0
    assert [d[2] is None for d in deliveries] == sorted(d[2] is None for d in deliveries)                    # seules les plus récentes restent à chiffrer
    again = snapshot(conn)
    with conn.transaction():
        advance_tanks(conn, cfg, sim)
    assert snapshot(conn) == again                                                                           # rejouer ne change rien


@needs_db
def test_the_operator_gives_the_same_deliveries_and_gauges_whether_the_data_come_in_one_batch_or_day_by_day(conn, cfg, sim):
    """Déterminisme : le prix d'historique ne dépend que de l'âge au moment du passage (comme pour les pleins détectés), le reste est identique."""
    end = START + dt.timedelta(days=40)
    ts, series = generate(cfg, sim, START, end)
    write_measurements(conn, ts, series)
    with conn.transaction():
        advance_tanks(conn, cfg, sim)

    def shape(snap):
        return [(d[0], d[1], d[3]) for d in snap[0]], snap[1]
    whole = shape(snapshot(conn))
    assert whole[0] and whole[1]
    conn.execute("TRUNCATE storage_delivery, storage_gauge, storage_refill, storage_reading, measurement RESTART IDENTITY CASCADE")
    for day in range(40):
        a, b = day * 24, min(len(ts), (day + 1) * 24 + (1 if day == 39 else 0))
        write_measurements(conn, ts[a:b], {k: v[a:b] for k, v in series.items()})
        with conn.transaction():
            advance_tanks(conn, cfg, sim)
    assert shape(snapshot(conn)) == whole


def silo_outflow(conn, a, b):
    return conn.execute("""SELECT COALESCE(sum(m.quantity), 0) FROM measurement m JOIN flow f USING (flow_id)
                           WHERE f.from_entity = 'silo_pse_brut' AND f.active AND m.ts >= %s AND m.ts < %s""", (a, b)).fetchone()[0]


@needs_db
def test_a_stock_whose_sensor_never_spoke_has_no_level_until_a_gauge_is_read_then_the_level_is_deduced(data):
    """Silo avec capteur déclaré mais aucun niveau reçu : sans relevé de jauge, pas de niveau (jamais 0) ; avec un relevé, niveau estimé."""
    assert storage.level_mode(data, "silo_pse_brut", "polystyrene") == "sensor"
    assert storage.effective_levels(data, "silo_pse_brut", "polystyrene", START, START + 48 * HOUR) == {}
    assert storage.level_at(data, "silo_pse_brut", "polystyrene", START + 5 * HOUR) is None
    storage.add_gauge(data, "silo_pse_brut", "polystyrene", START + 10 * HOUR, 5000, now=utc(2026, 12, 1))       # un relevé manuel est permis
    got = storage.effective_levels(data, "silo_pse_brut", "polystyrene", START + 10 * HOUR, START + 14 * HOUR)
    h11 = START + 11 * HOUR
    assert got[h11]["estimated"] is True and got[h11]["base"] == "gauge" and got[h11]["since"] == START + 10 * HOUR
    assert got[h11]["level"] == pytest.approx(5000 - silo_outflow(data, START + 10 * HOUR, h11 + HOUR))     # relevé à 10 h pile : les heures 10 et 11 sont comptées
    assert START + 5 * HOUR not in storage.effective_levels(data, "silo_pse_brut", "polystyrene", START, START + 8 * HOUR)
    assert storage.sensor_level_state(data, "silo_pse_brut", "polystyrene") == "never"


@needs_db
def test_a_silent_level_sensor_is_replaced_by_the_deduction_from_its_last_level_and_takes_over_again_when_it_speaks(data):
    for hour, level in ((12, 4000.0), (16, 3500.0)):
        data.execute("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES ('silo_pse_brut', 'polystyrene', %s, %s, 'sensor')",
                     (START + hour * HOUR, level))
    got = storage.effective_levels(data, "silo_pse_brut", "polystyrene", START + 11 * HOUR, START + 18 * HOUR)
    assert got[START + 12 * HOUR] == {"level": 4000.0, "estimated": False, "since": None, "base": "sensor"}          # le capteur a parlé : sa valeur
    h13 = START + 13 * HOUR
    assert got[h13]["estimated"] is True and got[h13]["base"] == "sensor"                                           # silencieux : déduit de 12 h
    assert got[h13]["level"] == pytest.approx(4000 - silo_outflow(data, h13, h13 + HOUR))
    h14 = START + 14 * HOUR
    assert got[h14]["level"] == pytest.approx(4000 - silo_outflow(data, h13, h14 + HOUR))
    assert got[START + 16 * HOUR]["level"] == 3500.0 and got[START + 16 * HOUR]["estimated"] is False               # il reparle : sa valeur reprend la main
    h17 = START + 17 * HOUR
    assert got[h17]["level"] == pytest.approx(3500 - silo_outflow(data, h17, h17 + HOUR))
    assert START + 11 * HOUR not in got or got[START + 11 * HOUR]["level"] is None                                  # avant le premier niveau : inconnu
    # une livraison saisie pendant le silence est comptée, un relevé de jauge plus récent que le dernier niveau du capteur devient le point de départ
    storage.add_delivery(data, "silo_pse_brut", "polystyrene", START + 13 * HOUR + dt.timedelta(minutes=10), 800, now=utc(2026, 12, 1))
    again = storage.effective_levels(data, "silo_pse_brut", "polystyrene", START + 13 * HOUR, START + 14 * HOUR)[h13]
    assert again["level"] == pytest.approx(4000 + 800 - silo_outflow(data, h13, h13 + HOUR))
    storage.add_gauge(data, "silo_pse_brut", "polystyrene", START + 14 * HOUR + dt.timedelta(minutes=30), 4100, now=utc(2026, 12, 1))
    last = storage.effective_levels(data, "silo_pse_brut", "polystyrene", START + 15 * HOUR, START + 16 * HOUR)[START + 15 * HOUR]
    assert last["base"] == "gauge" and last["since"] == START + 14 * HOUR + dt.timedelta(minutes=30)
    assert storage.sensor_level_state(data, "silo_pse_brut", "polystyrene", now=START + 17 * HOUR + dt.timedelta(minutes=5)) == "ok"
    assert storage.sensor_level_state(data, "silo_pse_brut", "polystyrene", now=START + 30 * HOUR) == "silent"
