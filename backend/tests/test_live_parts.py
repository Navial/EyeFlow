"""Parties facultatives de la simulation (`computed`, `stocks`, `prices`) et signalement `origin = 'simulated'` (NOTES_O.md §11.1).

Les tests d'analyse de la liste et des options n'ont pas besoin de base ; ceux qui écrivent une petite simulation (25 jours, l'horloge est simulée) sont ignorés
sans `TEST_DATABASE_URL` (base VIDÉE, nom finissant par `_test`).
"""
import datetime as dt
import logging
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
import psycopg.conninfo
import pytest

from flowmon import cli
from flowmon.config import read_config
from flowmon.live import (ALL_PARTS, LiveSettings, LiveSimulator, SimulationSettingError, describe_parts, parse_simulation_parts, parts_requested,
                          settings_from_env, simulation_parts)
from flowmon.loader import apply_config
from flowmon.simulator import HOUR, generate, load_sim_config, split_series

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
TABLES = ("storage_refill storage_reading storage_delivery storage_gauge flow_source_event flow_source_reading flow_source_value flow_source measurement "
          "price_hourly alert_notification alert sensor conversion tariff_period tariff flow entity zone price_series resource site config_load")
DATA_TABLES = ("measurement", "flow_source_value", "flow_source_reading", "price_hourly", "storage_reading", "storage_refill", "storage_delivery", "storage_gauge")


@pytest.fixture(autouse=True)
def keep_logging_untouched():
    logger = logging.getLogger("flowmon")
    saved = (list(logger.handlers), logger.propagate, logger.level)
    yield
    logger.handlers[:], logger.propagate, logger.level = saved[0], saved[1], saved[2]


# ============================================================================ analyse de la liste (sans base)
@pytest.mark.parametrize("raw", [None, "", "   "])
def test_an_absent_or_empty_list_means_every_optional_part(raw):
    assert parse_simulation_parts(raw) == ALL_PARTS == frozenset({"computed", "stocks", "prices"})


@pytest.mark.parametrize("raw, expected", [
    ("computed", {"computed"}), ("stocks", {"stocks"}), ("prices", {"prices"}),
    ("computed,stocks,prices", {"computed", "stocks", "prices"}),
    ("  Prices ,  STOCKS ", {"prices", "stocks"}),               # casse et espaces ignorés
    ("stocks,stocks", {"stocks"}), ("computed,", {"computed"}),
    ("none", set()), (" NONE ", set()),                          # `none` = aucune partie facultative
])
def test_valid_lists(raw, expected):
    assert parse_simulation_parts(raw) == frozenset(expected)


@pytest.mark.parametrize("raw", ["foo", "computed,foo", "price", "values", "values,prices", "none,prices", "prices,none", ",", " , "])
def test_an_unknown_name_is_an_explicit_error_never_ignored(raw):
    with pytest.raises(SimulationSettingError):
        parse_simulation_parts(raw)


def test_the_error_names_the_unknown_part_and_the_valid_ones():
    with pytest.raises(SimulationSettingError) as exc:
        parse_simulation_parts("computed,stock")
    message = str(exc.value)
    assert "'stock'" in message and "computed, stocks, prices" in message and "none" in message
    with pytest.raises(SimulationSettingError, match="jamais facultative"):          # `values` : la simulation elle-même
        parse_simulation_parts("values")


def test_the_option_overrides_the_variable_and_an_empty_option_means_all():
    env = {"FLOWMON_SIMULATION_PARTS": "prices"}
    assert simulation_parts(env) == {"prices"}
    assert simulation_parts(env, option="stocks") == {"stocks"}                    # l'option l'emporte
    assert simulation_parts(env, option="none") == frozenset()
    assert simulation_parts(env, option="") == ALL_PARTS                           # option vide = toutes (comme la variable vide)
    assert simulation_parts({}) == ALL_PARTS
    with pytest.raises(SimulationSettingError):
        simulation_parts({"FLOWMON_SIMULATION_PARTS": "bogus"})
    with pytest.raises(SimulationSettingError):
        simulation_parts({"FLOWMON_SIMULATION_PARTS": "prices"}, option="bogus")     # la valeur de l'option est vérifiée aussi


def test_parts_requested_only_when_a_list_is_given():
    assert not parts_requested({}) and not parts_requested({"FLOWMON_SIMULATION_PARTS": "  "})
    assert parts_requested({"FLOWMON_SIMULATION_PARTS": "none"}) and parts_requested({}, option="prices")
    assert not parts_requested({"FLOWMON_SIMULATION_PARTS": "prices"}, option="  ")


