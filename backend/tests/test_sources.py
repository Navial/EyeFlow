"""Sources de valeur d'un flux (NOTES_H.md) : valeur de référence, bascule automatique, estimations, relevés manuels, chargement du fichier.

La validation du fichier (sans base) est testée dans test_config.py ; ici on couvre le calcul (`flowmon/sources.py`) et le chargement
(`loader.apply_config`). Les tests de base utilisent TEST_DATABASE_URL (la base est VIDÉE, son nom doit finir par `_test`).
Chaque test construit sa propre petite usine (jamais la démo, qui évolue en parallèle) ; les heures sont données avec un `now` explicite.
"""
import datetime as dt
import os
import time
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest
import yaml

from flowmon import sources
from flowmon.config import ConfigError, parse_config
from flowmon.loader import apply_config, apply_migrations

UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
H = dt.timedelta(hours=1)
T0 = dt.datetime(2026, 9, 1, tzinfo=UTC)                              # mardi 1er septembre 2026, 0 h UTC (2 h à Bruxelles)
L0 = dt.datetime(2026, 9, 1, tzinfo=TZ).astimezone(UTC)               # minuit local du même jour
DAY = 24 * H

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
TABLES = ("flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement price_hourly "
          "sensor conversion tariff_period tariff flow entity zone price_series resource site config_load")


# =============================================================================== petites usines
FLOWS = {"fa": ("a", "b", "elec"), "fb": ("b", "c", "air"), "fc": ("a", "c", "elec"), "fd": ("c", "a", "air")}


def raw_config(order=("fa", "fb", "fc"), **sources_by_flow):
    """Usine minimale : les flux de `order` (dans cet ordre) ; `sources_by_flow` donne la liste `sources:` d'un flux."""
    raw = {"version": 1, "site": {"code": "mini", "name": "Mini", "timezone": "Europe/Brussels"},
           "resources": [{"code": "elec", "name": "Électricité", "unit": "kWh", "color": "#ffcc00"},
                         {"code": "air", "name": "Air", "unit": "m3", "color": "#3399ff"}],
           "entities": [{"code": c, "name": c.upper()} for c in "abc"],
           "flows": [{"code": code, "from": FLOWS[code][0], "to": FLOWS[code][1], "resource": FLOWS[code][2]} for code in order]}
    for code, items in sources_by_flow.items():
        next(f for f in raw["flows"] if f["code"] == code)["sources"] = items
    return raw


def sensor(code="s1", **extra):
    return {"code": code, "kind": "sensor", "protocol": "modbus", **extra}


def estimate(code, method, **params):
    return {"code": code, "kind": "estimate", "method": method, "params": params}


def fixed(code="e1", quantity=5, **extra):
    return {**estimate(code, "fixed_rate", quantity_per_hour=quantity), **extra}


def manual(code="m1", **extra):
    return {"code": code, "kind": "manual", **extra}


def weights(**by_hour):
    """24 poids à 0 sauf ceux donnés : weights(h8=1, h9=3)."""
    w = [0] * 24
    for key, value in by_hour.items():
        w[int(key[1:])] = value
    return w


def parse(raw):
    return parse_config(yaml.safe_dump(raw, allow_unicode=True).encode())


@pytest.fixture
def conn():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        c.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        yield c


def load(conn, raw):
    """Valide, normalise et charge la configuration ; retourne le résumé du chargement."""
    cfg = parse(raw)
    with conn.transaction():
        return apply_config(conn, cfg)


# =============================================================================== aides SQL
def source_id(conn, code):
    return conn.execute("SELECT source_id FROM flow_source WHERE code = %s", (code,)).fetchone()[0]


def flow_id(conn, code):
    return conn.execute("SELECT flow_id FROM flow WHERE code = %s", (code,)).fetchone()[0]


def put(conn, code, start, values, quality=0, origin="sensor"):
    """Valeurs d'une source pour des heures consécutives à partir de `start` (None = pas de valeur cette heure-là)."""
    sid = source_id(conn, code)
    for i, v in enumerate(values):
        if v is not None:
            conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin) VALUES (%s, %s, %s, %s, %s)
                            ON CONFLICT (source_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = EXCLUDED.quality""",
                         (sid, start + i * H, v, quality, origin))


def direct(conn, flow, start, values):
    """Mesures directes (sans source_id) d'un flux : celles d'avant les sources, ou d'un flux sans source."""
    fid = flow_id(conn, flow)
    for i, v in enumerate(values):
        if v is not None:
            conn.execute("""INSERT INTO measurement (ts, flow_id, quantity) VALUES (%s, %s, %s)
                            ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity""", (start + i * H, fid, v))


def readings(conn, code, *points):
    """Relevés d'index : (instant, index)..."""
    sid = source_id(conn, code)
    for ts, index in points:
        conn.execute("INSERT INTO flow_source_reading (source_id, ts, index_value) VALUES (%s, %s, %s)", (sid, ts, index))


def ref(conn, flow):
    """Valeur de référence d'un flux : {ts: (quantité, qualité, origine, code de la source)}."""
    rows = conn.execute("""SELECT m.ts, m.quantity, m.quality, m.origin, s.code FROM measurement m JOIN flow f USING (flow_id)
                           LEFT JOIN flow_source s ON s.source_id = m.source_id WHERE f.code = %s ORDER BY m.ts""", (flow,)).fetchall()
    return {r[0].astimezone(UTC): (r[1], r[2], r[3], r[4]) for r in rows}


def series(conn, code):
    """Série d'une source : {ts: quantité}."""
    rows = conn.execute("SELECT ts, quantity FROM flow_source_value WHERE source_id = %s ORDER BY ts", (source_id(conn, code),)).fetchall()
    return {ts.astimezone(UTC): v for ts, v in rows}                                      # en UTC : deux heures locales identiques (changement d'heure) restent distinctes


def events(conn, flow=None, kind="fallback"):
    """Événements de bascule (défaut) ; `kind="drift"` : dérives ; `kind=None` : tous."""
    rows = conn.execute("""SELECT s.code, e.started_at, e.ended_at, e.detail, e.kind FROM flow_source_event e JOIN flow_source s USING (source_id)
                           JOIN flow f ON f.flow_id = e.flow_id WHERE (%s::text IS NULL OR f.code = %s) AND (%s::text IS NULL OR e.kind = %s)
                           ORDER BY e.started_at, e.event_id""", (flow, flow, kind, kind)).fetchall()
    return [{"source": r[0], "started_at": r[1], "ended_at": r[2], "detail": r[3], "kind": r[4]} for r in rows]


def local_hours(values, tz=TZ):
    """{ts: v} -> {(date locale, heure locale): v} (les heures répétées au changement d'heure sont additionnées)."""
    out = {}
    for ts, v in values.items():
        local = ts.astimezone(tz)
        key = (local.date(), local.hour)
        out[key] = out.get(key, 0) + v
    return out


def window(conn, start, hours):
    return start, start + hours * H


# =============================================================================== validation sans base (le détail est dans test_config.py)
def test_a_dependency_cycle_between_flows_is_refused_when_the_file_is_read():
    raw = raw_config(fa=[estimate("x", "flow_ratio", flow="fb", ratio=1)], fb=[estimate("y", "flow_ratio", flow="fa", ratio=1)])
    with pytest.raises(ConfigError, match="cycle de dépendances entre flux"):
        parse(raw)


def test_a_computed_flow_with_sources_is_refused_when_the_file_is_read():
    raw = raw_config(fa=[sensor()])
    raw["flows"][0]["mode"] = "computed"
    with pytest.raises(ConfigError, match="mode: computed"):
        parse(raw)


# =============================================================================== priorité, bascule, retour du capteur
@needs_db
def test_a_sensor_that_never_spoke_does_not_hold_the_last_hour_back(conn):
    """Capteur installé mais jamais entendu : pas de délai de grâce, l'estimation prend le relais tout de suite ; ses premières valeurs, si elles
    arrivent plus tard, redonnent la référence au capteur."""
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=3), fixed("e1", 5)]))
    start, end = window(conn, T0, 4)
    result = sources.refresh_all(conn, start, end, now=T0 + 4 * H)                   # la dernière heure vient de finir : pas d'attente
    assert result["written"] == 4
    assert ref(conn, "fa")[T0 + 3 * H] == (5.0, 1, "computed", "e1")
    put(conn, "s1", T0, [10, 11, 12, 13])
    sources.refresh_all(conn, start, end, now=T0 + 4 * H)
    assert ref(conn, "fa")[T0 + 3 * H] == (13.0, 0, "sensor", "s1")
    assert events(conn) == []                                                          # la bascule a disparu avec les valeurs retardataires


