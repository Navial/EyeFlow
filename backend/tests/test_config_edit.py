"""Modifications ciblées du fichier d'usine (config_edit) : sans base de données."""
import difflib
from pathlib import Path

import pytest
import yaml

from flowmon import config_edit as ce
from flowmon.config import ConfigError, parse_config

ROOT = Path(__file__).resolve().parents[2]
DEMO = (ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8")


def changed_lines(before: str, after: str) -> list[str]:
    return [l for l in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]


def test_render_item_reads_back_identically():
    item = {"code": "x", "name": "Électricité « verte »", "unit": "kWh", "color": "#00FF00", "on": "yes",
            "n": 0.00001, "ok": True, "display": {"icon": "zap"}, "days": [1, 2], "empty": None}
    text = ce.render_item(item, 4)
    assert yaml.safe_load(text) == ce._clean(item)
    assert '"#00FF00"' in text and "unit: kWh" in text and '"yes"' in text   # mot réservé YAML : entre guillemets


def test_long_item_is_wrapped_under_the_brace():
    item = {"code": "c", "name": "N" * 70, "zone": "production", "description": "D" * 60}
    text = ce.render_item(item, 4)
    assert "\n      " in text and all(len(l) <= ce.MAX_WIDTH + 10 for l in text.splitlines())
    assert yaml.safe_load(text) == item


def test_add_resource_touches_one_line_and_keeps_comments():
    out = ce.upsert_resource(DEMO, "gaz", {"name": "Gaz naturel", "unit": "kWh", "category": "energy",
                                           "color": "#FF7043", "icon": "flame", "valuation": None}, True)
    assert changed_lines(DEMO, out) == ['+  - { code: gaz, name: "Gaz naturel", unit: kWh, category: energy, color: "#FF7043", icon: flame }']
    assert out.count("HYPOTHÈSE") == DEMO.count("HYPOTHÈSE")
    cfg = parse_config(out.encode())
    assert cfg["resources"][-1]["code"] == "gaz"


def test_update_keeps_unmanaged_keys_and_unchanged_items_untouched():
    out = ce.upsert_entity(DEMO, "panneau_solaire", {"name": "Panneaux PV", "icon": "sun", "description": "Puissance crête : 99 kWc"}, None, False)
    item = next(e for e in yaml.safe_load(out)["entities"] if e["code"] == "panneau_solaire")
    assert item["name"] == "Panneaux PV" and item["zone"] == "energie" and item["description"] == "Puissance crête : 99 kWc"
    same = next(e for e in yaml.safe_load(DEMO)["entities"] if e["code"] == "panneau_solaire")["name"]   # {en, fr, it}
    assert ce.upsert_entity(DEMO, "panneau_solaire", {"name": same, "icon": "sun"}, None, False) == DEMO


def test_translated_names_are_written_quoted_like_the_file():
    out = ce.upsert_zone(DEMO, "stock", {"name": {"en": "Storage", "fr": "Stockage", "it": "Magazzino"}}, True)
    assert '  - { code: stock, name: { en: "Storage", fr: "Stockage", it: "Magazzino" } }' in out
    parse_config(out.encode())


def test_empty_value_removes_the_key():
    out = ce.upsert_resource(DEMO, "mazout", {"icon": None, "description": ""}, False)
    item = next(r for r in yaml.safe_load(out)["resources"] if r["code"] == "mazout")
    assert "icon" not in item and "description" not in item


def test_new_machine_with_flows_is_valid():
    out = ce.upsert_entity(DEMO, "broyeur", {"name": "Broyeur", "zone": "production", "icon": "recycle"},
                           [{"direction": "in", "resource": "elec", "other": "tableau_elec", "max": 15},
                            {"direction": "out", "resource": "chaleur", "other": "pertes_chaleur", "loss": True}], True)
    cfg = parse_config(out.encode())
    codes = {f["code"] for f in cfg["flows"]}
    assert {"tableau_elec>broyeur:elec", "broyeur>pertes_chaleur:chaleur"} <= codes
    assert not [w for w in cfg["_warnings"] if "broyeur" in w]


def test_removing_a_flow_deletes_its_lines_even_in_block_style():
    keep = [f for f in ce.entity_flows(ce.load(DEMO), "reseau_elec") if f["code"] != "reseau_elec>tableau_elec:elec"]
    out = ce.upsert_entity(DEMO, "reseau_elec", {}, keep, False)
    assert "cpt_reseau" not in out and "Soutirage sur le réseau" not in out
    assert "# --- Électricité ---" in out
    parse_config(out.encode())


def test_removing_a_flow_used_by_a_tariff_is_refused_by_validation():
    keep = [f for f in ce.entity_flows(ce.load(DEMO), "panneau_solaire") if f["code"] != "injection_pv"]
    out = ce.upsert_entity(DEMO, "panneau_solaire", {}, keep, False)
    with pytest.raises(ConfigError, match="injection_pv"):
        parse_config(out.encode())


def test_codes_are_checked():
    with pytest.raises(ce.EditError) as exc:
        ce.upsert_zone(DEMO, "energie", {"name": "Doublon"}, True)
    assert exc.value.status == 409
    with pytest.raises(ce.EditError):
        ce.upsert_zone(DEMO, "Zone B", {"name": "Mauvais code"}, True)
    with pytest.raises(ce.EditError) as exc:
        ce.upsert_zone(DEMO, "inconnue", {"name": "?"}, False)
    assert exc.value.status == 404


def test_append_to_missing_or_empty_section():
    text = "version: 1\nzones: []\n"
    out = ce.upsert_zone(text, "a", {"name": "A"}, True)
    assert yaml.safe_load(out)["zones"] == [{"code": "a", "name": "A"}]
    out = ce.upsert_resource("version: 1\n", "r", {"name": "R", "unit": "kg", "category": "material", "color": "#123456"}, True)
    assert yaml.safe_load(out)["resources"][0]["code"] == "r"


def test_new_input_line_can_be_a_stock_or_transit_with_a_maximum():
    out = ce.upsert_entity(DEMO, "silo_pse", {}, [{"code": f["code"]} for f in ce.entity_flows(ce.load(DEMO), "silo_pse")]
                           + [{"direction": "in", "resource": "polystyrene_preexpanse", "other": "fournisseur_pse", "usage": "storage"},
                              {"direction": "in", "resource": "elec", "other": "tableau_elec", "usage": "transit"},
                              {"direction": "in", "resource": "air", "other": "compresseur", "usage": "consumption", "max": 3.5}], False)
    flows = {f["code"]: f for f in parse_config(out.encode())["flows"]}
    assert flows["fournisseur_pse>silo_pse:polystyrene_preexpanse"]["usage"] == "storage"
    assert "max" not in flows["fournisseur_pse>silo_pse:polystyrene_preexpanse"]
    assert flows["tableau_elec>silo_pse:elec"]["usage"] == "transit"
    assert flows["compresseur>silo_pse:air"]["usage"] == "consumption" and flows["compresseur>silo_pse:air"]["max"] == 3.5
    assert "usage: consumption" not in "\n".join(l for l in out.splitlines() if not l.lstrip().startswith("#"))   # le défaut n'est pas écrit


def test_changing_the_usage_of_an_existing_line_keeps_the_rest_of_the_line():
    code = "tableau_elec>compresseur:elec"
    keep = [{"code": f["code"]} for f in ce.entity_flows(ce.load(DEMO), "compresseur")]
    keep = [{"code": c["code"], "usage": "transit"} if c["code"] == code else c for c in keep]
    out = ce.upsert_entity(DEMO, "compresseur", {}, keep, False)
    flow = next(f for f in parse_config(out.encode())["flows"] if f["code"] == code)
    assert flow["usage"] == "transit" and "max" not in flow                  # le maximum n'a pas de sens en transit
    back = ce.upsert_entity(out, "compresseur", {}, [{"code": c["code"], "usage": "consumption", "max": 40} if c["code"] == code else {"code": c["code"]} for c in keep], False)
    flow = next(f for f in parse_config(back.encode())["flows"] if f["code"] == code)
    assert flow["usage"] == "consumption" and flow["max"] == 40


def test_a_maximum_can_be_removed_from_an_existing_line():
    code = "tableau_elec>compresseur:elec"
    keep = [{"code": f["code"]} for f in ce.entity_flows(ce.load(DEMO), "compresseur")]
    with_max = ce.upsert_entity(DEMO, "compresseur", {}, [{"code": c["code"], "max": 40} if c["code"] == code else c for c in keep], False)
    assert next(f for f in parse_config(with_max.encode())["flows"] if f["code"] == code)["max"] == 40
    cleared = ce.upsert_entity(with_max, "compresseur", {}, [{"code": c["code"], "no_max": True} if c["code"] == code else c for c in keep], False)
    assert "max" not in next(f for f in parse_config(cleared.encode())["flows"] if f["code"] == code)


def _keep(entity):
    return [{"code": f["code"]} for f in ce.entity_flows(ce.load(DEMO), entity)]


def test_changing_the_origin_of_an_input_keeps_the_code_of_the_flow():
    code = "tableau_elec>compresseur:elec"
    out = ce.upsert_entity(DEMO, "compresseur", {}, [{"code": c["code"], "other": "reseau_elec"} if c["code"] == code else c for c in _keep("compresseur")], False)
    flow = next(f for f in parse_config(out.encode())["flows"] if f["code"] == code)      # même code : l'historique suit
    assert flow["from"] == "reseau_elec" and flow["to"] == "compresseur" and flow["max"] == 37
    assert yaml.safe_load(out)["flows"][[ce.flow_code(f) for f in yaml.safe_load(DEMO)["flows"]].index(code)]["code"] == code   # écrit dans le fichier
    assert ce.upsert_entity(out, "compresseur", {}, [{"code": c["code"], "other": "reseau_elec"} if c["code"] == code else c for c in _keep("compresseur")], False) == out


def test_changing_the_destination_of_an_output_and_marking_it_as_a_loss():
    code = "compresseur>formeuse:air"
    out = ce.upsert_entity(DEMO, "compresseur", {}, [{"code": c["code"], "other": "premousseur", "loss": True} if c["code"] == code else c for c in _keep("compresseur")], False)
    flow = next(f for f in parse_config(out.encode())["flows"] if f["code"] == code)
    assert flow["to"] == "premousseur" and flow["loss"] is True
    back = ce.upsert_entity(out, "compresseur", {}, [{"code": c["code"], "loss": False} if c["code"] == code else c for c in _keep("compresseur")], False)
    assert not next(f for f in parse_config(back.encode())["flows"] if f["code"] == code)["loss"]


def test_an_end_cannot_be_the_machine_itself():
    code = "compresseur>formeuse:air"
    with pytest.raises(ce.EditError):
        ce.upsert_entity(DEMO, "compresseur", {}, [{"code": c["code"], "other": "compresseur"} if c["code"] == code else c for c in _keep("compresseur")], False)


def _codes(text, section, keep):
    return [x["code"] for x in yaml.safe_load(text)[section] if keep(x)]


def test_reordering_siblings_moves_only_their_lines_and_keeps_the_comments():
    machines = _codes(DEMO, "entities", lambda e: e.get("zone") == "utilites")
    out = ce.reorder_items(DEMO, "entities", list(reversed(machines)), lambda e: e.get("zone") == "utilites")
    assert _codes(out, "entities", lambda e: e.get("zone") == "utilites") == list(reversed(machines))
    assert sorted(_codes(out, "entities", lambda e: True)) == sorted(_codes(DEMO, "entities", lambda e: True))   # rien perdu ni dupliqué
    assert out.count("HYPOTHÈSE") == DEMO.count("HYPOTHÈSE") and out.count("#") == DEMO.count("#")
    others = lambda text: [c for c in _codes(text, "entities", lambda e: True) if c not in machines]
    assert others(out) == others(DEMO)                                       # les autres éléments ne bougent pas
    parse_config(out.encode())
    assert ce.reorder_items(DEMO, "entities", machines, lambda e: e.get("zone") == "utilites") == DEMO


def test_reordering_accepts_a_part_of_the_siblings_and_refuses_strangers():
    machines = _codes(DEMO, "entities", lambda e: e.get("zone") == "utilites")
    part = [machines[2], machines[0]]                                                    # la liste de l'interface peut en omettre
    out = ce.reorder_items(DEMO, "entities", part, lambda e: e.get("zone") == "utilites")
    now = _codes(out, "entities", lambda e: e.get("zone") == "utilites")
    assert now[1] == machines[1] and now[0] == machines[2] and now[2] == machines[0]     # le voisin omis garde sa place
    for wrong in (machines + ["compresseur"], machines[:-1] + ["inconnu"], ["reseau_elec"], [machines[0], machines[0]]):
        with pytest.raises(ce.EditError) as exc:
            ce.reorder_items(DEMO, "entities", wrong, lambda e: e.get("zone") == "utilites")
        assert exc.value.status == 409


def test_resource_groups_order_is_written_before_the_resources_and_replaced_next_time():
    once = ce.set_groups(DEMO, ["water", "energy", "utility", "material"])
    assert once.index("groups: [water") < once.index("\nresources:")
    twice = ce.set_groups(once, ["material", "water", "energy", "utility"])
    assert twice.count("groups:") == 1 and parse_config(twice.encode())["groups"] == ["material", "water", "energy", "utility"]
    from flowmon.config import group_order
    assert group_order({"groups": ["water"]}) == ["water", "energy", "utility", "material"]
    with pytest.raises(ConfigError, match="groups"):
        parse_config(DEMO.replace("\nresources:", "\ngroups: [energy, nimporte]\nresources:", 1).encode())


# ----------------------------------------------------------------------------- update_flow (PATCH /flows/{code}, NOTES_H.md §11.2)
def flow_of(text: str, code: str) -> dict:
    return next(f for f in yaml.safe_load(text)["flows"] if ce.flow_code(f) == code)


def changed_region(before: str, after: str) -> tuple[list[str], list[str]]:
    """Plage contiguë de lignes qui diffère (hors début et fin communs) : (avant, après)."""
    a, b = before.splitlines(), after.splitlines()
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[-1 - j] == b[-1 - j]:
        j += 1
    return a[i:len(a) - j], b[i:len(b) - j]


def test_update_flow_changes_only_what_is_given_and_leaves_the_rest_of_the_file_alone():
    code = "tableau_elec>compresseur:elec"                                       # max: 37 et un compteur simulé (`sources:`), écrit sur plusieurs lignes dans le fichier d'usine
    out = ce.update_flow(DEMO, code, {"max": 40})
    old, new = changed_region(DEMO, out)                                         # l'éditeur réécrit le flux EN ENTIER (un seul bloc) ; tout le reste du fichier est identique
    assert old and new and "cpt_compresseur_elec" in "\n".join(old) and "cpt_compresseur_elec" in "\n".join(new)
    assert old[0].startswith("  - from: tableau_elec") and new[0].startswith("  - { from: tableau_elec, to: compresseur, resource: elec, max: 40")
    assert len(old) <= 8 and len(new) <= 3
    assert flow_of(out, code)["max"] == 40 and flow_of(out, code)["sources"] == flow_of(DEMO, code)["sources"]       # ses sources sont conservées
    assert out.count("HYPOTHÈSE") == DEMO.count("HYPOTHÈSE")
    parse_config(out.encode())
    assert ce.update_flow(DEMO, code, {"max": 37}) == DEMO                        # rien ne change : le fichier est rendu tel quel
    assert ce.update_flow(DEMO, code, {}) == DEMO


def test_update_flow_removes_the_maximum_and_the_description_when_asked():
    code = "tableau_elec>compresseur:elec"
    out = ce.update_flow(DEMO, code, {"max": None})
    assert "max" not in flow_of(out, code)
    out = ce.update_flow(DEMO, "silo_pse>formeuse:polystyrene_preexpanse", {"description": None})
    assert "description" not in flow_of(out, "silo_pse>formeuse:polystyrene_preexpanse")
    out = ce.update_flow(out, "silo_pse>formeuse:polystyrene_preexpanse", {"description": {"en": "Feeding", "fr": "Alimentation"}})
    assert flow_of(out, "silo_pse>formeuse:polystyrene_preexpanse")["description"] == {"en": "Feeding", "fr": "Alimentation"}
    out = ce.update_flow(out, "silo_pse>formeuse:polystyrene_preexpanse", {"description": "Texte simple"})
    assert flow_of(out, "silo_pse>formeuse:polystyrene_preexpanse")["description"] == "Texte simple"
    parse_config(out.encode())


def test_update_flow_usage_and_loss_follow_the_rules_of_the_equipment_form():
    code = "tableau_elec>compresseur:elec"                                       # consommation avec un maximum
    out = ce.update_flow(DEMO, code, {"usage": "transit"})
    assert flow_of(out, code)["usage"] == "transit" and "max" not in flow_of(out, code)         # un flux en transit n'a pas de maximum : retiré
    out = ce.update_flow(out, code, {"usage": "consumption", "max": 12})
    assert "usage" not in flow_of(out, code) and flow_of(out, code)["max"] == 12                 # « consommation » est la valeur par défaut : clé retirée
    out = ce.update_flow(out, code, {"loss": True})
    assert flow_of(out, code)["loss"] is True and "max" not in flow_of(out, code) and "usage" not in flow_of(out, code)
    out = ce.update_flow(out, code, {"loss": False, "usage": "storage", "max": 500})
    assert "loss" not in flow_of(out, code) and flow_of(out, code)["usage"] == "storage" and flow_of(out, code)["max"] == 500


@pytest.mark.parametrize("fields, message", [
    ({"loss": True, "usage": "transit"}, "perte n'a pas d'usage"),
    ({"loss": True, "max": 5}, "perte n'a pas de maximum"),
    ({"usage": "transit", "max": 5}, "transit n'a pas de maximum")])
def test_update_flow_refuses_contradictory_values_instead_of_ignoring_them(fields, message):
    with pytest.raises(ce.EditError, match=message) as err:
        ce.update_flow(DEMO, "tableau_elec>compresseur:elec", fields)
    assert err.value.status == 422


def test_update_flow_refuses_a_max_on_an_existing_loss_and_an_unknown_flow():
    with pytest.raises(ce.EditError, match="perte n'a pas de maximum"):
        ce.update_flow(DEMO, "adoucisseur>egout:eau_sale", {"max": 3})
    with pytest.raises(ce.EditError, match="flux inconnu") as err:
        ce.update_flow(DEMO, "nimporte>quoi:elec", {"max": 3})
    assert err.value.status == 404


def test_update_flow_keeps_the_sources_dates_included():
    """Un flux à sources (capteur, estimations, dates de validité) garde tout ce que la page ne gère pas ; une date AAAA-MM-JJ est réécrite telle quelle."""
    text = DEMO.replace("      - { code: est_chaudiere_nominale, kind: estimate, method: nominal_power,",
                        "      - { code: est_chaudiere_nominale, kind: estimate, method: nominal_power, valid_from: 2026-01-01, drift_tolerance_pct: 25,", 1)
    assert "valid_from: 2026-01-01, drift_tolerance_pct: 25" in text
    code = "tableau_elec>chaudiere:elec"
    out = ce.update_flow(text, code, {"description": "Brûleur et pompes"})
    item = flow_of(out, code)
    assert item["description"] == "Brûleur et pompes"
    assert item["sources"] == flow_of(text, code)["sources"]                                     # y compris la date (datetime.date) et la tolérance
    cfg = parse_config(out.encode())
    est = next(s for f in cfg["flows"] if f["code"] == code for s in f["sources"] if s["code"] == "est_chaudiere_nominale")
    assert str(est["valid_from"]) == "2026-01-01" and est["drift_tolerance_pct"] == 25


# ----------------------------------------------------------------------------- site : nom et description (NOTES_N.md §2)
def site_of(text):
    return yaml.safe_load(text)["site"]


def test_update_site_description_is_added_after_the_name_and_only_there():
    out = ce.update_site(DEMO, {"description": "Ligne 1\n**gras** « q » \"x\""})
    assert changed_lines(DEMO, out) == ['+  description: "Ligne 1\\n**gras** « q » \\"x\\""']
    assert site_of(out)["description"] == "Ligne 1\n**gras** « q » \"x\""
    assert out.count("HYPOTHÈSE") == DEMO.count("HYPOTHÈSE")
    assert parse_config(out.encode())["site"]["description"] == "Ligne 1\n**gras** « q » \"x\""
    again = ce.update_site(out, {"description": "Autre texte"})                                # remplacée à sa place
    assert len(changed_lines(out, again)) == 2 and site_of(again)["description"] == "Autre texte"


@pytest.mark.parametrize("empty", [None, ""])
def test_update_site_empty_description_removes_the_key(empty):
    out = ce.update_site(DEMO, {"description": "x"})
    assert ce.update_site(out, {"description": empty}) == DEMO
    assert ce.update_site(DEMO, {"description": empty}) == DEMO                                # déjà absente : rien à faire


def test_update_site_name_is_one_text_and_keeps_the_rest():
    out = ce.update_site(DEMO, {"name": "Usine « Nord »"})
    assert len(changed_lines(DEMO, out)) == 2                                                  # une seule ligne remplacée : -, +
    assert site_of(out)["name"] == "Usine « Nord »" and site_of(out)["hours"] == site_of(DEMO)["hours"]
    assert '  name: "Usine « Nord »"        # UN texte unique' in out                         # le commentaire de la ligne est conservé
    assert ce.update_site(DEMO, {"name": "  Usine démo (fictive)  "}) == DEMO                  # espaces retirés, même valeur : rien ne change
    assert parse_config(out.encode())["site"]["name"] == "Usine « Nord »"
    for bad in ({"name": {}}, {"name": ""}, {"name": "   "}, {"name": None}, {"name": "x" * 81}):
        with pytest.raises(ce.EditError, match="nom"):
            ce.update_site(DEMO, bad)
    assert site_of(ce.update_site(DEMO, {"name": "x" * 80}))["name"] == "x" * 80
    with pytest.raises(ce.EditError, match="non modifiable"):
        ce.update_site(DEMO, {"currency": "USD"})


def test_update_site_timezone_is_written_plain_and_keeps_the_rest():
    out = ce.update_site(DEMO, {"timezone": "Asia/Kathmandu"})
    assert len(changed_lines(DEMO, out)) == 2 and "  timezone: Asia/Kathmandu" in out
    assert site_of(out)["timezone"] == "Asia/Kathmandu" and site_of(out)["hours"] == site_of(DEMO)["hours"] and site_of(out)["name"] == site_of(DEMO)["name"]
    assert parse_config(out.encode())["site"]["timezone"] == "Asia/Kathmandu"
    assert ce.update_site(out, {"timezone": "Europe/Brussels"}) == DEMO                         # aller-retour : le fichier d'origine
    assert site_of(ce.update_site(DEMO, {"timezone": "UTC"}))["timezone"] == "UTC"
    assert site_of(ce.update_site(DEMO, {"timezone": "Etc/GMT+5"}))["timezone"] == "Etc/GMT+5"
    for bad in ("", "   ", None, 5):
        with pytest.raises(ce.EditError, match="fuseau"):
            ce.update_site(DEMO, {"timezone": bad})


def test_update_site_replaces_an_old_name_dictionary_by_a_plain_text():
    old = DEMO.replace('  name: "Usine démo (fictive)"', '  name: { en: "Demo plant", fr: "Usine démo", it: "Stabilimento" }', 1)
    assert site_of(old)["name"] == {"en": "Demo plant", "fr": "Usine démo", "it": "Stabilimento"}
    assert parse_config(old.encode())["site"]["name"]                                          # l'ancien format se charge encore
    out = ce.update_site(old, {"name": "Usine unique"})
    assert site_of(out)["name"] == "Usine unique" and len(changed_lines(old, out)) == 2
    assert site_of(out)["hours"] == site_of(old)["hours"]


def test_update_site_keeps_a_trailing_comment_and_works_on_a_generated_project_file():
    text = DEMO.replace("  currency: EUR\n", "  currency: EUR      # devise\n", 1)
    out = ce.update_site(text, {"description": "d"})
    assert "currency: EUR      # devise" in out
    from flowmon import projects
    fresh = projects.render_project_yaml("nord", "Nord", "Europe/Rome", "CHF")
    out = ce.update_site(ce.update_site(fresh, {"description": "Usine de test"}), {"name": "Nord FR"})
    cfg = parse_config(out.encode())
    assert cfg["site"]["description"] == "Usine de test" and cfg["site"]["name"] == "Nord FR"
    assert cfg["site"]["timezone"] == "Europe/Rome" and cfg["site"]["currency"] == "CHF"


def test_site_description_is_validated_by_the_config():
    ok = ce.update_site(DEMO, {"description": "x" * 5000})
    assert parse_config(ok.encode())["site"]["description"] == "x" * 5000
    for bad in ({"description": "x" * 5001}, {"description": 12}, {"description": {"en": "x"}}):
        text = DEMO.replace("  currency: EUR\n", f"  currency: EUR\n  description: {json_dump(bad['description'])}\n", 1)
        with pytest.raises(ConfigError, match="site.description|`description`"):
            parse_config(text.encode())


def json_dump(value):
    import json
    return json.dumps(value)


def test_migration_018_and_schema_section_11_are_identical():
    migration = (ROOT / "db" / "migrations" / "018_site_description.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    assert migration.split("\n\n", 1)[1].strip() in schema
    assert "\r" not in migration and "ADD COLUMN IF NOT EXISTS description" in migration


# ----------------------------------------------------------------------------- un seul nom, unique par type d'élément
def item_of(text: str, section: str, code: str) -> dict:
    return next(x for x in yaml.safe_load(text)[section] if x.get("code") == code)


def test_a_plain_name_replaces_the_translations_and_other_items_keep_theirs():
    out = ce.upsert_entity(DEMO, "chaudiere", {"name": "Chaudière vapeur"}, None, False)
    assert item_of(out, "entities", "chaudiere")["name"] == "Chaudière vapeur"
    assert changed_lines(DEMO, out)[0].startswith("-  - { code: chaudiere,") and len(changed_lines(DEMO, out)) == 2
    assert item_of(out, "entities", "compresseur")["name"] == {"en": "Compressor", "fr": "Compresseur", "it": "Compressore"}
    parse_config(out.encode())


@pytest.mark.parametrize("name", ["Compresseur", "  compresseur ", "COMPRESSOR", "compressore"])
def test_a_name_taken_by_another_item_is_refused_whatever_the_case_spaces_or_language(name):
    with pytest.raises(ce.EditError) as err:
        ce.upsert_entity(DEMO, "chaudiere", {"name": name}, None, False)
    assert err.value.status == 409 and err.value.code == "name_taken" and "compresseur" in str(err.value)
    with pytest.raises(ce.EditError) as err:
        ce.upsert_entity(DEMO, "chaudiere_2", {"name": name, "zone": "utilites"}, None, True)
    assert err.value.code == "name_taken"


def test_names_are_unique_per_kind_only():
    out = ce.upsert_zone(DEMO, "chaudieres", {"name": "Chaudière", "parent": "usine"}, True)      # une zone peut porter le nom d'une machine
    assert item_of(out, "zones", "chaudieres")["name"] == "Chaudière"
    with pytest.raises(ce.EditError, match="déjà pris"):
        ce.upsert_zone(DEMO, "z2", {"name": "utilités"}, True)
    with pytest.raises(ce.EditError, match="déjà pris"):
        ce.upsert_resource(DEMO, "elec", {"name": "heating OIL"}, False)


def test_an_item_may_keep_one_of_its_own_names_even_an_inherited_duplicate():
    out = ce.upsert_entity(DEMO, "chaudiere", {"name": "chaudière"}, None, False)                # sa propre traduction (autre casse) : pas un doublon
    assert item_of(out, "entities", "chaudiere")["name"] == "chaudière"
    dup = DEMO.replace('name: { en: "Compressor", fr: "Compresseur", it: "Compressore" }', 'name: "Chaudière"')   # doublon hérité du fichier
    assert dup != DEMO
    assert ce.upsert_entity(dup, "compresseur", {"name": "Chaudière", "zone": "utilites"}, None, False)   # inchangé : accepté
    with pytest.raises(ce.EditError, match="déjà pris"):
        ce.upsert_entity(dup, "compresseur", {"name": "Boiler"}, None, False)                  # nouveau nom pris : refusé


def test_demo_and_test_kit_files_have_no_duplicate_names():
    """La règle n'est imposée que par l'interface ; les deux fichiers livrés la respectent déjà (pas de doublon à tolérer)."""
    for path in (ROOT / "config" / "usine_demo.yaml", ROOT / "tools" / "test_kit" / "usine_test.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        for section in ("resources", "zones", "entities"):
            seen: dict[str, str] = {}
            for item in data.get(section) or []:
                for key in ce.name_variants(item.get("name")):
                    assert seen.setdefault(key, item["code"]) == item["code"], f"{path.name} {section} : « {key} » en double"


def test_a_plain_flow_description_replaces_its_translations_only():
    code = "silo_pse>formeuse:polystyrene_preexpanse"
    out = ce.update_flow(DEMO, code, {"description": {"en": "Feeding", "fr": "Alimentation"}})
    out2 = ce.update_flow(out, code, {"description": "Alimentation des formeuses"})
    assert flow_of(out2, code)["description"] == "Alimentation des formeuses"
    assert len(changed_lines(out, out2)) == 2                                                  # seule la ligne du flux change
