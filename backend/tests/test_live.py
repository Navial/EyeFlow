"""Tests de la simulation en continu SANS base de données : planification des heures, marge, trou, fuseau et
changement d'heure, état exposé par l'API, et surtout le déterminisme (heure par heure = jour entier d'un coup)."""
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from flowmon import live
from flowmon.config import read_config
from flowmon.live import (DEFAULT_MARGIN, LiveUnavailable, default_config_paths, format_hour, initial_start,
                          last_complete_hour, live_status, next_hour_due, pending_hours, prepare_settings,
                          should_refresh_aggregate, simulation_requested, split_batches, SimulationSettingError)
from flowmon.simulator import HOUR, generate, generate_prices, load_sim_config

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
S5 = dt.timedelta(seconds=5)


def local(*args, **kwargs):
    return dt.datetime(*args, tzinfo=TZ, **kwargs)


def utc(*args):
    return dt.datetime(*args, tzinfo=UTC)


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


# --------------------------------------------------------------------- dernière heure terminée et marge
def test_an_hour_exists_only_once_it_is_over_plus_the_margin():
    assert last_complete_hour(local(2026, 11, 2, 15, 0, 4), S5) == local(2026, 11, 2, 13).astimezone(UTC)   # 14 h pas encore prête
    assert last_complete_hour(local(2026, 11, 2, 15, 0, 5), S5) == local(2026, 11, 2, 14).astimezone(UTC)   # 14 h-15 h prête à 15:00:05
    assert last_complete_hour(local(2026, 11, 2, 15, 59, 59), S5) == local(2026, 11, 2, 14).astimezone(UTC)
    assert last_complete_hour(local(2026, 11, 2, 15, 0, 0), dt.timedelta(0)) == local(2026, 11, 2, 14).astimezone(UTC)


def test_margin_is_configurable():
    now = local(2026, 11, 2, 15, 0, 20)
    assert last_complete_hour(now, dt.timedelta(seconds=30)) == local(2026, 11, 2, 13).astimezone(UTC)
    assert last_complete_hour(now, dt.timedelta(seconds=10)) == local(2026, 11, 2, 14).astimezone(UTC)


def test_naive_datetimes_are_refused():
    with pytest.raises(ValueError):
        last_complete_hour(dt.datetime(2026, 11, 2, 15))


def test_next_due_is_the_next_full_hour_plus_margin_and_always_in_the_future():
    assert next_hour_due(local(2026, 11, 2, 15, 30), S5) == local(2026, 11, 2, 16, 0, 5).astimezone(UTC)
    assert next_hour_due(local(2026, 11, 2, 15, 0, 5), S5) == local(2026, 11, 2, 16, 0, 5).astimezone(UTC)
    assert next_hour_due(local(2026, 11, 2, 15, 0, 4), S5) == local(2026, 11, 2, 15, 0, 5).astimezone(UTC)
    for minute in range(0, 120, 7):
        now = local(2026, 11, 2, 15) + dt.timedelta(minutes=minute, seconds=3)
        assert next_hour_due(now, S5) > now
        assert last_complete_hour(next_hour_due(now, S5), S5) == last_complete_hour(now, S5) + HOUR


# --------------------------------------------------------------------- quelles heures générer
def test_nothing_to_do_when_up_to_date():
    now = local(2026, 11, 2, 15, 0, 30)
    last = local(2026, 11, 2, 14).astimezone(UTC)
    assert pending_hours(last, now, TZ, margin=S5) == []
    assert pending_hours(last + 5 * HOUR, now, TZ, margin=S5) == []        # base en avance sur l'horloge : rien à faire


def test_next_hour_is_generated_as_soon_as_it_is_over():
    last = local(2026, 11, 2, 13).astimezone(UTC)
    assert pending_hours(last, local(2026, 11, 2, 15, 0, 4), TZ, margin=S5) == []
    assert pending_hours(last, local(2026, 11, 2, 15, 0, 5), TZ, margin=S5) == [local(2026, 11, 2, 14).astimezone(UTC)]


