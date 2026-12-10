"""Tests de l'API sur une VRAIE base PostgreSQL de test.

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : le test VIDE la base visée (le nom doit finir par `_test`).
Exemple : TEST_DATABASE_URL=postgresql://flowmon:flowmon@localhost:5432/flowmon_test pytest tests/test_api.py
(créer la base : CREATE DATABASE flowmon_test, puis y appliquer db/schema.sql).
Les routes sont appelées avec une session d'administrateur (voir la fixture `client`) ; l'accès sans session est testé
dans test_auth_api.py.
"""
import datetime as dt
import os
import re
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402
from flowmon.simulator import (generate, generate_prices, load_sim_config, refresh_daily_aggregate,  # noqa: E402
                               write_measurements, write_prices)
from flowmon.tank_sim import advance_tanks  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TZ_START = dt.datetime(2026, 10, 11, 22, tzinfo=dt.timezone.utc)      # lundi 12 octobre 00:00 local
TZ_END = dt.datetime(2026, 10, 25, 23, tzinfo=dt.timezone.utc)        # lundi 26 octobre 00:00 local (heure d'hiver : 25 h le dimanche 25)
WEEK = "from=2026-10-19&to=2026-10-26"
TABLES = ("storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load app_session app_user")
TEST_ADMIN = ("api-tests@example.test", "api-tests-password")       # compte admin créé par la fixture : les routes de données exigent une session


@pytest.fixture(scope="module")
def client():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    cfg = read_config(ROOT / "config" / "usine_demo.yaml")
    sim = load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)                                   # base de test créée avant une migration : on la rattrape
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=TEST_ADMIN[0], password=TEST_ADMIN[1], display_name="API tests", role="admin", status="active")
        with conn.transaction():
            apply_config(conn, cfg)
        ts, series = generate(cfg, sim, TZ_START, TZ_END)
        write_measurements(conn, ts, series)
        write_prices(conn, ts, generate_prices(cfg, sim, TZ_START, TZ_END)[1])
        with conn.transaction():
            advance_tanks(conn, cfg, sim)                        # niveau de la citerne et pleins détectés (à chiffrer)
        refresh_daily_aggregate(conn)
    # Authentification ACTIVE (explicite, quelle que soit FLOWMON_AUTH du shell) : toutes les routes ci-dessous sont
    # appelées avec le cookie de session d'un admin, comme le fera l'interface.
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True))) as c:
        login = c.post("/api/v1/auth/login", json={"email": TEST_ADMIN[0], "password": TEST_ADMIN[1]})
        assert login.status_code == 200, login.text
        yield c


def get(client, url, status=200):
    r = client.get("/api/v1" + url)
    assert r.status_code == status, f"{url} -> {r.status_code} {r.text[:300]}"
    return r


def j(client, url, status=200):
    return get(client, url, status).json()


# --------------------------------------------------------------------- socle
def test_health_and_site(client):
    assert j(client, "/health")["status"] == "ok"
    site = j(client, "/site")
    assert site["counts"] == {"entities": 24, "flows": 37, "zones": 6, "resources": 13}
    assert site["measurements"]["current_hour"] == "2026-10-25T23:00:00+01:00"
    assert site["measurements"]["end_exclusive"] == "2026-10-26T00:00:00+01:00"
    assert site["prices"][0]["series"] == "spot_be"


def test_tree_contains_every_entity_once_in_its_zone(client):
    tree = j(client, "/tree")
    leaves, path = [], {}

    def walk(node, trail):
        for child in node.get("children", []):
            if child["type"] == "entity":
                leaves.append(child["code"])
                path[child["code"]] = trail + [node["code"]]
            else:
                walk(child, trail + [node["code"]])
    walk(tree, [])
    assert len(leaves) == 24 and len(set(leaves)) == 24
    assert path["compresseur"][-2:] == ["usine", "utilites"] or path["compresseur"][-1] == "utilites"
    assert path["formeuse"][-1] == "production"

    def icons(node):
        for child in node.get("children", []):
            yield from ([(child["code"], child["icon"])] if child["type"] == "entity" else icons(child))
    assert dict(icons(tree))["chaudiere"] == "flame"


def test_entities_filters_and_detail(client):
    assert "kind" not in j(client, "/entities/premousseur") and "attributes" not in j(client, "/entities/premousseur")
    assert "formeuse" in {e["code"] for e in j(client, "/entities?zone=production")}
    assert "formeuse" in {e["code"] for e in j(client, "/entities?zone=usine")}            # sous-zones incluses
    prem = j(client, "/entities/premousseur")
    assert {f["resource_code"] for f in prem["inputs"]} == {"vapeur", "elec", "air", "polystyrene"}
    assert [f["resource_code"] for f in prem["outputs"] if not f["is_loss"]] == ["polystyrene_preexpanse"]
    assert prem["conversions"][0]["nominal_ratio"] == 0.99
    j(client, "/entities/fantome", 404)
    j(client, "/entities?zone=nulle", 404)


# --------------------------------------------------------------------- vue d'usine
def test_graph_default_is_last_complete_hour_with_all_flows(client):
    g = j(client, "/graph")
    assert g["at"] == "2026-10-25T23:00:00+01:00" and len(g["nodes"]) == 24 and len(g["edges"]) == 37
    assert all(e["quantity"] is not None for e in g["edges"])
    silo = next(n for n in g["nodes"] if n["code"] == "silo_pse")
    assert silo["storage"][0]["capacity"] == 8000 and silo["storage"][0]["measured"] is False
    tank = next(n for n in g["nodes"] if n["code"] == "citerne_mazout")           # niveau relevé par le capteur de la citerne
    assert tank["storage"][0]["measured"] is True and tank["storage"][0]["capacity"] == 10000
    assert 0 < tank["storage"][0]["level"] < 10000
    assert {r["code"] for r in g["resources"]} >= {"elec", "vapeur", "polystyrene_preexpanse"}


