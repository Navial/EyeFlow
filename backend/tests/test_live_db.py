"""Tests de la simulation en continu sur une VRAIE base de test (rattrapage, idempotence, verrou, boucle, API).

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : la base visée est VIDÉE (son nom doit finir par `_test`), comme pour test_api.py.
Les horloges sont simulées : aucun test n'attend l'heure réelle.
"""
import datetime as dt
import logging
import os
import threading
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest

from flowmon.config import read_config
from flowmon.live import LiveError, LiveSettings, LiveSimulator, last_simulated_hour
from flowmon.loader import apply_config
from flowmon.simulator import HOUR, generate, generate_prices, load_sim_config, write_measurements, write_prices

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TABLES = ("storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load")


def local(*args):
    return dt.datetime(*args, tzinfo=TZ)


class FakeClock:
    """Horloge simulée ; `sleep` la fait avancer au lieu d'attendre (et arrête le simulateur passé `stop_at`)."""

    def __init__(self, now, stop_at=None):
        self.now, self.stop_at, self.simulator = now.astimezone(UTC), stop_at, None

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += dt.timedelta(seconds=seconds)
        if self.stop_at is not None and self.now >= self.stop_at.astimezone(UTC) and self.simulator is not None:
            self.simulator._stop.set()
        return self.simulator is not None and self.simulator._stop.is_set()


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture(scope="module")
def db(cfg):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with conn.transaction():
            apply_config(conn, cfg)
        yield conn


@pytest.fixture()
def conn(db):
    """Connexion de test ; mesures et prix vidés avant chaque test (la configuration reste chargée)."""
    db.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill")
    return db


@pytest.fixture(autouse=True)
def keep_logging_untouched():
    """create_app() configure le journal `flowmon` (propagate=False) : on le remet en l'état pour les autres tests (caplog)."""
    logger = logging.getLogger("flowmon")
    saved = (list(logger.handlers), logger.propagate, logger.level)
    yield
    logger.handlers[:], logger.propagate, logger.level = saved[0], saved[1], saved[2]


def make(cfg, sim, now, **kwargs):
    clock = FakeClock(now)
    settings = LiveSettings(cfg=cfg, sim=sim, clock=clock, sleep=clock.sleep, **kwargs)
    simulator = LiveSimulator(URL, settings)
    clock.simulator = simulator
    return simulator, clock


def sim_flows(cfg):
    """Flux simulés : tous sauf la livraison de mazout, déduite du niveau de la citerne (mesures `computed`, hors décompte)."""
    return [f for f in cfg["flows"] if f["to"] != "citerne_mazout"]


def count(conn, table="measurement"):
    where = " WHERE origin <> 'computed'" if table == "measurement" else ""
    return conn.execute(f"SELECT count(*) FROM {table}{where}").fetchone()[0]


def db_series(conn):
    """{code du flux: [quantités triées par heure]} et la liste des heures."""
    rows = conn.execute("SELECT f.code, m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id) ORDER BY f.code, m.ts").fetchall()
    series, stamps = {}, {}
    for code, ts, quantity in rows:
        series.setdefault(code, []).append(quantity)
        stamps.setdefault(code, []).append(ts)
    return series, stamps


# --------------------------------------------------------------------- rattrapage
def test_catch_up_from_an_empty_base_writes_every_finished_hour_exactly_as_a_batch_would(conn, cfg, sim):
    now = local(2026, 10, 27, 9, 30)                       # 3 jours de départ, dont le dimanche de 25 h
    simulator, _ = make(cfg, sim, now, days=3)
    assert simulator.tick(conn) == 24 + 25 + 24 + 9        # 24/10 à 27/10 08:00 inclus
    n_flows = len(sim_flows(cfg))
    assert count(conn) == 82 * n_flows == 2706 and count(conn, "price_hourly") == 82
    assert conn.execute("SELECT DISTINCT origin FROM measurement").fetchall() == [("simulated",)]
    assert last_simulated_hour(conn) == local(2026, 10, 27, 8).astimezone(UTC)      # 9 h-10 h n'est pas terminée

    series, stamps = db_series(conn)
    expected_ts, expected = generate(cfg, sim, local(2026, 10, 24).astimezone(UTC), local(2026, 10, 27, 9).astimezone(UTC))
    assert series == expected                                                      # mêmes quantités, flux par flux
    # En UTC : deux datetimes de fuseaux différents ne sont jamais « égaux » dans une heure répétée (PEP 495).
    assert all([t.astimezone(UTC) for t in s] == expected_ts for s in stamps.values())
    _, prices = generate_prices(cfg, sim, local(2026, 10, 24).astimezone(UTC), local(2026, 10, 27, 9).astimezone(UTC))
    rows = conn.execute("SELECT price FROM price_hourly WHERE series_code = 'spot_be' ORDER BY ts").fetchall()
    assert [float(r[0]) for r in rows] == pytest.approx(prices["spot_be"], abs=1e-5)


