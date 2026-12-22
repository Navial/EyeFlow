"""Entrée des données réelles, partie « calcul » (NOTES_O.md §15.1) : agrégation horaire des lectures brutes, jetons, limite de débit, schéma.

Calcul pur (index, rate, rebouclage, trous, bornes) : sans base. Écriture des valeurs horaires, rattrapage, correction, heures de 23 / 25 h locales, repli entre
deux sources : sur une VRAIE base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE, nom en `_test`). Les routes, jetons et droits sont dans test_ingest_api.py.

Rien ici ne s'appuie sur des valeurs du simulateur : toutes les lectures sont posées par le test.
"""
import datetime as dt
import hashlib
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon import ingest, projects
from flowmon.config import read_config, sensor_settings_errors
from flowmon.ingest import Settings, hour_value, influenced_ranks, merge_ranges, sensor_state
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
BRUSSELS = ZoneInfo("Europe/Brussels")
F1, F4 = "tableau_elec>osmoseur:elec", "tableau_elec>formeuse:elec"
OSMOSEUR = F1
TABLES = ("audit_log sensor_reading flow_source_day flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading "
          "measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")


def at(day, hour, minute=0, second=0, month=10, year=2026):
    return dt.datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def series(points):
    """[(instant, valeur)] -> (instants, valeurs) triés, comme les lit l'agrégation."""
    points = sorted(points)
    return [t for t, _ in points], [v for _, v in points]


def hv(points, hour, **settings):
    times, values = series(points)
    return hour_value(times, values, hour, Settings(**settings))


H10 = at(28, 10)


# ============================================================================ index : calcul pur
def test_index_hour_is_the_difference_of_the_indexes_at_the_two_boundaries_times_the_factor():
    readings = [(at(28, 10), 100.0), (at(28, 11), 112.5), (at(28, 12), 130.0)]
    assert hv(readings, at(28, 10)) == 12.5 and hv(readings, at(28, 11)) == 17.5
    assert hv(readings, at(28, 10), factor=0.001) == pytest.approx(0.0125)


def test_index_uses_the_last_reading_in_the_gap_before_each_boundary():
    readings = [(at(28, 9, 50), 90.0), (at(28, 9, 58), 99.0), (at(28, 10, 56), 108.0), (at(28, 10, 59), 109.0), (at(28, 11, 3), 111.0)]
    assert hv(readings, H10) == 10.0                         # 109 (10:59) - 99 (09:58) : la DERNIÈRE lecture avant chaque borne


def test_index_hour_without_a_reading_close_enough_to_a_boundary_has_no_value():
    assert hv([(at(28, 10, 0), 100.0), (at(28, 10, 40), 105.0), (at(28, 11, 20), 110.0)], H10) is None          # rien dans ]10:45, 11:00]
    assert hv([(at(28, 9, 40), 90.0), (at(28, 10, 30), 105.0), (at(28, 11, 0), 110.0)], H10) is None            # rien dans ]09:45, 10:00]
    assert hv([(at(28, 10, 0), 100.0), (at(28, 11, 0), 110.0)], H10) == 10.0
    # l'écart est exclu : une lecture à exactement `max_gap` de la borne ne la porte pas
    assert hv([(at(28, 9, 45), 90.0), (at(28, 11, 0), 110.0)], H10) is None
    assert hv([(at(28, 9, 46), 90.0), (at(28, 11, 0), 110.0)], H10) == 20.0
    assert hv([(at(28, 9, 45), 90.0), (at(28, 11, 0), 110.0)], H10, max_gap_minutes=16) == 20.0


def test_the_same_reading_cannot_carry_both_boundaries():
    assert hv([(at(28, 10, 30), 100.0)], H10, max_gap_minutes=240) is None
    assert hv([(at(28, 9, 30), 100.0)], H10, max_gap_minutes=240) is None
    assert hv([], H10) is None


def test_a_flat_index_gives_zero_not_a_missing_hour():
    assert hv([(at(28, 10), 100.0), (at(28, 11), 100.0)], H10) == 0.0          # un compteur qui n'a pas bougé : 0 mesuré (deux lectures)


def test_index_reset_without_rollover_gives_no_value_even_in_the_middle_of_the_hour():
    assert hv([(at(28, 10), 500.0), (at(28, 11), 3.0)], H10) is None            # remise à zéro à la borne : jamais négative
    mid = [(at(28, 10), 500.0), (at(28, 10, 30), 2.0), (at(28, 11), 600.0)]    # remise à zéro en cours d'heure : la différence des bornes serait fausse (100)
    assert hv(mid, H10) is None


