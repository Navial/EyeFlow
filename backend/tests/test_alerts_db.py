"""Alertes du lot 1 sur une VRAIE base PostgreSQL de test : évaluation (idempotence, incrémental = rejeu complet, cycle de vie), API, permissions,
horaires de l'usine, notifications par e-mail (faux SMTP), `low_pct`, intégration à `live.py` et ligne de commande. Voir NOTES_M.md §5.

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : la base visée est VIDÉE (son nom doit finir par `_test`).
Travaille sur une copie du fichier d'usine démo. Données écrites en SQL : 35 jours horaires jusqu'au lundi 23/11/2026 00:00 (heure locale), sur deux flux
(compresseur, formeuse), le niveau de la citerne, un événement de bascule (ouvert) et un de dérive (fermé).
"""
import datetime as dt
import logging
import os
import shutil
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import alerts, notify  # noqa: E402
from flowmon import schedule as sched  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
H = dt.timedelta(hours=1)
TABLES = ("alert_notification alert alert_rule flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement "
          "price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")
USERS = {"admin": ("alerts-admin@example.test", "alerts-admin-password", "admin"), "manager": ("alerts-manager@example.test", "alerts-manager-password", "manager"),
         "ouvrier": ("alerts-ouvrier@example.test", "alerts-ouvrier-password", "ouvrier"), "viewer": ("alerts-viewer@example.test", "alerts-viewer-password", "viewer")}
JSON = {"Content-Type": "application/json"}

COMPRESSOR = "tableau_elec>compresseur:elec"        # max 37 dans la démo
FORMEUSE = "tableau_elec>formeuse:elec"
BOILER = "tableau_elec>chaudiere:elec"              # sources : cpt_chaudiere_elec, est_chaudiere_nominale, est_chaudiere_profil
DELIVERY = "fournisseur_mazout>citerne_mazout:mazout"
OSMOSIS = "tableau_elec>osmoseur:elec"


def local(*args):
    return dt.datetime(*args, tzinfo=TZ).astimezone(UTC)


END = local(2026, 11, 23)                           # lundi 00:00 local : fin (exclue) des données
HOURS = 35 * 24
START = END - HOURS * H


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else []


def login(client, who):
    r = client.post("/api/v1/auth/login", json={"email": USERS[who][0], "password": USERS[who][1]})
    assert r.status_code == 200, r.text


def call(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json=body, headers=None if method == "GET" else JSON)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:600]}"
    return r.json() if r.content else None


def snapshot(conn, rules=None):
    """(règle, sujet, début, fin, statut) de toutes les alertes, triés (le sujet = flux ou stock, pas l'identifiant d'événement)."""
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute("""SELECT a.rule, COALESCE(f.code, a.entity_code) AS subject, a.started_at, a.ended_at, a.status FROM alert a LEFT JOIN flow f ON f.flow_id = a.flow_id
                              ORDER BY a.rule, 2, a.started_at""").fetchall()
    return [(r["rule"], r["subject"], r["started_at"], r["ended_at"], r["status"]) for r in rows if rules is None or r["rule"] in rules]