def test_describe_parts():
    assert describe_parts(ALL_PARTS) == "values + computed, stocks, prices"
    assert describe_parts(frozenset({"prices", "computed"})) == "values + computed, prices"
    assert describe_parts(frozenset()) == "values seulement"


def test_settings_default_to_every_part():
    assert LiveSettings(cfg={}, sim={}).parts == ALL_PARTS


# ----------------------------------------------------------------------------- réglages de l'environnement (app_factory) et de la ligne de commande
def test_settings_from_env_carries_the_parts_when_the_simulation_is_on(caplog):
    caplog.set_level(logging.INFO, logger="flowmon")
    logging.getLogger("flowmon").addHandler(caplog.handler)                        # un gestionnaire présent : configure_logging() ne touche à rien
    on = {"FLOWMON_SIMULATION": "on"}
    assert settings_from_env(on).parts == ALL_PARTS
    settings = settings_from_env({**on, "FLOWMON_SIMULATION_PARTS": "stocks,prices"})
    assert settings.parts == {"stocks", "prices"}
    assert "values + stocks, prices" in caplog.text
    assert settings_from_env({**on, "FLOWMON_SIMULATION_PARTS": "none"}).parts == frozenset()


def test_settings_from_env_with_the_simulation_off_says_the_parts_have_no_effect(caplog):
    caplog.set_level(logging.INFO, logger="flowmon")
    logging.getLogger("flowmon").addHandler(caplog.handler)                        # un gestionnaire présent : configure_logging() ne touche à rien
    assert settings_from_env({}) is None
    assert "sans effet" not in caplog.text                                         # variable absente : rien à dire
    assert settings_from_env({"FLOWMON_SIMULATION_PARTS": "prices"}) is None
    assert "FLOWMON_SIMULATION_PARTS est renseignée mais sans effet" in caplog.text
    with pytest.raises(SimulationSettingError):                                    # un nom inconnu reste une erreur, simulation éteinte ou non
        settings_from_env({"FLOWMON_SIMULATION_PARTS": "bogus"})
    with pytest.raises(SimulationSettingError):
        settings_from_env({"FLOWMON_SIMULATION": "on", "FLOWMON_SIMULATION_PARTS": "bogus"})


@pytest.mark.parametrize("command", ["serve", "simulate"])
def test_the_command_line_option_exists_on_serve_and_simulate(command):
    parser = cli.build_parser()
    assert parser.parse_args([command]).simulate_parts is None
    assert parser.parse_args([command, "--simulate-parts", "prices,stocks"]).simulate_parts == "prices,stocks"


def test_live_settings_of_the_cli_carry_the_parts():
    parser = cli.build_parser()
    args = parser.parse_args(["simulate", "--live", "--simulate-parts", "none"])
    assert cli._live_settings(args).parts == frozenset()
    args = parser.parse_args(["serve", "--simulate", "--simulate-parts", "computed"])
    assert cli._live_settings(args).parts == {"computed"}
    assert cli._live_settings(parser.parse_args(["serve", "--simulate"])).parts == ALL_PARTS


