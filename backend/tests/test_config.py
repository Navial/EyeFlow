"""Tests de la validation de configuration (sans base de données)."""
from pathlib import Path

import pytest
import yaml

from flowmon.config import ConfigError, normalize, parse_config, read_config, validate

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
    assert len(cfg["resources"]) == 13
    assert len(cfg["entities"]) == 24
    assert len(cfg["flows"]) == 37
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
        next(t for t in raw["tariffs"] if t.get("entity"))["flow"] = "injection_pv"      # ce tarif a déjà une `entity`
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
    assert stocks == {"citerne_mazout": 10000, "silo_pse_brut": 12000, "silo_pse": 8000, "stock_sel": 800}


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
    assert [r["code"] for r in cfg["resources"] if r.get("valuation") == "tariff"] == ["elec", "mazout", "polystyrene", "sel"]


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
    labelled = (cfg["resources"] + cfg["zones"] + cfg["entities"] + [f for f in cfg["flows"] if f.get("name")])
    assert len(labelled) == 13 + 6 + 24
    for item in labelled:
        assert isinstance(item["name"], dict) and set(item["name"]) == set(I18N_LANGS), item.get("code")
    assert cfg["site"]["name"] == "Usine démo (fictive)"                              # le nom du site n'est PAS traduit (NOTES_N.md §6)
    described = [f for f in cfg["flows"] if isinstance(f.get("description"), dict)]
    assert len(described) == 20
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


def test_site_name_is_one_text_of_1_to_80_characters():
    from flowmon.config import SITE_NAME_MAX, site_name
    assert SITE_NAME_MAX == 80
    assert errors_after(lambda raw: raw["site"].__setitem__("name", "x" * 80)) == []
    assert has(errors_after(lambda raw: raw["site"].__setitem__("name", "x" * 81)), "site.name : 80 caractères au plus")
    assert has(errors_after(lambda raw: raw["site"].__setitem__("name", ["liste"])), "`name` doit être un texte ou un dictionnaire")
    assert has(errors_after(lambda raw: raw["site"].__setitem__("name", {"de": "Werk"})), "langue inconnue 'de'")
    assert site_name("  Usine  ") == "Usine" and site_name(None) is None and site_name("  ") is None and site_name({}) is None


def test_an_old_site_name_dictionary_is_still_accepted_and_keeps_en_else_the_first_language():
    from flowmon.config import site_name
    assert site_name({"fr": "Usine", "it": "Stabilimento", "en": "Plant"}) == "Plant"
    assert site_name({"it": "Stabilimento", "fr": "Usine"}) == "Usine"                 # sans anglais : en > fr > it
    assert errors_after(lambda raw: raw["site"].__setitem__("name", {"en": "Plant", "fr": "Usine", "it": "Stabilimento"})) == []
    assert has(errors_after(lambda raw: raw["site"].__setitem__("name", {"en": "x" * 81})), "site.name : 80 caractères au plus")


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


# --------------------------------------------------------------------- remplissages : une livraison vient de l'extérieur
def _warnings_after(mutator):
    raw = yaml.safe_load(DEMO.read_text(encoding="utf-8"))
    mutator(raw)
    errors, warnings = validate(normalize(raw))
    assert errors == []
    return warnings


def test_the_demo_has_no_refill_warning():
    warnings = _warnings_after(lambda raw: None)
    assert not any("livraison" in w for w in warnings)


def test_a_computed_inflow_from_an_internal_equipment_is_warned_about_it_is_not_a_delivery():
    def internal_computed(raw):
        f = next(f for f in raw["flows"] if f["from"] == "premousseur" and f["to"] == "silo_pse")
        f["mode"] = "computed"
        f.pop("sources", None)                      # un flux déduit d'un bilan n'a pas de source (le fichier d'usine le refuse)
    warnings = _warnings_after(internal_computed)
    assert any("silo_pse" in w and "ce n'est pas une livraison" in w for w in warnings)


def test_two_delivery_flows_for_one_stock_are_warned_about():
    def two(raw):
        raw["flows"].append({"from": "fournisseur_pse", "to": "silo_pse_brut", "resource": "polystyrene", "mode": "computed", "code": "livraison_bis"})
    assert any("silo_pse_brut" in w and "plusieurs flux de livraison" in w for w in _warnings_after(two))


def test_a_resource_with_refills_but_no_tariff_valuation_is_warned_about():
    def no_valuation(raw):
        next(r for r in raw["resources"] if r["code"] == "polystyrene").pop("valuation", None)
    assert any("polystyrene" in w and "valuation" in w for w in _warnings_after(no_valuation))


