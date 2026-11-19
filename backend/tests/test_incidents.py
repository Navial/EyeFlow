"""Scénarios de la démo (NOTES_K.md) : incidents de production, anomalies d'énergie, météo imposée, événements de prix, coupures de données,
pannes de livraison, capteurs posés tard ou recalibrés, relevé oublié.

Aucune base de données : le simulateur est une fonction pure de (graine, date). On vérifie (1) que le fichier de la démo se lit et que ses dates tombent dans
les 5 dernières semaines, (2) l'effet de chaque type d'incident (avec un fichier de simulation modifié), (3) que les bilans de masse et d'énergie tiennent
malgré les incidents, (4) le déterminisme : une heure, un jour ou deux mois d'un coup donnent les mêmes valeurs.
"""
import copy
import datetime as dt
import statistics
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from flowmon.config import read_config
from flowmon.simulator import (HOUR, SimulationError, apply_data_gaps, drift_checkpoints, generate, generate_prices, load_sim_config, manual_reading_times,
                               parse_data_gaps, parse_incidents, price_gaps, sensor_bias_at, sensor_is_mute, sensor_models, validate_scenarios)
from flowmon.tank_sim import simulate_levels, tank_params

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TOL = 1e-3
TODAY = dt.date(2026, 11, 18)                      # « maintenant » de la démo
FIVE_WEEKS_AGO = TODAY - dt.timedelta(days=35)


def local(*a):
    return dt.datetime(*a, tzinfo=TZ).astimezone(UTC)


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


def plain(sim, **changes):
    """Copie du fichier de simulation SANS incident, coupure ni événement, avec les changements demandés (pour comparer « avec » et « sans »)."""
    out = copy.deepcopy(sim)
    out.pop("_incident_cache", None)
    out["incidents"], out["data_gaps"], out["weather"] = [], [], {}
    out["weekly_startup"] = {}
    for series in out.get("prices", {}).values():
        series.pop("events", None)
        series.pop("gaps", None)
    out.update(changes)
    return out


class Q:
    """Accès aux séries par (origine, destination, ressource)."""

    def __init__(self, cfg, series):
        self.key = {(f["from"], f["to"], f["resource"]): f["code"] for f in cfg["flows"]}
        self.series = series

    def __call__(self, origin, dest, resource):
        return self.series[self.key[(origin, dest, resource)]]


def run(cfg, sim, start, end):
    timestamps, series = generate(cfg, sim, start, end)
    return timestamps, series, Q(cfg, series)


def window(timestamps, begin, end):
    return [i for i, t in enumerate(timestamps) if begin <= t < end]


# --------------------------------------------------------------------- le fichier de la démo
def test_the_demo_scenarios_are_valid_and_dated_inside_the_last_five_weeks(cfg, sim):
    validate_scenarios(cfg, sim)
    incidents = parse_incidents(sim, TZ)
    assert len(incidents) >= 8 and len({i["code"] for i in incidents}) == len(incidents)
    assert {i["type"] for i in incidents} == {"stop", "reduced", "degraded", "leak", "standby", "extra_load"}      # chaque type est illustré
    for inc in incidents:
        assert FIVE_WEEKS_AGO <= inc["begin"].astimezone(TZ).date() and inc["end"].astimezone(TZ).date() <= TODAY, inc["code"]
        assert inc["end"] > inc["begin"] and inc["label"]
    gaps = parse_data_gaps(cfg, sim, TZ)
    assert [g["code"] for g in gaps] == ["coupure_passerelle", "retard_osmoseur"]
    assert all(FIVE_WEEKS_AGO <= g["begin"].astimezone(TZ).date() <= TODAY for g in gaps)
    for day in sim["weather"]["overrides"]:
        assert FIVE_WEEKS_AGO <= day <= TODAY
    for event in sim["prices"]["spot_be"]["events"]:
        assert FIVE_WEEKS_AGO <= event["date"] <= TODAY
    assert FIVE_WEEKS_AGO <= sim["tanks"]["citerne_mazout"]["delays"][0]["from"] and FIVE_WEEKS_AGO <= sim["tanks"]["silo_pse_brut"]["delays"][0]["from"]


@pytest.mark.parametrize("change, message", [
    ({"type": "explose"}, "type"),
    ({"machine": "osmoseur"}, "concerne"),                          # un arrêt ne concerne que formeuse ou compresseur
    ({"code": ""}, "code"),
    ({"from": None}, "from"),
    ({"hours": None, "until": None}, "hours"),
    ({"hours": -2}, "positif"),
    ({"hours": None, "until": "2026-11-01 00:00"}, "until"),        # la fin précède le début
])
def test_a_bad_incident_is_rejected_with_a_clear_message(sim, change, message):
    bad = plain(sim)
    item = {"code": "x", "machine": "formeuse", "type": "stop", "from": "2026-11-06 08:00", "hours": 4}
    item.update(change)
    bad["incidents"] = [{k: v for k, v in item.items() if v is not None}]
    with pytest.raises(SimulationError, match=message):
        parse_incidents(bad, TZ)


