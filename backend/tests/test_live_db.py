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
from flowmon.simulator import HOUR, apply_data_gaps, generate, generate_prices, load_sim_config, split_series, write_measurements, write_prices

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TABLES = ("storage_refill storage_reading flow_source_event flow_source_reading flow_source_value flow_source measurement price_hourly sensor "
          "conversion tariff_period tariff flow entity zone price_series resource site config_load")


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
    db.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")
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
    """Flux écrits DIRECTEMENT dans `measurement` par le simulateur : les flux CALCULÉS d'un bilan (pertes). Ni livraison (mazout, billes : déduites du niveau
    du stock, storage.py), ni flux mesuré : dans la démo tout flux mesuré a un capteur simulé et sa valeur de référence vient du résolveur
    (NOTES_L.md §A ; voir tests/test_sources_demo.py et la fin de ce fichier)."""
    sim = load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
    start = local(2026, 11, 2).astimezone(UTC)
    direct = split_series(cfg, generate(cfg, sim, start, start + HOUR)[1])[0]
    return [f for f in cfg["flows"] if f["code"] in direct]


DIRECT = "source_id IS NULL AND origin <> 'computed'"            # mesures écrites directement (ni valeur de référence d'une source, ni livraison déduite)


def count(conn, table="measurement"):
    where = f" WHERE {DIRECT}" if table == "measurement" else ""
    return conn.execute(f"SELECT count(*) FROM {table}{where}").fetchone()[0]


def db_series(conn):
    """{code du flux: [quantités triées par heure]} et la liste des heures, pour les flux écrits directement."""
    rows = conn.execute(f"""SELECT f.code, m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id)
                            WHERE m.{DIRECT.replace(' AND ', ' AND m.')} ORDER BY f.code, m.ts""").fetchall()
    series, stamps = {}, {}
    for code, ts, quantity in rows:
        series.setdefault(code, []).append(quantity)
        stamps.setdefault(code, []).append(ts)
    return series, stamps


def direct_series(cfg, series):
    """Les séries générées qui doivent se retrouver telles quelles en base (flux calculés d'un bilan)."""
    return split_series(cfg, series)[0]


# --------------------------------------------------------------------- rattrapage
def test_catch_up_from_an_empty_base_writes_every_finished_hour_exactly_as_a_batch_would(conn, cfg, sim):
    now = local(2026, 10, 27, 9, 30)                       # 3 jours de départ, dont le dimanche de 25 h
    simulator, _ = make(cfg, sim, now, days=3)
    assert simulator.tick(conn) == 24 + 25 + 24 + 9        # 24/10 à 27/10 08:00 inclus
    n_flows = len(sim_flows(cfg))
    assert count(conn) == 82 * n_flows == 82 * 7 and count(conn, "price_hourly") == 82       # 7 pertes calculées
    assert conn.execute(f"SELECT DISTINCT origin FROM measurement WHERE {DIRECT}").fetchall() == [("simulated",)]
    assert last_simulated_hour(conn) == local(2026, 10, 27, 8).astimezone(UTC)      # 9 h-10 h n'est pas terminée

    series, stamps = db_series(conn)
    expected_ts, expected = generate(cfg, sim, local(2026, 10, 24).astimezone(UTC), local(2026, 10, 27, 9).astimezone(UTC))
    assert series == direct_series(cfg, expected)                                  # mêmes quantités, flux par flux (flux calculés)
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
    for tank in ("citerne_mazout", "silo_pse_brut"):                                     # chaque stock livré a son niveau relevé
        assert conn.execute("SELECT count(*) FROM storage_reading WHERE entity_code = %s", (tank,)).fetchone()[0] == n
    refills = conn.execute("SELECT status, origin FROM storage_refill").fetchall()
    assert refills and all(r == ("pending", "simulated") for r in refills)              # moins de 14 jours : personne n'a encore chiffré
    assert simulator.tick(conn) == 0                                                    # rien de neuf : rien de réécrit
    assert conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == 2 * n
    later, _ = make(cfg, sim, local(2026, 10, 27, 12, 30), days=10)
    assert later.tick(conn) == 3 and conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == 2 * (n + 3)   # le niveau suit, heure après heure


