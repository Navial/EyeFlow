"""Assemblage des lignes de `/entities/{code}/flows` (vue Sankey par machine) : logique pure, sans base."""
import pytest

pytest.importorskip("fastapi")

from flowmon.api.i18n import Names  # noqa: E402
from flowmon.api.queries import ENTITY_FLOWS_COLUMNS, assemble_entity_flows  # noqa: E402


def flow(fid, code, src, dst, res, total, unit="kWh", loss=False, hours=24):
    return {"flow_id": fid, "flow_code": code, "from_entity": src, "from_name": src.title(), "to_entity": dst, "to_name": dst.title(),
            "resource": res, "unit": unit, "is_loss": loss, "usage": "consumption", "max_quantity": None, "total": total, "hours": hours}


NAMES = Names([
    {"kind": "entity", "code": "boiler", "text": "Boiler", "names": {"en": "Boiler", "fr": "Chaudière", "it": "Caldaia"}},
    {"kind": "entity", "code": "tank", "text": "Tank", "names": None},
])

FLOWS = [
    flow(5, "boiler>losses:heat", "boiler", "losses", "heat", 10.0, loss=True),
    flow(4, "boiler>moulder:steam", "boiler", "moulder", "steam", 80.0, unit="kg"),
    flow(2, "grid>boiler:elec", "grid", "boiler", "elec", 50.0),
    flow(1, "tank>boiler:oil", "tank", "boiler", "oil", 30.0, unit="L"),
    flow(3, "board>boiler:elec", "board", "boiler", "elec", 5.0),
]
COSTS = {2: {"flow_id": 2, "cost": 12.5, "unit_price_avg": 0.25, "uncosted_hours": 0},
         3: {"flow_id": 3, "cost": 0.0, "unit_price_avg": 0.0, "uncosted_hours": 0},
         # un flux hors ressources valorisées ne doit jamais prendre un coût, même si le dictionnaire en contenait un
         1: {"flow_id": 1, "cost": 99.0, "unit_price_avg": 1.0, "uncosted_hours": 0}}


def rows():
    return assemble_entity_flows("boiler", FLOWS, COSTS, {"elec"}, NAMES)


def test_direction_is_in_when_the_entity_is_the_destination_and_out_otherwise():
    by_code = {r["flow_code"]: r["direction"] for r in rows()}
    assert by_code == {"tank>boiler:oil": "in", "grid>boiler:elec": "in", "board>boiler:elec": "in",
                       "boiler>moulder:steam": "out", "boiler>losses:heat": "out"}


def test_order_is_inputs_then_useful_outputs_then_losses_then_resource_then_code():
    assert [r["flow_code"] for r in rows()] == [
        "board>boiler:elec", "grid>boiler:elec", "tank>boiler:oil",       # entrées, ressource puis code
        "boiler>moulder:steam",                                           # sortie utile
        "boiler>losses:heat",                                             # perte en dernier
    ]


def test_cost_only_for_valued_resources_and_only_when_a_tariff_applied():
    by_code = {r["flow_code"]: r for r in rows()}
    assert by_code["grid>boiler:elec"]["cost"] == 12.5 and by_code["grid>boiler:elec"]["unit_price_avg"] == 0.25
    assert by_code["board>boiler:elec"]["cost"] == 0.0                     # 0 € (solaire) n'est pas « sans tarif »
    assert by_code["tank>boiler:oil"]["cost"] is None and by_code["tank>boiler:oil"]["uncosted_hours"] is None
    # ressource valorisée mais aucun coût calculé (aucun tarif sur la période) : None, pas 0
    assert assemble_entity_flows("boiler", FLOWS, {}, {"elec"}, NAMES)[1]["cost"] is None


def test_names_follow_the_names_object_and_plain_text_gives_null():
    by_code = {r["flow_code"]: r for r in rows()}
    out = by_code["boiler>moulder:steam"]
    assert out["from_names"]["fr"] == "Chaudière" and out["to_names"] is None
    assert by_code["tank>boiler:oil"]["from_names"] is None and by_code["tank>boiler:oil"]["to_names"]["it"] == "Caldaia"


def test_nothing_in_nothing_out():
    assert assemble_entity_flows("boiler", [], {}, {"elec"}, NAMES) == []


def test_every_csv_column_exists_in_the_rows():
    r = rows()[0]
    assert [c for c in ENTITY_FLOWS_COLUMNS if c not in r] == []