# =============================================================================== sources de valeur d'un flux (NOTES_H.md)
# Petites configurations construites ici (jamais la démo : elle évolue en parallèle).
def mini_raw(**sources_by_flow):
    """Usine minimale : trois flux (`f_elec`, `f_air`, `f_aux`) ; `sources_by_flow` donne la liste `sources:` d'un flux."""
    raw = {"version": 1, "site": {"code": "mini", "name": "Mini", "timezone": "Europe/Brussels"},
           "resources": [{"code": "elec", "name": "Électricité", "unit": "kWh", "color": "#ffcc00"},
                         {"code": "air", "name": "Air", "unit": "m3", "color": "#3399ff"}],
           "entities": [{"code": "a", "name": "A"}, {"code": "b", "name": "B"}, {"code": "c", "name": "C"}],
           "flows": [{"code": "f_elec", "from": "a", "to": "b", "resource": "elec"},
                     {"code": "f_air", "from": "b", "to": "c", "resource": "air"},
                     {"code": "f_aux", "from": "a", "to": "c", "resource": "elec"}]}
    for code, sources in sources_by_flow.items():
        next(f for f in raw["flows"] if f["code"] == code)["sources"] = sources
    return raw


def source_errors(**sources_by_flow):
    errors, _ = validate(normalize(mini_raw(**sources_by_flow)))
    return errors


def sensor(code="s1", **extra):
    return {"code": code, "kind": "sensor", "protocol": "modbus", **extra}


def estimate(code, method, **params):
    return {"code": code, "kind": "estimate", "method": method, "params": params}


WEEKDAY = [0] * 6 + [1, 3, 4, 4, 4, 4, 3, 4, 4, 4, 3, 1] + [0] * 6
OFF = [0] * 24


def test_a_flow_with_valid_sources_is_accepted_and_each_source_keeps_its_rank():
    raw = mini_raw(f_air=[sensor("s1", model="Débitmètre", name={"en": "Meter", "fr": "Débitmètre"}),
                          estimate("e_fixe", "fixed_rate", quantity_per_hour=5),
                          {"code": "m1", "kind": "manual", "priority": 10}, sensor("s2", status="planned")])
    cfg = normalize(raw)
    assert validate(cfg)[0] == []
    sources = next(f for f in cfg["flows"] if f["code"] == "f_air")["sources"]
    assert [s["rank"] for s in sources] == [1, 2, 3, 4]
    assert [s["priority"] for s in sources] == [1, 2, 10, 4]           # une priorité explicite l'emporte, sinon le rang
    assert [s["status"] for s in sources] == ["installed", "active", "active", "planned"]   # capteur : statut du matériel
    assert all(s["stale_after_hours"] == 3 and isinstance(s["params"], dict) for s in sources)
    assert "sources" not in next(f for f in cfg["flows"] if f["code"] == "f_elec")           # un flux sans source reste tel quel


def test_the_example_of_the_contract_is_valid():
    raw = mini_raw(f_air=[
        {"code": "cpt_air_1", "kind": "sensor", "protocol": "modbus", "model": "Débitmètre air", "status": "installed", "stale_after_hours": 3,
         "name": {"en": "Air flow meter", "fr": "Débitmètre d'air", "it": "Misuratore d'aria"}},
        {"code": "est_air_nominal", "kind": "estimate", "method": "nominal_power", "name": "Puissance nominale",
         "params": {"power_per_hour": 120, "running_flow": "f_elec", "running_threshold": 1}},
        {"code": "est_air_profil", "kind": "estimate", "method": "hourly_profile", "status": "active",
         "params": {"weekday": WEEKDAY, "weekend": OFF, "total_per_day": 2400}},        # week-end à 0 : valide
        {"code": "rel_air_index", "kind": "manual", "params": {"distribute": "flat"}}])
    assert validate(normalize(raw))[0] == []


def test_the_historical_sensor_shortcut_is_unchanged_and_can_live_with_sources():
    raw = mini_raw(f_air=[sensor("s1")])
    next(f for f in raw["flows"] if f["code"] == "f_elec")["sensor"] = {"code": "old", "protocol": "modbus", "status": "installed"}
    next(f for f in raw["flows"] if f["code"] == "f_air")["sensor"] = {"code": "old_air", "protocol": "mqtt"}
    cfg = normalize(raw)
    assert validate(cfg)[0] == []
    assert next(f for f in cfg["flows"] if f["code"] == "f_elec")["sensor"] == {"code": "old", "protocol": "modbus", "status": "installed"}
    assert "sources" not in next(f for f in cfg["flows"] if f["code"] == "f_elec")