@needs_db
def test_a_silent_sensor_is_replaced_by_the_estimate_only_after_its_grace_period(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=2), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11, 12, 13, 14, 15])                                    # heures 0 à 5 ; rien ensuite
    start, end = window(conn, T0, 10)
    # l'heure 6 attend jusqu'à 6 h + 1 h + 2 h = 9 h
    first = sources.refresh_all(conn, start, end, now=T0 + 8 * H + 59 * dt.timedelta(minutes=1))
    assert first["written"] == 6 and first["events_opened"] == 0
    got = ref(conn, "fa")
    assert sorted(got) == [T0 + i * H for i in range(6)]                              # heures 6 à 9 : en attente, SANS ligne
    assert got[T0] == (10.0, 0, "sensor", "s1") and got[T0 + 5 * H] == (15.0, 0, "sensor", "s1")
    assert events(conn) == []

    second = sources.refresh_all(conn, start, end, now=T0 + 9 * H)                  # l'échéance de l'heure 6 est atteinte : bascule
    assert second["written"] == 7 and second["events_opened"] == 1 and second["events_closed"] == 0
    got = ref(conn, "fa")
    assert got[T0 + 6 * H] == (5.0, 1, "computed", "e1")                              # estimation : qualité 1, origin computed
    assert T0 + 7 * H not in got                                                      # l'heure 7 attend encore (échéance 10 h)
    (event,) = events(conn)
    assert event["source"] == "s1" and event["kind"] == "fallback" and event["detail"] == {"fallback_to": "e1"}
    assert event["started_at"] == T0 + 6 * H and event["ended_at"] is None

    sources.refresh_all(conn, start, end, now=T0 + 13 * H)                          # plus tard : toutes les heures de repli sont là
    assert sorted(t for t, v in ref(conn, "fa").items() if v[3] == "e1") == [T0 + i * H for i in range(6, 10)]
    assert len(events(conn)) == 1 and events(conn)[0]["ended_at"] is None             # toujours le même événement, toujours ouvert


@needs_db
def test_the_reference_row_points_to_its_source_and_a_sensor_value_of_quality_one_stays_quality_one(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11])
    conn.execute("UPDATE flow_source_value SET quality = 1 WHERE ts = %s", (T0 + H,))
    sources.refresh_all(conn, T0, T0 + 2 * H, now=T0 + 2 * H)
    rows = conn.execute("SELECT m.quality, m.source_id = (SELECT source_id FROM flow_source WHERE code = 's1') FROM measurement m ORDER BY ts").fetchall()
    assert rows == [(0, True), (1, True)]


@needs_db
def test_a_value_of_quality_two_is_never_used_and_the_sensor_still_gets_its_grace_period(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [10], quality=2)
    sources.refresh_all(conn, T0, T0 + H, now=T0 + H)                                  # échéance : 0 h + 1 h + 1 h = 2 h
    assert ref(conn, "fa") == {}                                                       # suspecte : comme une valeur absente, on attend encore
    sources.refresh_all(conn, T0, T0 + H, now=T0 + 2 * H)
    assert ref(conn, "fa")[T0] == (5.0, 1, "computed", "e1")


@needs_db
def test_when_the_sensor_comes_back_the_fallback_is_replaced_and_the_event_is_closed(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=2), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11, 12, 13, 14, 15])
    start, end = window(conn, T0, 12)
    sources.refresh_all(conn, start, end, now=T0 + 13 * H)                             # heures 6 à 11 : repli
    assert events(conn)[0]["ended_at"] is None
    put(conn, "s1", T0 + 10 * H, [20, 21])                                             # le capteur répond de nouveau (heures 10 et 11)
    result = sources.refresh_all(conn, start, end, now=T0 + 13 * H)
    assert result["events_closed"] == 1 and result["events_opened"] == 0
    (event,) = events(conn)
    assert event["started_at"] == T0 + 6 * H and event["ended_at"] == T0 + 10 * H      # fermé à la première heure où il refournit une valeur
    got = ref(conn, "fa")
    assert got[T0 + 10 * H] == (20.0, 0, "sensor", "s1") and got[T0 + 11 * H] == (21.0, 0, "sensor", "s1")
    assert all(got[T0 + i * H][3] == "e1" for i in range(6, 10))                       # les heures sans valeur gardent le repli


@needs_db
def test_a_late_value_replaces_the_fallback_row_of_its_hour_and_shortens_the_event(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11])
    start, end = window(conn, T0, 6)
    sources.refresh_all(conn, start, end, now=T0 + 9 * H)                              # heures 2 à 5 : repli
    assert ref(conn, "fa")[T0 + 2 * H] == (5.0, 1, "computed", "e1")
    put(conn, "s1", T0 + 2 * H, [30, 31])                                              # valeurs retardataires des heures 2 et 3
    sources.refresh_all(conn, start, end, now=T0 + 9 * H)
    got = ref(conn, "fa")
    assert got[T0 + 2 * H] == (30.0, 0, "sensor", "s1") and got[T0 + 3 * H] == (31.0, 0, "sensor", "s1")
    assert got[T0 + 4 * H][3] == "e1"
    (event,) = events(conn)
    assert event["started_at"] == T0 + 4 * H and event["ended_at"] is None             # l'événement commence à la première heure encore de repli


@needs_db
def test_a_late_value_that_fills_every_hour_of_an_event_makes_the_event_disappear(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11])
    sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 9 * H)
    assert len(events(conn)) == 1
    put(conn, "s1", T0 + 2 * H, [12, 13])
    sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 9 * H)
    assert events(conn) == [] and {v[3] for v in ref(conn, "fa").values()} == {"s1"}


@needs_db
def test_one_event_per_outage_replaying_the_same_or_a_shifted_window_never_duplicates_it(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11, 12])
    start, end = window(conn, T0, 12)
    now = T0 + 20 * H
    sources.refresh_all(conn, start, end, now=now)
    snapshot, before = ref(conn, "fa"), events(conn)
    assert len(before) == 1 and before[0]["started_at"] == T0 + 3 * H and before[0]["ended_at"] is None
    for _ in range(2):                                                                 # même fenêtre
        again = sources.refresh_all(conn, start, end, now=now)
        assert again["events_opened"] == 0 and again["events_closed"] == 0 and again["written"] == 12
        assert ref(conn, "fa") == snapshot and events(conn) == before
    for shifted in ((T0 + 6 * H, T0 + 10 * H), (T0, T0 + 5 * H), (T0 + 10 * H, T0 + 14 * H), (T0 + 2 * H, T0 + 20 * H)):
        again = sources.refresh_all(conn, *shifted, now=now)                           # fenêtres décalées, au milieu ou autour de la panne
        assert again["events_opened"] == 0 and again["events_closed"] == 0, shifted
        assert events(conn) == before, shifted
    assert sources.resolve(conn, start, end, now=now) == {"written": 12, "events_opened": 0, "events_closed": 0}


@needs_db
def test_a_second_outage_after_the_return_is_a_second_event(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [1, 2, None, None, 5, 6, None, None])
    sources.refresh_all(conn, T0, T0 + 8 * H, now=T0 + 20 * H)
    got = events(conn)
    assert [(e["started_at"], e["ended_at"]) for e in got] == [(T0 + 2 * H, T0 + 4 * H), (T0 + 6 * H, None)]


@needs_db
def test_without_now_the_current_time_is_used(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    sources.refresh_all(conn, T0, T0 + 3 * H)                                          # septembre 2026 est loin derrière nous : repli immédiat
    assert {v[3] for v in ref(conn, "fa").values()} == {"e1"} and len(ref(conn, "fa")) == 3


@needs_db
def test_several_sensors_on_one_flow_the_first_that_answers_wins_and_only_the_head_source_raises_an_event(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), sensor("s2", stale_after_hours=1), fixed("e1", 5)]))
    put(conn, "s1", T0, [10, 11, None, None, None, None])
    put(conn, "s2", T0, [20, 21, 22, 23, None, None])
    sources.refresh_all(conn, T0, T0 + 6 * H, now=T0 + 20 * H)
    got = ref(conn, "fa")
    assert [got[T0 + i * H][3] for i in range(6)] == ["s1", "s1", "s2", "s2", "e1", "e1"]
    assert got[T0 + 2 * H][0] == 22.0 and got[T0 + 4 * H][1] == 1
    (event,) = events(conn)                                                            # s1 est la source de tête et n'a plus répondu
    assert event["source"] == "s1" and event["started_at"] == T0 + 2 * H and event["detail"] == {"fallback_to": "s2"}


@needs_db
def test_a_manual_source_that_is_overdue_raises_an_event_like_a_sensor(conn):
    load(conn, raw_config(fb=[manual("m1"), fixed("e1", 5)]))
    readings(conn, "m1", (L0, 1000), (L0 + DAY, 1024))
    now = L0 + 2 * DAY + 10 * H
    sources.refresh_all(conn, L0, L0 + 2 * DAY, now=now)
    got = ref(conn, "fb")
    assert got[L0] == (1.0, 1, "manual", "m1") and got[L0 + 23 * H][3] == "m1"
    assert got[L0 + 24 * H] == (5.0, 1, "computed", "e1")                              # après le dernier relevé : en attente, puis repli
    (event,) = events(conn)
    assert event["source"] == "m1" and event["started_at"] == L0 + DAY and event["detail"] == {"fallback_to": "e1"}