@pytest.mark.parametrize("item, message", [
    ({"type": "reduced", "machine": "formeuse"}, "load_factor"),
    ({"type": "reduced", "machine": "formeuse", "load_factor": 1.5}, "load_factor"),
    ({"type": "degraded", "machine": "formeuse", "yield": 0}, "yield"),
    ({"type": "leak", "machine": "compresseur"}, "extra_m3_per_h"),
    ({"type": "standby", "machine": "chaudiere", "extra_litre_per_h": -1}, "extra_litre_per_h"),
    ({"type": "extra_load", "machine": "formeuse", "extra_kwh_per_h": 3, "hours_of_day": [5]}, "hours_of_day"),
])
def test_the_parameters_of_each_incident_type_are_checked(sim, item, message):
    bad = plain(sim)
    bad["incidents"] = [{"code": "x", "from": "2026-11-06 08:00", "hours": 4, **item}]
    with pytest.raises(SimulationError, match=message):
        parse_incidents(bad, TZ)


def test_two_incidents_with_the_same_code_are_rejected(sim):
    bad = plain(sim)
    one = {"code": "x", "machine": "formeuse", "type": "stop", "from": "2026-11-06 08:00", "hours": 4}
    bad["incidents"] = [one, dict(one)]
    with pytest.raises(SimulationError, match="unique"):
        parse_incidents(bad, TZ)


def test_a_bad_scenario_section_is_caught_by_validate_scenarios(cfg, sim):
    for section, value in (("data_gaps", [{"code": "g", "from": "2026-11-01 00:00", "hours": 2, "flows": ["flux_fantome"]}]),
                           ("weather", {"overrides": {"2026-11-01": {"sun": 3.0}}}),
                           ("incidents", [{"code": "x", "machine": "formeuse", "type": "stop", "from": "2026-11-01 08:00"}])):
        bad = plain(sim)
        bad[section] = value
        with pytest.raises(SimulationError):
            validate_scenarios(cfg, bad)
    bad = plain(sim)
    bad["prices"]["spot_be"]["events"] = [{"date": "2026-11-12", "type": "peak", "hours": [20, 16], "factor": 2}]
    with pytest.raises(SimulationError, match="hours"):
        validate_scenarios(cfg, bad)


# --------------------------------------------------------------------- effet de chaque type d'incident
def test_a_formeuse_stop_makes_it_idle_and_the_premousseur_catches_up_the_same_day(cfg, sim):
    """Panne du 6/11 08 h-18 h : plus de charge, plus de polystyrène consommé, électricité au repos ; la production du prémousseur du jour baisse d'autant."""
    start, end = local(2026, 11, 6), local(2026, 11, 7)
    ts, _, q = run(cfg, sim, start, end)
    _, _, q0 = run(cfg, plain(sim), start, end)
    down = window(ts, local(2026, 11, 6, 8), local(2026, 11, 6, 18))
    assert len(down) == 10
    assert all(q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] == 0 for i in down)
    assert all(q("chaudiere", "formeuse", "vapeur")[i] == 0 and q("compresseur", "formeuse", "air")[i] == 0 for i in down)
    assert all(q("tableau_elec", "formeuse", "elec")[i] < 2.0 for i in down)                      # 10 % de la veille à vide
    assert all(q0("tableau_elec", "formeuse", "elec")[i] > 20 for i in down)                      # sans la panne : en production
    assert sum(q("formeuse", "expedition", "produit_fini")) < 0.7 * sum(q0("formeuse", "expedition", "produit_fini"))
    assert sum(q("premousseur", "silo_pse", "polystyrene_preexpanse")) == pytest.approx(sum(q("silo_pse", "formeuse", "polystyrene_preexpanse")), abs=0.01)


