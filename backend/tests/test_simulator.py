"""Tests du simulateur : bilans physiques, pertes, horaires, reproductibilité (sans base de données)."""
import copy
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from flowmon.config import read_config
from flowmon.simulator import (SimulationError, generate, generate_prices, generate_sensor_values, load_sim_config, manual_indices,
                               manual_reading_times, manual_sources, sensor_is_mute, sensor_models, sourced_flows, split_series, unsourced_measured_flows)

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TOL = 1e-3


def sim_flows(cfg):
    """Flux qui ont un modèle de simulation : tous sauf les livraisons (mazout, billes), déduites du niveau du stock (storage.py)."""
    deliveries = {("fournisseur_mazout", "citerne_mazout"), ("fournisseur_pse", "silo_pse_brut"), ("fournisseur_sel", "stock_sel")}
    return [f for f in cfg["flows"] if (f["from"], f["to"]) not in deliveries]


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture(scope="module")
def run(cfg, sim):
    """Du vendredi 23 au lundi 26 octobre 2026 (inclut le week-end et le passage à l'heure d'hiver)."""
    timestamps, series = generate(cfg, sim, dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 27, tzinfo=UTC))
    key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}

    def q(origin, dest, resource):
        return series[key[(origin, dest, resource)]]

    return timestamps, series, q


def test_every_flow_is_simulated_with_one_value_per_hour(cfg, run):
    timestamps, series, _ = run
    assert len(timestamps) == 96
    assert set(series) == {f["code"] for f in sim_flows(cfg)}
    assert all(len(values) == 96 for values in series.values())


def test_quantities_are_never_negative(run):
    _, series, _ = run
    assert all(v >= 0 for values in series.values() for v in values)


def test_electricity_balance_at_the_distribution_board(run):
    timestamps, _, q = run
    machines = [q("tableau_elec", m, "elec") for m in ("compresseur", "chaudiere", "osmoseur", "premousseur", "formeuse")]
    for i in range(len(timestamps)):
        supplied = q("panneau_solaire", "tableau_elec", "elec")[i] + q("reseau_elec", "tableau_elec", "elec")[i]
        assert supplied == pytest.approx(sum(m[i] for m in machines), abs=TOL)


def test_water_balances(run):
    timestamps, _, q = run
    for i in range(len(timestamps)):
        raw = q("eau_ville", "adoucisseur", "eau_brute")[i] + q("eau_pluie", "adoucisseur", "eau_brute")[i]
        softened_out = (q("adoucisseur", "osmoseur", "eau_douce")[i] + q("adoucisseur", "radiateur", "eau_douce")[i]
                        + q("adoucisseur", "egout", "eau_sale")[i])
        assert raw == pytest.approx(softened_out, abs=TOL)
        assert q("adoucisseur", "osmoseur", "eau_douce")[i] == pytest.approx(
            q("osmoseur", "chaudiere", "eau_osmosee")[i] + q("osmoseur", "egout", "eau_sale")[i], abs=TOL)
        assert q("adoucisseur", "radiateur", "eau_douce")[i] + q("formeuse", "radiateur", "eau_douce")[i] \
            == pytest.approx(q("radiateur", "formeuse", "eau_douce")[i], abs=TOL)


def test_production_follows_the_schedule(run):
    timestamps, _, q = run
    for i, ts in enumerate(timestamps):
        local = ts.astimezone(TZ)
        steam = q("chaudiere", "formeuse", "vapeur")[i]
        if local.isoweekday() == 7:
            assert steam == 0                      # dimanche : usine à l'arrêt
        elif local.isoweekday() <= 5 and local.hour == 10:
            assert steam > 100                     # semaine, en journée : production
        elif local.hour == 3:
            assert steam == 0                      # nuit : arrêt


def test_air_leaks_and_boiler_standby_never_stop(run):
    timestamps, _, q = run
    sunday_3am = next(i for i, ts in enumerate(timestamps)
                      if ts.astimezone(TZ).isoweekday() == 7 and ts.astimezone(TZ).hour == 3)
    assert q("compresseur", "formeuse", "air")[sunday_3am] == 0
    assert q("compresseur", "fuites_air", "air")[sunday_3am] > 25
    assert q("tableau_elec", "compresseur", "elec")[sunday_3am] > 5
    assert q("citerne_mazout", "chaudiere", "mazout")[sunday_3am] > 0


