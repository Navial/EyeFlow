"""Valeur estimée du jour saisie par l'utilisateur (NOTES_O.md §13.1) : source manuelle `params.entry: day`, table `flow_source_day`.

Calcul pur (répartition d'un jour sur ses heures, changement d'heure, fuseaux à demi-heure) : sans base. Routes, priorité avec un capteur,
suppression, droits, audit, validation : sur une VRAIE base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE, nom en `_test`).

Décor : la démo SANS ses `sources:` ; le seul flux du réseau a des mesures directes de 10 par heure (elles bornent la fenêtre de recalcul ; une
mesure directe n'est jamais écrasée par une source : les flux testés n'en ont donc pas) du jeudi 22 au mardi 27 octobre 2026 (heure locale, le dimanche 25 est
un jour de 25 heures : fin de l'heure d'été). Horloge de l'application figée au mercredi 28 octobre 2026 12 h UTC.
"""
import datetime as dt
import json
import os
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon import audit, sources
from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
BRUSSELS = ZoneInfo("Europe/Brussels")
F1, F4 = "tableau_elec>osmoseur:elec", "tableau_elec>formeuse:elec"
ADMIN = ("day-admin@example.test", "day-admin-password")
PASSWORD = "day-password-1"
JSON = {"Content-Type": "application/json"}
NOW = dt.datetime(2026, 10, 28, 12, tzinfo=UTC)
START = dt.datetime(2026, 10, 21, 22, tzinfo=UTC)                 # jeudi 22 octobre 2026 00:00 local (UTC+2)
END = dt.datetime(2026, 10, 27, 23, tzinfo=UTC)                   # mercredi 28 octobre 00:00 local (UTC+1) : exclu
FLAT = {"entry": "day", "distribute": "flat"}
TABLES = ("audit_log flow_source_day flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement "
          "price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")


def local(y, m, d, h=0):
    return dt.datetime(y, m, d, h, tzinfo=BRUSSELS).astimezone(UTC)


def _spread_days(days, params, tz):
    return sources._spread(sources._day_spans(days, tz), params, tz)


# ============================================================================ calcul pur (sans base)
def test_a_full_day_is_split_evenly_over_its_24_hours():
    rows = _spread_days([(dt.date(2026, 10, 26), 240.0)], {"entry": "day"}, BRUSSELS)
    assert len(rows) == 24 and set(rows.values()) == {10.0}
    assert min(rows) == local(2026, 10, 26) and max(rows) == local(2026, 10, 26, 23)


def test_the_day_of_the_autumn_clock_change_has_25_hours_and_the_spring_one_23():
    autumn = _spread_days([(dt.date(2026, 10, 25), 250.0)], FLAT, BRUSSELS)
    assert len(autumn) == 25 and set(autumn.values()) == {10.0}
    spring = _spread_days([(dt.date(2026, 3, 29), 230.0)], FLAT, BRUSSELS)
    assert len(spring) == 23 and set(spring.values()) == {10.0}
    assert abs(sum(autumn.values()) - 250.0) < 1e-9 and abs(sum(spring.values()) - 230.0) < 1e-9


def test_profile_uses_the_weekday_or_weekend_weights_of_the_local_hour():
    weekday = [1.0 if 8 <= h < 20 else 0.0 for h in range(24)]
    params = {"entry": "day", "distribute": "profile", "weekday": weekday, "weekend": [1.0] * 24}
    mon = _spread_days([(dt.date(2026, 10, 26), 120.0)], params, BRUSSELS)                  # lundi : 12 heures de poids 1
    assert {h.astimezone(BRUSSELS).hour: q for h, q in mon.items() if q > 0} == {h: 10.0 for h in range(8, 20)}
    assert abs(sum(mon.values()) - 120.0) < 1e-9
    sat = _spread_days([(dt.date(2026, 10, 24), 48.0)], params, BRUSSELS)                   # samedi : 24 heures de poids égaux
    assert len(sat) == 24 and set(sat.values()) == {2.0}