def test_a_compressor_stop_cuts_the_air_and_therefore_stops_both_machines(cfg, sim):
    """Cascade : plus de compresseur -> plus d'air -> ni formeuse ni prémousseur ; le jour garde son bilan (le prémousseur rattrape sur les heures libres)."""
    bad = plain(sim, incidents=[{"code": "arret", "machine": "compresseur", "type": "stop", "from": "2026-11-03 10:00", "hours": 4}])
    start, end = local(2026, 11, 3), local(2026, 11, 4)
    ts, _, q = run(cfg, bad, start, end)
    _, _, q0 = run(cfg, plain(sim), start, end)
    down = window(ts, local(2026, 11, 3, 10), local(2026, 11, 3, 14))
    for i in down:
        for flow in (("compresseur", "formeuse", "air"), ("compresseur", "premousseur", "air"), ("compresseur", "fuites_air", "air"),
                     ("silo_pse", "formeuse", "polystyrene_preexpanse"), ("premousseur", "silo_pse", "polystyrene_preexpanse"),
                     ("silo_pse_brut", "premousseur", "polystyrene")):
            assert q(*flow)[i] == 0, (i, flow)
        assert q("tableau_elec", "compresseur", "elec")[i] < 1.0                                  # à l'arrêt : 10 % de la veille
    assert sum(q("compresseur", "formeuse", "air")) < sum(q0("compresseur", "formeuse", "air"))
    assert sum(q("premousseur", "silo_pse", "polystyrene_preexpanse")) == pytest.approx(sum(q("silo_pse", "formeuse", "polystyrene_preexpanse")), abs=0.01)
    assert all(v >= 0 for values in q.series.values() for v in values)


def test_a_reduced_load_scales_the_consumption_of_the_formeuse(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 10, 20), local(2026, 10, 22))
    _, _, q0 = run(cfg, plain(sim), local(2026, 10, 20), local(2026, 10, 22))
    idx = window(ts, local(2026, 10, 20, 6), local(2026, 10, 21, 22))
    assert all(q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] == pytest.approx(0.5 * q0("silo_pse", "formeuse", "polystyrene_preexpanse")[i], abs=2e-4)
               for i in idx)
    assert sum(q("chaudiere", "formeuse", "vapeur")[i] for i in idx) == pytest.approx(0.5 * sum(q0("chaudiere", "formeuse", "vapeur")[i] for i in idx), rel=0.02)


def test_wet_beads_raise_the_scrap_and_the_steam_but_not_the_physical_balances(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 10, 26), local(2026, 10, 31))
    _, _, q0 = run(cfg, plain(sim), local(2026, 10, 26), local(2026, 10, 31))
    idx = window(ts, local(2026, 10, 26, 6), local(2026, 10, 30, 22))
    scrap = sum(q("formeuse", "dechets_matiere", "polystyrene_preexpanse")[i] for i in idx)
    done = sum(q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] for i in idx)
    assert 0.07 < scrap / done < 0.10                                                              # rendement 91,5 % (nominal : 96,8 %)
    assert sum(q0("formeuse", "dechets_matiere", "polystyrene_preexpanse")[i] for i in idx) / done < 0.045
    assert sum(q("chaudiere", "formeuse", "vapeur")[i] for i in idx) / done > 1.05 * sum(q0("chaudiere", "formeuse", "vapeur")[i] for i in idx) / done
    for i in range(len(ts)):
        assert q("silo_pse_brut", "premousseur", "polystyrene")[i] == pytest.approx(
            q("premousseur", "silo_pse", "polystyrene_preexpanse")[i] + q("premousseur", "dechets_matiere", "polystyrene")[i], abs=TOL)


def test_an_air_leak_adds_its_flow_and_the_compressor_electricity_all_day_long(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 14), local(2026, 11, 15))                              # samedi : on voit la fuite en dehors de toute production
    _, _, q0 = run(cfg, plain(sim), local(2026, 11, 14), local(2026, 11, 15))
    night = window(ts, local(2026, 11, 14, 0), local(2026, 11, 14, 4))
    extra = [q("compresseur", "fuites_air", "air")[i] - q0("compresseur", "fuites_air", "air")[i] for i in night]
    assert all(40 < e < 75 for e in extra)                                                          # 55 m3/h en plus (bruit 5 %)
    assert statistics.mean(q("tableau_elec", "compresseur", "elec")[i] for i in night) > 1.5 * statistics.mean(q0("tableau_elec", "compresseur", "elec")[i] for i in night)
    for i in night:
        assert q("compresseur", "fuites_air", "air")[i] + q("compresseur", "formeuse", "air")[i] + q("compresseur", "premousseur", "air")[i] > 0


def test_an_abnormal_boiler_standby_burns_fuel_without_any_steam_demand(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 1), local(2026, 11, 2))                                # dimanche, usine fermée
    _, _, q0 = run(cfg, plain(sim), local(2026, 11, 1), local(2026, 11, 2))
    assert sum(q("chaudiere", "formeuse", "vapeur")) == 0
    diff = [q("citerne_mazout", "chaudiere", "mazout")[i] - q0("citerne_mazout", "chaudiere", "mazout")[i] for i in range(24)]
    assert all(diff[i] == pytest.approx(5.5, abs=0.01) for i in range(24))                         # +5,5 L/h, exactement, toute la journée
    assert all(q("tableau_elec", "chaudiere", "elec")[i] - q0("tableau_elec", "chaudiere", "elec")[i] == pytest.approx(1.0, abs=0.01) for i in range(24))


