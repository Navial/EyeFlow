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
    assert site["counts"] == {"entities": 21, "flows": 34, "zones": 5, "resources": 12}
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
    assert len(leaves) == 21 and len(set(leaves)) == 21
    assert path["compresseur"][-2:] == ["usine", "utilites"] or path["compresseur"][-1] == "utilites"
    assert path["formeuse"][-1] == "production"

    def icons(node):
        for child in node.get("children", []):
            yield from ([(child["code"], child["icon"])] if child["type"] == "entity" else icons(child))
    assert dict(icons(tree))["chaudiere"] == "flame"


def test_entities_filters_and_detail(client):
    assert [e["code"] for e in j(client, "/entities?kind=storage")] == ["citerne_mazout", "silo_pse"]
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
    assert g["at"] == "2026-10-25T23:00:00+01:00" and len(g["nodes"]) == 21 and len(g["edges"]) == 34
    assert all(e["quantity"] is not None for e in g["edges"])
    silo = next(n for n in g["nodes"] if n["code"] == "silo_pse")
    assert silo["storage"][0]["capacity"] == 8000 and silo["storage"][0]["measured"] is False
    tank = next(n for n in g["nodes"] if n["code"] == "citerne_mazout")           # niveau relevé par le capteur de la citerne
    assert tank["kind"] == "storage" and tank["storage"][0]["measured"] is True and tank["storage"][0]["capacity"] == 10000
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


def test_graph_values_only_the_resources_marked_for_euros(client):
    g = j(client, "/graph?at=2026-10-21T10:00")          # mardi 10 h : heures pleines
    assert g["currency"] == "EUR"
    res = {r["code"]: r for r in g["resources"]}
    assert res["elec"]["valuation"] == "tariff" and res["elec"]["icon"] == "zap" and res["mazout"]["valuation"] == "tariff"
    for e in g["edges"]:
        if e["resource"] == "elec" or e["code"] == "citerne_mazout>chaudiere:mazout":      # le mazout est valorisé à la sortie de la citerne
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
    assert {r["code"] for r in rows if r["valuation"]} == {"elec", "mazout"}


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
    assert grid["gain"] == pytest.approx(0, abs=1e-9)                                      # le réseau ne « gagne » rien
    assert all(e["gain"] is None for e in sunny["edges"] if e["resource"] != "elec" or e["from_entity"] == "tableau_elec")


def test_graph_at_matches_series_value(client):
    g = j(client, "/graph?at=2026-10-21T10:00")
    edge = next(e for e in g["edges"] if e["code"] == "chaudiere>formeuse:vapeur")
    s = j(client, "/series?flows=chaudiere>formeuse:vapeur&from=2026-10-21T10:00&to=2026-10-21T11:00".replace(">", "%3E"))
    assert s["series"][0]["points"][0]["v"] == pytest.approx(edge["quantity"])
    assert edge["quantity"] > 100


def test_graph_zone_level_only_has_flows_between_zones(client):
    g = j(client, "/graph?level=zones&at=2026-10-21T10:00")
    assert g["edges"] and all(e["from_zone"] != e["to_zone"] for e in g["edges"])
    vapeur = next(e for e in g["edges"] if e["resource"] == "vapeur")
    assert (vapeur["from_zone"], vapeur["to_zone"]) == ("utilites", "production")
    j(client, "/graph?level=x", 422)


def test_graph_hours_lists_each_hour_once(client):
    rows = j(client, "/graph/hours?from=2026-10-25&to=2026-10-26")["rows"]
    assert len(rows) == 25 and all(r["flows"] == 33 for r in rows)                         # 25 h : passage à l'heure d'hiver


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
    assert f["scenario"] == "actual" and f["period"]["from"].startswith("2026-10-19T00:00:00")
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