@needs_db
def test_a_source_that_becomes_retired_closes_its_open_event(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1), fixed("e1", 5)]))
    sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 8 * H)
    assert events(conn)[0]["ended_at"] is None
    conn.execute("UPDATE flow_source SET status = 'retired' WHERE code = 's1'")
    result = sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 8 * H)
    assert result["events_closed"] == 1 and events(conn)[0]["ended_at"] is not None
    assert {v[3] for v in ref(conn, "fa").values()} == {"e1"}


# =============================================================================== source de la référence : statuts, validité, mesures directes
@needs_db
def test_planned_faulty_and_retired_sources_never_provide_a_value(conn):
    raw = raw_config(fa=[sensor("s_faulty", status="faulty"), sensor("s_planned", status="planned"), sensor("s_removed", status="removed"),
                         sensor("s_ok", status="installed", stale_after_hours=1), fixed("e_planned", 100, status="planned"),
                         fixed("e_faulty", 200, status="faulty"), fixed("e_retired", 300, status="retired")])
    load(conn, raw)
    statuses = dict(conn.execute("SELECT code, status FROM flow_source").fetchall())
    assert statuses == {"s_faulty": "faulty", "s_planned": "planned", "s_removed": "retired", "s_ok": "active", "e_planned": "planned",
                        "e_faulty": "faulty", "e_retired": "retired"}
    for code in ("s_faulty", "s_planned", "s_removed"):
        put(conn, code, T0, [1, 1, 1])
    put(conn, "s_ok", T0, [7, 8, None])
    result = sources.refresh_all(conn, T0, T0 + 3 * H, now=T0 + 10 * H)
    assert result["estimates"] == 0                                                    # aucune estimation active : rien n'est calculé
    got = ref(conn, "fa")
    assert [(v[0], v[3]) for v in got.values()] == [(7.0, "s_ok"), (8.0, "s_ok")]      # l'heure 2 : personne d'utilisable, pas de ligne
    assert all(series(conn, c) == {} for c in ("e_planned", "e_faulty", "e_retired"))
    assert events(conn) == []                                                          # rien à signaler : aucune autre source n'a remplacé s_ok


@needs_db
def test_a_flow_whose_sources_are_all_retired_is_not_in_the_list_and_keeps_its_history(conn):
    load(conn, raw_config(fa=[sensor("s1", status="removed")], fb=[fixed("e1", 5)], fc=[]))
    assert sources.source_flow_codes(conn) == ["fb"]
    direct(conn, "fa", T0, [1, 2])
    sources.refresh_all(conn, T0, T0 + 2 * H, now=T0 + 5 * H)
    assert ref(conn, "fa")[T0][0] == 1.0                                               # la mesure directe de fa n'est pas touchée


@needs_db
def test_a_dated_source_is_a_candidate_only_inside_its_validity(conn):
    load(conn, raw_config(fa=[sensor("s1", valid_from="2026-09-02", valid_to="2026-09-03"), fixed("e1", 5)]))
    assert conn.execute("SELECT valid_from, valid_to FROM flow_source WHERE code = 's1'").fetchone() == (L0 + DAY, L0 + 2 * DAY)
    put(conn, "s1", L0, [100] * 96)                                                    # le capteur a des valeurs les quatre jours
    sources.refresh_all(conn, L0, L0 + 4 * DAY, now=L0)                                # now = début : une source valide muette attendrait
    got = ref(conn, "fa")
    assert len(got) == 96
    for i in range(96):
        expected = ("s1", 100.0, 0) if 24 <= i < 48 else ("e1", 5.0, 1)
        assert (got[L0 + i * H][3], got[L0 + i * H][0], got[L0 + i * H][1]) == expected, i
    assert events(conn) == []                                                          # hors validité, le capteur n'est pas « en panne »


@needs_db
def test_an_estimate_is_computed_only_inside_its_validity(conn):
    load(conn, raw_config(fa=[fixed("e1", 5, valid_from="2026-09-02", valid_to="2026-09-03")]))
    assert sources.refresh_estimates(conn, L0, L0 + 4 * DAY) == 24
    assert sorted(series(conn, "e1")) == [L0 + DAY + i * H for i in range(24)]


@needs_db
def test_a_direct_measurement_without_source_is_never_overwritten_or_deleted(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    direct(conn, "fa", T0 + 2 * H, [999])                                              # mesure d'avant les sources, à l'heure 2
    put(conn, "s1", T0, [10, 11, 12, 13])
    result = sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 20 * H)
    got = ref(conn, "fa")
    assert got[T0 + 2 * H] == (999.0, 0, "sensor", None)                              # intacte : pas de source_id, valeur d'avant
    assert [got[T0 + i * H][0] for i in (0, 1, 3)] == [10.0, 11.0, 13.0] and result["written"] == 3
    conn.execute("DELETE FROM flow_source_value WHERE source_id = %s", (source_id(conn, "s1"),))
    conn.execute("UPDATE flow_source SET status = 'retired' WHERE code IN ('s1', 'e1')")
    conn.execute("INSERT INTO flow_source (code, flow_id, kind, status) SELECT 'm9', flow_id, 'manual', 'active' FROM flow WHERE code = 'fa'")
    sources.refresh_all(conn, T0, T0 + 4 * H, now=T0 + 20 * H)
    assert list(ref(conn, "fa")) == [T0 + 2 * H] and ref(conn, "fa")[T0 + 2 * H][3] is None     # la référence a disparu, la mesure directe reste


@needs_db
def test_a_reference_row_written_by_the_resolver_disappears_when_no_source_is_usable_any_more(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=1)]))
    put(conn, "s1", T0, [10, 11])
    sources.refresh_all(conn, T0, T0 + 2 * H, now=T0 + 5 * H)
    assert len(ref(conn, "fa")) == 2
    conn.execute("UPDATE flow_source_value SET quality = 2 WHERE ts = %s", (T0 + H,))   # la valeur devient suspecte
    sources.refresh_all(conn, T0, T0 + 2 * H, now=T0 + 5 * H)
    assert list(ref(conn, "fa")) == [T0]                                               # plus de ligne (un trou, comme aujourd'hui), jamais 0 inventé


@needs_db
def test_a_simulated_sensor_gives_origin_simulated_and_the_other_protocols_origin_sensor(conn):
    load(conn, raw_config(fa=[sensor("s_sim", protocol="simulated", status="simulated")], fb=[sensor("s_mod", protocol="modbus")]))
    put(conn, "s_sim", T0, [1], origin="simulated")
    put(conn, "s_mod", T0, [2])
    sources.refresh_all(conn, T0, T0 + H, now=T0 + 9 * H)
    assert ref(conn, "fa")[T0][2] == "simulated" and ref(conn, "fb")[T0][2] == "sensor"


# =============================================================================== estimations : fixed_rate
@needs_db
def test_fixed_rate_without_schedule_is_constant_with_schedule_it_follows_the_local_hours_and_days(conn):
    work = {"days": [1, 2, 3, 4, 5], "from": 8, "to": 17}
    load(conn, raw_config(fa=[estimate("e_all", "fixed_rate", quantity_per_hour=4),
                              estimate("e_work", "fixed_rate", quantity_per_hour=10, schedule=[work]),
                              estimate("e_we", "fixed_rate", quantity_per_hour=2, schedule=[{"days": [6, 7], "from": 0, "to": 24}])]))
    monday = dt.datetime(2026, 9, 7, tzinfo=TZ).astimezone(UTC)                         # lundi 7 septembre, minuit local
    assert sources.refresh_estimates(conn, monday, monday + 7 * DAY) == 3 * 168
    assert set(series(conn, "e_all").values()) == {4.0}
    work_local, we_local = local_hours(series(conn, "e_work")), local_hours(series(conn, "e_we"))
    assert len(work_local) == 168
    for (day, hour), value in work_local.items():
        assert value == (10.0 if day.isoweekday() <= 5 and 8 <= hour < 17 else 0.0), (day, hour)
    assert sum(v for v in work_local.values() if v) == 5 * 9 * 10
    assert all(v == (2.0 if d.isoweekday() >= 6 else 0.0) for (d, _), v in we_local.items())
    assert sources.refresh_estimates(conn, monday, monday + 7 * DAY) == 3 * 168         # rejouable