def test_all_zero_weights_of_the_day_fall_back_to_an_even_split():
    params = {"entry": "day", "distribute": "profile", "weekday": [0.0] * 24, "weekend": [1.0] * 24}
    rows = _spread_days([(dt.date(2026, 10, 26), 24.0)], params, BRUSSELS)                  # un lundi sans aucun poids : la quantité ne disparaît pas
    assert len(rows) == 24 and set(rows.values()) == {1.0}


def test_a_missing_day_produces_nothing_never_zero():
    rows = _spread_days([(dt.date(2026, 10, 26), 24.0), (dt.date(2026, 10, 28), 48.0)], FLAT, BRUSSELS)
    assert len(rows) == 48
    assert not any(local(2026, 10, 27) <= h < local(2026, 10, 28) for h in rows)
    assert _spread_days([], FLAT, BRUSSELS) == {}


def test_a_zero_quantity_typed_by_the_user_is_a_real_value():
    rows = _spread_days([(dt.date(2026, 10, 26), 0.0)], FLAT, BRUSSELS)
    assert len(rows) == 24 and set(rows.values()) == {0.0}


@pytest.mark.parametrize("zone, n_one, n_two, total_two, shared", [
    ("Pacific/Auckland", 24, 48, 72.0, None),            # +12 h en juin : heures rondes
    ("Asia/Kolkata", 23, 47, 70.5, 1.5),                 # +5 h 30 : deux demi-heures coupées aux extrémités, l'heure UTC commune aux deux jours = 1/2 x 1 + 1/2 x 2
    ("Asia/Kathmandu", 23, 47, 70.75, 1.75),             # +5 h 45 : 15 min x 1 + 45 min x 2
])
def test_far_and_half_hour_zones_split_the_local_day_not_the_utc_day(zone, n_one, n_two, total_two, shared):
    tz = ZoneInfo(zone)
    one = _spread_days([(dt.date(2026, 6, 10), 24.0)], FLAT, tz)
    two = _spread_days([(dt.date(2026, 6, 10), 24.0), (dt.date(2026, 6, 11), 48.0)], FLAT, tz)
    start = dt.datetime(2026, 6, 10, tzinfo=tz).astimezone(UTC)
    assert len(one) == n_one and set(one.values()) == {1.0}                 # une heure à cheval sur deux jours attend l'autre jour : pas de ligne
    assert len(two) == n_two and abs(sum(two.values()) - total_two) < 1e-9
    if shared is not None:
        boundary = dt.datetime(2026, 6, 11, tzinfo=tz).astimezone(UTC).replace(minute=0)
        assert abs(two[boundary] - shared) < 1e-9
    else:
        assert min(one) == start and max(two) == dt.datetime(2026, 6, 12, tzinfo=tz).astimezone(UTC) - dt.timedelta(hours=1)


def test_entry_mode_validation():
    assert sources.manual_params_errors({"entry": "day"}) == [] and sources.manual_params_errors({"entry": "index", "distribute": "flat"}) == []
    assert sources.manual_params_errors({"entry": "week"}) and sources.manual_params_errors({"entry": 3})
    assert sources.is_day_entry({"entry": "day"}) and not sources.is_day_entry({}) and not sources.is_day_entry(None)


def test_an_anchor_must_be_an_index_source_not_a_day_source():
    def cfg(anchor_kind_params):
        return {"flows": [{"code": "f", "mode": "measured", "sources": [
            {"code": "rel", "kind": "manual", "params": anchor_kind_params},
            {"code": "est", "kind": "estimate", "method": "hourly_profile",
             "params": {"anchor": "rel", "weekday": [1.0] * 24, "weekend": [1.0] * 24}}]}]}
    assert sources.value_sources_config_errors(cfg({"distribute": "flat"})) == []
    errors = sources.value_sources_config_errors(cfg({"entry": "day"}))
    assert any("anchor" in e for e in errors)


