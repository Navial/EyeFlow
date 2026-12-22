"""Tests des routes « sources de valeur d'un flux » et de la provenance (NOTES_H.md §6), sur une VRAIE base PostgreSQL de test.

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : la base visée est VIDÉE (son nom doit finir par `_test`).

La démo sert de décor (ressources, flux, tarifs), mais SANS ses `sources:` ni son simulateur : les mesures sont écrites ici, une semaine
régulière (quantité 10 par heure et par flux, du lundi 5 octobre 2026 0 h au dimanche 11 inclus, heure d'été : pas de changement d'heure),
et les sources de test sont écrites en SQL sur des flux choisis. Le contenu futur de la démo n'a donc aucune influence.

Flux de test :
* F1 `tableau_elec>osmoseur:elec` : 4 sources écrites en SQL (lecture, séries, provenance) ;
* R  `reseau_elec>tableau_elec:elec` : sans source, la moitié de ses heures est de qualité 1 (provenance des coûts) ;
* F3 `tableau_elec>premousseur:elec`, F4 `tableau_elec>formeuse:elec`, F5 `compresseur>premousseur:air` : écritures par l'API.
"""
import datetime as dt
import os
import shutil
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api import routes_sources  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement price_hourly sensor "
          "conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")
ADMIN = ("src-admin@example.test", "src-admin-password")
PASSWORD = "src-password-1"
H0 = dt.datetime(2026, 10, 4, 22, tzinfo=dt.timezone.utc)          # lundi 5 octobre 2026, 00:00 heure locale (UTC+2)
HOURS = 168
WEEK = "from=2026-10-05&to=2026-10-12"
F1, R, F3, F4, F5 = ("tableau_elec>osmoseur:elec", "reseau_elec>tableau_elec:elec", "tableau_elec>premousseur:elec",
                     "tableau_elec>formeuse:elec", "compresseur>premousseur:air")
COMPUTED_FLOW = "compresseur>fuites_air:air"
FALLBACK_HOUR = 132                                                 # le capteur de F1 se tait à partir de l'heure 132 (samedi 10 octobre, 12 h)


def h(n: int) -> dt.datetime:
    return H0 + dt.timedelta(hours=n)


def local(n: int) -> str:
    return h(n).astimezone(dt.timezone(dt.timedelta(hours=2))).isoformat()


def price(hour: int) -> float:
    """Tarif de l'électricité du contrat (HP lundi-vendredi 7-22 h, HC le reste), pour l'heure `hour` de la semaine de test."""
    t = h(hour) + dt.timedelta(hours=2)
    return 0.28 if t.weekday() < 5 and 7 <= t.hour < 22 else 0.19


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)                                      # la démo sert de décor : pas de sources, on écrit les nôtres
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    cfg = read_config(path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        for role in ("manager", "viewer", "ouvrier"):
            create_user(conn, email=f"src-{role}@example.test", password=PASSWORD, display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, cfg)
        conn.execute(
            """INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
               SELECT g, f.flow_id, 10, 0, 'simulated' FROM flow f, generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g
               WHERE f.active""", (h(0), h(HOURS - 1)))
        _seed_f1(conn)
        _seed_r(conn)
        conn.execute("INSERT INTO sensor (code, flow_id, protocol, status) SELECT 'cpt_raccourci', flow_id, 'modbus', 'planned' FROM flow WHERE code = %s", (F4,))
    return create_app(URL, auth=AuthSettings(enabled=True))


def _source(conn, code, flow, kind, priority, status="active", method=None, params=None, name=None, stale=3, origin="app", sensor=None) -> int:
    import json
    sensor_id = None
    if sensor:
        sensor_id = conn.execute("INSERT INTO sensor (code, flow_id, model, protocol, status) SELECT %s, flow_id, 'Compteur X', 'modbus', %s FROM flow WHERE code = %s "
                                 "RETURNING sensor_id", (code, sensor, flow)).fetchone()[0]
    return conn.execute(
        """INSERT INTO flow_source (code, flow_id, kind, name, sensor_id, method, params, priority, status, stale_after_hours, origin)
           SELECT %s, flow_id, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s FROM flow WHERE code = %s RETURNING source_id""",
        (code, kind, name, sensor_id, method, json.dumps(params or {}), priority, status, stale, origin, flow)).fetchone()[0]


def _values(conn, source_id, hours, quantity, quality=0, origin="sensor"):
    conn.execute(
        """INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin)
           SELECT %s, g, %s, %s, %s FROM generate_series(%s::timestamptz, %s::timestamptz, interval '1 hour') g""",
        (source_id, quantity, quality, origin, h(hours[0]), h(hours[-1])))


def _seed_f1(conn):
    """F1 : un capteur (valeurs 10, muet à partir de l'heure 132), une estimation à débit fixe (8, toute la semaine), un relevé manuel (9 sur le
    2e jour), un capteur planifié. La référence : le capteur jusqu'à l'heure 131, puis l'estimation ; un événement de bascule en cours."""
    cpt = _source(conn, "cpt_main", F1, "sensor", 1, name="Compteur principal", sensor="installed")
    est = _source(conn, "est_fixed", F1, "estimate", 2, method="fixed_rate", params={"quantity_per_hour": 8}, name="Débit fixe")
    man = _source(conn, "rel_manual", F1, "manual", 3, params={"distribute": "flat"}, name="Relevé")
    _source(conn, "cpt_future", F1, "sensor", 4, status="planned", name="Futur capteur", sensor="planned")
    _values(conn, cpt, range(0, FALLBACK_HOUR), 10)
    _values(conn, est, range(0, HOURS), 8, quality=1, origin="computed")
    _values(conn, man, range(24, 48), 9, quality=1, origin="manual")
    conn.execute("UPDATE measurement SET source_id = %s WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts < %s", (cpt, F1, h(FALLBACK_HOUR)))
    conn.execute("UPDATE measurement SET source_id = %s, quantity = 8, quality = 1, origin = 'computed' "
                 "WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts >= %s", (est, F1, h(FALLBACK_HOUR)))
    conn.execute("""INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail)
                    SELECT flow_id, %s, 'fallback', %s, NULL, '{"fallback_to": "est_fixed"}' FROM flow WHERE code = %s""", (cpt, h(FALLBACK_HOUR), F1))
    conn.execute("""INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail)
                    SELECT flow_id, %s, 'fallback', %s, %s, '{"fallback_to": "est_fixed"}' FROM flow WHERE code = %s""", (cpt, h(10), h(14), F1))


def _seed_r(conn):
    """R : sans source ; les heures 0 à 83 sont de qualité 1 (valeur estimée à la main : mesure directe estimée)."""
    conn.execute("UPDATE measurement SET quality = 1 WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts < %s", (R, h(84)))


def login(app, email, password):
    c = TestClient(app)
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def admin(app):
    with TestClient(app) as c:                                       # `with` : démarre le pool de connexions de l'application
        assert c.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        yield c


@pytest.fixture(scope="module")
def roles(app, admin):
    return {role: login(app, f"src-{role}@example.test", PASSWORD) for role in ("manager", "viewer", "ouvrier")}


class Spy:
    """Enveloppe le module de calcul (`flowmon.sources`) : note les appels de recalcul et les transmet au vrai module."""

    def __init__(self):
        self.calls = []

    def _real(self):
        import importlib
        return importlib.import_module("flowmon.sources")

    def refresh_all(self, conn, start, end, now=None, flow_codes=None):
        self.calls.append(("refresh_all", list(flow_codes or []), start, end))
        return self._real().refresh_all(conn, start, end, now=now, flow_codes=flow_codes)

    def refresh_manual(self, conn, source_code):
        self.calls.append(("refresh_manual", source_code))
        return self._real().refresh_manual(conn, source_code)

    def value_sources_config_errors(self, cfg):
        return self._real().value_sources_config_errors(cfg)

    def first_real_hour(self, conn):
        return self._real().first_real_hour(conn)


@pytest.fixture()
def spy(monkeypatch):
    s = Spy()
    monkeypatch.setattr(routes_sources, "_core", lambda: s)
    return s


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


JSON = {"Content-Type": "application/json"}                       # exigé par la protection CSRF sur POST / PUT / DELETE


def call(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json=body, headers=None if method == "GET" else JSON)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:500]}"
    return r.json() if r.content else None


