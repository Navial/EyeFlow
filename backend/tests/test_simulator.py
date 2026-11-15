"""Tests du simulateur : bilans physiques, pertes, horaires, reproductibilité (sans base de données)."""
import copy
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from flowmon.config import read_config
from flowmon.simulator import SimulationError, generate, generate_prices, load_sim_config

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TOL = 1e-3


def sim_flows(cfg):
    """Flux qui ont un modèle de simulation : tous sauf la livraison de mazout, déduite du niveau de la citerne (storage.py)."""
    return [f for f in cfg["flows"] if f["to"] != "citerne_mazout"]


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
        assert q("fournisseur_pse", "premousseur", "polystyrene")[i] == pytest.approx(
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
