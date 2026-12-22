"""Méthode d'estimation « bilan de stock » (`stock_balance`) : validation, calcul, recalcul quand un niveau change, passe horaire des sondes muettes, et
historique recalculé quand le fichier d'usine change de sources. Petite usine à une cuve `b` : fa (a -> b, entrée), fc (b -> c, sortie).

Les tests de base utilisent TEST_DATABASE_URL (base VIDÉE, nom en `_test`)."""
import datetime as dt

import psycopg
import psycopg.conninfo
import pytest

from flowmon import ingest, sources, storage
from flowmon.config import ConfigError
from flowmon.loader import apply_migrations
from test_sources import H, T0, TABLES, URL, estimate, fixed, load, needs_db, parse, put, ref, sensor, series


@pytest.fixture
def conn():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        c.execute(f"TRUNCATE sensor_reading, {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        yield c


def balance(code="bal", window=4, stock="b", **params):
    return estimate(code, "stock_balance", stock=stock, window_hours=window, **params)


def plant(inflow, outflow, extra=(), boundary=False, max_gap=1440):
    raw = {"version": 1, "site": {"code": "mini", "name": "Mini", "timezone": "Europe/Brussels"},
           "resources": [{"code": "eau", "name": "Eau", "unit": "L", "color": "#3399ff"}, {"code": "elec", "name": "Élec", "unit": "kWh", "color": "#ffcc00"}],
           "zones": [{"code": "dehors", "name": "Dehors", "boundary": "in"}, {"code": "dedans", "name": "Dedans"}],
           "entities": [{"code": "a", "name": "A", "zone": "dehors" if boundary else "dedans"},
                        {"code": "b", "name": "B", "zone": "dedans",
                         "level_sensor": {"code": "niv", "protocol": "other", "status": "installed", "factor": 10, "max_gap_minutes": max_gap}},
                        {"code": "c", "name": "C", "zone": "dedans"}],
           "flows": [{"code": "fa", "from": "a", "to": "b", "resource": "eau", "usage": "storage", "max": 1000, **({"mode": "computed"} if boundary else {})},
                     {"code": "fc", "from": "b", "to": "c", "resource": "eau"}, *extra]}
    if inflow:
        raw["flows"][0]["sources"] = inflow
    if outflow:
        raw["flows"][1]["sources"] = outflow
    return raw


def levels(conn, start, values):
    for i, v in enumerate(values):
        if v is not None:
            conn.execute("INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES ('b', 'eau', %s, %s, 'sensor')", (start + i * H, v))


def refresh(conn, start, hours, **kw):
    return sources.refresh_all(conn, start, start + hours * H, now=start + (hours + 100) * H, **kw)


# ============================================================================ validation (sans base)
@pytest.mark.parametrize("source, expected", [
    (balance(stock="c"), "ni l'origine ni la destination"),
    (balance(window=0), "`window_hours` invalide"),
    (balance(window=2.5), "`window_hours` invalide"),
    (balance(ignore=["fa"]), "n'est pas un autre flux du stock"),
    (balance(min_change=-1), "`min_change` invalide"),
    (estimate("bal", "stock_balance", window_hours=4), "`stock` manquant"),
])
def test_invalid_settings_are_refused(source, expected):
    with pytest.raises(ConfigError) as err:
        parse(plant([source], [sensor()]))
    assert expected in str(err.value)


def test_a_node_that_stores_nothing_is_refused_and_two_balances_of_one_stock_are_a_cycle_unless_ignored():
    raw = plant([balance()], [sensor()])
    raw["flows"][0]["usage"] = "transit"
    with pytest.raises(ConfigError, match="n'est pas un stock"):
        parse(raw)
    with pytest.raises(ConfigError, match="cycle"):
        parse(plant([balance("b1")], [balance("b2")]))
    parse(plant([balance("b1", ignore=["fc"])], [balance("b2", ignore=["fa"])]))


# ============================================================================ calcul
@needs_db
def test_unknown_inflow_is_the_level_rise_plus_the_outflow_averaged_over_the_window(conn):
    load(conn, plant([balance(window=2)], [sensor()]))
    levels(conn, T0, [100, 100, 140, 130, 130])
    put(conn, "s1", T0, [10, 10, 10, 10, 10])
    refresh(conn, T0, 5)
    # heure 2 : +40 en 2 h, 20 sortis -> 60 / 2 ; heure 3 : +30 et 20 ; heure 4 : -10 et 20 ; heures 0 et 1 : pas de niveau deux heures plus tôt
    assert series(conn, "bal") == {T0 + 2 * H: 30.0, T0 + 3 * H: 25.0, T0 + 4 * H: 5.0}
    assert ref(conn, "fa")[T0 + 2 * H] == (30.0, 1, "computed", "bal")


@needs_db
def test_the_total_is_kept_over_time(conn):
    load(conn, plant([balance(window=6)], [sensor()]))
    inflow, out, level, seen = [0] * 6 + [90, 0, 0, 30, 0, 0, 0, 0, 0, 0], 5, 500, []
    for q in inflow:
        level += q - out
        seen.append(level)
    levels(conn, T0 - H, [500, *seen])
    put(conn, "s1", T0, [out] * len(inflow))
    refresh(conn, T0, len(inflow))
    assert sum(series(conn, "bal").values()) == pytest.approx(120)


@needs_db
def test_a_missing_level_or_a_missing_flow_gives_no_value_and_a_negative_balance_gives_zero(conn):
    load(conn, plant([balance(window=1)], [sensor()]))
    levels(conn, T0, [100, 100, None, 100, 100, 50])
    put(conn, "s1", T0, [10, 10, 10, 10, None, 10])
    refresh(conn, T0, 6)
    assert series(conn, "bal") == {T0 + H: 10.0, T0 + 5 * H: 0.0}       # 2 et 3 : niveau absent à un bout ; 4 : sortie inconnue ; 5 : -50 + 10


@needs_db
def test_unknown_outflow_counts_the_delivery_and_a_missing_delivery_is_zero(conn):
    load(conn, plant(None, [balance(window=2)], boundary=True))
    levels(conn, T0, [500, 490, 480, 900, 890])
    conn.execute("INSERT INTO measurement (ts, flow_id, quantity, origin) SELECT %s, flow_id, 430, 'computed' FROM flow WHERE code = 'fa'", (T0 + 3 * H,))
    refresh(conn, T0, 5)
    assert series(conn, "bal") == {T0 + 2 * H: 10.0, T0 + 3 * H: 10.0, T0 + 4 * H: 10.0}


@needs_db
def test_rise_and_drop_of_a_reserve_with_a_dead_band(conn):
    load(conn, plant([balance("up", 1, ignore=["fc"], min_change=10)], [balance("down", 1, ignore=["fa"], min_change=10)]))
    levels(conn, T0, [100, 110, 100, 160, 120])
    refresh(conn, T0, 5)
    assert list(series(conn, "up").values()) == [0, 0, 60, 0] and list(series(conn, "down").values()) == [0, 0, 0, 40]


@needs_db
def test_rebuilding_is_idempotent_and_a_late_outflow_also_updates_the_following_hours(conn):
    load(conn, plant([balance(window=3)], [sensor()]))
    levels(conn, T0, [100] * 8)
    put(conn, "s1", T0, [10] * 8)
    refresh(conn, T0, 8)
    first = series(conn, "bal")
    for i in range(8):                                                 # heure par heure : même résultat
        refresh(conn, T0 + i * H, 1)
    assert series(conn, "bal") == first
    put(conn, "s1", T0 + 3 * H, [40])
    sources.refresh_all(conn, T0 + 3 * H, T0 + 4 * H, now=T0 + 8 * H, flow_codes=["fc"])
    got = series(conn, "bal")
    assert [got[T0 + i * H] for i in range(3, 8)] == [20, 20, 20, 10, 10] and max(ref(conn, "fa")) == T0 + 7 * H


@needs_db
def test_a_flow_that_reads_the_balance_follows_it(conn):
    ratio = {"code": "fd", "from": "c", "to": "a", "resource": "elec", "sources": [estimate("r", "flow_ratio", flow="fa", ratio=2)]}
    load(conn, plant([balance(window=1)], [sensor()], extra=[ratio]))
    levels(conn, T0, [100, 100])
    put(conn, "s1", T0, [10, 10])
    refresh(conn, T0, 2, flow_codes=["fc"])
    assert series(conn, "r") == {T0 + H: 20.0}


# ============================================================================ lectures reçues, sonde muette
def send(conn, now, *points):
    with conn.transaction():
        return ingest.ingest_batch(conn, [{"sensor": s, "ts": ts.isoformat(), "value": v} for s, ts, v in points], now)


@needs_db
def test_a_new_level_updates_the_balance_and_a_quiet_probe_is_settled_every_hour(conn):
    load(conn, plant([balance(window=2)], [sensor(nature="index")], max_gap=300))
    meter = [("s1", T0 + i * H, 100.0 + 10 * i) for i in range(12)]
    send(conn, T0 + 3 * H, *meter[:4], ("niv", T0 + dt.timedelta(minutes=30), 50))
    assert series(conn, "bal") == {}                                   # silence en cours : on ne sait pas encore (jamais « le niveau n'a pas bougé »)
    send(conn, T0 + 11 * H, *meter[4:])                                # la sonde, elle, n'a plus rien dit : le niveau n'a pas bougé
    with conn.transaction():
        ingest.settle_levels(conn, T0 + 11 * H)
    known = [r[0] for r in conn.execute("SELECT ts FROM storage_reading ORDER BY ts").fetchall()]
    assert len(known) == 5 and known[-1] == T0 + 4 * H                 # vrai pendant 5 h (max_gap), pas au-delà
    assert series(conn, "bal") == {}
    with conn.transaction():
        assert ingest.settle_levels(conn, T0 + 11 * H)["hours"] == 0
    send(conn, T0 + 11 * H, ("niv", T0 + 4 * H + dt.timedelta(minutes=10), 54))
    # la lecture suivante dit +40 en 4 h : la hausse suit une pente (10 L/h) sur tout le silence, rien n'est mis d'un coup dans la dernière heure
    assert series(conn, "bal") == {T0 + i * H: pytest.approx(20.0) for i in (2, 3, 4)}


@needs_db
def test_a_drop_after_three_silent_days_is_spread_over_them_even_with_a_dead_band(conn):
    """10 000 L, trois jours sans lecture, puis 9 750 L : 250 / 72 L par heure (et non 250 L dans la dernière heure)."""
    load(conn, plant(None, [balance(window=1, ignore=["fa"], min_change=100)], max_gap=4320))
    now = T0 + 80 * H
    send(conn, now, ("niv", T0 + 30 * dt.timedelta(minutes=1), 1000))
    assert series(conn, "bal") == {}
    send(conn, now, ("niv", T0 + 72 * H + dt.timedelta(minutes=30), 975))
    got = series(conn, "bal")
    assert len(got) == 72 and set(got) == {T0 + i * H for i in range(1, 73)}
    assert all(v == pytest.approx(250 / 72) for v in got.values())
    assert {r["kind"] for ts, r in storage.level_track(conn, "b", "eau", T0, T0 + 80 * H).items()} == {"read", "slope", "trailing"}


@needs_db
def test_an_identical_reading_ends_the_silence_with_a_real_zero(conn):
    load(conn, plant(None, [balance(window=1, ignore=["fa"])]))
    send(conn, T0 + 6 * H, ("niv", T0 + dt.timedelta(minutes=30), 50))
    assert series(conn, "bal") == {}
    send(conn, T0 + 6 * H, ("niv", T0 + 4 * H + dt.timedelta(minutes=30), 50))
    assert series(conn, "bal") == {T0 + i * H: 0.0 for i in (1, 2, 3, 4)}


@needs_db
def test_a_probe_that_jumps_is_neither_a_delivery_nor_a_consumption_but_a_truck_is(conn):
    load(conn, plant(None, [balance(window=2)], boundary=True))            # capacité 1000 : un plein = 30 L au moins
    half = dt.timedelta(minutes=30)
    values = [50, 50, 60, 50, 50, 50, 50, 50, 49]
    send(conn, T0 + 3 * H, *[("niv", T0 + i * H + half, v) for i, v in enumerate(values[:3])])
    assert conn.execute("SELECT count(*) FROM storage_refill").fetchone()[0] == 0      # trop tôt pour en juger : ni plein, ni consommation
    assert T0 + 2 * H not in series(conn, "bal")
    send(conn, T0 + 9 * H, *[("niv", T0 + i * H + half, v) for i, v in enumerate(values)][3:])
    assert conn.execute("SELECT count(*) FROM storage_refill").fetchone()[0] == 0
    assert sum(series(conn, "bal").values()) == pytest.approx(5)           # seule la vraie baisse (10 L, à moitié dans la fenêtre)
    send(conn, T0 + 15 * H, *[("niv", T0 + i * H + half, 80) for i in range(9, 14)])
    assert conn.execute("SELECT ts, quantity, status FROM storage_refill").fetchall() == [(T0 + 9 * H, 310.0, "pending")]
    assert sum(series(conn, "bal").values()) == pytest.approx(10)


@needs_db
def test_an_old_false_delivery_is_removed_by_a_replay_but_never_a_priced_one(conn):
    load(conn, plant(None, [balance(window=2)], boundary=True))
    half = dt.timedelta(minutes=30)
    send(conn, T0 + 9 * H, *[("niv", T0 + i * H + half, v) for i, v in enumerate([50, 50, 60, 50, 50, 50, 50, 50])])
    def fake(status, price):
        conn.execute("""INSERT INTO storage_refill (entity_code, resource_code, ts, quantity, hours, level_before, level_after, status, unit_price)
                        VALUES ('b', 'eau', %s, 100, 1, 500, 600, %s, %s)""", (T0 + 2 * H, status, price))
        conn.execute("INSERT INTO measurement (ts, flow_id, quantity, origin) SELECT %s, flow_id, 100, 'computed' FROM flow WHERE code = 'fa'", (T0 + 2 * H,))
        with conn.transaction():
            ingest.recompute_window(conn, T0, T0 + 9 * H)
        return conn.execute("SELECT count(*) FROM storage_refill").fetchone()[0]
    assert fake("pending", None) == 0 and sum(series(conn, "bal").values()) == 0
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = 'fa'").fetchone()[0] == 0
    assert fake("priced", 1.2) == 1


@needs_db
def test_dismissing_a_delivery_recomputes_the_consumption(conn, tmp_path):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from flowmon.api.app import create_app
    from flowmon.auth.settings import AuthSettings
    load(conn, plant(None, [balance(window=2)], boundary=True))
    half = dt.timedelta(minutes=30)
    send(conn, T0 + 14 * H, *[("niv", T0 + i * H + half, v) for i, v in enumerate([50, 50, 60, 60, 60, 60, 60, 50, 50, 50, 50, 50])])      # reste haut 5 h
    refill = conn.execute("SELECT refill_id FROM storage_refill").fetchone()[0]
    assert sum(series(conn, "bal").values()) == pytest.approx(100)
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False))) as client:
        assert client.post(f"/api/v1/storage/refills/{refill}/dismiss", json={}).status_code == 200
    assert sum(series(conn, "bal").values()) == 0