def test_gap_of_several_weeks_is_filled_hour_by_hour_without_hole_or_duplicate():
    last = local(2026, 10, 25, 17).astimezone(UTC)                          # la base de développement s'arrête là
    now = local(2026, 11, 22, 9, 30)
    hours = pending_hours(last, now, TZ, margin=S5)
    assert hours[0] == last + HOUR and hours[-1] == local(2026, 11, 22, 8).astimezone(UTC)
    assert all(b - a == HOUR for a, b in zip(hours, hours[1:])) and len(set(hours)) == len(hours)
    assert len(hours) == 663           # du 25/10 18:00 au 22/11 08:00 inclus, heures d'hiver des deux côtés


def test_empty_base_starts_at_local_midnight_days_back():
    now = local(2026, 10, 26, 10, 15)
    start = initial_start(now, TZ, 2)
    assert start == local(2026, 10, 24).astimezone(UTC) == utc(2026, 10, 23, 22)       # minuit CEST
    hours = pending_hours(None, now, TZ, margin=S5, days=2)
    assert hours[0] == start and hours[-1] == local(2026, 10, 26, 9).astimezone(UTC)
    assert len(hours) == 24 + 25 + 10                                       # le 25/10 compte 25 heures (retour à l'heure d'hiver)
    assert all(b - a == HOUR for a, b in zip(hours, hours[1:]))


def test_default_history_is_sixty_days_of_complete_local_days():
    now = local(2026, 11, 2, 14, 20)
    start = initial_start(now, TZ, live.DEFAULT_DAYS)
    assert start.astimezone(TZ) == local(2026, 9, 3) and start.astimezone(TZ).hour == 0


def test_dst_days_have_23_and_25_hours():
    spring = pending_hours(None, local(2027, 3, 30, 12), TZ, margin=S5, days=3)         # 27, 28 (24 h), 29 (23 h), 30
    days = {}
    for t in spring:
        days.setdefault(t.astimezone(TZ).date(), []).append(t)
    assert len(days[dt.date(2027, 3, 28)]) == 23
    autumn = pending_hours(None, local(2026, 10, 27, 12), TZ, margin=S5, days=3)
    days = {}
    for t in autumn:
        days.setdefault(t.astimezone(TZ).date(), []).append(t)
    assert len(days[dt.date(2026, 10, 25)]) == 25


def test_batches_cover_everything_in_order():
    hours = [utc(2026, 1, 1) + i * HOUR for i in range(400)]
    batches = split_batches(hours, 168)
    assert [len(b) for b in batches] == [168, 168, 64]
    assert [t for b in batches for t in b] == hours
    assert split_batches([], 168) == []
    with pytest.raises(ValueError):
        split_batches(hours, 0)


# --------------------------------------------------------------------- agrégat journalier
def test_daily_aggregate_is_refreshed_at_a_reasonable_pace():
    now = utc(2026, 11, 2, 12)
    assert not should_refresh_aggregate(False, None, now, 1)                     # rien de nouveau
    assert should_refresh_aggregate(True, None, now, 1)                          # jamais fait
    assert should_refresh_aggregate(True, now - dt.timedelta(hours=1), now, 200)  # gros rattrapage
    assert not should_refresh_aggregate(True, now - dt.timedelta(hours=1), now, 1)
    assert should_refresh_aggregate(True, now - dt.timedelta(hours=6), now, 1)


# --------------------------------------------------------------------- état exposé par l'API
def test_live_status_up_to_date():
    now = local(2026, 11, 2, 15, 30)
    status = live_status(local(2026, 11, 2, 14).astimezone(UTC), now, TZ, enabled=True)
    assert status == {"enabled": True, "mode": "simulated", "last_generated_hour": "2026-11-02T14:00:00+01:00",
                      "next_hour_at": "2026-11-02T16:00:05+01:00", "lag_hours": 0}


