"""Noms déduits des sources (DECISIONS.md, 23/12/2026) : un exemple par méthode, sans base."""
import pytest

from flowmon.source_names import derived_name

FLOWS = {"ro": {"resource": "Eau osmosée", "to": "Cuve C3 (eau osmosée)"}}
ENTITIES = {"c5": "Cuve C5"}


def name(kind, method=None, params=None, lang="fr", unit="kWh", model=None):
    return derived_name({"code": "src_1", "kind": kind, "method": method, "params": params, "unit": unit, "model": model}, lang, FLOWS, ENTITIES)


@pytest.mark.parametrize("ratio, expected", [
    (0.1, "1/10 de Eau osmosée → Cuve C3"), (10, "10 × Eau osmosée → Cuve C3"), (1, "= Eau osmosée → Cuve C3"), (0.08, "0,08 × Eau osmosée → Cuve C3"),
    (1 / 3, "1/3 de Eau osmosée → Cuve C3"), (1 / 0.73, "1,37 × Eau osmosée → Cuve C3"), (0, "0 × Eau osmosée → Cuve C3"), (0.9, "0,9 × Eau osmosée → Cuve C3")])
def test_ratio(ratio, expected):
    assert name("estimate", "flow_ratio", {"flow": "ro", "ratio": ratio}) == f"Ratio · {expected}"


def test_each_method_and_kind():
    assert name("estimate", "fixed_rate", {"quantity_per_hour": 145}, unit="m3") == "Débit fixe · 145 m³/h"
    assert name("estimate", "nominal_power", {"power_per_hour": 4.5, "running_flow": "ro"}) == "Puissance nominale · 4,5 kWh/h"
    assert name("estimate", "hourly_profile", {"total_per_day": 115}) == "Profil horaire · 115 kWh/jour"
    assert name("estimate", "hourly_profile", {"anchor": "rel"}) == "Profil horaire · selon relevés"
    assert name("estimate", "stock_balance", {"stock": "c5"}) == "Bilan de stock · Cuve C5"
    assert name("manual", params={"distribute": "flat"}) == "Relevé de compteur"
    assert name("manual", params={"entry": "day"}) == "Saisie par jour"
    assert name("sensor", model="Compteur M-Bus (via Home Assistant)") == "Capteur · Compteur M-Bus"
    assert name("sensor") == "Capteur · src_1"
    assert name("estimate", "flow_ratio", {"flow": "ro", "ratio": 0.08}, lang="en").startswith("Ratio · 0.08 × ")
    assert name("estimate", "fixed_rate", {"quantity_per_hour": 0.00001}) == "Débit fixe · 0,00001 kWh/h"