def test_solar_is_zero_at_night_and_positive_at_noon(run, sim):
    timestamps, _, q = run
    solar = [q("panneau_solaire", "tableau_elec", "elec")[i] + q("panneau_solaire", "reseau_elec", "elec")[i]
             for i in range(len(timestamps))]
    for i, ts in enumerate(timestamps):
        hour = ts.astimezone(TZ).hour
        if hour in (0, 1, 2, 3, 22, 23):
            assert solar[i] == 0
    assert max(solar) > 5
    assert max(solar) <= sim["solar"]["kwp"]


def test_surplus_is_injected_only_when_solar_exceeds_consumption(run):
    timestamps, _, q = run
    for i in range(len(timestamps)):
        if q("panneau_solaire", "reseau_elec", "elec")[i] > 0:
            assert q("reseau_elec", "tableau_elec", "elec")[i] == pytest.approx(0, abs=TOL)


def test_closed_day_has_no_production(cfg, sim):
    timestamps, series = generate(cfg, sim, dt.datetime(2026, 11, 10, 23, tzinfo=UTC),
                                  dt.datetime(2026, 11, 11, 23, tzinfo=UTC))       # mercredi 11 novembre, férié
    code = next(f["code"] for f in cfg["flows"] if (f["from"], f["to"], f["resource"]) == ("chaudiere", "formeuse", "vapeur"))
    assert max(series[code]) == 0


def test_same_seed_same_data_and_ranges_are_consistent(cfg, sim):
    start, end = dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 25, tzinfo=UTC)
    ts_a, a = generate(cfg, sim, start, end)
    _, b = generate(cfg, sim, start, end)
    assert a == b
    ts_c, c = generate(cfg, sim, start + dt.timedelta(hours=10), end + dt.timedelta(days=1))
    offset = ts_a.index(ts_c[0])
    for code in a:                                                   # même valeur pour la même heure,
        assert c[code][: len(ts_a) - offset] == a[code][offset:]     # y compris le prémousseur et les silos


def test_different_seed_changes_data(cfg, sim):
    other = copy.deepcopy(sim)
    other["seed"] = 7
    start, end = dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 24, tzinfo=UTC)
    assert generate(cfg, sim, start, end)[1] != generate(cfg, other, start, end)[1]


def test_compressor_efficiency_degrades_over_time(cfg, sim):
    def ratio(day):
        _, s = generate(cfg, sim, dt.datetime(*day, tzinfo=UTC), dt.datetime(day[0], day[1], day[2] + 1, tzinfo=UTC))
        key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}
        useful = sum(s[key[("compresseur", "formeuse", "air")]])
        leaks = sum(s[key[("compresseur", "fuites_air", "air")]])
        return useful / (useful + leaks)
    assert ratio((2026, 12, 15)) < ratio((2026, 3, 16))            # plus de fuites en fin d'année


def test_simulator_must_match_the_factory_config(cfg, sim):
    broken = copy.deepcopy(cfg)
    broken["flows"] = [f for f in broken["flows"] if f["resource"] != "chaleur"]
    with pytest.raises(SimulationError) as exc:
        generate(broken, sim, dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 24, tzinfo=UTC))
    assert "absents de la config" in str(exc.value)


def test_running_simulation_skips_a_flow_removed_from_the_interface(cfg, sim):
    reduced = copy.deepcopy(cfg)
    reduced["flows"] = [f for f in reduced["flows"] if f["code"] != "injection_pv"]
    _, s = generate(reduced, sim, dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 24, tzinfo=UTC), strict=False)
    assert "injection_pv" not in s and len(s) == len(sim_flows(cfg)) - 1


def test_flow_added_from_the_interface_is_left_unsimulated(cfg, sim):
    extended = copy.deepcopy(cfg)
    extended["flows"].append({"from": "tableau_elec", "to": "radiateur", "resource": "elec", "code": "nouveau", "loss": False})
    _, s = generate(extended, sim, dt.datetime(2026, 10, 23, tzinfo=UTC), dt.datetime(2026, 10, 24, tzinfo=UTC))
    assert "nouveau" not in s and len(s) == len(sim_flows(cfg))


# --------------------------------------------------------------------- chaîne du polystyrène
def local_days(timestamps):
    days = {}
    for i, ts in enumerate(timestamps):
        days.setdefault(ts.astimezone(TZ).date(), []).append(i)
    return {d: idx for d, idx in days.items() if len(idx) >= 23}       # jours complets (23, 24 ou 25 h)