def j(client, url, status=200):
    return call(client, "GET", url, None, status)


def by_code(items):
    return {x["code"]: x for x in items}


# =========================================================================== lecture d'un flux
def test_a_flow_with_three_sources_is_read_with_state_stats_and_events(admin):
    r = j(admin, f"/flows/{F1}/sources?{WEEK}")
    assert r["flow"] == {"code": F1, "name": r["flow"]["name"], "names": r["flow"]["names"], "resource": "elec", "unit": "kWh",
                         "from_entity": "tableau_elec", "to_entity": "osmoseur"}
    assert r["period"] == {"from": local(0), "to": local(HOURS)}
    assert [s["code"] for s in r["sources"]] == ["cpt_main", "est_fixed", "rel_manual", "cpt_future"]            # par priorité
    s = by_code(r["sources"])
    assert r["current_reference"] == "est_fixed"                                       # la dernière heure vient de l'estimation
    # états : le capteur est muet (plus de valeur depuis l'heure 131, événement en cours), l'estimation est ok, le relevé manuel n'a plus rien
    # de récent, le capteur planifié garde son statut
    assert (s["cpt_main"]["state"], s["est_fixed"]["state"], s["rel_manual"]["state"], s["cpt_future"]["state"]) == ("silent", "ok", "silent", "planned")
    assert s["cpt_main"]["stats"] == {"hours": 132, "total": 1320, "reference_hours": 132, "gap_pct": None, "last_ts": local(131)}
    assert s["est_fixed"]["stats"]["hours"] == 168 and s["est_fixed"]["stats"]["total"] == 1344
    assert s["est_fixed"]["stats"]["reference_hours"] == 36 and s["est_fixed"]["stats"]["last_ts"] == local(167)
    assert s["est_fixed"]["stats"]["gap_pct"] == pytest.approx(-20.0)                  # 8 contre 10 sur les 132 heures où le capteur est la référence
    assert s["rel_manual"]["stats"]["gap_pct"] == pytest.approx(-10.0) and s["rel_manual"]["stats"]["reference_hours"] == 0
    assert s["cpt_future"]["stats"] == {"hours": 0, "total": 0, "reference_hours": 0, "gap_pct": None, "last_ts": None}
    assert r["reference_shares"]["sensor"] == pytest.approx(1320 / 1608) and r["reference_shares"]["estimate"] == pytest.approx(288 / 1608)
    assert r["reference_shares"]["manual"] == 0
    assert (s["cpt_main"]["kind"], s["est_fixed"]["method"], s["est_fixed"]["params"], s["est_fixed"]["origin"]) == ("sensor", "fixed_rate", {"quantity_per_hour": 8}, "app")
    assert s["cpt_main"]["sensor"] == {"code": "cpt_main", "model": "Compteur X", "protocol": "modbus", "status": "installed", "connection": {},
                                         "nature": "index", "factor": 1.0, "rollover": None, "max_gap_minutes": 15}      # réglages de réception par défaut (NOTES_O.md §15.1)
    assert s["est_fixed"]["sensor"] is None and s["cpt_main"]["name"] == "Compteur principal" and s["cpt_main"]["stale_after_hours"] == 3
    assert s["cpt_main"]["valid_from"] is None and s["cpt_main"]["priority"] == 1
    assert [e["source_code"] for e in r["events"]] == ["cpt_main", "cpt_main"]                      # le plus récent d'abord
    open_event, closed = r["events"]
    assert open_event["ended_at"] is None and open_event["started_at"] == local(FALLBACK_HOUR) and open_event["hours"] == 36
    assert open_event["fallback_to"] == "est_fixed" and open_event["kind"] == "fallback" and open_event["flow_code"] == F1
    assert open_event["source_name"] == "Compteur principal"
    assert closed["started_at"] == local(10) and closed["ended_at"] == local(14) and closed["hours"] == 4


def test_state_depends_on_the_end_of_the_period(admin):
    """Une période qui s'arrête avant la panne : le capteur est « ok » (l'événement d'après n'existe pas encore)."""
    r = j(admin, f"/flows/{F1}/sources?from=2026-10-05&to=2026-10-08")
    s = by_code(r["sources"])
    assert s["cpt_main"]["state"] == "ok" and r["current_reference"] == "cpt_main"
    assert s["rel_manual"]["state"] == "silent"                                                      # plus de valeur depuis l'heure 47 (la fin est l'heure 72)
    assert r["reference_shares"] == {"sensor": 1.0, "estimate": 0.0, "manual": 0.0}
    assert [e["started_at"] for e in r["events"]] == [local(10)]                                      # seul l'événement terminé dans la période
    # un `to` au-delà des données ne rend pas muet un capteur qui n'a pas de retard : la fin de la période est ramenée à celle des données
    far = j(admin, f"/flows/{F1}/sources?from=2026-10-05&to=2026-10-20")
    assert by_code(far["sources"])["est_fixed"]["state"] == "ok"