def test_entity_flows_scenario_changes_euros_not_quantities(client):
    base = j(client, f"/entities/compresseur/flows?{WEEK}")["rows"]
    dyn = j(client, f"/entities/compresseur/flows?{WEEK}&scenario=contrat_dynamique")
    assert dyn["scenario"] == "contrat_dynamique"
    a = next(r for r in base if r["resource"] == "elec")
    b = next(r for r in dyn["rows"] if r["resource"] == "elec")
    assert b["total"] == pytest.approx(a["total"]) and b["cost"] != pytest.approx(a["cost"])
    unknown = next(r for r in j(client, f"/entities/compresseur/flows?{WEEK}&scenario=zzz")["rows"] if r["resource"] == "elec")
    assert unknown["cost"] is None                                                           # scénario inconnu : pas de tarif, pas d'erreur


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
    assert all(abs(r["level"] - 3000) < 0.1 for r in rows)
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
def test_effective_tariff_hp_hc_and_dynamic(client):
    flow = "reseau_elec%3Etableau_elec:elec"
    hp = j(client, f"/tariffs/effective?flow={flow}&at=2026-10-19T10:00")["tariff"]
    hc = j(client, f"/tariffs/effective?flow={flow}&at=2026-10-25T12:00")["tariff"]
    assert (hp["period_name"], float(hp["unit_price"])) == ("HP", 0.28) and (hc["period_name"], float(hc["unit_price"])) == ("HC", 0.19)
    dyn = j(client, f"/tariffs/effective?flow={flow}&at=2026-10-19T10:00&scenario=contrat_dynamique")["tariff"]
    spot = j(client, "/prices?from=2026-10-19T10:00&to=2026-10-19T11:00")["rows"][0]["price"]
    assert dyn["tariff_code"] == "elec_dynamique" and float(dyn["unit_price"]) == pytest.approx(spot + 0.13, abs=1e-5)
    j(client, "/tariffs/effective?flow=inconnu", 404)


def test_bill_and_scenarios(client):
    actual = j(client, f"/costs/bill?{WEEK}")
    dynamic = j(client, f"/costs/bill?{WEEK}&scenario=contrat_dynamique")
    by_res = {r["resource"]: r for r in actual["rows"]}
    assert by_res["elec"]["cost"] > 0
    assert "mazout" not in by_res                                  # le mazout s'achète à la livraison (16 octobre), pas cette semaine-là
    assert actual["meta"]["net_total"] == pytest.approx(sum(r["cost"] for r in actual["rows"] if r["cost"] is not None))
    assert dynamic["meta"]["net_total"] != actual["meta"]["net_total"]
    cmp_ = j(client, f"/costs/compare?{WEEK}")
    summary = {s["scenario"]: s for s in cmp_["meta"]["summary"]}
    assert summary["actual"]["net_total"] == pytest.approx(actual["meta"]["net_total"])
    assert summary["contrat_dynamique"]["net_total"] == pytest.approx(dynamic["meta"]["net_total"])
    assert summary["contrat_dynamique"]["difference_vs_first"] == pytest.approx(
        dynamic["meta"]["net_total"] - actual["meta"]["net_total"])
    assert [s["scenario"] for s in j(client, "/costs/scenarios")] == ["actual", "contrat_dynamique"]
    j(client, f"/costs/compare?scenarios=zzz&{WEEK}", 404)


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
    kinds = {x["code"]: x["kind"] for x in t}
    assert kinds["elec_dynamique"] == "indexed" and kinds["elec_2026"] == "fixed"
    assert len(next(x for x in t if x["code"] == "elec_2026")["periods"]) == 4
    assert [x["code"] for x in j(client, "/tariffs?scenario=contrat_dynamique")["tariffs"]] == ["elec_dynamique"]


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
    assert len(sensors) == 3 and all(s["last_ts"] for s in sensors)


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
    assert site["name"] == "Demo plant (fictitious)" and site["names"]["fr"] == "Usine démo (fictive)"
    res = {r["code"]: r for r in j(client, "/resources")}
    assert len(res) == 12 and all(set(r["names"]) == LANGS for r in res.values())
    assert res["mazout"]["name"] == "Heating oil" and res["mazout"]["names"] == {
        "en": "Heating oil", "fr": "Mazout", "it": "Olio combustibile"}
    zones = {z["code"]: z for z in j(client, "/zones")}
    assert zones["utilites"]["names"]["it"] == "Servizi ausiliari" and zones["utilites"]["name"] == "Utilities"


def test_tree_nodes_carry_names(client):
    tree = j(client, "/tree")
    assert tree["names"]["en"] == "Demo plant (fictitious)"
    seen = []

    def walk(node):
        seen.append(node)
        for c in node.get("children", []):
            walk(c)
    walk(tree)
    assert len(seen) == 1 + 5 + 21 and all(set(n["names"]) == LANGS for n in seen)
    chaudiere = next(n for n in seen if n["code"] == "chaudiere")
    assert chaudiere["name"] == "Boiler" and chaudiere["names"]["it"] == "Caldaia"