def test_a_null_or_empty_sources_list_is_an_empty_list_and_a_non_list_is_refused():
    assert next(f for f in normalize(mini_raw(f_air=None))["flows"] if f["code"] == "f_air")["sources"] == []
    assert source_errors(f_air=[]) == []
    assert has(source_errors(f_air="oups"), "`sources` doit être une liste")
    assert has(source_errors(f_air=["oups"]), "doit être un dictionnaire")


def test_codes_are_mandatory_unique_in_the_whole_factory_and_different_from_the_sensor_shortcut_codes():
    assert has(source_errors(f_air=[{"kind": "manual"}]), "`code` manquant")
    assert has(source_errors(f_air=[sensor("x"), sensor("x")]), "source 'x' en double")
    assert has(source_errors(f_air=[sensor("x")], f_aux=[sensor("x")]), "source 'x' en double")        # même code dans un autre flux
    raw = mini_raw(f_air=[sensor("old")])
    next(f for f in raw["flows"] if f["code"] == "f_elec")["sensor"] = {"code": "old", "protocol": "modbus"}
    assert has(validate(normalize(raw))[0], "déjà celui du capteur du flux 'f_elec'")
    assert has(source_errors(f_air=[sensor("avec espace")]), "code invalide")
    assert has(source_errors(f_air=[sensor("a/b")]), "code invalide")


def test_kind_status_priority_stale_and_dates_are_checked():
    assert has(source_errors(f_air=[{"code": "x", "kind": "magique"}]), "kind 'magique' invalide")
    assert has(source_errors(f_air=[sensor("x", status="bogus")]), "statut 'bogus' invalide pour un capteur")
    assert source_errors(f_air=[sensor("x", status="active")]) == []                  # vocabulaire des sources accepté pour un capteur
    assert has(source_errors(f_air=[{"code": "x", "kind": "manual", "status": "installed"}]), "statut 'installed' invalide")
    for status in ("planned", "active", "faulty", "retired"):
        assert source_errors(f_air=[{"code": "x", "kind": "manual", "status": status}]) == []
    for bad in (0, -1, 1.5, "1", True):
        assert has(source_errors(f_air=[sensor("x", priority=bad)]), "`priority` doit être un entier >= 1"), bad
    for bad in (0, 2.5, "3"):
        assert has(source_errors(f_air=[sensor("x", stale_after_hours=bad)]), "`stale_after_hours` doit être un entier >= 1"), bad
    assert has(source_errors(f_air=[sensor("x", valid_from="hier")]), "`valid_from` invalide")
    assert has(source_errors(f_air=[sensor("x", valid_to="2026-13-45")]), "`valid_to` invalide")
    assert has(source_errors(f_air=[sensor("x", valid_from="2026-05-01", valid_to="2026-05-01")]), "`valid_to` doit être postérieure")
    assert has(source_errors(f_air=[sensor("x", valid_from="2026-05-02", valid_to="2026-05-01")]), "`valid_to` doit être postérieure")
    assert source_errors(f_air=[sensor("x", valid_from="2026-05-01", valid_to="2026-05-02")]) == []
    assert has(source_errors(f_air=[sensor("x", name={"de": "Zähler"})]), "langue inconnue 'de'")


def test_the_drift_tolerance_is_zero_or_between_one_and_a_hundred_percent():
    """`drift_tolerance_pct` (NOTES_H.md §11.1) : absent = défaut (15 %), 0 = contrôle désactivé, sinon 1..100."""
    for good in (0, 1, 15, 15.5, 100):
        assert source_errors(f_air=[sensor("x", drift_tolerance_pct=good)]) == [], good
        assert source_errors(f_air=[sensor("s"), estimate("e", "fixed_rate", quantity_per_hour=1) | {"drift_tolerance_pct": good}]) == [], good
    for bad in (-1, 0.5, 100.5, 101, "15", True, [15]):
        assert has(source_errors(f_air=[sensor("x", drift_tolerance_pct=bad)]), "`drift_tolerance_pct` doit valoir 0"), bad
    assert normalize(mini_raw(f_air=[sensor("x")]))["flows"][1]["sources"][0].get("drift_tolerance_pct") is None        # pas de valeur inventée


def test_a_sensor_needs_a_known_protocol_and_a_non_sensor_has_no_method():
    assert has(source_errors(f_air=[{"code": "x", "kind": "sensor"}]), "protocole 'None' invalide")
    assert has(source_errors(f_air=[{"code": "x", "kind": "sensor", "protocol": "telepathie"}]), "protocole 'telepathie' invalide")
    assert has(source_errors(f_air=[sensor("x", connection="http://")]), "`connection` doit être un dictionnaire")
    assert has(source_errors(f_air=[{"code": "x", "kind": "manual", "method": "fixed_rate"}]), "`method` n'a de sens que pour une estimation")