def test_index_rollover_adds_the_counter_range():
    wrap = [(at(28, 10), 9990.0), (at(28, 11), 15.0)]
    assert hv(wrap, H10, rollover=10000.0) == 25.0
    assert hv(wrap, H10, rollover=10000.0, factor=2) == 50.0
    mid = [(at(28, 10), 9990.0), (at(28, 10, 30), 4.0), (at(28, 11), 15.0)]
    assert hv(mid, H10, rollover=10000.0) == 25.0                               # le rebouclage est vu entre deux lectures de l'heure
    assert hv([(at(28, 10), 100.0), (at(28, 11), 130.0)], H10, rollover=10000.0) == 30.0       # sans baisse : inchangé


def test_rate_is_the_time_weighted_average_held_until_the_next_reading():
    constant = [(at(28, 10, m), 5.0) for m in (0, 15, 30, 45)] + [(at(28, 11), 5.0)]
    assert hv(constant, H10, nature="rate") == 5.0
    half = [(at(28, 10, 0), 4.0), (at(28, 10, 30), 8.0), (at(28, 11, 0), 100.0)]           # 4 pendant 30 min, 8 pendant 30 min (la lecture de 11:00 ne compte pas)
    assert hv(half, H10, nature="rate", max_gap_minutes=30) == 6.0
    assert hv(half, H10, nature="rate", max_gap_minutes=30, factor=0.5) == 3.0
    uneven = [(at(28, 10, 0), 10.0), (at(28, 10, 15), 20.0), (at(28, 10, 20), 0.0)]       # 10 x 15 + 20 x 5 + 0 x 40 = 250 / 60
    assert hv(uneven, H10, nature="rate", max_gap_minutes=40) == pytest.approx(250 / 60)


def test_rate_takes_its_starting_value_from_a_reading_before_the_hour_within_the_gap():
    readings = [(at(28, 9, 50), 6.0), (at(28, 10, 20), 12.0), (at(28, 10, 50), 12.0)]
    assert hv(readings, H10, nature="rate", max_gap_minutes=30) == pytest.approx((6 * 20 + 12 * 40) / 60)
    assert hv(readings, H10, nature="rate", max_gap_minutes=15) is None


def test_rate_hour_with_a_gap_longer_than_max_gap_has_no_value():
    assert hv([(at(28, 10, 0), 5.0), (at(28, 10, 20), 5.0), (at(28, 10, 45), 5.0)], H10, nature="rate") is None      # 20 min entre 10:00 et 10:20
    assert hv([(at(28, 10, 15), 5.0), (at(28, 10, 30), 5.0), (at(28, 10, 45), 5.0)], H10, nature="rate") is None     # rien entre 10:00 et 10:15 : le début manque
    assert hv([(at(28, 10, 0), 5.0), (at(28, 10, 15), 5.0), (at(28, 10, 30), 5.0)], H10, nature="rate") is None      # la fin manque (30 min jusqu'à 11:00)
    assert hv([(at(28, 10, 0), 5.0)], H10, nature="rate", max_gap_minutes=60) == 5.0                                  # une lecture horaire suffit si max_gap = 60
    assert hv([], H10, nature="rate") is None


def test_negative_results_are_no_value_never_a_negative_quantity():
    assert hv([(at(28, 10, 0), -3.0), (at(28, 10, 30), -3.0), (at(28, 11, 0), -3.0)], H10, nature="rate", max_gap_minutes=30) is None


def test_hours_are_aligned_on_utc_hours_whatever_the_local_clock():
    # 2026-10-25 : 25 heures locales à Bruxelles ; l'agrégation ne connaît que les heures UTC, qui sont toutes pleines
    readings = [(at(24, 20) + dt.timedelta(hours=i), 1000.0 + 10 * i) for i in range(30)]
    values = [hv(readings, at(24, 20) + dt.timedelta(hours=i)) for i in range(29)]
    assert values == [10.0] * 29


def test_influenced_hours_cover_the_boundary_windows_and_merge():
    from flowmon.ingest import _rank
    s = Settings()                                                           # max_gap 15 min
    hours = lambda t: set(range(*influenced_ranks(t, s)))                    # noqa: E731
    assert hours(at(28, 10, 30)) == {_rank(at(28, 10))}                      # au milieu de l'heure : elle seule
    assert hours(at(28, 10, 50)) == {_rank(at(28, 10)), _rank(at(28, 11))}   # dans les 15 minutes avant 11 h : borne de fin de 10 h et de début de 11 h
    assert hours(at(28, 11)) == {_rank(at(28, 10)), _rank(at(28, 11))}       # pile sur la borne : les deux heures
    assert hours(at(28, 10, 45)) >= {_rank(at(28, 10))}
    wide = set(range(*influenced_ranks(at(28, 10, 30), Settings(max_gap_minutes=180))))
    assert wide == {_rank(at(28, h)) for h in (10, 11, 12, 13)}
    assert merge_ranges([(1, 3), (3, 5), (7, 8), (2, 4), (9, 9)]) == [(1, 5), (7, 8)]