@needs_db
def test_a_flow_waiting_for_a_quiet_probe_is_not_reported_missing_until_the_probe_is_late(conn):
    load(conn, plant(None, [balance(window=1, ignore=["fa"])], max_gap=600))
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    send(conn, now, *[("niv", now - k * H + dt.timedelta(minutes=30), 50) for k in (9, 8, 7)])
    fid = conn.execute("SELECT flow_id FROM flow WHERE code = 'fc'").fetchone()[0]
    assert sources.waiting_flows(conn) == {fid: now - 7 * H}
    conn.execute("UPDATE sensor SET max_gap_minutes = 60")
    assert sources.waiting_flows(conn) == {}                               # au-delà de la durée acceptée : l'absence redevient une vraie absence


@needs_db
def test_a_new_unit_also_rewrites_the_level_of_a_reading_exactly_on_the_hour(conn):
    load(conn, plant([balance()], [sensor()]))
    send(conn, T0 + 3 * H, ("niv", T0, 50), ("niv", T0 + 2 * H, 40))
    raw = plant([balance()], [sensor()])
    raw["entities"][1]["level_sensor"]["factor"] = 1000
    load(conn, raw)
    assert {r[0] for r in conn.execute("SELECT level FROM storage_reading").fetchall()} == {50000, 40000}


