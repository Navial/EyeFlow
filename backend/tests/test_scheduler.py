"""Évaluation périodique sans simulateur (NOTES_O.md §17.2, O22) : réglages, fenêtre, passe par projet, verrou du meneur, simulation active,
capteur muet -> bascule -> alerte, pas de notification en double, erreur d'un projet isolée, démarrage / arrêt avec l'API.

Réglages et fenêtre : sans base. Le reste : VRAIE base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE, nom en `_test`). Toutes les valeurs sont
posées par le test (aucune valeur du simulateur).
"""
import datetime as dt
import os
import time
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon import live, projects, scheduler
from flowmon.auth.store import create_user
from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations
from flowmon.scheduler import SchedulerSettingError, SchedulerSettings

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
H = dt.timedelta(hours=1)
FLOW = "tableau_elec>formeuse:elec"
TABLES = ("alert_notification alert alert_rule audit_log sensor_reading flow_source_day flow_source_event flow_source_reading flow_source_value flow_source "
          "storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load app_session app_user")
NOW = dt.datetime(2026, 11, 20, 12, 0, 30, tzinfo=UTC)      # 12:00:30 : l'heure 11 h -> 12 h est terminée (marge de 5 s)


# ============================================================================ réglages (sans base)
def test_scheduler_is_on_by_default_and_reads_the_same_words_as_the_simulation():
    assert scheduler.scheduler_requested({}) is True
    assert scheduler.scheduler_requested({"FLOWMON_SCHEDULER": ""}) is True
    for word in ("on", "1", "TRUE", " yes ", "oui"):
        assert scheduler.scheduler_requested({"FLOWMON_SCHEDULER": word}) is True
    for word in ("off", "0", "false", "No", "non"):
        assert scheduler.scheduler_requested({"FLOWMON_SCHEDULER": word}) is False
    assert scheduler.scheduler_requested({"FLOWMON_SCHEDULER": "on"}, disabled=True) is False         # --no-scheduler l'emporte


def test_an_unknown_scheduler_setting_is_refused_even_with_no_scheduler():
    for bad in ("maybe", "2", "enabled"):
        with pytest.raises(SchedulerSettingError, match="FLOWMON_SCHEDULER"):
            scheduler.scheduler_requested({"FLOWMON_SCHEDULER": bad})
        with pytest.raises(SchedulerSettingError):
            scheduler.settings_from_env({"FLOWMON_SCHEDULER": bad}, disabled=True)


def test_window_hours_setting():
    assert scheduler.window_hours({}) == 48 and scheduler.window_hours({"FLOWMON_SCHEDULER_HOURS": " "}) == 48
    assert scheduler.window_hours({"FLOWMON_SCHEDULER_HOURS": "72"}) == 72
    for bad in ("0", "-3", "abc", "1.5"):
        with pytest.raises(SchedulerSettingError, match="FLOWMON_SCHEDULER_HOURS"):
            scheduler.window_hours({"FLOWMON_SCHEDULER_HOURS": bad})
    assert scheduler.settings_from_env({"FLOWMON_SCHEDULER_HOURS": "12"}).hours == 12
    assert scheduler.settings_from_env({"FLOWMON_SCHEDULER": "off"}) is None
    with pytest.raises(SchedulerSettingError):
        scheduler.settings_from_env({"FLOWMON_SCHEDULER": "off", "FLOWMON_SCHEDULER_HOURS": "x"})       # vérifiée même coupée


def test_serve_refuses_to_start_with_an_unreadable_setting(monkeypatch, capsys):
    from flowmon import cli
    monkeypatch.setenv("FLOWMON_SCHEDULER", "peut-etre")
    monkeypatch.delenv("FLOWMON_SIMULATION", raising=False)
    monkeypatch.delenv("FLOWMON_LIVE", raising=False)
    assert cli.main(["serve", "--port", "1"]) == 1
    assert "FLOWMON_SCHEDULER" in capsys.readouterr().err


def test_the_pass_window_covers_the_last_complete_hours():
    start, end = scheduler.pass_window(NOW, 48)
    assert end == dt.datetime(2026, 11, 20, 12, tzinfo=UTC) and start == end - 48 * H
    start, end = scheduler.pass_window(dt.datetime(2026, 11, 20, 12, 0, 2, tzinfo=UTC), 1)     # dans la marge : 11 h -> 12 h pas encore terminée
    assert (start, end) == (dt.datetime(2026, 11, 20, 10, tzinfo=UTC), dt.datetime(2026, 11, 20, 11, tzinfo=UTC))
    with pytest.raises(ValueError):
        scheduler.pass_window(NOW, 0)