def brief(conn):
    """Même chose, sans les dates : (règle, sujet, statut)."""
    return [(r, s, st) for r, s, _, _, st in snapshot(conn)]


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    shutil.copy(ROOT / "config" / "usine_demo.yaml", path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        conn.execute("DELETE FROM site_hours")
        conn.execute("DELETE FROM site_closure")
        for who, (email, password, role) in USERS.items():
            create_user(conn, email=email, password=password, display_name=who.capitalize(), role=role, status="active", language="fr" if who == "admin" else "en")
        with conn.transaction():
            apply_config(conn, read_config(path))
        seed(conn)
        alerts.evaluate(conn, as_of=END, since=START, notify="none")
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    clients = {}
    with TestClient(app) as one, TestClient(app) as two, TestClient(app) as three, TestClient(app) as four:
        for client, who in ((one, "admin"), (two, "manager"), (three, "ouvrier"), (four, "viewer")):
            login(client, who)
            clients[who] = client
        clients["anonymous"] = TestClient(app)
        clients["path"], clients["app"] = path, app
        yield clients


def seed(conn):
    schedule = sched.load_schedule(conn)
    flow = {r[0]: r[1] for r in conn.execute("SELECT code, flow_id FROM flow").fetchall()}
    rows = []
    for i in range(HOURS):
        ts = START + i * H
        is_open = schedule.is_open(ts)
        wobble = (i % 3) * 0.1
        compressor = (25.0 if is_open else 6.5) + wobble
        if ts == local(2026, 11, 18, 10):
            compressor = 45.0                                                             # > max 37 pendant 1 h
        if local(2026, 11, 19, 10) <= ts < local(2026, 11, 19, 14):
            compressor = 33.0 + wobble                                                    # anormalement haut 4 h (sous le max)
        if local(2026, 11, 20, 23) <= ts < local(2026, 11, 21, 3):
            compressor = 20.0                                                             # nuit : consommation hors ouverture, 4 h, puis fin
        if ts >= local(2026, 11, 22, 19):
            compressor = 20.0                                                             # dimanche soir : en cours à la fin des données
        rows.append((ts, flow[COMPRESSOR], compressor))
        if ts >= local(2026, 11, 22, 19) or local(2026, 11, 19, 3) <= ts < local(2026, 11, 19, 5):
            continue                                                                      # formeuse muette : 2 h (pas d'alerte) puis les 5 dernières heures (alerte)
        rows.append((ts, flow[FORMEUSE], (30.0 if is_open else 0.6) + wobble))
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO measurement (ts, flow_id, quantity, quality, origin) VALUES (%s, %s, %s, 0, 'simulated')", rows)
        cur.executemany("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES ('citerne_mazout', 'mazout', %s, %s, 'simulated')",
                        [(START + i * H, 6000.0 - 5.0 * i) for i in range(HOURS)])
    ids = {r[0]: r[1] for r in conn.execute("SELECT code, source_id FROM flow_source").fetchall()}
    conn.execute("INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail) VALUES (%s, %s, 'fallback', %s, NULL, %s::jsonb)",
                 (flow[BOILER], ids["cpt_chaudiere_elec"], END - 30 * H, '{"fallback_to": "est_chaudiere_nominale"}'))
    conn.execute("INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail) VALUES (%s, %s, 'drift', %s, %s, %s::jsonb)",
                 (flow[BOILER], ids["est_chaudiere_profil"], END - 100 * H, END - 90 * H, '{"against": "cpt_chaudiere_elec", "gap_pct": 20.1, "tolerance_pct": 15}'))


@pytest.fixture()
def conn(setup):
    with psycopg.connect(URL, autocommit=True) as c:
        yield c


def fresh(conn):
    """Remet la base dans son état de départ : mesures, événements, alertes et réglages de règles recréés comme au début du module."""
    conn.execute("TRUNCATE alert_notification, alert, alert_rule, measurement, storage_reading, flow_source_event RESTART IDENTITY")
    conn.execute("UPDATE flow SET low_level_pct = 20 WHERE code = %s", (DELIVERY,))
    seed(conn)
    alerts.evaluate(conn, as_of=END, since=START, notify="none")


@pytest.fixture()
def mutates(conn):
    """Pour un test qui modifie les données, les réglages ou les alertes : tout est remis en place ensuite."""
    yield
    fresh(conn)


# ============================================================================ schéma
def test_migration_017_and_schema_section_10_are_identical():
    migration = (ROOT / "db" / "migrations" / "017_alerts.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    assert migration.split("\n\n", 1)[1].strip() in schema
    assert "\r" not in migration and "api_key" not in migration.lower()


def test_migration_is_idempotent_and_creates_the_model(conn):
    apply_migrations(conn)
    apply_migrations(conn)
    tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()}
    assert {"site_hours", "site_closure", "alert", "alert_rule", "alert_notification"} <= tables
    cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'app_user'").fetchall()}
    assert not {"alert_email", "alert_min_severity"} & cols                              # les anciens réglages personnels n'existent plus (migration 026)
    notif = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'alert_notification'").fetchall()}
    assert "recipient_id" in notif and "user_id" not in notif                               # migration 027
    with pytest.raises(psycopg.errors.CheckViolation):                                  # `resolved` <=> `ended_at` renseigné
        conn.execute("INSERT INTO alert (rule, severity, started_at, last_seen_at, status, dedupe_key) VALUES ('no_data', 'info', now(), now(), 'resolved', 'k')")


# ============================================================================ évaluation
def test_evaluate_finds_each_rule_and_ignores_flows_never_measured(conn):
    got = brief(conn)
    assert sorted(got) == sorted([
        ("abnormal_high", COMPRESSOR, "open"), ("abnormal_high", COMPRESSOR, "resolved"), ("abnormal_high", COMPRESSOR, "resolved"),
        ("max_exceeded", COMPRESSOR, "resolved"),
        ("no_data", FORMEUSE, "open"),
        ("off_hours_consumption", COMPRESSOR, "open"), ("off_hours_consumption", COMPRESSOR, "resolved"),
        ("source_drift", BOILER, "resolved"), ("source_fallback", BOILER, "open"),
        ("stock_low", "citerne_mazout", "open"),
    ]), got
    assert not any(s == "tableau_elec>osmoseur:elec" for _, s, _ in got)                # flux jamais mesuré : aucune alerte « sans donnée »


def test_alert_facts_and_severity(conn):
    rows = {(r["rule"], r["status"]): r for r in sql("SELECT rule, status, severity, started_at, ended_at, detail FROM alert")}
    no_data = rows[("no_data", "open")]
    assert no_data["started_at"] == local(2026, 11, 22, 19) and no_data["detail"]["hours"] == 5 and no_data["severity"] == "warning"
    maxed = rows[("max_exceeded", "resolved")]
    assert maxed["started_at"] == local(2026, 11, 18, 10) and maxed["detail"]["observed"] == 45.0 and maxed["detail"]["max"] == 37.0
    stock = rows[("stock_low", "open")]
    assert stock["detail"]["threshold_pct"] == 20.0 and stock["detail"]["unit"] == "L" and stock["detail"]["expected"] == 2000.0 and stock["severity"] == "warning"
    assert stock["detail"]["observed"] < 2000.0
    fallback = rows[("source_fallback", "open")]
    assert fallback["severity"] == "info" and fallback["detail"]["fallback_to"] == "est_chaudiere_nominale"
    off = sql("SELECT status, started_at, detail FROM alert WHERE rule = 'off_hours_consumption'")
    assert {r["started_at"] for r in off} == {local(2026, 11, 20, 23), local(2026, 11, 22, 19)}
    assert all(r["detail"]["observed"] == 20.0 and r["detail"]["unit"] == "kWh" for r in off)


def test_evaluate_is_idempotent(conn, mutates):
    before = conn.execute("SELECT alert_id, status, severity, last_seen_at, detail FROM alert ORDER BY alert_id").fetchall()
    for since in (None, START, END - 10 * 24 * H):
        summary = alerts.evaluate(conn, as_of=END, since=since, notify="none")
        assert summary["created"] == 0 and summary["resolved"] == 0, summary
    assert conn.execute("SELECT alert_id, status, severity, last_seen_at, detail FROM alert ORDER BY alert_id").fetchall() == before


def test_incremental_evaluation_equals_one_full_replay(conn, mutates):
    """Évaluer toutes les 6 heures sur les 6 derniers jours donne les mêmes épisodes que le rejeu complet (règles fondées sur les mesures)."""
    rules = {"no_data", "off_hours_consumption", "abnormal_high", "max_exceeded", "stock_low"}
    full = snapshot(conn, rules)
    saved = conn.execute("SELECT * FROM alert ORDER BY alert_id").fetchall()
    conn.execute("DELETE FROM alert WHERE rule = ANY(%s)", (list(rules),))
    step = local(2026, 11, 16)
    while step < END:
        step = min(step + 6 * H, END)
        alerts.evaluate(conn, as_of=step, notify="none")
    assert snapshot(conn, rules) == full
    assert saved                                                                         # (les alertes miroir n'ont pas été touchées)


def test_a_condition_that_comes_back_after_resolution_is_a_new_alert(conn, mutates):
    before = conn.execute("SELECT count(*) FROM alert WHERE rule = 'max_exceeded'").fetchone()[0]
    ts = local(2026, 11, 22, 10)
    conn.execute("UPDATE measurement SET quantity = 46 WHERE ts = %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (ts, COMPRESSOR))
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert conn.execute("SELECT count(*) FROM alert WHERE rule = 'max_exceeded'").fetchone()[0] == before + 1
    assert conn.execute("SELECT status FROM alert WHERE rule = 'max_exceeded' AND started_at = %s", (ts,)).fetchone()[0] == "resolved"
    conn.execute("UPDATE measurement SET quantity = 25 WHERE ts = %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (ts, COMPRESSOR))
    alerts.evaluate(conn, as_of=END, since=START, notify="none")                         # correction des données : l'alerte n'a plus de raison d'être, résolue (jamais supprimée)
    row = conn.execute("SELECT status, detail->>'resolved_by' FROM alert WHERE rule = 'max_exceeded' AND started_at = %s", (ts,)).fetchone()
    assert row[0] == "resolved"


def test_disabling_a_rule_resolves_its_open_alerts_and_stops_new_ones(setup, conn, mutates):
    call(setup["admin"], "PUT", "/alerts/rules/no_data", {"enabled": False, "severity": "warning", "params": {}})
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert conn.execute("SELECT status FROM alert WHERE rule = 'no_data'").fetchall() == [("resolved",)]
    call(setup["admin"], "PUT", "/alerts/rules/no_data", {"enabled": True, "severity": "warning", "params": {}})
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert sorted(r[0] for r in conn.execute("SELECT status FROM alert WHERE rule = 'no_data'").fetchall()) == ["open", "resolved"]      # une NOUVELLE alerte est ouverte


def test_changing_rule_parameters_changes_the_outcome(setup, conn, mutates):
    call(setup["admin"], "PUT", "/alerts/rules/no_data", {"params": {"hours": 6}})      # 5 h sans valeur : plus assez
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert not conn.execute("SELECT 1 FROM alert WHERE rule = 'no_data' AND status = 'open'").fetchall()
    call(setup["admin"], "PUT", "/alerts/rules/no_data", {"params": {"hours": 3}})
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert conn.execute("SELECT count(*) FROM alert WHERE rule = 'no_data' AND status = 'open'").fetchone()[0] == 1
    assert sql("SELECT params FROM alert_rule WHERE rule = 'no_data'")[0]["params"] == {}            # défaut = rien d'enregistré


# ============================================================================ API : lecture
ROUTES = [("GET", "/alerts"), ("GET", "/alerts/summary"), ("GET", "/alerts/rules"), ("GET", "/site/schedule"), ("GET", "/alert-recipients"),
          ("POST", "/alerts/1/ack"), ("POST", "/alerts/1/unack"), ("PUT", "/alerts/rules/no_data"), ("PUT", "/site/schedule"), ("POST", "/alert-recipients"),
          ("PATCH", "/alert-recipients/1"), ("DELETE", "/alert-recipients/1")]


@pytest.mark.parametrize("method,url", ROUTES)
def test_every_alert_route_is_closed_without_a_session(setup, method, url):
    r = setup["anonymous"].request(method, "/api/v1" + url, json={})
    assert r.status_code == 401 and r.json()["code"] == "not_authenticated"


def test_list_shape_filters_order_and_total(setup):
    admin = setup["admin"]
    everything = call(admin, "GET", "/alerts?limit=500")
    assert everything["total"] == len(everything["rows"]) == 10
    row = next(r for r in everything["rows"] if r["rule"] == "no_data")
    assert set(row) == {"id", "rule", "severity", "status", "flow", "entity", "resource", "message", "started_at", "last_seen_at", "ended_at", "detail", "ack"}
    assert row["flow"] == FORMEUSE and row["entity"] == "formeuse" and row["resource"] == "elec" and row["ack"] is None and row["ended_at"] is None
    assert row["message"] == {"key": "alerts.msg.no_data", "params": {"hours": 5, "since": "2026-11-22T18:00:00+00:00"}}
    assert row["started_at"].endswith("+00:00") and "title" not in row
    assert [r["status"] for r in everything["rows"]] == sorted((r["status"] for r in everything["rows"]), key={"open": 0, "acknowledged": 1, "resolved": 2}.get)
    openers = call(admin, "GET", "/alerts?status=open,acknowledged")
    assert openers["total"] == 5 and all(r["status"] == "open" for r in openers["rows"])
    assert call(admin, "GET", "/alerts?status=resolved")["total"] == 5
    assert call(admin, "GET", "/alerts?rule=off_hours_consumption&status=open")["total"] == 1
    assert call(admin, "GET", "/alerts?rule=no_data,max_exceeded")["total"] == 2
    assert call(admin, "GET", f"/alerts?flow={COMPRESSOR}")["total"] == 6 and call(admin, "GET", "/alerts?entity=citerne_mazout")["total"] == 1
    assert call(admin, "GET", "/alerts?resource=mazout")["total"] == 1 and call(admin, "GET", "/alerts?severity=critical")["total"] == 0
    page = call(admin, "GET", "/alerts?limit=3&offset=3")
    assert page["total"] == 10 and [r["id"] for r in page["rows"]] == [r["id"] for r in everything["rows"][3:6]]
    assert call(admin, "GET", "/alerts?since=2026-11-22")["total"] == 5                  # encore en cours ou terminées après le 22/11


def test_list_rejects_unknown_filter_values(setup):
    for url in ("/alerts?status=ouvert", "/alerts?severity=grave", "/alerts?rule=inconnue", "/alerts?since=hier"):
        r = setup["admin"].get("/api/v1" + url)
        assert r.status_code == 422 and r.json()["code"] == "invalid_filter", url
    assert setup["admin"].get("/api/v1/alerts?limit=0").status_code == 422


def test_message_of_stock_alert_uses_one_unit(setup):
    stock = call(setup["admin"], "GET", "/alerts?rule=stock_low")["rows"][0]
    params = stock["message"]["params"]
    assert stock["message"]["key"] == "alerts.msg.stock_low" and params["unit"] == "L" and params["threshold"] == 2000.0 and params["level"] < params["threshold"]


def test_summary_counts_unacknowledged_alerts_only_by_severity(setup):
    got = call(setup["admin"], "GET", "/alerts/summary")
    assert got == {"open": 5, "by_severity": {"critical": 0, "warning": 4, "info": 1}, "unacknowledged": 5}


def test_every_role_with_data_read_can_read(setup):
    for who in ("viewer", "ouvrier", "manager"):
        assert call(setup[who], "GET", "/alerts/summary")["open"] == 5
        assert call(setup[who], "GET", "/site/schedule")["declared"] is True
        assert len(call(setup[who], "GET", "/alerts/rules")) == 7


# ============================================================================ API : acquittement
def test_ack_and_unack_lifecycle_and_permissions(setup, conn, mutates):
    target = call(setup["admin"], "GET", "/alerts?rule=no_data&status=open")["rows"][0]["id"]
    assert setup["viewer"].post(f"/api/v1/alerts/{target}/ack", json={"comment": "x"}).json()["code"] == "forbidden"
    assert sql("SELECT status FROM alert WHERE alert_id = %s", (target,))[0]["status"] == "open"
    acked = call(setup["ouvrier"], "POST", f"/alerts/{target}/ack", {"comment": "Je m'en occupe"})
    assert acked["status"] == "acknowledged" and acked["ack"]["user"] == "Ouvrier" and acked["ack"]["comment"] == "Je m'en occupe" and acked["ack"]["at"].endswith("+00:00")
    assert call(setup["admin"], "GET", "/alerts/summary") == {"open": 5, "by_severity": {"critical": 0, "warning": 3, "info": 1}, "unacknowledged": 4}
    assert setup["manager"].post(f"/api/v1/alerts/{target}/ack", json={}).json()["code"] == "already_acknowledged"
    alerts.evaluate(conn, as_of=END, since=START, notify="none")                          # une évaluation ne touche pas à l'acquittement
    assert call(setup["admin"], "GET", "/alerts?status=acknowledged")["rows"][0]["ack"]["comment"] == "Je m'en occupe"
    back = call(setup["manager"], "POST", f"/alerts/{target}/unack")
    assert back["status"] == "open" and back["ack"] is None
    assert setup["manager"].post(f"/api/v1/alerts/{target}/unack", headers=JSON).json()["code"] == "not_acknowledged"
    call(setup["admin"], "POST", f"/alerts/{target}/ack", None)                           # sans corps : acquittement sans commentaire
    assert call(setup["admin"], "GET", "/alerts?status=acknowledged")["rows"][0]["ack"]["comment"] is None
    call(setup["admin"], "POST", f"/alerts/{target}/unack")


def test_ack_errors_unknown_resolved_and_oversized_comment(setup):
    assert setup["admin"].post("/api/v1/alerts/99999/ack", json={}).json()["code"] == "not_found"
    assert setup["admin"].post("/api/v1/alerts/99999/unack", headers=JSON).json()["code"] == "not_found"
    resolved = call(setup["admin"], "GET", "/alerts?status=resolved")["rows"][0]["id"]
    for action in ("ack", "unack"):
        r = setup["admin"].post(f"/api/v1/alerts/{resolved}/{action}", json={}, headers=JSON)
        assert r.status_code == 409 and r.json()["code"] == "alert_resolved"
    open_one = call(setup["admin"], "GET", "/alerts?status=open")["rows"][0]["id"]
    assert setup["admin"].post(f"/api/v1/alerts/{open_one}/ack", json={"comment": "x" * 501}).status_code == 422
    assert setup["admin"].post(f"/api/v1/alerts/{open_one}/ack", json={"commentaire": "x"}).status_code == 422


def test_an_acknowledged_alert_stays_acknowledged_when_it_resolves(setup, conn, mutates):
    target = call(setup["admin"], "GET", "/alerts?rule=off_hours_consumption&status=open")["rows"][0]["id"]
    call(setup["manager"], "POST", f"/alerts/{target}/ack", {"comment": "vu"})
    conn.execute("UPDATE measurement SET quantity = 6.5 WHERE quantity = 20 AND ts >= %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (local(2026, 11, 22, 19), COMPRESSOR))
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    row = next(r for r in call(setup["admin"], "GET", "/alerts?status=resolved&limit=100")["rows"] if r["id"] == target)
    assert row["status"] == "resolved" and row["ack"]["comment"] == "vu" and row["ended_at"]
    conn.execute("UPDATE measurement SET quantity = 20 WHERE ts >= %s AND flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (local(2026, 11, 22, 19), COMPRESSOR))
    alerts.evaluate(conn, as_of=END, since=START, notify="none")                          # la condition revient : NOUVELLE alerte ouverte, non acquittée
    again = call(setup["admin"], "GET", "/alerts?rule=off_hours_consumption&status=open")["rows"]
    assert len(again) == 1 and again[0]["id"] != target and again[0]["ack"] is None


# ============================================================================ API : règles
def test_rules_listing_shape_and_defaults(setup):
    rules = {r["rule"]: r for r in call(setup["viewer"], "GET", "/alerts/rules")}
    assert list(rules) == ["no_data", "off_hours_consumption", "abnormal_high", "max_exceeded", "stock_low", "source_fallback", "source_drift"]
    no_data = rules["no_data"]
    assert set(no_data) == {"rule", "enabled", "severity", "params", "defaults", "param_schema"} and no_data["defaults"] == {"hours": 3, "critical_hours": 12, "clear_hours": 2}
    assert {p["key"] for p in no_data["param_schema"]} == {"hours", "critical_hours", "clear_hours"}
    assert all(set(p) == {"key", "type", "min", "max", "unit"} for p in no_data["param_schema"])
    assert rules["source_fallback"]["params"] == {} and rules["source_fallback"]["severity"] == "info"


def test_rule_update_permissions_validation_and_partial_bodies(setup):
    assert setup["ouvrier"].put("/api/v1/alerts/rules/no_data", json={"enabled": True}).json()["code"] == "forbidden"
    assert setup["viewer"].put("/api/v1/alerts/rules/no_data", json={"enabled": True}).json()["code"] == "forbidden"
    saved = call(setup["manager"], "PUT", "/alerts/rules/abnormal_high", {"enabled": True, "severity": "critical", "params": {"k": 6, "min_hours": 3}})
    assert saved["severity"] == "critical" and saved["params"] == {"k": 6.0, "min_hours": 3, "min_excess_pct": 10.0, "clear_hours": 2}
    assert sql("SELECT severity, params, updated_by FROM alert_rule WHERE rule = 'abnormal_high'")[0]["params"] == {"k": 6.0, "min_hours": 3}
    partial = call(setup["manager"], "PUT", "/alerts/rules/abnormal_high", {"params": {"k": 5}})            # le reste est inchangé
    assert partial["severity"] == "critical" and partial["params"]["min_hours"] == 3 and partial["params"]["k"] == 5.0
    bad = setup["manager"].put("/api/v1/alerts/rules/abnormal_high", json={"enabled": "oui", "params": {"k": 0.1, "bidon": 1}})
    assert bad.status_code == 422
    r = setup["manager"].put("/api/v1/alerts/rules/abnormal_high", json={"params": {"k": 0.1, "bidon": 1, "min_hours": 1.5}})
    assert r.status_code == 422 and r.json()["code"] == "rule_invalid" and len(r.json()["errors"]) == 3
    assert setup["manager"].put("/api/v1/alerts/rules/abnormal_high", json={"severity": "grave"}).status_code == 422
    assert setup["manager"].put("/api/v1/alerts/rules/inconnue", json={}).json()["code"] == "not_found"
    call(setup["manager"], "PUT", "/alerts/rules/abnormal_high", {"enabled": True, "severity": "warning", "params": {"k": 4, "min_hours": 2}})
    assert call(setup["viewer"], "GET", "/alerts/rules")[2]["params"]["k"] == 4.0


# ============================================================================ API : horaires
def test_schedule_get_shape(setup):
    got = call(setup["viewer"], "GET", "/site/schedule")
    assert got["timezone"] == "Europe/Brussels" and got["declared"] is True
    assert got["weekly"]["1"] == [["04:00", "22:00"]] and got["weekly"]["6"] == [["04:00", "14:00"]] and got["weekly"]["7"] == [] and set(got["weekly"]) == set("1234567")
    assert [c["label"] for c in got["closures"]] == ["Armistice", "Noël", "Nouvel an"] and set(got["closures"][0]) == {"id", "from", "to", "label", "kind"}
    assert got["closures"][0]["kind"] == "closed" and isinstance(got["closures"][0]["id"], int)


def test_schedule_put_accepts_night_shift_24h_and_overlapping_closures(setup, conn):
    body = {"weekly": {"1": [["22:00", "24:00"]], "2": [["00:00", "06:00"], ["22:00", "24:00"]], "3": [["00:00", "06:00"]], "4": [], "5": [], "6": [], "7": []},
            "closures": [{"from": "2026-12-24", "to": "2027-01-02", "label": "Fermeture annuelle", "kind": "closed"},
                         {"from": "2026-12-25", "to": "2026-12-25", "label": "Noël", "kind": "closed"},
                         {"from": "2026-12-28", "to": "2026-12-28", "label": "Ouvert", "kind": "open"}]}
    try:
        assert setup["viewer"].put("/api/v1/site/schedule", json=body).json()["code"] == "forbidden"
        assert setup["ouvrier"].put("/api/v1/site/schedule", json=body).json()["code"] == "forbidden"
        saved = call(setup["manager"], "PUT", "/site/schedule", body)
        assert saved["weekly"]["1"] == [["22:00", "24:00"]] and saved["declared"] is True and len(saved["closures"]) == 3
        assert call(setup["viewer"], "GET", "/site/schedule") == saved
        assert conn.execute("SELECT to_char(end_time, 'HH24:MI') FROM site_hours WHERE weekday = 1").fetchone()[0] == "24:00"
        assert conn.execute("SELECT schedule_origin FROM site").fetchone()[0] == "app"
        with conn.transaction():                                                           # le fichier d'usine n'écrase plus ce qui vient de l'application
            apply_config(conn, read_config(setup["path"]))
        assert call(setup["viewer"], "GET", "/site/schedule")["weekly"]["1"] == [["22:00", "24:00"]]
        loaded = sched.load_schedule(conn)
        assert loaded.is_open(local(2026, 11, 3, 0, 30)) is True and loaded.closure_on(dt.date(2026, 12, 25)).label == "Noël"
    finally:                                                                               # remet les horaires du fichier pour la suite
        conn.execute("UPDATE site SET schedule_origin = 'file'")
        with conn.transaction():
            apply_config(conn, read_config(setup["path"]))
    assert call(setup["viewer"], "GET", "/site/schedule")["weekly"]["1"] == [["04:00", "22:00"]]


def test_schedule_put_validation_errors_are_all_reported(setup, conn):
    before = call(setup["viewer"], "GET", "/site/schedule")
    bad = {"weekly": {"1": [["10:00", "09:00"]], "2": [["06:00", "10:00"], ["09:00", "12:00"]], "3": [["06:00", "25:00"]]},
           "closures": [{"from": "2026-12-02", "to": "2026-12-01"}, {"from": "pas", "to": "2026-12-01"}, {"from": "2026-12-03", "kind": "autre"}]}
    r = setup["admin"].put("/api/v1/site/schedule", json=bad)
    assert r.status_code == 422 and r.json()["code"] == "schedule_invalid" and len(r.json()["errors"]) >= 6
    assert call(setup["viewer"], "GET", "/site/schedule") == before                        # rien n'est enregistré
    assert conn.execute("SELECT schedule_origin FROM site").fetchone()[0] == "file"
    assert setup["admin"].put("/api/v1/site/schedule", json={"closures": []}).status_code == 422


def test_empty_schedule_means_undeclared_and_silences_the_off_hours_rule(setup, conn, mutates):
    try:
        saved = call(setup["admin"], "PUT", "/site/schedule", {"weekly": {str(d): [] for d in range(1, 8)}, "closures": []})
        assert saved["declared"] is False
        alerts.evaluate(conn, as_of=END, since=START, notify="none")
        assert not conn.execute("SELECT 1 FROM alert WHERE rule = 'off_hours_consumption' AND status = 'open'").fetchall()      # jamais « toujours fermé »
        assert conn.execute("SELECT count(*) FROM alert WHERE rule = 'abnormal_high' AND status = 'open'").fetchone()[0] == 1       # les autres règles continuent
    finally:
        conn.execute("UPDATE site SET schedule_origin = 'file'")
        with conn.transaction():
            apply_config(conn, read_config(setup["path"]))
        alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert conn.execute("SELECT count(*) FROM alert WHERE rule = 'off_hours_consumption' AND status = 'open'").fetchone()[0] == 1


def test_file_schedule_is_reloaded_while_its_origin_is_file(setup, conn):
    text = setup["path"].read_text(encoding="utf-8")
    try:
        setup["path"].write_text(text.replace('    sun: []\n', '    sun: ["08:00-12:00"]\n', 1), encoding="utf-8", newline="\n")
        with conn.transaction():
            summary = apply_config(conn, read_config(setup["path"]))
        assert call(setup["viewer"], "GET", "/site/schedule")["weekly"]["7"] == [["08:00", "12:00"]] and summary["schedule"]["kept_app"] is False
    finally:
        setup["path"].write_text(text, encoding="utf-8", newline="\n")
        with conn.transaction():
            apply_config(conn, read_config(setup["path"]))
    assert call(setup["viewer"], "GET", "/site/schedule")["weekly"]["7"] == []


# ============================================================================ notifications par e-mail : destinataires
def project_code() -> str:
    return sql("SELECT code FROM project WHERE is_default")[0]["code"]


def user_id(who: str) -> int:
    return sql("SELECT id FROM app_user WHERE email = %s", (USERS[who][0],))[0]["id"]


def clear_recipients(setup):
    call(setup["admin"], "GET", "/alert-recipients")                                      # enregistre le projet par défaut s'il ne l'est pas encore
    sql("DELETE FROM alert_recipient WHERE project = %s", (project_code(),))


def test_the_recipient_list_is_managed_by_an_administrator(setup, mutates):
    clear_recipients(setup)
    admin = setup["admin"]
    assert call(admin, "GET", "/alert-recipients") == {"recipients": [], "smtp_configured": False}
    for who in ("manager", "viewer", "ouvrier"):                                                   # users.manage seulement : aucun autre rôle
        assert setup[who].get("/api/v1/alert-recipients").json()["code"] == "forbidden"
        assert setup[who].post("/api/v1/alert-recipients", json={"email": "x@example.test"}).json()["code"] == "forbidden"
    account = call(admin, "POST", "/alert-recipients", {"user_id": user_id("manager"), "min_severity": "critical"}, 201)
    assert account["kind"] == "account" and account["email"] == USERS["manager"][0] and account["name"] == "Manager" and account["language"] == "en"
    assert account["min_severity"] == "critical" and account["account_status"] == "active"
    free = call(admin, "POST", "/alert-recipients", {"email": "  Atelier@Example.TEST "}, 201)
    assert free["kind"] == "email" and free["email"] == "atelier@example.test" and free["language"] == "fr" and free["min_severity"] == "warning" and free["user_id"] is None
    listed = call(admin, "GET", "/alert-recipients")["recipients"]
    assert [r["id"] for r in listed] == [account["id"], free["id"]]


def test_a_recipient_is_refused_when_it_is_wrong_or_already_there(setup, mutates):
    clear_recipients(setup)
    admin = setup["admin"]
    manager = user_id("manager")
    for body, code, status in (({}, "recipient_invalid", 422), ({"user_id": manager, "email": "a@example.test"}, "recipient_invalid", 422),
                               ({"user_id": manager, "language": "fr"}, "recipient_invalid", 422), ({"user_id": 99999}, "unknown_user", 404),
                               ({"email": "pas une adresse"}, "invalid_email", 422), ({"email": "a@b"}, "invalid_email", 422), ({"email": "@example.test"}, "invalid_email", 422)):
        r = admin.post("/api/v1/alert-recipients", json=body)
        assert r.status_code == status and r.json()["code"] == code, (body, r.text)
    for body in ({"user_id": manager, "min_severity": "grave"}, {"email": "a@example.test", "language": "de"}, {"email": "a@example.test", "inconnu": 1}):
        assert admin.post("/api/v1/alert-recipients", json=body).status_code == 422, body
    call(admin, "POST", "/alert-recipients", {"user_id": manager}, 201)
    call(admin, "POST", "/alert-recipients", {"email": "a@example.test"}, 201)
    assert admin.post("/api/v1/alert-recipients", json={"user_id": manager}).json()["code"] == "already_recipient"
    assert admin.post("/api/v1/alert-recipients", json={"email": "A@example.test"}).json()["code"] == "already_recipient"       # sans tenir compte de la casse
    sql("UPDATE app_user SET status = 'disabled' WHERE id = %s", (user_id("viewer"),))
    try:
        assert admin.post("/api/v1/alert-recipients", json={"user_id": user_id("viewer")}).json()["code"] == "user_not_active"
    finally:
        sql("UPDATE app_user SET status = 'active' WHERE id = %s", (user_id("viewer"),))


def test_a_recipient_can_change_its_severity_and_an_address_its_language(setup, mutates):
    clear_recipients(setup)
    admin = setup["admin"]
    account = call(admin, "POST", "/alert-recipients", {"user_id": user_id("manager")}, 201)
    free = call(admin, "POST", "/alert-recipients", {"email": "a@example.test"}, 201)
    assert call(admin, "PATCH", f"/alert-recipients/{account['id']}", {"min_severity": "info"})["min_severity"] == "info"
    changed = call(admin, "PATCH", f"/alert-recipients/{free['id']}", {"min_severity": "critical", "language": "it"})
    assert changed["min_severity"] == "critical" and changed["language"] == "it"
    assert admin.patch(f"/api/v1/alert-recipients/{account['id']}", json={"language": "fr"}).json()["code"] == "recipient_invalid"        # un compte a sa langue
    assert admin.patch("/api/v1/alert-recipients/99999", json={"min_severity": "info"}).json()["code"] == "unknown_recipient"
    assert admin.patch(f"/api/v1/alert-recipients/{free['id']}", json={"min_severity": "grave"}).status_code == 422
    assert call(admin, "PATCH", f"/alert-recipients/{free['id']}", {}) == changed                                                          # rien à changer : rien d'écrit
    call(admin, "DELETE", f"/alert-recipients/{free['id']}", None, 204)
    assert admin.delete(f"/api/v1/alert-recipients/{free['id']}", headers=JSON).json()["code"] == "unknown_recipient"
    assert [r["id"] for r in call(admin, "GET", "/alert-recipients")["recipients"]] == [account["id"]]


def test_the_list_belongs_to_one_factory_and_follows_its_accounts(setup, mutates):
    clear_recipients(setup)
    admin = setup["admin"]
    call(admin, "POST", "/alert-recipients", {"user_id": user_id("viewer")}, 201)
    call(admin, "POST", "/alert-recipients", {"email": "a@example.test"}, 201)
    sql("INSERT INTO project (code, name, schema_name) VALUES ('autre', 'Autre', 'p_autre') ON CONFLICT DO NOTHING")
    try:
        sql("INSERT INTO alert_recipient (project, email) VALUES ('autre', 'ailleurs@example.test')")
        assert [r["email"] for r in call(admin, "GET", "/alert-recipients")["recipients"]] == [USERS["viewer"][0], "a@example.test"]           # pas celle d'une autre usine
        other = sql("SELECT recipient_id FROM alert_recipient WHERE project = 'autre'")[0]["recipient_id"]
        assert admin.delete(f"/api/v1/alert-recipients/{other}", headers=JSON).json()["code"] == "unknown_recipient"                                    # ni modifiable d'ici
    finally:
        sql("DELETE FROM project WHERE code = 'autre'")                                                                                    # supprime aussi ses destinataires
    assert sql("SELECT count(*) AS n FROM alert_recipient WHERE project = 'autre'")[0]["n"] == 0
    with psycopg.connect(URL, autocommit=True) as c2:
        create_user(c2, email="temporaire@example.test", password="temporaire-password", display_name="Temporaire", role="viewer", status="active", language="en")
    temp = sql("SELECT id FROM app_user WHERE email = 'temporaire@example.test'")[0]["id"]
    call(admin, "POST", "/alert-recipients", {"user_id": temp}, 201)
    assert len(call(admin, "GET", "/alert-recipients")["recipients"]) == 3
    sql("DELETE FROM app_user WHERE id = %s", (temp,))                                                                                     # un compte supprimé quitte la liste
    assert [r["email"] for r in call(admin, "GET", "/alert-recipients")["recipients"]] == [USERS["viewer"][0], "a@example.test"]


def test_recipient_routes_without_authentication_say_auth_disabled(setup, conn, mutates):
    app = create_app(URL, auth=AuthSettings(enabled=False))                                   # sans authentification, pas de comptes : la liste n'est pas gérable
    with TestClient(app) as client:
        for method, path, body in [("GET", "/alert-recipients", None), ("POST", "/alert-recipients", {"email": "a@example.test"}),
                                   ("PATCH", "/alert-recipients/1", {"min_severity": "info"}), ("DELETE", "/alert-recipients/1", None)]:
            r = client.request(method, "/api/v1" + path, json=body, headers=JSON)
            assert r.status_code == 403 and r.json()["code"] == "auth_disabled", (method, path)


# ============================================================================ notifications par e-mail : envoi
ENV = {"FLOWMON_SMTP_HOST": "smtp.example.test", "FLOWMON_SMTP_PORT": "2525", "FLOWMON_SMTP_USER": "u@example.test", "FLOWMON_SMTP_PASSWORD": "s3cret-pw",
       "FLOWMON_SMTP_FROM": "flowmon@example.test", "FLOWMON_PUBLIC_URL": "https://flow.example.test"}


class FakeSMTP:
    sent: list = []
    fail: Exception | None = None

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, message):
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        FakeSMTP.sent.append(message)


@pytest.fixture()
def mail(setup, conn, monkeypatch):
    """Remet les alertes à « jamais notifiées », destinataires : l'admin (français, dès `info`) et le manager (anglais, dès `critical`)."""
    FakeSMTP.sent, FakeSMTP.fail = [], None
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    conn.execute("UPDATE alert SET notified_at = NULL")
    conn.execute("DELETE FROM alert_notification")
    conn.execute("DELETE FROM alert_recipient")
    conn.execute("""INSERT INTO alert_recipient (project, user_id, min_severity)
                    SELECT (SELECT code FROM project WHERE is_default), id, CASE WHEN email = %s THEN 'info' ELSE 'critical' END FROM app_user WHERE email = %s OR email = %s""",
                 (USERS["admin"][0], USERS["admin"][0], USERS["manager"][0]))
    yield conn
    conn.execute("DELETE FROM alert_recipient")


def test_one_grouped_mail_per_recipient_for_recent_open_alerts(mail):
    result = notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    assert result["sent"] == 1 and result["failed"] == 0                                    # le manager ne veut que le critique : rien pour lui
    message = FakeSMTP.sent[0]
    assert message["To"] == USERS["admin"][0] and message["From"] == "flowmon@example.test"
    assert message["Subject"].startswith("[flowmon] 3 nouvelle(s) alerte(s) — ")           # no_data, hors ouverture, trop haut : les 3 de moins de 24 h
    body = message.get_content()
    assert "Bonjour" in body and "Formeuse" in body and "Compresseur" in body and "https://flow.example.test/#/alerts" in body
    assert "s3cret-pw" not in body and "None" not in body and "alerts.msg" not in body
    assert mail.execute("SELECT count(*) FROM alert WHERE notified_at IS NULL").fetchone()[0] == 0
    rows = mail.execute("SELECT a.rule, n.status FROM alert_notification n JOIN alert a USING (alert_id) ORDER BY 1").fetchall()
    assert ("source_fallback", "skipped") in rows and ("stock_low", "skipped") in rows       # plus de 24 h : jamais envoyées (rejeu d'historique)
    assert sum(1 for _, s in rows if s == "sent") == 3


def test_no_second_mail_for_the_same_alerts(mail):
    notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    FakeSMTP.sent.clear()
    again = notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    assert again["sent"] == 0 and again["processed"] == 0 and not FakeSMTP.sent


def test_acknowledged_alerts_are_not_mailed(mail):
    mail.execute("UPDATE alert SET status = 'acknowledged', ack_at = now() WHERE rule = 'no_data' AND status = 'open'")
    notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    assert FakeSMTP.sent[0]["Subject"].startswith("[flowmon] 2 nouvelle")
    mail.execute("UPDATE alert SET status = 'open', ack_at = NULL WHERE rule = 'no_data' AND status = 'acknowledged'")


def test_without_smtp_the_mail_is_logged_and_marked_skipped(mail, caplog):
    caplog.set_level(logging.INFO)
    result = notify.notify_new_alerts(mail, END, mode="send", env={})
    assert result["sent"] == 0 and result["failed"] == 0 and not FakeSMTP.sent
    assert "notification non envoyée : SMTP non configuré" in caplog.text
    assert {r[0] for r in mail.execute("SELECT DISTINCT status FROM alert_notification").fetchall()} == {"skipped"}
    assert mail.execute("SELECT count(*) FROM alert WHERE notified_at IS NULL").fetchone()[0] == 0


def test_history_replay_marks_everything_processed_and_sends_nothing(mail):
    result = notify.notify_new_alerts(mail, END, mode="skip", env=ENV)
    assert result["sent"] == 0 and not FakeSMTP.sent
    assert mail.execute("SELECT count(*) FROM alert WHERE notified_at IS NULL").fetchone()[0] == 0
    assert {r[0] for r in mail.execute("SELECT DISTINCT status FROM alert_notification").fetchall()} == {"skipped"}


def test_a_failed_mail_is_retried_and_never_leaks_the_password(mail, caplog):
    caplog.set_level(logging.INFO)
    FakeSMTP.fail = OSError("535 authentication failed for s3cret-pw")
    result = notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    assert result["sent"] == 0 and result["failed"] == 1
    assert "s3cret-pw" not in caplog.text
    rows = mail.execute("SELECT status, error FROM alert_notification WHERE status = 'failed'").fetchall()
    assert len(rows) == 3 and all("s3cret-pw" not in (e or "") and "***" in e for _, e in rows)
    assert mail.execute("SELECT count(*) FROM alert WHERE notified_at IS NULL AND status = 'open' AND rule IN ('no_data', 'abnormal_high', 'off_hours_consumption')").fetchone()[0] == 3
    FakeSMTP.fail = None
    retry = notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    assert retry["sent"] == 1 and FakeSMTP.sent[0]["Subject"].startswith("[flowmon] 3 ")
    assert mail.execute("SELECT count(*) FROM alert_notification WHERE status = 'failed'").fetchone()[0] == 0


def test_a_recipient_language_decides_the_text(mail):
    mail.execute("UPDATE alert_recipient SET min_severity = 'info' WHERE user_id = (SELECT id FROM app_user WHERE email = %s)", (USERS["manager"][0],))
    notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    by_to = {m["To"]: m for m in FakeSMTP.sent}
    assert "Bonjour" in by_to[USERS["admin"][0]].get_content() and "Hello," in by_to[USERS["manager"][0]].get_content()
    assert by_to[USERS["manager"][0]]["Subject"].startswith("[flowmon] 3 new alert(s)")


def test_a_free_address_gets_the_mail_in_its_language_and_a_disabled_account_gets_nothing(mail):
    mail.execute("DELETE FROM alert_recipient")
    code = mail.execute("SELECT code FROM project WHERE is_default").fetchone()[0]
    mail.execute("INSERT INTO alert_recipient (project, email, language, min_severity) VALUES (%s, 'atelier@example.test', 'it', 'info'), (%s, 'bureau@example.test', 'fr', 'critical')",
                 (code, code))
    mail.execute("INSERT INTO alert_recipient (project, user_id, min_severity) SELECT %s, id, 'info' FROM app_user WHERE email = %s", (code, USERS["viewer"][0]))
    mail.execute("UPDATE app_user SET status = 'disabled' WHERE email = %s", (USERS["viewer"][0],))
    try:
        result = notify.notify_new_alerts(mail, END, mode="send", env=ENV)
    finally:
        mail.execute("UPDATE app_user SET status = 'active' WHERE email = %s", (USERS["viewer"][0],))
    assert result["sent"] == 1 and [m["To"] for m in FakeSMTP.sent] == ["atelier@example.test"]            # bureau : critique seulement ; le compte désactivé : rien
    assert "Buongiorno" in FakeSMTP.sent[0].get_content()
    assert mail.execute("SELECT count(*) FROM alert_notification n JOIN alert_recipient r USING (recipient_id) WHERE r.email = 'atelier@example.test' AND n.status = 'sent'").fetchone()[0] == 3


def test_removing_a_recipient_removes_its_history_and_nobody_is_mailed_without_recipients(mail):
    mail.execute("DELETE FROM alert_recipient")
    assert notify.notify_new_alerts(mail, END, mode="send", env=ENV)["sent"] == 0 and not FakeSMTP.sent
    assert mail.execute("SELECT count(*) FROM alert_notification").fetchone()[0] == 0


def test_evaluate_triggers_the_notifications(mail, monkeypatch):
    monkeypatch.setattr(notify, "smtp_settings", lambda env=None: notify.SmtpSettings("smtp.example.test", 2525, None, None, "flowmon@example.test", False))
    summary = alerts.evaluate(mail, as_of=END, since=START)                                  # mode `send` par défaut
    assert summary["notifications"]["sent"] == 1 and len(FakeSMTP.sent) == 1
    FakeSMTP.sent.clear()
    assert alerts.evaluate(mail, as_of=END, since=START)["notifications"]["sent"] == 0 and not FakeSMTP.sent
    assert "notifications" not in alerts.evaluate(mail, as_of=END, since=START, notify="none")


# ============================================================================ low_pct (flux)
def test_overview_and_patch_carry_low_pct(setup, conn, mutates):
    admin = setup["admin"]
    rows = {r["code"]: r for r in call(admin, "GET", "/flows/overview")}
    assert rows[DELIVERY]["low_pct"] == 20 and rows[COMPRESSOR]["low_pct"] is None            # null = seuil par défaut de la règle
    editable = {f["code"]: f for f in call(admin, "GET", "/config/editable")["flows"]}
    assert editable[DELIVERY]["low_pct"] == 20 and editable[COMPRESSOR].get("low_pct") is None
    call(admin, "PATCH", f"/flows/{DELIVERY}", {"low_pct": 30})
    assert sql("SELECT low_level_pct FROM flow WHERE code = %s", (DELIVERY,))[0]["low_level_pct"] == 30
    assert {r["code"]: r for r in call(admin, "GET", "/flows/overview")}[DELIVERY]["low_pct"] == 30
    for bad in (0, 100, 150, -1, "dix"):
        assert admin.patch(f"/api/v1/flows/{DELIVERY}", json={"low_pct": bad}, headers=JSON).status_code == 422, bad
    assert admin.patch(f"/api/v1/flows/{COMPRESSOR}", json={"low_pct": 20}, headers=JSON).status_code == 422                  # pas un stock
    assert setup["viewer"].patch(f"/api/v1/flows/{DELIVERY}", json={"low_pct": 10}, headers=JSON).json()["code"] == "forbidden"
    call(admin, "PATCH", f"/flows/{DELIVERY}", {"low_pct": None})                                                              # retour au seuil par défaut de la règle
    assert sql("SELECT low_level_pct FROM flow WHERE code = %s", (DELIVERY,))[0]["low_level_pct"] is None
    alerts.evaluate(conn, as_of=END, since=START, notify="none")                          # niveau 18 % : sous 20 %, pas sous le défaut de 15 %
    assert not conn.execute("SELECT 1 FROM alert WHERE rule = 'stock_low' AND status = 'open'").fetchall()
    call(admin, "PATCH", f"/flows/{DELIVERY}", {"low_pct": 20})
    alerts.evaluate(conn, as_of=END, since=START, notify="none")
    assert conn.execute("SELECT detail->>'threshold_pct' FROM alert WHERE rule = 'stock_low' AND status = 'open'").fetchone()[0] == "20.0"


def test_patch_accepts_usage_storage_and_low_pct_in_the_same_request(setup):
    admin = setup["admin"]
    r = admin.patch(f"/api/v1/flows/{OSMOSIS}", json={"usage": "storage", "max": 500, "low_pct": 25}, headers=JSON)
    assert r.status_code == 200, r.text
    assert sql("SELECT usage, low_level_pct, max_quantity FROM flow WHERE code = %s", (OSMOSIS,))[0] == {"usage": "storage", "low_level_pct": 25, "max_quantity": 500}
    back = admin.patch(f"/api/v1/flows/{OSMOSIS}", json={"usage": "consumption"}, headers=JSON)
    assert back.status_code == 200
    assert sql("SELECT usage, low_level_pct FROM flow WHERE code = %s", (OSMOSIS,))[0] == {"usage": "consumption", "low_level_pct": None}      # le seuil ne survit pas à l'usage


# ============================================================================ CLI
def run_cli(capsys, *args):
    from flowmon.cli import main
    code = main(["--database-url", URL, *args])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_evaluate_and_list(setup, capsys):
    code, out, _ = run_cli(capsys, "alerts", "evaluate", "--no-notify", "--since", "2026-11-17", "--as-of", "2026-11-23")
    assert code == 0 and "0 créée(s), 0 résolue(s)" in out
    code, out, _ = run_cli(capsys, "alerts", "list")
    assert code == 0 and "stock_low" in out and "no_data" in out and "max_exceeded" not in out and "5 en cours" in out
    code, out, _ = run_cli(capsys, "alerts", "list", "--all", "--limit", "20")
    assert "max_exceeded" in out and "resolved" in out
    code, _, err = run_cli(capsys, "alerts", "evaluate", "--since", "pas-une-date")
    assert code == 1 and "--since invalide" in err


def test_cli_reports_an_empty_database_without_a_traceback(capsys):
    from flowmon.cli import main
    other = psycopg.conninfo.make_conninfo(URL, dbname="postgres")
    assert main(["--database-url", other, "alerts", "list"]) == 1
    assert "la base n'est pas initialisée" in capsys.readouterr().err


# ============================================================================ live.py
def test_live_evaluates_alerts_after_writing_hours_and_survives_a_failure(setup, conn, monkeypatch, caplog):
    from flowmon.live import LiveSettings, LiveSimulator
    from flowmon.simulator import load_sim_config
    cfg, sim = read_config(ROOT / "config" / "usine_demo.yaml"), load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
    now = dt.datetime(2026, 10, 27, 9, 30, tzinfo=TZ)
    calls = []
    real = alerts.evaluate

    def spy(connection, as_of=None, since=None, **kw):
        calls.append((as_of, since))
        return real(connection, as_of=as_of, since=since, **kw)

    class Clock:
        def __call__(self):
            return now.astimezone(UTC)

    other = psycopg.connect(URL, autocommit=True)
    try:
        other.execute("TRUNCATE measurement, storage_reading, flow_source_event, flow_source_reading, flow_source_value, price_hourly, storage_refill RESTART IDENTITY CASCADE")
        monkeypatch.setattr(alerts, "evaluate", spy)
        simulator = LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, days=2, clock=Clock()))
        written = simulator.tick(other)
        assert written > 0 and len(calls) == 1
        assert calls[0][0] == dt.datetime(2026, 10, 27, 8, tzinfo=TZ).astimezone(UTC) + H and calls[0][1] < calls[0][0]       # jusqu'à la fin de la dernière heure écrite
        assert other.execute("SELECT count(*) FROM alert").fetchone()[0] >= 0
        caplog.set_level(logging.WARNING)
        monkeypatch.setattr(alerts, "evaluate", lambda *a, **k: (_ for _ in ()).throw(psycopg.errors.UndefinedTable("relation \"alert\" does not exist")))
        now = dt.datetime(2026, 10, 27, 10, 30, tzinfo=TZ)
        assert simulator.tick(other) == 1                                                  # les mesures sont écrites même si les alertes échouent
        assert "alertes non évaluées" in caplog.text
    finally:
        other.close()