def test_series_compare_the_reference_with_every_source(admin):
    r = j(admin, f"/flows/{F1}/sources/series?{WEEK}&granularity=hour")
    assert r["flow"] == {"code": F1, "unit": "kWh"} and r["granularity"] == "hour" and r["period"] == {"from": local(0), "to": local(HOURS)}
    assert len(r["reference"]) == 168 and r["reference"][0] == {"t": local(0), "v": 10, "hours": 1, "estimated": 0, "source": "cpt_main"}
    assert r["reference"][-1] == {"t": local(167), "v": 8, "hours": 1, "estimated": 1, "source": "est_fixed"}        # la source UTILISÉE, heure par heure
    s = {x["code"]: x["points"] for x in r["sources"]}
    assert list(s) == ["cpt_main", "est_fixed", "rel_manual", "cpt_future"]
    assert [len(s[c]) for c in s] == [132, 168, 24, 0] and s["rel_manual"][0] == {"t": local(24), "v": 9, "hours": 1, "estimated": 1}
    d = j(admin, f"/flows/{F1}/sources/series?{WEEK}&granularity=day")
    assert d["granularity"] == "day" and [p["t"] for p in d["reference"]] == [f"2026-10-{n:02d}" for n in range(5, 12)]
    assert [p["v"] for p in d["reference"]] == [240, 240, 240, 240, 240, 10 * 12 + 8 * 12, 192]               # somme par jour local ; le samedi bascule à midi
    assert [p["hours"] for p in d["reference"]] == [24] * 7
    assert [p["v"] for p in {x["code"]: x["points"] for x in d["sources"]}["est_fixed"]] == [192] * 7
    assert {x["code"]: x["points"] for x in d["sources"]}["rel_manual"] == [{"t": "2026-10-06", "v": 216, "hours": 24, "estimated": 24}]
    j(admin, f"/flows/{F1}/sources/series?{WEEK}&granularity=week", 422)
    j(admin, f"/flows/inconnu/sources/series?{WEEK}", 404)


def test_a_flow_without_source_answers_an_empty_list(admin):
    r = j(admin, f"/flows/{R}/sources?{WEEK}")
    assert r["sources"] == [] and r["events"] == [] and r["current_reference"] is None and r["reference_shares"] == {"sensor": 1.0, "estimate": 0.0, "manual": 0.0}
    assert j(admin, f"/flows/{R}/sources/series?{WEEK}")["sources"] == []
    assert j(admin, "/flows/inconnu/sources?" + WEEK, 404)["code"] == "unknown_flow"


def test_events_can_be_listed_open_or_all(admin):
    assert [e["started_at"] for e in j(admin, f"/sources/events?{WEEK}")] == [local(FALLBACK_HOUR), local(10)]
    opened = j(admin, f"/sources/events?open=true&{WEEK}")
    assert len(opened) == 1 and opened[0]["ended_at"] is None and opened[0]["flow_code"] == F1 and opened[0]["source_code"] == "cpt_main"
    assert [e["started_at"] for e in j(admin, "/sources/events?from=2026-10-05&to=2026-10-06")] == [local(10)]    # seul l'événement de la période
    assert j(admin, "/sources/events?from=2026-10-06&to=2026-10-09") == []


def test_reading_is_open_to_everyone_with_data_read_and_carries_no_euro(roles):
    for role, c in roles.items():
        for url in (f"/flows/{F1}/sources?{WEEK}", f"/flows/{F1}/sources/series?{WEEK}", f"/sources/events?{WEEK}", f"/coverage?{WEEK}"):
            r = c.get("/api/v1" + url)
            assert r.status_code == 200, (role, url)
            text = r.text
            assert "cost" not in text and "unit_price" not in text and "price" not in text, (role, url)


# =========================================================================== provenance dans les routes existantes
def edge(graph, code):
    return next(e for e in graph["edges"] if e["code"] == code)


def test_graph_hour_and_day_carry_the_provenance(admin):
    sensor_hour = edge(j(admin, "/graph?at=2026-10-06T10:00"), F1)
    assert sensor_hour["estimated_share"] == 0 and sensor_hour["source_kind"] == "sensor" and sensor_hour["quantity"] == 10
    est_hour = edge(j(admin, "/graph?at=2026-10-11T10:00"), F1)
    assert est_hour["estimated_share"] == 1 and est_hour["source_kind"] == "estimate" and est_hour["quantity"] == 8
    plain = edge(j(admin, "/graph?at=2026-10-06T10:00"), F4)
    assert plain["estimated_share"] == 0 and plain["source_kind"] is None                                  # flux sans source
    assert edge(j(admin, "/graph?at=2026-10-06T10:00"), R)["estimated_share"] == 1                          # qualité 1 sans source : estimé, type inconnu
    day_sensor = edge(j(admin, "/graph?at=2026-10-07T10:00&span=day"), F1)
    assert day_sensor["estimated_share"] == 0 and day_sensor["source_kind"] == "sensor" and day_sensor["quantity"] == 240
    day_est = edge(j(admin, "/graph?at=2026-10-11T10:00&span=day"), F1)
    assert day_est["estimated_share"] == 1 and day_est["source_kind"] == "estimate"
    mixed = edge(j(admin, "/graph?at=2026-10-10T10:00&span=day"), F1)                                      # 12 h de capteur puis 12 h d'estimation
    assert mixed["source_kind"] == "mixed" and mixed["estimated_share"] == pytest.approx(96 / 216) and mixed["quantity"] == pytest.approx(216)
    assert mixed["quality"] == 1                                                                           # champ existant inchangé
    zones = j(admin, "/graph?at=2026-10-06T10:00&level=zones")
    assert zones["edges"]                                                                                  # le niveau « zones » répond toujours


def test_entity_flows_and_series_carry_the_estimated_share(admin, roles):
    rows = {r["flow_code"]: r for r in j(admin, f"/entities/osmoseur/flows?{WEEK}")["rows"]}
    assert rows[F1]["estimated_share"] == pytest.approx(288 / 1608) and rows[F1]["total"] == pytest.approx(1608)
    assert all(r["estimated_share"] == 0 for c, r in rows.items() if c != F1)
    ouvrier = {r["flow_code"]: r for r in j(roles["ouvrier"], f"/entities/osmoseur/flows?{WEEK}")["rows"]}
    assert ouvrier[F1]["estimated_share"] == pytest.approx(288 / 1608) and "cost" not in ouvrier[F1]
    header = admin.get(f"/api/v1/entities/osmoseur/flows?{WEEK}&format=csv").text.lstrip("﻿").splitlines()[0]
    assert "estimated_share" not in header                                                                 # le CSV garde ses colonnes
    s = {x["flow_code"]: x for x in j(admin, f"/series?flows={F1},{F4}&{WEEK}&granularity=day")["series"]}
    assert s[F1]["estimated_share"] == pytest.approx(288 / 1608) and s[F4]["estimated_share"] == 0
    assert len(s[F1]["points"]) == 7 and s[F1]["points"][0] == {"t": "2026-10-05", "v": 240, "hours": 24}
    avg = j(admin, f"/series?flows={F1}&{WEEK}&agg=avg")["series"][0]
    assert avg["estimated_share"] == pytest.approx(288 / 1608)                                             # la part reste celle de la quantité, pas de la moyenne
    e = {x["flow_code"]: x for x in j(admin, f"/entities/osmoseur/series?{WEEK}&granularity=day")["series"]}
    assert e[F1]["estimated_share"] == pytest.approx(288 / 1608)
    cost = j(admin, f"/entities/osmoseur/series?{WEEK}&granularity=day&value=cost")["series"]
    assert [x["flow_code"] for x in cost] == [F1] and cost[0]["estimated_share"] == pytest.approx(288 / 1608)    # série en euros : part de la quantité
    assert j(roles["ouvrier"], f"/series?flows={F1}&{WEEK}")["series"][0]["estimated_share"] == pytest.approx(288 / 1608)