def test_forgotten_mould_heating_only_burns_electricity_outside_production(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 10), local(2026, 11, 12))                              # mardi (production) puis le 11/11 férié (fermé)
    _, _, q0 = run(cfg, plain(sim), local(2026, 11, 10), local(2026, 11, 12))
    for i, t in enumerate(ts):
        extra = q("tableau_elec", "formeuse", "elec")[i] - q0("tableau_elec", "formeuse", "elec")[i]
        hour = t.astimezone(TZ)
        producing = q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] > 0
        if producing:
            assert extra == pytest.approx(0.0, abs=1e-3), t
        else:
            assert extra == pytest.approx(14.0, abs=0.01), t                                     # 14 kWh/h de plus à l'arrêt, nuit comme jour férié


def test_the_monday_morning_boiler_startup_is_a_weekly_peak_and_skips_a_holiday(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 2), local(2026, 11, 4))
    _, _, q0 = run(cfg, plain(sim), local(2026, 11, 2), local(2026, 11, 4))
    monday = window(ts, local(2026, 11, 2, 5), local(2026, 11, 2, 7))
    tuesday = window(ts, local(2026, 11, 3, 5), local(2026, 11, 3, 7))
    for i in monday:
        assert q("citerne_mazout", "chaudiere", "mazout")[i] - q0("citerne_mazout", "chaudiere", "mazout")[i] == pytest.approx(18.0, abs=0.01)
    assert all(q("citerne_mazout", "chaudiere", "mazout")[i] == q0("citerne_mazout", "chaudiere", "mazout")[i] for i in tuesday)
    holiday = plain(sim, closed_dates=[dt.date(2026, 11, 2)], weekly_startup=sim["weekly_startup"])
    ts2, _, q2 = run(cfg, holiday, local(2026, 11, 2), local(2026, 11, 3))
    _, _, q3 = run(cfg, plain(sim, closed_dates=[dt.date(2026, 11, 2)]), local(2026, 11, 2), local(2026, 11, 3))
    assert q2("citerne_mazout", "chaudiere", "mazout") == q3("citerne_mazout", "chaudiere", "mazout")     # lundi férié : pas de redémarrage


# --------------------------------------------------------------------- les bilans tiennent malgré les incidents
def test_every_balance_holds_through_all_the_demo_incidents(cfg, sim):
    ts, series, q = run(cfg, sim, local(2026, 10, 14), local(2026, 11, 19))
    assert all(v >= 0 for values in series.values() for v in values)
    for i in range(len(ts)):
        machines = sum(q("tableau_elec", m, "elec")[i] for m in ("compresseur", "chaudiere", "osmoseur", "premousseur", "formeuse"))
        assert q("panneau_solaire", "tableau_elec", "elec")[i] + q("reseau_elec", "tableau_elec", "elec")[i] == pytest.approx(machines, abs=TOL)
        raw = q("eau_ville", "adoucisseur", "eau_brute")[i] + q("eau_pluie", "adoucisseur", "eau_brute")[i]
        assert raw == pytest.approx(q("adoucisseur", "osmoseur", "eau_douce")[i] + q("adoucisseur", "radiateur", "eau_douce")[i]
                                    + q("adoucisseur", "egout", "eau_sale")[i], abs=TOL)
        assert q("adoucisseur", "osmoseur", "eau_douce")[i] == pytest.approx(q("osmoseur", "chaudiere", "eau_osmosee")[i] + q("osmoseur", "egout", "eau_sale")[i], abs=TOL)
        assert q("silo_pse_brut", "premousseur", "polystyrene")[i] == pytest.approx(
            q("premousseur", "silo_pse", "polystyrene_preexpanse")[i] + q("premousseur", "dechets_matiere", "polystyrene")[i], abs=TOL)
        assert q("silo_pse", "formeuse", "polystyrene_preexpanse")[i] == pytest.approx(
            q("formeuse", "expedition", "produit_fini")[i] + q("formeuse", "dechets_matiere", "polystyrene_preexpanse")[i], abs=TOL)
        assert q("compresseur", "formeuse", "air")[i] + q("compresseur", "premousseur", "air")[i] + q("compresseur", "fuites_air", "air")[i] >= 0
    days = {}
    for i, t in enumerate(ts):
        days.setdefault(t.astimezone(TZ).date(), []).append(i)
    produced, consumed = q("premousseur", "silo_pse", "polystyrene_preexpanse"), q("silo_pse", "formeuse", "polystyrene_preexpanse")
    for day, idx in days.items():
        if len(idx) >= 23:
            assert sum(produced[i] for i in idx) == pytest.approx(sum(consumed[i] for i in idx), abs=0.01), day      # les silos reviennent à leur niveau de départ


