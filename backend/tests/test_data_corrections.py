"""Tests de la vue « Données » : valeurs horaires brutes, corrections, rétablissement (NOTES_N.md §7.4), sur une VRAIE base PostgreSQL de test.

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : la base visée est VIDÉE (son nom doit finir par `_test`).

La démo sert de décor SANS ses `sources:` ; une semaine régulière est écrite ici (lundi 5 octobre 2026 0 h locale -> dimanche 11, heure d'été UTC+2) :
* F1 `tableau_elec>osmoseur:elec` : flux AVEC sources (capteur `cpt_main` à 10 par heure + estimation `est_fixed` à 8), résolu par `sources.refresh_all` ;
* F4 `tableau_elec>formeuse:elec` : flux DIRECT (10 par heure, origine `simulated`, sans source), l'heure 50 est un TROU ;
* `compresseur>fuites_air:air` : flux `computed` (refusé).
Le routeur `routes_data` est ajouté ici à l'application si le chef de projet ne l'a pas encore enregistré.
"""
import datetime as dt
import json
import os
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

pytest.importorskip("fastapi")

from fastapi import Depends  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import corrections, sources  # noqa: E402
from flowmon.api import routes_data  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.api.auth_deps import ApiError, require_permission  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("measurement_correction flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement "
          "price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user audit_log")
ADMIN = ("data-admin@example.test", "data-admin-password")
PASSWORD = "data-password-1"
H0 = dt.datetime(2026, 10, 4, 22, tzinfo=dt.timezone.utc)          # lundi 5 octobre 2026, 00:00 heure locale (UTC+2)
HOURS = 168
F1, F4 = "tableau_elec>osmoseur:elec", "tableau_elec>formeuse:elec"
COMPUTED_FLOW = "compresseur>fuites_air:air"
GAP = 50                                                            # heure sans valeur de F4
LATE = dt.datetime(2026, 12, 31, tzinfo=dt.timezone.utc)            # « maintenant » du résolveur : tout est échu
JSON_HEADERS = {"Content-Type": "application/json"}
BRUSSELS = ZoneInfo("Europe/Brussels")


def h(n: int) -> dt.datetime:
    return H0 + dt.timedelta(hours=n)


def local(n: int) -> str:
    return h(n).astimezone(BRUSSELS).isoformat()


def lq(n: int) -> str:
    """`local(n)` encodé pour une URL (le `+` du décalage deviendrait une espace)."""
    return quote(local(n))


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = read_config(path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        for role in ("manager", "viewer", "ouvrier"):
            create_user(conn, email=f"data-{role}@example.test", password=PASSWORD, display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, cfg)
        conn.execute(
            """INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
               SELECT g, f.flow_id, 10, 0, 'simulated' FROM flow f, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
               WHERE f.active AND f.code <> %s""", (h(0), h(HOURS - 1), F1))
        conn.execute("DELETE FROM measurement WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts = %s", (F4, h(GAP)))
        _seed_f1(conn)
    application = create_app(URL, auth=AuthSettings(enabled=True))
    if not any(getattr(r, "path", "") == "/api/v1/data/hours" for r in application.routes):
        application.include_router(routes_data.router, prefix="/api/v1", dependencies=[Depends(require_permission("data.read"))])
    return application


def _seed_f1(conn):
    """F1 : un capteur (10 par heure) prioritaire, une estimation à débit fixe (8) en secours ; la référence = le capteur."""
    sensor = conn.execute("INSERT INTO sensor (code, flow_id, model, protocol, status) SELECT 'cpt_main', flow_id, 'Compteur', 'modbus', 'installed' "
                          "FROM flow WHERE code = %s RETURNING sensor_id", (F1,)).fetchone()[0]
    sid = conn.execute("""INSERT INTO flow_source (code, flow_id, kind, name, sensor_id, priority, status, stale_after_hours, origin)
                          SELECT 'cpt_main', flow_id, 'sensor', 'Compteur principal', %s, 1, 'active', 3, 'app' FROM flow WHERE code = %s
                          RETURNING source_id""", (sensor, F1)).fetchone()[0]
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, name, method, params, priority, status, stale_after_hours, origin)
                    SELECT 'est_fixed', flow_id, 'estimate', 'Débit fixe', 'fixed_rate', '{"quantity_per_hour": 8}'::jsonb, 2, 'active', 3, 'app'
                    FROM flow WHERE code = %s""", (F1,))
    conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
                    SELECT %s, g, 10, 0, 'sensor' FROM generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g""", (sid, h(0), h(HOURS - 1)))
    sources.refresh_all(conn, h(0), h(HOURS), now=LATE, flow_codes=[F1])