# ============================================================================ historique après un changement du fichier d'usine
@needs_db
def test_an_estimate_removed_from_the_file_disappears_from_the_history_but_a_measured_value_stays(conn):
    load(conn, plant([fixed("invente", 7)], [sensor()]))
    put(conn, "s1", T0, [1, 2, 3])
    refresh(conn, T0, 3)
    assert len(ref(conn, "fa")) == 3
    load(conn, plant(None, None))
    assert ref(conn, "fa") == {} and len(series(conn, "invente")) == 3 and len(ref(conn, "fc")) == 3


@needs_db
def test_a_changed_ratio_is_applied_to_the_whole_history(conn):
    extra = lambda r: [{"code": "fd", "from": "c", "to": "a", "resource": "elec", "sources": [estimate("r", "flow_ratio", flow="fc", ratio=r)]}]
    load(conn, plant(None, [sensor()], extra=extra(1)))
    put(conn, "s1", T0, [1, 2, 3])
    refresh(conn, T0, 3)
    load(conn, plant(None, [sensor()], extra=extra(5)))
    assert [v[0] for v in ref(conn, "fd").values()] == [5, 10, 15]


@needs_db
def test_migration_029_allows_the_method_on_an_older_database_and_can_be_replayed(conn):
    from flowmon.loader import migrations_folder
    conn.execute("ALTER TABLE flow_source DROP CONSTRAINT flow_source_method_check")
    conn.execute("ALTER TABLE flow_source ADD CHECK (method IN ('fixed_rate', 'flow_ratio', 'nominal_power', 'hourly_profile'))")
    script = (migrations_folder() / "029_stock_balance.sql").read_text(encoding="utf-8")
    conn.execute(script)
    conn.execute(script)
    load(conn, plant([balance()], [sensor()]))
    assert conn.execute("SELECT method FROM flow_source WHERE code = 'bal'").fetchone() == ("stock_balance",)