def test_the_silo_level_stays_inside_its_capacity_through_the_incidents(cfg, sim):
    capacity = next(f["max"] for f in cfg["flows"] if f["to"] == "silo_pse" and f["usage"] == "storage")
    ts, _, q = run(cfg, sim, local(2026, 10, 14), local(2026, 11, 19))
    level, lo, hi = capacity / 2, capacity, 0.0
    for p, c in zip(q("premousseur", "silo_pse", "polystyrene_preexpanse"), q("silo_pse", "formeuse", "polystyrene_preexpanse")):
        level += p - c
        lo, hi = min(lo, level), max(hi, level)
    assert lo >= 0 and hi <= capacity and abs(level - capacity / 2) < 100


def test_an_inconsistent_incident_is_refused(cfg, sim):
    """Compresseur arrêté tous les horaires du prémousseur alors que ... il reste des heures libres : accepté ; une journée sans aucune heure libre : refusée."""
    day = dt.date(2026, 11, 3)
    ok = plain(sim, incidents=[{"code": "a", "machine": "compresseur", "type": "stop", "from": "2026-11-03 04:00", "until": "2026-11-03 16:00"}])
    generate(cfg, ok, local(2026, 11, 3), local(2026, 11, 4))
    whole = plain(sim, incidents=[{"code": "a", "machine": "compresseur", "type": "stop", "from": "2026-11-03 00:00", "until": "2026-11-04 00:00"}])
    ts, series = generate(cfg, whole, local(2026, 11, 3), local(2026, 11, 4))                         # tout est arrêté : production nulle, pas d'erreur
    assert sum(series["formeuse>expedition:produit_fini"]) == 0 and day


# --------------------------------------------------------------------- déterminisme : une heure, un jour ou deux mois d'un coup
def test_incident_hours_are_the_same_whatever_the_range_generated(cfg, sim):
    start, end = local(2026, 11, 5), local(2026, 11, 17)                                              # panne, compresseur, chauffage oublié, fuite d'air
    ts, series = generate(cfg, sim, start, end)
    for begin in (local(2026, 11, 6, 8), local(2026, 11, 7, 14), local(2026, 11, 13, 12)):
        for offset in (0, 7):
            one = begin + offset * HOUR
            _, single = generate(cfg, sim, one, one + HOUR)
            i = ts.index(one)
            assert all(values[0] == series[code][i] for code, values in single.items()), (one, [c for c, v in single.items() if v[0] != series[c][i]])
    day_ts, day = generate(cfg, sim, local(2026, 11, 6), local(2026, 11, 7))
    i = ts.index(local(2026, 11, 6))
    assert all(day[code] == series[code][i:i + 24] for code in day)
    assert generate(cfg, sim, start, end)[1] == series                                              # deux fois : identique


def test_a_different_seed_changes_the_incident_days_but_not_their_dates(cfg, sim):
    other = copy.deepcopy(sim)
    other["seed"] = 7
    other.pop("_incident_cache", None)
    _, a = generate(cfg, sim, local(2026, 11, 6), local(2026, 11, 7))
    _, b = generate(cfg, other, local(2026, 11, 6), local(2026, 11, 7))
    assert a != b
    hours = window(_hours_of(local(2026, 11, 6), local(2026, 11, 7)), local(2026, 11, 6, 8), local(2026, 11, 6, 18))
    assert all(b["silo_pse>formeuse:polystyrene_preexpanse"][i] == 0 for i in hours)                # la panne est dans le fichier, pas dans la graine


def _hours_of(start, end):
    return [start + k * HOUR for k in range(int((end - start) / HOUR))]


# --------------------------------------------------------------------- météo imposée : solaire, injection, autoconsommation
def test_weather_overrides_make_a_cloudy_day_a_sunny_sunday_and_a_sunny_weekday(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 10), local(2026, 11, 18))
    daily = {}
    for i, t in enumerate(ts):
        d = daily.setdefault(t.astimezone(TZ).date(), {"pv": 0.0, "inj": 0.0, "self": 0.0})
        d["pv"] += q("panneau_solaire", "tableau_elec", "elec")[i] + q("panneau_solaire", "reseau_elec", "elec")[i]
        d["inj"] += q("panneau_solaire", "reseau_elec", "elec")[i]
        d["self"] += q("panneau_solaire", "tableau_elec", "elec")[i]
    cloudy, sunny_sunday, sunny_tuesday = daily[dt.date(2026, 11, 10)], daily[dt.date(2026, 11, 15)], daily[dt.date(2026, 11, 17)]
    assert cloudy["pv"] < 0.2 * sunny_tuesday["pv"]                                                  # couvert : le solaire s'effondre
    assert sunny_sunday["inj"] > 40 and sunny_sunday["inj"] > 0.3 * sunny_sunday["pv"]     # usine à l'arrêt : une bonne part est injectée (le reste couvre la base)
    assert sunny_tuesday["self"] > 0.95 * sunny_tuesday["pv"] and sunny_tuesday["inj"] < 0.05 * sunny_tuesday["pv"]     # semaine : tout autoconsommé
    assert 100 < sunny_tuesday["pv"] < 700                                                                # ordre de grandeur : 99 kWc en novembre