def test_silo_receives_each_day_what_the_formeuses_take(run):
    timestamps, _, q = run
    produced, consumed = q("premousseur", "silo_pse", "polystyrene_preexpanse"), q("silo_pse", "formeuse", "polystyrene_preexpanse")
    days = local_days(timestamps)
    assert len(days) >= 3
    for day, idx in days.items():
        assert sum(produced[i] for i in idx) == pytest.approx(sum(consumed[i] for i in idx), abs=0.01), day
    assert sum(consumed) > 0


def test_silo_level_stays_between_empty_and_capacity(cfg, sim):
    capacity = next(f["max"] for f in cfg["flows"] if f["to"] == "silo_pse" and f["usage"] == "storage")
    level = initial = capacity / 2                                      # niveau de départ fixe : la moitié de la capacité
    start = dt.datetime(2026, 10, 18, 23, tzinfo=UTC)                  # lundi 19 octobre 00:00 local
    timestamps, series = generate(cfg, sim, start, start + dt.timedelta(days=14))
    key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}
    produced = series[key[("premousseur", "silo_pse", "polystyrene_preexpanse")]]
    consumed = series[key[("silo_pse", "formeuse", "polystyrene_preexpanse")]]
    levels = []
    for p, c in zip(produced, consumed):
        level += p - c
        levels.append(level)
    assert min(levels) >= 0 and max(levels) <= capacity
    assert max(levels) - min(levels) > 100                              # le silo se remplit et se vide vraiment
    assert abs(levels[-1] - initial) < 50   # pas de dérive : retour au niveau de départ


def test_polystyrene_mass_balances(run):
    timestamps, _, q = run
    for i in range(len(timestamps)):
        assert q("silo_pse_brut", "premousseur", "polystyrene")[i] == pytest.approx(
            q("premousseur", "silo_pse", "polystyrene_preexpanse")[i] + q("premousseur", "dechets_matiere", "polystyrene")[i], abs=TOL)
        assert q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] == pytest.approx(
            q("formeuse", "expedition", "produit_fini")[i] + q("formeuse", "dechets_matiere", "polystyrene_preexpanse")[i], abs=TOL)


def test_premousseur_runs_ahead_of_the_formeuses_and_stops_on_sunday(run):
    timestamps, _, q = run
    early = next(i for i, ts in enumerate(timestamps) if ts.astimezone(TZ).isoweekday() == 5 and ts.astimezone(TZ).hour == 5)
    assert q("premousseur", "silo_pse", "polystyrene_preexpanse")[early] > 0   # 5 h : le prémousseur tourne déjà
    assert q("silo_pse", "formeuse", "polystyrene_preexpanse")[early] == 0     # les formeuses démarrent à 6 h
    sunday = next(i for i, ts in enumerate(timestamps) if ts.astimezone(TZ).isoweekday() == 7 and ts.astimezone(TZ).hour == 10)
    assert q("premousseur", "silo_pse", "polystyrene_preexpanse")[sunday] == 0
    assert q("tableau_elec", "premousseur", "elec")[sunday] > 0                # veille : consommation résiduelle


def test_premousseur_uses_steam_air_and_electricity_in_proportion_to_its_output(run):
    timestamps, _, q = run
    produced = q("premousseur", "silo_pse", "polystyrene_preexpanse")
    steam, air = q("chaudiere", "premousseur", "vapeur"), q("compresseur", "premousseur", "air")
    total_out, total_steam, total_air = sum(produced), sum(steam), sum(air)
    assert total_steam / total_out == pytest.approx(0.45, rel=0.05)
    assert total_air / total_out == pytest.approx(0.30, rel=0.05)


def test_compressor_stays_in_a_realistic_power_range(run):
    _, _, q = run
    elec = q("tableau_elec", "compresseur", "elec")
    assert max(elec) < 40 and min(elec) > 2


# --------------------------------------------------------------------- prix de l'électricité
PRICE_START = dt.datetime(2026, 9, 30, 22, tzinfo=UTC)                  # jeudi 1er octobre 00:00 local