def test_sensor_state_never_ok_silent():
    now = at(28, 12)
    assert sensor_state(0, None, now, 3) == "never"
    assert sensor_state(4, now - dt.timedelta(hours=2), now, 3) == "ok"
    assert sensor_state(4, now - dt.timedelta(hours=3), now, 3) == "ok"
    assert sensor_state(4, now - dt.timedelta(hours=3, minutes=1), now, 3) == "silent"


# ============================================================================ réception : formes et jetons (sans base)
def test_timestamps_need_a_time_zone_and_are_truncated_to_the_second():
    assert ingest.parse_ts("2026-10-28T10:00:00Z") == at(28, 10)
    assert ingest.parse_ts("2026-10-28T12:00:00+02:00") == at(28, 10)
    assert ingest.parse_ts("2026-10-28T10:00:00.987654Z") == at(28, 10)
    for bad in (None, "", "2026-10-28", "2026-10-28T10:00:00", "demain", 1761645600, "2026-13-01T00:00:00Z", "0001-01-01T00:00:00+14:00", "x" * 100):
        assert ingest.parse_ts(bad) is None, bad


def test_values_must_be_finite_numbers_and_an_index_is_never_negative_nor_past_its_rollover():
    index = ingest.SensorInfo(1, "c", 1, "f", Settings(), [1], None)
    capped = ingest.SensorInfo(1, "c", 1, "f", Settings(rollover=1000.0), [1], None)
    rate = ingest.SensorInfo(1, "c", 1, "f", Settings(nature="rate"), [1], None)
    assert ingest._value_of(5, index) == 5.0 and ingest._value_of(0, index) == 0.0 and ingest._value_of(-0.5, rate) == -0.5
    for bad in (-1, float("nan"), float("inf"), "12", None, True, [1], 10 ** 400):
        assert ingest._value_of(bad, index) is None, bad
    assert ingest._value_of(float("-inf"), rate) is None and ingest._value_of(999.9, capped) == 999.9 and ingest._value_of(1000, capped) is None


def test_sensor_settings_validation_is_the_same_rule_everywhere():
    ok = {"nature": "rate", "factor": 0.001, "max_gap_minutes": 5}
    assert sensor_settings_errors(ok, "x") == [] and sensor_settings_errors({}, "x") == []
    assert sensor_settings_errors({"rollover": 99999, "nature": "index"}, "x") == []
    for bad, word in (({"nature": "pulses"}, "nature"), ({"factor": 0}, "factor"), ({"factor": -1}, "factor"), ({"factor": "2"}, "factor"),
                      ({"factor": True}, "factor"), ({"factor": float("inf")}, "factor"), ({"rollover": 0}, "rollover"),
                      ({"rollover": 100, "nature": "rate"}, "rollover"), ({"max_gap_minutes": 0}, "max_gap_minutes"),
                      ({"max_gap_minutes": 2.5}, "max_gap_minutes"), ({"max_gap_minutes": True}, "max_gap_minutes")):
        errors = sensor_settings_errors(bad, "capteur 'x'")
        assert errors and word in errors[0], (bad, errors)


def test_token_secret_format_and_hash():
    secret = ingest.new_secret()
    assert ingest.TOKEN_RE.match(secret) and secret.startswith("fmi_") and len(secret) == 47
    assert ingest.new_secret() != secret
    assert ingest.hash_secret(secret) == hashlib.sha256(secret.encode()).hexdigest() and secret not in ingest.hash_secret(secret)


def test_rate_limiter_is_a_sliding_window_per_key():
    clock = [0.0]
    limiter = ingest.RateLimiter(limit=3, window=60.0, clock=lambda: clock[0])
    assert [limiter.hit("a") for _ in range(3)] == [None, None, None]
    wait = limiter.hit("a")
    assert wait is not None and 59 <= wait <= 60
    assert limiter.hit("b") is None                                   # un autre jeton a sa propre fenêtre
    clock[0] = 30.0
    assert limiter.hit("a") is not None
    clock[0] = 61.0
    assert limiter.hit("a") is None                                   # les appels de t = 0 sont sortis de la fenêtre