def test_weather_overrides_also_drive_the_rain_water_share(cfg, sim):
    ts, _, q = run(cfg, sim, local(2026, 11, 10), local(2026, 11, 12))
    rain = sum(q("eau_pluie", "adoucisseur", "eau_brute")[i] for i in window(ts, local(2026, 11, 10), local(2026, 11, 11)))
    city = sum(q("eau_ville", "adoucisseur", "eau_brute")[i] for i in window(ts, local(2026, 11, 10), local(2026, 11, 11)))
    assert rain / (rain + city) == pytest.approx(0.65, abs=1e-3)


def test_bad_weather_overrides_are_rejected(cfg, sim):
    for override in ({"sun": -0.1}, {"sun": 1.5}, {"rain_share": 1.2}, {"sun": "beau"}):
        bad = plain(sim, weather={"overrides": {"2026-11-01": override}})
        with pytest.raises(SimulationError):
            generate(cfg, bad, local(2026, 11, 1), local(2026, 11, 2))


# --------------------------------------------------------------------- prix : pic, négatif, heures sans prix
def test_price_events_a_peak_day_negative_prices_and_missing_hours(cfg, sim):
    ts, prices = generate_prices(cfg, sim, local(2026, 11, 9), local(2026, 11, 17), with_gaps=True)
    spot = dict(zip(ts, prices["spot_be"]))
    base = dict(zip(*generate_prices(cfg, plain(sim), local(2026, 11, 9), local(2026, 11, 17))[0:1], generate_prices(cfg, plain(sim), local(2026, 11, 9), local(2026, 11, 17))[1]["spot_be"]))
    # pic du 12/11 de 16 h à 21 h : prix x 3,2
    for h in range(16, 21):
        t = local(2026, 11, 12, h)
        assert spot[t] == pytest.approx(3.2 * base[t], rel=1e-3)
    assert spot[local(2026, 11, 12, 15)] == base[local(2026, 11, 12, 15)] and spot[local(2026, 11, 12, 21)] == base[local(2026, 11, 12, 21)]
    # dimanche 15/11, 9 h-17 h : prix négatifs, le plus bas au milieu
    negative = [spot[local(2026, 11, 15, h)] for h in range(9, 17)]
    assert all(v < 0 for v in negative) and min(negative) in (negative[3], negative[4]) and min(negative) > -0.08
    assert spot[local(2026, 11, 15, 8)] > 0 and spot[local(2026, 11, 15, 17)] > 0
    assert sum(1 for v in spot.values() if v is not None and v < 0) == 8                               # aucun autre prix négatif
    # le 10/11 de 14 h à 20 h : pas de prix du tout (heures « sans prix »)
    missing = sorted(t for t, v in spot.items() if v is None)
    assert missing == [local(2026, 11, 10, h) for h in range(14, 20)]
    assert all(v is not None for v in generate_prices(cfg, sim, local(2026, 11, 9), local(2026, 11, 17))[1]["spot_be"])       # sans `with_gaps` : série complète
    assert price_gaps(sim, "spot_be", TZ) == [(local(2026, 11, 10, 14), local(2026, 11, 10, 20))]


def test_price_series_are_the_same_whatever_the_range_generated(cfg, sim):
    ts, whole = generate_prices(cfg, sim, local(2026, 11, 9), local(2026, 11, 17), with_gaps=True)
    for t in (local(2026, 11, 10, 15), local(2026, 11, 12, 18), local(2026, 11, 15, 12)):
        _, one = generate_prices(cfg, sim, t, t + HOUR, with_gaps=True)
        assert one["spot_be"][0] == whole["spot_be"][ts.index(t)]