def test_live_hour_is_not_stuck_on_the_last_refill_when_the_tank_delivery_has_a_computed_measurement(client):
    """Régression (vu en ligne) : le flux de livraison de la citerne n'a de mesure (déduite) qu'aux heures de plein ; il ne doit pas
    empêcher « l'instant présent » d'être la dernière heure mesurée."""
    from psycopg.rows import dict_row
    from flowmon.api.routes_core import latest_complete_hour
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        end = conn.execute("SELECT max(ts) AS ts FROM measurement WHERE origin <> 'computed'").fetchone()["ts"]
        flow = conn.execute("SELECT flow_id FROM flow WHERE code = 'fournisseur_mazout>citerne_mazout:mazout'").fetchone()["flow_id"]
        early = end - dt.timedelta(hours=5)                                      # un plein dans les 48 dernières heures
        had = conn.execute("SELECT 1 FROM measurement WHERE flow_id = %s AND ts = %s", (flow, early)).fetchone()
        conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES (%s, %s, 1000, 'computed')
                        ON CONFLICT (flow_id, ts) DO NOTHING""", (early, flow))
        try:
            assert latest_complete_hour(conn) == end
        finally:
            if not had:
                conn.execute("DELETE FROM measurement WHERE flow_id = %s AND ts = %s", (flow, early))


def test_present_hour_follows_the_clock_when_data_is_current(client, monkeypatch):
    """Données actuelles : « l'instant présent » est la dernière heure terminée de l'horloge, même si des flux n'y ont pas de valeur
    (capteur muet, saisie par jour pas encore faite) ; données anciennes : on garde la dernière heure complète."""
    from psycopg.rows import dict_row
    from flowmon.api import routes_core
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        end = conn.execute("SELECT max(ts) AS ts FROM measurement WHERE origin <> 'computed'").fetchone()["ts"]
        old = routes_core.latest_complete_hour(conn)
        for delay, expected in ((dt.timedelta(hours=3, minutes=10), end + dt.timedelta(hours=2)),    # 2 h sans données : l'horloge
                                (dt.timedelta(hours=1, minutes=5), end)):                            # à jour
            monkeypatch.setattr(routes_core, "utc_now", lambda d=delay: end + d)
            assert routes_core.latest_complete_hour(conn) == expected
        monkeypatch.setattr(routes_core, "utc_now", lambda: end + dt.timedelta(days=3))              # données anciennes
        assert routes_core.latest_complete_hour(conn) == old
    monkeypatch.setattr(routes_core, "utc_now", lambda: end + dt.timedelta(hours=1, minutes=5))
    m = j(client, "/site")["measurements"]
    assert m["fresh"] is True
    monkeypatch.setattr(routes_core, "utc_now", lambda: end + dt.timedelta(hours=3, minutes=10))
    assert j(client, "/site")["measurements"]["fresh"] is False


def test_graph_values_only_the_resources_marked_for_euros(client):
    g = j(client, "/graph?at=2026-10-21T10:00")          # mardi 10 h : heures pleines
    assert g["currency"] == "EUR"
    res = {r["code"]: r for r in g["resources"]}
    assert res["elec"]["valuation"] == "tariff" and res["elec"]["icon"] == "zap" and res["mazout"]["valuation"] == "tariff"
    for e in g["edges"]:
        if e["resource"] == "elec" or e["code"] in ("citerne_mazout>chaudiere:mazout", "silo_pse_brut>premousseur:polystyrene",
                                "premousseur>dechets_matiere:polystyrene", "stock_sel>adoucisseur:sel"):      # un stock livré est valorisé à sa sortie ; les billes ont un prix de contrat (rebuts compris)
            assert e["unit_price"] is not None and e["cost"] is not None
        else:
            assert e["unit_price"] is None and e["cost"] is None
    grid = next(e for e in g["edges"] if e["code"] == "reseau_elec>tableau_elec:elec")
    assert grid["price_period"] == "HP" and grid["unit_price"] == pytest.approx(0.28)
    assert grid["cost"] == pytest.approx(grid["quantity"] * 0.28)
    solar = next(e for e in g["edges"] if e["code"] == "panneau_solaire>tableau_elec:elec")
    assert solar["cost"] == pytest.approx(0)
    zones = j(client, "/graph?at=2026-10-21T10:00&level=zones")
    assert any(e["resource"] == "elec" and e["cost"] is not None for e in zones["edges"])


def test_resources_expose_icon_and_valuation(client):
    rows = j(client, "/resources")
    assert all(r["icon"] for r in rows)
    assert {r["code"] for r in rows if r["valuation"]} == {"elec", "mazout", "polystyrene", "sel"}


def test_graph_gain_of_solar_is_avoided_purchase_plus_injection_revenue(client):
    sunny = None
    for day in range(19, 26):                                   # une heure où le solaire injecte un surplus
        g = j(client, f"/graph?at=2026-10-{day}T13:00")
        if next(e for e in g["edges"] if e["code"] == "injection_pv")["quantity"] > 0:
            sunny = g
            break
    assert sunny is not None
    edges = {e["code"]: e for e in sunny["edges"]}
    inj, auto = edges["injection_pv"], edges["panneau_solaire>tableau_elec:elec"]
    grid = edges["reseau_elec>tableau_elec:elec"]
    assert inj["cost"] < 0 and inj["gain"] == pytest.approx(-inj["cost"])                 # revenu de l'injection
    assert auto["gain"] == pytest.approx(auto["quantity"] * grid["unit_price"]) and auto["gain"] > 0  # achat évité
    assert grid["gain"] is None                                                            # un fournisseur (le réseau) achète : pas de plus-value
    assert all(e["gain"] is None for e in sunny["edges"] if e["resource"] != "elec" or e["from_entity"] == "tableau_elec")


def test_graph_at_matches_series_value(client):
    g = j(client, "/graph?at=2026-10-21T10:00")
    edge = next(e for e in g["edges"] if e["code"] == "chaudiere>formeuse:vapeur")
    s = j(client, "/series?flows=chaudiere>formeuse:vapeur&from=2026-10-21T10:00&to=2026-10-21T11:00".replace(">", "%3E"))
    assert s["series"][0]["points"][0]["v"] == pytest.approx(edge["quantity"])
    assert edge["quantity"] > 100


def test_graph_day_is_the_sum_of_the_hours_of_the_day(client):
    day = j(client, "/graph?at=2026-10-21T10:00&span=day")
    assert day["span"] == "day" and day["at"] == "2026-10-21T00:00:00+02:00" and day["to"] == "2026-10-22T00:00:00+02:00" and day["hours"] == 24
    hourly = [j(client, f"/graph?at=2026-10-21T{h:02d}:00") for h in range(24)]
    assert len(day["edges"]) == len(hourly[0]["edges"]) == 37
    for e in day["edges"]:
        rows = [next(x for x in g["edges"] if x["code"] == e["code"]) for g in hourly]
        assert e["quantity"] == pytest.approx(sum(x["quantity"] or 0 for x in rows))
        if e["cost"] is None:
            assert all(x["cost"] is None for x in rows)
        else:
            assert e["cost"] == pytest.approx(sum(x["cost"] or 0 for x in rows))
            assert e["price_period"] is None                                       # la plage change dans la journée
            if e["quantity"] > 0:                                                  # prix moyen pondéré par les quantités
                assert e["unit_price"] == pytest.approx(sum((x["quantity"] or 0) * x["unit_price"] for x in rows) / e["quantity"])
        if e["gain"] is not None:
            assert e["gain"] == pytest.approx(sum(x["gain"] or 0 for x in rows))
    assert j(client, "/graph?at=2026-10-21T23:00&span=day")["edges"] == day["edges"]    # n'importe quelle heure du jour donne la même journée


def test_graph_day_of_the_clock_change_has_25_hours_and_zones_level_works(client):
    day = j(client, "/graph?at=2026-10-25T12:00&span=day")
    assert day["hours"] == 25 and day["to"] == "2026-10-26T00:00:00+01:00"
    zones = j(client, "/graph?at=2026-10-25T12:00&span=day&level=zones")
    assert zones["span"] == "day" and zones["edges"] and all(e["from_zone"] != e["to_zone"] for e in zones["edges"])
    j(client, "/graph?span=week", 422)


def test_graph_day_in_progress_stops_at_the_last_complete_hour(client, monkeypatch):
    from flowmon.api import routes_graph
    monkeypatch.setattr(routes_graph, "latest_complete_hour", lambda conn: dt.datetime(2026, 10, 21, 9, tzinfo=dt.timezone.utc))   # 11 h locales
    now = j(client, "/graph?at=2026-10-21T10:00&span=day")
    assert now["hours"] == 12 and now["to"] == "2026-10-21T12:00:00+02:00"
    full = j(client, "/graph?at=2026-10-20T10:00&span=day")                    # la veille est complète
    assert full["hours"] == 24
    code = "chaudiere>formeuse:vapeur"
    expected = sum(next(e for e in j(client, f"/graph?at=2026-10-21T{h:02d}:00")["edges"] if e["code"] == code)["quantity"] for h in range(12))
    assert next(e for e in now["edges"] if e["code"] == code)["quantity"] == pytest.approx(expected)


def test_series_in_euros_match_the_graph_and_only_cover_valued_resources(client):
    s = j(client, "/series?resource=elec,eau_douce&from=2026-10-21&to=2026-10-22&granularity=day&value=cost")
    assert s["meta"]["value"] == "cost" and s["meta"]["currency"] == "EUR"
    assert {x["resource"] for x in s["series"]} == {"elec"}                    # l'eau n'a pas de prix : pas de série
    day = j(client, "/graph?at=2026-10-21T10:00&span=day")
    for x in s["series"]:
        edge = next(e for e in day["edges"] if e["code"] == x["flow_code"])
        assert x["points"][0]["v"] == pytest.approx(edge["cost"] or 0) and x["points"][0]["hours"] == 24
    hourly = j(client, "/series?flows=reseau_elec>tableau_elec:elec&from=2026-10-21T10:00&to=2026-10-21T12:00&value=cost".replace(">", "%3E"))
    grid = [e for e in j(client, "/graph?at=2026-10-21T11:00")["edges"] if e["code"] == "reseau_elec>tableau_elec:elec"][0]
    assert hourly["series"][0]["points"][1]["v"] == pytest.approx(grid["cost"])
    q = j(client, "/series?resource=elec&from=2026-10-21&to=2026-10-22&granularity=day")
    assert q["meta"]["value"] == "quantity" and "currency" not in q["meta"]
    j(client, "/series?value=price", 422)


def test_entity_series_in_euros_and_csv_uses_the_currency(client):
    s = j(client, "/entities/chaudiere/series?from=2026-10-19&to=2026-10-26&granularity=day&value=cost")
    assert {x["resource"] for x in s["series"]} <= {"elec", "mazout"} and s["series"]
    assert all(len(x["points"]) == 7 for x in s["series"])
    lines = get(client, "/series?resource=elec&from=2026-10-21&to=2026-10-22&granularity=day&value=cost&format=csv").content.decode("utf-8-sig").splitlines()
    assert lines[0] == "t;flow_code;resource;unit;is_loss;value;hours" and all(line.split(";")[3] == "EUR" for line in lines[1:])


def test_ouvrier_cannot_ask_for_euros_in_series_but_gets_the_day_without_euros(client):
    ouvrier = _browser_as(client, "ouvrier")
    for url in ("/series?resource=elec&from=2026-10-21&to=2026-10-22&value=cost", "/entities/chaudiere/series?from=2026-10-21&to=2026-10-22&value=cost"):
        r = ouvrier.get("/api/v1" + url)
        assert r.status_code == 403 and r.json()["code"] == "forbidden", url
        assert ouvrier.get("/api/v1" + url.replace("value=cost", "value=quantity")).status_code == 200
    day = j(ouvrier, "/graph?at=2026-10-21T10:00&span=day")
    assert day["span"] == "day" and any(e["quantity"] for e in day["edges"])
    assert not (_all_keys(day) & {"cost", "unit_price", "price_period", "gain"})


def test_graph_zone_level_only_has_flows_between_zones(client):
    g = j(client, "/graph?level=zones&at=2026-10-21T10:00")
    assert g["edges"] and all(e["from_zone"] != e["to_zone"] for e in g["edges"])
    vapeur = next(e for e in g["edges"] if e["resource"] == "vapeur")
    assert (vapeur["from_zone"], vapeur["to_zone"]) == ("utilites", "production")
    j(client, "/graph?level=x", 422)


def test_graph_hours_lists_each_hour_once(client):
    rows = j(client, "/graph/hours?from=2026-10-25&to=2026-10-26")["rows"]
    assert len(rows) == 25 and all(r["flows"] == 34 for r in rows)                         # 25 h : passage à l'heure d'hiver


# --------------------------------------------------------------------- détail machine
def test_balance_of_a_distribution_board_is_closed(client):
    b = j(client, f"/entities/tableau_elec/balance?{WEEK}")
    elec = next(r for r in b["by_resource"] if r["resource"] == "elec")
    assert elec["absorbed"] == pytest.approx(0, abs=0.01) and elec["in"] > 1000


def test_balance_of_the_premousseur(client):
    b = j(client, f"/entities/premousseur/balance?{WEEK}")
    assert b["hours"] == 169
    eff = b["efficiency"][0]
    assert eff["actual_ratio"] == pytest.approx(0.985, abs=0.002) and 0.99 < eff["ratio_vs_nominal"] < 1
    costs = {c["resource"]: c for c in b["input_costs"]}
    assert costs["polystyrene"]["cost"] == pytest.approx(costs["polystyrene"]["quantity"] * 1.65)
    assert costs["air"]["cost"] is None and costs["air"]["uncosted"] == 169                # pas de tarif interne
    j(client, "/entities/fantome/balance", 404)


def test_entity_flows_agree_with_balance_and_costs(client):
    """/entities/{code}/flows : mêmes totaux que le bilan, entrées/sorties/pertes bien classées, euros comme /costs/by-entity."""
    f = j(client, f"/entities/chaudiere/flows?{WEEK}")
    assert f["entity"]["code"] == "chaudiere" and f["entity"]["names"]["fr"] == "Chaudière" and f["hours"] == 169
    assert "scenario" not in f and f["period"]["from"].startswith("2026-10-19T00:00:00")
    rows = f["rows"]
    assert {(r["direction"], r["resource"], r["is_loss"]) for r in rows} == {
        ("in", "mazout", False), ("in", "eau_osmosee", False), ("in", "elec", False), ("out", "vapeur", False), ("out", "chaleur", True)}
    assert all(r["hours"] == 169 for r in rows)
    bal = j(client, f"/entities/chaudiere/balance?{WEEK}")
    mine: dict = {}
    for r in rows:                                                  # la vapeur sort vers deux machines : on additionne par ressource
        mine[(r["direction"], r["resource"])] = mine.get((r["direction"], r["resource"]), 0) + r["total"]
    for line in bal["inputs"]:
        assert mine[("in", line["resource"])] == pytest.approx(line["total"])
    for line in bal["outputs"] + bal["losses"]:
        assert mine[("out", line["resource"])] == pytest.approx(line["total"])
    # euros : électricité et mazout (ressources valorisées par tarif), égaux au coût de ce que la machine consomme
    assert {r["resource"] for r in rows if r["cost"] is not None} == {"elec", "mazout"}
    by_entity = {(r["entity"], r["resource"]): r for r in j(client, f"/costs/by-entity?{WEEK}")["rows"]}
    elec = next(r for r in rows if r["resource"] == "elec")
    assert elec["cost"] == pytest.approx(by_entity[("chaudiere", "elec")]["cost"])
    assert elec["unit_price_avg"] == pytest.approx(elec["cost"] / elec["total"])         # prix moyen pondéré = coût / quantité
    assert elec["uncosted_hours"] == 0
    # les noms traduits accompagnent chaque extrémité
    steam = next(r for r in rows if r["resource"] == "vapeur")
    assert steam["from_names"]["it"] == "Caldaia" and steam["to_name"] == "Moulding machine"


def test_entity_flows_of_a_distribution_board_are_closed_and_injection_is_a_revenue(client):
    rows = j(client, f"/entities/tableau_elec/flows?{WEEK}")["rows"]
    assert sum(r["total"] for r in rows if r["direction"] == "in") == pytest.approx(sum(r["total"] for r in rows if r["direction"] == "out"))
    solar = next(r for r in rows if r["from_entity"] == "panneau_solaire")
    assert solar["cost"] == 0 and solar["unit_price_avg"] == 0                              # le solaire entre à 0 €
    grid = j(client, f"/entities/reseau_elec/flows?{WEEK}")["rows"]                         # une source reste interrogeable
    injection = next(r for r in grid if r["direction"] == "in")
    assert injection["flow_code"] == "injection_pv" and injection["cost"] < 0 and injection["unit_price_avg"] > 0
    assert [r["direction"] for r in grid] == ["in", "out"]


def test_entity_flows_stopped_factory_and_empty_period_are_not_errors(client):
    sunday = j(client, "/entities/expedition/flows?from=2026-10-18&to=2026-10-19")["rows"]   # dimanche : usine fermée
    assert sunday and sunday[0]["total"] == 0 and sunday[0]["hours"] == 24
    assert j(client, "/entities/chaudiere/flows?from=2025-01-01&to=2025-01-08")["rows"] == []
    j(client, "/entities/fantome/flows", 404)
    j(client, f"/entities/chaudiere/flows?from=2026-10-26&to=2026-10-19", 422)
    j(client, f"/entities/chaudiere/flows?{WEEK}&format=xml", 422)


def test_entity_flows_csv(client):
    r = get(client, f"/entities/premousseur/flows?{WEEK}&format=csv")
    assert 'filename="premousseur_flux.csv"' in r.headers["content-disposition"]
    lines = r.content.decode("utf-8-sig").splitlines()
    assert lines[0] == ("flow_code;direction;from_entity;from_name;to_entity;to_name;resource;unit;is_loss;total;hours;cost;"
                        "unit_price_avg;uncosted_hours")
    assert len(lines) == 1 + len(j(client, f"/entities/premousseur/flows?{WEEK}")["rows"])
    assert "names" not in lines[0]


def test_daily_series_handles_the_25_hour_day(client):
    s = j(client, "/entities/premousseur/series?from=2026-10-22&to=2026-10-26&granularity=day&direction=in")
    assert s["series"] and all(p["hours"] in (24, 25) for x in s["series"] for p in x["points"])
    last = s["series"][0]["points"][-1]
    assert last["t"] == "2026-10-25" and last["hours"] == 25


def test_storage_level_returns_to_baseline_each_day(client):
    rows = j(client, "/storage/silo_pse/level?from=2026-10-19&to=2026-10-26&granularity=day")["rows"]
    assert len(rows) == 7
    assert all(r["level_min"] >= 0 and r["level_max"] <= 8000 for r in rows)
    assert all(abs(r["level"] - 4000) < 0.1 for r in rows)               # départ fixe : la moitié de la capacité
    assert max(r["level_max"] for r in rows) > 3300                                       # le silo se remplit dans la journée
    j(client, "/storage/formeuse/level", 422)


# --------------------------------------------------------------------- analyses
def test_series_selection_by_entity_zone_resource(client):
    a = j(client, f"/series?entity=formeuse&direction=in&{WEEK}&granularity=day")
    assert {s["resource"] for s in a["series"]} == {"elec", "vapeur", "air", "eau_douce", "polystyrene_preexpanse"}
    assert all(len(s["points"]) == 7 for s in a["series"])
    z = j(client, f"/series?zone=production&resource=elec&{WEEK}&granularity=day")
    assert {s["flow_code"] for s in z["series"]} == {"tableau_elec>formeuse:elec", "tableau_elec>premousseur:elec"}
    avg = j(client, f"/series?flows=tableau_elec>formeuse:elec&{WEEK}&granularity=day&agg=avg".replace(">", "%3E"))
    assert all(p["v"] < 60 for p in avg["series"][0]["points"])                            # moyenne par heure, pas un cumul
    j(client, "/series?granularity=minute", 422)
    j(client, "/series?from=2026-10-10&to=2026-10-05", 422)
    j(client, "/series?direction=up&entity=formeuse", 422)


def test_csv_export(client):
    r = get(client, f"/series?entity=compresseur&direction=out&{WEEK}&granularity=day&format=csv")
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    lines = r.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0] == "t;flow_code;resource;unit;is_loss;value;hours" and len(lines) > 10


def test_totals_and_weekly_stats_agree(client):
    flow = "tableau_elec%3Eformeuse:elec"
    total = j(client, f"/totals?flows={flow}&{WEEK}")["rows"][0]
    assert total["hours"] == 169
    week = j(client, f"/stats/periods?period=week&flows={flow}&{WEEK}")["rows"]
    assert len(week) == 1 and week[0]["period_start"] == "2026-10-19"
    assert week[0]["total"] == pytest.approx(total["total"])
    by_entity = j(client, f"/totals?group_by=entity&resource=elec&{WEEK}")["rows"]
    board = {(r["direction"]): r["total"] for r in by_entity if r["entity"] == "tableau_elec"}
    assert board["in"] == pytest.approx(board["out"], rel=1e-6)
    j(client, "/totals?group_by=zone", 422)


def test_compare_two_weeks(client):
    r = j(client, "/compare?a_from=2026-10-12&a_to=2026-10-19&b_from=2026-10-19&b_to=2026-10-26&flows=compresseur>fuites_air:air".replace(">", "%3E"))
    row = r["rows"][0]
    assert row["hours_a"] == 168 and row["hours_b"] == 169
    assert row["delta_avg_hourly"] == pytest.approx(row["avg_hourly_b"] - row["avg_hourly_a"])
    j(client, "/compare?a_from=2026-10-12&a_to=2026-10-11&b_from=2026-10-19&b_to=2026-10-26", 422)


def test_sankey_and_losses(client):
    s = j(client, f"/sankey?resource=elec&{WEEK}")
    assert s["links"] and all(l["value"] > 0 for l in s["links"])
    assert {n["code"] for n in s["nodes"]} >= {"reseau_elec", "tableau_elec", "formeuse"}
    air = j(client, f"/sankey?resource=air&include_losses=false&{WEEK}")["links"]
    assert not any(l["is_loss"] for l in air)
    j(client, f"/sankey?{WEEK}", 422)
    j(client, f"/sankey?resource=plasma&{WEEK}", 404)
    loss = j(client, f"/losses?{WEEK}")["rows"]
    assert [r["total"] for r in loss] == sorted((r["total"] for r in loss), reverse=True)
    assert "compresseur>fuites_air:air" in {r["flow_code"] for r in loss}


def test_efficiency_per_day(client):
    rows = j(client, f"/efficiency?entity=compresseur&{WEEK}")["rows"]
    assert len(rows) == 7
    running = [r for r in rows if r["useful_output_quantity"] > 0]
    assert len(running) == 6 and all(0.3 < r["ratio_vs_nominal"] < 1 for r in running)      # le dimanche : fuites seules, aucune sortie utile


# --------------------------------------------------------------------- coûts et tarifs
def test_effective_tariff_hp_hc(client):
    flow = "reseau_elec%3Etableau_elec:elec"
    hp = j(client, f"/tariffs/effective?flow={flow}&at=2026-10-19T10:00")["tariff"]
    hc = j(client, f"/tariffs/effective?flow={flow}&at=2026-10-25T12:00")["tariff"]
    assert (hp["period_name"], float(hp["unit_price"])) == ("HP", 0.28) and (hc["period_name"], float(hc["unit_price"])) == ("HC", 0.19)
    j(client, "/tariffs/effective?flow=inconnu", 404)


def test_bill(client):
    actual = j(client, f"/costs/bill?{WEEK}")
    by_res = {r["resource"]: r for r in actual["rows"]}
    assert by_res["elec"]["cost"] > 0
    assert "mazout" not in by_res                                  # le mazout s'achète à la livraison (16 octobre), pas cette semaine-là
    assert actual["meta"]["net_total"] == pytest.approx(sum(r["cost"] for r in actual["rows"] if r["cost"] is not None))
    assert "scenario" not in actual["meta"]
    j(client, f"/costs/compare?{WEEK}", 404)                       # la comparaison de contrats n'existe plus
    j(client, "/costs/scenarios", 404)


def test_bill_by_day_sums_to_total_and_injection_is_a_revenue(client):
    daily = j(client, f"/costs/bill?{WEEK}&granularity=day&group_by=flow")["rows"]
    total = j(client, f"/costs/bill?{WEEK}&group_by=flow")["rows"]
    assert sum(r["cost"] for r in daily if r["cost"] is not None) == pytest.approx(sum(r["cost"] for r in total if r["cost"] is not None))
    injection = [r for r in total if r["flow"] == "injection_pv"][0]
    assert injection["cost"] < 0


def test_cost_by_entity_and_tariff_listing(client):
    rows = j(client, f"/costs/by-entity?{WEEK}")["rows"]
    assert {r["entity"] for r in rows} >= {"formeuse", "premousseur", "compresseur"}
    t = j(client, "/tariffs")["tariffs"]
    rhythms = {x["code"]: (x["rhythm"], x["origin"]) for x in t}
    assert rhythms["elec_2026"] == ("schedule", "file") and rhythms["polystyrene_2026"] == ("fixed", "file")
    assert len(next(x for x in t if x["code"] == "elec_2026")["periods"]) == 4


def test_prices(client):
    daily = j(client, "/prices?from=2026-10-19&to=2026-10-26&granularity=day")["rows"]
    assert len(daily) == 7 and all(r["price_min"] <= r["price"] <= r["price_max"] for r in daily)
    j(client, "/prices?series=zzz", 404)


# --------------------------------------------------------------------- configuration et qualité
def test_config_and_sensors(client):
    c = j(client, "/config?full=true")
    assert c["site"]["code"] == "usine_demo" and len(c["sha256"]) == 64 and c["content"]
    assert len(j(client, "/config/loads")) == 1
    sensors = j(client, "/sensors")
    assert len(sensors) >= 3 and all(s["last_ts"] for s in sensors)       # le matériel des `sources:` de la démo s'ajoute aux capteurs du raccourci `sensor:`


def test_data_quality_detects_a_gap_then_is_restored(client):
    with psycopg.connect(URL, autocommit=True) as conn:
        flow_id = conn.execute("SELECT flow_id FROM flow WHERE code = 'compresseur>fuites_air:air'").fetchone()[0]
        saved = conn.execute("SELECT ts, flow_id, quantity, quality, origin FROM measurement WHERE flow_id = %s "
                             "AND ts >= '2026-10-21T10:00+02' AND ts < '2026-10-21T13:00+02'", (flow_id,)).fetchall()
        assert len(saved) == 3
        conn.execute("DELETE FROM measurement WHERE flow_id = %s AND ts >= '2026-10-21T10:00+02' AND ts < '2026-10-21T13:00+02'", (flow_id,))
        try:
            q = j(client, f"/data-quality?{WEEK}")
            row = next(r for r in q["rows"] if r["flow_code"] == "compresseur>fuites_air:air")
            assert row["missing"] == 3 and row["gaps"][0]["missing_hours"] == 3 and row["gaps"][0]["from"].startswith("2026-10-21T10:00")
            other = next(r for r in q["rows"] if r["flow_code"] == "chaudiere>formeuse:vapeur")
            assert other["missing"] == 0 and other["completeness"] == 1.0
        finally:
            conn.cursor().executemany("INSERT INTO measurement (ts, flow_id, quantity, quality, origin) VALUES (%s, %s, %s, %s, %s)", saved)
    assert next(r for r in j(client, f"/data-quality?{WEEK}")["rows"] if r["flow_code"] == "compresseur>fuites_air:air")["missing"] == 0


# --------------------------------------------------------------------- noms traduits (names)
LANGS = {"en", "fr", "it"}


def test_site_and_resources_carry_names_and_name_stays_english(client):
    site = j(client, "/site")
    assert site["name"] == "Usine démo (fictive)" and site["names"] is None          # le nom du site est un texte unique, non traduit (NOTES_N.md §6)
    res = {r["code"]: r for r in j(client, "/resources")}
    assert len(res) == 13 and all(set(r["names"]) == LANGS for r in res.values())
    assert res["mazout"]["name"] == "Heating oil" and res["mazout"]["names"] == {
        "en": "Heating oil", "fr": "Mazout", "it": "Olio combustibile"}
    zones = {z["code"]: z for z in j(client, "/zones")}
    assert zones["utilites"]["names"]["it"] == "Servizi ausiliari" and zones["utilites"]["name"] == "Utilities"


def test_tree_nodes_carry_names(client):
    tree = j(client, "/tree")
    assert tree["name"] == "Usine démo (fictive)" and tree["names"] is None
    seen = []

    def walk(node):
        seen.append(node)
        for c in node.get("children", []):
            walk(c)
    walk(tree)
    assert len(seen) == 1 + 6 + 24 and all(set(n["names"]) == LANGS for n in seen[1:])      # tout sauf la racine : le nom du site n'est pas traduit
    chaudiere = next(n for n in seen if n["code"] == "chaudiere")
    assert chaudiere["name"] == "Boiler" and chaudiere["names"]["it"] == "Caldaia"


def test_graph_nodes_edges_resources_and_zones_carry_names(client):
    g = j(client, "/graph")
    assert all(set(r["names"]) == LANGS for r in g["resources"]) and all(set(z["names"]) == LANGS for z in g["zones"])
    assert all(set(n["names"]) == LANGS for n in g["nodes"])
    formeuse = next(n for n in g["nodes"] if n["code"] == "formeuse")
    assert formeuse["name"] == "Moulding machine" and formeuse["names"] == {
        "en": "Moulding machine", "fr": "Formeuse", "it": "Stampatrice"}
    # les flux de la démo n'ont pas de nom, mais 20 ont une description traduite
    assert all(e["names"] is None and e["name"] is None for e in g["edges"])
    described = [e for e in g["edges"] if e["descriptions"]]
    assert len(described) == 20 and all(set(e["descriptions"]) == LANGS for e in described)
    retour = next(e for e in g["edges"] if e["code"] == "formeuse>radiateur:eau_douce")
    assert retour["description"] == "Return" and retour["descriptions"]["it"] == "Ritorno"
    assert next(e for e in g["edges"] if e["code"] == "tableau_elec>formeuse:elec")["descriptions"] is None
    # niveau « zones » : les zones ont aussi leurs noms
    zl = j(client, "/graph?level=zones")
    assert all(set(n["names"]) == LANGS for n in zl["nodes"])


def test_entities_balance_series_and_other_routes_carry_names(client):
    ents = j(client, "/entities")
    assert all(set(e["names"]) == LANGS for e in ents)
    prem = j(client, "/entities/premousseur")
    assert prem["names"]["en"] == "Pre-expander" and prem["names"]["it"] == "Preespansore"
    assert prem["zone_names"]["fr"] == "Production"
    vap = next(f for f in prem["inputs"] if f["resource_code"] == "vapeur")
    assert vap["from_names"]["it"] == "Caldaia" and vap["to_names"]["en"] == "Pre-expander"
    assert vap["resource_names"]["fr"] == "Vapeur" and vap["names"] is None
    bal = j(client, f"/entities/chaudiere/balance?{WEEK}")
    assert bal["entity"]["name"] == "Boiler" and bal["entity"]["names"]["fr"] == "Chaudière"
    series = j(client, f"/series?resource=elec&{WEEK}&granularity=day")["series"]
    assert series and all("flow_names" in s and s["flow_names"] is None for s in series)
    sk = j(client, f"/sankey?resource=elec&{WEEK}")
    assert sk["meta"]["resource"]["names"]["it"] == "Elettricità"
    assert all(set(n["names"]) == LANGS for n in sk["nodes"])
    loss = j(client, f"/losses?{WEEK}")["rows"]
    assert all(set(r["from_names"]) == LANGS for r in loss)
    by_entity = j(client, f"/costs/by-entity?{WEEK}")["rows"]
    assert by_entity and all(set(r["entity_names"]) == LANGS for r in by_entity)
    assert j(client, "/config")["site"]["names"] is None and j(client, "/config")["site"]["name"] == "Usine démo (fictive)"


def test_csv_exports_keep_their_stable_english_columns(client):
    head = get(client, f"/series?resource=elec&{WEEK}&granularity=day&format=csv").content.decode("utf-8-sig").splitlines()[0]
    assert head == "t;flow_code;resource;unit;is_loss;value;hours"
    assert "names" not in get(client, f"/losses?{WEEK}&format=csv").text.splitlines()[0]


def test_plain_text_names_give_null_names_and_reloading_is_idempotent(client):
    """Un texte simple dans le YAML -> `names` nul et `name` = ce texte ; revenir au dictionnaire remet les traductions."""
    import yaml
    from flowmon.config import normalize, validate
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    next(r for r in raw["resources"] if r["code"] == "mazout")["name"] = "Mazout (texte simple)"
    next(e for e in raw["entities"] if e["code"] == "chaudiere")["name"] = {"fr": "Chaudière seule"}
    next(f for f in raw["flows"] if f.get("code") == "injection_pv")["name"] = {"it": "Nome", "fr": "Nom"}
    cfg = normalize(raw)
    assert validate(cfg)[0] == []
    cfg["_sha256"] = "0" * 64
    with psycopg.connect(URL, autocommit=True) as conn:
        with conn.transaction():
            apply_config(conn, cfg)
    try:
        res = {r["code"]: r for r in j(client, "/resources")}
        assert res["mazout"]["name"] == "Mazout (texte simple)" and res["mazout"]["names"] is None
        chaudiere = next(n for n in j(client, "/graph")["nodes"] if n["code"] == "chaudiere")
        assert chaudiere["name"] == "Chaudière seule" and chaudiere["names"] == {"fr": "Chaudière seule"}   # une seule langue fournie
        flow = next(e for e in j(client, "/graph")["edges"] if e["name"] == "Nom")                         # sans anglais : fr avant it
        assert flow["names"] == {"fr": "Nom", "it": "Nome"}
    finally:
        original = read_config(ROOT / "config" / "usine_demo.yaml")
        with psycopg.connect(URL, autocommit=True) as conn:
            with conn.transaction():
                apply_config(conn, original)
                conn.execute("DELETE FROM config_load WHERE sha256 = %s", ("0" * 64,))
    assert next(r for r in j(client, "/resources") if r["code"] == "mazout")["names"]["en"] == "Heating oil"
    assert next(e for e in j(client, "/graph")["edges"] if e["code"] == "injection_pv")["name"] is None


def test_migration_003_adds_the_columns_to_an_existing_database(client):
    """Une base créée avant la migration 003 reçoit les colonnes sans perdre de données ; rejouer la migration ne change rien."""
    from flowmon.loader import apply_migrations
    cols = "site resource zone entity flow".split()
    with psycopg.connect(URL, autocommit=True) as conn:
        for table in cols:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN name_i18n")
        conn.execute("ALTER TABLE flow DROP COLUMN description_i18n")
        try:
            assert "003_i18n_names.sql" in apply_migrations(conn)
            apply_migrations(conn)                                   # idempotente
        finally:
            apply_migrations(conn)
            apply_config(conn, read_config(ROOT / "config" / "usine_demo.yaml"))   # remet les traductions effacées par le DROP
        found = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'name_i18n' AND table_schema = 'public'")}
        assert found - {"flow_source"} == set(cols)                # `flow_source` (migration 014) a aussi un `name_i18n`
        assert conn.execute("SELECT count(*) FROM information_schema.columns WHERE table_name = 'flow' "
                            "AND column_name = 'description_i18n'").fetchone()[0] == 1
    assert next(r for r in j(client, "/resources") if r["code"] == "mazout")["names"]["it"] == "Olio combustibile"


# --------------------------------------------------------------------- droit « coûts » (l'ouvrier ne voit aucun euro)
def _browser_as(client, role):
    """Un autre navigateur connecté avec un compte du rôle donné (le client du module est celui de l'admin)."""
    email = f"{role}-costs@example.test"
    with psycopg.connect(URL, autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM app_user WHERE email = %s", (email,)).fetchone() is None:      # le client du module sert à plusieurs tests
            create_user(conn, email=email, password="costs-password-1", display_name=role, role=role, status="active")
    c = TestClient(client.app)
    assert c.post("/api/v1/auth/login", json={"email": email, "password": "costs-password-1"}).status_code == 200
    return c


COST_ROUTES = ["/costs/bill?from=2026-10-19&to=2026-10-26", "/costs/by-entity?from=2026-10-19&to=2026-10-26",
               "/tariffs", "/tariffs/effective?flow=reseau_elec>tableau_elec:elec&at=2026-10-19T10:00", "/prices"]


def _all_keys(node, out=None):
    out = set() if out is None else out
    if isinstance(node, dict):
        for k, v in node.items():
            out.add(k)
            _all_keys(v, out)
    elif isinstance(node, list):
        for v in node:
            _all_keys(v, out)
    return out


def test_ouvrier_has_no_access_to_costs_but_viewer_and_manager_do(client):
    ouvrier = _browser_as(client, "ouvrier")
    for url in COST_ROUTES:
        r = ouvrier.get("/api/v1" + url)
        assert r.status_code == 403 and r.json()["code"] == "forbidden", url
    for role in ("viewer", "manager"):
        other = _browser_as(client, role)
        for url in COST_ROUTES:
            assert other.get("/api/v1" + url).status_code == 200, (role, url)


def test_ouvrier_gets_quantities_without_any_euro(client):
    ouvrier = _browser_as(client, "ouvrier")
    forbidden = {"cost", "unit_price", "price_period", "gain", "unit_price_avg", "uncosted_hours", "input_costs", "input_cost_total"}
    for url in ("/graph?at=2026-10-22T13:00", "/graph?at=2026-10-22T13:00&level=zones", "/entities/chaudiere/flows?from=2026-10-19&to=2026-10-26",
                "/entities/tableau_elec/balance?from=2026-10-19&to=2026-10-26", "/losses?from=2026-10-19&to=2026-10-26", "/resources", "/site"):
        body = j(ouvrier, url)
        assert not (_all_keys(body) & forbidden), (url, _all_keys(body) & forbidden)
    assert all(r["valuation"] is None for r in j(ouvrier, "/resources"))               # pas de mode euros proposé
    assert j(ouvrier, "/site")["prices"] == []
    graph = j(ouvrier, "/graph?at=2026-10-22T13:00")
    assert any(e["quantity"] for e in graph["edges"])                                   # les quantités, elles, sont là
    for url in ("/entities/chaudiere/flows", "/losses"):                                  # CSV : plus de colonne d'euros
        text = get(ouvrier, f"{url}{'?' if '?' not in url else '&'}from=2026-10-19&to=2026-10-26&format=csv").text
        header = text.lstrip("﻿").splitlines()[0].split(";")
        assert not (set(header) & forbidden), (url, header)


def test_euros_are_still_there_for_a_viewer(client):
    viewer = _browser_as(client, "viewer")
    g = j(viewer, "/graph?at=2026-10-22T13:00")
    assert any(e.get("cost") is not None for e in g["edges"])
    assert any(r["valuation"] == "tariff" for r in j(viewer, "/resources"))
    assert j(viewer, "/site")["prices"]


def test_full_config_is_reserved_to_those_who_can_edit_it(client):
    for role in ("ouvrier", "viewer"):
        r = _browser_as(client, role).get("/api/v1/config?full=true")
        assert r.status_code == 403 and r.json()["code"] == "forbidden", role
        assert "content" not in j(_browser_as(client, role), "/config")                 # la version courte reste ouverte
    assert j(_browser_as(client, "manager"), "/config?full=true")["content"]
    assert j(client, "/config?full=true")["content"]                                    # admin


# --------------------------------------------------------------------- citerne de mazout : pleins détectés, prix, cohérence
def _post(c, url, body=None):
    return c.post("/api/v1" + url, json=body or {})


def _silo_pending(client):
    """Pleins du silo de billes brutes encore à chiffrer (le compteur `meta.pending` compte tous les stocks)."""
    return len(j(client, "/storage/refills?entity=silo_pse_brut&status=pending")["rows"])


def test_the_detected_refill_waits_for_a_price_and_only_those_who_may_can_enter_it(client):
    rows = j(client, "/storage/refills?entity=citerne_mazout")["rows"]
    silo = _silo_pending(client)
    assert len(rows) == 1 and rows[0]["status"] == "pending" and rows[0]["entity"] == "citerne_mazout" and rows[0]["unit"] == "L"
    assert rows[0]["t"] == "2026-10-16T08:00:00+02:00" and 3000 < rows[0]["quantity"] < 8000
    assert rows[0]["unit_price"] is None and rows[0]["total_price"] is None and rows[0]["simulated"] is True
    assert j(client, "/storage/refills")["meta"] == {"currency": "EUR", "pending": 1 + silo}
    assert j(client, "/storage/refills?entity=citerne_mazout&status=priced")["rows"] == []
    j(client, "/storage/refills?status=nimporte", 422)
    ouvrier, viewer, manager = (_browser_as(client, r) for r in ("ouvrier", "viewer", "manager"))
    assert ouvrier.get("/api/v1/storage/refills").status_code == 403                    # pas d'euros pour l'ouvrier
    assert viewer.get("/api/v1/storage/refills").status_code == 200                     # le lecteur voit...
    refill = rows[0]["id"]
    assert _post(viewer, f"/storage/refills/{refill}/price", {"unit_price": 1}).status_code == 403    # ...mais ne chiffre pas
    assert _post(ouvrier, f"/storage/refills/{refill}/dismiss").status_code == 403
    assert j(client, "/storage/refills")["meta"]["pending"] == 1 + silo                   # rien n'a bougé
    assert _post(client, f"/storage/refills/{refill}/price", {}).status_code == 422                       # ni prix ni total
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": 1, "total_price": 5}).status_code == 422
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": -1}).status_code == 422
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": 1, "autre": 2}).status_code == 422
    assert _post(client, "/storage/refills/99999/price", {"unit_price": 1}).status_code == 404
    done = _post(manager, f"/storage/refills/{refill}/price", {"unit_price": 0.9}).json()          # le gestionnaire chiffre
    assert done["status"] == "priced" and done["unit_price"] == 0.9 and done["total_price"] == pytest.approx(done["quantity"] * 0.9, abs=0.1)
    assert j(client, "/storage/refills")["meta"]["pending"] == silo


def test_a_price_given_as_a_total_is_converted_and_the_euros_follow_everywhere(client):
    refill = j(client, "/storage/refills?entity=citerne_mazout")["rows"][0]
    total = round(refill["quantity"] * 1.05, 2)
    got = _post(client, f"/storage/refills/{refill['id']}/price", {"total_price": total}).json()
    assert got["unit_price"] == pytest.approx(total / refill["quantity"], rel=1e-3)
    window = "from=2026-10-12&to=2026-10-26"
    bill = {r["flow"]: r for r in j(client, f"/costs/bill?{window}&group_by=flow")["rows"]}
    delivery = bill["fournisseur_mazout>citerne_mazout:mazout"]
    assert delivery["cost"] == pytest.approx(refill["quantity"] * got["unit_price"], rel=1e-3) and delivery["uncosted_hours"] == 0
    by_entity = {(r["entity"], r["resource"]): r for r in j(client, f"/costs/by-entity?{window}")["rows"]}
    boiler = by_entity[("chaudiere", "mazout")]
    assert boiler["cost"] > 0
    # avant le plein, le mazout se valorise au prix du stock de départ (0,95 €/L) ; après, au prix moyen du stock
    before = j(client, "/graph?at=2026-10-15T10:00")["edges"]
    after = j(client, "/graph?at=2026-10-16T12:00")["edges"]
    price = lambda edges: next(e for e in edges if e["code"] == "citerne_mazout>chaudiere:mazout")["unit_price"]
    assert price(before) == pytest.approx(0.95)
    assert 0.95 < price(after) < got["unit_price"] and price(after) != pytest.approx(0.95)
    drop = next(e for e in j(client, "/graph?at=2026-10-16T08:00")["edges"] if e["code"] == "fournisseur_mazout>citerne_mazout:mazout")
    assert drop["quantity"] == pytest.approx(refill["quantity"], abs=0.1) and drop["cost"] == pytest.approx(delivery["cost"], rel=1e-3)
    quiet = next(e for e in j(client, "/graph?at=2026-10-20T08:00")["edges"] if e["code"] == "fournisseur_mazout>citerne_mazout:mazout")
    assert quiet["quantity"] == 0                                                        # niveau relevé, pas de plein : 0 livré


def test_dismissing_and_pricing_again_through_the_api(client):
    refill = j(client, "/storage/refills?entity=citerne_mazout")["rows"][0]
    silo = _silo_pending(client)
    out = _post(client, f"/storage/refills/{refill['id']}/dismiss").json()
    assert out["status"] == "dismissed" and out["unit_price"] is None
    assert j(client, "/storage/refills")["meta"]["pending"] == silo
    again = _post(client, f"/storage/refills/{refill['id']}/price", {"unit_price": 0.88}).json()                        # on peut revenir dessus
    assert again["status"] == "priced" and again["simulated"] is False                                                 # prix saisi : plus « fictif »
    assert _post(client, f"/storage/refills/{refill['id']}/price", {"unit_price": 0}).status_code == 422             # 0 = faute de frappe


def test_consistency_compares_the_level_with_the_outgoing_flow_meter(client):
    c = j(client, "/storage/citerne_mazout/consistency?from=2026-10-12&to=2026-10-26")
    assert c["available"] is True and c["meta"]["unit"] == "L" and c["meta"]["resource"] == "mazout"
    assert c["status"] == "warning" and 3 < abs(c["difference_pct"]) <= 8 and c["hours"] > 200     # démo : compteur de sortie qui lit 6 % de trop (UC « écart niveau/débitmètre »)
    assert c["difference"] == pytest.approx(c["level_drop"] - c["flow_out"]) and len(c["days"]) >= 10
    assert _browser_as(client, "ouvrier").get("/api/v1/storage/citerne_mazout/consistency").status_code == 200      # pas d'euros dedans
    assert j(client, "/storage/silo_pse/consistency?from=2026-10-12&to=2026-10-26")["available"] is False
    pse = j(client, "/storage/silo_pse_brut/consistency?from=2026-10-12&to=2026-10-26")                              # second stock livré : kg
    assert pse["available"] is True and pse["meta"]["unit"] == "kg" and pse["meta"]["resource"] == "polystyrene"
    assert pse["status"] == "ok" and abs(pse["difference_pct"]) < 3                                                  # l'autre stock reste cohérent
    assert j(client, "/storage/silo_pse_brut/consistency?resource=polystyrene")["available"] is True
    j(client, "/storage/silo_pse_brut/consistency?resource=mazout", 422)
    j(client, "/storage/chaudiere/consistency", 422)
    j(client, "/storage/fantome/consistency", 404)


# --------------------------------------------------------------------- gestion des prix (versions datées, rythmes, séries)
def _send(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json={} if body is None and method != "GET" else body)     # le serveur exige Content-Type: application/json
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:400]}"
    return r.json() if r.content else None