def test_estimate_methods_and_their_parameters_are_checked_one_by_one():
    assert has(source_errors(f_air=[{"code": "x", "kind": "estimate"}]), "méthode 'None' invalide")
    assert has(source_errors(f_air=[estimate("x", "magie")]), "méthode 'magie' invalide")
    # fixed_rate
    assert has(source_errors(f_air=[estimate("x", "fixed_rate")]), "`quantity_per_hour` manquant")
    assert has(source_errors(f_air=[estimate("x", "fixed_rate", quantity_per_hour=-1)]), "`quantity_per_hour` invalide")
    assert has(source_errors(f_air=[estimate("x", "fixed_rate", quantity_per_hour="5")]), "`quantity_per_hour` invalide")
    assert has(source_errors(f_air=[estimate("x", "fixed_rate", quantity_per_hour=5, debit=1)]), "paramètres inconnus pour la méthode fixed_rate : debit")
    ok = [{"days": [1, 2, 3, 4, 5], "from": 6, "to": 18}, {"days": [6], "from": 8.5, "to": 12}]
    assert source_errors(f_air=[estimate("x", "fixed_rate", quantity_per_hour=0, schedule=ok)]) == []
    for bad in ([], {"days": [1]}, [{"days": [1], "from": 18, "to": 6}], [{"days": [1], "from": 0, "to": 25}], [{"days": [8], "from": 0, "to": 5}],
                [{"days": [], "from": 0, "to": 5}], [{"days": [1], "from": 5, "to": 5}], [{"days": [1], "from": 0, "to": 5, "x": 1}], ["lundi"]):
        assert source_errors(f_air=[estimate("x", "fixed_rate", quantity_per_hour=1, schedule=bad)]), bad
    # flow_ratio
    assert has(source_errors(f_air=[estimate("x", "flow_ratio", ratio=2)]), "`flow` manquant")
    assert has(source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec")]), "`ratio` manquant")
    assert has(source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=-2)]), "`ratio` invalide")
    assert has(source_errors(f_air=[estimate("x", "flow_ratio", flow="fantome", ratio=2)]), "flux inconnu 'fantome'")
    assert has(source_errors(f_air=[estimate("x", "flow_ratio", flow="f_air", ratio=2)]), "propre flux")
    assert source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=2, offset_per_hour=-3)]) == []
    # nominal_power
    assert has(source_errors(f_air=[estimate("x", "nominal_power", running_flow="f_elec")]), "`power_per_hour` manquant")
    assert has(source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10)]), "`running_flow` manquant")
    assert has(source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10, running_flow="f_elec", load=1.5)]), "`load` invalide")
    assert has(source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10, running_flow="f_elec", idle_per_hour=-1)]), "`idle_per_hour` invalide")
    assert has(source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10, running_flow="f_elec", running_threshold=-1)]), "`running_threshold` invalide")
    assert has(source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10, running_flow="f_air")]), "propre flux")
    assert source_errors(f_air=[estimate("x", "nominal_power", power_per_hour=10, running_flow="f_elec", load=0.5, idle_per_hour=1,
                                         running_threshold=2)]) == []


def test_an_hourly_profile_needs_24_weights_twice_and_a_total_or_an_anchor():
    manual = {"code": "rel", "kind": "manual"}

    def profile(**params):
        return source_errors(f_air=[manual, estimate("x", "hourly_profile", **params)])
    assert profile(weekday=WEEKDAY, weekend=OFF, total_per_day=100) == []
    assert profile(weekday=WEEKDAY, weekend=WEEKDAY, anchor="rel") == []
    assert has(profile(weekday=WEEKDAY[:23], weekend=OFF, total_per_day=100), "`weekday` doit contenir exactement 24 poids")
    assert has(profile(weekday=WEEKDAY, total_per_day=100), "`weekend` manquant")
    assert has(profile(weekday=WEEKDAY[:-1] + [-1], weekend=OFF, total_per_day=100), "`weekday` : les 24 poids doivent être des nombres >= 0")
    assert has(profile(weekday=["a"] * 24, weekend=OFF, total_per_day=100), "`weekday` : les 24 poids doivent être des nombres >= 0")
    assert has(profile(weekday=OFF, weekend=OFF, total_per_day=100), "tous les poids à 0")
    assert has(profile(weekday=WEEKDAY, weekend=OFF), "`total_per_day` OU `anchor`")
    assert has(profile(weekday=WEEKDAY, weekend=OFF, total_per_day=100, anchor="rel"), "`total_per_day` OU `anchor`")
    assert has(profile(weekday=WEEKDAY, weekend=OFF, total_per_day=-5), "`total_per_day` invalide")
    assert has(profile(weekday=WEEKDAY, weekend=OFF, anchor="fantome"), "n'est pas une source manuelle")
    # l'ancre doit être une source MANUELLE du MÊME flux
    assert has(source_errors(f_air=[sensor("capt"), estimate("x", "hourly_profile", weekday=WEEKDAY, weekend=OFF, anchor="capt")]),
               "n'est pas une source manuelle")
    assert has(source_errors(f_aux=[manual], f_air=[estimate("x", "hourly_profile", weekday=WEEKDAY, weekend=OFF, anchor="rel")]),
               "n'est pas une source manuelle")


