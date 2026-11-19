"""Propriétés de la DÉMO pour les sources de valeur d'un flux (NOTES_H.md) : quels flux ont des sources, de quels types, avec quelles estimations,
et ce que donne la simulation (pannes, bascules, événements, estimations plausibles par rapport à la vérité simulée).

Les tests purs lisent seulement les fichiers de `config/` ; les autres exigent une base de test (`TEST_DATABASE_URL`, base VIDÉE, nom finissant par `_test`).
"""
import datetime as dt
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest

from flowmon.cli import main
from flowmon.config import read_config
from flowmon.live import LiveSettings, LiveSimulator
from flowmon.loader import apply_config
from flowmon.simulator import generate, load_sim_config, sensor_models

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

GRID, BOILER = "reseau_elec>tableau_elec:elec", "tableau_elec>chaudiere:elec"
AIR, WATER, OSMOSIS = "compresseur>formeuse:air", "eau_ville>adoucisseur:eau_brute", "osmoseur>chaudiere:eau_osmosee"
# les trois flux ajoutés pour les cas d'usage de la démo (NOTES_K.md) : capteur posé tard, capteur recalibré, capteur en panne définitive
AIR_PRE, SOFT, CIRCUIT = "compresseur>premousseur:air", "adoucisseur>osmoseur:eau_douce", "radiateur>formeuse:eau_douce"
EIGHT = [GRID, BOILER, AIR, WATER, OSMOSIS, AIR_PRE, SOFT, CIRCUIT]


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


def sourced(cfg):
    return {f["code"]: f["sources"] for f in cfg["flows"] if f.get("sources")}


def by_code(cfg):
    return {s["code"]: s for sources in sourced(cfg).values() for s in sources}


# --------------------------------------------------------------------- le fichier d'usine (sans base)
def test_the_demo_file_is_valid_and_every_measured_flow_has_sources(cfg):
    assert cfg["_warnings"] == [] or all("source" not in w for w in cfg["_warnings"])
    assert set(EIGHT) <= set(sourced(cfg))                                                                  # les huit flux des cas d'usage de départ gardent leurs sources
    assert set(sourced(cfg)) == {f["code"] for f in cfg["flows"] if f.get("mode") != "computed"}            # NOTES_L.md §A : pas de flux mesuré sans source, pas de source sur un flux calculé
    assert len(cfg["resources"]) == 13 and len(cfg["entities"]) == 24 and len(cfg["flows"]) == 37          # + le sel de régénération (stock livré sans capteur, NOTES_L.md §B)


def test_every_kind_and_every_estimation_method_is_illustrated(cfg):
    sources = [s for srcs in sourced(cfg).values() for s in srcs]
    assert {s["kind"] for s in sources} == {"sensor", "estimate", "manual"}
    assert {s["method"] for s in sources if s["kind"] == "estimate"} == {"fixed_rate", "flow_ratio", "nominal_power", "hourly_profile"}
    assert len(sources) == len({s["code"] for s in sources})                                                  # codes uniques
    assert not {s["code"] for s in sources} & {f["sensor"]["code"] for f in cfg["flows"] if f.get("sensor")}  # et distincts des capteurs du raccourci `sensor:`


def test_a_two_sensors_on_an_electricity_flow(cfg):
    sources = sourced(cfg)[GRID]
    assert [s["kind"] for s in sources] == ["sensor", "sensor"] and {f["resource"] for f in cfg["flows"] if f["code"] == GRID} == {"elec"}
    assert all(s["status"] == "simulated" and s["protocol"] == "simulated" for s in sources)


def test_b_one_sensor_and_two_different_estimates_on_the_boiler_electricity(cfg):
    sources = sourced(cfg)[BOILER]
    assert [s["kind"] for s in sources] == ["sensor", "estimate", "estimate"]
    nominal, profile = sources[1], sources[2]
    assert nominal["method"] == "nominal_power" and nominal["params"]["running_flow"] in {f["code"] for f in cfg["flows"]}
    assert profile["method"] == "hourly_profile" and "total_per_day" in profile["params"]
    assert len(profile["params"]["weekday"]) == len(profile["params"]["weekend"]) == 24


def test_c_an_air_flow_not_equipped_has_only_estimates_a_ratio_and_a_scheduled_fixed_rate(cfg):
    sources = sourced(cfg)[AIR]
    assert {s["kind"] for s in sources} == {"estimate"}
    assert [s["method"] for s in sources] == ["flow_ratio", "fixed_rate"]
    assert sources[0]["params"]["flow"] != AIR and sources[1]["params"]["schedule"]
    assert next(f for f in cfg["flows"] if f["code"] == AIR)["resource"] == "air"