def test_costs_carry_the_share_of_the_amount_that_is_estimated(admin, roles):
    # R : heures 0 à 83 de qualité 1 (quantité 10 chacune) : la part est celle du MONTANT, pas des heures
    expected = sum(10 * price(n) for n in range(84)) / sum(10 * price(n) for n in range(HOURS))
    bill = j(admin, f"/costs/bill?{WEEK}&group_by=flow")
    rows = {r["flow"]: r for r in bill["rows"]}
    assert rows[R]["estimated_share"] == pytest.approx(expected) and 0.4 < expected < 0.6
    assert rows[R]["cost"] == pytest.approx(sum(10 * price(n) for n in range(HOURS)))
    assert all(r["estimated_share"] == 0 for f, r in rows.items() if f != R)
    amounts = {f: abs(r["cost"]) for f, r in rows.items() if r["cost"]}
    assert bill["meta"]["estimated_share"] == pytest.approx(sum(rows[f]["estimated_share"] * a for f, a in amounts.items()) / sum(amounts.values()))
    assert 0 < bill["meta"]["estimated_share"] < expected
    by_resource = j(admin, f"/costs/bill?{WEEK}")
    assert "estimated_share" in by_resource["rows"][0] and by_resource["meta"]["estimated_share"] == pytest.approx(bill["meta"]["estimated_share"])
    daily = j(admin, f"/costs/bill?{WEEK}&granularity=day&group_by=flow")["rows"]
    first = next(r for r in daily if r["flow"] == R and r["t"] == "2026-10-05")
    assert first["estimated_share"] == 1 and next(r for r in daily if r["flow"] == R and r["t"] == "2026-10-11")["estimated_share"] == 0
    # F1 (osmoseur) : 12 h de capteur à 10 puis 36 h de... l'estimation à 8 ; vue « consommation par équipement »
    est_cost = sum(8 * price(n) for n in range(FALLBACK_HOUR, HOURS))
    total = sum(10 * price(n) for n in range(FALLBACK_HOUR)) + est_cost
    entity = {(r["entity"], r["resource"]): r for r in j(admin, f"/costs/by-entity?{WEEK}")["rows"]}[("osmoseur", "elec")]
    assert entity["estimated_share"] == pytest.approx(est_cost / total) and entity["cost"] == pytest.approx(total)
    assert j(admin, f"/costs/by-entity?{WEEK}")["rows"][0]["estimated_share"] >= 0
    assert roles["ouvrier"].get(f"/api/v1/costs/bill?{WEEK}").status_code == 403                    # les routes de coûts gardent leurs droits
    assert roles["viewer"].get(f"/api/v1/costs/bill?{WEEK}").status_code == 200


def test_coverage_splits_the_reference_quantity_into_measured_and_estimated(admin, roles):
    cov = j(admin, f"/coverage?{WEEK}")
    assert cov["period"] == {"from": local(0), "to": local(HOURS)}
    elec = sql("""SELECT sum(m.quantity) AS q, sum(m.quantity) FILTER (WHERE m.quality = 1) AS est FROM measurement m JOIN flow f USING (flow_id)
                  WHERE f.resource_code = 'elec' AND f.active AND f.measurement_mode <> 'computed'""")[0]
    by = by_code([{**r, "code": r["resource"]} for r in cov["by_resource"]])
    assert by["elec"]["estimated_share"] == pytest.approx(elec["est"] / elec["q"]) and by["elec"]["measured_share"] == pytest.approx(1 - elec["est"] / elec["q"])
    assert elec["est"] == pytest.approx(840 + 288)                                                       # R : 84 h x 10 ; F1 : 36 h x 8
    assert by["elec"]["name"] and by["vapeur"]["estimated_share"] == 0 and by["vapeur"]["measured_share"] == 1
    assert cov["measured_share"] + cov["estimated_share"] == pytest.approx(1)
    assert cov["estimated_share"] == pytest.approx(sum(r["estimated_share"] for r in cov["by_resource"]) / len(cov["by_resource"]))
    empty = j(admin, "/coverage?from=2026-01-05&to=2026-01-06")
    assert empty["by_resource"] == [] and empty["measured_share"] == 0 and empty["estimated_share"] == 0
    assert roles["ouvrier"].get(f"/api/v1/coverage?{WEEK}").status_code == 200                           # lecture : data.read suffit


# =========================================================================== droits
def test_only_those_who_may_edit_the_configuration_can_write(roles):
    body = {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}}
    for role in ("viewer", "ouvrier"):
        c = roles[role]
        for method, url, payload in (("POST", f"/flows/{F5}/sources", body), ("PUT", "/sources/cpt_main", {"name": "x"}), ("DELETE", "/sources/cpt_main", None),
                                     ("PUT", f"/flows/{F1}/sources/order", {"codes": ["cpt_main"]}),
                                     ("POST", "/sources/rel_manual/readings", {"ts": "2026-10-06T08:00", "index_value": 1}),
                                     ("DELETE", "/sources/rel_manual/readings/1", None)):
            r = c.request(method, "/api/v1" + url, json=payload, headers=JSON)
            assert r.status_code == 403 and r.json()["code"] == "forbidden", (role, method, url)
    assert sql("SELECT count(*) AS n FROM flow_source")[0]["n"] == 4                                      # rien n'a bougé


# =========================================================================== écriture
def sources_of(flow):
    return sql("SELECT s.* FROM flow_source s JOIN flow f USING (flow_id) WHERE f.code = %s ORDER BY priority, source_id", (flow,))


def test_creating_an_estimate_recomputes_the_flow_and_its_dependents(admin, roles, spy):
    # F4 dépend de F3 : une estimation de F4 lit la référence de F3 (écrit en SQL, comme le ferait une source du fichier)
    with psycopg.connect(URL, autocommit=True) as conn:
        _source(conn, "est_f4_ratio", F4, "estimate", 1, method="flow_ratio", params={"flow": F3, "ratio": 2})
    body = {"code": "est_f3_fixe", "kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 5}, "name": "Débit fixe F3",
            "names": {"en": "Fixed rate", "fr": "Débit fixe"}}
    made = call(roles["manager"], "POST", f"/flows/{F3}/sources", body, 201)                  # le responsable (config.edit) peut écrire
    assert made["code"] == "est_f3_fixe" and made["kind"] == "estimate" and made["method"] == "fixed_rate" and made["params"] == {"quantity_per_hour": 5}
    assert made["origin"] == "app" and made["status"] == "active" and made["priority"] == 1 and made["stale_after_hours"] == 3
    assert made["name"] == "Débit fixe F3" and made["names"] == {"en": "Fixed rate", "fr": "Débit fixe"} and made["sensor"] is None
    assert set(made["stats"]) == {"hours", "total", "reference_hours", "gap_pct", "last_ts"}
    row = sources_of(F3)[0]
    assert row["created_by"] is not None and row["valid_from"] is None
    assert [c[0] for c in spy.calls] == ["refresh_all"] and spy.calls[0][1] == [F3]                  # `refresh_all` recalcule lui-même les flux qui en dépendent
    ratio = sql("SELECT count(*) AS n, min(v.quantity) AS lo, max(v.quantity) AS hi FROM flow_source_value v JOIN flow_source s USING (source_id) "
                "WHERE s.code = 'est_f4_ratio'")[0]
    assert ratio["n"] == HOURS and ratio["lo"] == ratio["hi"] == 20                                    # 2 x la référence de F3 (10), toute la plage
    assert spy.calls[0][2] == h(0) and spy.calls[0][3] == h(HOURS)                                    # toute la plage de données
    again = call(admin, "POST", f"/flows/{F3}/sources", {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 7}}, 201)
    assert again["priority"] == 2 and again["code"].startswith("est_")                              # code généré, ajoutée à la suite
    assert j(admin, f"/flows/{F3}/sources?{WEEK}")["sources"][0]["code"] == "est_f3_fixe"


