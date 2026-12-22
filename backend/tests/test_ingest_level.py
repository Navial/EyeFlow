"""Lectures d'un capteur de NIVEAU de stock reçues par `POST /ingest/readings` (NOTES_O.md §17.1).

Calcul pur (niveau de fin d'heure, écart maximal, facteur) : sans base. Le reste sur une VRAIE base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE,
nom en `_test`). Décor : la démo SANS ses `sources:`, dont le capteur de la citerne de mazout devient un vrai capteur (`protocol: modbus`,
`status: installed`) ; celui du silo de billes brutes reste simulé. Horloge figée au mercredi 28 octobre 2026 12 h 30 UTC. Rien ne vient du simulateur :
toutes les lectures sont posées par le test.
"""
import datetime as dt
import os
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon.config import ConfigError, parse_config, read_config
from flowmon.ingest import LEVEL, Settings, hour_value
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TANK, OIL, SENSOR = "citerne_mazout", "mazout", "niv_citerne_mazout"
ADMIN = ("lvl-admin@example.test", "lvl-admin-password")
JSON = {"Content-Type": "application/json"}
TABLES = ("audit_log sensor_reading flow_source_day flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_delivery "
          "storage_gauge storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load app_session app_user")


def at(day, hour, minute=0, second=0):
    return dt.datetime(2026, 10, day, hour, minute, second, tzinfo=UTC)


NOW = at(28, 12, 30)


# ============================================================================ calcul pur
def lv(points, hour, **settings):
    points = sorted(points)
    return hour_value([t for t, _ in points], [v for _, v in points], hour, Settings(nature=LEVEL, **settings))


def test_the_level_of_an_hour_is_the_last_reading_before_its_end_within_the_gap_times_the_factor():
    readings = [(at(28, 9, 40), 500.0), (at(28, 9, 50), 480.0), (at(28, 10, 0), 470.0), (at(28, 10, 1), 1.0)]
    assert lv(readings, at(28, 9)) == 470.0                                     # la lecture pile à 10:00 est la fin de l'heure 9 h
    assert lv(readings, at(28, 9), factor=10) == 4700.0
    assert lv(readings[:1], at(28, 9), max_gap_minutes=60) == 500.0             # sonde calme : sa dernière lecture
    assert lv(readings, at(28, 8)) is None                                      # rien dans ]8:45, 9:00]


def test_a_flickering_probe_gives_its_steady_level_whatever_the_second_the_hour_ends_on():
    """Citerne de Fixolite, 22/12/2026 : 65 %, puis 68 à 75 % pendant une à trois secondes, puis 65 %. La dernière lecture valait 250 à 2 500 L de trop."""
    flicker = [(30, 28, 65), (30, 32, 69), (30, 34, 65), (30, 54, 69), (30, 55, 65), (31, 40, 69), (31, 41, 65), (31, 43, 69), (31, 44, 65), (31, 55, 68),
               (31, 56, 66), (32, 4, 68), (32, 5, 75), (32, 6, 65), (32, 8, 69), (32, 9, 65), (32, 52, 70), (32, 53, 65), (32, 54, 68), (32, 57, 65)]
    for end in range(34, 180):                                                  # l'heure peut finir sur n'importe quelle seconde, saut compris
        shift = dt.timedelta(minutes=60 - 30, seconds=-end)
        points = [(at(28, 9) + dt.timedelta(minutes=m, seconds=s) + shift, float(v)) for m, s, v in flicker]
        assert lv(points, at(28, 9), factor=250) == 16250.0, end


def test_a_reading_older_than_max_gap_before_the_end_gives_no_level_never_zero():
    readings = [(at(28, 9, 45), 500.0)]
    assert lv(readings, at(28, 9)) is None                                      # 10:00 - 15 min = 9:45 : borne exclue
    assert lv(readings, at(28, 9), max_gap_minutes=16) == 500.0
    assert lv([(at(28, 9, 10), 0.0)], at(28, 9), max_gap_minutes=60) == 0.0     # un niveau nul lu est une valeur, pas une absence


# ============================================================================ base
def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        cur = conn.execute(query, params or None)
        return cur.fetchall() if cur.description else []