def test_d_a_water_flow_has_a_manual_source_read_from_a_meter_index(cfg, sim):
    sources = sourced(cfg)[WATER]
    manual = [s for s in sources if s["kind"] == "manual"]
    assert len(manual) == 1 and manual[0]["params"]["distribute"] == "profile"
    anchored = [s for s in sources if s["kind"] == "estimate" and s["params"].get("anchor") == manual[0]["code"]]
    assert len(anchored) == 1 and anchored[0]["method"] == "hourly_profile"
    assert next(f for f in cfg["flows"] if f["code"] == WATER)["resource"] == "eau_brute"
    assert manual[0]["code"] in sim["manual_readings"]                                                       # le simulateur « lit » le compteur


def test_e_a_planned_sensor_never_serves_and_an_estimate_stands_in(cfg, sim):
    sources = sourced(cfg)[OSMOSIS]
    assert [(s["kind"], s["status"] if s["kind"] == "sensor" else None) for s in sources] == [("sensor", "planned"), ("estimate", None)]
    assert sources[0]["code"] not in sensor_models(cfg, sim)                                                 # pas posé : jamais simulé


def test_sensors_that_feed_the_tank_and_silo_models_do_not_distort_their_levels(cfg, sim):
    """Niveaux de la citerne et des silos : calculés à partir des sorties lues par ces capteurs (storage.py, tank_sim.py). Les stocks livrés ont leur propre
    réglage d'écart (`tanks.*.meter_bias`) : leur capteur de sortie est donc SANS biais ; les silos pré-expansés (niveau calculé) ont le MÊME biais à l'entrée et à la
    sortie, pour que ce niveau ne dérive pas tout seul."""
    def sensor_of(frm, to):
        flow = next(f for f in cfg["flows"] if f["from"] == frm and f["to"] == to and f["resource"] != "chaleur")
        return next(s["code"] for s in flow["sources"] if s["kind"] == "sensor" and s["protocol"] == "simulated")
    for frm, to in (("citerne_mazout", "chaudiere"), ("silo_pse_brut", "premousseur")):
        assert sim["sensors"][sensor_of(frm, to)].get("bias", 0) == 0, frm
    assert sim["sensors"][sensor_of("premousseur", "silo_pse")]["bias"] == sim["sensors"][sensor_of("silo_pse", "formeuse")]["bias"]
    assert all(f.get("mode") != "computed" for f in cfg["flows"] if f.get("sources"))


def test_every_source_is_named_in_the_three_languages_and_the_file_says_its_values_are_fictitious(cfg):
    for code, source in by_code(cfg).items():
        assert isinstance(source.get("name"), dict) and {"en", "fr", "it"} <= set(source["name"]), code
    text = (ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8")
    block = text[text.index("(a) DEUX capteurs"):]
    assert len(re.findall(r"FICTIVE|fictif", block)) >= 5                                                   # chaque groupe d'estimations dit que ses valeurs sont des exemples


def test_the_simulation_file_only_configures_known_simulated_sensors_and_has_a_past_and_an_open_outage(cfg, sim):
    assert set(sim["sensors"]) == set(sensor_models(cfg, sim))
    assert set(sim["manual_readings"]) <= {s["code"] for s in by_code(cfg).values() if s["kind"] == "manual"}
    grid = sim["sensors"]["cpt_reseau"]["outages"]
    assert any("hours" in o for o in grid) and any("hours" not in o and "until" not in o for o in grid)       # une panne passée, une sans fin (bascule ouverte)


# --------------------------------------------------------------------- simulation complète sur une base de test
@pytest.fixture(scope="module")
def conn():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("TRUNCATE storage_refill, storage_reading, flow_source_event, flow_source_reading, flow_source_value, flow_source, measurement, price_hourly, "
                  "sensor, conversion, tariff_period, tariff, flow, entity, zone, price_series, resource, site, config_load RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, read_config(ROOT / "config" / "usine_demo.yaml"))
        yield c


NOW = dt.datetime(2026, 11, 18, 9, 30, tzinfo=TZ)                                                           # « maintenant » de la simulation : 28 jours d'historique
DAYS = 28


@pytest.fixture(scope="module")
def simulated(conn, cfg, sim):
    conn.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")
    clock = lambda: NOW.astimezone(UTC)
    LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, days=DAYS, clock=clock)).tick(conn)
    first = dt.datetime.combine(NOW.date() - dt.timedelta(days=DAYS), dt.time(0), tzinfo=TZ).astimezone(UTC)
    end = NOW.replace(minute=0).astimezone(UTC)
    timestamps, truth = generate(cfg, sim, first, end)
    return timestamps, truth