def test_migrations_024_and_025_match_schema_sql():
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    m24 = (ROOT / "db" / "migrations" / "024_sensor_reading.sql").read_text(encoding="utf-8")
    m25 = (ROOT / "db" / "migrations" / "025_ingest_token.sql").read_text(encoding="utf-8")
    assert "\r" not in m24 and "\r" not in m25 and "\r" not in schema
    assert m24.split("\n\n", 1)[1].strip() in schema and m25.split("\n\n", 1)[1].strip() in schema
    block = re.search(r"-- \[\[GLOBAL:BEGIN\]\].*?-- \[\[GLOBAL:END\]\]", schema, re.S).group(0)
    assert m25.split("\n\n", 1)[1].strip() in block and m24.split("\n\n", 1)[1].strip() not in block      # 025 est COMMUNE, 024 propre à chaque usine
    assert "025_ingest_token.sql" in projects.GLOBAL_MIGRATIONS and "025_ingest_token.sql" not in projects.project_migrations()
    assert "024_sensor_reading.sql" not in projects.GLOBAL_MIGRATIONS and "024_sensor_reading.sql" in projects.project_migrations()
    assert "SECTION 15" in schema and schema.index("SECTION 15") > schema.index("[[GLOBAL:END]]")
    assert "token_hash" in m25 and "secret" not in re.sub(r"--[^\n]*", "", m25).lower()                      # aucune colonne de secret en clair
    ddl = "\n".join(projects.schema_statements("Europe/Brussels", timescale=False))
    assert "CREATE TABLE IF NOT EXISTS sensor_reading" in ddl and "ingest_token" not in ddl                  # la table d'un projet, pas les jetons


# ============================================================================ base de test
def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with conn.transaction():
            apply_config(conn, read_config(path))
    conn = psycopg.connect(URL, autocommit=True, row_factory=dict_row)
    yield conn
    conn.close()


def add_sensor(conn, flow, code, *, nature="index", factor=1.0, rollover=None, gap=15, protocol="modbus", priority=1, stale=3):
    """Un capteur réel et sa source `kind: sensor` sur un flux."""
    sid = conn.execute(
        """INSERT INTO sensor (code, flow_id, protocol, status, nature, factor, rollover, max_gap_minutes)
           SELECT %s, flow_id, %s, 'installed', %s, %s, %s, %s FROM flow WHERE code = %s RETURNING sensor_id""",
        (code, protocol, nature, factor, rollover, gap, flow)).fetchone()["sensor_id"]
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, sensor_id, priority, status, stale_after_hours, origin)
                    SELECT %s, flow_id, 'sensor', %s, %s, 'active', %s, 'app' FROM flow WHERE code = %s""", (code, sid, priority, stale, flow))
    return sid


def send(conn, rows, now):
    """Un lot de lectures [(capteur, instant, valeur)] ; retourne la réponse de l'agrégation (dans une transaction, comme la route)."""
    batch = [{"sensor": c, "ts": t.isoformat(), "value": v} for c, t, v in rows]
    with conn.transaction():
        return ingest.ingest_batch(conn, batch, now)


def hourly(code):
    return {r["ts"].astimezone(UTC): r["quantity"] for r in sql(
        "SELECT v.ts, v.quantity FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = %s ORDER BY v.ts", (code,))}


def reference(flow):
    return {r["ts"].astimezone(UTC): r for r in sql(
        "SELECT m.ts, m.quantity, m.quality, m.origin, s.code AS source FROM measurement m JOIN flow f USING (flow_id) "
        "LEFT JOIN flow_source s ON s.source_id = m.source_id WHERE f.code = %s ORDER BY m.ts", (flow,))}


NOW = at(28, 12, 30)


@needs_db
def test_full_hours_are_written_as_real_measured_values_and_become_the_reference(db):
    add_sensor(db, F4, "cpt_a")
    out = send(db, [("cpt_a", at(28, h), 1000.0 + 10 * (h - 6)) for h in range(6, 13)], NOW)
    assert out == {"accepted": 7, "duplicates": 0, "updated": 0, "rejected": []}
    values = hourly("cpt_a")
    assert values == {at(28, h): 10.0 for h in range(6, 12)}                          # 11 h -> 12 h est terminée (12:30) : 6 heures, de 6 h à 11 h
    stored = sql("SELECT v.origin, v.quality FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_a'")
    assert {(r["origin"], r["quality"]) for r in stored} == {("sensor", 0)}            # mesuré, origine « sensor » (pas de nouvelle origine)
    ref = reference(F4)
    assert set(ref) == set(values) and {(r["origin"], r["quality"], r["source"]) for r in ref.values()} == {("sensor", 0, "cpt_a")}
    assert sql("SELECT count(*) AS n FROM sensor_reading")[0]["n"] == 7


@needs_db
def test_the_hour_in_progress_and_future_hours_are_never_written(db):
    add_sensor(db, F1, "cpt_b")
    send(db, [("cpt_b", at(28, 11), 50.0), ("cpt_b", at(28, 12), 60.0), ("cpt_b", at(28, 12, 20), 64.0)], NOW)
    assert hourly("cpt_b") == {at(28, 11): 10.0}                                      # 12 h -> 13 h n'est pas terminée
    send(db, [("cpt_b", at(28, 12, 33), 70.0)], NOW)                                  # 12:33 (futur de 3 minutes, toléré) : toujours rien pour 12 h
    assert hourly("cpt_b") == {at(28, 11): 10.0}
    # le lendemain : la lecture de 13:00 termine l'heure de 12 h (rattrapage de l'heure précédente)
    send(db, [("cpt_b", at(28, 13), 75.0)], at(28, 13, 5))
    assert hourly("cpt_b") == {at(28, 11): 10.0, at(28, 12): 15.0}