@pytest.mark.parametrize("command", ["serve", "simulate"])
def test_an_unknown_part_stops_the_command_with_a_clear_message(command, capsys):
    assert cli.main([command, "--simulate-parts", "bogus"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Erreur : partie(s) de simulation inconnue(s) : 'bogus'")


def test_split_series_without_the_computed_part_writes_no_direct_series():
    cfg = read_config(ROOT / "config" / "usine_demo.yaml")
    sim = load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")
    start = dt.datetime(2026, 11, 2, 9, tzinfo=UTC)
    series = generate(cfg, sim, start, start + 3 * HOUR)[1]
    direct, truth = split_series(cfg, series)
    assert direct                                                                  # défaut : les flux calculés sont écrits
    direct_off, truth_off = split_series(cfg, series, computed=False)
    assert direct_off == {} and truth_off == truth                                 # les flux à capteurs simulés (values) ne changent pas


# ============================================================================ une petite simulation sur une vraie base
def local(*args):
    return dt.datetime(*args, tzinfo=TZ)


class FakeClock:
    def __init__(self, now):
        self.now = now.astimezone(UTC)

    def __call__(self):
        return self.now


@pytest.fixture(scope="module")
def cfg():
    return read_config(ROOT / "config" / "usine_demo.yaml")


@pytest.fixture(scope="module")
def sim():
    return load_sim_config(ROOT / "config" / "usine_demo.simulation.yaml")


@pytest.fixture(scope="module")
def computed_flows(cfg, sim):
    """Flux de mode `computed` sans source : ceux que la partie `computed` écrit directement dans `measurement`."""
    start = local(2026, 11, 2).astimezone(UTC)
    return sorted(split_series(cfg, generate(cfg, sim, start, start + HOUR)[1])[0])


@pytest.fixture(scope="module")
def run(cfg, sim):
    """`run(parts)` : vide la base, charge la démo, simule 25 jours avec ces parties ; retourne une connexion (les résultats sont gardés par parties)."""
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or "" if URL else ""
    assert not URL or name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    cache = {}
    conn = psycopg.connect(URL, autocommit=True) if URL else None

    def go(parts=None):
        key = ALL_PARTS if parts is None else frozenset(parts)
        if cache.get("last") != key:
            conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
            with conn.transaction():
                apply_config(conn, cfg)
            clock = FakeClock(local(2026, 11, 20, 9, 30))
            simulator = LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, clock=clock, days=25, parts=key))
            assert simulator.tick(conn) > 25 * 24 - 2          # 25 jours en arrière jusqu'à 08 h le 20/11
            cache["last"] = key
        return conn

    go.cache = cache
    yield go
    if conn is not None:
        conn.close()


def counts(conn):
    return {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in DATA_TABLES}


def part_rows(conn, computed_flows):
    """Lignes de chaque partie facultative : computed = mesures directes des flux calculés ; stocks = 4 tables de stocks + livraisons déduites ; prices = price_hourly."""
    stocks = {t: conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("storage_reading", "storage_refill", "storage_delivery", "storage_gauge")}
    stocks["delivery_measurement"] = conn.execute("SELECT count(*) FROM measurement WHERE source_id IS NULL AND origin = 'computed'").fetchone()[0]
    return {
        "computed": conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = ANY(%s)", (computed_flows,)).fetchone()[0],
        "stocks": stocks,
        "prices": conn.execute("SELECT count(*) FROM price_hourly").fetchone()[0],
    }


@needs_db
def test_by_default_every_part_is_written_and_every_row_is_marked_simulated(run, computed_flows):
    """Comportement par défaut inchangé : toutes les parties. Table par table (les 8 tables de données), rien n'est écrit avec une autre origine."""
    conn = run()
    assert all(n > 0 for n in counts(conn).values()), counts(conn)                 # la petite simulation couvre les 8 tables
    rows = part_rows(conn, computed_flows)
    assert rows["computed"] > 0 and rows["prices"] > 0 and all(n > 0 for n in rows["stocks"].values()), rows
    for table in ("price_hourly", "storage_reading", "storage_refill", "storage_delivery", "storage_gauge", "flow_source_reading"):
        assert conn.execute(f"SELECT count(*) FROM {table} WHERE origin <> 'simulated'").fetchone()[0] == 0, table
    # Un relevé d'index simulé est signalé (écrit par `simulator.write_manual_readings`) : la colonne existe depuis la migration 022.
    assert conn.execute("SELECT count(*) FROM flow_source_reading WHERE origin = 'simulated' AND created_by IS NULL").fetchone()[0] > 0
    # Capteurs simulés : toutes leurs valeurs sont `simulated`. Les seules autres valeurs de `flow_source_value` sont des lignes DÉRIVÉES par le résolveur
    # (répartition d'un relevé d'index : origine `manual` ; estimation : `computed`), jamais une ligne de capteur.
    assert conn.execute("""SELECT count(*) FROM flow_source_value v JOIN flow_source s USING (source_id)
                           WHERE s.kind = 'sensor' AND v.origin <> 'simulated'""").fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM flow_source_value v JOIN flow_source s USING (source_id)
                           WHERE v.origin <> 'simulated' AND s.kind NOT IN ('manual', 'estimate')""").fetchone()[0] == 0
    # `measurement` : écrite par la simulation (flux calculés, valeur de référence d'un capteur simulé) = `simulated` ; les autres lignes sont dérivées
    # (valeur de référence d'une source manuelle / estimée, livraison déduite d'un niveau par storage.py : origine `computed`).
    assert conn.execute("SELECT count(*) FROM measurement WHERE source_id IS NULL AND origin NOT IN ('simulated', 'computed')").fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM measurement m JOIN flow_source s USING (source_id)
                           WHERE m.origin <> 'simulated' AND s.kind NOT IN ('manual', 'estimate')""").fetchone()[0] == 0
    assert conn.execute("""SELECT count(*) FROM measurement m JOIN flow f USING (flow_id)
                           WHERE m.source_id IS NULL AND m.origin = 'computed' AND f.code = ANY(%s)""", (computed_flows,)).fetchone()[0] == 0   # un flux calculé direct est `simulated`