@needs_db
def test_the_eight_flows_resolve_to_a_reference_with_the_expected_source_mix(conn, cfg, simulated):
    kinds = dict(conn.execute("SELECT kind, count(*) FROM flow_source GROUP BY kind").fetchall())
    in_file = [src["kind"] for sources in sourced(cfg).values() for src in sources]
    assert kinds == {k: in_file.count(k) for k in ("sensor", "estimate", "manual")} and kinds["estimate"] == 10 and kinds["manual"] == 1
    mix = {}
    for code, source, origin, n in conn.execute("""SELECT f.code, s.code, m.origin, count(*) FROM measurement m JOIN flow f USING (flow_id)
                                                   JOIN flow_source s ON s.source_id = m.source_id GROUP BY 1, 2, 3"""):
        mix.setdefault(code, {})[source] = (origin, n)
    assert set(mix[GRID]) == {"cpt_reseau", "cpt_reseau_secours"} and mix[GRID]["cpt_reseau"][0] == "simulated" and mix[GRID]["cpt_reseau"][1] > 600
    assert set(mix[BOILER]) == {"cpt_chaudiere_elec", "est_chaudiere_nominale"} and mix[BOILER]["est_chaudiere_nominale"][0] == "computed"
    assert set(mix[AIR]) == {"est_air_formeuse_ratio", "est_air_formeuse_fixe"} and mix[AIR]["est_air_formeuse_fixe"][1] == 4         # 4 h de coupure de la passerelle le 23/10 : plus d'électricité de la formeuse, donc plus de ratio
    assert set(mix[OSMOSIS]) == {"est_osmosee_mazout"}                  # flux non équipés : estimations seules
    assert set(mix[WATER]) == {"rel_eau_ville_index", "est_eau_ville_fixe"} and mix[WATER]["rel_eau_ville_index"][0] == "manual"
    # le capteur planifié n'a jamais de valeur ; les estimations qui ne servent pas de référence sont calculées quand même (comparaison)
    assert conn.execute("SELECT count(*) FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = 'cpt_eau_osmosee'").fetchone()[0] == 0
    computed = {c for (c,) in conn.execute("SELECT DISTINCT s.code FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE v.origin = 'computed'")}
    assert computed == {"est_chaudiere_nominale", "est_chaudiere_profil", "est_air_formeuse_ratio", "est_air_formeuse_fixe", "est_eau_ville_fixe",
                        "est_eau_ville_profil", "est_osmosee_mazout", "est_air_premousseur_ratio", "est_eau_douce_ratio", "est_circuit_aller_ratio"}


@needs_db
def test_each_estimate_is_plausible_against_the_simulated_truth(conn, simulated):
    """Chaque estimation à ±25 % de la quantité physique simulée, sur les heures où elle existe (total sur 28 jours)."""
    timestamps, truth = simulated
    index = {t: i for i, t in enumerate(timestamps)}
    rows = conn.execute("""SELECT s.code, f.code, v.ts, v.quantity FROM flow_source_value v JOIN flow_source s USING (source_id) JOIN flow f USING (flow_id)
                           WHERE s.kind = 'estimate'""").fetchall()
    series = {}
    for source, flow, ts, quantity in rows:
        if ts.astimezone(UTC) in index:
            series.setdefault((source, flow), []).append((quantity, truth[flow][index[ts.astimezone(UTC)]]))
    assert len(series) == 10
    for (source, _), pairs in series.items():
        assert len(pairs) > 24 * 20, source
        ratio = sum(e for e, _ in pairs) / sum(t for _, t in pairs)
        # le profil de la chaudière (115 kWh par jour pour environ 92 réels) est VOLONTAIREMENT trop haut : c'est la dérive de la démo (NOTES_H.md §11.1)
        assert 0.75 <= ratio <= (1.35 if source == "est_chaudiere_profil" else 1.25), (source, ratio)
    for source in ("est_chaudiere_nominale", "est_air_formeuse_ratio", "est_osmosee_mazout"):                    # les estimations les plus fines : à ±10 %
        pairs = series[next(k for k in series if k[0] == source)]
        assert abs(sum(e for e, _ in pairs) / sum(t for _, t in pairs) - 1) <= 0.10, source


