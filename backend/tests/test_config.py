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
    assert len(cfg["resources"]) == 12
    assert len(cfg["entities"]) == 21
    assert len(cfg["flows"]) == 34
    assert len(cfg["price_series"]) == 1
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


# --------------------------------------------------------------------- silo, prix indexés, scénarios
def dynamic_tariff(raw):
    return next(t for t in raw["tariffs"] if t["code"] == "elec_dynamique")


def test_storage_is_a_valid_entity_kind():
    cfg = read_config(DEMO)
    assert {e["code"] for e in cfg["entities"] if e["kind"] == "storage"} == {"citerne_mazout", "silo_pse"}


def test_dynamic_tariff_defaults_and_scenario():
    cfg = read_config(DEMO)
    dynamic = next(t for t in cfg["tariffs"] if t["code"] == "elec_dynamique")
    assert dynamic["scenario"] == "contrat_dynamique" and dynamic["series"] == "spot_be"
    assert all(t["scenario"] == "actual" for t in cfg["tariffs"] if t["code"] != "elec_dynamique")


def test_tariff_series_must_exist():
    def mutate(raw):
        dynamic_tariff(raw)["series"] = "inconnue"
    assert has(errors_after(mutate), "série de prix inconnue 'inconnue'")


def test_tariff_series_and_periods_are_exclusive():
    def mutate(raw):
        dynamic_tariff(raw)["periods"] = [{"name": "tout", "days": [1, 2, 3, 4, 5, 6, 7],
                                           "hours": list(range(24)), "unit_price": 0.2}]
    assert has(errors_after(mutate), "exclusifs")


def test_tariff_series_must_have_the_same_resource():
    def mutate(raw):
        dynamic_tariff(raw)["resource"] = "mazout"
    assert has(errors_after(mutate), "diffère de celle de la série")


def test_multiplier_requires_a_series():
    def mutate(raw):
        raw["tariffs"][0]["multiplier"] = 2
    assert has(errors_after(mutate), "n'ont de sens qu'avec une série")


def test_negative_multiplier_is_rejected_but_negative_adder_is_allowed():
    def bad(raw):
        dynamic_tariff(raw)["multiplier"] = -1
    assert has(errors_after(bad), "multiplier")

    def ok(raw):
        dynamic_tariff(raw)["adder"] = -0.02
    assert errors_after(ok) == []


def test_invalid_scenario_name():
    def mutate(raw):
        dynamic_tariff(raw)["scenario"] = "Contrat Dynamique"
    assert has(errors_after(mutate), "scenario")


def test_overlapping_tariffs_of_the_same_scenario_give_a_warning():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    twin = dict(dynamic_tariff(raw))
    twin["code"] = "elec_dynamique_bis"
    raw["tariffs"].append(twin)
    errors, warnings = validate(normalize(raw))
    assert errors == []
    assert any("contrat_dynamique" in w and "chevauchent" in w for w in warnings)


def test_a_scenario_does_not_conflict_with_the_actual_tariff_of_the_same_scope():
    # elec_2026 (scénario actual) et elec_dynamique (contrat_dynamique) couvrent la même période : normal
    assert read_config(DEMO)["_warnings"] == []


# --------------------------------------------------------------------- pictogrammes et valorisation en euros
def test_demo_resources_and_entities_have_icons_and_electricity_is_valued():
    cfg = read_config(DEMO)
    assert all(r.get("icon") for r in cfg["resources"])
    assert all((e.get("display") or {}).get("icon") for e in cfg["entities"])
    assert [r["code"] for r in cfg["resources"] if r.get("valuation") == "tariff"] == ["elec", "mazout"]


def test_invalid_icon_names_are_rejected():
    def bad(raw):
        raw["resources"][0]["icon"] = "Zap!"
        raw["entities"][0]["display"] = {"icon": "Chaudière"}
    errors = errors_after(bad)
    assert has(errors, "icon invalide 'Zap!'") and has(errors, "display.icon invalide")


def test_unknown_valuation_is_rejected():
    assert has(errors_after(lambda raw: raw["resources"][0].update(valuation="orders")), "valuation 'orders' invalide")


