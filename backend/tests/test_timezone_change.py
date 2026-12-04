"""Fuseau horaire réglable par usine (NOTES_O.md §13.2) : `PATCH /site {timezone}`, recréation de l'agrégat journalier, redistribution des relevés manuels,
dates de validité saisies dans l'application, audit, refus pendant la simulation en continu.

Sur une VRAIE base de test (TEST_DATABASE_URL, VIDÉE, nom finissant par `_test`). TimescaleDB est absent du bac à sable : `measurement_daily` y est une vue
ordinaire ; la voie « agrégat continu » (suppression / recréation de l'agrégat) N'EST PAS exécutée ici (seule la reprise des vues qui le lisent est testée).
Fuseaux d'essai : très éloigné (Pacific/Auckland, +12 / +13 h), décalages de 30 et 45 minutes (Asia/Kolkata, Asia/Kathmandu).
"""
import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import projects  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.live import LOCK_KEY  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement price_hourly sensor "
          "conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")
ADMIN = ("tz-admin@example.test", "tz-admin-password")
MANAGER = ("tz-manager@example.test", "tz-manager-password")
VIEWER = ("tz-viewer@example.test", "tz-viewer-password")
API = "/api/v1"
F1 = "tableau_elec>osmoseur:elec"
UTC = dt.timezone.utc
START = dt.datetime(2026, 10, 5, 0, tzinfo=UTC)          # lundi 5 octobre 2026, 00:00 UTC : 7 jours pleins, aucun changement d'heure dans les fuseaux d'essai
HOURS = 168


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    folder = tmp_path_factory.mktemp("tz")
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    cfg_path = folder / "usine.yaml"
    cfg_path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute("DELETE FROM project WHERE NOT is_default")
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        for who, role in ((ADMIN, "admin"), (MANAGER, "manager"), (VIEWER, "viewer")):
            create_user(conn, email=who[0], password=who[1], display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, read_config(cfg_path))
        projects.recreate_daily_aggregate(conn, "Europe/Brussels")
        conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
                        SELECT g, f.flow_id, 1, 0, 'simulated' FROM flow f, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
                        WHERE f.active""", (START, START + dt.timedelta(hours=HOURS - 1)))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(cfg_path))
    yield app, cfg_path
    with psycopg.connect(URL, autocommit=True) as conn:
        projects.recreate_daily_aggregate(conn, "Europe/Brussels")          # les autres fichiers de test supposent l'agrégat de Bruxelles


def _client(app, who):
    c = TestClient(app)
    c.__enter__()
    assert c.post(f"{API}/auth/login", json={"email": who[0], "password": who[1]}).status_code == 200
    return c


@pytest.fixture(scope="module")
def admin(env):
    c = _client(env[0], ADMIN)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def manager(env):
    c = _client(env[0], MANAGER)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def viewer(env):
    c = _client(env[0], VIEWER)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture()
def brussels(admin, env):
    """Chaque test repart de Bruxelles (et y revient)."""
    def back():
        if admin.get(f"{API}/site/settings").json()["timezone"] != "Europe/Brussels":
            assert admin.patch(f"{API}/site", json={"timezone": "Europe/Brussels"}).status_code == 200
    back()
    yield
    back()


def q(sql, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


def days_of(flow: str = F1):
    """Jours de `measurement_daily` : {début UTC du jour local: nombre de mesures}."""
    rows = q("SELECT d.day_start, d.samples FROM measurement_daily d JOIN flow f ON f.flow_id = d.flow_id WHERE f.code = %s ORDER BY 1", (flow,))
    return {r["day_start"]: r["samples"] for r in rows}


def patch(client, tz, status=200):
    r = client.patch(f"{API}/site", json={"timezone": tz})
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    return r.json()


# ----------------------------------------------------------------------------- l'agrégat journalier suit le fuseau
def expected_days(tz: str) -> dict:
    """{début UTC du jour local: nombre d'heures UTC pleines qui COMMENCENT ce jour-là} pour les 168 heures de test, calculé en Python."""
    zone = ZoneInfo(tz)
    out: dict = {}
    for n in range(HOURS):
        local = (START + dt.timedelta(hours=n)).astimezone(zone)
        midnight = dt.datetime.combine(local.date(), dt.time(0), tzinfo=zone).astimezone(UTC)
        out[midnight] = out.get(midnight, 0) + 1
    return out


@pytest.mark.parametrize("tz", ["Pacific/Auckland", "Asia/Kolkata", "Asia/Kathmandu", "America/Los_Angeles", "Europe/Brussels", "UTC"])
def test_daily_aggregate_is_rebuilt_with_the_new_time_zone(admin, brussels, tz):
    patch(admin, tz)
    assert admin.get(f"{API}/site/settings").json()["timezone"] == tz
    got = {k.astimezone(UTC): v for k, v in days_of().items()}
    assert got == expected_days(tz)                                # mêmes jours locaux, mêmes effectifs (une heure appartient au jour où elle commence)
    assert sum(got.values()) == HOURS                              # aucune mesure perdue ni comptée deux fois
    assert all(k.astimezone(ZoneInfo(tz)).time() == dt.time(0) for k in got)


def test_the_aggregate_expression_names_only_the_new_zone(admin, brussels):
    patch(admin, "Asia/Kathmandu")
    text = q("SELECT pg_get_viewdef('measurement_daily'::regclass) AS d")[0]["d"]
    assert "Asia/Kathmandu" in text and "Europe/Brussels" not in text


def test_week_and_month_stats_follow_the_new_zone(admin, brussels):
    before = q("SELECT period, period_start, count(*) AS n FROM v_flow_period_stats WHERE period = 'week' GROUP BY 1, 2 ORDER BY 2")
    patch(admin, "Pacific/Auckland")
    after = q("SELECT period, period_start, sum(total_quantity) AS t FROM v_flow_period_stats WHERE period = 'week' AND flow_id = (SELECT flow_id FROM flow WHERE code = %s) GROUP BY 1, 2 ORDER BY 2", (F1,))
    assert before and after
    assert sum(r["t"] for r in after) == HOURS                    # toutes les heures de F1, réparties sur les semaines locales d'Auckland
    assert patch(admin, "Europe/Brussels")["timezone"] == "Europe/Brussels"


def test_the_dependent_views_survive_a_rebuild_of_the_aggregate(env, brussels):
    """Voie TimescaleDB : les vues qui lisent l'agrégat sont relevées, supprimées puis recréées à l'identique (testé ici sur la vue ordinaire ;
    la suppression / recréation de l'agrégat continu lui-même n'est pas exécutable sans TimescaleDB)."""
    with psycopg.connect(URL, autocommit=False, row_factory=dict_row) as conn:
        deps = projects.daily_dependents(conn)
        assert [d["name"].split(".")[-1] for d in deps] and {"v_flow_period_stats", "v_conversion_efficiency_daily"} <= {d["name"].split(".")[-1] for d in deps}
        assert all(d["relkind"] == "v" for d in deps)
        before = {d["name"]: d["definition"] for d in deps}
        for d in reversed(deps):
            conn.execute(f"DROP VIEW {d['name']}")
        for d in deps:
            conn.execute(f"CREATE VIEW {d['name']} AS {d['definition']}")
        after = {d["name"]: d["definition"] for d in projects.daily_dependents(conn)}
        assert after == before
        conn.rollback()


def test_the_continuous_aggregate_statements_come_from_schema_sql():
    statements = [s for s in projects.schema_statements("Asia/Kolkata", True) if "measurement_daily" in s
                  and (s.lstrip().startswith("CREATE MATERIALIZED VIEW") or "add_continuous_aggregate_policy" in s)]
    assert len(statements) == 2 and "'Asia/Kolkata'" in statements[0] and "Europe/Brussels" not in "".join(statements)


def test_refresh_without_timescale_does_nothing(env):
    with psycopg.connect(URL, autocommit=True) as conn:
        assert projects.daily_aggregate_kind(conn) == "view"
        assert projects.refresh_daily_aggregate(conn) is False


# ----------------------------------------------------------------------------- fichier, base, audit, permissions
def test_file_database_and_audit_follow(admin, env, brussels):
    patch(admin, "Asia/Kolkata")
    text = env[1].read_text(encoding="utf-8")
    assert "timezone: Asia/Kolkata" in text and "Europe/Brussels" not in text.split("flows:")[0]
    assert q("SELECT timezone FROM site")[0]["timezone"] == "Asia/Kolkata"
    rows = q("SELECT action, actor_email, project_code, details FROM public.audit_log WHERE action = 'config.timezone_change' ORDER BY audit_id DESC LIMIT 1")
    assert len(rows) == 1 and rows[0]["actor_email"] == ADMIN[0]
    d = rows[0]["details"]
    assert d["changes"] == {"timezone": ["Europe/Brussels", "Asia/Kolkata"]} and d["aggregate"] == "view"
    assert set(d["rebased"]) == {"tariffs", "sources"}


def test_same_zone_is_a_no_op(admin, brussels):
    n = q("SELECT count(*) AS n FROM public.audit_log WHERE action = 'config.timezone_change'")[0]["n"]
    assert patch(admin, "Europe/Brussels")["timezone"] == "Europe/Brussels"
    assert q("SELECT count(*) AS n FROM public.audit_log WHERE action = 'config.timezone_change'")[0]["n"] == n


@pytest.mark.parametrize("bad", ["Mars/Olympus", "Europe", "", "../etc/passwd", "UTC'; DROP TABLE site; --"])
def test_unknown_zone_is_refused_and_nothing_changes(admin, brussels, bad):
    r = admin.patch(f"{API}/site", json={"timezone": bad})
    assert r.status_code == 422
    assert q("SELECT timezone FROM site")[0]["timezone"] == "Europe/Brussels"
    assert "Europe/Brussels" in q("SELECT pg_get_viewdef('measurement_daily'::regclass) AS d")[0]["d"]


def test_null_zone_is_refused(admin, brussels):
    assert admin.patch(f"{API}/site", json={"timezone": None}).status_code == 422


def test_permissions(viewer, manager, brussels):
    assert viewer.patch(f"{API}/site", json={"timezone": "Asia/Kolkata"}).status_code == 403
    assert q("SELECT timezone FROM site")[0]["timezone"] == "Europe/Brussels"
    assert manager.patch(f"{API}/site", json={"timezone": "Asia/Kolkata"}).status_code == 200      # config.edit : admin et manager
    assert manager.patch(f"{API}/site", json={"timezone": "Europe/Brussels"}).status_code == 200


def test_zone_and_name_in_one_request(admin, brussels):
    r = admin.patch(f"{API}/site", json={"timezone": "Asia/Kathmandu", "description": "Deux changements"})
    assert r.status_code == 200 and r.json()["timezone"] == "Asia/Kathmandu" and r.json()["description"] == "Deux changements"
    actions = [x["action"] for x in q("SELECT action FROM public.audit_log ORDER BY audit_id DESC LIMIT 2")]
    assert set(actions) == {"config.timezone_change", "config.site_edit"}
    assert admin.patch(f"{API}/site", json={"description": None}).status_code == 200


def test_a_failure_leaves_everything_unchanged(admin, env, brussels, monkeypatch):
    """Atomicité : si une étape échoue (ici la recréation de l'agrégat), ni la base, ni le fichier, ni le journal ne changent."""
    def boom(conn, tz):
        raise RuntimeError("panne simulée")
    monkeypatch.setattr(projects, "recreate_daily_aggregate", boom)
    before = env[1].read_text(encoding="utf-8")
    n = q("SELECT count(*) AS n FROM public.audit_log")[0]["n"]
    with pytest.raises(RuntimeError):
        admin.patch(f"{API}/site", json={"timezone": "Asia/Kolkata"})
    assert env[1].read_text(encoding="utf-8") == before
    assert q("SELECT timezone FROM site")[0]["timezone"] == "Europe/Brussels"
    assert q("SELECT count(*) AS n FROM public.audit_log")[0]["n"] == n


# ----------------------------------------------------------------------------- simulation en continu
def test_refused_while_another_process_holds_the_simulation_lock(admin, brussels):
    with psycopg.connect(URL, autocommit=True) as other:
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
        r = admin.patch(f"{API}/site", json={"timezone": "Asia/Kolkata"})
        assert r.status_code == 409 and r.json()["code"] == "simulation_running"
        assert q("SELECT timezone FROM site")[0]["timezone"] == "Europe/Brussels"
        assert admin.patch(f"{API}/site", json={"description": "reste possible"}).status_code == 200        # seul le fuseau est refusé
        assert admin.patch(f"{API}/site", json={"description": None}).status_code == 200
    patch(admin, "Asia/Kolkata")                                   # verrou libéré : accepté (et le verrou du test n'est pas resté pris par l'API)


def test_refused_while_this_process_runs_the_simulation(env, admin, brussels):
    class FakeLive:
        status, stopped = "running", False
    env[0].state.live = FakeLive()
    try:
        r = admin.patch(f"{API}/site", json={"timezone": "Asia/Kolkata"})
        assert r.status_code == 409 and r.json()["code"] == "simulation_running"
    finally:
        env[0].state.live = None
    patch(admin, "Asia/Kolkata")


# ----------------------------------------------------------------------------- dates saisies, relevés manuels
def _manual_source(conn, weights_hour: int) -> int:
    """Source manuelle (répartition par profil : poids 10 à l'heure LOCALE `weights_hour`, 1 ailleurs) avec deux relevés d'index à 24 h d'écart."""
    import json
    flat = [1] * 24
    flat[weights_hour] = 10
    sid = conn.execute(
        """INSERT INTO flow_source (code, flow_id, kind, name, params, priority, status, origin)
           SELECT 'tz_manual', flow_id, 'manual', 'Relevé tz', %s::jsonb, 9, 'active', 'app' FROM flow WHERE code = %s RETURNING source_id""",
        (json.dumps({"distribute": "profile", "weekday": flat, "weekend": flat}), F1)).fetchone()["source_id"]
    day = dt.datetime(2026, 10, 6, 0, tzinfo=UTC)
    conn.execute("INSERT INTO flow_source_reading (source_id, ts, index_value) VALUES (%s, %s, 0), (%s, %s, 330)", (sid, day, sid, day + dt.timedelta(days=1)))
    return sid


def test_manual_readings_are_redistributed_on_local_hours(admin, brussels):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        sid = _manual_source(conn, 8)                              # 24 h, index 0 -> 330 : poids 10 à 8 h locale, 1 sinon (total 33) : 100 à l'heure forte
        try:
            from flowmon import sources
            sources.refresh_manual(conn, "tz_manual")
            rows = {r["ts"]: r["quantity"] for r in conn.execute("SELECT ts, quantity FROM flow_source_value WHERE source_id = %s", (sid,)).fetchall()}
            heavy = max(rows, key=rows.get)
            assert heavy.astimezone(ZoneInfo("Europe/Brussels")).hour == 8 and rows[heavy] == pytest.approx(100.0)
            patch(admin, "Asia/Kolkata")                             # +5:30 : l'heure locale 8 commence à 02:30 UTC ; une heure UTC pleine « commence » à xx:30 locales
            moved = {r["ts"]: r["quantity"] for r in conn.execute("SELECT ts, quantity FROM flow_source_value WHERE source_id = %s", (sid,)).fetchall()}
            assert moved != rows and sum(moved.values()) == pytest.approx(330.0) == pytest.approx(sum(rows.values()))      # même total, autres heures
            zone = ZoneInfo("Asia/Kolkata")
            heavy = max(moved, key=moved.get)
            assert heavy.astimezone(zone).hour == 8 and heavy.astimezone(zone).minute == 30             # la même heure d'horloge locale (8), lue à l'heure UTC pleine qui la contient
        finally:
            conn.execute("DELETE FROM flow_source_reading WHERE source_id = %s", (sid,))
            conn.execute("DELETE FROM flow_source_value WHERE source_id = %s", (sid,))
            conn.execute("DELETE FROM flow_source WHERE source_id = %s", (sid,))


def test_dates_of_app_tariffs_and_sources_follow_their_local_day(admin, brussels):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        zone = ZoneInfo
        brussels_midnight = dt.datetime(2026, 3, 1, 0, tzinfo=zone("Europe/Brussels"))
        precise = dt.datetime(2026, 3, 1, 9, 30, tzinfo=zone("Europe/Brussels"))
        conn.execute("""INSERT INTO tariff (code, resource_code, valid_from, valid_to, origin, description)
                        VALUES ('tz_app_midnight', 'elec', %s, %s, 'app', 'minuit'), ('tz_app_precise', 'elec', %s, NULL, 'app', 'heure précise'),
                               ('tz_delivery', 'elec', %s, NULL, 'delivery', 'plein')""",
                     (brussels_midnight, brussels_midnight + dt.timedelta(days=30), precise, brussels_midnight))
        flow_id = conn.execute("SELECT flow_id FROM flow WHERE code = %s", (F1,)).fetchone()["flow_id"]
        conn.execute("INSERT INTO flow_source (code, flow_id, kind, params, priority, status, valid_from, origin) VALUES ('tz_dated', %s, 'manual', '{}', 9, 'active', %s, 'app')",
                     (flow_id, brussels_midnight))
        try:
            patch(admin, "Pacific/Auckland")
            rows = {r["code"]: r for r in conn.execute("SELECT code, valid_from, valid_to FROM tariff WHERE code LIKE 'tz_%'").fetchall()}
            auckland = zone("Pacific/Auckland")
            assert rows["tz_app_midnight"]["valid_from"].astimezone(auckland) == dt.datetime(2026, 3, 1, 0, tzinfo=auckland)       # même jour civil, minuit d'Auckland
            assert rows["tz_app_midnight"]["valid_to"].astimezone(auckland) == dt.datetime(2026, 3, 31, 0, tzinfo=auckland)
            assert rows["tz_app_precise"]["valid_from"] == precise                                                              # un instant précis ne bouge pas
            assert rows["tz_delivery"]["valid_from"] == brussels_midnight                                                       # origine `delivery` : jamais touchée
            src = conn.execute("SELECT valid_from FROM flow_source WHERE code = 'tz_dated'").fetchone()
            assert src["valid_from"].astimezone(auckland) == dt.datetime(2026, 3, 1, 0, tzinfo=auckland)
            patch(admin, "Europe/Brussels")                                                                                     # aller-retour : retrouve ses valeurs
            back = conn.execute("SELECT valid_from FROM tariff WHERE code = 'tz_app_midnight'").fetchone()["valid_from"]
            assert back == brussels_midnight
        finally:
            conn.execute("DELETE FROM tariff WHERE code LIKE 'tz_%'")
            conn.execute("DELETE FROM flow_source WHERE code = 'tz_dated'")


# ----------------------------------------------------------------------------- lecture : l'API découpe par le fuseau de la BASE à chaque requête
def test_api_periods_and_buckets_follow_the_stored_zone(admin, brussels):
    patch(admin, "Pacific/Auckland")
    assert admin.get(f"{API}/site").json()["timezone"] == "Pacific/Auckland"
    got = admin.get(f"{API}/series?flows={F1}&from=2026-10-06&to=2026-10-08&granularity=day")
    assert got.status_code == 200, got.text
    assert got.json()["meta"]["from"] == "2026-10-06T00:00:00+13:00"           # « 2026-10-06 » = minuit d'Auckland, lu dans le fuseau CHANGÉ (rien en cache)
    points = got.json()["series"][0]["points"]
    assert [p["t"] for p in points][:2] == ["2026-10-06", "2026-10-07"] and [p["hours"] for p in points][:2] == [24, 24]


# ----------------------------------------------------------------------------- le chargement du fichier (flowmon load-config) applique le même changement
def test_loading_a_file_with_another_zone_applies_the_change_too(env, admin, brussels):
    """Un fichier modifié à la main puis chargé (`flowmon load-config`) ne doit pas laisser l'agrégat sur l'ancien fuseau."""
    cfg = read_config(env[1])
    cfg["site"]["timezone"] = "Asia/Kolkata"
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            summary = apply_config(conn, cfg)
        assert summary["timezone_change"]["from"] == "Europe/Brussels" and summary["timezone_change"]["to"] == "Asia/Kolkata"
        assert summary["timezone_change"]["aggregate"]["kind"] == "view"
    assert "Asia/Kolkata" in q("SELECT pg_get_viewdef('measurement_daily'::regclass) AS d")[0]["d"]
    assert {k.astimezone(UTC): v for k, v in days_of().items()} == expected_days("Asia/Kolkata")
    again = read_config(env[1])                                                 # le fichier du test dit toujours Bruxelles : on y revient
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            assert apply_config(conn, again)["timezone_change"]["to"] == "Europe/Brussels"
        with conn.transaction():
            assert apply_config(conn, again)["timezone_change"] is None         # rien à faire quand le fuseau ne change pas


def test_loading_is_refused_while_the_simulation_lock_is_held(env, brussels):
    from flowmon.loader import LoaderError
    cfg = read_config(env[1])
    cfg["site"]["timezone"] = "Asia/Kolkata"
    with psycopg.connect(URL, autocommit=True) as holder, psycopg.connect(URL, autocommit=True) as conn:
        assert holder.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
        with pytest.raises(LoaderError, match="simulation"):
            with conn.transaction():
                apply_config(conn, cfg)
    assert q("SELECT timezone FROM site")[0]["timezone"] == "Europe/Brussels"


# ----------------------------------------------------------------------------- un autre projet (schéma `p_<code>`)
def test_a_project_schema_changes_its_own_zone_only(env, admin, brussels):
    r = admin.post(f"{API}/projects", json={"name": "Usine Tz Lisbonne", "timezone": "Europe/Lisbon", "currency": "EUR"})
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    try:
        r = admin.patch(f"{API}/site?project={code}", json={"timezone": "Asia/Kathmandu"})
        assert r.status_code == 200 and r.json()["timezone"] == "Asia/Kathmandu"
        with psycopg.connect(URL, autocommit=True) as conn:
            with projects.use_schema(conn, f"p_{code}"):
                text = conn.execute("SELECT pg_get_viewdef('measurement_daily'::regclass)").fetchone()[0]
                assert "Asia/Kathmandu" in text and "Europe/Lisbon" not in text
        assert (env[1].parent / "projects" / f"{code}.yaml").read_text(encoding="utf-8").count("timezone: Asia/Kathmandu") == 1
        assert admin.get(f"{API}/site/settings").json()["timezone"] == "Europe/Brussels"          # le projet par défaut n'a pas bougé
        with psycopg.connect(URL, autocommit=True) as conn:
            assert "Europe/Brussels" in conn.execute("SELECT pg_get_viewdef('measurement_daily'::regclass)").fetchone()[0]
            row = conn.execute("SELECT project_code FROM public.audit_log WHERE action = 'config.timezone_change' ORDER BY audit_id DESC LIMIT 1").fetchone()
            assert row[0] == code
        with psycopg.connect(URL, autocommit=True) as other:                                     # la simulation ne concerne pas ce projet : le verrou n'empêche rien
            assert other.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]
            assert admin.patch(f"{API}/site?project={code}", json={"timezone": "Europe/Lisbon"}).status_code == 200
    finally:
        r = admin.post(f"{API}/projects/{code}/delete", json={"confirm": code, "password": ADMIN[1]})
        assert r.status_code in (200, 204), r.text