def test_price_series_is_simulated_hourly_and_deterministic(cfg, sim):
    ts, a = generate_prices(cfg, sim, PRICE_START, PRICE_START + dt.timedelta(days=14))
    _, b = generate_prices(cfg, sim, PRICE_START, PRICE_START + dt.timedelta(days=14))
    assert set(a) == {"spot_be"} and len(ts) == len(a["spot_be"]) == 14 * 24
    assert a == b
    ts_c, c = generate_prices(cfg, sim, PRICE_START + dt.timedelta(hours=30), PRICE_START + dt.timedelta(days=20))
    offset = ts.index(ts_c[0])
    assert c["spot_be"][: len(ts) - offset] == a["spot_be"][offset:]


def test_price_has_a_daily_shape_with_evening_peak_and_night_valley(cfg, sim):
    ts, prices = generate_prices(cfg, sim, PRICE_START, PRICE_START + dt.timedelta(days=56))
    by_hour = {h: [] for h in range(24)}
    for t, price in zip(ts, prices["spot_be"]):
        local = t.astimezone(TZ)
        if local.isoweekday() <= 5:
            by_hour[local.hour].append(price)
    mean = {h: sum(v) / len(v) for h, v in by_hour.items()}
    assert mean[18] > 1.5 * mean[3]                                      # pointe du soir >> creux de nuit
    assert mean[18] > mean[13]


def test_price_is_lower_on_weekends_and_varies_between_days(cfg, sim):
    ts, prices = generate_prices(cfg, sim, PRICE_START, PRICE_START + dt.timedelta(days=84))
    week = [p for t, p in zip(ts, prices["spot_be"]) if t.astimezone(TZ).isoweekday() <= 5]
    weekend = [p for t, p in zip(ts, prices["spot_be"]) if t.astimezone(TZ).isoweekday() >= 6]
    assert sum(weekend) / len(weekend) < sum(week) / len(week)
    daily = {}
    for t, p in zip(ts, prices["spot_be"]):
        daily.setdefault(t.astimezone(TZ).date(), []).append(p)
    means = [sum(v) / len(v) for v in daily.values()]
    assert max(means) > 1.5 * min(means)                                 # des jours chers et des jours bon marché


def test_price_is_higher_in_winter_than_in_summer(cfg, sim):
    def average(start):
        _, p = generate_prices(cfg, sim, start, start + dt.timedelta(days=28))
        return sum(p["spot_be"]) / len(p["spot_be"])
    assert average(dt.datetime(2027, 1, 5, tzinfo=UTC)) > average(dt.datetime(2026, 7, 5, tzinfo=UTC))


def test_price_dips_at_midday_on_sunny_days(cfg, sim):
    ts, prices = generate_prices(cfg, sim, PRICE_START - dt.timedelta(days=150), PRICE_START + dt.timedelta(days=60))
    from flowmon.simulator import _day_weather
    diffs_sunny, diffs_grey = [], []
    for day_start in range(0, len(ts) - 24, 24):
        local = ts[day_start].astimezone(TZ)
        if local.hour != 0 or local.isoweekday() >= 6:
            continue
        sun, _ = _day_weather(sim["seed"], local.date())
        day = {t.astimezone(TZ).hour: p for t, p in zip(ts[day_start:day_start + 24], prices["spot_be"][day_start:day_start + 24])}
        if len(day) < 24:
            continue
        ratio = day[13] / day[18]
        (diffs_sunny if sun > 0.8 else diffs_grey if sun < 0.3 else []).append(ratio)
    assert diffs_sunny and diffs_grey
    assert sum(diffs_sunny) / len(diffs_sunny) < sum(diffs_grey) / len(diffs_grey)


def test_series_without_a_model_is_skipped_and_bad_shape_is_rejected(cfg, sim):
    no_model = copy.deepcopy(sim)
    no_model["prices"] = {}
    assert generate_prices(cfg, no_model, PRICE_START, PRICE_START + dt.timedelta(days=1))[1] == {}
    bad = copy.deepcopy(sim)
    bad["prices"]["spot_be"]["shape"] = [1.0] * 12
    with pytest.raises(SimulationError):
        generate_prices(cfg, bad, PRICE_START, PRICE_START + dt.timedelta(days=1))


# --------------------------------------------------------------------- sources de valeur : capteurs simulés, pannes, relevés d'index
GRID, GRID_BACKUP, BOILER = "cpt_reseau", "cpt_reseau_secours", "cpt_chaudiere_elec"
GRID_FLOW, BOILER_FLOW = "reseau_elec>tableau_elec:elec", "tableau_elec>chaudiere:elec"
OUTAGE_START = dt.datetime(2026, 11, 3, 7, tzinfo=UTC)               # 3/11 à 8 h locale : début de la panne passée du compteur réseau principal (7 h)