@needs_db
def test_a_schedule_follows_the_local_clock_across_the_daylight_saving_changes(conn):
    load(conn, raw_config(fa=[estimate("e_day", "fixed_rate", quantity_per_hour=1, schedule=[{"days": [1, 2, 3, 4, 5, 6, 7], "from": 8, "to": 17}]),
                              estimate("e_two", "fixed_rate", quantity_per_hour=1, schedule=[{"days": [1, 2, 3, 4, 5, 6, 7], "from": 2, "to": 3}])]))
    for first in (dt.date(2026, 3, 28), dt.date(2026, 10, 24)):                          # heure d'été (29 mars), heure d'hiver (25 octobre)
        start = dt.datetime.combine(first, dt.time(0), tzinfo=TZ).astimezone(UTC)
        end = dt.datetime.combine(first + dt.timedelta(days=3), dt.time(0), tzinfo=TZ).astimezone(UTC)
        sources.refresh_estimates(conn, start, end)
        day, two = local_hours(series(conn, "e_day")), local_hours(series(conn, "e_two"))
        for offset in range(3):
            d = first + dt.timedelta(days=offset)
            assert sum(v for (date, _), v in day.items() if date == d) == 9, d            # 8 h à 17 h locales, quelle que soit la longueur du jour
            assert all(day[(d, h)] == (1.0 if 8 <= h < 17 else 0.0) for h in range(24) if (d, h) in day)
    first_hour = lambda d: min(ts for ts, v in series(conn, "e_day").items() if v and ts.astimezone(TZ).date() == d)
    assert first_hour(dt.date(2026, 3, 28)).astimezone(UTC).hour == 7                    # 8 h locale = 7 h UTC avant le 29 mars...
    assert first_hour(dt.date(2026, 3, 30)).astimezone(UTC).hour == 6                    # ... et 6 h UTC après
    nonzero = lambda d: sum(v for (date, _), v in local_hours(series(conn, "e_two")).items() if date == d)
    assert nonzero(dt.date(2026, 3, 29)) == 0                                            # le 29 mars, 2 h locale n'existe pas
    assert nonzero(dt.date(2026, 3, 28)) == 1 and nonzero(dt.date(2026, 3, 30)) == 1
    assert nonzero(dt.date(2026, 10, 25)) == 2                                           # le 25 octobre, 2 h locale se vit deux fois
    assert nonzero(dt.date(2026, 10, 24)) == 1


# =============================================================================== estimations : flow_ratio, nominal_power
@needs_db
def test_flow_ratio_reads_the_other_flow_and_writes_nothing_where_it_has_no_value(conn):
    load(conn, raw_config(fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2, offset_per_hour=1)]))
    direct(conn, "fa", T0, [1, 2, None, 4])                                             # l'heure 2 n'a pas de valeur
    assert sources.refresh_estimates(conn, T0, T0 + 5 * H) == 3
    assert series(conn, "e_ratio") == {T0: 3.0, T0 + H: 5.0, T0 + 3 * H: 9.0}          # jamais 0 inventé pour les heures 2 et 4
    conn.execute("UPDATE measurement SET quantity = 10 WHERE ts = %s", (T0 + H,))
    conn.execute("DELETE FROM measurement WHERE ts = %s", (T0 + 3 * H,))
    assert sources.refresh_estimates(conn, T0, T0 + 5 * H) == 2
    assert series(conn, "e_ratio") == {T0: 3.0, T0 + H: 21.0}                           # mise à jour, et la ligne devenue impossible est retirée


@needs_db
def test_flow_ratio_never_goes_below_zero(conn):
    load(conn, raw_config(fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=1, offset_per_hour=-5)]))
    direct(conn, "fa", T0, [2, 8])
    sources.refresh_estimates(conn, T0, T0 + 2 * H)
    assert series(conn, "e_ratio") == {T0: 0.0, T0 + H: 3.0}


@needs_db
def test_an_estimate_without_any_input_writes_no_row_at_all(conn):
    load(conn, raw_config(fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2),
                              estimate("e_power", "nominal_power", power_per_hour=50, running_flow="fa")]))
    assert sources.refresh_estimates(conn, T0, T0 + 24 * H) == 0
    assert series(conn, "e_ratio") == {} and series(conn, "e_power") == {}
    result = sources.refresh_all(conn, T0, T0 + 24 * H, now=T0 + 40 * H)
    assert result["written"] == 0 and ref(conn, "fb") == {}                             # pas de référence : un trou, pas un zéro


@needs_db
def test_nominal_power_runs_at_load_when_the_other_flow_is_above_the_threshold_and_idles_otherwise(conn):
    load(conn, raw_config(fb=[estimate("e_p", "nominal_power", power_per_hour=100, running_flow="fa", running_threshold=1, load=0.5, idle_per_hour=2),
                              estimate("e_default", "nominal_power", power_per_hour=100, running_flow="fa")]))
    direct(conn, "fa", T0, [0, 5, 0.5, 1, 2, None])
    sources.refresh_estimates(conn, T0, T0 + 6 * H)
    assert series(conn, "e_p") == {T0: 2.0, T0 + H: 50.0, T0 + 2 * H: 2.0, T0 + 3 * H: 2.0, T0 + 4 * H: 50.0}     # > seuil strictement
    assert series(conn, "e_default") == {T0: 0.0, T0 + H: 100.0, T0 + 2 * H: 100.0, T0 + 3 * H: 100.0, T0 + 4 * H: 100.0}


@needs_db
def test_estimates_are_resolved_after_the_flows_they_read_even_when_declared_before(conn):
    load(conn, raw_config(order=("fb", "fa"),                                          # fb a l'identifiant le plus petit mais lit fa
                          fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2)],
                          fa=[sensor("s1", stale_after_hours=1), fixed("e1", 10)]))
    assert sources.source_flow_codes(conn) == ["fa", "fb"]
    result = sources.refresh_all(conn, T0, T0 + 6 * H, now=T0 + 20 * H)                 # le capteur est muet : fa vaut son estimation, UN seul passage
    assert {v[0] for v in ref(conn, "fa").values()} == {10.0}
    assert {v[0] for v in ref(conn, "fb").values()} == {20.0} and len(ref(conn, "fb")) == 6
    assert result["written"] == 12


@needs_db
def test_an_estimate_fed_by_a_late_meter_waits_one_hour_then_is_relayed_and_takes_back_its_hours(conn):
    load(conn, raw_config(fa=[sensor("s1")], fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2), fixed("e_fixe", 5, priority=2)]))
    put(conn, "s1", T0, [1, 1])
    end = T0 + 3 * H                                                                    # l'heure 2 n'a pas encore de lecture
    sources.refresh_all(conn, T0, end, now=end + dt.timedelta(minutes=59))
    assert [v[3] for v in ref(conn, "fb").values()] == ["e_ratio", "e_ratio"] and events(conn, "fb") == []      # en attente : ni relais, ni 0
    sources.refresh_all(conn, T0, end, now=end + H)
    assert ref(conn, "fb")[T0 + 2 * H] == (5.0, 1, "computed", "e_fixe")
    assert [(e["source"], e["started_at"], e["ended_at"], e["detail"]) for e in events(conn, "fb")] == [("e_ratio", T0 + 2 * H, None, {"fallback_to": "e_fixe"})]
    put(conn, "s1", T0 + 2 * H, [4])                                                    # la lecture arrive enfin : tout est réparé
    sources.refresh_all(conn, T0, end, now=end + 5 * H)
    assert ref(conn, "fb")[T0 + 2 * H] == (8.0, 1, "computed", "e_ratio") and events(conn, "fb") == []


@needs_db
def test_an_estimate_that_never_had_a_value_neither_waits_nor_counts_as_a_failure(conn):
    load(conn, raw_config(fa=[sensor("s1")], fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2), fixed("e_fixe", 5, priority=2)]))
    sources.refresh_all(conn, T0, T0 + H, now=T0 + H)
    assert ref(conn, "fb")[T0][3] == "e_fixe" and events(conn, "fb") == []


@needs_db
def test_refreshing_one_flow_also_refreshes_the_flows_that_read_it(conn):
    load(conn, raw_config(order=("fb", "fa", "fc"),
                          fb=[estimate("e_ratio", "flow_ratio", flow="fa", ratio=2)], fa=[sensor("s1")],
                          fc=[estimate("e_chain", "flow_ratio", flow="fb", ratio=3)]))
    assert sources.source_flow_codes(conn) == ["fa", "fb", "fc"]
    put(conn, "s1", T0, [1, 2, 3])
    sources.refresh_all(conn, T0, T0 + 3 * H, now=T0 + 20 * H, flow_codes=["fa"])
    assert [v[0] for v in ref(conn, "fb").values()] == [2.0, 4.0, 6.0]                  # fb lit fa
    assert [v[0] for v in ref(conn, "fc").values()] == [6.0, 12.0, 18.0]                # fc lit fb, qui lit fa : de proche en proche
    put(conn, "s1", T0, [10, 20, 30])
    sources.refresh_all(conn, T0, T0 + 3 * H, now=T0 + 20 * H, flow_codes=["fb"])        # fb (et fc, qui le lit) : fa n'est pas recalculé
    assert [v[0] for v in ref(conn, "fa").values()] == [1.0, 2.0, 3.0]
    assert [v[0] for v in ref(conn, "fb").values()] == [2.0, 4.0, 6.0] and [v[0] for v in ref(conn, "fc").values()] == [6.0, 12.0, 18.0]
    sources.refresh_all(conn, T0, T0 + 3 * H, now=T0 + 20 * H, flow_codes=["fa"])
    assert [v[0] for v in ref(conn, "fa").values()] == [10.0, 20.0, 30.0]
    assert [v[0] for v in ref(conn, "fb").values()] == [20.0, 40.0, 60.0] and [v[0] for v in ref(conn, "fc").values()] == [60.0, 120.0, 180.0]