def test_the_tank_level_is_written_with_the_hours_and_refills_are_left_to_be_priced(conn, cfg, sim):
    """Départ 10 jours en arrière : au moins un plein (niveau de départ 5 000 L, consommation ~600 L/jour), récent donc à chiffrer."""
    now = local(2026, 10, 27, 9, 30)
    simulator, _ = make(cfg, sim, now, days=10)
    n = simulator.tick(conn)
    assert conn.execute("SELECT count(*) FROM storage_reading WHERE entity_code = 'citerne_mazout'").fetchone()[0] == n
    refills = conn.execute("SELECT status, origin FROM storage_refill").fetchall()
    assert refills and all(r == ("pending", "simulated") for r in refills)              # moins de 14 jours : personne n'a encore chiffré
    assert simulator.tick(conn) == 0                                                    # rien de neuf : rien de réécrit
    assert conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == n
    later, _ = make(cfg, sim, local(2026, 10, 27, 12, 30), days=10)
    assert later.tick(conn) == 3 and conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == n + 3   # le niveau suit, heure après heure


def test_silo_level_in_the_database_matches_the_batch_and_returns_to_its_start_each_day(conn, cfg, sim):
    now = local(2026, 10, 27, 9, 30)
    simulator, _ = make(cfg, sim, now, days=3)
    simulator.tick(conn)
    initial = next(f["max"] for f in cfg["flows"] if f["to"] == "silo_pse" and f["usage"] == "storage") / 2
    rows = conn.execute("SELECT ts, level FROM v_storage_level WHERE entity_code = 'silo_pse' ORDER BY ts").fetchall()
    assert len(rows) == 82
    by_day = {}
    for ts, level in rows:
        by_day[ts.astimezone(TZ).date()] = level
    for day in (dt.date(2026, 10, 24), dt.date(2026, 10, 25), dt.date(2026, 10, 26)):        # le 25 compte 25 heures
        assert by_day[day] == pytest.approx(initial, abs=0.05), day


def test_restart_from_a_base_stopped_in_the_middle_of_a_day_continues_seamlessly(conn, cfg, sim):
    """Comme la base de développement : arrêtée un 25/10 à 17 h (pas à minuit), des jours plus tard on rattrape."""
    stop_ts = local(2026, 10, 24, 13).astimezone(UTC)
    ts, series = generate(cfg, sim, local(2026, 10, 22).astimezone(UTC), stop_ts + HOUR)       # `flowmon simulate` d'avant
    write_measurements(conn, ts, series)
    write_prices(conn, ts, generate_prices(cfg, sim, ts[0], ts[-1] + HOUR)[1])
    assert last_simulated_hour(conn) == stop_ts

    simulator, _ = make(cfg, sim, local(2026, 10, 28, 6, 0, 30))
    assert simulator.tick(conn) == int((local(2026, 10, 28, 5).astimezone(UTC) - stop_ts) / HOUR)     # de 14 h le 24 à 05 h le 28
    series_db, _ = db_series(conn)
    _, whole = generate(cfg, sim, local(2026, 10, 22).astimezone(UTC), local(2026, 10, 28, 6).astimezone(UTC))
    assert series_db == whole
    assert count(conn, "price_hourly") == len(whole[next(iter(whole))])


def test_a_gap_of_several_weeks_is_filled_in_batches(conn, cfg, sim):
    stop_ts = local(2026, 9, 30, 23).astimezone(UTC)
    ts, series = generate(cfg, sim, stop_ts - 23 * HOUR, stop_ts + HOUR)
    write_measurements(conn, ts, series)
    simulator, _ = make(cfg, sim, local(2026, 11, 2, 9, 0, 10), batch_hours=100)    # 33 jours : plusieurs lots
    written = simulator.tick(conn)
    assert written == int((local(2026, 11, 2, 8).astimezone(UTC) - stop_ts) / HOUR)
    assert written > 700 and count(conn) == (24 + written) * len(sim_flows(cfg))
    hours = conn.execute("SELECT count(DISTINCT ts), max(ts) - min(ts) FROM measurement").fetchone()
    assert hours[0] == 24 + written and hours[1] == (24 + written - 1) * HOUR               # aucun trou


# --------------------------------------------------------------------- idempotence, marge, protection des mesures
def test_running_again_duplicates_nothing(conn, cfg, sim):
    now = local(2026, 10, 27, 9, 30)
    simulator, _ = make(cfg, sim, now, days=2)
    first = simulator.tick(conn)
    rows = count(conn)
    assert first > 0 and simulator.tick(conn) == 0 and count(conn) == rows
    again, _ = make(cfg, sim, now, days=2)                  # un autre processus, même moment
    assert again.tick(conn) == 0 and count(conn) == rows