def test_a_manual_source_accepts_flat_or_profile_distribution_only():
    assert source_errors(f_air=[{"code": "m", "kind": "manual"}]) == []
    assert source_errors(f_air=[{"code": "m", "kind": "manual", "params": {"distribute": "flat"}}]) == []
    assert source_errors(f_air=[{"code": "m", "kind": "manual", "params": {"distribute": "profile", "weekday": WEEKDAY, "weekend": OFF}}]) == []
    assert has(source_errors(f_air=[{"code": "m", "kind": "manual", "params": {"distribute": "random"}}]), "`distribute` doit valoir")
    assert has(source_errors(f_air=[{"code": "m", "kind": "manual", "params": {"distribute": "profile"}}]), "`weekday` manquant")
    assert has(source_errors(f_air=[{"code": "m", "kind": "manual", "params": {"cadence": 1}}]), "paramètres inconnus")


def test_a_computed_flow_cannot_have_sources():
    raw = mini_raw(f_air=[sensor("s1")])
    next(f for f in raw["flows"] if f["code"] == "f_air")["mode"] = "computed"
    assert has(validate(normalize(raw))[0], "un flux `mode: computed` (déduit d'un bilan) ne peut pas avoir de `sources`")
    raw = mini_raw(f_air=[])                                                         # liste vide : rien à refuser
    next(f for f in raw["flows"] if f["code"] == "f_air")["mode"] = "computed"
    assert not has(validate(normalize(raw))[0], "ne peut pas avoir de `sources`")


def test_a_cycle_of_dependencies_between_flows_is_refused():
    errors = source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=1)],
                           f_elec=[estimate("y", "nominal_power", power_per_hour=1, running_flow="f_air")])
    assert len([e for e in errors if "cycle de dépendances" in e]) == 1 and has(errors, "'f_air' -> 'f_elec' -> 'f_air'")
    errors = source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=1)],           # cycle à trois flux
                           f_elec=[estimate("y", "flow_ratio", flow="f_aux", ratio=1)],
                           f_aux=[estimate("z", "flow_ratio", flow="f_air", ratio=1)])
    assert has(errors, "cycle de dépendances entre flux")
    assert source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=1)],             # une chaîne n'est pas un cycle
                         f_elec=[estimate("y", "flow_ratio", flow="f_aux", ratio=1)]) == []
    errors = source_errors(f_air=[estimate("x", "flow_ratio", flow="f_air", ratio=1)])           # un flux qui se lit lui-même
    assert has(errors, "propre flux (cycle)")


def test_a_retired_estimate_no_longer_counts_in_the_dependency_graph():
    retired = dict(estimate("y", "flow_ratio", flow="f_air", ratio=1), status="retired")
    assert source_errors(f_air=[estimate("x", "flow_ratio", flow="f_elec", ratio=1)], f_elec=[retired]) == []


def test_validation_through_parse_config_reports_source_errors_and_value_sources_function_works_on_a_minimal_config():
    from flowmon.sources import value_sources_config_errors
    raw = mini_raw(f_air=[estimate("x", "fixed_rate")])
    with pytest.raises(ConfigError) as exc:
        parse_config(yaml.safe_dump(raw).encode())
    assert "`quantity_per_hour` manquant" in str(exc.value)
    # l'API appelle la fonction avec un dictionnaire minimal, sources non normalisées (statut `active` pour un capteur, pas de priorité)
    minimal = {"flows": [{"code": "f1", "mode": "measured", "sources": [{"code": "s", "kind": "sensor", "protocol": "api", "status": "active"}]}]}
    assert value_sources_config_errors(minimal) == []
    assert value_sources_config_errors({}) == []