def test_silo_level_in_the_database_matches_the_batch_and_returns_to_its_start_each_day(conn, cfg, sim):
    """Le niveau CALCULÉ (entrées - sorties lues par deux compteurs simulés, de même biais) revient à son départ chaque jour à la précision des compteurs près ;
    la vérité du simulateur, elle, revient exactement (tests/test_live.py)."""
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
        assert by_day[day] == pytest.approx(initial, abs=60), day


def test_restart_from_a_base_stopped_in_the_middle_of_a_day_continues_seamlessly(conn, cfg, sim):
    """Comme la base de développement : arrêtée un 25/10 à 17 h (pas à minuit), des jours plus tard on rattrape."""
    stop_ts = local(2026, 10, 24, 13).astimezone(UTC)
    ts, series = generate(cfg, sim, local(2026, 10, 22).astimezone(UTC), stop_ts + HOUR)       # `flowmon simulate` d'avant
    write_measurements(conn, ts, direct_series(cfg, series))
    write_prices(conn, ts, generate_prices(cfg, sim, ts[0], ts[-1] + HOUR)[1])
    assert last_simulated_hour(conn) == stop_ts

    simulator, _ = make(cfg, sim, local(2026, 10, 28, 6, 0, 30))
    assert simulator.tick(conn) == int((local(2026, 10, 28, 5).astimezone(UTC) - stop_ts) / HOUR)     # de 14 h le 24 à 05 h le 28
    series_db, _ = db_series(conn)
    _, whole = generate(cfg, sim, local(2026, 10, 22).astimezone(UTC), local(2026, 10, 28, 6).astimezone(UTC))
    assert series_db == direct_series(cfg, whole)
    assert count(conn, "price_hourly") == len(whole[next(iter(whole))])