def _clean_pricing():
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM tariff WHERE origin = 'app'")
        conn.execute("DELETE FROM price_hourly WHERE series_code IN (SELECT series_code FROM price_series WHERE origin = 'app')")
        conn.execute("DELETE FROM price_series WHERE origin = 'app'")


def _line(detail, entity=None, flow=None, revenue=False):
    return next(ln for ln in detail["lines"] if (ln["entity"], ln["flow"], ln["is_revenue"]) == (entity, flow, revenue))


def _flow_of(resource):
    with psycopg.connect(URL, autocommit=True) as conn:
        return conn.execute("SELECT code FROM flow WHERE resource_code = %s AND active ORDER BY flow_id LIMIT 1", (resource,)).fetchone()[0]


def test_pricing_overview_says_where_each_price_is_defined_and_its_value(client):
    ov = _send(client, "GET", "/pricing/overview")
    elec = next(r for r in ov["resources"] if r["code"] == "elec")
    site_line = next(ln for ln in elec["lines"] if ln["entity"] is None and ln["flow"] is None and not ln["is_revenue"])
    assert site_line["origin"] == "file"
    if site_line["rhythm"] == "schedule":                                              # avant le 1er novembre 2026 : HP/HC
        assert site_line["now"]["unit_price"] in (0.28, 0.19) and site_line["range"] == {"min": 0.19, "max": 0.28}
        assert site_line["next"]["reason"] in ("next_period", "new_version")
    else:                                                                              # depuis : contrat dynamique (série du marché + marge)
        assert site_line["rhythm"] == "market" and site_line["next"]["reason"] == "new_version"
    assert any(ln["is_revenue"] for ln in elec["lines"])                              # l'injection du surplus est un revenu
    assert next(r for r in ov["resources"] if r["code"] == "air")["priced"] is False   # ressource sans prix : le dit
    mazout = next(r for r in ov["resources"] if r["code"] == "mazout")
    assert any(ln["derived"] for ln in mazout["lines"])                                 # les prix des livraisons (pleins) sont des lignes dérivées
    assert mazout["deliverable"] and mazout["deliverable"][0]["entity"] == "citerne_mazout"
    assert all(v["editable"] is False for ln in mazout["lines"] for v in ln["versions"])