def test_live_status_lagging_disabled_and_empty():
    now = local(2026, 11, 2, 15, 30)
    lagging = live_status(local(2026, 10, 25, 17).astimezone(UTC), now, TZ, enabled=True)
    assert lagging["lag_hours"] == int((local(2026, 11, 2, 14).astimezone(UTC) - local(2026, 10, 25, 17).astimezone(UTC)) / HOUR)
    off = live_status(local(2026, 11, 2, 14).astimezone(UTC), now, TZ, enabled=False)
    assert off["enabled"] is False and off["next_hour_at"] is None and off["lag_hours"] == 0
    empty = live_status(None, now, TZ, enabled=True)
    assert empty["last_generated_hour"] is None and empty["lag_hours"] is None and empty["mode"] == "simulated"
    ahead = live_status(local(2026, 11, 3, 10).astimezone(UTC), now, TZ, enabled=True)
    assert ahead["lag_hours"] == 0


def test_hour_label_is_local_and_disambiguates_the_repeated_hour():
    assert format_hour(local(2026, 11, 2, 14).astimezone(UTC), TZ) == "2026-11-02 14:00"
    first = utc(2026, 10, 25, 0).astimezone(TZ)           # 02:00 CEST (+02:00)
    second = utc(2026, 10, 25, 1).astimezone(TZ)          # 02:00 CET (+01:00)
    assert format_hour(first, TZ) == "2026-10-25 02:00 (UTC+02:00)"
    assert format_hour(second, TZ) == "2026-10-25 02:00 (UTC+01:00)"


# --------------------------------------------------------------------- réglages, fichiers, variables d'environnement
def test_simulation_is_off_by_default():
    assert simulation_requested({}) is False
    assert simulation_requested({"FLOWMON_SIMULATION": ""}) is False
    assert simulation_requested({"FLOWMON_SIMULATION": "   "}) is False
    assert simulation_requested({"FLOWMON_LIVE_DAYS": "7", "FLOWMON_LIVE_MARGIN": "2"}) is False      # les autres réglages ne l'allument pas


@pytest.mark.parametrize("value", ["on", "ON", " On ", "1", "true", "TRUE", "yes", "oui", "Oui "])
def test_simulation_true_values(value):
    assert simulation_requested({"FLOWMON_SIMULATION": value}) is True


@pytest.mark.parametrize("value", ["off", "OFF", " Off ", "0", "false", "False", "no", "non", "NON"])
def test_simulation_false_values(value):
    assert simulation_requested({"FLOWMON_SIMULATION": value}) is False


@pytest.mark.parametrize("value", ["maybe", "2", "enabled", "desactive", "oui!", "on off"])
def test_simulation_unknown_value_is_an_error(value):
    with pytest.raises(SimulationSettingError) as exc:
        simulation_requested({"FLOWMON_SIMULATION": value})
    assert "FLOWMON_SIMULATION" in str(exc.value) and repr(value) in str(exc.value)
    with pytest.raises(SimulationSettingError):                       # l'option --simulate ne rend pas une valeur illisible acceptable
        simulation_requested({"FLOWMON_SIMULATION": value}, flag=True)


@pytest.mark.parametrize("value", ["off", "on", "0", "1", "", "n'importe quoi"])
def test_old_flowmon_live_variable_is_an_error_whatever_its_value(value):
    with pytest.raises(SimulationSettingError) as exc:
        simulation_requested({"FLOWMON_LIVE": value})
    assert "FLOWMON_LIVE" in str(exc.value) and "FLOWMON_SIMULATION" in str(exc.value) and "--simulate" in str(exc.value)
    with pytest.raises(SimulationSettingError):
        simulation_requested({"FLOWMON_LIVE": value, "FLOWMON_SIMULATION": "on"}, flag=True)


def test_simulate_flag_wins_over_the_variable():
    assert simulation_requested({}, flag=True) is True
    assert simulation_requested({"FLOWMON_SIMULATION": "off"}, flag=True) is True
    assert simulation_requested({"FLOWMON_SIMULATION": "on"}, flag=False) is True
    assert simulation_requested({"FLOWMON_SIMULATION": "off"}, flag=False) is False