def test_a_gap_of_several_weeks_is_filled_in_batches(conn, cfg, sim):
    stop_ts = local(2026, 9, 30, 23).astimezone(UTC)
    ts, series = generate(cfg, sim, stop_ts - 23 * HOUR, stop_ts + HOUR)
    write_measurements(conn, ts, direct_series(cfg, series))
    simulator, _ = make(cfg, sim, local(2026, 11, 2, 9, 0, 10), batch_hours=100)    # 33 jours : plusieurs lots
    written = simulator.tick(conn)
    assert written == int((local(2026, 11, 2, 8).astimezone(UTC) - stop_ts) / HOUR)
    # moins les heures sans données de la démo (coupure de la passerelle le 23/10 : `data_gaps`, voir tests/test_incidents.py)
    all_ts, all_series = generate(cfg, sim, stop_ts - 23 * HOUR, local(2026, 11, 2, 8).astimezone(UTC) + HOUR)
    kept = sum(v is not None for values in apply_data_gaps(cfg, sim, all_ts, direct_series(cfg, all_series)).values() for v in values)
    assert written > 700 and count(conn) == kept and kept < (24 + written) * len(sim_flows(cfg))
    hours = conn.execute(f"SELECT count(DISTINCT ts), max(ts) - min(ts) FROM measurement WHERE {DIRECT}").fetchone()
    gap = 4                                                    # les 4 h de la coupure : tous les flux calculés sont absents (les autres flux, eux, passent par des capteurs muets)
    assert hours[0] == 24 + written - gap and hours[1] == (24 + written - 1) * HOUR        # aucun autre trou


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
    direct = sim_flows(cfg)[0]["code"]                            # un flux écrit directement (calculé) : une valeur de référence d'un capteur simulé est, elle, recalculée
    conn.execute("UPDATE measurement SET quantity = 12345 WHERE ts = %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (h, direct))
    assert last_simulated_hour(conn) == h - HOUR                  # les mesures de capteur ne comptent pas comme « simulées »
    assert simulator.tick(conn) == 1                              # l'heure est « à refaire »...
    row = conn.execute("SELECT quantity, origin FROM measurement WHERE ts = %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (h, direct)).fetchone()
    assert row == (12345, "sensor")                               # ...mais rien n'est écrasé
    assert conn.execute(f"SELECT count(*) FROM measurement WHERE ts = %s AND {DIRECT}", (h,)).fetchone()[0] == len(sim_flows(cfg))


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
    while (count(conn) == 0 or standby.status != "running") and time.time() < deadline:     # le statut passe à « running » à la fin du rattrapage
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
        simulator = client.app.state.live
        for _ in range(200):                      # la dernière heure est visible dès son écriture ; les stocks (livraisons déduites) et les alertes suivent : attendre la fin de la passe
            if simulator.status == "running":
                break
            time.sleep(0.05)
        site = client.get("/api/v1/site").json()
        assert site["live"] == {"enabled": True, "mode": "simulated", "last_generated_hour": "2026-10-27T08:00:00+01:00",
                                "next_hour_at": "2026-10-27T10:00:05+01:00", "lag_hours": 0}
        # « Instant présent » = dernière heure où TOUS les flux ont une valeur : l'heure 8 h-9 h vient d'être écrite, mais le relevé manuel de l'eau de ville
        # (grâce d'1 h) et rien d'autre l'attend encore, donc l'instant présent est l'heure d'avant.
        assert site["measurements"]["current_hour"] == "2026-10-27T07:00:00+01:00"
        graph = client.get("/api/v1/graph", params={"at": "2026-10-27T08:00"}).json()
        assert graph["at"] == "2026-10-27T08:00:00+01:00"
        # tous les flux ont une valeur, sauf l'eau de ville : son relevé manuel (hebdomadaire) est attendu 1 h de grâce, l'heure reste en attente
        assert sum(1 for e in graph["edges"] if e["quantity"] is not None) == len(cfg["flows"]) - 1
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


# --------------------------------------------------------------------- sources de valeur : lot = heure par heure, pannes, bascules
GRID_FLOW, BOILER_FLOW = "reseau_elec>tableau_elec:elec", "tableau_elec>chaudiere:elec"


def snapshot(conn):
    """Tout ce que les sources écrivent, lisible et comparable : valeur de référence, séries de chaque source, relevés d'index, événements."""
    def rows(sql):
        return [tuple(round(x, 4) if isinstance(x, float) else x for x in r) for r in conn.execute(sql).fetchall()]
    return {
        "measurement": rows("""SELECT f.code, m.ts, m.quantity, m.quality, m.origin, s.code FROM measurement m JOIN flow f USING (flow_id)
                               LEFT JOIN flow_source s ON s.source_id = m.source_id ORDER BY f.code, m.ts"""),
        "values": rows("""SELECT s.code, v.ts, v.quantity, v.quality, v.origin FROM flow_source_value v JOIN flow_source s USING (source_id)
                          ORDER BY s.code, v.ts"""),
        "readings": rows("""SELECT s.code, r.ts, r.index_value FROM flow_source_reading r JOIN flow_source s USING (source_id) ORDER BY s.code, r.ts"""),
        # Bascules seulement : une DÉRIVE (kind = 'drift') est un constat fait « maintenant » sur les dernières 24 h, donc propre à l'horloge de
        # chaque calcul (un lot rejoué d'un coup ne peut pas reconstituer les épisodes qu'un suivi heure par heure aurait vus passer).
        "events": rows("""SELECT f.code, s.code, e.kind, e.started_at, e.ended_at, e.detail::text FROM flow_source_event e JOIN flow f USING (flow_id)
                          JOIN flow_source s USING (source_id) WHERE e.kind = 'fallback' ORDER BY f.code, s.code, e.started_at"""),
    }


def test_hour_by_hour_with_sources_equals_the_whole_batch_including_a_grid_outage_and_the_boiler_outages(conn, cfg, sim):
    """3 jours dont la panne du compteur réseau (3/11 8 h-15 h) et celles de la chaudière (4/11 et 5/11) : mêmes mesures de référence, mêmes séries de chaque
    source, mêmes relevés d'index, mêmes événements, que le calcul soit fait d'un coup ou une heure après l'autre."""
    first, end = local(2026, 11, 2), local(2026, 11, 6)
    batch, _ = make(cfg, sim, end + dt.timedelta(seconds=5), days=4)           # d'un coup : base vide, 4 jours en arrière
    assert batch.tick(conn) == 96
    expected = snapshot(conn)
    assert expected["events"] and any(e[1] == "cpt_reseau" for e in expected["events"])
    conn.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")

    stepwise, clock = make(cfg, sim, first + dt.timedelta(minutes=30), days=0)      # une heure après l'autre, à hh:00:05
    assert stepwise.tick(conn) == 0
    for hour in range(96):
        clock.now = (first + dt.timedelta(hours=hour + 1, seconds=5)).astimezone(UTC)
        assert stepwise.tick(conn) == 1
    result = snapshot(conn)
    for key in expected:
        assert result[key] == expected[key], key


def test_computed_flows_are_written_directly_and_no_measured_flow_has_a_value_without_a_source(conn, cfg, sim):
    simulator, _ = make(cfg, sim, local(2026, 11, 4, 12, 30), days=2)
    simulator.tick(conn)
    series, _ = db_series(conn)
    ts, truth = generate(cfg, sim, local(2026, 11, 2).astimezone(UTC), local(2026, 11, 4, 12).astimezone(UTC))
    assert series == direct_series(cfg, truth) and len(series) == 7
    # RÈGLE DE LA DÉMO (NOTES_L.md §A) : aucun flux mesuré n'a de mesure directe, sa valeur de référence vient toujours d'une source
    assert conn.execute("""SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE m.source_id IS NULL AND f.measurement_mode <> 'computed'""").fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM flow f WHERE f.active AND f.measurement_mode <> 'computed' AND NOT EXISTS (SELECT 1 FROM flow_source s WHERE s.flow_id = f.flow_id)""").fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE m.source_id IS NULL
                           AND f.code = ANY(%s)""", ([GRID_FLOW, BOILER_FLOW, "eau_ville>adoucisseur:eau_brute"],)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM measurement WHERE source_id IS NOT NULL").fetchone()[0] > 0


def reference(conn, flow, hour):
    """(quantité, origine, code de la source) de la valeur de référence d'une heure, ou None."""
    return conn.execute("""SELECT m.quantity, m.origin, s.code FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                           WHERE f.code = %s AND m.ts = %s""", (flow, hour.astimezone(UTC))).fetchone()


def open_events(conn):
    return conn.execute("""SELECT f.code, s.code, e.started_at, e.ended_at, e.detail->>'fallback_to' FROM flow_source_event e JOIN flow f USING (flow_id)
                           JOIN flow_source s USING (source_id) WHERE e.kind = 'fallback' ORDER BY e.started_at""").fetchall()


def test_a_mute_sensor_waits_its_grace_then_the_backup_takes_over_with_an_event_closed_when_it_comes_back(conn, cfg, sim):
    """Compteur réseau principal muet le 3/11 de 8 h à 15 h (délai de grâce 1 h) : attente, bascule sur le secours + événement ouvert, puis fermé."""
    simulator, clock = make(cfg, sim, local(2026, 11, 3, 7, 0, 30), days=0)
    simulator.tick(conn)
    h8, h9, h14, h15 = (local(2026, 11, 3, h) for h in (8, 9, 14, 15))
    for now in (local(2026, 11, 3, 8, 0, 5), local(2026, 11, 3, 9, 0, 5)):                 # heures 7 puis 8 terminées
        clock.now = now.astimezone(UTC)
        simulator.tick(conn)
    assert reference(conn, GRID_FLOW, local(2026, 11, 3, 7))[2] == "cpt_reseau"
    assert reference(conn, GRID_FLOW, h8) is None                                          # muet, mais le principal peut encore répondre (jusqu'à 10 h) : en attente
    assert [e for e in open_events(conn) if e[0] == GRID_FLOW] == []                       # pas encore de bascule, donc pas d'événement

    clock.now = local(2026, 11, 3, 10, 0, 5).astimezone(UTC)                              # 8 h + 1 h + 1 h de grâce = 10 h : la grâce de l'heure 8 est passée
    simulator.tick(conn)
    value, origin, source = reference(conn, GRID_FLOW, h8)
    assert source == "cpt_reseau_secours" and origin == "simulated"                         # capteur simulé : la valeur de référence l'est aussi
    assert reference(conn, GRID_FLOW, h9) is None                                          # l'heure 9 attend encore (jusqu'à 11 h)
    events = [e for e in open_events(conn) if e[0] == GRID_FLOW]
    assert events == [(GRID_FLOW, "cpt_reseau", h8.astimezone(UTC), None, "cpt_reseau_secours")]       # ouvert, première heure sans valeur = 8 h

    clock.now = local(2026, 11, 3, 15, 0, 5).astimezone(UTC)
    simulator.tick(conn)                                                                    # heures 11 à 14 : toujours muet
    assert reference(conn, GRID_FLOW, h14) is None                                         # la dernière heure muette attend sa grâce jusqu'à 16 h
    clock.now = local(2026, 11, 3, 16, 0, 5).astimezone(UTC)
    simulator.tick(conn)                                                                    # heure 15 : le capteur est revenu ; l'heure 14 bascule
    assert all(reference(conn, GRID_FLOW, local(2026, 11, 3, h))[2] == "cpt_reseau_secours" for h in range(8, 15))
    assert reference(conn, GRID_FLOW, h15)[2] == "cpt_reseau"
    events = [e for e in open_events(conn) if e[0] == GRID_FLOW]
    assert events == [(GRID_FLOW, "cpt_reseau", h8.astimezone(UTC), h15.astimezone(UTC), "cpt_reseau_secours")]


def test_the_boiler_falls_back_to_the_nominal_power_estimate_which_is_computed_and_estimated(conn, cfg, sim):
    """Compteur de la chaudière muet le 5/11 de 9 h à 17 h : l'estimation « puissance nominale » sert de référence (origin computed, qualité 1)."""
    simulator, clock = make(cfg, sim, local(2026, 11, 5, 20, 0, 30), days=1)
    simulator.tick(conn)
    for hour in range(9, 17):
        value, origin, source = reference(conn, BOILER_FLOW, local(2026, 11, 5, hour))
        assert source == "est_chaudiere_nominale" and origin == "computed"
        assert conn.execute("SELECT quality FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.ts = %s",
                            (BOILER_FLOW, local(2026, 11, 5, hour).astimezone(UTC))).fetchone()[0] == 1
    assert reference(conn, BOILER_FLOW, local(2026, 11, 5, 8))[2] == "cpt_chaudiere_elec" and reference(conn, BOILER_FLOW, local(2026, 11, 5, 17))[2] == "cpt_chaudiere_elec"
    event = [e for e in open_events(conn) if e[0] == BOILER_FLOW and e[2] == local(2026, 11, 5, 9).astimezone(UTC)]
    assert event == [(BOILER_FLOW, "cpt_chaudiere_elec", local(2026, 11, 5, 9).astimezone(UTC), local(2026, 11, 5, 17).astimezone(UTC), "est_chaudiere_nominale")]


def test_the_open_ended_outage_leaves_an_open_event_on_the_backup_sensor(conn, cfg, sim):
    """Panne sans fin du compteur principal depuis le 17/11 à 14 h : bascule en cours sur le secours, événement ouvert (démo de la bascule ouverte)."""
    simulator, clock = make(cfg, sim, local(2026, 11, 18, 9, 0, 30), days=1)
    simulator.tick(conn)
    events = [e for e in open_events(conn) if e[0] == GRID_FLOW and e[3] is None]
    assert events == [(GRID_FLOW, "cpt_reseau", local(2026, 11, 17, 14).astimezone(UTC), None, "cpt_reseau_secours")]
    assert reference(conn, GRID_FLOW, local(2026, 11, 18, 4))[2] == "cpt_reseau_secours"
    assert reference(conn, GRID_FLOW, local(2026, 11, 17, 13))[2] == "cpt_reseau"
    assert reference(conn, GRID_FLOW, local(2026, 11, 18, 8)) is None                      # la dernière heure attend son délai de grâce (1 h)


def test_the_weekly_meter_reading_is_written_when_its_time_comes_and_replaces_the_estimate(conn, cfg, sim):
    """Eau de ville : avant le relevé du lundi 8 h, la semaine est couverte par l'estimation ; le relevé arrivé, elle est réécrite d'après l'index."""
    simulator, clock = make(cfg, sim, local(2026, 11, 2, 7, 30), days=7)
    simulator.tick(conn)                                                                    # jusqu'à 7 h-8 h le lundi 2/11 (relevé du 26/10 8 h seulement)
    reading = lambda: conn.execute("""SELECT ts, index_value FROM flow_source_reading r JOIN flow_source s USING (source_id)
                                      WHERE s.code = 'rel_eau_ville_index' ORDER BY ts""").fetchall()
    assert [r[0].astimezone(TZ).strftime("%d/%m %H") for r in reading()] == ["19/10 08", "26/10 08"]        # le dernier relevé avant le début, puis celui du 26
    flow = "eau_ville>adoucisseur:eau_brute"
    assert reference(conn, flow, local(2026, 10, 30, 10))[2] == "est_eau_ville_fixe"       # semaine du 26/10 : aucun relevé de fin d'intervalle
    clock.now = local(2026, 11, 2, 8, 0, 5).astimezone(UTC)
    simulator.tick(conn)                                                                    # l'heure 7 h-8 h est terminée : le relevé de 8 h existe
    assert [r[0].astimezone(TZ).strftime("%d/%m %H") for r in reading()] == ["19/10 08", "26/10 08", "02/11 08"]
    value, origin, source = reference(conn, flow, local(2026, 10, 30, 10))
    assert source == "rel_eau_ville_index" and origin == "manual"                           # réécrite avec la consommation relevée
    consumption = sum(row[0] for row in conn.execute("""SELECT m.quantity FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                                                        WHERE f.code = %s AND s.code = 'rel_eau_ville_index' AND m.ts >= %s AND m.ts < %s""",
                                                     (flow, local(2026, 10, 26, 8).astimezone(UTC), local(2026, 11, 2, 8).astimezone(UTC))).fetchall())
    a, b = [r[1] for r in reading()][-2:]
    assert consumption == pytest.approx(b - a, abs=1e-6)
    for hour in (9, 10, 11):                                                                # après le relevé : plus de valeur manuelle, nouveau relevé attendu
        clock.now = local(2026, 11, 2, hour, 0, 5).astimezone(UTC)
        simulator.tick(conn)
    assert reference(conn, flow, local(2026, 11, 2, 8))[2] == "est_eau_ville_fixe"          # grâce d'1 h passée : l'estimation à débit fixe prend le relais
    assert [e[2:] for e in open_events(conn) if e[0] == flow and e[1] == "rel_eau_ville_index" and e[3] is None] == [
        (local(2026, 11, 2, 8).astimezone(UTC), None, "est_eau_ville_fixe")]                  # bascule ouverte jusqu'au prochain relevé


# --------------------------------------------------------------------- scénarios de la démo (NOTES_K.md) : lot = heure par heure
def prices_and_levels(conn):
    return {"prices": conn.execute("SELECT series_code, ts, price FROM price_hourly ORDER BY 1, 2").fetchall(),
            "levels": [(c, ts, round(lv, 3)) for c, ts, lv in conn.execute("SELECT entity_code, ts, level FROM storage_reading ORDER BY 1, 2").fetchall()]}


@pytest.mark.parametrize("first, days, what", [
    (dt.datetime(2026, 10, 23), 2, "coupure de la passerelle (23/10 14 h-18 h) et capteur de pose tardive"),
    (dt.datetime(2026, 11, 6), 2, "panne de la formeuse (6/11) et arrêt du compresseur (7/11 14 h -> 8/11 18 h)"),
    (dt.datetime(2026, 11, 10), 2, "jour couvert, heures sans prix (10/11 14 h-20 h), pic de prix et jour férié (11/11)"),
    (dt.datetime(2026, 11, 14), 2, "fuite d'air, dimanche ensoleillé et prix négatifs (15/11)"),
])
def test_demo_scenarios_written_hour_by_hour_equal_the_whole_batch(conn, cfg, sim, first, days, what):
    """Mêmes mesures, mêmes séries de capteurs, mêmes prix (avec leurs trous), mêmes niveaux de stock, que le calcul soit fait d'un coup ou heure après heure."""
    start = dt.datetime(first.year, first.month, first.day, tzinfo=TZ)
    end = start + dt.timedelta(days=days)
    batch, _ = make(cfg, sim, end + dt.timedelta(seconds=5), days=days)
    assert batch.tick(conn) == 24 * days
    expected, extra = snapshot(conn), prices_and_levels(conn)
    conn.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")

    stepwise, clock = make(cfg, sim, start + dt.timedelta(minutes=30), days=0)
    assert stepwise.tick(conn) == 0
    for hour in range(24 * days):
        clock.now = (start + dt.timedelta(hours=hour + 1, seconds=5)).astimezone(UTC)
        assert stepwise.tick(conn) == 1
    result = snapshot(conn)
    for key in expected:
        assert result[key] == expected[key], (what, key)
    got = prices_and_levels(conn)
    assert got["prices"] == extra["prices"], what
    assert len(got["levels"]) == len(extra["levels"]) and all(a[:2] == b[:2] and a[2] == pytest.approx(b[2], abs=0.01)         # niveau relevé : à 0,01 L près
                                                                for a, b in zip(got["levels"], extra["levels"])), what