def test_migration_023_and_schema_section_14_are_identical_and_per_project():
    migration = (ROOT / "db" / "migrations" / "023_source_day.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    assert migration.split("\n\n", 1)[1].strip() in schema
    assert "\r" not in migration and "\r" not in schema
    from flowmon import projects
    assert "023_source_day.sql" not in projects.GLOBAL_MIGRATIONS
    assert schema.index("SECTION 14") > schema.index("[[GLOBAL:END]]")
    assert "config.source_day_set" in audit.ACTIONS and "config.source_day_delete" in audit.ACTIONS


# ============================================================================ base de test
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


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
            create_user(conn, email=f"day-{role}@example.test", password=PASSWORD, display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, cfg)
        conn.execute(
            """INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
               SELECT g, f.flow_id, 10, 0, 'simulated' FROM flow f, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
               WHERE f.code = %s""", (START, END - dt.timedelta(hours=1), "reseau_elec>tableau_elec:elec"))
    return create_app(URL, auth=AuthSettings(enabled=True))


def login(app, email, password):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def admin(app):
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        c.app.state.clock = lambda: NOW                                  # après le démarrage : le lancement de l'application pose l'horloge réelle
        yield c


@pytest.fixture(scope="module")
def roles(app, admin):
    return {role: login(app, f"day-{role}@example.test", PASSWORD) for role in ("manager", "viewer", "ouvrier")}


def call(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json=body, headers=None if method == "GET" else JSON)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:500]}"
    return r.json() if r.content else None


def values_of(code):
    return {r["ts"].astimezone(UTC): r["quantity"] for r in sql(
        "SELECT v.ts, v.quantity FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = %s ORDER BY v.ts", (code,))}


def audit_rows(action):
    return sql("SELECT * FROM audit_log WHERE action = %s ORDER BY audit_id", (action,))


# ============================================================================ création d'une source par jour
@needs_db
def test_creating_a_day_source_and_the_entry_mode_rules(admin):
    made = call(admin, "POST", f"/flows/{F4}/sources", {"code": "jour_formeuse", "kind": "manual", "params": FLAT}, 201)
    assert made["kind"] == "manual" and made["params"] == FLAT
    assert call(admin, "GET", "/sources/jour_formeuse/days") == []
    bad = call(admin, "POST", f"/flows/{F4}/sources", {"code": "jour_mauvais", "kind": "manual", "params": {"entry": "semaine"}}, 422)
    assert bad["code"] == "source_invalid" and any("entry" in e for e in bad["errors"])
    # le mode de saisie ne se change pas une fois la source créée (dans les deux sens)
    r = call(admin, "PUT", "/sources/jour_formeuse", {"params": {"entry": "index", "distribute": "flat"}}, 422)
    assert any("entry" in e for e in r["errors"])
    call(admin, "POST", f"/flows/{F4}/sources", {"code": "index_formeuse", "kind": "manual", "params": {"distribute": "flat"}}, 201)
    r = call(admin, "PUT", "/sources/index_formeuse", {"params": {"entry": "day", "distribute": "flat"}}, 422)
    assert any("entry" in e for e in r["errors"])
    call(admin, "PUT", "/sources/jour_formeuse", {"params": FLAT, "name": "Saisie du jour"}, 200)          # même mode : accepté
    # les routes ne servent que le bon mode
    assert call(admin, "GET", "/sources/index_formeuse/days", None, 422)["code"] == "not_day_entry"
    assert call(admin, "PUT", "/sources/index_formeuse/days/2026-10-26", {"quantity": 1}, 422)["code"] == "not_day_entry"
    assert call(admin, "GET", "/sources/jour_formeuse/readings", None, 422)["code"] == "not_index_entry"
    assert call(admin, "POST", "/sources/jour_formeuse/readings", {"ts": "2026-10-26", "index_value": 1}, 422)["code"] == "not_index_entry"
    assert call(admin, "DELETE", "/sources/jour_formeuse/readings/1", None, 422)["code"] == "not_index_entry"
    call(admin, "GET", "/sources/inconnue/days", None, 404)
    call(admin, "PUT", "/sources/inconnue/days/2026-10-26", {"quantity": 1}, 404)