def test_cli_has_the_evaluate_command_and_the_serve_option():
    from flowmon.cli import build_parser
    args = build_parser().parse_args(["evaluate", "--project", "x", "--hours", "6"])
    assert (args.project, args.hours, args.no_notify) == ("x", 6, False)
    assert build_parser().parse_args(["evaluate"]).hours == 48
    assert build_parser().parse_args(["serve", "--no-scheduler"]).no_scheduler is True


# ============================================================================ base de test
def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else []


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)                         # aucune source de la démo : le test pose les siennes
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        conn.execute("DELETE FROM site_hours")
        conn.execute("DELETE FROM site_closure")
        with conn.transaction():
            apply_config(conn, read_config(path))
    conn = psycopg.connect(URL, autocommit=True, row_factory=dict_row)
    yield conn
    conn.close()


@pytest.fixture()
def conn(db, monkeypatch):
    """Sources, valeurs, alertes et notifications vidées avant chaque test ; pas de SMTP (notifications journalisées `skipped`)."""
    for var in ("FLOWMON_SMTP_HOST", "FLOWMON_SMTP_PORT", "FLOWMON_SMTP_USER", "FLOWMON_SMTP_PASSWORD", "FLOWMON_SMTP_FROM"):
        monkeypatch.delenv(var, raising=False)
    db.execute("TRUNCATE alert_notification, alert, flow_source_event, flow_source_value, flow_source, measurement, sensor_reading, sensor "
               "RESTART IDENTITY CASCADE")
    return db


def default_code(conn):
    return next(p["code"] for p in projects.list_projects(conn) if p["is_default"])