def test_an_hour_is_written_only_after_the_margin(conn, cfg, sim):
    simulator, clock = make(cfg, sim, local(2026, 10, 27, 10, 30), days=1)
    simulator.tick(conn)
    assert last_simulated_hour(conn) == local(2026, 10, 27, 9).astimezone(UTC)
    clock.now = local(2026, 10, 27, 11, 0, 4).astimezone(UTC)
    assert simulator.tick(conn) == 0                                                  # 10 h-11 h : 4 s seulement après la fin
    clock.now = local(2026, 10, 27, 11, 0, 5).astimezone(UTC)
    assert simulator.tick(conn) == 1
    assert last_simulated_hour(conn) == local(2026, 10, 27, 10).astimezone(UTC)
    assert simulator.tick(conn) == 0
    clock.now = local(2026, 10, 27, 11, 59, 59).astimezone(UTC)
    assert simulator.tick(conn) == 0


def test_an_existing_measurement_is_never_overwritten(conn, cfg, sim):
    """ON CONFLICT DO NOTHING : une valeur déjà présente (par exemple d'un futur capteur) survit au simulateur."""
    simulator, clock = make(cfg, sim, local(2026, 10, 27, 10, 30), days=1)
    simulator.tick(conn)
    h = local(2026, 10, 27, 9).astimezone(UTC)
    conn.execute("UPDATE measurement SET origin = 'sensor' WHERE ts = %s", (h,))
    conn.execute("UPDATE measurement SET quantity = 12345 WHERE ts = %s AND flow_id = (SELECT min(flow_id) FROM flow)", (h,))
    assert last_simulated_hour(conn) == h - HOUR                  # les mesures de capteur ne comptent pas comme « simulées »
    assert simulator.tick(conn) == 1                              # l'heure est « à refaire »...
    row = conn.execute("SELECT quantity, origin FROM measurement WHERE ts = %s AND flow_id = (SELECT min(flow_id) FROM flow)", (h,)).fetchone()
    assert row == (12345, "sensor")                               # ...mais rien n'est écrasé
    assert conn.execute("SELECT count(*) FROM measurement WHERE ts = %s AND origin <> 'computed'", (h,)).fetchone()[0] == len(sim_flows(cfg))


# --------------------------------------------------------------------- verrou consultatif
def test_only_one_process_writes_and_the_other_takes_over(conn, cfg, sim):
    t0, base = time.monotonic(), local(2026, 10, 27, 9, 30).astimezone(UTC)
    shifted = lambda: base + dt.timedelta(seconds=time.monotonic() - t0)      # horloge qui avance en temps réel
    with psycopg.connect(URL, autocommit=True) as holder:
        assert LiveSimulator._try_lock(holder) is True                         # un premier processus écrit
        standby = LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, days=1, standby_retry=0.05, clock=shifted))
        thread = threading.Thread(target=standby.run, daemon=True)
        thread.start()
        deadline = time.time() + 5
        while standby.status != "standby" and time.time() < deadline:
            time.sleep(0.02)
        assert standby.status == "standby"
        time.sleep(0.4)
        assert count(conn) == 0                                                # pas d'écriture tant que l'autre détient le verrou
    deadline = time.time() + 10                                                # le premier processus disparaît : verrou libéré
    while count(conn) == 0 and time.time() < deadline:
        time.sleep(0.05)
    assert standby.status == "running"
    standby.stop()
    thread.join(5)
    assert not thread.is_alive() and standby.status == "stopped"
    assert count(conn) == (24 + 9) * len(sim_flows(cfg))                         # 26/10 entier + 27/10 de 00:00 à 08:00


def test_two_concurrent_writers_never_duplicate(conn, cfg, sim):
    """Même sans verrou (deux tick à la fois), la clé primaire + DO NOTHING garantissent zéro doublon."""
    now = local(2026, 10, 27, 9, 30)
    a, _ = make(cfg, sim, now, days=2)
    b, _ = make(cfg, sim, now, days=2)
    errors = []

    def go(s):
        try:
            with psycopg.connect(URL, autocommit=True) as c:
                s.tick(c)
        except Exception as exc:                                     # un blocage/une alerte serait un défaut
            errors.append(exc)

    threads = [threading.Thread(target=go, args=(s,)) for s in (a, b)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert not errors
    hours = conn.execute("SELECT count(DISTINCT ts) FROM measurement").fetchone()[0]
    assert count(conn) == hours * len(sim_flows(cfg))


# --------------------------------------------------------------------- la boucle complète avec horloge simulée
def test_the_loop_writes_each_new_hour_when_it_ends_and_never_one_ahead(conn, cfg, sim, caplog):
    start = local(2026, 10, 27, 9, 59, 50)
    stop_at = local(2026, 10, 27, 12, 0, 20)
    simulator, clock = make(cfg, sim, start, days=1, retry_min=1)
    clock.stop_at = stop_at
    with caplog.at_level(logging.INFO, logger="flowmon.live"):
        simulator.run()
    assert simulator.status == "stopped" and simulator.last_error is None
    assert last_simulated_hour(conn) == local(2026, 10, 27, 11).astimezone(UTC)      # écrite à 12:00:05
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("rattrapage de ") for m in messages)
    for hour in ("09:00", "10:00", "11:00"):
        assert any(m.startswith(f"heure 2026-10-27 {hour} écrite") for m in messages), hour
    # chaque heure arrive une par une, jamais avant d'être terminée
    assert [m for m in messages if m.startswith("heure 2026-10-27 10:00")] and not any("12:00 écrite" in m for m in messages)
    assert count(conn, "price_hourly") == conn.execute("SELECT count(DISTINCT ts) FROM measurement").fetchone()[0]