@needs_db
@pytest.mark.parametrize("off", ["computed", "stocks", "prices"])
def test_a_disabled_part_writes_none_of_its_rows_and_the_others_are_unchanged(run, computed_flows, off):
    full = part_rows(run(), computed_flows)
    all_counts = counts(run())
    conn = run(ALL_PARTS - {off})
    rows = part_rows(conn, computed_flows)
    for part, value in rows.items():
        if part == off:
            assert (value == 0) if part != "stocks" else all(n == 0 for n in value.values()), (off, value)
        else:
            assert value == full[part], (off, part)                              # les autres parties écrivent exactement ce qu'elles écrivaient
    after = counts(conn)
    assert after["measurement"] > 0 and after["flow_source_value"] > 0 and after["flow_source_reading"] > 0       # `values` n'est jamais facultative
    if off == "prices":
        assert after["price_hourly"] == 0 and after["measurement"] == all_counts["measurement"]
    if off == "computed":
        assert after["measurement"] == all_counts["measurement"] - full["computed"]
    if off == "stocks":
        assert all(after[t] == 0 for t in ("storage_reading", "storage_refill", "storage_delivery", "storage_gauge"))


@needs_db
def test_without_any_optional_part_only_the_simulated_sensors_remain(run, computed_flows):
    conn = run(frozenset())
    rows = part_rows(conn, computed_flows)
    assert rows == {"computed": 0, "stocks": {"storage_reading": 0, "storage_refill": 0, "storage_delivery": 0, "storage_gauge": 0, "delivery_measurement": 0}, "prices": 0}
    after = counts(conn)
    assert after["price_hourly"] == 0 and after["measurement"] > 0 and after["flow_source_value"] > 0 and after["flow_source_reading"] > 0
    # Un flux qui n'a plus de valeur reste ABSENT : aucune ligne, jamais 0.
    assert conn.execute("SELECT count(*) FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = ANY(%s)", (computed_flows,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM measurement WHERE quantity = 0 AND source_id IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM storage_reading").fetchone()[0] == 0
    # Sans mesure directe pour poser un plancher, les estimations et la répartition d'un relevé n'écrivent rien AVANT la première heure simulée.
    first = conn.execute("SELECT min(ts) FROM flow_source_value WHERE origin = 'simulated'").fetchone()[0]
    assert conn.execute("SELECT min(ts) FROM measurement").fetchone()[0] >= first
    # Ce qui reste est signalé : capteurs simulés et relevés d'index.
    assert conn.execute("SELECT count(*) FROM flow_source_reading WHERE origin <> 'simulated'").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.kind = 'sensor' AND v.origin <> 'simulated'").fetchone()[0] == 0


@needs_db
def test_a_part_enabled_later_catches_up_without_touching_what_exists(run, cfg, sim):
    """Rallumer une partie ne réécrit rien d'existant (écriture idempotente) : la partie `stocks` rattrape le niveau, les prix déjà écrits restent."""
    conn = run(ALL_PARTS - {"stocks"})
    before = counts(conn)
    assert before["storage_reading"] == 0
    clock = FakeClock(local(2026, 11, 20, 9, 30))
    LiveSimulator(URL, LiveSettings(cfg=cfg, sim=sim, clock=clock, days=25, parts=ALL_PARTS)).tick(conn)
    after = counts(conn)
    assert after["storage_reading"] > 0 and after["storage_refill"] > 0
    deliveries = conn.execute("SELECT count(*) FROM measurement WHERE source_id IS NULL AND origin = 'computed'").fetchone()[0]       # livraisons déduites des pleins
    assert deliveries > 0 and after["measurement"] == before["measurement"] + deliveries and after["price_hourly"] == before["price_hourly"]
    run.cache.clear()                                                              # la base ne correspond plus à ses parties : le test suivant repart de zéro