@pytest.fixture(scope="module")
def sensors_run(cfg, sim):
    """Du 1er au 7 novembre 2026 (inclut la panne passée du compteur réseau, celles de la chaudière et un relevé d'index)."""
    start, end = dt.datetime(2026, 11, 1, tzinfo=UTC), dt.datetime(2026, 11, 7, tzinfo=UTC)
    timestamps, series = generate(cfg, sim, start, end)
    direct, truth = split_series(cfg, series)
    return timestamps, series, direct, truth, generate_sensor_values(cfg, sim, timestamps, truth)


# Les seuls flux mesurés de la démo qui n'ont PAS de capteur simulé : des scénarios voulus (NOTES_K.md §4), chacun a quand même une source déclarée.
NO_SIMULATED_SENSOR = {"compresseur>formeuse:air": "estimations seules (flux non équipé)", "eau_ville>adoucisseur:eau_brute": "relevé manuel + estimations",
                       "osmoseur>chaudiere:eau_osmosee": "capteur planifié + estimation", "radiateur>formeuse:eau_douce": "capteur en défaut + estimation"}


def test_every_measured_flow_of_the_demo_has_a_source_and_almost_all_a_simulated_sensor(cfg, sim):
    """RÈGLE DE LA DÉMO (NOTES_L.md §A) : pas de flux mesuré sans source ; les flux calculés (pertes, livraisons) n'en ont jamais."""
    measured = {f["code"] for f in cfg["flows"] if f.get("mode") != "computed"}
    assert set(sourced_flows(cfg)) == measured
    simulated = {s["code"]: f["code"] for f in cfg["flows"] for s in f.get("sources") or [] if s["kind"] == "sensor" and s.get("protocol") == "simulated"}
    assert measured - set(simulated.values()) == set(NO_SIMULATED_SENSOR)                      # le reste : au moins un capteur `protocol: simulated`
    # le capteur « planned » n'est pas simulé, ni le capteur `faulty` (en panne définitive : on ne lui prête aucune valeur)
    assert set(sensor_models(cfg, sim)) == set(simulated)
    assert {GRID, GRID_BACKUP, BOILER, "cpt_air_premousseur", "cpt_eau_douce_osmoseur"} <= set(simulated)
    assert set(simulated) <= set(sim["sensors"])                                                # chacun a son biais et son bruit dans le fichier de simulation
    assert all(sim["sensors"][c].get("noise", 0) > 0 for c in simulated)                        # aucun capteur parfait
    assert list(manual_sources(cfg, sim)) == ["rel_eau_ville_index"]


def test_computed_flows_keep_the_values_they_always_had_and_measured_flows_are_never_written_directly(cfg, sim, sensors_run):
    """`generate` n'a pas bougé ; `split_series` n'écrit directement que les flux calculés et garde la vérité des flux mesurés pour leurs capteurs."""
    timestamps, series, direct, truth, _ = sensors_run
    assert set(truth) == set(sourced_flows(cfg)) & set(series) and set(direct) | set(truth) == set(series) and not set(direct) & set(truth)
    assert all(direct[code] == series[code] for code in direct)
    assert {f["code"] for f in cfg["flows"] if f["code"] in direct} == {f["code"] for f in cfg["flows"] if f.get("mode") == "computed" and f["code"] in series}
    assert len(direct) == 7 and unsourced_measured_flows(cfg, series) == []


def test_a_measured_flow_without_any_source_gets_no_value_at_all(cfg, sim):
    """Pas de source, pas de valeur : un flux mesuré privé de ses sources n'est écrit nulle part (ni directement, ni par un capteur)."""
    code = "tableau_elec>formeuse:elec"
    stripped = {**cfg, "flows": [({k: v for k, v in f.items() if k != "sources"} if f["code"] == code else f) for f in cfg["flows"]]}
    timestamps, series = generate(stripped, sim, dt.datetime(2026, 11, 2, tzinfo=UTC), dt.datetime(2026, 11, 3, tzinfo=UTC))
    direct, truth = split_series(stripped, series)
    assert code in series and code not in direct and code not in truth
    assert unsourced_measured_flows(stripped, series) == [code]
    assert "cpt_formeuse_elec" not in generate_sensor_values(stripped, sim, timestamps, truth)