def test_an_error_is_logged_and_retried_never_raised(conn, cfg, sim, caplog):
    import copy
    wrong = copy.deepcopy(cfg)
    wrong["site"]["code"] = "autre_usine"                        # la base contient 'usine_demo'
    simulator, clock = make(wrong, sim, local(2026, 10, 27, 9, 30), days=1, retry_min=1, retry_max=4)
    clock.stop_at = local(2026, 10, 27, 9, 31)
    with caplog.at_level(logging.WARNING, logger="flowmon.live"):
        simulator.run()                                          # ne lève pas
    assert count(conn) == 0
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) >= 3 and all("autre_usine" in w and "nouvelle tentative" in w for w in warnings)
    delays = [int(w.rsplit("dans ", 1)[1].split(" ")[0]) for w in warnings]
    assert delays[:3] == [1, 2, 4]                               # attente croissante, plafonnée


def test_a_base_without_a_factory_gives_an_actionable_message(cfg, sim):
    class EmptySite:
        def execute(self, *_):
            return self

        def fetchone(self):
            return None

    simulator = LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim))
    with pytest.raises(LiveError) as exc:
        simulator._check_site(EmptySite())
    assert "load-config" in str(exc.value)


# --------------------------------------------------------------------- API : fil de fond et bloc `live`
def test_api_starts_the_simulator_in_the_background_and_exposes_the_live_block(conn, cfg, sim):
    from fastapi.testclient import TestClient

    from flowmon.api.app import create_app
    from flowmon.auth.settings import AuthSettings

    now = local(2026, 10, 27, 9, 30)
    clock = FakeClock(now)
    settings = LiveSettings(cfg=cfg, sim=sim, days=2, clock=clock)           # attente réelle (pas de sleep simulé) : on s'arrête avant
    with TestClient(create_app(URL, live=settings, auth=AuthSettings(enabled=False))) as client:
        site = None
        deadline = time.time() + 20
        while time.time() < deadline:
            site = client.get("/api/v1/site").json()
            if site["live"]["last_generated_hour"] == "2026-10-27T08:00:00+01:00":
                break
            time.sleep(0.1)
        assert site["live"] == {"enabled": True, "mode": "simulated", "last_generated_hour": "2026-10-27T08:00:00+01:00",
                                "next_hour_at": "2026-10-27T10:00:05+01:00", "lag_hours": 0}
        assert site["measurements"]["current_hour"] == "2026-10-27T08:00:00+01:00"
        graph = client.get("/api/v1/graph").json()
        assert graph["at"] == "2026-10-27T08:00:00+01:00"
        assert sum(1 for e in graph["edges"] if e["quantity"] is not None) == len(cfg["flows"])
        simulator = client.app.state.live
        assert simulator.status == "running"
    assert simulator.status == "stopped"                                      # arrêté proprement à l'extinction


def test_api_without_live_reports_it_as_disabled_and_keeps_every_existing_field(conn, cfg, sim):
    from fastapi.testclient import TestClient

    from flowmon.api.app import create_app
    from flowmon.auth.settings import AuthSettings

    ts, series = generate(cfg, sim, local(2026, 10, 26).astimezone(UTC), local(2026, 10, 27).astimezone(UTC))
    write_measurements(conn, ts, series)
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False))) as client:
        site = client.get("/api/v1/site").json()
        assert client.app.state.live is None
        live = site["live"]
        assert live["enabled"] is False and live["mode"] == "simulated" and live["next_hour_at"] is None
        assert live["last_generated_hour"] == "2026-10-26T23:00:00+01:00" and isinstance(live["lag_hours"], int)
        for key in ("code", "name", "timezone", "currency", "counts", "measurements", "prices", "config_load"):
            assert key in site
        assert site["measurements"]["current_hour"] == "2026-10-26T23:00:00+01:00"