def login(app, email, password):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def admin(app):
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        yield c


@pytest.fixture(scope="module")
def roles(app, admin):
    return {role: login(app, f"data-{role}@example.test", PASSWORD) for role in ("manager", "viewer", "ouvrier")}


@pytest.fixture(autouse=True)
def clean(app):
    """Chaque test repart de l'état d'origine : mesures, corrections et journal remis en place (TRUNCATE : `audit_log` refuse DELETE)."""
    yield
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DROP TRIGGER IF EXISTS test_compressed ON measurement")
        conn.execute("TRUNCATE measurement_correction, audit_log RESTART IDENTITY")
        conn.execute("DELETE FROM measurement WHERE flow_id IN (SELECT flow_id FROM flow WHERE code IN (%s, %s))", (F1, F4))
        conn.execute(
            """INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
               SELECT g, f.flow_id, 10, 0, 'simulated' FROM flow f, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
               WHERE f.code = %s AND g <> %s""", (h(0), h(HOURS - 1), F4, h(GAP)))
        conn.execute("UPDATE flow_source_value SET quantity = 10 WHERE source_id = (SELECT source_id FROM flow_source WHERE code = 'cpt_main')")
        sources.refresh_all(conn, h(0), h(HOURS), now=LATE, flow_codes=[F1])


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


def row(flow, n):
    """Ligne `measurement` de l'heure n du flux (ou None)."""
    rows = sql("SELECT quantity, quality, origin, source_id FROM measurement WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts = %s", (flow, h(n)))
    return rows[0] if rows else None


def source_series():
    return sql("SELECT source_id, ts, quantity, quality, origin FROM flow_source_value ORDER BY source_id, ts")


def post(client, url, body, status=201):
    r = client.post("/api/v1" + url, json=body, headers=JSON_HEADERS)
    assert r.status_code == status, f"POST {url} -> {r.status_code} {r.text[:500]}"
    return r.json()


def get(client, url, status=200):
    r = client.get("/api/v1" + url)
    assert r.status_code == status, f"GET {url} -> {r.status_code} {r.text[:500]}"
    return r.json()


def correct(client, flow, n, quantity, reason="capteur bloqué", status=201):
    return post(client, "/data/corrections", {"flow": flow, "t": local(n), "quantity": quantity, "reason": reason}, status)


def error_code(client, body, status):
    r = client.post("/api/v1/data/corrections", json=body, headers=JSON_HEADERS)
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    return r.json()["code"]