@needs_db
def test_a_late_batch_that_completes_an_hour_adds_it_and_a_replay_changes_nothing(db):
    add_sensor(db, "reseau_elec>tableau_elec:elec", "cpt_c", gap=10)
    first = send(db, [("cpt_c", at(27, 8), 100.0), ("cpt_c", at(27, 10), 130.0)], NOW)
    assert first["accepted"] == 2 and hourly("cpt_c") == {at(27, 8): 15.0, at(27, 9): 15.0}      # aucune lecture à 9 h : l'avance de l'index (30) est répartie
    send(db, [("cpt_c", at(27, 9), 112.0)], NOW)
    assert hourly("cpt_c") == {at(27, 8): 12.0, at(27, 9): 18.0}
    before = sql("SELECT sensor_id, ts, value, received_at FROM sensor_reading ORDER BY sensor_id, ts")
    again = send(db, [("cpt_c", at(27, 8), 100.0), ("cpt_c", at(27, 9), 112.0), ("cpt_c", at(27, 10), 130.0)], NOW + dt.timedelta(minutes=5))
    assert again == {"accepted": 0, "duplicates": 3, "updated": 0, "rejected": []}
    assert sql("SELECT sensor_id, ts, value, received_at FROM sensor_reading ORDER BY sensor_id, ts") == before          # aucune écriture


@needs_db
def test_a_correction_with_another_value_updates_the_reading_and_recomputes_the_hours(db):
    add_sensor(db, OSMOSEUR, "cpt_d")
    send(db, [("cpt_d", at(26, 6), 0.0), ("cpt_d", at(26, 7), 10.0), ("cpt_d", at(26, 8), 25.0)], NOW)
    assert hourly("cpt_d") == {at(26, 6): 10.0, at(26, 7): 15.0}
    out = send(db, [("cpt_d", at(26, 7), 12.0)], NOW + dt.timedelta(minutes=1))
    assert out == {"accepted": 0, "duplicates": 0, "updated": 1, "rejected": []}
    assert hourly("cpt_d") == {at(26, 6): 12.0, at(26, 7): 13.0}
    assert sql("SELECT value FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'cpt_d' AND r.ts = %s", (at(26, 7),))[0]["value"] == 12.0
    ref = reference(OSMOSEUR)
    assert ref[at(26, 6)]["quantity"] == 12.0 and ref[at(26, 7)]["quantity"] == 13.0
    # une correction qui fait baisser l'index sans rebouclage rend l'heure incomplète : sa ligne disparaît (jamais 0, jamais négative)
    send(db, [("cpt_d", at(26, 7), 5.0), ("cpt_d", at(26, 8), 4.0)], NOW + dt.timedelta(minutes=2))
    assert hourly("cpt_d") == {at(26, 6): 5.0}
    assert at(26, 7) not in reference(OSMOSEUR)


@needs_db
def test_the_same_instant_twice_in_one_batch_keeps_the_last_value(db):
    add_sensor(db, "tableau_elec>compresseur:elec", "cpt_e")
    out = send(db, [("cpt_e", at(25, 6), 1.0), ("cpt_e", at(25, 6), 2.0), ("cpt_e", at(25, 6), 2.0), ("cpt_e", at(25, 7), 12.0)], NOW)
    assert out["accepted"] == 2 and out["updated"] == 1 and out["duplicates"] == 1
    assert hourly("cpt_e") == {at(25, 6): 10.0}


@needs_db
def test_the_days_of_23_and_25_local_hours_are_split_on_utc_hours_without_any_special_case(db):
    add_sensor(db, "tableau_elec>chaudiere:elec", "cpt_f")
    # un index qui gagne 10 par heure UTC, du 24/10 au 26/10 et du 28/03 au 30/03 2026
    rows = [("cpt_f", at(24, 0) + dt.timedelta(hours=i), 10.0 * i) for i in range(0, 73)]
    rows += [("cpt_f", at(28, 0, month=3) + dt.timedelta(hours=i), 1000.0 + 10.0 * i) for i in range(0, 73)]
    send(db, rows, at(30, 12, month=10))
    values = hourly("cpt_f")
    assert len(values) == 144 and set(values.values()) == {10.0}
    per_day = {}
    for ts, q in values.items():
        per_day[ts.astimezone(BRUSSELS).date()] = per_day.get(ts.astimezone(BRUSSELS).date(), 0) + q
    assert per_day[dt.date(2026, 10, 25)] == 250.0                                      # 25 heures locales, chacune comptée une fois
    assert per_day[dt.date(2026, 3, 29)] == 230.0                                       # 23 heures locales