def test_a_sensor_reads_the_truth_with_its_bias_and_a_small_noise(cfg, sim, sensors_run):
    timestamps, _, _, truth, values = sensors_run
    for code, flow, bias, noise in ((GRID, GRID_FLOW, 0.004, 0.003), (GRID_BACKUP, GRID_FLOW, 0.025, 0.01), (BOILER, BOILER_FLOW, -0.01, 0.005)):
        pairs = [(v, t) for v, t in zip(values[code], truth[flow]) if v is not None and t > 1.0]
        assert len(pairs) > 80
        ratios = [v / t for v, t in pairs]
        assert sum(ratios) / len(ratios) == pytest.approx(1 + bias, abs=0.004)
        assert max(abs(r - (1 + bias)) for r in ratios) < 6 * noise + 1e-3            # bruit « petit » : écart-type relatif donné par le fichier
        assert all(v >= 0 for v, _ in pairs)


def test_the_two_grid_sensors_differ_but_read_the_same_physical_quantity(cfg, sim, sensors_run):
    _, _, _, truth, values = sensors_run
    both = [(a, b, t) for a, b, t in zip(values[GRID], values[GRID_BACKUP], truth[GRID_FLOW]) if a is not None and b is not None and t > 1]
    assert both and all(a != b for a, b, _ in both)
    assert sum(b for _, b, _ in both) > sum(a for a, _, _ in both)                     # le secours lit plus haut (biais de 2,5 %)


def test_the_main_grid_sensor_is_mute_for_seven_hours_on_the_planned_day_and_since_the_open_ended_outage(cfg, sim):
    ts = [dt.datetime(2026, 11, 3, 6, tzinfo=UTC) + dt.timedelta(hours=h) for h in range(12)]
    timestamps, series = generate(cfg, sim, ts[0], ts[-1] + dt.timedelta(hours=1))
    values = generate_sensor_values(cfg, sim, timestamps, split_series(cfg, series)[1])
    muted = [t for t, v in zip(timestamps, values[GRID]) if v is None]
    assert muted == [OUTAGE_START + dt.timedelta(hours=h) for h in range(7)]            # 8 h-15 h heure locale
    assert all(v is not None for v in values[GRID_BACKUP])                              # le secours, lui, répond : la bascule a de quoi se faire
    far = dt.datetime(2026, 11, 20, 0, tzinfo=UTC)                                      # panne sans fin : encore muet bien plus tard
    models = sensor_models(cfg, sim)
    assert sensor_is_mute(models[GRID], sim["seed"], GRID, far, TZ) and not sensor_is_mute(models[GRID], sim["seed"], GRID, dt.datetime(2026, 11, 10, tzinfo=UTC), TZ)


def test_outages_are_never_everywhere(cfg, sim):
    """Une panne de quelques heures sur l'historique : jamais le capteur muet en permanence (hors la panne en cours, qui date du 17/11)."""
    start, end = dt.datetime(2026, 9, 19, tzinfo=UTC), dt.datetime(2026, 11, 17, tzinfo=UTC)
    timestamps, series = generate(cfg, sim, start, end)
    values = generate_sensor_values(cfg, sim, timestamps, split_series(cfg, series)[1])
    for code in (GRID, GRID_BACKUP, BOILER):
        muted = sum(v is None for v in values[code])
        assert 0 < muted <= 24, (code, muted)                                           # quelques heures, pas des jours entiers


def test_sensor_values_hour_by_hour_equal_the_batch(cfg, sim, sensors_run):
    timestamps, _, _, truth, values = sensors_run
    for i in list(range(0, len(timestamps), 7)) + [48 + 7, 48 + 8, 4 * 24 + 9]:
        ts = timestamps[i]
        _, one = generate(cfg, sim, ts, ts + dt.timedelta(hours=1))
        single = generate_sensor_values(cfg, sim, [ts], split_series(cfg, one)[1])
        for code in values:
            assert single[code] == [values[code][i]], (code, ts)