def test_simulation_requested_reads_the_process_environment_by_default(monkeypatch):
    monkeypatch.delenv("FLOWMON_LIVE", raising=False)
    monkeypatch.delenv("FLOWMON_SIMULATION", raising=False)
    assert simulation_requested() is False
    monkeypatch.setenv("FLOWMON_SIMULATION", "on")
    assert simulation_requested() is True
    monkeypatch.setenv("FLOWMON_LIVE", "off")
    with pytest.raises(SimulationSettingError):
        simulation_requested()


def test_default_config_files_exist_and_work_from_any_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    config, sim = default_config_paths()
    assert config.is_file() and sim.is_file()
    assert config.name == "usine_demo.yaml" and sim.name == "usine_demo.simulation.yaml"
    settings = prepare_settings(config, sim)
    assert settings.cfg["site"]["code"] == "usine_demo" and settings.days == 60 and settings.margin == DEFAULT_MARGIN


def test_missing_or_broken_files_give_a_clear_error(tmp_path):
    config, sim = default_config_paths()
    with pytest.raises(LiveUnavailable) as exc:
        prepare_settings(tmp_path / "nulle_part.yaml", sim)
    assert "nulle_part.yaml" in str(exc.value)
    with pytest.raises(LiveUnavailable):
        prepare_settings(config, tmp_path / "absent.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("ceci: [pas, une, usine", encoding="utf-8")
    with pytest.raises(LiveUnavailable):
        prepare_settings(bad, sim)
    with pytest.raises(LiveUnavailable):
        prepare_settings(config, sim, days=-1)


def test_a_broken_sensor_section_of_the_simulation_file_is_refused_before_the_first_hour(tmp_path):
    """Pannes et bruit des capteurs simulés (sources de valeur) : une erreur du fichier se voit au démarrage, pas à la première heure écrite."""
    config, sim = default_config_paths()
    broken = tmp_path / "sim.yaml"
    broken.write_text(sim.read_text(encoding="utf-8").replace("bias: 0.004\n    noise: 0.003", "bias: 0.004\n    noise: -1", 1), encoding="utf-8")
    with pytest.raises(LiveUnavailable) as exc:
        prepare_settings(config, broken)
    assert "sensors.cpt_reseau" in str(exc.value)


def test_simulation_that_does_not_match_the_factory_is_refused(monkeypatch):
    config, sim = default_config_paths()
    real = read_config(config)
    real["flows"] = [f for f in real["flows"] if f["resource"] != "chaleur"]
    monkeypatch.setattr(live, "read_config", lambda path: real)
    with pytest.raises(LiveUnavailable) as exc:
        prepare_settings(config, sim)
    assert "ne correspond pas" in str(exc.value)


def test_settings_from_env_is_off_by_default_and_degrades_gracefully_when_requested(tmp_path):
    assert live.settings_from_env({}) is None                                                      # variable absente : pas de simulation
    assert live.settings_from_env({"FLOWMON_SIMULATION": "off"}) is None
    assert live.settings_from_env({"FLOWMON_LIVE_DAYS": "7", "FLOWMON_LIVE_MARGIN": "2.5"}) is None   # réglages de la boucle sans interrupteur
    assert live.settings_from_env({"FLOWMON_SIMULATION": "on", "FLOWMON_CONFIG": str(tmp_path / "nope.yaml")}) is None   # avertissement, pas d'exception
    ok = live.settings_from_env({"FLOWMON_SIMULATION": "on", "FLOWMON_LIVE_DAYS": "7", "FLOWMON_LIVE_MARGIN": "2.5"})
    assert ok is not None and ok.days == 7 and ok.margin == dt.timedelta(seconds=2.5)
    assert live.settings_from_env({"FLOWMON_SIMULATION": "on", "FLOWMON_LIVE_DAYS": "beaucoup"}) is None


def test_settings_from_env_refuses_unknown_values_and_the_old_variable():
    with pytest.raises(SimulationSettingError):
        live.settings_from_env({"FLOWMON_SIMULATION": "peut-etre"})
    with pytest.raises(SimulationSettingError) as exc:
        live.settings_from_env({"FLOWMON_LIVE": "off"})
    assert "FLOWMON_SIMULATION" in str(exc.value)


def test_app_factory_without_variable_has_no_simulation(monkeypatch):
    from flowmon.api import app as app_module
    seen = {}
    monkeypatch.delenv("FLOWMON_LIVE", raising=False)
    monkeypatch.delenv("FLOWMON_SIMULATION", raising=False)
    monkeypatch.delenv("FLOWMON_CONFIG", raising=False)
    monkeypatch.setattr(app_module, "create_app", lambda **kwargs: seen.update(kwargs) or "app")
    assert app_module.app_factory() == "app"
    assert seen["live"] is None
    seen.clear()
    monkeypatch.setenv("FLOWMON_SIMULATION", "on")
    assert app_module.app_factory() == "app"
    assert seen["live"] is not None and seen["live"].cfg["site"]["code"] == "usine_demo"
    monkeypatch.setenv("FLOWMON_LIVE", "off")                                       # ancien réglage : le démarrage échoue
    with pytest.raises(SimulationSettingError):
        app_module.app_factory()


def sim_flows(cfg):
    """Flux qui ont un modèle de simulation : tous sauf la livraison de mazout, déduite du niveau de la citerne (storage.py)."""
    deliveries = {("fournisseur_mazout", "citerne_mazout"), ("fournisseur_pse", "silo_pse_brut"), ("fournisseur_sel", "stock_sel")}
    return [f for f in cfg["flows"] if (f["from"], f["to"]) not in deliveries]


# --------------------------------------------------------------------- DÉTERMINISME : heure par heure = lot
def hourly(cfg, sim, hours):
    """Génère chaque heure séparément (comme le fait la boucle en direct) et recolle les séries."""
    out = {f["code"]: [] for f in sim_flows(cfg)}
    price = []
    for ts in hours:
        _, series = generate(cfg, sim, ts, ts + HOUR)
        for code, values in series.items():
            assert len(values) == 1
            out[code].append(values[0])
        price.append(generate_prices(cfg, sim, ts, ts + HOUR)[1]["spot_be"][0])
    return out, price


def test_live_hour_by_hour_equals_whole_days_around_the_autumn_clock_change(cfg, sim):
    """Du vendredi 23/10 au lundi 26/10 2026 (le dimanche 25/10 dure 25 h) : mêmes valeurs, flux par flux, heure par heure."""
    start, end = local(2026, 10, 23), local(2026, 10, 27)
    batch_ts, batch = generate(cfg, sim, start.astimezone(UTC), end.astimezone(UTC))
    assert len(batch_ts) == 24 + 24 + 25 + 24
    live_series, live_price = hourly(cfg, sim, batch_ts)
    assert live_series == batch                                               # égalité EXACTE (mêmes flottants arrondis)
    assert live_price == generate_prices(cfg, sim, start.astimezone(UTC), end.astimezone(UTC))[1]["spot_be"]


def test_live_equals_batch_when_the_clock_comes_through_pending_hours_and_batches(cfg, sim):
    """Le chemin réel de la boucle : pending_hours -> lots de 7 jours, lots qui coupent les journées en plein milieu."""
    now = local(2026, 10, 27, 9, 30)
    hours = pending_hours(None, now, TZ, margin=S5, days=6)
    series = {f["code"]: [] for f in sim_flows(cfg)}
    for batch in split_batches(hours, 50):                                    # 50 h : coupe au milieu des jours
        ts, part = generate(cfg, sim, batch[0], batch[-1] + HOUR)
        assert ts == batch
        for code, values in part.items():
            series[code].extend(values)
    _, whole = generate(cfg, sim, hours[0], hours[-1] + HOUR)
    assert series == whole


def test_restart_in_the_middle_of_a_day_gives_the_same_values(cfg, sim):
    """Arrêt à 13 h, redémarrage plus tard : l'équilibrage du jour (silo) ne dépend pas du moment du démarrage."""
    day_start = local(2026, 10, 28).astimezone(UTC)
    _, whole = generate(cfg, sim, day_start, day_start + 24 * HOUR)
    _, morning = generate(cfg, sim, day_start, day_start + 13 * HOUR)
    _, afternoon = generate(cfg, sim, day_start + 13 * HOUR, day_start + 24 * HOUR)
    for code in whole:
        assert morning[code] + afternoon[code] == whole[code]


def silo_codes(cfg):
    into = next(f["code"] for f in cfg["flows"] if (f["from"], f["to"]) == ("premousseur", "silo_pse"))
    out = next(f["code"] for f in cfg["flows"] if (f["from"], f["to"]) == ("silo_pse", "formeuse"))
    return into, out


def test_silo_level_is_identical_hour_by_hour_and_returns_to_its_start_every_local_day(cfg, sim):
    capacity = next(f["max"] for f in cfg["flows"] if f["to"] == "silo_pse" and f["usage"] == "storage")
    initial = capacity / 2
    into, out = silo_codes(cfg)
    start, end = local(2026, 10, 22).astimezone(UTC), local(2026, 10, 28).astimezone(UTC)
    ts, batch = generate(cfg, sim, start, end)
    live_series, _ = hourly(cfg, sim, ts)

    def levels(series):
        level, result = initial, []
        for p, c in zip(series[into], series[out]):
            level += p - c
            result.append(level)
        return result

    batch_levels, live_levels = levels(batch), levels(live_series)
    assert batch_levels == live_levels                                         # même niveau à chaque heure
    assert min(live_levels) >= 0 and max(live_levels) <= capacity
    assert max(live_levels) - min(live_levels) > 100                           # il bouge vraiment dans la journée
    last_of_day = {}
    for t, level in zip(ts, live_levels):
        last_of_day[t.astimezone(TZ).date()] = level
    assert len(last_of_day) == 6
    for day, level in last_of_day.items():                                     # y compris le 25/10 de 25 h
        assert level == pytest.approx(initial, abs=0.05), day


# --------------------------------------------------------------------- ligne de commande
def test_cli_options_and_defaults(monkeypatch):
    from flowmon import cli
    monkeypatch.delenv("FLOWMON_CONFIG", raising=False)
    monkeypatch.delenv("FLOWMON_SIM_CONFIG", raising=False)
    monkeypatch.delenv("FLOWMON_LIVE_MARGIN", raising=False)
    parser = cli.build_parser()
    serve = parser.parse_args(["serve"])
    assert serve.simulate is False and serve.no_live is False and serve.margin == 5.0 and serve.days is None and serve.config is None
    assert cli._config_paths(serve) == default_config_paths()                       # défauts du dépôt
    assert parser.parse_args(["serve", "--simulate"]).simulate is True
    sim = parser.parse_args(["simulate", "--live", "--days", "3", "--margin", "2"])
    assert sim.live is True and sim.days == 3 and sim.margin == 2.0
    assert parser.parse_args(["simulate"]).live is False                            # sans --live : comportement d'avant
    monkeypatch.setenv("FLOWMON_CONFIG", "ailleurs.yaml")
    assert str(cli._config_paths(serve)[0]) == "ailleurs.yaml"
    explicit = parser.parse_args(["serve", "--config", "x.yaml", "--sim-config", "y.yaml"])
    assert cli._config_paths(explicit) == ("x.yaml", "y.yaml")                      # l'option l'emporte sur la variable


@pytest.fixture
def serve_spy(monkeypatch):
    """`flowmon serve` sans base ni serveur : on capte les réglages passés à create_app et le lancement d'uvicorn."""
    import uvicorn
    from flowmon import cli
    from flowmon.api import app as app_module
    calls = {"create_app": [], "run": 0}
    monkeypatch.delenv("FLOWMON_LIVE", raising=False)
    monkeypatch.delenv("FLOWMON_SIMULATION", raising=False)
    monkeypatch.delenv("FLOWMON_CONFIG", raising=False)
    monkeypatch.delenv("FLOWMON_SIM_CONFIG", raising=False)
    monkeypatch.delenv("FLOWMON_AUTH", raising=False)
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "apply_migrations", lambda conn: None)
    monkeypatch.setattr(cli, "_connect", lambda url: __import__("contextlib").nullcontext())
    monkeypatch.setattr(app_module, "create_app", lambda *a, **kwargs: calls["create_app"].append(kwargs) or "app")
    monkeypatch.setattr(uvicorn, "run", lambda *a, **k: calls.__setitem__("run", calls["run"] + 1))
    return calls


OFF_MESSAGE = ("Simulation éteinte (par défaut) : l'API ne reçoit pas de données simulées. "
               "Pour la lancer : --simulate ou FLOWMON_SIMULATION=on.")


def test_serve_starts_without_simulation_by_default(serve_spy, capsys):
    from flowmon import cli
    assert cli.main(["serve"]) == 0
    assert OFF_MESSAGE in capsys.readouterr().out
    assert serve_spy["run"] == 1 and serve_spy["create_app"][0]["live"] is None


def test_serve_simulate_flag_starts_the_simulation(serve_spy, capsys):
    from flowmon import cli
    assert cli.main(["serve", "--simulate"]) == 0
    out = capsys.readouterr().out
    assert "Simulation en continu activée" in out and "Simulation éteinte" not in out
    assert serve_spy["create_app"][0]["live"] is not None


def test_serve_variable_starts_the_simulation_and_the_flag_wins_over_it(serve_spy, monkeypatch, capsys):
    from flowmon import cli
    monkeypatch.setenv("FLOWMON_SIMULATION", "on")
    assert cli.main(["serve"]) == 0
    assert serve_spy["create_app"][-1]["live"] is not None
    monkeypatch.setenv("FLOWMON_SIMULATION", "off")
    assert cli.main(["serve", "--simulate"]) == 0
    assert serve_spy["create_app"][-1]["live"] is not None
    assert cli.main(["serve"]) == 0
    assert serve_spy["create_app"][-1]["live"] is None
    assert OFF_MESSAGE in capsys.readouterr().out


def test_serve_refuses_the_removed_no_live_option(serve_spy, capsys):
    from flowmon import cli
    assert cli.main(["serve", "--no-live"]) == 1
    err = capsys.readouterr().err
    assert "--no-live n'existe plus" in err and "--simulate" in err and "FLOWMON_SIMULATION" in err
    assert serve_spy["run"] == 0


def test_serve_refuses_the_old_variable_and_unknown_values(serve_spy, monkeypatch, capsys):
    from flowmon import cli
    monkeypatch.setenv("FLOWMON_LIVE", "off")
    assert cli.main(["serve"]) == 1
    err = capsys.readouterr().err
    assert "FLOWMON_LIVE" in err and "FLOWMON_SIMULATION" in err
    monkeypatch.delenv("FLOWMON_LIVE")
    monkeypatch.setenv("FLOWMON_SIMULATION", "bof")
    assert cli.main(["serve", "--simulate"]) == 1
    assert "FLOWMON_SIMULATION='bof'" in capsys.readouterr().err
    assert serve_spy["run"] == 0


def test_simulate_live_refuses_a_fixed_period(capsys):
    from flowmon import cli
    assert cli.main(["simulate", "--live", "--start", "2026-10-01"]) == 1
    assert "--live ne se combine pas" in capsys.readouterr().err


def test_simulate_live_with_missing_files_fails_with_a_clear_message(capsys, tmp_path):
    from flowmon import cli
    assert cli.main(["simulate", "--live", "--config", str(tmp_path / "x.yaml")]) == 1
    assert "x.yaml" in capsys.readouterr().err