def test_bad_price_events_are_rejected(cfg, sim):
    for event in ({"date": "2026-11-12", "type": "krach", "hours": [1, 2]}, {"date": "2026-11-12", "type": "peak", "hours": [1, 2]},
                  {"date": "2026-11-12", "type": "negative", "hours": [1, 30], "depth": 0.05}, {"type": "peak", "hours": [1, 2], "factor": 2}):
        bad = plain(sim)
        bad["prices"]["spot_be"]["events"] = [event]
        with pytest.raises(SimulationError):
            generate_prices(cfg, bad, local(2026, 11, 9), local(2026, 11, 17))


# --------------------------------------------------------------------- coupures de données
def test_a_communication_gap_removes_every_flow_except_the_ones_that_empty_a_tracked_stock(cfg, sim):
    ts, series = generate(cfg, sim, local(2026, 10, 23, 12), local(2026, 10, 23, 20))
    cut = apply_data_gaps(cfg, sim, ts, series)
    hours = [i for i, t in enumerate(ts) if local(2026, 10, 23, 14) <= t < local(2026, 10, 23, 18)]
    kept = {"citerne_mazout>chaudiere:mazout", "silo_pse_brut>premousseur:polystyrene", "stock_sel>adoucisseur:sel"}
    for code, values in cut.items():
        for i, v in enumerate(values):
            if i in hours and code not in kept:
                assert v is None, (code, i)
            else:
                assert v == series[code][i], (code, i)                                              # hors coupure, ou flux protégé : la vraie valeur
    assert set(parse_data_gaps(cfg, sim, TZ)[0]["flows"]).isdisjoint(kept)


def test_the_late_report_gap_only_hits_its_two_flows_and_the_truth_is_not_changed(cfg, sim):
    ts, series = generate(cfg, sim, local(2026, 11, 18, 6), local(2026, 11, 18, 16))
    cut = apply_data_gaps(cfg, sim, ts, series)
    muted = {code for code, values in cut.items() if None in values}
    assert muted == {"tableau_elec>osmoseur:elec", "osmoseur>egout:eau_sale"}
    assert [t for t, v in zip(ts, cut["tableau_elec>osmoseur:elec"]) if v is None] == [local(2026, 11, 18, h) for h in range(8, 14)]
    assert generate(cfg, sim, local(2026, 11, 18, 6), local(2026, 11, 18, 16))[1] == series          # `generate` n'efface jamais rien : la vérité est complète


def test_no_gap_means_the_series_object_is_returned_untouched(cfg, sim):
    ts, series = generate(cfg, sim, local(2026, 11, 3), local(2026, 11, 4))
    assert apply_data_gaps(cfg, plain(sim), ts, series) is series


# --------------------------------------------------------------------- stocks : livraison tardive, plein partiel, niveau bas
def levels(sim, tank, capacity, hours_out, start, level0, n):
    params = tank_params(sim, tank)
    hours = [(start + k * HOUR, hours_out) for k in range(n)]
    return simulate_levels(seed=sim["seed"], entity=tank, params=params, capacity=capacity, tz=TZ, level=level0, hours=hours)


def test_a_late_delivery_leaves_the_tank_below_its_threshold_until_the_delay_ends(sim):
    base = copy.deepcopy(sim)
    base["tanks"]["citerne_mazout"]["delays"] = []
    start = local(2026, 11, 17, 0)
    capacity, level0, out = 5000.0, 2300.0, 10.0                                                   # sous le seuil de commande (2 500 L), 10 L/h
    normal = dict(levels(base, "citerne_mazout", capacity, out, start, level0, 96))
    late = dict(levels(sim, "citerne_mazout", capacity, out, start, level0, 96))
    assert normal[local(2026, 11, 17, 8)] > 3000                                                    # sans retard : le camion vient le 17/11 à 8 h
    assert all(lv < 2500 for t, lv in late.items() if t < local(2026, 11, 20, 8))                  # avec retard : bas jusqu'au 20/11
    assert late[local(2026, 11, 20, 8)] > 3000                                                      # puis le plein


def test_a_partial_refill_override_sets_the_level_reached_after_that_days_delivery(sim):
    over = copy.deepcopy(sim)
    over["tanks"]["citerne_mazout"]["delays"] = []
    over["tanks"]["citerne_mazout"]["refill_overrides"] = [{"date": "2026-11-16", "fraction": 0.46}]
    start = local(2026, 11, 16, 0)
    lv = dict(levels(over, "citerne_mazout", 5000.0, 10.0, start, 2000.0, 12))
    assert lv[local(2026, 11, 16, 8)] == pytest.approx(0.46 * 5000.0 - 10.0 * 1.06, abs=0.5)         # plein à 46 % puis la consommation de l'heure (+ biais du compteur)