def test_valuation_without_a_tariff_is_a_warning():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    next(r for r in raw["resources"] if r["code"] == "air")["valuation"] = "tariff"
    errors, warnings = validate(normalize(raw))
    assert errors == [] and any("'air'" in w and "aucun tarif" in w for w in warnings)


# --------------------------------------------------------------------- noms traduits (en / fr / it)
from flowmon.config import I18N_LANGS, i18n_split  # noqa: E402


def test_i18n_split_text_and_dictionary():
    assert i18n_split("Chaudière") == ("Chaudière", None)             # texte simple : valable pour toutes les langues
    assert i18n_split({"en": "Boiler", "fr": "Chaudière", "it": "Caldaia"}) == (
        "Boiler", {"en": "Boiler", "fr": "Chaudière", "it": "Caldaia"})
    assert i18n_split({"it": "Caldaia", "fr": "Chaudière"}) == ("Chaudière", {"fr": "Chaudière", "it": "Caldaia"})  # sans anglais : en > fr > it
    assert i18n_split({"it": " Caldaia "}) == ("Caldaia", {"it": "Caldaia"})
    assert i18n_split(None) == (None, None) and i18n_split("") == (None, None) and i18n_split({}) == (None, None)


def test_demo_names_are_translated_into_every_language():
    cfg = read_config(DEMO)
    labelled = ([cfg["site"]] + cfg["resources"] + cfg["zones"] + cfg["entities"]
                + [f for f in cfg["flows"] if f.get("name")])
    assert len(labelled) == 1 + 12 + 5 + 21
    for item in labelled:
        assert isinstance(item["name"], dict) and set(item["name"]) == set(I18N_LANGS), item.get("code", "site")
    described = [f for f in cfg["flows"] if isinstance(f.get("description"), dict)]
    assert len(described) == 17
    assert all(set(f["description"]) == set(I18N_LANGS) for f in described)
    assert i18n_split(cfg["resources"][1]["name"])[0] == "Heating oil"             # `name` en base = anglais


def test_a_plain_text_name_is_accepted_everywhere():
    def mutate(raw):
        raw["resources"][0]["name"] = "Électricité"
        raw["entities"][0]["name"] = "Réseau"
        raw["zones"][0]["name"] = "Dehors"
        raw["site"]["name"] = "Usine"
        raw["flows"][0]["name"] = "Autoconsommation"
        raw["flows"][0]["description"] = "Texte simple"
    assert errors_after(mutate) == []


def test_a_name_dictionary_with_a_single_language_is_accepted():
    def mutate(raw):
        raw["resources"][0]["name"] = {"fr": "Électricité"}
        raw["flows"][0]["description"] = {"it": "Autoconsumo"}
    assert errors_after(mutate) == []


def test_unknown_language_in_a_name_is_rejected():
    def mutate(raw):
        raw["entities"][0]["name"] = {"en": "Grid", "de": "Netz"}
    errors = errors_after(mutate)
    assert has(errors, "langue inconnue 'de'") and has(errors, "attendu : en, fr, it")


def test_empty_or_invalid_name_dictionary_is_rejected():
    def empty(raw):
        raw["zones"][0]["name"] = {}
    assert has(errors_after(empty), "`name` manquant")

    def blank(raw):
        raw["resources"][0]["name"] = {"en": "  ", "fr": 3}
    errors = errors_after(blank)
    assert sum("texte vide ou invalide" in e for e in errors) == 2

    def wrong_type(raw):
        raw["entities"][0]["name"] = ["Réseau"]
    assert has(errors_after(wrong_type), "texte ou un dictionnaire")


def test_flow_name_and_description_are_validated_but_optional():
    def mutate(raw):
        raw["flows"][0]["name"] = {"es": "x"}
        raw["flows"][1]["description"] = {"fr": ""}
    errors = errors_after(mutate)
    assert has(errors, "flux ") and has(errors, "langue inconnue 'es'") and has(errors, "pour la langue 'fr'")


def test_only_names_and_flow_descriptions_can_be_translated():
    def mutate(raw):
        raw["entities"][0]["description"] = {"en": "x"}
        raw["resources"][0]["description"] = {"en": "x"}
    errors = errors_after(mutate)
    assert sum("doit être un texte simple" in e for e in errors) == 2
