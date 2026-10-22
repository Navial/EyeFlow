"""Tests de la validation de configuration (sans base de données)."""
from pathlib import Path

import pytest
import yaml

from flowmon.config import ConfigError, normalize, read_config, validate

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "config" / "usine_demo.yaml"


def errors_after(mutator):
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    mutator(raw)
    errors, _ = validate(normalize(raw))
    return errors


def has(errors, text):
    return any(text in e for e in errors)


def test_demo_config_is_valid():
    cfg = read_config(DEMO)
    assert len(cfg["entities"]) == 16
    assert len(cfg["flows"]) == 25
    assert len(cfg["_sha256"]) == 64
    assert cfg["_warnings"] == []


def test_default_flow_code_is_generated():
    cfg = read_config(DEMO)
    codes = {f["code"] for f in cfg["flows"]}
    assert "reseau_elec>tableau_elec:elec" in codes
    assert "injection_pv" in codes          # code explicite conservé


def test_unknown_resource_in_flow():
    def mutate(raw):
        raw["flows"][0]["resource"] = "plasma"
    assert has(errors_after(mutate), "ressource inconnue 'plasma'")


def test_unknown_entity_in_flow():
    def mutate(raw):
        raw["flows"][0]["to"] = "machine_fantome"
    assert has(errors_after(mutate), "destination inconnue 'machine_fantome'")


def test_loss_flow_must_go_to_a_sink():
    def mutate(raw):
        loss = next(f for f in raw["flows"] if f.get("loss"))
        loss["to"] = "formeuse"
    assert has(errors_after(mutate), "doit aller vers une entité de kind 'sink'")


def test_a_sink_cannot_be_a_source_of_flow():
    def mutate(raw):
        raw["flows"].append({"from": "egout", "to": "formeuse", "resource": "eau_douce"})
    assert has(errors_after(mutate), "sortie du système")


def test_duplicate_codes():
    def mutate(raw):
        raw["entities"].append(dict(raw["entities"][0]))
    assert has(errors_after(mutate), "en double")


def test_flow_to_itself():
    def mutate(raw):
        raw["flows"].append({"from": "formeuse", "to": "formeuse", "resource": "elec"})
    assert has(errors_after(mutate), "identiques")


def test_tariff_with_gap_is_rejected():
    def mutate(raw):
        raw["tariffs"][0]["periods"].pop()     # retire les week-ends
    assert has(errors_after(mutate), "168 heures")


def test_tariff_with_overlap_is_rejected():
    def mutate(raw):
        raw["tariffs"][0]["periods"].append(
            {"name": "HP", "days": [1], "hours": [8, 9], "unit_price": 0.5})
    assert has(errors_after(mutate), "se chevauchent")


def test_tariff_scope_is_exclusive():
    def mutate(raw):
        raw["tariffs"][2]["flow"] = "injection_pv"      # ce tarif a déjà une `entity`
    assert has(errors_after(mutate), "exclusifs")


def test_tariff_end_before_start():
    def mutate(raw):
        raw["tariffs"][0]["valid_to"] = "2025-01-01"
    assert has(errors_after(mutate), "postérieure")


def test_negative_price():
    def mutate(raw):
        raw["tariffs"][0]["periods"][0]["unit_price"] = -1
    assert has(errors_after(mutate), "unit_price")


def test_invalid_color_and_kind():
    def mutate(raw):
        raw["resources"][0]["color"] = "orange"
        raw["entities"][0]["kind"] = "robot"
    errors = errors_after(mutate)
    assert has(errors, "couleur invalide") and has(errors, "kind 'robot'")


def test_zone_cycle():
    def mutate(raw):
        raw["zones"][0]["parent"] = "production"
        raw["zones"][1]["parent"] = "production"
        raw["zones"][4]["parent"] = "exterieur"
    assert has(errors_after(mutate), "cycle")


def test_all_errors_are_reported_together():
    def mutate(raw):
        raw["version"] = 99
        raw["flows"][0]["resource"] = "plasma"
        raw["site"]["timezone"] = "Mars/Olympus"
    errors = errors_after(mutate)
    assert len(errors) >= 3


def test_read_config_raises_config_error(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: 1\nsite: {}\n", encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        read_config(bad)
    assert "site.code" in str(exc.value)


def test_orphan_entity_is_a_warning_not_an_error():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    raw["entities"].append({"code": "isolee", "name": "Isolée", "kind": "machine"})
    errors, warnings = validate(normalize(raw))
    assert errors == []
    assert any("isolee" in w for w in warnings)