@needs_db
def test_rollover_and_factor_and_rate_end_to_end(db):
    add_sensor(db, "tableau_elec>formeuse:elec", "cpt_g", rollover=10000.0, factor=0.5)
    send(db, [("cpt_g", at(23, 4), 9980.0), ("cpt_g", at(23, 5), 9995.0), ("cpt_g", at(23, 6), 20.0), ("cpt_g", at(23, 7), 70.0)], NOW)
    assert hourly("cpt_g") == {at(23, 4): 7.5, at(23, 5): 12.5, at(23, 6): 25.0}
    add_sensor(db, "reseau_elec>tableau_elec:elec", "cpt_h", nature="rate", gap=30, priority=2)
    send(db, [("cpt_h", at(22, 3, m), v) for m, v in ((0, 4.0), (30, 8.0))] + [("cpt_h", at(22, 4), 8.0)], NOW)
    assert hourly("cpt_h") == {at(22, 3): 6.0}


@needs_db
def test_a_sensor_hour_wins_over_a_lower_priority_estimate_and_the_estimate_fills_the_other_hours(db):
    flow = "tableau_elec>premousseur:elec"
    add_sensor(db, flow, "cpt_p", priority=1, stale=1)
    db.execute("""INSERT INTO flow_source (code, flow_id, kind, method, params, priority, status, origin)
                  SELECT 'est_p', flow_id, 'estimate', 'fixed_rate', '{"quantity_per_hour": 3}'::jsonb, 2, 'active', 'app' FROM flow WHERE code = %s""", (flow,))
    send(db, [("cpt_p", at(21, 5), 0.0), ("cpt_p", at(21, 6), 20.0), ("cpt_p", at(21, 7), 40.0), ("cpt_p", at(21, 10), 100.0)], at(21, 14))
    # silence de 7 h à 10 h : l'avance de l'index (60) est répartie sur les trois heures, en valeur ESTIMÉE ; elle l'emporte sur l'estimation de relais
    assert hourly("cpt_p") == {at(21, h): 20.0 for h in range(5, 10)}
    ref = reference(flow)
    assert (ref[at(21, 5)]["quantity"], ref[at(21, 5)]["quality"], ref[at(21, 5)]["source"]) == (20.0, 0, "cpt_p")
    assert (ref[at(21, 6)]["quantity"], ref[at(21, 6)]["quality"]) == (20.0, 0)
    for h in (7, 8, 9):
        assert (ref[at(21, h)]["source"], ref[at(21, h)]["quality"], ref[at(21, h)]["origin"]) == ("cpt_p", 1, "sensor")
    # un silence qui dure encore n'a AUCUNE valeur de capteur ; la référence vient de l'estimation (qualité 1, origine « computed »), jamais d'un 0
    for h in (10,):
        assert at(21, h) not in hourly("cpt_p")
        assert (ref[at(21, h)]["source"], ref[at(21, h)]["quality"], ref[at(21, h)]["quantity"], ref[at(21, h)]["origin"]) == ("est_p", 1, 3.0, "computed")
    events = sql("SELECT e.kind, e.detail FROM flow_source_event e JOIN flow f USING (flow_id) WHERE f.code = %s AND e.kind = 'fallback'", (flow,))
    assert events and {e["detail"]["fallback_to"] for e in events} == {"est_p"}         # les bascules sont celles du résolveur existant (heure 4, puis heure 10)


@needs_db
def test_changing_the_reception_settings_recomputes_the_hours_from_the_stored_readings(db):
    sid = add_sensor(db, "tableau_elec>chaudiere:elec", "cpt_i")
    send(db, [("cpt_i", at(20, 6), 0.0), ("cpt_i", at(20, 7), 10.0), ("cpt_i", at(20, 8), 30.0)], NOW)
    assert hourly("cpt_i") == {at(20, 6): 10.0, at(20, 7): 20.0}
    db.execute("UPDATE sensor SET factor = 3, rollover = NULL WHERE sensor_id = %s", (sid,))
    with db.transaction():
        out = ingest.recompute_sensors(db, [sid], NOW)
    assert out["hours"] == 2 and hourly("cpt_i") == {at(20, 6): 30.0, at(20, 7): 60.0}
    assert reference("tableau_elec>chaudiere:elec")[at(20, 7)]["quantity"] == 60.0
    db.execute("UPDATE sensor SET max_gap_minutes = 1 WHERE sensor_id = %s", (sid,))                     # 1 minute : les bornes pile sur l'heure suffisent encore
    with db.transaction():
        ingest.recompute_sensors(db, [sid], NOW)
    assert hourly("cpt_i") == {at(20, 6): 30.0, at(20, 7): 60.0}