def test_creating_an_estimate_fills_the_gaps_with_the_core_module(admin):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM measurement WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s) AND ts >= %s", (F5, h(144)))
    call(admin, "POST", f"/flows/{F5}/sources", {"code": "est_air_fixe", "kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 6}}, 201)
    rows = sql("""SELECT count(*) AS n, min(quantity) AS q, min(quality) AS quality FROM measurement m JOIN flow_source s USING (source_id)
                  WHERE s.code = 'est_air_fixe'""")[0]
    assert rows["n"] == 24 and rows["q"] == 6 and rows["quality"] == 1                                # les 24 heures manquantes, mesures directes intactes
    assert sql("SELECT count(*) AS n FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND source_id IS NULL", (F5,))[0]["n"] == 144


def test_creating_a_sensor_creates_its_hardware(admin, spy):
    made = call(admin, "POST", f"/flows/{F5}/sources", {"code": "cpt_air", "kind": "sensor", "priority": 1, "stale_after_hours": 6,
                                                        "sensor": {"protocol": "mqtt", "model": "Débitmètre", "connection": {"topic": "usine/air"}}}, 201)
    assert made["sensor"] == {"code": "cpt_air", "model": "Débitmètre", "protocol": "mqtt", "status": "installed", "connection": {"topic": "usine/air"},
                              "nature": "index", "factor": 1.0, "rollover": None, "max_gap_minutes": 15}
    assert made["kind"] == "sensor" and made["method"] is None and made["stale_after_hours"] == 6 and made["priority"] == 1
    hw = sql("SELECT s.flow_id = f.flow_id AS same_flow, s.status FROM sensor s JOIN flow f ON f.code = %s WHERE s.code = 'cpt_air'", (F5,))
    assert hw == [{"same_flow": True, "status": "installed"}]
    planned = call(admin, "POST", f"/flows/{F5}/sources", {"code": "cpt_air_futur", "kind": "sensor", "status": "planned", "sensor": {"protocol": "modbus"}}, 201)
    assert planned["state"] == "planned" and planned["sensor"]["status"] == "planned"
    simulated = call(admin, "POST", f"/flows/{F5}/sources", {"code": "cpt_air_sim", "kind": "sensor", "sensor": {"protocol": "simulated"}}, 201)
    assert simulated["sensor"]["status"] == "simulated" and simulated["status"] == "active"


def test_modifying_a_source_of_the_file_makes_it_an_app_source(admin, spy):
    with psycopg.connect(URL, autocommit=True) as conn:
        _source(conn, "est_du_fichier", F5, "estimate", 10, method="fixed_rate", params={"quantity_per_hour": 3}, origin="file", name="Du fichier")
    r = call(admin, "PUT", "/sources/est_du_fichier", {"name": "Modifiée", "params": {"quantity_per_hour": 4}, "valid_to": "2027-01-01", "priority": 9}, 200)
    assert r["origin"] == "app" and r["name"] == "Modifiée" and r["params"] == {"quantity_per_hour": 4} and r["priority"] == 9
    assert r["valid_to"] == "2027-01-01T00:00:00+01:00" and r["method"] == "fixed_rate" and r["stale_after_hours"] == 3     # inchangés
    assert spy.calls and spy.calls[-1][0] == "refresh_all"
    cleared = call(admin, "PUT", "/sources/est_du_fichier", {"valid_to": None, "name": None}, 200)
    assert cleared["valid_to"] is None and cleared["name"] is None and cleared["params"] == {"quantity_per_hour": 4}
    # statut d'un capteur : le matériel suit
    faulty = call(admin, "PUT", "/sources/cpt_air", {"status": "faulty"}, 200)
    assert faulty["state"] == "faulty" and faulty["sensor"]["status"] == "faulty"
    back = call(admin, "PUT", "/sources/cpt_air", {"sensor": {"status": "installed"}, "stale_after_hours": 2}, 200)
    assert back["status"] == "active" and back["sensor"]["status"] == "installed" and back["stale_after_hours"] == 2
    moved = call(admin, "PUT", "/sources/cpt_air", {"sensor": {"model": "Autre", "connection": {"topic": "x"}}}, 200)
    assert moved["sensor"]["model"] == "Autre" and moved["sensor"]["protocol"] == "mqtt" and moved["sensor"]["connection"] == {"topic": "x"}


def test_retiring_a_source_keeps_its_values_and_closes_its_event(admin, spy):
    call(admin, "DELETE", "/sources/cpt_main", None, 204)
    row = sql("SELECT status FROM flow_source WHERE code = 'cpt_main'")[0]
    assert row["status"] == "retired" and sql("SELECT count(*) AS n FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_main'")[0]["n"] == 132
    assert sql("SELECT status FROM sensor WHERE code = 'cpt_main'")[0]["status"] == "removed"
    assert sql("SELECT count(*) AS n FROM flow_source_event e JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_main' AND e.ended_at IS NULL")[0]["n"] == 0
    r = j(admin, f"/flows/{F1}/sources?{WEEK}")
    assert by_code(r["sources"])["cpt_main"]["state"] == "retired" and spy.calls[-1][0] == "refresh_all"
    n = len(spy.calls)
    call(admin, "DELETE", "/sources/cpt_main", None, 204)                                              # déjà retirée : sans effet
    assert len(spy.calls) == n
    call(admin, "DELETE", "/sources/inconnue", None, 404)


def test_order_assigns_priorities_one_to_n(admin, spy):
    live = [s["code"] for s in sources_of(F5) if s["status"] != "retired"]
    assert len(live) >= 4
    wanted = list(reversed(live))
    r = call(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": wanted}, 200)
    assert [s["code"] for s in r["sources"]] == wanted and [s["priority"] for s in r["sources"]] == list(range(1, len(wanted) + 1))
    assert spy.calls[-1][0] == "refresh_all" and F5 in spy.calls[-1][1]
    assert [s["code"] for s in sources_of(F5)] == wanted
    err = call(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": live[:-1]}, 422)                 # une source en service manque
    assert err["code"] == "source_invalid" and "manque" in err["errors"][0]
    assert call(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": live + ["cpt_main"]}, 422)["code"] == "source_invalid"     # une source d'un autre flux
    assert call(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": live + [live[0]]}, 422)["code"] == "source_invalid"        # un doublon
    call(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": []}, 422)
    call(admin, "PUT", "/flows/inconnu/sources/order", {"codes": ["a"]}, 404)
    assert [s["code"] for s in sources_of(F5)] == wanted                                                                         # les refus n'ont rien changé
    # F1 : la source retirée (cpt_main) n'a pas à être listée ; les autres sont renumérotées
    r = call(admin, "PUT", f"/flows/{F1}/sources/order", {"codes": ["rel_manual", "est_fixed", "cpt_future"]}, 200)
    live_f1 = [(s["code"], s["priority"]) for s in r["sources"] if s["state"] != "retired"]
    assert live_f1 == [("rel_manual", 1), ("est_fixed", 2), ("cpt_future", 3)]


def test_manual_readings_are_entered_listed_and_deleted(admin, spy):
    first = call(admin, "POST", "/sources/rel_manual/readings", {"ts": "2026-10-05T08:00", "index_value": 1000.5}, 201)
    assert first["ts"] == "2026-10-05T08:00:00+02:00" and first["index_value"] == 1000.5 and isinstance(first["id"], int)
    second = call(admin, "POST", "/sources/rel_manual/readings", {"ts": "2026-10-08", "index_value": 1100}, 201)
    assert second["ts"] == "2026-10-08T00:00:00+02:00"
    assert [r["id"] for r in j(admin, "/sources/rel_manual/readings")] == [second["id"], first["id"]]       # le plus récent d'abord
    assert [c[0] for c in spy.calls] == ["refresh_manual", "refresh_all", "refresh_manual", "refresh_all"] and spy.calls[0][1] == "rel_manual"
    assert spy.calls[1][1] == [F1]
    dup = call(admin, "POST", "/sources/rel_manual/readings", {"ts": "2026-10-05T08:00", "index_value": 5}, 422)
    assert dup["code"] == "reading_exists"
    call(admin, "POST", "/sources/rel_manual/readings", {"ts": "2026-10-09", "index_value": -1}, 422)                              # index négatif
    call(admin, "POST", "/sources/rel_manual/readings", {"ts": "pas une date", "index_value": 1}, 422)
    call(admin, "POST", "/sources/rel_manual/readings", {"ts": "2026-10-09", "index_value": 1, "autre": 1}, 422)
    call(admin, "DELETE", f"/sources/rel_manual/readings/{first['id']}", None, 204)
    assert [r["id"] for r in j(admin, "/sources/rel_manual/readings")] == [second["id"]]
    call(admin, "DELETE", f"/sources/rel_manual/readings/{first['id']}", None, 404)
    call(admin, "DELETE", "/sources/rel_manual/readings/99999", None, 404)
    call(admin, "POST", "/sources/inconnue/readings", {"ts": "2026-10-09", "index_value": 1}, 404)
    call(admin, "GET", "/sources/inconnue/readings", None, 404)
    # seule une source manuelle a des relevés
    for method, url, body in (("GET", "/sources/est_fixed/readings", None), ("POST", "/sources/est_fixed/readings", {"ts": "2026-10-09", "index_value": 1}),
                              ("DELETE", f"/sources/est_fixed/readings/{second['id']}", None)):
        r = call(admin, method, url, body, 422)
        assert r["code"] == "not_manual"


def test_manual_source_creation_then_readings_through_the_api(admin, spy):
    made = call(admin, "POST", f"/flows/{F4}/sources", {"code": "rel_formeuse", "kind": "manual", "params": {"distribute": "flat"}}, 201)
    assert made["kind"] == "manual" and made["method"] is None and made["params"] == {"distribute": "flat"}
    assert spy.calls[-2][0] == "refresh_manual" and spy.calls[-2][1] == "rel_formeuse"
    assert j(admin, "/sources/rel_formeuse/readings") == []


# =========================================================================== erreurs
def test_unknown_flow_and_source_answer_404(admin):
    body = {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}}
    assert call(admin, "POST", "/flows/inconnu/sources", body, 404)["code"] == "unknown_flow"
    assert call(admin, "PUT", "/sources/inconnue", {"name": "x"}, 404)["code"] == "unknown_source"
    assert call(admin, "GET", "/flows/inconnu/sources", None, 404)["code"] == "unknown_flow"


def invalid(admin, method, url, body):
    r = call(admin, method, url, body, 422)
    assert r["code"] == "source_invalid" and r["errors"], r
    return " | ".join(r["errors"])


def test_invalid_bodies_are_refused_with_the_list_of_errors(admin):
    n = len(sources_of(F5))
    post = lambda body: invalid(admin, "POST", f"/flows/{F5}/sources", body)
    assert "méthode" in post({"kind": "estimate"})
    assert "méthode" in post({"kind": "estimate", "method": "magie", "params": {}})
    assert "quantity_per_hour" in post({"kind": "estimate", "method": "fixed_rate", "params": {}})
    assert "quantity_per_hour" in post({"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": -1}})
    assert "inconnu" in post({"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1, "bidule": 2}})
    assert "schedule" in post({"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1, "schedule": [{"days": [8], "from": 0, "to": 24}]}})
    assert "flow" in post({"kind": "estimate", "method": "flow_ratio", "params": {"flow": "inconnu", "ratio": 1}})
    assert "AUTRE flux" in post({"kind": "estimate", "method": "flow_ratio", "params": {"flow": F5, "ratio": 1}})            # son propre flux
    assert "running_flow" in post({"kind": "estimate", "method": "nominal_power", "params": {"power_per_hour": 5}})
    assert "load" in post({"kind": "estimate", "method": "nominal_power", "params": {"power_per_hour": 5, "running_flow": F3, "load": 2}})
    assert "24 poids" in post({"kind": "estimate", "method": "hourly_profile", "params": {"weekday": [1], "weekend": [1], "total_per_day": 5}})
    assert "protocol" in post({"kind": "sensor"})
    assert "protocole" in post({"kind": "sensor", "sensor": {"protocol": "telepathie"}})
    assert "kind" in post({"kind": "inconnu"})
    assert "`status`" in post({"kind": "manual", "status": "dormant"})
    assert "`names`" in post({"kind": "manual", "names": {"de": "Zähler"}})
    assert "`valid_from`" in post({"kind": "manual", "valid_from": "2026-12-01", "valid_to": "2026-11-01"})
    assert "`valid_from`" in post({"kind": "manual", "valid_from": "hier"})
    assert "code invalide" in post({"kind": "manual", "code": "avec espace"})
    assert "en double" in post({"kind": "manual", "code": "cpt_main"})                                                    # code d'une source existante
    assert "capteur" in post({"kind": "manual", "code": "cpt_raccourci"})                                           # code d'un capteur du raccourci `sensor:`
    assert "sensor" in post({"kind": "manual", "sensor": {"protocol": "modbus"}})
    assert "mode: computed" in invalid(admin, "POST", f"/flows/{COMPUTED_FLOW}/sources", {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}})
    assert "anchor" in post({"kind": "estimate", "method": "hourly_profile", "params": {"weekday": [1] * 24, "weekend": [1] * 24, "anchor": "rel_manual"}})
    r = admin.post("/api/v1/flows/" + F5 + "/sources", json={"kind": "manual", "bidule": 1})                                   # champ inconnu : 422 de validation
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert admin.post("/api/v1/flows/" + F5 + "/sources", json={}).status_code == 422                                      # `kind` obligatoire
    assert len(sources_of(F5)) == n                                                                                         # aucune source créée par ces refus


def test_a_circular_dependency_between_estimates_is_refused(admin):
    # F4 lit déjà F3 (est_f4_ratio) : une estimation de F3 qui lirait F4 ferait une boucle
    assert "cycle" in invalid(admin, "POST", f"/flows/{F3}/sources", {"kind": "estimate", "method": "flow_ratio", "params": {"flow": F4, "ratio": 1}})
    assert "cycle" in invalid(admin, "POST", f"/flows/{F3}/sources", {"kind": "estimate", "method": "nominal_power", "params": {"power_per_hour": 1, "running_flow": F4}})
    ok = call(admin, "POST", f"/flows/{F5}/sources", {"code": "est_air_ratio", "kind": "estimate", "method": "flow_ratio", "params": {"flow": F3, "ratio": 1}}, 201)
    assert ok["params"]["flow"] == F3


def test_anchor_must_be_a_manual_source_of_the_same_flow(admin):
    profile = {"weekday": [1] * 24, "weekend": [1] * 24}
    assert "anchor" in invalid(admin, "POST", f"/flows/{F4}/sources", {"kind": "estimate", "method": "hourly_profile", "params": {**profile, "anchor": "cpt_air"}})
    ok = call(admin, "POST", f"/flows/{F4}/sources", {"kind": "estimate", "method": "hourly_profile", "params": {**profile, "anchor": "rel_formeuse"}}, 201)
    assert ok["params"]["anchor"] == "rel_formeuse"


def test_modification_rules(admin):
    assert "ne se change pas" in invalid(admin, "PUT", "/sources/est_du_fichier", {"kind": "manual"})
    assert "ne se change pas" in invalid(admin, "PUT", "/sources/est_du_fichier", {"code": "autre"})
    assert "quantity_per_hour" in invalid(admin, "PUT", "/sources/est_du_fichier", {"params": {}})
    assert "en double" not in invalid(admin, "PUT", "/sources/est_du_fichier", {"params": {}})                         # son propre code n'est pas un doublon
    assert "sensor" in invalid(admin, "PUT", "/sources/est_du_fichier", {"sensor": {"protocol": "mqtt"}})
    assert "contredisent" in invalid(admin, "PUT", "/sources/cpt_air", {"status": "planned", "sensor": {"status": "installed"}})
    call(admin, "PUT", "/sources/cpt_air", {"priority": 0}, 422)
    assert sql("SELECT params FROM flow_source WHERE code = 'est_du_fichier'")[0]["params"] == {"quantity_per_hour": 4}       # le refus n'a rien changé


# =========================================================================== dérive (NOTES_H.md §11.1)
FD = "chaudiere>formeuse:vapeur"                                    # flux sans source avant ces tests


@pytest.fixture()
def clock(admin):
    """Horloge de l'application réglée juste après les données (dernière heure de données = h(167)) : la fenêtre de dérive = les 24 dernières heures."""
    app_state = admin.app.state
    before = app_state.clock
    app_state.clock = lambda: h(HOURS) + dt.timedelta(minutes=10)
    yield
    app_state.clock = before


def test_the_drift_tolerance_is_part_of_the_source_and_a_drift_event_carries_its_figures(admin, clock):
    call(admin, "POST", f"/flows/{FD}/sources", {"code": "cpt_drift", "kind": "sensor", "priority": 1, "sensor": {"protocol": "modbus"}}, 201)
    with psycopg.connect(URL, autocommit=True) as conn:
        _values(conn, sql("SELECT source_id FROM flow_source WHERE code = 'cpt_drift'")[0]["source_id"], range(HOURS - 24, HOURS), 20)
    made = call(admin, "POST", f"/flows/{FD}/sources", {"code": "est_drift", "kind": "estimate", "method": "fixed_rate", "priority": 2,
                                                        "params": {"quantity_per_hour": 10}, "drift_tolerance_pct": 30}, 201)
    assert made["drift_tolerance_pct"] == 30
    sensor_row = by_code(j(admin, f"/flows/{FD}/sources?{WEEK}")["sources"])["cpt_drift"]
    assert sensor_row["drift_tolerance_pct"] is None                                       # absent = défaut (15 %), jamais une valeur inventée
    r = j(admin, f"/flows/{FD}/sources?{WEEK}")
    (event,) = [e for e in r["events"] if e["kind"] == "drift"]
    assert (event["source_code"], event["against"], event["gap_pct"], event["tolerance_pct"]) == ("est_drift", "cpt_drift", -50.0, 30)
    assert event["ended_at"] is None and event["started_at"] == local(HOURS - 1) and event["flow_code"] == FD and event["fallback_to"] is None
    opened = [e for e in j(admin, f"/sources/events?open=true&{WEEK}") if e["flow_code"] == FD]
    assert [e["id"] for e in opened] == [event["id"]]
    other = j(admin, f"/sources/events?{WEEK}")                                             # les événements de bascule ont les nouveaux champs à null
    fallback = next(e for e in other if e["kind"] == "fallback")
    assert fallback["against"] is None and fallback["gap_pct"] is None and fallback["tolerance_pct"] is None
    assert sql("SELECT drift_tolerance_pct FROM flow_source WHERE code = 'est_drift'")[0]["drift_tolerance_pct"] == 30


def test_changing_the_tolerance_recomputes_the_drift_and_zero_disables_the_check(admin, clock):
    off = call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": 0}, 200)
    assert off["drift_tolerance_pct"] == 0
    events = [e for e in j(admin, f"/flows/{FD}/sources?{WEEK}")["events"] if e["kind"] == "drift"]
    assert len(events) == 1 and events[0]["ended_at"] == local(HOURS)                       # fermée : plus de contrôle pour cette source
    wide = call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": 60}, 200)
    assert wide["drift_tolerance_pct"] == 60
    assert [e for e in j(admin, f"/flows/{FD}/sources?{WEEK}")["events"] if e["kind"] == "drift" and e["ended_at"] is None] == []       # -50 % < 60 %
    back = call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": None}, 200)      # null : retour au défaut (15 %)
    assert back["drift_tolerance_pct"] is None
    still = [e for e in j(admin, f"/flows/{FD}/sources?{WEEK}")["events"] if e["kind"] == "drift" and e["ended_at"] is None]
    assert len(still) == 1 and still[0]["tolerance_pct"] == 15
    untouched = call(admin, "PUT", "/sources/est_drift", {"name": "Sans toucher à la tolérance"}, 200)
    assert untouched["drift_tolerance_pct"] is None
    call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": 25}, 200)
    assert call(admin, "PUT", "/sources/est_drift", {"name": "Encore"}, 200)["drift_tolerance_pct"] == 25         # champ absent = inchangé
    assert call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": 12.5}, 200)["drift_tolerance_pct"] == 12.5   # un nombre décimal de 1 à 100 est accepté
    call(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": 25}, 200)


def test_an_invalid_tolerance_is_refused_everywhere(admin):
    for bad in (-1, 0.5, 101, 100.1):
        assert "drift_tolerance_pct" in invalid(admin, "PUT", "/sources/est_drift", {"drift_tolerance_pct": bad}), bad
        assert "drift_tolerance_pct" in invalid(admin, "POST", f"/flows/{FD}/sources",
                                                {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}, "drift_tolerance_pct": bad}), bad
    for bad in ("15", True, [15], {"v": 1}):                                                  # pas un nombre : refus de forme
        r = admin.put("/api/v1/sources/est_drift", json={"drift_tolerance_pct": bad})
        assert r.status_code == 422 and r.json()["code"] == "validation_error", bad
    assert sql("SELECT drift_tolerance_pct FROM flow_source WHERE code = 'est_drift'")[0]["drift_tolerance_pct"] == 25         # aucun refus n'a rien changé
    assert len(sources_of(FD)) == 2


def test_the_tolerance_can_be_edited_by_config_editors_only(roles):
    assert roles["manager"].put("/api/v1/sources/est_drift", json={"drift_tolerance_pct": 20}).status_code == 200
    assert roles["viewer"].put("/api/v1/sources/est_drift", json={"drift_tolerance_pct": 20}).status_code == 403
    assert roles["ouvrier"].post(f"/api/v1/flows/{FD}/sources", json={"kind": "manual", "drift_tolerance_pct": 20}).status_code == 403
    assert roles["viewer"].get(f"/api/v1/flows/{FD}/sources?{WEEK}").json()["sources"][1]["drift_tolerance_pct"] == 20


# =========================================================================== non-régressions du kit de test (vague 6, lot A)
FR = "chaudiere>premousseur:vapeur"                                 # flux sans source avant ces tests
FN = "osmoseur>egout:eau_sale"                                      # idem


def _open_fallbacks(flow):
    return sql("""SELECT s.code AS source, e.started_at, e.detail FROM flow_source_event e JOIN flow f USING (flow_id) JOIN flow_source s USING (source_id)
                  WHERE f.code = %s AND e.kind = 'fallback' AND e.ended_at IS NULL""", (flow,))


def test_retiring_the_relay_source_closes_the_fallback_of_the_silent_sensor(admin):
    """T1.2 : retirer la source de relais d'un flux ne laisse pas ouverte la bascule du capteur muet (ni une bascule qui nomme la source retirée)."""
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM measurement WHERE flow_id = (SELECT flow_id FROM flow WHERE code = %s)", (FR,))
        cpt = _source(conn, "cpt_relais", FR, "sensor", 1, name="Capteur muet", sensor="installed")
        _values(conn, cpt, range(0, 100), 10)                                                          # muet à partir de l'heure 100
    call(admin, "POST", f"/flows/{FR}/sources", {"code": "est_relais", "kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 7}}, 201)
    opened = _open_fallbacks(FR)
    assert [(e["source"], e["detail"]["fallback_to"], e["started_at"]) for e in opened] == [("cpt_relais", "est_relais", h(100))]
    silent = by_code(j(admin, f"/flows/{FR}/sources?{WEEK}")["sources"])["cpt_relais"]
    assert (silent["state"], silent["relayed"]) == ("silent", True)
    # deux relais : retirer le premier, la bascule continue mais nomme le suivant (jamais une source retirée)
    call(admin, "POST", f"/flows/{FR}/sources", {"code": "est_relais_2", "kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 5}}, 201)
    call(admin, "DELETE", "/sources/est_relais", None, 204)
    assert [(e["source"], e["detail"]["fallback_to"]) for e in _open_fallbacks(FR)] == [("cpt_relais", "est_relais_2")]
    # plus aucun relais : rien ne remplace le capteur, la bascule ne reste pas ouverte
    call(admin, "DELETE", "/sources/est_relais_2", None, 204)
    assert _open_fallbacks(FR) == []
    assert sql("""SELECT count(*) AS n FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.ts >= %s""", (FR, h(100)))[0]["n"] == 0
    silent = by_code(j(admin, f"/flows/{FR}/sources?{WEEK}")["sources"])["cpt_relais"]
    assert (silent["state"], silent["relayed"]) == ("silent", False)                                 # muet, et personne ne prend le relais


def test_a_sensor_that_never_received_anything_is_never_said_silent_or_relayed(admin):
    """T1.5 : un capteur en service qui n'a jamais rien reçu, sans relais, est « never » (comme /sensors), pas « silent »."""
    with psycopg.connect(URL, autocommit=True) as conn:
        _source(conn, "cpt_jamais", FN, "sensor", 1, name="Jamais reçu", sensor="installed")
    s = by_code(j(admin, f"/flows/{FN}/sources?{WEEK}")["sources"])["cpt_jamais"]
    assert (s["state"], s["relayed"], s["stats"]["last_ts"]) == ("never", False, None)


def test_graph_edges_say_whether_the_value_is_simulated(admin):
    """T2 : le graphe dit si la valeur est réellement simulée (le libellé « démo » n'apparaît que dans ce cas)."""
    assert edge(j(admin, "/graph?at=2026-10-06T10:00"), COMPUTED_FLOW)["simulated"] is True          # mesures de la démo (origin simulated)
    assert edge(j(admin, "/graph?at=2026-10-06T10:00&span=day"), COMPUTED_FLOW)["simulated"] is True
    assert edge(j(admin, "/graph?at=2026-10-11T10:00"), F1)["simulated"] is False                     # estimation calculée
    assert edge(j(admin, "/graph?at=2026-10-11T10:00"), FR)["simulated"] is False                     # pas de valeur


def test_a_source_name_is_unique_among_the_sources_of_its_flow_only(admin):
    """T3 (sources) : un seul nom en texte simple ; 409 `name_taken` s'il est déjà porté par une autre source non retirée du MÊME flux."""
    body = {"kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}, "name": "  jamais REÇU ", "names": None}
    r = admin.post(f"/api/v1/flows/{FN}/sources", json=body)
    assert r.status_code == 409 and r.json()["code"] == "name_taken"
    made = call(admin, "POST", f"/flows/{FR}/sources", body, 201)                     # même nom sur un autre flux : accepté
    assert made["name"] == "jamais REÇU" and made["names"] is None
    kept = call(admin, "PUT", "/sources/cpt_jamais", {"name": "Jamais reçu", "names": None, "stale_after_hours": 4}, 200)   # son propre nom
    assert kept["name"] == "Jamais reçu" and kept["names"] is None
    with psycopg.connect(URL, autocommit=True) as conn:
        _source(conn, "est_autre_fn", FN, "estimate", 5, method="fixed_rate", params={"quantity_per_hour": 1}, name="Autre")
    r = admin.put("/api/v1/sources/est_autre_fn", json={"name": "jamais reçu"})
    assert r.status_code == 409 and r.json()["code"] == "name_taken"
    assert sql("SELECT name FROM flow_source WHERE code = 'est_autre_fn'")[0]["name"] == "Autre"