def test_random_outages_depend_only_on_seed_sensor_and_day(cfg, sim):
    """Panne tirée au hasard : même jour, même panne, quelle que soit la plage demandée ; une autre graine en tire d'autres."""
    long_ts, long_series = generate(cfg, sim, dt.datetime(2026, 9, 19, tzinfo=UTC), dt.datetime(2026, 11, 17, tzinfo=UTC))
    long_values = generate_sensor_values(cfg, sim, long_ts, split_series(cfg, long_series)[1])[BOILER]
    day = [i for i, (t, v) in enumerate(zip(long_ts, long_values)) if v is None and t.astimezone(TZ).date() == dt.date(2026, 11, 4)]
    assert 2 <= len(day) <= 6                                                            # la panne tirée au hasard le 4/11
    short_ts, short_series = generate(cfg, sim, long_ts[day[0]] - dt.timedelta(hours=2), long_ts[day[-1]] + dt.timedelta(hours=3))
    short_values = generate_sensor_values(cfg, sim, short_ts, split_series(cfg, short_series)[1])[BOILER]
    assert [t for t, v in zip(short_ts, short_values) if v is None] == [long_ts[i] for i in day]
    other = copy.deepcopy(sim)
    other["seed"] = 7
    other_values = generate_sensor_values(cfg, other, long_ts, split_series(cfg, generate(cfg, other, long_ts[0], long_ts[-1] + dt.timedelta(hours=1))[1])[1])[BOILER]
    assert [v is None for v in other_values] != [v is None for v in long_values]


def test_planned_or_faulty_sensors_are_not_simulated_and_bad_parameters_are_rejected(cfg, sim):
    planned = copy.deepcopy(cfg)
    next(f for f in planned["flows"] if f["code"] == GRID_FLOW)["sources"][1]["status"] = "planned"
    assert GRID_BACKUP not in sensor_models(planned, sim)
    bad = copy.deepcopy(sim)
    bad["sensors"][GRID]["noise"] = -0.1
    with pytest.raises(SimulationError):
        sensor_models(cfg, bad)
    bad = copy.deepcopy(sim)
    bad["sensors"][GRID]["outages"] = [{"hours": 3}]
    with pytest.raises(SimulationError):
        sensor_models(cfg, bad)


def test_manual_readings_are_weekly_mondays_at_8_and_cover_the_start_of_the_range(cfg, sim):
    spec = sim["manual_readings"]["rel_eau_ville_index"]
    times = manual_reading_times(spec, TZ, dt.datetime(2026, 11, 3, 12, tzinfo=UTC), dt.datetime(2026, 11, 17, 12, tzinfo=UTC))
    assert [t.astimezone(TZ).strftime("%a %d/%m %H:%M") for t in times] == ["Mon 02/11 08:00", "Mon 09/11 08:00"]     # le relevé du 16/11 est OUBLIÉ (`skip` du fichier de simulation)
    assert manual_reading_times(spec, TZ, dt.datetime(2026, 11, 2, 7, tzinfo=UTC), dt.datetime(2026, 11, 9, 6, tzinfo=UTC))[0].astimezone(TZ).day == 2
    before = dt.datetime(2026, 11, 2, 6, tzinfo=UTC)                                     # 7 h locale : le relevé de 8 h n'a pas encore eu lieu
    assert manual_reading_times(spec, TZ, before, before) == [dt.datetime(2026, 10, 26, 7, tzinfo=UTC)]
    assert manual_reading_times(spec, TZ, before + dt.timedelta(hours=1), before + dt.timedelta(hours=1)) == [dt.datetime(2026, 11, 2, 7, tzinfo=UTC)]


def test_meter_index_is_cumulative_truth_whatever_the_range_asked(cfg, sim):
    spec = sim["manual_readings"]["rel_eau_ville_index"]
    flow = "eau_ville>adoucisseur:eau_brute"
    times = manual_reading_times(spec, TZ, dt.datetime(2026, 8, 31, tzinfo=UTC), dt.datetime(2026, 11, 17, tzinfo=UTC))
    full = manual_indices(cfg, sim, "rel_eau_ville_index", times)
    assert full[times[0]] == spec["start_index"] == 18420.0
    assert all(b > a for a, b in zip(list(full.values()), list(full.values())[1:]))     # index croissant
    assert manual_indices(cfg, sim, "rel_eau_ville_index", times[-2:]) == {t: full[t] for t in times[-2:]}      # même valeur, autre plage de calcul
    # la consommation entre deux relevés = la vérité de l'intervalle (au dixième de m3 près)
    a, b = times[-3], times[-2]
    _, series = generate(cfg, sim, a, b)
    assert full[b] - full[a] == pytest.approx(sum(series[flow]), abs=0.11)