# ============================================================================ schéma
def test_migration_021_and_schema_section_12_are_identical_and_per_project():
    migration = (ROOT / "db" / "migrations" / "021_measurement_correction.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    assert migration.split("\n\n", 1)[1].strip() in schema
    assert "\r" not in migration
    from flowmon import projects
    assert "021_measurement_correction.sql" not in projects.GLOBAL_MIGRATIONS
    assert schema.index("SECTION 12") > schema.index("[[GLOBAL:END]]")           # hors du bloc des tables communes


def test_migration_is_idempotent_and_one_active_correction_per_hour(app):
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        apply_migrations(conn)
        fid = conn.execute("SELECT flow_id FROM flow WHERE code = %s", (F4,)).fetchone()[0]
        ins = "INSERT INTO measurement_correction (flow_id, ts, new_quantity, reason, status) VALUES (%s, %s, 1, 'un motif', %s)"
        conn.execute(ins, (fid, h(1), "active"))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(ins, (fid, h(1), "active"))
        conn.execute(ins, (fid, h(1), "superseded"))                                 # l'index n'est partiel que sur `active`
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO measurement_correction (flow_id, ts, new_quantity, reason) VALUES (%s, %s, -1, 'un motif')", (fid, h(2)))
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO measurement_correction (flow_id, ts, new_quantity, reason) VALUES (%s, %s, 1, '   a   ')", (fid, h(2)))


# ============================================================================ heures : alignement (sans base)
@pytest.mark.parametrize("zone,text,ok", [
    ("Europe/Brussels", "2026-10-05T10:00", True),
    ("Europe/Brussels", "2026-10-05T10:30", False),
    ("Europe/Brussels", "2026-10-05T08:00:00+00:00", True),             # 10 h locale
    ("Europe/Brussels", "2026-10-05T10:00:00+05:30", False),            # 06:30 locale
    ("Asia/Kolkata", "2026-10-05T10:00", True),                          # décalage +5:30 : l'heure locale pleine tombe sur :30 UTC
    ("Asia/Kolkata", "2026-10-05T04:30:00+00:00", True),                 # = 10:00 locale
    ("Asia/Kolkata", "2026-10-05T10:00:00+00:00", False),                # = 15:30 locale
    ("America/St_Johns", "2026-10-05T12:00", True),                      # UTC-2:30
    ("UTC", "2026-10-05T10:00:01", False),
])
def test_an_hour_must_start_on_a_full_hour_of_the_site_time_zone(zone, text, ok):
    tz = ZoneInfo(zone)
    if ok:
        ts = corrections.parse_hour(text, tz)
        assert ts.tzinfo is not None and ts.astimezone(tz).minute == 0
    else:
        with pytest.raises(ApiError) as e:
            corrections.parse_hour(text, tz)
        assert (e.value.status_code, e.value.code) == (422, "hour_not_aligned")


def test_garbage_time_is_refused_with_a_code():
    with pytest.raises(ApiError) as e:
        corrections.parse_hour("pas une date", BRUSSELS)
    assert e.value.code == "invalid_time"


# ============================================================================ corriger et rejouer le résolveur
def test_correct_a_source_value_survives_the_resolver_and_restore_rebuilds_the_sensor_value(admin):
    before_row = row(F1, 5)
    assert before_row["quantity"] == 10 and before_row["source_id"] is not None
    series = source_series()
    created = correct(admin, F1, 5, 123.5, "  capteur bloqué à 10  ")["correction"]
    assert (created["status"], created["new_quantity"], created["original_quantity"], created["reason"]) == ("active", 123.5, 10, "capteur bloqué à 10")
    assert created["original_source"] == "cpt_main" and created["t"] == local(5) and created["created_by"]["name"] == "Admin"
    assert created["flow"]["code"] == F1 and created["flow"]["unit"]
    after = row(F1, 5)
    assert (after["quantity"], after["quality"], after["origin"], after["source_id"]) == (123.5, 0, "manual", None)
    assert source_series() == series                                                 # les séries des sources ne sont pas touchées
    # Le capteur change de valeur et le résolveur est rejoué sur la semaine : la valeur corrigée reste, les autres heures suivent.
    sql_exec("UPDATE flow_source_value SET quantity = 99 WHERE source_id = (SELECT source_id FROM flow_source WHERE code = 'cpt_main') AND ts IN (%s, %s)",
             (h(5), h(6)))
    replay(F1)
    assert row(F1, 5)["quantity"] == 123.5 and row(F1, 5)["source_id"] is None
    assert row(F1, 6)["quantity"] == 99
    # Rétablir : la ligne est supprimée puis reconstruite par le résolveur (valeur actuelle du capteur : 99).
    restored = post(admin, f"/data/corrections/{created['id']}/restore", None, 200)["correction"]
    assert restored["status"] == "reverted" and restored["reverted_by"]["name"] == "Admin" and restored["reverted_at"]
    back = row(F1, 5)
    assert (back["quantity"], back["quality"], back["source_id"] is not None) == (99, 0, True)
    assert get(admin, f"/data/hours?flow={F1}&from={lq(5)}&to={lq(6)}")["hours"][0]["source"] == {"code": "cpt_main", "kind": "sensor"}


def sql_exec(query, params=()):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(query, params)


def replay(flow):
    with psycopg.connect(URL, autocommit=True) as conn:
        sources.refresh_all(conn, h(0), h(HOURS), now=LATE, flow_codes=[flow])


def test_restore_of_a_direct_flow_rewrites_the_original_row(admin):
    sql_exec("UPDATE measurement SET quantity = 7.25, quality = 1, origin = 'sensor' WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts = %s", (F4, h(20)))
    created = correct(admin, F4, 20, 0)["correction"]                               # zéro est une valeur valable
    assert created["new_quantity"] == 0 and created["original_quantity"] == 7.25 and created["original_source"] is None
    assert row(F4, 20) == {"quantity": 0, "quality": 0, "origin": "manual", "source_id": None}
    post(admin, f"/data/corrections/{created['id']}/restore", None, 200)
    assert row(F4, 20) == {"quantity": 7.25, "quality": 1, "origin": "sensor", "source_id": None}


def test_a_gap_can_be_filled_and_restore_makes_it_a_gap_again(admin):
    assert row(F4, GAP) is None
    hours = get(admin, f"/data/hours?flow={F4}&from={lq(GAP - 1)}&to={lq(GAP + 2)}")["hours"]
    assert [x["quantity"] for x in hours] == [10, None, 10]
    assert hours[1]["origin"] is None and hours[1]["source"] is None and hours[1]["correction"] is None
    created = correct(admin, F4, GAP, 11, "heure perdue, reconstituée à la main")["correction"]
    assert created["original_quantity"] is None
    assert row(F4, GAP)["quantity"] == 11
    filled = get(admin, f"/data/hours?flow={F4}&from={lq(GAP)}&to={lq(GAP + 1)}")["hours"][0]
    assert filled["quantity"] == 11 and filled["origin"] == "manual" and filled["correction"]["original_quantity"] is None
    post(admin, f"/data/corrections/{created['id']}/restore", None, 200)
    assert row(F4, GAP) is None


def test_a_gap_of_a_flow_with_sources_is_rebuilt_by_the_resolver_on_restore(admin):
    sql_exec("DELETE FROM measurement WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts = %s", (F1, h(30)))
    sql_exec("DELETE FROM flow_source_value WHERE source_id = (SELECT source_id FROM flow_source WHERE code = 'cpt_main') AND ts = %s", (h(30),))
    sql_exec("DELETE FROM flow_source_value WHERE source_id = (SELECT source_id FROM flow_source WHERE code = 'est_fixed') AND ts = %s", (h(30),))
    # Sans valeur de capteur, l'estimation prend le relais au prochain calcul : on fabrique donc un vrai trou en mettant l'estimation hors service.
    sql_exec("UPDATE flow_source SET status = 'planned' WHERE code = 'est_fixed'")
    try:
        replay(F1)
        assert row(F1, 30) is None
        created = correct(admin, F1, 30, 5)["correction"]
        assert created["original_quantity"] is None
        sql_exec("UPDATE flow_source SET status = 'active' WHERE code = 'est_fixed'")
        post(admin, f"/data/corrections/{created['id']}/restore", None, 200)
        assert row(F1, 30)["quantity"] == 8 and row(F1, 30)["source_id"] is not None      # rejoué : l'estimation comble désormais le trou
    finally:
        sql_exec("UPDATE flow_source SET status = 'active' WHERE code = 'est_fixed'")


def test_two_corrections_keep_the_initial_original_and_only_one_stays_active(admin):
    first = correct(admin, F1, 12, 50, "première saisie")["correction"]
    second = correct(admin, F1, 12, 60, "seconde saisie, la première était fausse")["correction"]
    assert second["original_quantity"] == 10 and second["original_source"] == "cpt_main"              # jamais 50 (valeur déjà corrigée)
    states = {r["correction_id"]: r["status"] for r in sql("SELECT correction_id, status FROM measurement_correction")}
    assert states == {first["id"]: "superseded", second["id"]: "active"}
    assert row(F1, 12)["quantity"] == 60
    assert post(admin, f"/data/corrections/{first['id']}/restore", None, 409)["code"] == "not_active"          # remplacée : ne se rétablit pas
    post(admin, f"/data/corrections/{second['id']}/restore", None, 200)
    assert row(F1, 12)["quantity"] == 10 and row(F1, 12)["source_id"] is not None
    assert post(admin, f"/data/corrections/{second['id']}/restore", None, 409)["code"] == "not_active"        # déjà annulée
    assert sql("SELECT count(*) AS n FROM measurement_correction WHERE status = 'active'")[0]["n"] == 0


def test_restore_of_an_unknown_correction_is_404(admin):
    assert post(admin, "/data/corrections/99999/restore", None, 404)["code"] == "unknown_correction"


# ============================================================================ refus
def test_computed_flow_is_refused(admin):
    assert error_code(admin, {"flow": COMPUTED_FLOW, "t": local(5), "quantity": 1, "reason": "un motif valable"}, 422) == "computed_flow"
    flow = get(admin, f"/data/hours?flow={COMPUTED_FLOW}&from={lq(5)}&to={lq(6)}")["flow"]
    assert flow["computed"] is True and flow["correctable"] is False
    assert get(admin, f"/data/hours?flow={F1}&from={lq(5)}&to={lq(6)}")["flow"]["correctable"] is True
    assert sql("SELECT count(*) AS n FROM measurement_correction")[0]["n"] == 0


def test_unknown_flow_future_and_unaligned_hours_are_refused(admin):
    base = {"flow": F4, "t": local(5), "quantity": 1, "reason": "un motif valable"}
    assert error_code(admin, {**base, "flow": "nope>nope:elec"}, 404) == "unknown_flow"
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    assert error_code(admin, {**base, "t": now.astimezone(BRUSSELS).isoformat()}, 422) == "future_hour"                         # heure en cours
    assert error_code(admin, {**base, "t": (now + dt.timedelta(days=3)).astimezone(BRUSSELS).isoformat()}, 422) == "future_hour"
    assert error_code(admin, {**base, "t": "2026-10-05T10:30"}, 422) == "hour_not_aligned"
    assert error_code(admin, {**base, "t": "2026-10-05T10:00:00+05:30"}, 422) == "hour_not_aligned"                          # décalage ≠ UTC
    assert error_code(admin, {**base, "t": "n'importe quoi"}, 422) == "invalid_time"
    ok = post(admin, "/data/corrections", {**base, "t": "2026-10-05T08:00:00+00:00"})["correction"]                         # 10 h locale : accepté
    assert ok["t"] == "2026-10-05T10:00:00+02:00"
    assert sql("SELECT count(*) AS n FROM measurement_correction")[0]["n"] == 1


@pytest.mark.parametrize("raw", ['-1', '-0.001', 'NaN', 'Infinity', '-Infinity', '"NaN"', '"inf"'])
def test_invalid_quantities_are_refused(admin, raw):
    body = f'{{"flow": "{F4}", "t": "{local(5)}", "quantity": {raw}, "reason": "un motif valable"}}'
    r = admin.post("/api/v1/data/corrections", content=body, headers=JSON_HEADERS)
    assert (r.status_code, r.json()["code"]) == (422, "invalid_quantity"), r.text
    assert row(F4, 5)["quantity"] == 10


def test_a_missing_or_non_numeric_quantity_is_a_validation_error_not_a_500(admin):
    r = admin.post("/api/v1/data/corrections", json={"flow": F4, "t": local(5), "reason": "un motif valable"}, headers=JSON_HEADERS)
    assert r.status_code == 422
    r = admin.post("/api/v1/data/corrections", json={"flow": F4, "t": local(5), "quantity": "abc", "reason": "un motif valable"}, headers=JSON_HEADERS)
    assert r.status_code == 422


@pytest.mark.parametrize("reason", ["", "    ", "abc", " abcd ", "x" * 501])
def test_a_reason_of_five_to_five_hundred_characters_is_required(admin, reason):
    assert error_code(admin, {"flow": F4, "t": local(5), "quantity": 1, "reason": reason}, 422) == "reason_required"
    assert sql("SELECT count(*) AS n FROM measurement_correction")[0]["n"] == 0


def test_reason_of_exactly_five_and_five_hundred_characters_is_accepted(admin):
    correct(admin, F4, 6, 1, reason="abcde")
    correct(admin, F4, 7, 1, reason="y" * 500)


# ============================================================================ permissions
def test_permissions(app, admin, roles):
    created = correct(admin, F4, 8, 3)["correction"]
    anonymous = TestClient(app)
    for client in (roles["viewer"], roles["ouvrier"]):
        assert client.post("/api/v1/data/corrections", json={"flow": F4, "t": local(9), "quantity": 1, "reason": "un motif valable"},
                           headers=JSON_HEADERS).status_code == 403
        assert client.post(f"/api/v1/data/corrections/{created['id']}/restore", headers=JSON_HEADERS).status_code == 403
    assert anonymous.post("/api/v1/data/corrections", json={}, headers=JSON_HEADERS).status_code == 401
    assert anonymous.get(f"/api/v1/data/hours?flow={F4}&from={lq(0)}&to={lq(1)}").status_code == 401
    assert row(F4, 9)["quantity"] == 10 and row(F4, 8)["quantity"] == 3
    for client in (roles["manager"], admin):
        assert client.post("/api/v1/data/corrections", json={"flow": F4, "t": local(9), "quantity": 1, "reason": "un motif valable"},
                           headers=JSON_HEADERS).status_code == 201
    assert post(roles["manager"], f"/data/corrections/{created['id']}/restore", None, 200)["correction"]["reverted_by"]["name"] == "manager"
    for client in (admin, roles["manager"], roles["viewer"], roles["ouvrier"]):               # la lecture ne demande que data.read
        assert get(client, f"/data/hours?flow={F4}&from={lq(0)}&to={lq(3)}")["hours"]
        assert "corrections" in get(client, "/data/corrections")
    text = json.dumps(get(roles["viewer"], f"/data/hours?flow={F4}&from={lq(0)}&to={lq(3)}")).lower()
    assert "cost" not in text and "euro" not in text and "price" not in text                   # aucune donnée financière


# ============================================================================ lecture
def test_hours_returns_one_line_per_hour_with_provenance(admin):
    correct(admin, F1, 3, 77, "valeur aberrante du compteur")
    body = get(admin, f"/data/hours?flow={F1}&from={lq(0)}&to={lq(6)}")
    assert body["flow"]["code"] == F1 and body["flow"]["resource"] == "elec" and body["flow"]["unit"] and "names" in body["flow"]
    hours = body["hours"]
    assert [x["t"] for x in hours] == [local(i) for i in range(6)]
    assert hours[0]["source"] == {"code": "cpt_main", "kind": "sensor"} and hours[0]["quality"] == 0 and hours[0]["correction"] is None
    assert hours[3]["quantity"] == 77 and hours[3]["origin"] == "manual" and hours[3]["source"] is None
    assert hours[3]["correction"]["original_quantity"] == 10 and hours[3]["correction"]["reason"] == "valeur aberrante du compteur"
    assert hours[3]["correction"]["by"] == "Admin" and hours[3]["correction"]["id"]
    assert get(admin, "/data/hours?flow=nope&from=2026-10-05&to=2026-10-06", 404)["code"] == "unknown_flow"


def test_hours_accepts_dates_and_stops_at_31_days(admin):
    day = get(admin, f"/data/hours?flow={F4}&from=2026-10-05&to=2026-10-06")["hours"]
    assert len(day) == 24 and day[0]["t"] == local(0)
    # 1er octobre -> 1er novembre : 31 jours locaux, mais 745 heures (retour à l'heure d'hiver le 25 octobre) : accepté.
    month = get(admin, f"/data/hours?flow={F4}&from=2026-10-01&to=2026-11-01")["hours"]
    assert len(month) == 31 * 24 + 1
    assert sum(1 for x in month if x["quantity"] is None) == len(month) - HOURS + 1          # seules la semaine de test (moins le trou) a des valeurs : le reste = trous
    too_long = get(admin, f"/data/hours?flow={F4}&from=2026-10-01&to=2026-11-02", 422)
    assert too_long["code"] == "range_too_long"
    assert get(admin, f"/data/hours?flow={F4}&from=2026-10-05&to=2026-10-05", 422)["code"] == "invalid_range"
    assert admin.get(f"/api/v1/data/hours?flow={F4}&from=pas&to=2026-10-05").json()["code"] == "invalid_time"
    assert admin.get(f"/api/v1/data/hours?flow={F4}").status_code == 422


def test_corrections_history_and_filters(admin):
    a = correct(admin, F4, 1, 1, "première correction")["correction"]
    correct(admin, F4, 1, 2, "deuxième correction")                                       # a passe superseded
    c = correct(admin, F1, 2, 3, "autre flux")["correction"]
    post(admin, f"/data/corrections/{c['id']}/restore", None, 200)
    everything = get(admin, "/data/corrections")["corrections"]
    assert [x["id"] for x in everything] == sorted((x["id"] for x in everything), reverse=True) and len(everything) == 3     # le plus récent d'abord
    assert {x["status"] for x in everything} == {"active", "superseded", "reverted"}
    top = everything[0]
    assert set(top) >= {"id", "flow", "t", "new_quantity", "original_quantity", "reason", "status", "created_by", "created_at", "reverted_by", "reverted_at"}
    assert [x["id"] for x in get(admin, f"/data/corrections?flow={F4}")["corrections"]] == [a["id"] + 1, a["id"]]
    assert [x["id"] for x in get(admin, "/data/corrections?status=reverted")["corrections"]] == [c["id"]]
    assert [x["id"] for x in get(admin, f"/data/corrections?status=superseded&flow={F4}")["corrections"]] == [a["id"]]
    assert len(get(admin, f"/data/corrections?from={lq(2)}&to={lq(3)}")["corrections"]) == 1
    assert get(admin, "/data/corrections?status=nope", 422)["code"] == "invalid_status"
    assert get(admin, "/data/corrections?flow=nope", 404)["code"] == "unknown_flow"


# ============================================================================ journal d'audit
def test_audit_entries_are_written_in_the_same_transaction(admin):
    created = correct(admin, F1, 4, 42, "valeur saisie à la main")["correction"]
    post(admin, f"/data/corrections/{created['id']}/restore", None, 200)
    rows = sql("SELECT * FROM audit_log WHERE category = 'data' ORDER BY audit_id")
    assert [r["action"] for r in rows] == ["data.correct", "data.restore"]
    first, second = rows
    assert first["actor_email"] == ADMIN[0] and first["actor_name"] == "Admin" and first["source"] == "api"
    assert (first["target_type"], first["target_code"]) == ("flow", F1) and first["target_label"]
    assert first["project_code"] and first["project_code"] == sql("SELECT code FROM project WHERE is_default")[0]["code"]
    assert first["details"]["changes"] == {"quantity": [10, 42]} and first["details"]["hour"] == local(4) and first["details"]["reason"] == "valeur saisie à la main"
    assert second["details"]["changes"] == {"quantity": [42, 10]} and second["details"]["hour"] == local(4)
    blob = json.dumps([first["details"], second["details"]]).lower()
    assert not any(w in blob for w in ("password", "token", "hash", "secret"))


def test_a_refused_correction_leaves_no_trace(admin):
    error_code(admin, {"flow": F4, "t": local(5), "quantity": -1, "reason": "un motif valable"}, 422)
    error_code(admin, {"flow": COMPUTED_FLOW, "t": local(5), "quantity": 1, "reason": "un motif valable"}, 422)
    post(admin, "/data/corrections/424242/restore", None, 404)
    assert sql("SELECT count(*) AS n FROM audit_log")[0]["n"] == 0


def test_a_failing_audit_cancels_the_correction(admin, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("journal indisponible")
    monkeypatch.setattr(corrections.audit, "record", boom)
    with pytest.raises(RuntimeError):
        with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
            corrections.correct(conn, None, F4, local(5), 5, "un motif valable", BRUSSELS)
    assert row(F4, 5)["quantity"] == 10 and sql("SELECT count(*) AS n FROM measurement_correction")[0]["n"] == 0


def test_without_authentication_the_entry_has_no_author(app):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        corrections.correct(conn, None, F4, local(5), 5, "correction sans compte", BRUSSELS, project="demo")
    entry = sql("SELECT actor_id, actor_email, project_code FROM audit_log")[0]
    assert (entry["actor_id"], entry["actor_email"], entry["project_code"]) == (None, None, "demo")
    assert sql("SELECT created_by FROM measurement_correction")[0]["created_by"] is None


# ============================================================================ tranche compressée (TimescaleDB)
def test_a_compressed_chunk_gives_409_and_changes_nothing(admin):
    """TimescaleDB refuse UPDATE / DELETE sur une tranche compressée avec `feature_not_supported` (0A000) : simulé par un déclencheur."""
    created = correct(admin, F4, 14, 3)["correction"]
    sql_exec("""CREATE OR REPLACE FUNCTION test_compressed() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RAISE EXCEPTION 'cannot update/delete rows from chunk "_hyper_1_1_chunk" as it is compressed' USING ERRCODE = '0A000'; END $$""")
    sql_exec("CREATE TRIGGER test_compressed BEFORE INSERT OR UPDATE OR DELETE ON measurement FOR EACH ROW EXECUTE FUNCTION test_compressed()")
    r = admin.post("/api/v1/data/corrections", json={"flow": F4, "t": local(15), "quantity": 1, "reason": "un motif valable"}, headers=JSON_HEADERS)
    assert (r.status_code, r.json()["code"]) == (409, "compressed_range")
    r = admin.post(f"/api/v1/data/corrections/{created['id']}/restore", headers=JSON_HEADERS)
    assert (r.status_code, r.json()["code"]) == (409, "compressed_range")
    sql_exec("DROP TRIGGER test_compressed ON measurement")
    assert row(F4, 15)["quantity"] == 10 and row(F4, 14)["quantity"] == 3
    assert sql("SELECT count(*) AS n, count(*) FILTER (WHERE status = 'active') AS a FROM measurement_correction")[0] == {"n": 1, "a": 1}
    assert sql("SELECT count(*) AS n FROM audit_log")[0]["n"] == 1                                # seule la première correction est journalisée


def test_other_database_errors_are_not_swallowed_as_compressed(admin):
    exc = psycopg.errors.FeatureNotSupported("something else entirely")
    assert corrections._is_compressed_error(exc) is False
    assert corrections._is_compressed_error(psycopg.errors.CheckViolation("compressed")) is False


# ============================================================================ agrégat journalier
class _Cursor:
    def __init__(self, conn):
        self.conn, self.description, self.rows = conn, None, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.conn.calls.append((" ".join(sql.split()), params))
        known = [k for k in self.conn.answers if k in sql]
        self.rows = [{"x": 1}] if known else []
        self.description = True

    def fetchall(self):
        return self.rows


class _Info:
    transaction_status = psycopg.pq.TransactionStatus.IDLE


class FakeConn:
    """Connexion factice : enregistre les requêtes ; `answers` = fragments de requête qui « trouvent » une ligne (TimescaleDB présent...)."""

    def __init__(self, answers):
        self.calls, self.answers, self.info = [], answers, _Info()

    def cursor(self, row_factory=None):
        return _Cursor(self)

    def execute(self, sql, params=None):
        self.calls.append((" ".join(sql.split()), params))


def test_daily_aggregate_refresh_covers_the_touched_local_days_only():
    conn = FakeConn(["pg_extension", "continuous_aggregates"])
    start = dt.datetime(2026, 10, 24, 22, tzinfo=dt.timezone.utc)                           # 25 octobre 00:00 locale (jour de 25 h)
    assert corrections.refresh_daily_window(conn, start, start + dt.timedelta(hours=1), BRUSSELS) is True
    sql_text, params = conn.calls[-1]
    assert sql_text.startswith("CALL refresh_continuous_aggregate('measurement_daily'")
    assert params == (dt.datetime(2026, 10, 24, 22, tzinfo=dt.timezone.utc), dt.datetime(2026, 10, 25, 23, tzinfo=dt.timezone.utc))


def test_daily_aggregate_refresh_does_nothing_without_timescaledb_or_inside_a_transaction():
    plain = FakeConn([])                                                                     # pas d'extension : `measurement_daily` est une vue ordinaire
    assert corrections.refresh_daily_window(plain, h(0), h(1), BRUSSELS) is False
    assert not any(c[0].startswith("CALL") for c in plain.calls)
    busy = FakeConn(["pg_extension", "continuous_aggregates"])
    busy.info.transaction_status = psycopg.pq.TransactionStatus.INTRANS
    assert corrections.refresh_daily_window(busy, h(0), h(1), BRUSSELS) is False and busy.calls == []


def test_daily_aggregate_failure_does_not_fail_a_committed_correction():
    class Broken(FakeConn):
        def execute(self, sql, params=None):
            raise psycopg.errors.InternalError("refresh impossible")
    conn = Broken(["pg_extension", "continuous_aggregates"])
    assert corrections.refresh_daily_window(conn, h(0), h(1), BRUSSELS) is False


def test_route_refreshes_the_touched_window_after_the_transaction(admin, monkeypatch):
    calls = []
    monkeypatch.setattr(corrections, "refresh_daily_window", lambda conn, start, end, tz: calls.append((start, end, conn.info.transaction_status)))
    created = correct(admin, F4, 22, 4)["correction"]
    post(admin, f"/data/corrections/{created['id']}/restore", None, 200)
    assert [(c[0], c[1]) for c in calls] == [(h(22), h(23))] * 2
    assert all(c[2] == psycopg.pq.TransactionStatus.IDLE for c in calls)                      # hors transaction, comme l'exige TimescaleDB
