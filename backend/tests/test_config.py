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


def test_a_loss_can_go_to_any_equipment_and_nothing_is_forbidden_as_an_origin():
    """Plus de rôle : une perte peut aller vers n'importe quel équipement, et n'importe lequel peut être une origine."""
    def mutate(raw):
        next(f for f in raw["flows"] if f.get("loss"))["to"] = "formeuse"
        raw["flows"].append({"from": "egout", "to": "formeuse", "resource": "eau_douce"})
    assert errors_after(mutate) == []


def test_removed_entity_keys_are_refused_with_an_explanation():
    def mutate(raw):
        raw["entities"][0].update({"kind": "machine", "type": "x", "attributes": {"a": 1}})
    errors = errors_after(mutate)
    assert all(has(errors, f"`{key}` n'existe plus") for key in ("kind", "type", "attributes"))


def test_flow_usage_and_maximum():
    def bad_usage(raw):
        raw["flows"][0]["usage"] = "stockage"
    def bad_max(raw):
        raw["flows"][0]["max"] = 0
    def max_on_transit(raw):
        flow = next(f for f in raw["flows"] if f.get("usage") == "transit")
        flow["max"] = 5
    assert has(errors_after(bad_usage), "usage 'stockage' invalide")
    assert has(errors_after(bad_max), "`max` doit être un nombre positif")
    assert has(errors_after(max_on_transit), "transit")


def test_a_stock_has_a_single_capacity_even_with_several_storage_inputs():
    def two_capacities(raw):
        raw["flows"].append({"from": "fournisseur_pse", "to": "silo_pse", "resource": "polystyrene_preexpanse", "usage": "storage", "max": 100})
    def second_input_without_capacity(raw):
        raw["flows"].append({"from": "fournisseur_pse", "to": "silo_pse", "resource": "polystyrene_preexpanse", "usage": "storage"})
    assert has(errors_after(two_capacities), "la capacité du stock 'silo_pse'")
    assert errors_after(second_input_without_capacity) == []


def test_zone_boundary_is_in_out_or_absent():
    def mutate(raw):
        raw["zones"][0]["boundary"] = "dehors"
    assert has(errors_after(mutate), "boundary 'dehors' invalide")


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


def test_invalid_color():
    def mutate(raw):
        raw["resources"][0]["color"] = "orange"
    assert has(errors_after(mutate), "couleur invalide")


def test_zone_cycle():
    def mutate(raw):
        raw["zones"][0]["parent"] = "production"
        raw["zones"][2]["parent"] = "production"
        raw["zones"][5]["parent"] = "exterieur_in"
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
    raw["entities"].append({"code": "isolee", "name": "Isolée"})
    errors, warnings = validate(normalize(raw))
    assert errors == []
    assert any("isolee" in w for w in warnings)


# --------------------------------------------------------------------- silo, prix indexés
def dynamic_tariff(raw):
    """Un tarif indexé sur la série de prix du marché (ajouté à la configuration de démo, qui n'en contient plus)."""
    tariff = {"code": "elec_dynamique", "resource": "elec", "series": "spot_be", "multiplier": 1.0, "adder": 0.13, "valid_from": "2027-06-01"}
    raw["tariffs"].append(tariff)
    return tariff


def test_demo_stocks_are_the_entities_with_a_storage_input():
    cfg = read_config(DEMO)
    stocks = {f["to"]: f["max"] for f in cfg["flows"] if f["usage"] == "storage"}
    assert stocks == {"citerne_mazout": 10000, "silo_pse": 8000}


def test_demo_tariffs_have_no_scenario_and_series_stay_available():
    cfg = read_config(DEMO)
    assert all("scenario" not in t for t in cfg["tariffs"])
    assert [s["code"] for s in cfg["price_series"]] == ["spot_be"]


def test_a_tariff_of_a_removed_scenario_is_ignored_with_a_warning():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    raw["tariffs"].append({"code": "elec_dyn", "scenario": "contrat_dynamique", "resource": "elec", "series": "spot_be",
                           "valid_from": "2026-01-01"})
    cfg = normalize(raw)
    errors, warnings = validate(cfg)
    assert errors == [] and all(t["code"] != "elec_dyn" for t in cfg["tariffs"])
    assert any("elec_dyn" in w and "scénario" in w for w in warnings)


def test_tariff_codes_reserved_for_the_application_are_refused():
    def mutate(raw):
        raw["tariffs"][0]["code"] = "app_12345678"
    assert has(errors_after(mutate), "réservé")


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


def test_overlapping_tariffs_of_the_same_scope_give_a_warning():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    twin = dict(raw["tariffs"][0])
    twin["code"] = twin["code"] + "_bis"
    raw["tariffs"].append(twin)
    errors, warnings = validate(normalize(raw))
    assert errors == []
    assert any("chevauchent" in w for w in warnings)


def test_demo_config_has_no_warning():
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


def test_valuation_without_a_file_tariff_is_fine_the_price_can_be_set_in_the_application():
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    next(r for r in raw["resources"] if r["code"] == "air")["valuation"] = "tariff"
    errors, warnings = validate(normalize(raw))
    assert errors == [] and not any("'air'" in w for w in warnings)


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
    assert len(labelled) == 1 + 12 + 6 + 21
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