def test_adding_a_version_never_rewrites_the_past_and_closes_the_previous_one(client):
    _clean_pricing()
    try:
        flow = _flow_of("polystyrene")
        first = _send(client, "POST", "/pricing/versions", {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 2.0,
                                                          "label": "Nouveau contrat"}, 201)["id"]
        detail = _send(client, "GET", "/pricing/resources/polystyrene")
        line = _line(detail)
        assert [v["origin"] for v in line["versions"]] == ["app", "file"] and line["versions"][1]["valid_to"] is None   # la version du fichier n'est pas touchée
        assert line["versions"][0]["editable"] and line["now"]["unit_price"] == 2.0 and line["origin"] == "app"
        at = lambda t: float(_send(client, "GET", f"/tariffs/effective?flow={flow}&at={t}")["tariff"]["unit_price"])
        assert at("2026-09-30T10:00") == 1.65 and at("2026-10-19T10:00") == 2.0                       # avant : l'ancien prix ; après : le nouveau
        second = _send(client, "POST", "/pricing/versions", {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-20", "unit_price": 2.5}, 201)["id"]
        versions = {v["id"]: v for v in _line(_send(client, "GET", "/pricing/resources/polystyrene"))["versions"]}
        assert versions[first]["valid_to"].startswith("2026-10-20T00:00") and versions[second]["valid_to"] is None
        assert at("2026-10-19T10:00") == 2.0 and at("2026-10-21T10:00") == 2.5
        # insérer une version au milieu de l'historique : elle s'arrête là où la suivante commence
        mid = _send(client, "POST", "/pricing/versions", {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-10", "unit_price": 2.2}, 201)["id"]
        versions = {v["id"]: v for v in _line(_send(client, "GET", "/pricing/resources/polystyrene"))["versions"]}
        assert versions[mid]["valid_to"].startswith("2026-10-20T00:00") and versions[first]["valid_to"].startswith("2026-10-10T00:00")
        # supprimer la dernière : la précédente reprend sa place (pas de trou)
        _send(client, "DELETE", f"/pricing/versions/{second}", None, 204)
        assert _line(_send(client, "GET", "/pricing/resources/polystyrene"))["versions"][0]["valid_to"] is None
        assert at("2026-10-21T10:00") == 2.2
        _send(client, "PUT", f"/pricing/versions/{mid}", {"rhythm": "fixed", "valid_from": "2026-10-10", "unit_price": 2.3, "status": "estimated"})
        assert _line(_send(client, "GET", "/pricing/resources/polystyrene"))["warnings"] == ["estimated"] and at("2026-10-21T10:00") == 2.3
    finally:
        _clean_pricing()


def test_a_version_from_the_factory_file_or_a_delivery_cannot_be_edited(client):
    with psycopg.connect(URL, autocommit=True) as conn:
        file_id = conn.execute("SELECT tariff_id FROM tariff WHERE code = 'elec_2026'").fetchone()[0]
        derived_id = conn.execute("SELECT tariff_id FROM tariff WHERE origin = 'delivery' LIMIT 1").fetchone()[0]
    body = {"rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 1}
    for vid in (file_id, derived_id):
        assert _send(client, "PUT", f"/pricing/versions/{vid}", body, 409)["code"] == "version_not_editable"
        _send(client, "DELETE", f"/pricing/versions/{vid}", None, 409)
    _send(client, "DELETE", "/pricing/versions/999999", None, 404)


def test_pricing_validation(client):
    base = {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 2}
    assert _send(client, "POST", "/pricing/versions", {**base, "unit_price": -1}, 422)["code"] == "invalid_price"
    assert _send(client, "POST", "/pricing/versions", {**base, "resource": "zzz"}, 404)["code"] == "unknown_resource"
    assert _send(client, "POST", "/pricing/versions", {**base, "valid_from": "demain"}, 422)["code"] == "invalid_date"
    assert _send(client, "POST", "/pricing/versions", {**base, "valid_to": "2026-09-01"}, 422)["code"] == "invalid_dates"
    assert _send(client, "POST", "/pricing/versions", {**base, "rhythm": "delivery"}, 422)["code"] == "invalid_rhythm"
    assert _send(client, "POST", "/pricing/versions", {**base, "rhythm": "period"}, 422)["code"] == "period_needs_end"
    assert _send(client, "POST", "/pricing/versions", {**base, "entity": "citerne_mazout", "flow": "x"}, 422)["code"] == "invalid_scope"
    assert _send(client, "POST", "/pricing/versions", {**base, "flow": "inconnu"}, 404)["code"] == "unknown_flow"
    assert _send(client, "POST", "/pricing/versions", {**base, "status": "maybe"}, 422)["code"] == "invalid_status"
    hours = lambda a, b: {"name": "X", "days": [1, 2, 3, 4, 5, 6, 7], "hours": [a, b], "unit_price": 0.2}
    sched = {**base, "rhythm": "schedule", "unit_price": None}
    assert _send(client, "POST", "/pricing/versions", {**sched, "periods": [hours(0, 12)]}, 422)["code"] == "periods_incomplete"
    assert _send(client, "POST", "/pricing/versions", {**sched, "periods": [hours(0, 24), hours(6, 8)]}, 422)["code"] == "periods_overlap"
    assert _send(client, "POST", "/pricing/versions", {**base, "unit_price": 2, "extra": 1}, 422)["code"] == "validation_error"


def test_schedule_rhythm_and_a_future_version_is_announced_as_the_next_change(client):
    _clean_pricing()
    try:
        grid = [{"name": "Jour", "days": [1, 2, 3, 4, 5, 6, 7], "hours": [6, 22], "unit_price": 0.5},
                {"name": "Nuit", "days": [1, 2, 3, 4, 5, 6, 7], "hours": [0, 6], "unit_price": 0.3},
                {"name": "Nuit", "days": [1, 2, 3, 4, 5, 6, 7], "hours": [22, 24], "unit_price": 0.3}]
        _send(client, "POST", "/pricing/versions", {"resource": "eau_douce", "rhythm": "schedule", "valid_from": "2026-01-01", "periods": grid}, 201)
        _send(client, "POST", "/pricing/versions", {"resource": "eau_douce", "rhythm": "fixed", "valid_from": "2099-01-01", "unit_price": 9.0}, 201)
        line = _line(_send(client, "GET", "/pricing/resources/eau_douce"))
        assert line["rhythm"] == "schedule" and line["range"] == {"min": 0.3, "max": 0.5}
        assert line["next"]["reason"] == "new_version" and line["next"]["unit_price"] == 9.0 and line["versions"][0]["future"] is True
        assert next(r for r in _send(client, "GET", "/pricing/overview")["resources"] if r["code"] == "eau_douce")["priced"] is True
        with psycopg.connect(URL, autocommit=True) as conn:
            assert conn.execute("SELECT valuation FROM resource WHERE code = 'eau_douce'").fetchone()[0] == "tariff"
    finally:
        _clean_pricing()


def test_market_rhythm_with_a_series_created_and_filled_in_the_application(client):
    _clean_pricing()
    try:
        code = _send(client, "POST", "/pricing/series", {"name": "Indice gaz mensuel", "resource": "elec"}, 201)["code"]
        assert code == "app_indice_gaz_mensuel"
        assert _send(client, "PUT", f"/pricing/series/{code}/values", {"granularity": "day", "values": [{"t": "2026-10-19", "price": 0.1}, {"t": "2026-10-20", "price": 0.3}]})["written"] == 48
        values = _send(client, "GET", f"/pricing/series/{code}/values?from=2026-10-19&to=2026-10-21")["rows"]
        assert [(v["day"], v["avg"], v["manual"]) for v in values] == [("2026-10-19", 0.1, True), ("2026-10-20", 0.3, True)]
        _send(client, "POST", "/pricing/versions", {"resource": "elec", "entity": "reseau_elec", "rhythm": "market", "series": code, "multiplier": 2, "adder": 0.05,
                                                  "valid_from": "2026-10-19"}, 201)
        eff = _send(client, "GET", "/tariffs/effective?flow=reseau_elec%3Etableau_elec:elec&at=2026-10-20T10:00")["tariff"]
        assert float(eff["unit_price"]) == pytest.approx(0.3 * 2 + 0.05) and eff["period_name"] == "spot"       # la portée « équipement » l'emporte sur le site
        assert _send(client, "DELETE", f"/pricing/series/{code}", None, 409)["code"] == "series_in_use"
        curve = _send(client, "GET", "/pricing/curve?resource=elec&entity=reseau_elec&from=2026-10-19&to=2026-10-22")["rows"]
        assert [(c["day"], c["avg"], c["priced_hours"]) for c in curve][:2] == [("2026-10-19", pytest.approx(0.25), 24), ("2026-10-20", pytest.approx(0.65), 24)]
        assert curve[2]["priced_hours"] == 0 and curve[2]["avg"] is None                                         # pas de valeur le 21 : un trou, pas zéro
        assert _send(client, "POST", "/pricing/versions", {"resource": "mazout", "rhythm": "market", "series": code, "valid_from": "2026-10-19"}, 422)["code"] == "series_resource_mismatch"
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("DELETE FROM tariff WHERE origin = 'app'")
        _send(client, "DELETE", f"/pricing/series/{code}", None, 204)
        _send(client, "GET", f"/pricing/series/{code}/values", None, 404)
        file_series = next(s for s in _send(client, "GET", "/pricing/series")["rows"] if s["code"] == "spot_be")
        assert file_series["origin"] == "file" and file_series["points"] > 0
        _send(client, "PUT", "/pricing/series/spot_be", {"name": "x"}, 409)
    finally:
        _clean_pricing()


def test_period_rhythm_needs_an_end_and_can_be_estimated(client):
    _clean_pricing()
    try:
        _send(client, "POST", "/pricing/versions", {"resource": "eau_osmosee", "rhythm": "period", "valid_from": "2026-10-01", "valid_to": "2026-11-01",
                                                  "unit_price": 1.1, "status": "estimated", "label": "Octobre"}, 201)
        line = _line(_send(client, "GET", "/pricing/resources/eau_osmosee"))
        v = line["versions"][0]
        assert v["rhythm"] == "period" and v["status"] == "estimated" and v["valid_to"].startswith("2026-11-01") and v["label"] == "Octobre"
    finally:
        _clean_pricing()


def test_only_finance_editors_change_prices(client):
    worker, viewer = _browser_as(client, "ouvrier"), _browser_as(client, "viewer")
    for url in ("/pricing/overview", "/pricing/resources/elec", "/pricing/series"):
        assert worker.get("/api/v1" + url).status_code == 403
        assert viewer.get("/api/v1" + url).status_code == 200
    body = {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 2}
    assert viewer.post("/api/v1/pricing/versions", json=body).status_code == 403
    assert viewer.post("/api/v1/pricing/series", json={"name": "x", "resource": "elec"}).status_code == 403
    assert viewer.request("DELETE", "/api/v1/pricing/versions/1", json={}).status_code == 403


def test_migration_013_can_be_replayed(client):
    from flowmon.loader import apply_migrations
    with psycopg.connect(URL, autocommit=True) as conn:
        assert "013_pricing.sql" in apply_migrations(conn)
        apply_migrations(conn)
        cols = {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'tariff' AND table_schema = 'public'")}
        assert {"rhythm", "origin", "status", "label", "created_by"} <= cols and "scenario" not in cols
        assert conn.execute("SELECT count(*) FROM tariff WHERE origin = 'delivery' AND code NOT LIKE 'plein%' AND code NOT LIKE 'achat%'").fetchone()[0] == 0
    assert _send(client, "GET", "/pricing/overview")["resources"]


# --------------------------------------------------------------------- stocks : capteur de niveau déclaré, livraisons saisies, relevé de jauge (NOTES_L.md §B)
SALT = "stock_sel"                                           # livré, SANS capteur de niveau : niveau déduit (≈)


def _sel_cleanup():
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM storage_gauge WHERE origin = 'manual' AND entity_code = %s", (SALT,))
        conn.execute("DELETE FROM storage_delivery WHERE origin = 'manual' AND entity_code = %s", (SALT,))
        from flowmon import storage as _storage
        _storage.rebuild_fill_tariffs(conn, SALT, "sel")


def test_the_state_of_a_stock_says_how_its_level_is_known(client):
    cit = j(client, "/storage/citerne_mazout/state")
    assert cit["mode"] == "sensor" and cit["delivered"] is True and cit["sensor"]["code"] == "niv_citerne_mazout"
    assert cit["sensor"]["protocol"] == "simulated" and cit["last_gauge"] is None
    silo = j(client, "/storage/silo_pse_brut/state")
    assert silo["mode"] == "sensor" and silo["sensor"]["code"] == "niv_silo_pse_brut"
    sel = j(client, f"/storage/{SALT}/state")
    assert sel["mode"] == "deduced" and sel["delivered"] is True and sel["sensor"] is None and sel["unit"] == "kg" and sel["capacity"] == 800
    internal = j(client, "/storage/silo_pse/state")
    assert internal["mode"] is None and internal["delivered"] is False and internal["sensor"] is None
    j(client, "/storage/fantome/state", 404)
    j(client, "/storage/fournisseur_sel/state", 422)


def test_the_list_of_stocks_tells_how_each_level_is_known(client):
    rows = {r["entity"]: r for r in j(client, "/storage/stocks")["rows"]}
    assert set(rows) == {"citerne_mazout", "silo_pse_brut", "silo_pse", SALT}
    assert [rows[c]["mode"] for c in ("citerne_mazout", "silo_pse_brut", "silo_pse", SALT)] == ["sensor", "sensor", None, "deduced"]
    assert [rows[c]["delivered"] for c in ("citerne_mazout", "silo_pse_brut", "silo_pse", SALT)] == [True, True, False, True]
    assert rows[SALT]["unit"] == "kg" and rows[SALT]["capacity"] == 800 and rows[SALT]["sensor"] is None and rows[SALT]["entity_names"]["fr"] == "Stock de sel"
    assert rows["citerne_mazout"]["sensor"]["code"] == "niv_citerne_mazout"
    assert _browser_as(client, "ouvrier").get("/api/v1/storage/stocks").status_code == 200        # ni prix ni euros


def test_the_declared_level_sensors_are_listed_with_their_stock(client):
    rows = {s["code"]: s for s in j(client, "/sensors") if s["code"].startswith("niv_")}
    assert set(rows) == {"niv_citerne_mazout", "niv_silo_pse_brut"}
    assert rows["niv_citerne_mazout"]["flow_code"] is None and rows["niv_citerne_mazout"]["level_entity"] == "citerne_mazout"
    assert rows["niv_citerne_mazout"]["level_resource"] == "mazout" and rows["niv_citerne_mazout"]["last_ts"] is not None


def test_a_gauge_reading_is_allowed_on_any_delivered_stock_but_not_on_an_internal_one(client):
    body = {"t": "2026-10-20T08:00", "level": 400}
    r = _post(client, "/storage/citerne_mazout/gauges", body)                       # stock avec capteur : le relevé sert si le capteur est muet
    assert r.status_code == 201, r.text
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM storage_gauge WHERE gauge_id = %s", (r.json()["id"],))
    assert _post(client, "/storage/silo_pse/gauges", body).status_code == 422                     # stock interne : pas une livraison
    try:
        r = _post(client, f"/storage/{SALT}/gauges", body)
        assert r.status_code == 201, r.text
        assert r.json()["level"] == 400 and r.json()["t"].startswith("2026-10-20T08:00")
        again = _post(client, f"/storage/{SALT}/gauges", body)
        assert again.status_code == 409 and again.json()["code"] == "gauge_exists"
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-20T09:00", "level": 5000}).json()["code"] == "level_above_capacity"
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2099-01-01T09:00", "level": 10}).json()["code"] == "future_instant"
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-20T09:00", "level": -3}).status_code == 422
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "pas une date", "level": 3}).status_code == 422
        rows = j(client, f"/storage/{SALT}/gauges")["rows"]
        assert any(g["level"] == 400 and g["simulated"] is False for g in rows)
    finally:
        _sel_cleanup()


def test_the_deduced_level_is_the_gauge_plus_deliveries_minus_the_measured_outflow(client):
    try:
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-20T08:00", "level": 400}).status_code == 201
        flow = j(client, f"/series?flows=stock_sel>adoucisseur:sel&from=2026-10-20T08:00&to=2026-10-21T08:00".replace(">", "%3E"))["series"][0]["points"]
        out = sum(p["v"] for p in flow)
        assert _post(client, f"/storage/{SALT}/deliveries", {"t": "2026-10-20T12:30", "quantity": 100}).status_code == 201
        level = j(client, f"/storage/{SALT}/level?from=2026-10-20T08:00&to=2026-10-21T08:00&granularity=hour")
        assert level["meta"]["mode"] == "deduced" and level["meta"]["estimated"] is True
        assert all(r["estimated"] is True for r in level["rows"])
        assert level["rows"][-1]["level"] == pytest.approx(400 + 100 - out, abs=0.01)             # 400 lus + 100 livrés - sortie mesurée
        g = j(client, "/graph?at=2026-10-20T12:00")
        item = next(n for n in g["nodes"] if n["code"] == SALT)["storage"][0]
        assert item["resource"] == "sel" and item["estimated"] is True and item["measured"] is False and item["capacity"] == 800
        assert item["source"] == "deduced" and item["level"] is not None and item["since"].startswith("2026-10-20T08:00")
        cit = next(n for n in g["nodes"] if n["code"] == "citerne_mazout")["storage"][0]
        assert cit["estimated"] is False and cit["measured"] is True and cit["source"] == "sensor"
    finally:
        _sel_cleanup()


def test_a_stock_without_a_gauge_reading_shows_no_level_rather_than_a_made_up_one(client):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("DELETE FROM storage_gauge WHERE entity_code = %s", (SALT,))          # y compris le relevé simulé de l'opérateur
        try:
            g = j(client, "/graph?at=2026-10-20T12:00")
            item = next(n for n in g["nodes"] if n["code"] == SALT)["storage"][0]
            assert item["level"] is None and item["estimated"] is False and item["capacity"] == 800
            level = j(client, f"/storage/{SALT}/level?from=2026-10-20&to=2026-10-21")
            assert level["rows"] == []
            cons = j(client, f"/storage/{SALT}/consistency?from=2026-10-12&to=2026-10-26")
            assert cons["available"] is False and cons["mode"] == "deduced"
        finally:
            conn.execute("TRUNCATE storage_gauge")                                         # ce que l'opérateur simulé en avait écrit est recréé par advance_tanks si besoin


def test_a_manual_delivery_is_counted_once_and_priced_never_at_zero(client):
    try:
        r = _post(client, f"/storage/{SALT}/deliveries", {"t": "2026-10-21T10:00", "quantity": 500})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["kind"] == "delivery" and d["status"] == "pending" and d["unit_price"] is None and d["quantity"] == 500
        rows = j(client, "/storage/refills?entity=stock_sel")["rows"]
        assert any(x["kind"] == "delivery" and x["id"] == d["id"] for x in rows)
        assert j(client, "/storage/refills")["meta"]["pending"] >= 1
        assert _post(client, f"/storage/{SALT}/deliveries", {"t": "2026-10-21T10:00", "quantity": 500}).json()["code"] == "delivery_exists"
        for bad in ({"quantity": 0}, {"quantity": -5}, {"quantity": 5, "unit_price": 0}, {"quantity": 5, "unit_price": -1}):
            assert _post(client, f"/storage/{SALT}/deliveries", {"t": "2026-10-21T14:00", **bad}).status_code == 422, bad
        assert _post(client, f"/storage/{SALT}/deliveries/{d['id']}/price", {"unit_price": 0}).status_code == 422
        priced = _post(client, f"/storage/{SALT}/deliveries/{d['id']}/price", {"unit_price": 0.35})
        assert priced.status_code == 200 and priced.json()["status"] == "priced" and priced.json()["unit_price"] == pytest.approx(0.35)
        with psycopg.connect(URL, autocommit=True) as conn:
            codes = {r[0] for r in conn.execute("SELECT code FROM tariff WHERE origin = 'delivery'")}
        assert f"achat_d{d['id']}" in codes and f"plein_d{d['id']}" in codes
        # la livraison saisie est AUSSI la mesure du flux de livraison de son heure (jamais en double)
        got = j(client, "/series?flows=fournisseur_sel>stock_sel:sel&from=2026-10-21T10:00&to=2026-10-21T11:00".replace(">", "%3E"))["series"][0]["points"]
        assert got and got[0]["v"] == pytest.approx(500)
        assert client.request("DELETE", f"/api/v1/storage/{SALT}/deliveries/{d['id']}", json={}).status_code == 204
        assert client.request("DELETE", f"/api/v1/storage/{SALT}/deliveries/{d['id']}", json={}).status_code == 404
        got = j(client, "/series?flows=fournisseur_sel>stock_sel:sel&from=2026-10-21T10:00&to=2026-10-21T11:00".replace(">", "%3E"))["series"][0]["points"]
        assert not got or got[0]["v"] in (None, 0)
    finally:
        _sel_cleanup()


def test_a_delivery_is_refused_where_nothing_is_delivered_or_where_a_detected_refill_already_is(client):
    assert _post(client, "/storage/silo_pse/deliveries", {"t": "2026-10-21T10:00", "quantity": 5}).status_code == 422
    assert _post(client, "/storage/fantome/deliveries", {"t": "2026-10-21T10:00", "quantity": 5}).status_code == 404
    refill = j(client, "/storage/refills?entity=citerne_mazout")["rows"][0]
    r = _post(client, "/storage/citerne_mazout/deliveries", {"t": refill["t"], "quantity": 1000})
    assert r.status_code == 409 and r.json()["code"] == "refill_exists"


def test_only_those_who_may_enter_stock_data_can(client):
    ouvrier, viewer = _browser_as(client, "ouvrier"), _browser_as(client, "viewer")
    for url in (f"/storage/{SALT}/deliveries", f"/storage/{SALT}/gauges"):
        assert ouvrier.get("/api/v1" + url).status_code == 403                                 # prix : finance.read
        assert viewer.get("/api/v1" + url).status_code == 200
    body = {"t": "2026-10-20T08:00", "level": 300}
    assert _post(viewer, f"/storage/{SALT}/gauges", body).status_code == 403
    assert _post(ouvrier, f"/storage/{SALT}/gauges", body).status_code == 403
    assert _post(viewer, f"/storage/{SALT}/deliveries", {"t": "2026-10-20T08:00", "quantity": 5}).status_code == 403
    assert viewer.request("DELETE", f"/api/v1/storage/{SALT}/gauges/1", json={}).status_code == 403
    assert viewer.request("DELETE", f"/api/v1/storage/{SALT}/deliveries/1", json={}).status_code == 403
    assert ouvrier.get(f"/api/v1/storage/{SALT}/state").status_code == 200                    # le niveau n'est pas une donnée financière
    assert ouvrier.get(f"/api/v1/storage/{SALT}/level?from=2026-10-20&to=2026-10-21").status_code == 200


def test_the_gauge_check_compares_the_deduction_with_the_reading_and_the_status_follows_the_gap(client):
    try:
        out = sum(p["v"] for p in j(client, "/series?flows=stock_sel>adoucisseur:sel&from=2026-10-19T00:00&to=2026-10-20T00:00".replace(">", "%3E"))["series"][0]["points"])
        assert out > 1
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-19T00:00", "level": 700}).status_code == 201
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-20T00:00", "level": round(700 - out)}).status_code == 201
        cons = j(client, f"/storage/{SALT}/consistency?from=2026-10-19&to=2026-10-21")
        assert cons["mode"] == "gauge" and cons["available"] is True and len(cons["gauges"]) >= 1
        last = [g for g in cons["gauges"] if g["t"].startswith("2026-10-20T00:00")][0]
        assert last["deduced"] == pytest.approx(700 - out, abs=0.5) and abs(last["difference"]) < 1 and cons["status"] in ("ok", "unknown")
        assert _post(client, f"/storage/{SALT}/gauges", {"t": "2026-10-21T00:00", "level": 100}).status_code == 201          # 200 kg de moins que prévu
        wrong = j(client, f"/storage/{SALT}/consistency?from=2026-10-20&to=2026-10-22")
        assert wrong["status"] in ("warning", "alert", "unknown")
        # le recoupement d'un stock avec capteur reste celui du niveau et du débitmètre
        assert j(client, "/storage/citerne_mazout/consistency?from=2026-10-19&to=2026-10-26")["mode"] == "sensor"
    finally:
        _sel_cleanup()