def _drop_project_schemas(conn):
    for (name,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
        conn.execute(f'DROP SCHEMA "{name}" CASCADE')
    conn.execute("DELETE FROM project WHERE NOT is_default")


def demo(**level_sensor):
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    tank = next(e for e in raw["entities"] if e["code"] == TANK)
    tank["level_sensor"] = {"code": SENSOR, "protocol": "modbus", "status": "installed", "model": "Sonde d'essai", **level_sensor}
    return raw


def write(path, raw):
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    path = tmp_path_factory.mktemp("lvl") / "usine.yaml"
    write(path, demo())
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        _drop_project_schemas(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    with TestClient(app) as admin:
        assert admin.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        admin.app.state.clock = lambda: NOW
        token = admin.post("/api/v1/ingest/tokens", json={"name": "Home Assistant (essai)"}).json()["token"]
        yield {"admin": admin, "anon": TestClient(app), "token": token, "path": path}
    with psycopg.connect(URL, autocommit=True) as conn:
        _drop_project_schemas(conn)


def push(setup, readings, token=None):
    body = {"readings": [{"sensor": c, "ts": t.isoformat(), "value": v} for c, t, v in readings]}
    r = setup["anon"].post("/api/v1/ingest/readings", json=body, headers={"Authorization": f"Bearer {token or setup['token']}"})
    assert r.status_code == 200, r.text
    return r.json()


def levels(day=None):
    rows = sql("SELECT ts, level, origin FROM storage_reading WHERE entity_code = %s AND resource_code = %s ORDER BY ts", (TANK, OIL))
    return {r["ts"].astimezone(UTC): (r["level"], r["origin"]) for r in rows if day is None or r["ts"].astimezone(UTC).day == day}


@needs_db
def test_end_of_hour_levels_are_written_and_an_hour_without_a_close_reading_has_no_row(setup):
    out = push(setup, [(SENSOR, at(20, 6), 2100.0), (SENSOR, at(20, 6, 58), 2000.0), (SENSOR, at(20, 7, 50), 1990.0), (SENSOR, at(20, 8, 30), 1980.0)])
    assert out == {"accepted": 4, "duplicates": 0, "updated": 0, "rejected": []}
    assert levels(20) == {at(20, 5): (2100.0, "sensor"),                       # 6:00 pile = fin de l'heure 5 h
                          at(20, 6): (2000.0, "sensor"),                       # 6:58
                          at(20, 7): (1990.0, "sensor")}                       # 7:50 ; 8 h : 8:30 est à 30 min de 9:00 -> AUCUNE ligne (jamais 0)
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = %s", (SENSOR,))[0]["n"] == 4
    assert sql("SELECT count(*) AS n FROM measurement m JOIN flow f USING (flow_id) WHERE f.to_entity = %s", (TANK,))[0]["n"] == 0   # aucune hausse : pas de plein


@needs_db
def test_a_late_reading_completes_an_hour_and_a_correction_recomputes_it_and_a_replay_changes_nothing(setup):
    push(setup, [(SENSOR, at(21, 6, 55), 1800.0)])
    assert levels(21) == {at(21, 6): (1800.0, "sensor")}
    out = push(setup, [(SENSOR, at(21, 7, 59), 1790.0)])                           # tardive : complète l'heure 7 h
    assert out["accepted"] == 1 and levels(21)[at(21, 7)] == (1790.0, "sensor")
    out = push(setup, [(SENSOR, at(21, 6, 55), 1810.0)])                           # correction de la lecture de 6:55
    assert (out["accepted"], out["updated"]) == (0, 1) and levels(21)[at(21, 6)] == (1810.0, "sensor")
    out = push(setup, [(SENSOR, at(21, 6, 55), 1810.0), (SENSOR, at(21, 7, 59), 1790.0)])
    assert (out["accepted"], out["duplicates"], out["updated"]) == (0, 2, 0) and len(levels(21)) == 2
    push(setup, [(SENSOR, at(21, 7, 30), 1795.0)])                                 # plus tôt que 7:59 : la dernière lecture de l'heure reste 7:59
    assert levels(21)[at(21, 7)] == (1790.0, "sensor")


@needs_db
def test_the_hour_in_progress_is_never_written(setup):
    push(setup, [(SENSOR, at(28, 11, 59), 1500.0), (SENSOR, at(28, 12, 20), 1495.0)])
    assert levels(28) == {at(28, 11): (1500.0, "sensor")}                         # 12 h -> 13 h n'est pas terminée (12:30)


@needs_db
def test_a_rising_level_is_detected_as_a_refill_to_price(setup):
    readings = [(SENSOR, at(19, h, 59), 2000.0 - 10 * (h - 8)) for h in range(8, 10)] + [(SENSOR, at(19, h, 59), 6000.0 - 10 * (h - 10)) for h in range(10, 13)]
    push(setup, readings)
    assert levels(19)[at(19, 9)][0] == 1990.0 and levels(19)[at(19, 10)][0] == 6000.0
    refills = sql("SELECT * FROM storage_refill WHERE entity_code = %s ORDER BY ts", (TANK,))
    assert len(refills) == 1
    refill = refills[0]
    assert refill["ts"].astimezone(UTC) == at(19, 10) and refill["status"] == "pending" and refill["origin"] == "detected"
    assert refill["quantity"] == pytest.approx(4010.0) and (refill["level_before"], refill["level_after"]) == (1990.0, 6000.0)   # hausse, aucune sortie mesurée
    delivery = sql("""SELECT m.ts, m.quantity, m.origin FROM measurement m JOIN flow f USING (flow_id)
                      WHERE f.from_entity = 'fournisseur_mazout' AND f.to_entity = %s""", (TANK,))
    assert [(r["ts"].astimezone(UTC), r["origin"]) for r in delivery] == [(at(19, 10), "computed")]
    push(setup, readings)                                                          # rejouer : aucun second plein
    assert len(sql("SELECT refill_id FROM storage_refill WHERE entity_code = %s", (TANK,))) == 1
    listed = setup["admin"].get("/api/v1/storage/refills?status=pending").json()                 # la fenêtre « prix à saisir » le voit
    assert listed["meta"]["pending"] == 1 and len(listed["rows"]) == 1


@needs_db
def test_a_real_level_replaces_a_simulated_row_but_never_a_manual_one(setup):
    sql("""INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES
           (%s, %s, %s, 111, 'simulated'), (%s, %s, %s, 222, 'manual')""", (TANK, OIL, at(17, 6), TANK, OIL, at(17, 7)))
    push(setup, [(SENSOR, at(17, 6, 59), 1500.0), (SENSOR, at(17, 7, 59), 1490.0), (SENSOR, at(17, 8, 59), 1480.0)])
    assert levels(17) == {at(17, 6): (1500.0, "sensor"), at(17, 7): (222.0, "manual"), at(17, 8): (1480.0, "sensor")}


@needs_db
def test_refused_readings_simulated_sensor_negative_level_and_another_factorys_token(setup):
    out = push(setup, [("niv_silo_pse_brut", at(22, 6), 10.0), (SENSOR, at(22, 6), -1.0), (SENSOR, at(22, 6, 1), 0.0)])
    assert [(r["index"], r["sensor"], r["reason"]) for r in out["rejected"]] == [(0, "niv_silo_pse_brut", "not_ingestable"), (1, SENSOR, "bad_value")]
    assert out["accepted"] == 1                                                    # niveau 0 : une vraie valeur
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'niv_silo_pse_brut'")[0]["n"] == 0
    admin = setup["admin"]
    made = admin.post("/api/v1/projects", json={"name": "Usine niveau B", "copy_from": "usine_demo", "copy_resources": True}, headers=JSON)
    assert made.status_code == 201, made.text
    code = made.json()["code"]
    token_b = admin.post(f"/api/v1/ingest/tokens?project={code}", json={"name": "B"}, headers=JSON).json()["token"]
    before = sql("SELECT count(*) AS n FROM sensor_reading")[0]["n"]
    out_b = push(setup, [(SENSOR, at(22, 7), 10.0)], token=token_b)               # le capteur de la citerne n'existe pas dans l'usine B
    assert out_b["accepted"] == 0 and [r["reason"] for r in out_b["rejected"]] == ["unknown_sensor"]
    assert sql("SELECT count(*) AS n FROM sensor_reading")[0]["n"] == before
    assert admin.post(f"/api/v1/projects/{code}/delete", json={"confirm": code, "password": ADMIN[1]}, headers=JSON).status_code == 204


@needs_db
def test_get_sensors_lists_the_level_sensor_with_its_kind_stock_and_state(setup):
    rows = {r["code"]: r for r in setup["admin"].get("/api/v1/sensors").json()}
    lvl, sim = rows[SENSOR], rows["niv_silo_pse_brut"]
    assert (lvl["kind"], lvl["level_entity"], lvl["level_resource"], lvl["flow_code"]) == ("level", TANK, OIL, None)
    assert lvl["ingestable"] is True and lvl["state"] == "ok" and lvl["factor"] == 1 and lvl["max_gap_minutes"] == 15
    assert lvl["nature"] is None and lvl["rollover"] is None and lvl["reading_count"] > 0
    assert lvl["last_reading"]["ts"].startswith("2026-10-28T13:20")               # heure locale (UTC+1)
    assert lvl["last_hour"].startswith("2026-10-28T12:00")                        # niveau de fin d'heure de 11 h UTC
    assert sim["kind"] == "level" and sim["ingestable"] is False and sim["state"] is None and sim["factor"] is None
    assert all(r["kind"] == "flow" for r in rows.values() if r["flow_code"])


@needs_db
def test_changing_factor_or_max_gap_in_the_factory_file_recomputes_the_levels(setup):
    path = setup["path"]

    def load(**level_sensor):
        write(path, demo(**level_sensor))
        with psycopg.connect(URL, autocommit=True) as conn, conn.transaction():
            apply_config(conn, read_config(path), now=NOW)

    load(factor=2)
    row = sql("SELECT factor, max_gap_minutes, rollover FROM sensor WHERE code = %s", (SENSOR,))[0]
    assert (row["factor"], row["max_gap_minutes"], row["rollover"]) == (2.0, 15, None)
    assert levels(20) == {at(20, 5): (4200.0, "sensor"), at(20, 6): (4000.0, "sensor"), at(20, 7): (3980.0, "sensor")}
    assert levels(17)[at(17, 7)] == (222.0, "manual")                             # une ligne manuelle n'est jamais recalculée
    load(factor=2, max_gap_minutes=5)                                              # 6:58 et 6:00 restent dans les 5 min ; 7:50 non
    assert levels(20) == {at(20, 5): (4200.0, "sensor"), at(20, 6): (4000.0, "sensor")}
    load()                                                                         # retour aux défauts
    assert levels(20) == {at(20, 5): (2100.0, "sensor"), at(20, 6): (2000.0, "sensor"), at(20, 7): (1990.0, "sensor")}


def test_the_level_sensor_settings_are_validated_in_the_factory_file():
    def check(**level_sensor):
        parse_config(yaml.safe_dump(demo(**level_sensor), allow_unicode=True, sort_keys=False).encode())

    check(factor=0.01, max_gap_minutes=30)                                         # valide
    for bad, word in (({"factor": 0}, "factor"), ({"factor": "2"}, "factor"), ({"max_gap_minutes": 0}, "max_gap_minutes"),
                      ({"nature": "index"}, "nature"), ({"rollover": 1000}, "rollover")):
        with pytest.raises(ConfigError, match=word):
            check(**bad)


@needs_db
def test_a_level_sensor_that_talks_is_real_data_of_the_factory(setup):
    """Une usine dont seul le capteur de niveau de la citerne est branché a déjà une donnée réelle : les estimations des autres flux
    (profil, débit fixe) peuvent alors démarrer, mais jamais avant ce premier niveau."""
    from flowmon import sources
    push(setup, [(SENSOR, at(16, 6, 59), 1500.0)])
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        first = sources.first_real_hour(conn)
    assert first is not None and first == min(levels())                          # la plus ancienne ligne de niveau (aucune mesure réelle ne la précède)
    assert sql("SELECT count(*) AS n FROM measurement WHERE origin <> 'computed'")[0]["n"] == 0


@needs_db
def test_a_level_sensor_that_talks_makes_the_data_fresh(setup):
    """« En direct » : un niveau reçu pour la dernière heure terminée compte comme une donnée réelle, même sans aucune mesure de flux."""
    from flowmon.api import routes_core
    push(setup, [(SENSOR, at(16, 6, 59), 1500.0)])
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        assert sql("SELECT count(*) AS n FROM measurement WHERE origin <> 'computed'")[0]["n"] == 0
        assert routes_core.last_real_ts(conn) == max(levels())