@needs_db
def test_refresh_estimates_and_resolve_do_exactly_what_they_are_asked(conn):
    load(conn, raw_config(fa=[fixed("e_a", 1)], fb=[fixed("e_b", 2)]))
    assert sources.refresh_estimates(conn, T0, T0 + 2 * H, flow_codes=["fb"]) == 2
    assert series(conn, "e_a") == {} and len(series(conn, "e_b")) == 2
    assert sources.refresh_estimates(conn, T0, T0 + 2 * H, flow_codes=["inconnu", "fc"]) == 0       # flux inconnu / sans source : ignorés
    assert sources.resolve(conn, T0, T0 + 2 * H, now=T0 + 9 * H, flow_codes=["fb"])["written"] == 2
    assert ref(conn, "fa") == {} and len(ref(conn, "fb")) == 2
    assert sources.resolve(conn, T0 + 2 * H, T0 + 2 * H, now=T0) == {"written": 0, "events_opened": 0, "events_closed": 0}     # fenêtre vide


# =============================================================================== estimations : hourly_profile
@needs_db
def test_hourly_profile_with_a_daily_total_spreads_it_over_the_local_hours_of_the_day_type(conn):
    load(conn, raw_config(fa=[estimate("e_prof", "hourly_profile", weekday=weights(h8=1, h9=3), weekend=weights(h12=2), total_per_day=120)]))
    monday = dt.datetime(2026, 9, 7, tzinfo=TZ).astimezone(UTC)
    assert sources.refresh_estimates(conn, monday, monday + 7 * DAY) == 168
    local = local_hours(series(conn, "e_prof"))
    for (day, hour), value in local.items():
        if day.isoweekday() <= 5:
            assert value == {8: 30.0, 9: 90.0}.get(hour, 0.0), (day, hour)
        else:
            assert value == (120.0 if hour == 12 else 0.0), (day, hour)
    for d in {day for day, _ in local}:
        assert sum(v for (day, _), v in local.items() if day == d) == pytest.approx(120.0)
    assert series(conn, "e_prof")[dt.datetime(2026, 9, 7, 6, tzinfo=UTC)] == 30.0         # 8 h locale (été) = 6 h UTC


@needs_db
def test_a_profile_with_an_all_zero_weekend_gives_zero_on_weekends(conn):
    load(conn, raw_config(fa=[estimate("e_prof", "hourly_profile", weekday=weights(h10=1), weekend=[0] * 24, total_per_day=50)]))
    saturday = dt.datetime(2026, 9, 5, tzinfo=TZ).astimezone(UTC)
    sources.refresh_estimates(conn, saturday, saturday + 3 * DAY)                        # samedi, dimanche, lundi
    local = local_hours(series(conn, "e_prof"))
    assert sum(v for (d, _), v in local.items() if d.isoweekday() >= 6) == 0 and local[(dt.date(2026, 9, 7), 10)] == 50.0


@needs_db
def test_hourly_profile_anchored_on_a_manual_source_follows_the_average_consumption_of_the_readings(conn):
    noon = weights(h12=1)
    load(conn, raw_config(fa=[manual("m1"), estimate("e_prof", "hourly_profile", weekday=noon, weekend=noon, anchor="m1")]))
    day = lambda n: L0 + n * DAY
    readings(conn, "m1", (day(0), 1000), (day(4), 1400), (day(8), 1600))                 # 100 par jour, puis 50 par jour
    sources.refresh_estimates(conn, day(-1), day(12))
    values = series(conn, "e_prof")
    noon_of = lambda n: values[day(n) + 12 * H]
    assert [noon_of(n) for n in (0, 1, 3)] == [100.0, 100.0, 100.0]
    assert [noon_of(n) for n in (4, 7, 8, 11)] == [50.0, 50.0, 50.0, 50.0]               # dernière moyenne gardée après le dernier relevé
    assert all(ts >= day(0) for ts in values)                                            # avant le premier relevé : rien du tout
    assert values[day(0) + 11 * H] == 0.0                                                # les autres heures du jour : poids 0


@needs_db
def test_an_anchored_profile_without_two_readings_or_over_a_counter_reset_has_no_value_there(conn):
    noon = weights(h12=1)
    load(conn, raw_config(fa=[manual("m1"), estimate("e_prof", "hourly_profile", weekday=noon, weekend=noon, anchor="m1")]))
    day = lambda n: L0 + n * DAY
    assert sources.refresh_estimates(conn, day(0), day(3)) == 0
    readings(conn, "m1", (day(0), 100))
    assert sources.refresh_estimates(conn, day(0), day(3)) == 0                          # un seul relevé : pas de moyenne
    readings(conn, "m1", (day(2), 300), (day(3), 50), (day(4), 80))                      # remise à zéro entre le jour 2 et le jour 3
    sources.refresh_estimates(conn, day(0), day(5))
    values = series(conn, "e_prof")
    assert values[day(0) + 12 * H] == 100.0 and values[day(1) + 12 * H] == 100.0
    assert not any(day(2) <= ts < day(3) for ts in values)                               # intervalle de la remise à zéro : rien
    assert values[day(3) + 12 * H] == 30.0 and values[day(4) + 12 * H] == 30.0           # après le dernier relevé : dernière moyenne valide


# =============================================================================== relevés manuels
@needs_db
def test_flat_distribution_spreads_the_consumption_between_two_readings_over_the_hours_of_the_interval(conn):
    load(conn, raw_config(fb=[manual("m1")]))
    readings(conn, "m1", (L0, 1000), (L0 + 2 * DAY, 1048))
    assert sources.refresh_manual(conn, "m1") == 48
    got = series(conn, "m1")
    assert sorted(got) == [L0 + i * H for i in range(48)] and set(got.values()) == {1.0}             # avant le premier / après le dernier : rien
    assert set(conn.execute("SELECT quality, origin FROM flow_source_value").fetchall()) == {(1, "manual")}
    readings(conn, "m1", (L0 + 3 * DAY, 1048))                                           # compteur à l'arrêt : 0 consommé
    assert sources.refresh_manual(conn, "m1") == 72
    assert [series(conn, "m1")[L0 + 2 * DAY + i * H] for i in (0, 23)] == [0.0, 0.0]
    conn.execute("DELETE FROM flow_source_reading WHERE ts = %s", (L0 + 3 * DAY,))
    assert sources.refresh_manual(conn, "m1") == 48 and len(series(conn, "m1")) == 48     # un relevé supprimé : ses heures disparaissent
    assert sources.refresh_manual(conn, "m1") == 48                                      # rejouable


@needs_db
def test_profile_distribution_follows_the_weights_of_the_local_hour_and_day_type(conn):
    working = weights(**{f"h{h}": 1 for h in range(8, 16)})
    load(conn, raw_config(fb=[manual("m1", params={"distribute": "profile", "weekday": working, "weekend": weights(h12=1)})]))
    sunday = dt.datetime(2026, 9, 6, tzinfo=TZ).astimezone(UTC)                           # dimanche : poids de week-end
    readings(conn, "m1", (sunday - DAY, 0), (sunday + 2 * DAY, 160))                      # du samedi 5 au lundi 7 inclus (3 jours = 72 h)
    sources.refresh_manual(conn, "m1")
    local = local_hours(series(conn, "m1"))
    assert sum(local.values()) == pytest.approx(160.0)
    unit = 160.0 / (1 + 1 + 8)                                                            # poids : samedi 1, dimanche 1, lundi 8
    assert local[(dt.date(2026, 9, 5), 12)] == pytest.approx(unit) and local[(dt.date(2026, 9, 5), 8)] == 0.0
    assert local[(dt.date(2026, 9, 6), 12)] == pytest.approx(unit)
    assert [local[(dt.date(2026, 9, 7), h)] for h in (7, 8, 15, 16)] == [0.0, pytest.approx(unit), pytest.approx(unit), 0.0]


@needs_db
def test_profile_distribution_with_a_flat_interval_of_zero_weights_still_spreads_the_consumption(conn):
    load(conn, raw_config(fb=[manual("m1", params={"distribute": "profile", "weekday": weights(h3=1), "weekend": weights(h3=1)})]))
    readings(conn, "m1", (L0 + 4 * H, 0), (L0 + 10 * H, 60))                              # aucune heure à poids dans l'intervalle 4 h - 10 h
    sources.refresh_manual(conn, "m1")
    assert list(series(conn, "m1").values()) == [10.0] * 6                                # la consommation ne disparaît pas : à parts égales


@needs_db
def test_a_counter_reset_ignores_the_interval(conn):
    load(conn, raw_config(fb=[manual("m1")]))
    readings(conn, "m1", (L0, 100), (L0 + DAY, 196), (L0 + 2 * DAY, 50), (L0 + 3 * DAY, 74))
    sources.refresh_manual(conn, "m1")
    got = series(conn, "m1")
    assert len(got) == 48
    assert [got[L0 + i * H] for i in (0, 23)] == [4.0, 4.0]                                # jour 1 : 96 sur 24 h
    assert not any(L0 + DAY <= ts < L0 + 2 * DAY for ts in got)                            # jour 2 : le compteur est reparti de 50, intervalle ignoré
    assert [got[L0 + 2 * DAY + i * H] for i in (0, 23)] == [1.0, 1.0]                      # jour 3 : 24 sur 24 h