def silent_sensor(conn, last_value_at):
    """Capteur réel (modbus, délai de grâce 3 h) puis estimation à débit fixe sur FLOW ; valeurs du capteur de NOW - 30 h à `last_value_at` exclu."""
    sid = conn.execute("""INSERT INTO sensor (code, flow_id, protocol, status) SELECT 'cpt_sched', flow_id, 'modbus', 'installed' FROM flow WHERE code = %s
                          RETURNING sensor_id""", (FLOW,)).fetchone()["sensor_id"]
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, sensor_id, priority, status, stale_after_hours, origin)
                    SELECT 'cpt_sched', flow_id, 'sensor', %s, 1, 'active', 3, 'app' FROM flow WHERE code = %s""", (sid, FLOW))
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, method, params, priority, status, origin)
                    SELECT 'est_sched', flow_id, 'estimate', 'fixed_rate', '{"quantity_per_hour": 5}', 2, 'active', 'app' FROM flow WHERE code = %s""", (FLOW,))
    first = scheduler.pass_window(NOW, 30)[0]
    hours = int((last_value_at - first) / H)
    conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
                    SELECT s.source_id, %s + i * interval '1 hour', 10, 0, 'sensor' FROM flow_source s, generate_series(0, %s - 1) i WHERE s.code = 'cpt_sched'""",
                 (first, hours))


def reference(conn):
    return {r["ts"].astimezone(UTC): r for r in conn.execute(
        """SELECT m.ts, m.quantity, m.origin, s.code AS source FROM measurement m JOIN flow f USING (flow_id) LEFT JOIN flow_source s ON s.source_id = m.source_id
           WHERE f.code = %s""", (FLOW,)).fetchall()}


@needs_db
def test_a_silent_sensor_falls_back_and_opens_one_alert_and_one_notification(conn):
    create_user(conn, email="sched-admin@example.test", password="sched-admin-password", role="admin", status="active")
    conn.execute("INSERT INTO alert_recipient (project, user_id, min_severity) SELECT %s, id, 'info' FROM app_user", (default_code(conn),))
    last = dt.datetime(2026, 11, 20, 2, tzinfo=UTC)                # le capteur se tait à 2 h ; la passe a lieu à 12 h
    silent_sensor(conn, last)
    code = default_code(conn)

    [result] = scheduler.run_pass(conn, now=NOW, project=code)
    assert result["status"] == "done" and result["refresh"]["events_opened"] == 1
    ref = reference(conn)
    first = scheduler.pass_window(NOW, 30)[0]
    assert {ts for ts, r in ref.items() if r["source"] == "cpt_sched"} == {first + i * H for i in range(int((last - first) / H))}
    # bascule pour les heures dont le délai de grâce (3 h) est écoulé : 2 h -> 8 h ; 9 h, 10 h, 11 h restent en attente
    assert {ts for ts, r in ref.items() if r["source"] == "est_sched"} == {last + i * H for i in range(0, 7)}
    assert all(ref[last + i * H]["origin"] == "computed" and ref[last + i * H]["quantity"] == 5 for i in range(7))
    events = conn.execute("SELECT kind, ended_at FROM flow_source_event").fetchall()
    assert [(e["kind"], e["ended_at"]) for e in events] == [("fallback", None)]
    alerts_rows = conn.execute("SELECT rule, status FROM alert WHERE rule = 'source_fallback'").fetchall()
    assert [(a["rule"], a["status"]) for a in alerts_rows] == [("source_fallback", "open")]
    before = conn.execute("SELECT alert_id, rule FROM alert ORDER BY alert_id").fetchall()
    assert not [a for a in before if a["rule"] == "no_data"]           # 9 h, 10 h, 11 h : en attente (le relais les comblera), pas absentes
    assert result["alerts"]["created"] == len(before)
    notified = conn.execute("SELECT alert_id, recipient_id, status FROM alert_notification ORDER BY alert_id").fetchall()

    # deuxième passe à la même heure, puis à l'heure suivante : toujours UNE alerte, UNE notification
    scheduler.run_pass(conn, now=NOW, project=code)
    [later] = scheduler.run_pass(conn, now=NOW + H, project=code)
    assert later["alerts"]["created"] == 0 and later["refresh"]["events_opened"] == 0
    assert conn.execute("SELECT alert_id, rule FROM alert ORDER BY alert_id").fetchall() == before
    notes = conn.execute("SELECT a.rule, n.status FROM alert_notification n JOIN alert a USING (alert_id) WHERE a.rule = 'source_fallback'").fetchall()
    assert [(n["rule"], n["status"]) for n in notes] == [("source_fallback", "skipped")]       # SMTP absent : journalisée une fois, jamais renvoyée
    assert conn.execute("SELECT alert_id, recipient_id, status FROM alert_notification ORDER BY alert_id").fetchall() == notified
    assert {ts for ts, r in reference(conn).items() if r["source"] == "est_sched"} == {last + i * H for i in range(0, 8)}


@needs_db
def test_the_window_never_starts_before_the_first_known_value(conn):
    silent_sensor(conn, scheduler.pass_window(NOW, 30)[0])         # capteur déclaré, aucune valeur : le projet n'a aucune donnée
    [result] = scheduler.run_pass(conn, now=NOW, project=default_code(conn))
    assert result["status"] == "done" and result["refresh"] is None
    assert reference(conn) == {}                                   # aucune estimation inventée sur un projet sans donnée
    assert conn.execute("SELECT count(*) AS n FROM flow_source_value").fetchone()["n"] == 0


@needs_db
def test_nothing_is_done_for_the_default_project_while_the_simulation_runs(conn):
    silent_sensor(conn, dt.datetime(2026, 11, 20, 2, tzinfo=UTC))
    code = default_code(conn)
    with psycopg.connect(URL, autocommit=True) as other:              # un autre processus simule (verrou de live.py)
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (live.LOCK_KEY,)).fetchone()[0]
        [result] = scheduler.run_pass(conn, now=NOW, project=code)
        assert (result["status"], result["reason"]) == ("skipped", "simulation")
    [local] = scheduler.run_pass(conn, now=NOW, project=code, local_simulation=True)        # simulation lancée dans ce processus
    assert (local["status"], local["reason"]) == ("skipped", "simulation")
    assert reference(conn) == {} and conn.execute("SELECT count(*) AS n FROM alert").fetchone()["n"] == 0
    # le verrou de live.py n'a pas été gardé par la passe
    with psycopg.connect(URL, autocommit=True) as other:
        assert other.execute("SELECT pg_try_advisory_lock(%s)", (live.LOCK_KEY,)).fetchone()[0]


@needs_db
def test_an_error_on_one_project_does_not_stop_the_others(conn):
    created = []
    try:
        conn.execute("INSERT INTO public.project (code, name, schema_name, created_at) VALUES ('zz_casse', 'Usine cassée', 'p_zz_casse', now() + interval '1 day')")
        created.append("zz_casse")
        projects.create_schema(conn, "zz_ok", "Europe/Brussels")
        conn.execute("INSERT INTO public.project (code, name, schema_name, created_at) VALUES ('zz_ok', 'Autre usine', 'p_zz_ok', now() + interval '2 days')")
        created.append("zz_ok")
        with projects.use_schema(conn, "p_zz_ok"):
            conn.execute("INSERT INTO site (code, name) VALUES ('zz_ok', 'Autre usine')")
        results = {r["project"]: r for r in scheduler.run_pass(conn, now=NOW, local_simulation=True)}
        assert results["zz_casse"]["status"] == "error" and "p_zz_casse" in results["zz_casse"]["reason"]
        assert results["zz_ok"]["status"] == "done"                     # traité après l'erreur
        assert results["zz_ok"]["alerts"]["skipped"] == "no_data"
        assert conn.execute("SHOW search_path").fetchone()["search_path"] == '"$user", public'      # rétabli
        with pytest.raises(ValueError, match="projet inconnu"):
            scheduler.run_pass(conn, now=NOW, project="zz_absent")
    finally:
        conn.execute("DELETE FROM public.project WHERE code = ANY(%s)", (created,))
        projects.drop_schema(conn, "p_zz_ok")


def _wait(predicate, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


@needs_db
def test_only_one_process_runs_the_passes(conn):
    first = scheduler.Scheduler(URL, SchedulerSettings(notify="none"))
    second = scheduler.Scheduler(URL, SchedulerSettings(notify="none", standby_retry=0.2))
    first.start_background()
    try:
        assert _wait(lambda: first.passes >= 1 and first.status == "running"), (first.status, first.last_error)
        second.start_background()
        assert _wait(lambda: second.status == "standby")
        time.sleep(0.5)
        assert second.passes == 0 and first.passes == 1
        first.stop()
        assert first.status == "stopped"
        assert _wait(lambda: second.passes >= 1)                        # le meneur s'arrête : l'autre prend le relais
    finally:
        first.stop()
        second.stop()
    assert second.status == "stopped"


@needs_db
def test_the_api_starts_and_stops_the_scheduler(conn):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from flowmon.api.app import create_app
    from flowmon.auth.settings import AuthSettings
    app = create_app(URL, auth=AuthSettings(enabled=False), scheduler=SchedulerSettings(notify="none"))
    with TestClient(app):
        evaluator = app.state.scheduler
        assert _wait(lambda: evaluator.passes >= 1), (evaluator.status, evaluator.last_error)
        assert {r["status"] for r in evaluator.last_results} <= {"done", "skipped"}
    assert evaluator.status == "stopped"
    plain = create_app(URL, auth=AuthSettings(enabled=False))
    with TestClient(plain):
        assert plain.state.scheduler is None                           # tests de l'API : pas de boucle sans réglage


# ============================================================================ alertes : heures en attente, données arrivées en retard
def test_no_data_treats_hours_still_awaited_as_skipped_not_missing():
    from flowmon import alerts
    hours = [NOW.replace(minute=0, second=0) - (6 - i) * H for i in range(6)]
    series = {hours[0]: 1.0, hours[1]: 1.0}
    states = [s for _, s, _ in alerts.no_data_steps(series, hours, hours[0], pending_from=hours[3])]
    assert states == [alerts.NORMAL, alerts.NORMAL, alerts.BREACH, alerts.SKIP, alerts.SKIP, alerts.SKIP]
    assert [s for _, s, _ in alerts.no_data_steps({**series, hours[4]: 2.0}, hours, hours[0], pending_from=hours[3])][4] == alerts.NORMAL
    assert [s for _, s, _ in alerts.no_data_steps(series, hours, hours[0])][3:] == [alerts.BREACH] * 3        # sans source surveillée : inchangé


@needs_db
def test_late_values_that_move_an_open_no_data_episode_do_not_break_the_pass(conn):
    sid = conn.execute("""INSERT INTO sensor (code, flow_id, protocol, status) SELECT 'cpt_seul', flow_id, 'modbus', 'installed' FROM flow WHERE code = %s
                          RETURNING sensor_id""", (FLOW,)).fetchone()["sensor_id"]
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, sensor_id, priority, status, stale_after_hours, origin)
                    SELECT 'cpt_seul', flow_id, 'sensor', %s, 1, 'active', 3, 'app' FROM flow WHERE code = %s""", (sid, FLOW))
    first = scheduler.pass_window(NOW, 30)[0]
    last = dt.datetime(2026, 11, 20, 2, tzinfo=UTC)

    def values(start, stop):
        conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
                        SELECT s.source_id, %s + i * interval '1 hour', 10, 0, 'sensor' FROM flow_source s, generate_series(0, %s - 1) i WHERE s.code = 'cpt_seul'""",
                     (start, int((stop - start) / H)))

    values(first, last)                                                # seul capteur, sans relais : muet depuis 2 h
    code = default_code(conn)
    [one] = scheduler.run_pass(conn, now=NOW, project=code)
    open_ = conn.execute("SELECT started_at FROM alert WHERE rule = 'no_data' AND status <> 'resolved'").fetchall()
    assert one["status"] == "done" and [r["started_at"].astimezone(UTC) for r in open_] == [last]       # 2 h -> 8 h absentes ; 9 h -> 11 h en attente
    values(last, last + 3 * H)                                         # lectures tardives de 2 h à 4 h : l'absence commence désormais à 5 h
    [two] = scheduler.run_pass(conn, now=NOW + H, project=code)
    assert two["status"] == "done", two
    rows = conn.execute("SELECT started_at, status, detail->>'resolved_by' AS why FROM alert WHERE rule = 'no_data' ORDER BY alert_id").fetchall()
    assert [(r["started_at"].astimezone(UTC), r["status"], r["why"]) for r in rows] == [(last, "resolved", "reevaluated"), (last + 3 * H, "open", None)]