@needs_db
def test_the_reference_of_the_sensor_flows_stays_close_to_the_truth_even_after_the_switch(conn, simulated):
    timestamps, truth = simulated
    index = {t: i for i, t in enumerate(timestamps)}
    for flow, tolerance in ((GRID, 0.03), (BOILER, 0.03)):
        rows = conn.execute("SELECT m.ts, m.quantity FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.source_id IS NOT NULL", (flow,)).fetchall()
        got = sum(q for _, q in rows)
        want = sum(truth[flow][index[t.astimezone(UTC)]] for t, _ in rows)
        assert abs(got / want - 1) <= tolerance, flow


@needs_db
def test_the_events_show_the_past_outages_closed_and_the_ongoing_ones_open(conn, simulated):
    rows = conn.execute("""SELECT f.code, s.code, e.started_at, e.ended_at, e.detail->>'fallback_to' FROM flow_source_event e JOIN flow f USING (flow_id)
                           JOIN flow_source s USING (source_id) WHERE e.kind = 'fallback' ORDER BY e.started_at""").fetchall()
    local = lambda *a: dt.datetime(*a, tzinfo=TZ).astimezone(UTC)
    closed = [(r[0], r[1], r[2], r[3], r[4]) for r in rows if r[3] is not None]
    assert (GRID, "cpt_reseau", local(2026, 11, 3, 8), local(2026, 11, 3, 15), "cpt_reseau_secours") in closed
    assert (BOILER, "cpt_chaudiere_elec", local(2026, 11, 5, 9), local(2026, 11, 5, 17), "est_chaudiere_nominale") in closed
    assert len([r for r in closed if r[0] == BOILER]) >= 2                                                    # la panne du 5/11 et celle tirée au hasard le 4/11
    still_open = sorted((r[0], r[1], r[4]) for r in rows if r[3] is None)
    assert (GRID, "cpt_reseau", "cpt_reseau_secours") in still_open                                         # panne sans fin : bascule en cours sur le secours
    assert (WATER, "rel_eau_ville_index", "est_eau_ville_fixe") in still_open                               # relevé du lundi passé : en attente du prochain
    assert len(still_open) == 2
    # une panne du compteur de secours seul ne change pas la référence : aucun événement
    assert not [r for r in rows if r[1] == "cpt_reseau_secours"]


@needs_db
def test_the_demo_shows_two_open_drifts_and_one_closed_recalibration(conn, simulated):
    """NOTES_H.md §11.1 : le profil horaire de la chaudière (115 kWh par jour) est volontairement trop haut pour le compteur (environ 97) : écart d'environ
    19 % sur 24 h, au-delà des 15 % tolérés par défaut. NOTES_K.md : une seconde dérive ouverte (ratio d'air périmé face au capteur posé le 28/10) et une
    dérive FERMÉE (compteur d'eau douce encrassé le 4/11 puis recalibré le 13/11 : l'estimation par ratio s'écarte de -20 % du 5/11 au 14/11, puis revient)."""
    rows = conn.execute("""SELECT f.code, s.code, e.started_at, e.ended_at, e.detail FROM flow_source_event e JOIN flow f USING (flow_id)
                           JOIN flow_source s USING (source_id) WHERE e.kind = 'drift' ORDER BY e.started_at, f.code""").fetchall()
    opened = {(r[0], r[1]): r for r in rows if r[3] is None}
    assert set(opened) == {(BOILER, "est_chaudiere_profil"), (AIR_PRE, "est_air_premousseur_ratio")}
    detail = opened[(BOILER, "est_chaudiere_profil")][4]
    assert detail["against"] == "cpt_chaudiere_elec" and detail["tolerance_pct"] == 15 and 15 < detail["gap_pct"] < 25
    detail = opened[(AIR_PRE, "est_air_premousseur_ratio")][4]
    assert detail["against"] == "cpt_air_premousseur" and 15 < detail["gap_pct"] < 30                    # estimation trop haute de ~22 % face au capteur
    # dérive fermée : le compteur d'eau douce lisait 30 % de trop du 4/11 au 13/11, l'estimation par ratio paraît donc 20 % trop BASSE, puis tout rentre dans l'ordre
    closed = [r for r in rows if (r[0], r[1]) == (SOFT, "est_eau_douce_ratio")]
    assert len(closed) == 1 and closed[0][3] == dt.datetime(2026, 11, 14, 9, tzinfo=TZ)                   # une journée entière après le recalibrage (8 h) : constat de la fin
    assert closed[0][4]["against"] == "cpt_eau_douce_osmoseur" and -25 < closed[0][4]["gap_pct"] < -15
    assert dt.datetime(2026, 11, 4, tzinfo=TZ) < closed[0][2] < dt.datetime(2026, 11, 7, tzinfo=TZ)          # constatée 25 h après l'encrassement du 4/11 8 h
    # aucune dérive sur les compteurs réseau (principal en panne sans fin : bascule ; secours à 2 % du principal) ni sur l'estimation de puissance nominale
    assert not [r for r in rows if r[1] in ("est_chaudiere_nominale", "cpt_reseau_secours", "cpt_reseau")]