@needs_db
def test_a_reading_interval_across_the_daylight_saving_change_is_spread_over_the_real_hours(conn):
    load(conn, raw_config(fb=[manual("m1")]))
    day = lambda d: dt.datetime.combine(d, dt.time(0), tzinfo=TZ).astimezone(UTC)
    readings(conn, "m1", (day(dt.date(2026, 3, 29)), 0), (day(dt.date(2026, 3, 30)), 23),         # le 29 mars n'a que 23 heures
             (day(dt.date(2026, 10, 25)), 100), (day(dt.date(2026, 10, 26)), 125))                  # le 25 octobre en a 25
    sources.refresh_manual(conn, "m1")
    got = series(conn, "m1")
    spring = [v for ts, v in got.items() if day(dt.date(2026, 3, 29)) <= ts < day(dt.date(2026, 3, 30))]
    autumn = [v for ts, v in got.items() if day(dt.date(2026, 10, 25)) <= ts < day(dt.date(2026, 10, 26))]
    assert spring == [1.0] * 23 and autumn == [1.0] * 25                                       # 1 par heure réelle, jamais 24 heures supposées


@needs_db
def test_readings_that_are_not_on_the_hour_give_only_the_hours_fully_covered(conn):
    load(conn, raw_config(fb=[manual("m1")]))
    half = dt.timedelta(minutes=30)
    readings(conn, "m1", (L0 + 10 * H + half, 0), (L0 + 12 * H + half, 20), (L0 + 14 * H + half, 40))
    sources.refresh_manual(conn, "m1")
    got = series(conn, "m1")
    assert got == {L0 + 11 * H: 10.0, L0 + 12 * H: 10.0, L0 + 13 * H: 10.0}               # 10 h et 14 h ne sont couvertes qu'à moitié : pas écrites


@needs_db
def test_refresh_manual_keeps_values_typed_directly_and_refuses_other_sources(conn):
    load(conn, raw_config(fb=[manual("m1"), fixed("e1", 5)]))
    put(conn, "m1", L0 + 5 * H, [42.0], quality=0, origin="manual")                       # valeur manuelle directe (qualité 0) à l'heure 5
    readings(conn, "m1", (L0, 0), (L0 + 10 * H, 10))
    sources.refresh_manual(conn, "m1")
    assert series(conn, "m1")[L0 + 5 * H] == 42.0 and len(series(conn, "m1")) == 10       # jamais écrasée par la répartition
    sources.refresh_manual(conn, "m1")
    assert series(conn, "m1")[L0 + 5 * H] == 42.0
    with pytest.raises(sources.SourceError, match="unknown_source"):
        sources.refresh_manual(conn, "fantome")
    with pytest.raises(sources.SourceError, match="not_manual"):
        sources.refresh_manual(conn, "e1")


@needs_db
def test_refresh_all_distributes_the_readings_before_resolving(conn):
    load(conn, raw_config(fb=[manual("m1")]))
    readings(conn, "m1", (L0, 0), (L0 + DAY, 48))
    result = sources.refresh_all(conn, L0, L0 + DAY, now=L0 + 2 * DAY)
    assert result["manual"] == 24 and result["written"] == 24
    assert {v[:3] for v in ref(conn, "fb").values()} == {(2.0, 1, "manual")}


# =============================================================================== chargement du fichier
@needs_db
def test_loading_creates_the_sources_and_the_sensors_of_the_file(conn):
    raw = raw_config(fa=[
        sensor("cpt_a", protocol="simulated", status="simulated", model="Débitmètre", connection={"host": "10.0.0.1"}, stale_after_hours=5,
               name={"en": "Meter", "fr": "Compteur", "it": "Misuratore"}, valid_from="2026-01-01", valid_to="2026-12-31"),
        {**estimate("e_nom", "nominal_power", power_per_hour=120, running_flow="fb", running_threshold=1), "name": "Puissance nominale"},
        manual("m_idx")], fb=[fixed("e_b", 3)])
    summary = load(conn, raw)
    assert summary["sources"] == {"created": 4, "existing": 0, "retired": [], "kept_app": []}
    assert summary["sensors"] == {"created": 1, "existing": 0}                          # le capteur d'une source est une ligne de `sensor`
    rows = {r[0]: r for r in conn.execute("""SELECT s.code, s.kind, s.method, s.priority, s.status, s.origin, s.stale_after_hours, s.name, s.name_i18n,
                                                    s.params, s.valid_from, s.valid_to, f.code, sn.code, sn.protocol, sn.model, sn.status, sn.connection
                                             FROM flow_source s JOIN flow f USING (flow_id) LEFT JOIN sensor sn ON sn.sensor_id = s.sensor_id""")}
    cpt = rows["cpt_a"]
    assert cpt[1:7] == ("sensor", None, 1, "active", "file", 5) and cpt[7] == "Meter" and cpt[8] == {"en": "Meter", "fr": "Compteur", "it": "Misuratore"}
    assert cpt[10] == dt.datetime(2026, 1, 1, tzinfo=TZ) and cpt[11] == dt.datetime(2026, 12, 31, tzinfo=TZ)
    assert cpt[12:] == ("fa", "cpt_a", "simulated", "Débitmètre", "simulated", {"host": "10.0.0.1"})
    nominal = rows["e_nom"]
    assert nominal[1:7] == ("estimate", "nominal_power", 2, "active", "file", 3) and nominal[7] == "Puissance nominale" and nominal[8] is None
    assert nominal[9] == {"power_per_hour": 120, "running_flow": "fb", "running_threshold": 1} and nominal[13] is None
    assert rows["m_idx"][1:7] == ("manual", None, 3, "active", "file", 3)
    assert rows["e_b"][12] == "fb" and rows["e_b"][3] == 1                              # le rang se compte par flux
    summary = load(conn, raw)
    assert summary["sources"] == {"created": 0, "existing": 4, "retired": [], "kept_app": []}     # rechargé : rien de neuf
    assert summary["sensors"] == {"created": 0, "existing": 1}
    assert conn.execute("SELECT count(*) FROM flow_source").fetchone()[0] == 4


@needs_db
def test_an_explicit_priority_wins_over_the_rank_and_the_hardware_status_gives_the_source_status(conn):
    load(conn, raw_config(fa=[sensor("s_a", status="installed", priority=50), sensor("s_b", status="planned"), sensor("s_c", status="faulty"),
                              sensor("s_d", status="removed"), sensor("s_e", status="simulated", protocol="simulated"), sensor("s_f")]))
    rows = {r[0]: r[1:] for r in conn.execute("SELECT s.code, s.priority, s.status, sn.status FROM flow_source s JOIN sensor sn USING (sensor_id)")}
    assert rows == {"s_a": (50, "active", "installed"), "s_b": (2, "planned", "planned"), "s_c": (3, "faulty", "faulty"),
                    "s_d": (4, "retired", "removed"), "s_e": (5, "active", "simulated"), "s_f": (6, "active", "installed")}


@needs_db
def test_a_source_that_leaves_the_file_is_retired_with_its_values_and_comes_back_when_it_returns(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)], fb=[manual("m1")]))
    put(conn, "s1", T0, [1, 2])
    sources.refresh_estimates(conn, T0, T0 + 2 * H)
    summary = load(conn, raw_config(fa=[fixed("e1", 5)]))                                  # s1 et m1 disparaissent du fichier
    assert summary["sources"]["retired"] == ["m1", "s1"] and summary["sources"]["existing"] == 1
    assert dict(conn.execute("SELECT code, status FROM flow_source").fetchall()) == {"s1": "retired", "e1": "active", "m1": "retired"}
    assert series(conn, "s1") == {T0: 1.0, T0 + H: 2.0} and len(series(conn, "e1")) == 2        # les valeurs restent
    assert conn.execute("SELECT count(*) FROM sensor WHERE code = 's1'").fetchone()[0] == 1       # le matériel aussi
    assert load(conn, raw_config(fa=[fixed("e1", 5)]))["sources"]["retired"] == []               # déjà retirées : pas de deuxième retrait
    summary = load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    assert summary["sources"]["created"] == 0 and summary["sources"]["existing"] == 2
    assert dict(conn.execute("SELECT code, status FROM flow_source").fetchall())["s1"] == "active"


@needs_db
def test_a_flow_that_leaves_the_file_retires_its_file_sources(conn):
    load(conn, raw_config(order=("fa", "fb"), fa=[sensor("s1")], fb=[fixed("e1", 5)]))
    summary = load(conn, raw_config(order=("fa",), fa=[sensor("s1")]))
    assert summary["sources"]["retired"] == ["e1"] and summary["flows"]["deactivated"] == ["fb"]