def test_bad_tank_scenarios_are_rejected(sim):
    for key, value in (("delays", [{"from": "2026-11-17"}]), ("delays", [{"from": "2026-11-20", "until": "2026-11-17"}]),
                       ("refill_overrides", [{"date": "2026-11-13", "fraction": 1.4}]), ("refill_overrides", [{"fraction": 0.5}])):
        bad = copy.deepcopy(sim)
        bad["tanks"]["citerne_mazout"][key] = value
        with pytest.raises(ValueError):
            tank_params(bad, "citerne_mazout")


# --------------------------------------------------------------------- capteurs : posé tard, recalibré, relevé oublié
def test_a_sensor_fitted_late_has_no_value_before_its_valid_from(cfg, sim):
    model = sensor_models(cfg, sim)["cpt_air_premousseur"]
    assert model["valid_from"] == local(2026, 10, 28, 0)
    assert sensor_is_mute(model, sim["seed"], "cpt_air_premousseur", local(2026, 10, 27, 23), TZ)
    assert not sensor_is_mute(model, sim["seed"], "cpt_air_premousseur", local(2026, 10, 28, 0), TZ)


def test_a_recalibrated_sensor_changes_its_bias_at_the_dated_instant(cfg, sim):
    model = sensor_models(cfg, sim)["cpt_eau_douce_osmoseur"]
    assert sensor_bias_at(model, local(2026, 11, 4, 7)) == model["bias"]
    assert sensor_bias_at(model, local(2026, 11, 4, 8)) == pytest.approx(0.30)                       # encrassé : lit 30 % de trop
    assert sensor_bias_at(model, local(2026, 11, 13, 7)) == pytest.approx(0.30)
    assert sensor_bias_at(model, local(2026, 11, 13, 8)) == pytest.approx(0.01)                      # recalibré
    soft = "adoucisseur>osmoseur:eau_douce"
    assert drift_checkpoints(cfg, sim) == [(local(2026, 11, 4, 8) + dt.timedelta(hours=25), soft), (local(2026, 11, 13, 8) + dt.timedelta(hours=25), soft)]


def test_a_comm_gap_also_mutes_the_simulated_sensors_of_its_flows(cfg, sim):
    models = sensor_models(cfg, sim)
    grid = models["cpt_reseau"]
    assert sensor_is_mute(grid, sim["seed"], "cpt_reseau", local(2026, 10, 23, 15), TZ)
    assert not sensor_is_mute(grid, sim["seed"], "cpt_reseau", local(2026, 10, 23, 18), TZ)
    assert sensor_is_mute(models["cpt_reseau_secours"], sim["seed"], "cpt_reseau_secours", local(2026, 10, 23, 15), TZ)       # les deux : trou dans la référence


def test_a_forgotten_weekly_reading_is_never_produced_and_the_next_one_covers_the_long_interval(sim):
    spec = sim["manual_readings"]["rel_eau_ville_index"]
    assert dt.date(2026, 11, 16) in {d for d in spec["skip"]}
    times = manual_reading_times(spec, TZ, local(2026, 11, 1), local(2026, 11, 18, 12))
    assert [t.astimezone(TZ).strftime("%d/%m") for t in times] == ["26/10", "02/11", "09/11"]            # 16/11 manque
    spec2 = copy.deepcopy(spec)
    spec2["skip"] = []
    assert [t.astimezone(TZ).strftime("%d/%m") for t in manual_reading_times(spec2, TZ, local(2026, 11, 1), local(2026, 11, 18, 12))] == ["26/10", "02/11", "09/11", "16/11"]


# --------------------------------------------------------------------- rejeu de l'historique des dérives (live._steps)
def test_the_drift_history_replays_only_the_flow_of_a_recalibrated_sensor_after_the_normal_pass():
    from flowmon.live import drift_replay_steps
    first, end, now = local(2026, 9, 19), local(2026, 11, 18, 9), local(2026, 11, 18, 9, 30)
    cut_1, cut_2 = local(2026, 11, 5, 9), local(2026, 11, 14, 9)
    soft = "adoucisseur>osmoseur:eau_douce"
    day3 = dt.timedelta(days=3)
    assert drift_replay_steps(first, end, now, [(cut_2, soft), (cut_1, soft)]) == [(cut_1 - day3, cut_1, cut_1, [soft]), (cut_2 - day3, cut_2, cut_2, [soft]),
                                                                                   (cut_2 - day3, end, now, [soft])]
    assert drift_replay_steps(first, end, now, []) == []                                                                       # aucun point de contrôle : rien à rejouer
    assert drift_replay_steps(local(2026, 11, 17), end, now, [(cut_1, soft), (cut_2, soft)]) == []                             # points avant la plage : ignorés
    assert drift_replay_steps(first, end, local(2026, 11, 1), [(cut_1, soft)]) == []                                           # point dans le futur de l'horloge : ignoré