@needs_db
def test_the_application_accepts_a_balance_on_a_real_stock_and_refuses_the_other_end(conn, tmp_path):
    pytest.importorskip("fastapi")
    import yaml
    from fastapi.testclient import TestClient
    from flowmon.api.app import create_app
    from flowmon.auth.settings import AuthSettings
    load(conn, plant(None, [sensor()]))
    path = tmp_path / "usine.yaml"
    path.write_text(yaml.safe_dump(plant(None, [sensor()]), allow_unicode=True), encoding="utf-8")
    levels(conn, T0, [100, 100, 110])
    put(conn, "s1", T0, [10, 10, 10])
    refresh(conn, T0, 3)
    body = {"code": "bal", "kind": "estimate", "name": "Bilan", "method": "stock_balance", "params": {"stock": "b", "window_hours": 1}}
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False), config_path=str(path))) as client:
        refused = client.post("/api/v1/flows/fa/sources", json={**body, "params": {"stock": "a", "window_hours": 1}})
        assert refused.status_code == 422 and "n'est pas un stock" in refused.text
        assert client.post("/api/v1/flows/fa/sources", json=body).status_code == 201
    assert series(conn, "bal") == {T0 + H: 10.0, T0 + 2 * H: 20.0}


# ============================================================================ alerte « stock bas » d'une cuve remplie par l'usine
@needs_db
@pytest.mark.parametrize("low_pct, expected", [(20, [("stock_low", "open")]), (None, [])])
def test_a_tank_filled_by_the_plant_is_watched_only_with_its_own_threshold(conn, low_pct, expected):
    from flowmon import alerts
    raw = plant(None, [sensor()])
    if low_pct:
        raw["flows"][0]["low_pct"] = low_pct
    load(conn, raw)
    levels(conn, T0, [500, 300, 190])                     # capacité 1000
    put(conn, "s1", T0, [10, 10, 10])
    refresh(conn, T0, 3)
    alerts.evaluate(conn, as_of=T0 + 3 * H, since=T0, notify="none")
    assert conn.execute("SELECT rule, status FROM alert WHERE rule = 'stock_low'").fetchall() == expected