@needs_db
def test_sources_created_in_the_application_are_never_touched_by_the_loader(conn):
    load(conn, raw_config(fa=[sensor("s1")]))
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, name, params, priority, status, origin)
                    SELECT 'app_manuel', flow_id, 'manual', 'Saisie', '{}', 7, 'active', 'app' FROM flow WHERE code = 'fa'""")
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, method, params, priority, status, origin)
                    SELECT 'app_estim', flow_id, 'estimate', 'fixed_rate', '{"quantity_per_hour": 3}', 8, 'planned', 'app' FROM flow WHERE code = 'fa'""")
    before = conn.execute("SELECT code, flow_id, kind, name, method, params, priority, status, origin FROM flow_source WHERE origin = 'app' ORDER BY code").fetchall()
    summary = load(conn, raw_config(fb=[fixed("e9", 1)]))                                  # le fichier n'en parle pas (et s1 disparaît)
    assert summary["sources"]["retired"] == ["s1"]
    assert conn.execute("SELECT code, flow_id, kind, name, method, params, priority, status, origin FROM flow_source WHERE origin = 'app' ORDER BY code"
                        ).fetchall() == before
    summary = load(conn, raw_config(fb=[fixed("e9", 1)], fa=[manual("app_manuel", priority=1)]))      # le fichier reprend un code créé dans l'application
    assert summary["sources"]["kept_app"] == ["app_manuel"] and any("app_manuel" in w for w in summary["warnings"])
    assert conn.execute("SELECT priority, name, origin FROM flow_source WHERE code = 'app_manuel'").fetchone() == (7, "Saisie", "app")