def test_graph_nodes_edges_resources_and_zones_carry_names(client):
    g = j(client, "/graph")
    assert all(set(r["names"]) == LANGS for r in g["resources"]) and all(set(z["names"]) == LANGS for z in g["zones"])
    assert all(set(n["names"]) == LANGS for n in g["nodes"])
    formeuse = next(n for n in g["nodes"] if n["code"] == "formeuse")
    assert formeuse["name"] == "Moulding machine" and formeuse["names"] == {
        "en": "Moulding machine", "fr": "Formeuse", "it": "Stampatrice"}
    # les flux de la démo n'ont pas de nom, mais 17 ont une description traduite
    assert all(e["names"] is None and e["name"] is None for e in g["edges"])
    described = [e for e in g["edges"] if e["descriptions"]]
    assert len(described) == 17 and all(set(e["descriptions"]) == LANGS for e in described)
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
    assert j(client, "/config")["site"]["names"]["it"] == "Stabilimento demo (fittizio)"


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
        assert found == set(cols)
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
               "/costs/compare?from=2026-10-19&to=2026-10-26", "/costs/scenarios", "/tariffs", "/tariffs/effective?flow=reseau_elec>tableau_elec:elec&at=2026-10-19T10:00", "/prices"]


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


def test_the_detected_refill_waits_for_a_price_and_only_those_who_may_can_enter_it(client):
    rows = j(client, "/storage/refills")["rows"]
    assert len(rows) == 1 and rows[0]["status"] == "pending" and rows[0]["entity"] == "citerne_mazout" and rows[0]["unit"] == "L"
    assert rows[0]["t"] == "2026-10-16T08:00:00+02:00" and 3000 < rows[0]["quantity"] < 8000
    assert rows[0]["unit_price"] is None and rows[0]["total_price"] is None and rows[0]["simulated"] is True
    assert j(client, "/storage/refills")["meta"] == {"currency": "EUR", "pending": 1}
    assert j(client, "/storage/refills?status=priced")["rows"] == []
    j(client, "/storage/refills?status=nimporte", 422)
    ouvrier, viewer, manager = (_browser_as(client, r) for r in ("ouvrier", "viewer", "manager"))
    assert ouvrier.get("/api/v1/storage/refills").status_code == 403                    # pas d'euros pour l'ouvrier
    assert viewer.get("/api/v1/storage/refills").status_code == 200                     # le lecteur voit...
    refill = rows[0]["id"]
    assert _post(viewer, f"/storage/refills/{refill}/price", {"unit_price": 1}).status_code == 403    # ...mais ne chiffre pas
    assert _post(ouvrier, f"/storage/refills/{refill}/dismiss").status_code == 403
    assert j(client, "/storage/refills")["meta"]["pending"] == 1                          # rien n'a bougé
    assert _post(client, f"/storage/refills/{refill}/price", {}).status_code == 422                       # ni prix ni total
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": 1, "total_price": 5}).status_code == 422
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": -1}).status_code == 422
    assert _post(client, f"/storage/refills/{refill}/price", {"unit_price": 1, "autre": 2}).status_code == 422
    assert _post(client, "/storage/refills/99999/price", {"unit_price": 1}).status_code == 404
    done = _post(manager, f"/storage/refills/{refill}/price", {"unit_price": 0.9}).json()          # le gestionnaire chiffre
    assert done["status"] == "priced" and done["unit_price"] == 0.9 and done["total_price"] == pytest.approx(done["quantity"] * 0.9, abs=0.1)
    assert j(client, "/storage/refills")["meta"]["pending"] == 0


def test_a_price_given_as_a_total_is_converted_and_the_euros_follow_everywhere(client):
    refill = j(client, "/storage/refills")["rows"][0]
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
    refill = j(client, "/storage/refills")["rows"][0]
    out = _post(client, f"/storage/refills/{refill['id']}/dismiss").json()
    assert out["status"] == "dismissed" and out["unit_price"] is None
    assert j(client, "/storage/refills")["meta"]["pending"] == 0
    again = _post(client, f"/storage/refills/{refill['id']}/price", {"unit_price": 0.88}).json()                        # on peut revenir dessus
    assert again["status"] == "priced" and again["simulated"] is False                                                 # prix saisi : plus « fictif »
    assert _post(client, f"/storage/refills/{refill['id']}/price", {"unit_price": 0}).status_code == 422             # 0 = faute de frappe


def test_consistency_compares_the_level_with_the_outgoing_flow_meter(client):
    c = j(client, "/storage/citerne_mazout/consistency?from=2026-10-12&to=2026-10-26")
    assert c["available"] is True and c["meta"]["unit"] == "L" and c["meta"]["resource"] == "mazout"
    assert c["status"] == "ok" and abs(c["difference_pct"]) < 3 and c["hours"] > 200
    assert c["difference"] == pytest.approx(c["level_drop"] - c["flow_out"]) and len(c["days"]) >= 10
    assert _browser_as(client, "ouvrier").get("/api/v1/storage/citerne_mazout/consistency").status_code == 200      # pas d'euros dedans
    assert j(client, "/storage/silo_pse/consistency?from=2026-10-12&to=2026-10-26")["available"] is False
    j(client, "/storage/chaudiere/consistency", 422)
    j(client, "/storage/fantome/consistency", 404)
