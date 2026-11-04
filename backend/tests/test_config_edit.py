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
    item = {"code": "c", "name": "N" * 70, "kind": "machine", "zone": "production", "description": "D" * 60}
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
    out = ce.upsert_entity(DEMO, "panneau_solaire", {"name": "Panneaux PV", "kind": "source", "icon": "sun"}, None, False)
    item = next(e for e in yaml.safe_load(out)["entities"] if e["code"] == "panneau_solaire")
    assert item["name"] == "Panneaux PV" and item["attributes"] == {"puissance_crete_kwc": 99} and item["type"] == "photovoltaique"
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
    out = ce.upsert_entity(DEMO, "broyeur", {"name": "Broyeur", "kind": "machine", "zone": "production", "icon": "recycle",
                                             "attributes": {"puissance_kw": 15}},
                           [{"direction": "in", "resource": "elec", "other": "tableau_elec"},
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