@needs_db
def test_a_simulated_sensor_takes_no_reading_even_a_level_sensor(db):
    add_sensor(db, "tableau_elec>osmoseur:elec", "cpt_sim", protocol="simulated", priority=9)
    level = sql("SELECT code FROM sensor WHERE entity_code IS NOT NULL AND protocol = 'simulated' ORDER BY code")
    assert level, "la démo déclare au moins un capteur de niveau simulé"
    out = send(db, [("cpt_sim", at(19, 6), 1.0), (level[0]["code"], at(19, 6), 1.0), ("inconnu", at(19, 6), 1.0)], NOW)
    assert out["accepted"] == 0
    assert [(r["sensor"], r["reason"]) for r in out["rejected"]] == [("cpt_sim", "not_ingestable"), (level[0]["code"], "not_ingestable"), ("inconnu", "unknown_sensor")]
    assert [r["index"] for r in out["rejected"]] == [0, 1, 2]
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'cpt_sim'")[0]["n"] == 0


@needs_db
def test_a_sensor_declared_in_the_flow_without_any_source_is_not_ingestable(db):
    db.execute("INSERT INTO sensor (code, flow_id, protocol, status) SELECT 'cpt_orphan', flow_id, 'other', 'installed' FROM flow WHERE code = %s", ("tableau_elec>osmoseur:elec",))
    out = send(db, [("cpt_orphan", at(19, 6), 1.0)], NOW)
    assert out["rejected"] == [{"index": 0, "sensor": "cpt_orphan", "reason": "not_ingestable"}]


@needs_db
def test_nothing_is_written_directly_to_measurement_for_a_flow_without_any_source_value(db):
    before = sql("SELECT count(*) AS n FROM measurement WHERE origin = 'simulated'")[0]["n"]
    assert before == 0, "aucune donnée du simulateur dans ces tests"
    assert sql("SELECT count(*) AS n FROM measurement WHERE source_id IS NULL")[0]["n"] == 0        # tout ce qui est écrit passe par une source


def test_the_yaml_sensor_settings_are_validated_by_the_factory_file_check(tmp_path):
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    flow = next(f for f in raw["flows"] if f.get("sources"))
    sensor = next(s for s in flow["sources"] if s["kind"] == "sensor")
    from flowmon.config import ConfigError, parse_config
    sensor.update({"nature": "rate", "factor": 0.001, "max_gap_minutes": 5})
    parse_config(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False).encode())                    # valide
    sensor["factor"] = 0
    with pytest.raises(ConfigError, match="factor"):
        parse_config(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False).encode())
    sensor.update({"factor": 1, "nature": "rate", "rollover": 1000})
    with pytest.raises(ConfigError, match="rollover"):
        parse_config(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False).encode())


@needs_db
def test_a_sensor_declared_in_the_factory_file_carries_its_settings_and_a_change_recomputes_its_hours(db, tmp_path):
    flow = "panneau_solaire>tableau_elec:elec"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    target = next(f for f in raw["flows"] if f"{f['from']}>{f['to']}:{f['resource']}" == flow)
    target["sources"] = [{"code": "cpt_yaml", "kind": "sensor", "protocol": "modbus", "status": "installed", "nature": "index", "factor": 2,
                          "rollover": 5000, "max_gap_minutes": 30}]
    path = tmp_path / "usine.yaml"

    def load():
        path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
        with psycopg.connect(URL, autocommit=True) as plain, plain.transaction():
            return apply_config(plain, read_config(path), now=NOW)

    load()
    row = sql("SELECT nature, factor, rollover, max_gap_minutes FROM sensor WHERE code = 'cpt_yaml'")[0]
    assert (row["nature"], row["factor"], row["rollover"], row["max_gap_minutes"]) == ("index", 2.0, 5000.0, 30)
    send(db, [("cpt_yaml", at(18, 6), 100.0), ("cpt_yaml", at(18, 7), 110.0), ("cpt_yaml", at(18, 8), 130.0)], NOW)
    assert hourly("cpt_yaml") == {at(18, 6): 20.0, at(18, 7): 40.0}
    load()                                                                                  # même fichier : rien ne change
    assert hourly("cpt_yaml") == {at(18, 6): 20.0, at(18, 7): 40.0}
    target["sources"][0].update({"factor": 0.5, "rollover": None})                          # `None` : plus de rebouclage
    load()
    assert hourly("cpt_yaml") == {at(18, 6): 5.0, at(18, 7): 10.0}                         # relu avec le nouveau facteur
    assert reference(flow)[at(18, 7)]["quantity"] == 10.0
    target["sources"][0]["nature"] = "rate"
    target["sources"][0]["max_gap_minutes"] = 30
    load()                                                                                  # des lectures horaires ne couvrent pas une heure avec 30 minutes d'écart
    assert hourly("cpt_yaml") == {} and at(18, 7) not in reference(flow)