@needs_db
def test_a_file_source_edited_in_the_file_is_updated_in_place(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    ids = dict(conn.execute("SELECT code, source_id FROM flow_source").fetchall())
    put(conn, "s1", T0, [1])
    load(conn, raw_config(fa=[fixed("e1", 9, priority=3, stale_after_hours=7), sensor("s1", model="Nouveau")]))
    assert dict(conn.execute("SELECT code, source_id FROM flow_source").fetchall()) == ids        # mêmes identifiants : les valeurs restent liées
    assert conn.execute("SELECT priority, params, stale_after_hours FROM flow_source WHERE code = 'e1'").fetchone() == (3, {"quantity_per_hour": 9}, 7)
    assert conn.execute("SELECT priority FROM flow_source WHERE code = 's1'").fetchone()[0] == 2        # nouveau rang dans le fichier
    assert conn.execute("SELECT model FROM sensor WHERE code = 's1'").fetchone()[0] == "Nouveau"
    assert series(conn, "s1") == {T0: 1.0}


@needs_db
def test_the_historical_sensor_shortcut_still_only_fills_the_sensor_table_and_can_be_mixed_with_sources(conn):
    raw = raw_config(fb=[sensor("s_src"), fixed("e1", 5)])
    raw["flows"][0]["sensor"] = {"code": "ancien", "protocol": "modbus", "status": "installed", "model": "Vieux"}         # fa : raccourci seul
    raw["flows"][1]["sensor"] = {"code": "ancien_fb", "protocol": "mqtt"}                                                 # fb : raccourci ET sources
    summary = load(conn, raw)
    assert summary["sensors"] == {"created": 3, "existing": 0} and summary["sources"]["created"] == 2
    assert dict(conn.execute("SELECT code, status FROM sensor").fetchall()) == {"ancien": "installed", "ancien_fb": "planned", "s_src": "installed"}
    assert conn.execute("SELECT count(*) FROM flow_source WHERE kind = 'sensor' AND sensor_id IS NOT NULL").fetchone()[0] == 1
    assert sources.source_flow_codes(conn) == ["fb"]                                         # fa n'a aucune source : il se comporte comme avant
    direct(conn, "fa", T0, [4, 5])
    sources.refresh_all(conn, T0, T0 + 2 * H, now=T0 + 9 * H)
    assert ref(conn, "fa") == {T0: (4.0, 0, "sensor", None), T0 + H: (5.0, 0, "sensor", None)}


@needs_db
def test_a_file_without_any_source_loads_without_sources_and_the_resolver_has_nothing_to_do(conn):
    summary = load(conn, raw_config())
    assert summary["sources"] == {"created": 0, "existing": 0, "retired": [], "kept_app": []}
    assert sources.source_flow_codes(conn) == [] and sources.refresh_all(conn, T0, T0 + 5 * H, now=T0 + 9 * H)["written"] == 0


# =============================================================================== volumétrie
@needs_db
def test_a_ninety_day_window_over_thirty_five_flows_is_resolved_fast(conn):
    codes = [f"f{i:02d}" for i in range(35)]
    raw = raw_config(order=("fa",))
    raw["flows"] = [{"code": c, "from": "a", "to": "b", "resource": "elec", "sources": [
        sensor(f"s_{c}", stale_after_hours=2), estimate(f"e_{c}", "flow_ratio", flow="f00", ratio=1.5) if c != "f00" else fixed("e_f00", 4),
        fixed(f"x_{c}", 1)] if i % 3 == 0 else [sensor(f"s_{c}"), fixed(f"e_{c}", 2)]} for i, c in enumerate(codes)]
    load(conn, raw)
    days = 90
    conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
                    SELECT s.source_id, %s + g * interval '1 hour', 10 + (g %% 7), 0, 'sensor'
                    FROM flow_source s, generate_series(0, %s) g WHERE s.kind = 'sensor' AND NOT (g %% 53 = 3 AND s.source_id %% 4 = 0)""",
                 (T0, days * 24 - 1))
    start, end, now = T0, T0 + days * DAY, T0 + days * DAY + 30 * H
    t = time.perf_counter()
    sources.refresh_all(conn, start, end, now=now)
    first = time.perf_counter() - t
    t = time.perf_counter()
    result = sources.resolve(conn, start, end, now=now)
    second = time.perf_counter() - t
    print(f"\n35 flux x 90 jours : refresh_all {first:.2f} s, resolve {second:.2f} s ({result['written']} lignes de référence)")
    assert result["written"] > 35 * days * 24 * 0.95
    assert conn.execute("SELECT count(*) FROM measurement WHERE source_id IS NOT NULL").fetchone()[0] == result["written"]
    assert first < 10 and second < 4                                                        # marge large (machines lentes) : le but est d'éviter une dérive vers les minutes


# =============================================================================== dérive : écart entre deux sources (NOTES_H.md §11.1)
NOW = T0 + 24 * H + 10 * dt.timedelta(minutes=1)          # arrondi à l'heure : T0 + 24 h ; fenêtre de dérive = les 24 h de T0 à T0 + 24 h


def refresh_day(conn, now=NOW, start=T0, hours=24):
    """Recalcule les estimations et la référence de la journée (comme le fait l'application) à l'instant `now`."""
    return sources.refresh_all(conn, start, start + hours * H, now=now)


def drifts(conn, flow=None):
    return events(conn, flow, kind="drift")


@needs_db
def test_a_drift_is_opened_with_its_detail_and_a_replay_creates_no_duplicate(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    put(conn, "s1", T0, [10] * 24)                                                         # le capteur : 240 ; l'estimation : 120 (écart de -50 %)
    refresh_day(conn)
    (drift,) = drifts(conn)
    assert drift["source"] == "e1"                                                        # rattachée à la source COMPARÉE, pas à celle de comparaison
    assert drift["detail"] == {"against": "s1", "gap_pct": -50.0, "tolerance_pct": 15}
    assert drift["started_at"] == T0 + 23 * H and drift["ended_at"] is None             # dernière heure complète
    assert events(conn) == []                                                             # aucune bascule : le capteur répond
    for _ in range(2):                                                                    # rejouable : pas de doublon, ni par refresh_all ni par resolve
        refresh_day(conn)
        sources.resolve(conn, T0, T0 + 24 * H, now=NOW)
    assert len(drifts(conn)) == 1
    assert ref(conn, "fa")[T0][3] == "s1"                                                 # la dérive ne change pas la valeur de référence


@needs_db
def test_the_detail_follows_the_gap_while_the_drift_stays_open_and_it_is_closed_when_the_gap_is_back_within_the_tolerance(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    put(conn, "s1", T0, [10] * 24 + [10] * 6)
    refresh_day(conn)
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 7)]))                              # estimation 7 contre 10 : -30 %, toujours en dérive
    refresh_day(conn, now=NOW + H, start=T0 + H)
    (drift,) = drifts(conn)
    assert drift["ended_at"] is None and drift["started_at"] == T0 + 23 * H               # le même événement, détail mis à jour
    assert drift["detail"]["gap_pct"] == -30.0
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 9)]))                              # -10 % : dans la tolérance
    refresh_day(conn, now=NOW + 2 * H, start=T0 + 2 * H)
    (drift,) = drifts(conn)
    assert drift["ended_at"] == T0 + 26 * H                                               # fermée à l'heure courante
    refresh_day(conn, now=NOW + 2 * H, start=T0 + 2 * H)
    assert len(drifts(conn)) == 1                                                         # fermée une fois pour toutes
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 4)]))                              # l'écart revient : NOUVEL événement (l'ancien reste dans l'historique)
    refresh_day(conn, now=NOW + 3 * H, start=T0 + 3 * H)
    both = drifts(conn)
    assert [d["ended_at"] is None for d in both] == [False, True] and both[1]["started_at"] == T0 + 26 * H


@needs_db
def test_the_tolerance_of_the_compared_source_decides_and_zero_disables_the_check(conn):
    put_day = lambda: put(conn, "s1", T0, [10] * 24)
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5, drift_tolerance_pct=60)]))      # -50 % reste sous 60 %
    put_day()
    refresh_day(conn)
    assert drifts(conn) == []
    assert conn.execute("SELECT drift_tolerance_pct FROM flow_source WHERE code = 'e1'").fetchone()[0] == 60
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5, drift_tolerance_pct=40)]))      # 40 % : -50 % dépasse
    refresh_day(conn)
    assert drifts(conn)[0]["detail"]["tolerance_pct"] == 40 and drifts(conn)[0]["ended_at"] is None
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5, drift_tolerance_pct=0)]))       # 0 : contrôle désactivé, l'événement en cours se ferme
    refresh_day(conn)
    (drift,) = drifts(conn)
    assert drift["ended_at"] == T0 + 24 * H
    refresh_day(conn)
    assert len(drifts(conn)) == 1
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))                              # tolérance retirée du fichier : retour au défaut (15 %)
    assert conn.execute("SELECT drift_tolerance_pct FROM flow_source WHERE code = 'e1'").fetchone()[0] is None
    refresh_day(conn)
    assert len(drifts(conn)) == 2 and drifts(conn)[1]["detail"]["tolerance_pct"] == 15


@needs_db
def test_the_tolerance_of_the_comparison_source_itself_is_not_used(conn):
    """La tolérance qui compte est celle de la source COMPARÉE : celle du capteur de comparaison ne retient rien."""
    load(conn, raw_config(fa=[sensor("s1", drift_tolerance_pct=0), fixed("e1", 5)]))
    put(conn, "s1", T0, [10] * 24)
    refresh_day(conn)
    assert len(drifts(conn)) == 1


@needs_db
def test_fewer_than_six_common_hours_give_no_verdict_and_six_give_one(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=30), fixed("e1", 5)]))
    put(conn, "s1", T0 + 19 * H, [10] * 5)                                                 # 5 heures communes seulement (19 à 23 ; l'estimation couvre tout)
    refresh_day(conn)
    assert drifts(conn) == []
    put(conn, "s1", T0 + 18 * H, [10] * 6)                                                 # 6 heures : verdict
    refresh_day(conn)
    (drift,) = drifts(conn)
    assert drift["detail"]["gap_pct"] == -50.0


@needs_db
def test_an_open_drift_is_kept_when_the_common_hours_become_too_few_but_the_source_still_has_values(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=40), fixed("e1", 5)]))
    put(conn, "s1", T0 + 12 * H, [10] * 12)                                                # heures 12 à 23
    refresh_day(conn)
    assert len(drifts(conn)) == 1 and drifts(conn)[0]["ended_at"] is None
    # 4 h plus tard la fenêtre est [T0 + 4 h, T0 + 28 h[ : le capteur n'a plus de valeur après l'heure 23, mais en garde 12 dans la fenêtre : 12 communes
    refresh_day(conn, now=NOW + 4 * H, start=T0 + 4 * H)
    assert drifts(conn)[0]["ended_at"] is None
    # 20 h plus tard la fenêtre [T0 + 20 h, T0 + 44 h[ ne garde que 4 heures du capteur (20 à 23) : pas de verdict, l'événement ouvert n'est ni fermé ni modifié
    refresh_day(conn, now=NOW + 20 * H, start=T0 + 20 * H, hours=4)
    assert len(drifts(conn)) == 1 and drifts(conn)[0]["ended_at"] is None


@needs_db
def test_no_drift_while_the_comparison_source_is_itself_in_fallback_and_an_open_drift_ends_when_the_fallback_starts(conn):
    load(conn, raw_config(fa=[sensor("s1", stale_after_hours=2), fixed("e1", 5)]))
    put(conn, "s1", T0, [10] * 12)                                                         # le capteur se tait à partir de l'heure 12
    refresh_day(conn)
    assert len(events(conn)) == 1 and events(conn)[0]["ended_at"] is None                 # bascule en cours (grâce dépassée : 12 h + 1 h + 2 h)
    assert drifts(conn) == []                                                             # 12 heures communes et -50 %, mais pas de dérive pendant une bascule
    put(conn, "s1", T0 + 12 * H, [10] * 12)                                                # il revient : la bascule se ferme, la dérive peut apparaître
    refresh_day(conn)
    assert events(conn) == [] and len(drifts(conn)) == 1 and drifts(conn)[0]["ended_at"] is None      # (les valeurs retardataires ont comblé la bascule)
    conn.execute("DELETE FROM flow_source_value WHERE source_id = %s AND ts >= %s", (source_id(conn, "s1"), T0 + 12 * H))    # il se tait de nouveau
    refresh_day(conn, now=NOW + H)
    assert any(e["ended_at"] is None for e in events(conn))                                # nouvelle bascule en cours
    assert drifts(conn)[0]["ended_at"] == T0 + 25 * H                                     # la dérive est close dès que la comparaison n'est plus fiable


@needs_db
def test_a_comparison_total_of_zero_gives_a_gap_of_one_hundred_percent_only_if_the_other_is_positive(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)], fb=[sensor("s2"), fixed("e2", 0)]))
    put(conn, "s1", T0, [0] * 24)
    put(conn, "s2", T0, [0] * 24)
    refresh_day(conn)
    (drift,) = drifts(conn)
    assert drift["source"] == "e1" and drift["detail"]["gap_pct"] == 100.0                # 0 contre 120
    assert drifts(conn, "fb") == []                                                       # 0 contre 0 : aucun écart


@needs_db
def test_another_sensor_is_compared_to_the_first_one_and_a_manual_source_can_be_the_comparison(conn):
    load(conn, raw_config(fa=[sensor("s1"), sensor("s2"), sensor("s3"), fixed("e1", 10)], fb=[manual("m1"), fixed("e2", 5)]))
    put(conn, "s1", T0, [10] * 24)
    put(conn, "s2", T0, [10.5] * 24)                                                       # +5 % : toléré
    put(conn, "s3", T0, [20] * 24)                                                         # +100 %
    readings(conn, "m1", (T0, 0.0), (T0 + 24 * H, 240.0))                                 # relevés : 10 par heure
    refresh_day(conn)
    on_fa = {d["source"]: d["detail"] for d in drifts(conn, "fa")}
    assert set(on_fa) == {"s3"} and on_fa["s3"]["against"] == "s1" and on_fa["s3"]["gap_pct"] == 100.0       # e1 (10) = s1 (10) : pas de dérive
    on_fb = {d["source"]: d["detail"] for d in drifts(conn, "fb")}
    assert set(on_fb) == {"e2"} and on_fb["e2"]["against"] == "m1" and on_fb["e2"]["gap_pct"] == -50.0


@needs_db
def test_planned_faulty_and_retired_sources_are_never_compared_and_retiring_closes_the_drift(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5), fixed("e2", 5, status="planned"), fixed("e3", 5, status="faulty")]))
    put(conn, "s1", T0, [10] * 24)
    refresh_day(conn)
    assert [d["source"] for d in drifts(conn)] == ["e1"]
    conn.execute("UPDATE flow_source SET status = 'retired' WHERE code = 'e1'")
    refresh_day(conn)
    (drift,) = drifts(conn)
    assert drift["ended_at"] == T0 + 24 * H
    conn.execute("UPDATE flow_source SET status = 'planned' WHERE code = 's1'")             # plus aucune source de comparaison active
    conn.execute("UPDATE flow_source SET status = 'active' WHERE code = 'e2'")
    refresh_day(conn)
    assert len(drifts(conn)) == 1


@needs_db
def test_an_old_window_does_not_touch_the_current_drift_and_no_drift_is_built_from_the_past(conn):
    load(conn, raw_config(fa=[sensor("s1"), fixed("e1", 5)]))
    put(conn, "s1", T0, [10] * 24)
    refresh_day(conn, now=T0 + 10 * DAY)                                                   # historique rejoué longtemps après : les 24 dernières heures n'ont rien
    assert drifts(conn) == []
    refresh_day(conn)
    assert len(drifts(conn)) == 1
    refresh_day(conn, now=T0 + 10 * DAY)                                                   # rejouer une vieille plage ne ferme ni ne modifie l'événement d'aujourd'hui
    assert len(drifts(conn)) == 1 and drifts(conn)[0]["ended_at"] is None


@needs_db
def test_a_flow_without_any_comparison_source_or_other_source_has_no_drift(conn):
    load(conn, raw_config(fa=[fixed("e1", 5), fixed("e2", 9)], fb=[sensor("s2")]))         # que des estimations ; un capteur seul
    put(conn, "s2", T0, [10] * 24)
    refresh_day(conn)
    assert drifts(conn) == []
