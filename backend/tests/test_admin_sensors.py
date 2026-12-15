"""Administration > Capteurs : ajouter, régler et retirer un capteur (`POST|PUT|DELETE /sensors`), capteur d'un flux ou du niveau d'un stock.

Base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE, nom en `_test`), comme `test_ingest_level.py`. Décor : la démo SANS ses `sources:` ; la citerne de mazout a un
vrai capteur de niveau (`niv_citerne_mazout`, déclaré par le fichier), le stock de sel n'en a pas. Horloge figée au mercredi 28 octobre 2026 12 h 30 UTC.
"""
import datetime as dt
import os
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TANK, OIL, TANK_SENSOR = "citerne_mazout", "mazout", "niv_citerne_mazout"
SALT, SALT_RES = "stock_sel", "sel"
JSON = {"Content-Type": "application/json"}
ADMIN = ("adm-sensors@example.test", "adm-sensors-password")
VIEWER = ("adm-viewer@example.test", "adm-viewer-password")
TABLES = ("audit_log sensor_reading flow_source_day flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_delivery "
          "storage_gauge storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load app_session app_user")


def at(day, hour, minute=0):
    return dt.datetime(2026, 10, day, hour, minute, tzinfo=UTC)


NOW = at(28, 12, 30)


def demo():
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    tank = next(e for e in raw["entities"] if e["code"] == TANK)
    tank["level_sensor"] = {"code": TANK_SENSOR, "protocol": "modbus", "status": "installed", "model": "Sonde d'essai", "factor": 10}
    return raw


def config_of(raw, folder):
    path = folder / "variante.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return read_config(path)


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        cur = conn.execute(query, params or None)
        return cur.fetchall() if cur.description else []


pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    path = tmp_path_factory.mktemp("adm") / "usine.yaml"
    path.write_text(yaml.safe_dump(demo(), allow_unicode=True, sort_keys=False), encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        for (schema,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
            conn.execute(f'DROP SCHEMA "{schema}" CASCADE')
        conn.execute("DELETE FROM project WHERE NOT is_default")
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        create_user(conn, email=VIEWER[0], password=VIEWER[1], display_name="Lecteur", role="viewer", status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    with TestClient(app) as admin, TestClient(app) as viewer:
        assert admin.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        assert viewer.post("/api/v1/auth/login", json={"email": VIEWER[0], "password": VIEWER[1]}).status_code == 200
        admin.app.state.clock = lambda: NOW
        token = admin.post("/api/v1/ingest/tokens", json={"name": "essai"}).json()["token"]
        yield {"admin": admin, "viewer": viewer, "anon": TestClient(app), "token": token, "path": path}
    with psycopg.connect(URL, autocommit=True) as conn:
        for (schema,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
            conn.execute(f'DROP SCHEMA "{schema}" CASCADE')


def push(setup, readings):
    body = {"readings": [{"sensor": c, "ts": t.isoformat(), "value": v} for c, t, v in readings]}
    r = setup["anon"].post("/api/v1/ingest/readings", json=body, headers={"Authorization": f"Bearer {setup['token']}"})
    assert r.status_code == 200, r.text
    return r.json()


def listed(setup, code):
    return next((s for s in setup["admin"].get("/api/v1/sensors").json() if s["code"] == code), None)


def a_measured_flow():
    return sql("SELECT code FROM flow WHERE active AND measurement_mode <> 'computed' AND usage <> 'storage' ORDER BY flow_id LIMIT 1")[0]["code"]


# ============================================================================ capteur du niveau d'un stock
@needs_db
def test_a_level_sensor_is_added_on_a_stock_without_one_and_listed(setup):
    r = setup["admin"].post("/api/v1/sensors", json={"code": "niv_sel", "entity": SALT, "model": "Sonde sel", "protocol": "other", "factor": 8, "max_gap_minutes": 90})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["kind"], body["level_entity"], body["level_resource"], body["status"], body["protocol"]) == ("level", SALT, SALT_RES, "installed", "other")
    assert (body["factor"], body["max_gap_minutes"], body["state"], body["ingestable"]) == (8, 90, "never", True)
    assert sql("SELECT origin FROM sensor WHERE code = 'niv_sel'")[0]["origin"] == "app"
    assert listed(setup, "niv_sel")["model"] == "Sonde sel"
    audit = sql("SELECT action FROM audit_log WHERE action = 'config.sensor_add'")
    assert len(audit) == 1


@needs_db
def test_the_added_level_sensor_receives_readings_with_its_own_settings(setup):
    out = push(setup, [("niv_sel", at(20, 6, 40), 50.0)])
    assert out["accepted"] == 1 and out["rejected"] == []
    # 6:40 : à 20 min de 7:00, dans l'écart de 90 min -> niveau de l'heure 6 h = 50 x 8
    assert sql("SELECT level FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND ts = %s", (SALT, SALT_RES, at(20, 6)))[0]["level"] == 400.0


@needs_db
def test_changing_the_max_gap_and_the_factor_recomputes_the_hours_already_received(setup):
    push(setup, [(TANK_SENSOR, at(21, 6, 20), 100.0)])                               # 40 min avant 7:00 : écart du fichier (15 min) dépassé
    assert sql("SELECT level FROM storage_reading WHERE entity_code = %s AND ts = %s", (TANK, at(21, 6))) == []
    r = setup["admin"].put(f"/api/v1/sensors/{TANK_SENSOR}", json={"max_gap_minutes": 60})
    assert r.status_code == 200, r.text
    assert r.json()["max_gap_minutes"] == 60
    assert sql("SELECT level FROM storage_reading WHERE entity_code = %s AND ts = %s", (TANK, at(21, 6)))[0]["level"] == 1000.0      # 100 x factor 10
    r = setup["admin"].put(f"/api/v1/sensors/{TANK_SENSOR}", json={"factor": 250})
    assert r.status_code == 200 and r.json()["factor"] == 250
    assert sql("SELECT level FROM storage_reading WHERE entity_code = %s AND ts = %s", (TANK, at(21, 6)))[0]["level"] == 25000.0
    row = sql("SELECT origin, max_gap_minutes FROM sensor WHERE code = %s", (TANK_SENSOR,))[0]
    assert (row["origin"], row["max_gap_minutes"]) == ("app", 60)                       # modifié ici : le fichier n'y touchera plus
    edits = sql("SELECT details FROM audit_log WHERE action = 'config.sensor_edit' ORDER BY audit_id")
    assert edits[0]["details"]["changes"] == {"max_gap_minutes": [15, 60]}


@needs_db
def test_a_sensor_set_in_the_app_is_not_overwritten_nor_removed_by_reloading_the_factory_file(setup):
    cfg = read_config(setup["path"])
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            summary = apply_config(conn, cfg)
    assert any(TANK_SENSOR in w for w in summary["warnings"])
    row = sql("SELECT factor, max_gap_minutes, status FROM sensor WHERE code = %s", (TANK_SENSOR,))[0]
    assert (row["factor"], row["max_gap_minutes"], row["status"]) == (250, 60, "installed")
    raw = demo()                                                                       # le fichier perd le capteur de la citerne ET ne connaît pas niv_sel
    next(e for e in raw["entities"] if e["code"] == TANK).pop("level_sensor")
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            apply_config(conn, config_of(raw, setup["path"].parent))
    assert {r["code"]: r["status"] for r in sql("SELECT code, status FROM sensor WHERE code IN (%s, 'niv_sel')", (TANK_SENSOR,))} == {TANK_SENSOR: "installed", "niv_sel": "installed"}


@needs_db
def test_a_stock_has_one_level_sensor_and_codes_are_unique(setup):
    admin = setup["admin"]
    r = admin.post("/api/v1/sensors", json={"code": "autre_niv_sel", "entity": SALT})
    assert r.status_code == 409 and r.json()["code"] == "stock_has_sensor"
    r = admin.post("/api/v1/sensors", json={"code": "niv_sel", "entity": "silo_pse_brut"})
    assert r.status_code == 409 and r.json()["code"] == "code_taken"
    r = admin.post("/api/v1/sensors", json={"code": "x", "entity": "tableau_elec"})
    assert r.status_code == 422                                                         # pas un stock
    r = admin.post("/api/v1/sensors", json={"code": "x", "entity": "inconnu"})
    assert r.status_code == 404
    assert admin.post("/api/v1/sensors", json={"code": "x y", "entity": SALT}).status_code == 422                 # espace dans le code
    assert admin.post("/api/v1/sensors", json={"code": "x"}).status_code == 422                                  # ni flux ni stock
    assert admin.post("/api/v1/sensors", json={"code": "x", "flow": "a", "entity": SALT}).status_code == 422     # les deux


@needs_db
def test_wrong_settings_are_refused_with_the_reason(setup):
    admin = setup["admin"]
    for body in ({"factor": 0}, {"factor": -1}, {"max_gap_minutes": 0}, {"max_gap_minutes": 1.5}, {"status": "planned"}, {"status": "removed"}, {"protocol": "wifi"},
                 {"nature": "rate"}, {"rollover": 100}):
        r = admin.put("/api/v1/sensors/niv_sel", json=body)
        assert r.status_code == 422, (body, r.text)
    assert admin.put("/api/v1/sensors/inconnu", json={}).status_code == 404
    assert listed(setup, "niv_sel")["factor"] == 8


@needs_db
def test_a_sensor_can_be_declared_faulty_then_back_in_service(setup):
    admin = setup["admin"]
    r = admin.put("/api/v1/sensors/niv_sel", json={"status": "faulty", "model": "Sonde sel v2"})
    assert r.status_code == 200 and (r.json()["status"], r.json()["model"]) == ("faulty", "Sonde sel v2")
    assert admin.put("/api/v1/sensors/niv_sel", json={"status": "installed"}).json()["status"] == "installed"


@needs_db
def test_removing_a_level_sensor_keeps_its_data_and_is_idempotent(setup):
    admin = setup["admin"]
    assert admin.delete("/api/v1/sensors/niv_sel", headers=JSON).status_code == 204
    assert listed(setup, "niv_sel")["status"] == "removed"
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'niv_sel'")[0]["n"] == 1
    assert admin.delete("/api/v1/sensors/niv_sel", headers=JSON).status_code == 204
    assert len(sql("SELECT 1 FROM audit_log WHERE action = 'config.sensor_delete'")) == 1
    assert admin.put("/api/v1/sensors/niv_sel", json={"factor": 2}).status_code == 409                     # retiré : on ne le règle plus
    r = admin.post("/api/v1/sensors", json={"code": "niv_sel_bis", "entity": SALT})                           # le stock est libre à nouveau
    assert r.status_code == 201


# ============================================================================ capteur d'un flux
@needs_db
def test_a_flow_sensor_is_added_set_and_removed_through_its_source(setup):
    admin, flow = setup["admin"], a_measured_flow()
    r = admin.post("/api/v1/sensors", json={"code": "cpt_essai", "flow": flow, "model": "Compteur d'essai", "nature": "rate", "factor": 0.5, "max_gap_minutes": 30})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["kind"], body["flow_code"], body["status"], body["nature"], body["factor"], body["max_gap_minutes"]) == ("flow", flow, "installed", "rate", 0.5, 30)
    assert sql("SELECT kind, status, origin FROM flow_source WHERE code = 'cpt_essai'") == [{"kind": "sensor", "status": "active", "origin": "app"}]
    r = admin.put("/api/v1/sensors/cpt_essai", json={"max_gap_minutes": 45, "model": "Compteur v2"})
    assert r.status_code == 200 and (r.json()["max_gap_minutes"], r.json()["model"]) == (45, "Compteur v2")
    r = admin.put("/api/v1/sensors/cpt_essai", json={"status": "faulty"})
    assert r.status_code == 200 and r.json()["status"] == "faulty"
    assert admin.delete("/api/v1/sensors/cpt_essai", headers=JSON).status_code == 204
    assert listed(setup, "cpt_essai")["status"] == "removed"
    assert sql("SELECT status FROM flow_source WHERE code = 'cpt_essai'")[0]["status"] == "retired"


@needs_db
def test_a_flow_sensor_on_a_computed_flow_or_an_unknown_flow_is_refused(setup):
    admin = setup["admin"]
    computed = sql("SELECT code FROM flow WHERE measurement_mode = 'computed' AND active LIMIT 1")[0]["code"]
    assert admin.post("/api/v1/sensors", json={"code": "cpt_calc", "flow": computed}).status_code == 422
    assert admin.post("/api/v1/sensors", json={"code": "cpt_nulle", "flow": "nexiste:pas"}).status_code == 404
    assert listed(setup, "cpt_calc") is None


@needs_db
def test_a_sensor_which_leaves_the_factory_file_is_removed_with_its_source(setup):
    flow = a_measured_flow()
    raw = demo()
    target = next(f for f in raw["flows"] if f.get("code", f"{f['from']}>{f['to']}:{f['resource']}") == flow)
    target["sources"] = [{"code": "cpt_du_fichier", "kind": "sensor", "protocol": "other", "status": "installed", "nature": "rate"}]
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            apply_config(conn, config_of(raw, setup["path"].parent))
    assert listed(setup, "cpt_du_fichier")["status"] == "installed"
    target.pop("sources")
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            apply_config(conn, config_of(raw, setup["path"].parent))
    assert listed(setup, "cpt_du_fichier")["status"] == "removed"
    assert sql("SELECT status FROM flow_source WHERE code = 'cpt_du_fichier'")[0]["status"] == "retired"


# ============================================================================ droits
@needs_db
def test_only_who_can_edit_the_configuration_may_add_set_or_remove_a_sensor(setup):
    for client, wanted in ((setup["anon"], 401), (setup["viewer"], 403)):
        assert client.post("/api/v1/sensors", json={"code": "z", "entity": SALT}).status_code == wanted
        assert client.put(f"/api/v1/sensors/{TANK_SENSOR}", json={"factor": 3}).status_code == wanted
        assert client.delete(f"/api/v1/sensors/{TANK_SENSOR}", headers=JSON).status_code == wanted
    assert listed(setup, TANK_SENSOR)["factor"] == 250