# ============================================================================ saisie, répartition, estimation
@needs_db
def test_a_day_is_entered_split_over_its_hours_and_shown_as_estimated(admin):
    r = call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {"quantity": 240})
    assert r == {"day": "2026-10-26", "quantity": 240.0}
    values = values_of("jour_formeuse")
    assert len(values) == 24 and set(values.values()) == {10.0}
    assert min(values) == local(2026, 10, 26) and max(values) == local(2026, 10, 26, 23)
    stored = sql("SELECT v.origin, v.quality FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'jour_formeuse'")
    assert {(x["origin"], x["quality"]) for x in stored} == {("manual", 1)}                       # valeur estimée, comme un relevé d'index
    ref = sql("""SELECT m.quality, m.quantity, s.code FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                 WHERE f.code = %s AND m.ts = %s""", (F4, local(2026, 10, 26, 5)))
    assert ref == [{"quality": 1, "quantity": 10.0, "code": "jour_formeuse"}]                      # la valeur de référence est estimée
    assert call(admin, "GET", "/sources/jour_formeuse/days") == [{"day": "2026-10-26", "quantity": 240.0}]
    row = sql("SELECT origin, created_by FROM flow_source_day")[0]
    assert row["origin"] == "manual" and row["created_by"] is not None


@needs_db
def test_modifying_a_day_replaces_its_hours_and_a_missing_day_stays_empty(admin):
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {"quantity": 480})
    assert set(values_of("jour_formeuse").values()) == {20.0}
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-24", {"quantity": 48})                  # samedi
    values = values_of("jour_formeuse")
    assert len(values) == 48 and not any(local(2026, 10, 25) <= ts < local(2026, 10, 26) for ts in values)      # le dimanche 25 : rien, jamais 0
    assert call(admin, "GET", "/sources/jour_formeuse/days") == [{"day": "2026-10-26", "quantity": 480.0}, {"day": "2026-10-24", "quantity": 48.0}]


@needs_db
def test_the_25_hour_day_and_the_23_hour_day_through_the_api(admin):
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-25", {"quantity": 250})
    day = {ts: q for ts, q in values_of("jour_formeuse").items() if local(2026, 10, 25) <= ts < local(2026, 10, 26)}
    assert len(day) == 25 and set(day.values()) == {10.0}
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-03-29", {"quantity": 230})
    spring = {ts: q for ts, q in values_of("jour_formeuse").items() if local(2026, 3, 29) <= ts < local(2026, 3, 30)}
    assert len(spring) == 23 and set(spring.values()) == {10.0}
    call(admin, "DELETE", "/sources/jour_formeuse/days/2026-03-29", None, 204)


@needs_db
def test_a_week_end_day_uses_the_weekend_profile(admin):
    weekday = [1.0 if 8 <= h < 20 else 0.0 for h in range(24)]
    call(admin, "POST", f"/flows/{F1}/sources", {"code": "jour_profil", "kind": "manual",
         "params": {"entry": "day", "distribute": "profile", "weekday": weekday, "weekend": [1.0] * 24}}, 201)
    call(admin, "PUT", "/sources/jour_profil/days/2026-10-23", {"quantity": 120})                   # vendredi
    call(admin, "PUT", "/sources/jour_profil/days/2026-10-24", {"quantity": 48})                    # samedi
    values = values_of("jour_profil")
    friday = {ts.astimezone(BRUSSELS).hour: q for ts, q in values.items() if local(2026, 10, 23) <= ts < local(2026, 10, 24) and q > 0}
    assert friday == {h: 10.0 for h in range(8, 20)}
    saturday = [q for ts, q in values.items() if local(2026, 10, 24) <= ts < local(2026, 10, 25)]
    assert len(saturday) == 24 and set(saturday) == {2.0}


