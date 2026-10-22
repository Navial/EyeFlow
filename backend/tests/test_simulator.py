"""Tests du simulateur : bilans physiques, pertes, horaires, reproductibilité (sans base de données)."""
import copy
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from flowmon.config import read_config
from flowmon.simulator import SimulationError, generate, load_sim_config

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TOL = 1e-3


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
    assert set(series) == {f["code"] for f in cfg["flows"]}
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
    code = next(iter(a))
    assert c[code][: len(ts_a) - offset] == a[code][offset:]        # même valeur pour la même heure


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
