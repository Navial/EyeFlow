"""Simulation de l'usine pilote (tools/test_kit/simulation_pilote.py) : le modèle est cohérent et le paquet Home Assistant du dépôt est à jour. Sans base de données."""
import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "tools" / "test_kit"
sys.path.insert(0, str(KIT))
spec = importlib.util.spec_from_file_location("simulation_pilote", KIT / "simulation_pilote.py")
sim = importlib.util.module_from_spec(spec)
sys.modules["simulation_pilote"] = sim
spec.loader.exec_module(sim)


def test_paquet_ha_du_depot_est_a_jour():
    assert (ROOT / "collector" / "ha-simulation" / "flowmon_usine.yaml").read_text(encoding="utf-8") == sim.ha_package()


def test_tous_les_capteurs_simules_sont_dans_home_assistant():
    assert len(sim.HA_SENSORS) == 26 and len({e for e, _u, _n in sim.HA_SENSORS.values()}) == 26
    assert [s["sensor"] for s in sim.collector_sensors()].count("niv_silo_pse_brut") == 1
    assert len(sim.collector_sensors()) == 27                       # + la citerne (paquet flowmon_citerne.yaml)


def test_gabarits_ha_donnent_les_memes_valeurs_que_le_script():
    """Rend les gabarits Jinja du paquet (tels que HA les lit) et compare avec value_at : valeurs, silences (indisponible) et dérive."""
    jinja2 = pytest.importorskip("jinja2")
    yaml = pytest.importorskip("yaml")
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Brussels")
    env = jinja2.Environment()
    sensors = yaml.safe_load(sim.ha_package())["template"][0]["sensor"]
    by_entity = {"sensor." + sim.slug(x["name"]): x for x in sensors}
    code_of = {e: c for c, (e, _u, _n) in sim.HA_SENSORS.items()}
    compiled = {e: (env.from_string(x["state"]), env.from_string(x["availability"]) if "availability" in x else None) for e, x in by_entity.items()}
    start = dt.datetime(2026, 12, 7, 0, 0, tzinfo=tz)                   # un lundi, hors changement d'heure
    checked = silent = 0
    for k in range(0, 14 * 24 * 12, 7):                                  # 2 semaines, toutes les 35 minutes
        now = start + dt.timedelta(minutes=5 * k)
        for entity, (state_t, avail_t) in compiled.items():
            expected = sim.value_at(code_of[entity], now.astimezone(dt.timezone.utc), tz)
            available = True if avail_t is None else avail_t.render(now=lambda n=now: n).strip() == "True"
            assert available == (expected is not None), (entity, now)
            if expected is None:
                silent += 1
                continue
            got = float(state_t.render(now=lambda n=now: n))
            assert got == pytest.approx(expected, rel=1e-9, abs=2e-3), (entity, now, got, expected)
            checked += 1
    assert checked > 5000 and silent > 0


@pytest.mark.parametrize("how", range(0, 168, 7))
def test_bilans_de_la_semaine(how):
    q = sim.week_quantities(how)
    assert all(v >= 0 for v in q.values())


def test_la_semaine_est_periodique():
    tz = sim.local_tz()
    t = dt.datetime(2026, 12, 8, 15, 20, tzinfo=dt.timezone.utc)
    w = dt.timedelta(days=7)
    for code in ("debitmetre_mazout", "cpt_vapeur_formeuse", "niv_silo_pse_brut"):          # grandeurs instantanées : mêmes valeurs d'une semaine à l'autre
        assert sim.value_at(code, t, tz) == pytest.approx(sim.value_at(code, t + w, tz))
    a = sim.value_at("cpt_compresseur_elec", t, tz)                                          # index cumulé : +1 semaine de consommation, toujours la même
    b = sim.value_at("cpt_compresseur_elec", t + w, tz)
    c = sim.value_at("cpt_compresseur_elec", t + 2 * w, tz)
    assert b > a and (c - b) == pytest.approx(b - a, rel=1e-6)


def test_silo_reste_dans_ses_bornes():
    levels = [sim.silo_level_pct(h, f) for h in range(168) for f in (0.0, 0.5)]
    assert 15 < min(levels) and max(levels) <= 90.0001


def test_bilan_electrique_de_la_semaine_type():
    q = [sim.week_quantities(h) for h in range(sim.WEEK_HOURS)]
    used = sum(r[k] for r in q for k in ("compresseur", "chaudiere_elec", "osmoseur_elec", "premousseur_elec", "formeuse_elec"))
    assert sum(r["reseau"] + r["pv"] for r in q) == pytest.approx(used)
    assert sum(r["pv"] + r["pv_injection"] for r in q) > 0


def test_derive_permanente_sur_le_debitmetre_d_air():
    assert sim.drift("cpt_air_premousseur", 3) == pytest.approx(1.25)
    assert sim.drift("cpt_air_premousseur", 167) == pytest.approx(1.25)