# ============================================================================ priorité et repli avec un capteur
@needs_db
def test_a_sensor_has_priority_and_the_day_value_fills_in_when_it_is_silent(admin):
    flow = "tableau_elec>premousseur:elec"
    call(admin, "POST", f"/flows/{flow}/sources", {"code": "cpt_pm", "kind": "sensor", "priority": 1,
         "sensor": {"protocol": "modbus", "model": "Compteur", "status": "installed"}}, 201)
    call(admin, "POST", f"/flows/{flow}/sources", {"code": "jour_pm", "kind": "manual", "priority": 2, "params": FLAT}, 201)
    with psycopg.connect(URL, autocommit=True) as conn:                                         # le capteur n'a de valeur que du 22 au 23 octobre (48 h)
        conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
                        SELECT s.source_id, g, 7, 0, 'sensor' FROM flow_source s, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
                        WHERE s.code = 'cpt_pm'""", (START, START + dt.timedelta(hours=47)))
    call(admin, "PUT", "/sources/jour_pm/days/2026-10-22", {"quantity": 480})
    call(admin, "PUT", "/sources/jour_pm/days/2026-10-26", {"quantity": 480})
    ref = {r["ts"].astimezone(UTC): (r["code"], r["quantity"], r["quality"]) for r in sql(
        """SELECT m.ts, s.code, m.quantity, m.quality FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
           WHERE f.code = %s""", (flow,))}
    assert ref[local(2026, 10, 22, 10)] == ("cpt_pm", 7.0, 0)                                    # le capteur prime, mesuré
    assert ref[local(2026, 10, 26, 10)] == ("jour_pm", 20.0, 1)                                  # capteur muet : la valeur du jour, estimée
    assert local(2026, 10, 24, 10) not in ref                                                    # ni capteur ni saisie : pas de ligne (le jour 24 n'a pas de valeur du jour)


@needs_db
def test_deleting_a_day_removes_its_hours_and_the_reference_they_gave(admin):
    flow = "tableau_elec>premousseur:elec"
    call(admin, "DELETE", "/sources/jour_pm/days/2026-10-26", None, 204)
    assert not any(local(2026, 10, 26) <= ts < local(2026, 10, 27) for ts in values_of("jour_pm"))
    assert sql("""SELECT 1 FROM measurement m JOIN flow f USING (flow_id) JOIN flow_source s ON s.source_id = m.source_id
                  WHERE f.code = %s AND s.code = 'jour_pm' AND m.ts >= %s""", (flow, local(2026, 10, 26))) == []
    assert call(admin, "DELETE", "/sources/jour_pm/days/2026-10-26", None, 404)["code"] == "unknown_day"
    assert [d["day"] for d in call(admin, "GET", "/sources/jour_pm/days")] == ["2026-10-22"]


# ============================================================================ validation
@needs_db
def test_invalid_entries_are_refused_and_change_nothing(admin):
    before = sql("SELECT count(*) AS n FROM flow_source_day")[0]["n"]
    audits = sql("SELECT count(*) AS n FROM audit_log WHERE action LIKE 'config.source_day%%'")[0]["n"]
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {"quantity": -1}, 422)                # négatif
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {"quantity": "beaucoup"}, 422)
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {}, 422)
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-26", {"quantity": 1, "autre": 2}, 422)
    future = call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-29", {"quantity": 1}, 422)         # lendemain de l'horloge figée (mercredi 28)
    assert future["code"] == "source_invalid" and "futur" in future["errors"][0]
    call(admin, "PUT", "/sources/jour_formeuse/days/2099-01-01", {"quantity": 1}, 422)
    for bad in ("pas-une-date", "2026-13-01", "26-10-2026", "2026-10-26T08:00", "2026-1-5"):
        call(admin, "PUT", f"/sources/jour_formeuse/days/{bad}", {"quantity": 1}, 422)
    # un capteur n'a pas de valeur du jour ; une estimation non plus
    call(admin, "PUT", "/sources/cpt_pm/days/2026-10-26", {"quantity": 1}, 422)
    assert sql("SELECT count(*) AS n FROM flow_source_day")[0]["n"] == before
    assert sql("SELECT count(*) AS n FROM audit_log WHERE action LIKE 'config.source_day%%'")[0]["n"] == audits
    # aujourd'hui (jour local de l'horloge) est accepté ; une quantité zéro saisie est une valeur
    call(admin, "PUT", "/sources/jour_formeuse/days/2026-10-28", {"quantity": 0}, 200)
    call(admin, "DELETE", "/sources/jour_formeuse/days/2026-10-28", None, 204)
    call(admin, "DELETE", "/sources/jour_formeuse/days/pas-une-date", None, 422)


# ============================================================================ droits
@needs_db
def test_only_admin_and_manager_may_enter_days_everyone_may_read(admin, roles):
    for role in ("viewer", "ouvrier"):
        c = roles[role]
        for method, url, body in (("PUT", "/sources/jour_formeuse/days/2026-10-23", {"quantity": 5}), ("DELETE", "/sources/jour_formeuse/days/2026-10-26", None)):
            r = c.request(method, "/api/v1" + url, json=body, headers=JSON)
            assert r.status_code == 403 and r.json()["code"] == "forbidden", (role, method, url)
        assert c.get("/api/v1/sources/jour_formeuse/days").status_code == 200                      # lecture : data.read
    assert [d["day"] for d in call(admin, "GET", "/sources/jour_formeuse/days")].count("2026-10-23") == 0
    call(roles["manager"], "PUT", "/sources/jour_formeuse/days/2026-10-23", {"quantity": 5}, 200)
    call(roles["manager"], "DELETE", "/sources/jour_formeuse/days/2026-10-23", None, 204)
    anonymous = TestClient(admin.app)
    assert anonymous.put("/api/v1/sources/jour_formeuse/days/2026-10-23", json={"quantity": 5}, headers=JSON).status_code == 401
    assert anonymous.get("/api/v1/sources/jour_formeuse/days").status_code == 401


# ============================================================================ audit
@needs_db
def test_every_change_is_audited_with_old_and_new_quantity_and_a_no_op_is_not(admin):
    sql_mark = sql("SELECT COALESCE(max(audit_id), 0) AS n FROM audit_log")[0]["n"]
    call(admin, "PUT", "/sources/jour_pm/days/2026-10-27", {"quantity": 100})
    call(admin, "PUT", "/sources/jour_pm/days/2026-10-27", {"quantity": 100})                       # identique : rien
    call(admin, "PUT", "/sources/jour_pm/days/2026-10-27", {"quantity": 150})
    call(admin, "DELETE", "/sources/jour_pm/days/2026-10-27", None, 204)
    new = sql("SELECT * FROM audit_log WHERE audit_id > %s ORDER BY audit_id", (sql_mark,))
    assert [e["action"] for e in new] == ["config.source_day_set", "config.source_day_set", "config.source_day_delete"]
    assert [e["details"]["changes"]["quantity"] for e in new] == [[None, 100.0], [100.0, 150.0], [150.0, None]]
    assert all(e["details"]["day"] == "2026-10-27" and e["details"]["flow"] == "tableau_elec>premousseur:elec" for e in new)
    assert all((e["target_type"], e["target_code"]) == ("source", "jour_pm") and e["category"] == "config" and e["actor_email"] == ADMIN[0] for e in new)
    assert "password" not in json.dumps([e["details"] for e in new]).lower()