@needs_db
def test_the_meter_index_is_read_every_monday_and_matches_the_physical_consumption(conn, simulated):
    timestamps, truth = simulated
    readings = conn.execute("""SELECT r.ts, r.index_value FROM flow_source_reading r JOIN flow_source s USING (source_id)
                               WHERE s.code = 'rel_eau_ville_index' ORDER BY r.ts""").fetchall()
    assert [r[0].astimezone(TZ).strftime("%a %H") for r in readings] == ["Mon 08"] * len(readings) and len(readings) >= 4
    index = {t: i for i, t in enumerate(timestamps)}
    for (t0, v0), (t1, v1) in zip(readings, readings[1:]):
        a, b = index.get(t0.astimezone(UTC)), index.get(t1.astimezone(UTC))
        if a is not None and b is not None:
            assert v1 - v0 == pytest.approx(sum(truth[WATER][a:b]), abs=0.11)


@needs_db
def test_the_command_line_writes_the_same_kind_of_data_and_a_replay_changes_nothing(conn, cfg, sim, capsys):
    """`flowmon simulate` (lot) : valeurs de capteurs, relevés, référence, événements ; le rejouer ne change rien."""
    conn.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")
    args = ["--database-url", URL, "simulate", "--start", "2026-11-02", "--end", "2026-11-06"]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert f"Flux à sources ({len(sourced(cfg))})" in out and "7 flux calculés x 96 heures" in out and "SANS source" not in out
    def state():
        return [conn.execute(sql).fetchall() for sql in (
            "SELECT f.code, m.ts, m.quantity, m.origin, m.source_id FROM measurement m JOIN flow f USING (flow_id) ORDER BY 1, 2",
            "SELECT source_id, ts, quantity, origin FROM flow_source_value ORDER BY 1, 2",
            "SELECT source_id, ts, index_value FROM flow_source_reading ORDER BY 1, 2",
            "SELECT flow_id, source_id, started_at, ended_at FROM flow_source_event ORDER BY 1, 2, 3")]
    first = state()
    assert [r[2] for r in first[3]] and conn.execute("SELECT count(*) FROM flow_source_event WHERE ended_at IS NOT NULL").fetchone()[0] >= 3
    assert main(args) == 0
    assert state() == first
    # les flux calculés (pertes) : la vérité, telle quelle ; aucun flux mesuré n'est écrit directement
    ts, truth = generate(cfg, sim, dt.datetime(2026, 11, 2, tzinfo=TZ).astimezone(UTC), dt.datetime(2026, 11, 6, tzinfo=TZ).astimezone(UTC))
    rows = conn.execute("""SELECT f.code, array_agg(m.quantity ORDER BY m.ts) FROM measurement m JOIN flow f USING (flow_id)
                           WHERE m.source_id IS NULL AND m.origin = 'simulated' GROUP BY 1""").fetchall()
    assert len(rows) == 7 and all(q == truth[code] for code, q in rows)
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE m.source_id IS NULL AND f.measurement_mode <> 'computed'").fetchone()[0] == 0


@needs_db
def test_replaying_a_base_made_before_the_sources_replaces_the_old_direct_values(conn, cfg, sim):
    """Une base d'avant les sources contient la vérité de ces flux dans `measurement` (mesure directe) : `flowmon simulate` la retire pour que la référence vienne des sources."""
    conn.execute("TRUNCATE measurement, price_hourly, storage_reading, storage_refill, flow_source_value, flow_source_reading, flow_source_event")
    ts, truth = generate(cfg, sim, dt.datetime(2026, 11, 2, tzinfo=TZ).astimezone(UTC), dt.datetime(2026, 11, 4, tzinfo=TZ).astimezone(UTC))
    conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, origin) SELECT t, f.flow_id, 1.0, 'simulated'
                    FROM flow f, unnest(%s::timestamptz[]) AS t WHERE f.code = ANY(%s)""", (ts, [GRID, "tableau_elec>formeuse:elec"]))     # le second n'avait aucune source avant NOTES_L.md §A
    assert main(["--database-url", URL, "simulate", "--start", "2026-11-02", "--end", "2026-11-04"]) == 0
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.source_id IS NULL", (GRID,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = %s AND m.source_id IS NOT NULL", (GRID,)).fetchone()[0] > 40
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = 'tableau_elec>formeuse:elec' AND m.source_id IS NULL").fetchone()[0] == 0