# ============================================================================ non-régressions du kit de test (vague 6, lot A)
HOUR = dt.timedelta(hours=1)


@needs_db
def test_nothing_is_computed_before_the_first_real_data_of_the_factory(db):
    """T1.1 : à l'arrivée des PREMIÈRES lectures, l'heure qui précède la première lecture (recalculée car sa borne de fin est la lecture) ne reçoit
    ni valeur d'une estimation sans entrée (débit fixe), ni bascule. Les dates sont les plus anciennes de la base : rien de réel n'existe avant."""
    flow = "compresseur>formeuse:air"
    add_sensor(db, flow, "cpt_premier", priority=1, stale=1)
    db.execute("""INSERT INTO flow_source (code, flow_id, kind, method, params, priority, status, origin)
                  SELECT 'est_premier', flow_id, 'estimate', 'fixed_rate', '{"quantity_per_hour": 4}'::jsonb, 2, 'active', 'app' FROM flow WHERE code = %s""",
               (flow,))
    first = at(10, 5, month=1)
    assert sql("SELECT count(*) AS n FROM measurement WHERE ts <= %s", (first,))[0]["n"] == 0
    send(db, [("cpt_premier", first + dt.timedelta(hours=i), 100.0 + 10 * i) for i in range(0, 4)] + [("cpt_premier", at(10, 12, month=1), 200.0)],
         at(10, 14, month=1))
    ref = reference(flow)
    assert first - HOUR not in ref                                                      # l'heure d'avant la première lecture : rien (ni 4, ni 0)
    assert [ref[first + dt.timedelta(hours=i)]["source"] for i in range(3)] == ["cpt_premier"] * 3
    assert ref[at(10, 9, month=1)]["source"] == "cpt_premier" and ref[at(10, 9, month=1)]["quality"] == 1      # silence de 8 h à 12 h : moyenne de l'index
    assert ref[at(10, 12, month=1)]["source"] == "est_premier"                          # APRÈS la première donnée, l'estimation relaie comme avant
    starts = [e["started_at"].astimezone(UTC) for e in sql(
        "SELECT e.started_at FROM flow_source_event e JOIN flow f USING (flow_id) WHERE f.code = %s AND e.kind = 'fallback'", (flow,))]
    assert starts and min(starts) >= first                                              # aucune bascule d'une heure avant les lectures


@needs_db
def test_a_value_from_real_readings_never_becomes_simulated_when_the_sensor_is_set_back_to_simulated(db):
    """T1.3 : recharger un fichier où le capteur redevient `protocol: simulated` (puis la passe d'évaluation) ne réétiquette pas en « simulated »
    les valeurs de référence tirées de lectures réelles."""
    from flowmon import sources
    flow = "citerne_mazout>chaudiere:mazout"
    sid = add_sensor(db, flow, "cpt_reel")
    send(db, [("cpt_reel", at(12, h), 10.0 * h) for h in range(6, 10)], NOW)
    assert {r["origin"] for r in reference(flow).values()} == {"sensor"}
    db.execute("UPDATE sensor SET protocol = 'simulated', status = 'simulated' WHERE sensor_id = %s", (sid,))
    with db.transaction():
        sources.refresh_all(db, at(12, 0), at(13, 0), now=NOW, flow_codes=[flow])
    ref = reference(flow)
    assert {ts: (r["origin"], r["source"]) for ts, r in ref.items()} == {at(12, h): ("sensor", "cpt_reel") for h in range(6, 9)}
    db.execute("UPDATE sensor SET protocol = 'modbus', status = 'installed' WHERE sensor_id = %s", (sid,))


@needs_db
def test_a_planned_or_faulty_flow_sensor_is_not_ingestable_like_a_planned_level_sensor(db):
    """T1.4 : un capteur de flux prévu ou en défaut refuse les lectures (`not_ingestable`), comme un capteur de niveau prévu."""
    for code, status in (("cpt_prevu", "planned"), ("cpt_panne", "faulty")):
        sid = add_sensor(db, "tableau_elec>compresseur:elec", code, priority=5)
        db.execute("UPDATE sensor SET status = %s WHERE sensor_id = %s", (status, sid))
        db.execute("UPDATE flow_source SET status = %s WHERE sensor_id = %s", (status, sid))
    out = send(db, [("cpt_prevu", at(19, 6), 1.0), ("cpt_panne", at(19, 6), 1.0)], NOW)
    assert out["accepted"] == 0
    assert [(r["sensor"], r["reason"]) for r in out["rejected"]] == [("cpt_prevu", "not_ingestable"), ("cpt_panne", "not_ingestable")]
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code IN ('cpt_prevu', 'cpt_panne')")[0]["n"] == 0
