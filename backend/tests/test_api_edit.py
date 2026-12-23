"""Édition de la configuration par l'API, sur une VRAIE base de test (voir test_api.py : TEST_DATABASE_URL, base VIDÉE).

Travaille sur une copie du fichier d'usine : le vrai fichier n'est jamais modifié. Authentification active : un admin
(permission config.edit) écrit, un viewer est refusé.
"""
import shutil

import psycopg
import psycopg.conninfo
import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402
from helpers import JSON, ROOT, URL, call, check_test_db, login, needs_db  # noqa: E402

pytestmark = needs_db

TABLES = ("measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site "
          "config_load app_session app_user")
ADMIN = ("edit-admin@example.test", "edit-admin-password")
VIEWER = ("edit-viewer@example.test", "edit-viewer-password")


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    check_test_db()
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    shutil.copy(ROOT / "config" / "usine_demo.yaml", path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        create_user(conn, email=VIEWER[0], password=VIEWER[1], display_name="Viewer", role="viewer", status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    with TestClient(app) as c:
        login(c, ADMIN)
        yield c, path


def test_editing_is_announced(setup):
    client, _ = setup
    assert call(client, "GET", "/site")["editing"] == {"enabled": True}
    model = call(client, "GET", "/config/editable")
    assert model["enabled"] and model["file"] == "usine.yaml" and len(model["entities"]) == 24 and len(model["flows"]) == 37
    assert any(f["code"] == "injection_pv" for f in model["flows"])


def test_create_resource_zone_and_machine_go_straight_to_the_database(setup):
    client, path = setup
    call(client, "POST", "/resources", {"code": "gaz", "name": {"en": "Natural gas", "fr": "Gaz naturel"}, "unit": "kWh",
                                        "category": "energy", "color": "#FF7043", "icon": "flame"}, 201)
    call(client, "POST", "/zones", {"code": "recyclage", "name": "Recyclage", "parent": "usine"}, 201)
    out = call(client, "POST", "/entities", {
        "code": "broyeur", "name": {"en": "Shredder", "fr": "Broyeur", "it": "Trituratore"},
        "zone": "recyclage", "icon": "recycle", "description": "Puissance : 15 kW",
        "flows": [{"direction": "in", "resource": "elec", "other": "tableau_elec", "max": 15},
                  {"direction": "in", "resource": "polystyrene_preexpanse", "other": "silo_pse", "usage": "transit"},
                  {"direction": "out", "resource": "chaleur", "other": "pertes_chaleur", "loss": True}]}, 201)
    assert out["code"] == "broyeur" and out["file"] == "usine.yaml"
    assert any(r["code"] == "gaz" for r in call(client, "GET", "/resources"))
    g = call(client, "GET", "/graph")
    node = next(n for n in g["nodes"] if n["code"] == "broyeur")
    assert node["zone"] == "recyclage" and node["display"] == {"icon": "recycle"} and "attributes" not in node and "kind" not in node
    assert node["names"]["it"] == "Trituratore"
    new = [e for e in g["edges"] if "broyeur" in (e["from_entity"], e["to_entity"])]
    assert len(new) == 3 and all(e["quantity"] is None for e in new)                     # pas encore de mesure
    detail = call(client, "GET", "/entities/broyeur")
    by_resource = {f["resource_code"]: f for f in detail["inputs"]}
    assert by_resource["elec"]["usage"] == "consumption" and by_resource["elec"]["max_quantity"] == 15
    assert by_resource["polystyrene_preexpanse"]["usage"] == "transit" and by_resource["polystyrene_preexpanse"]["max_quantity"] is None
    text = path.read_text(encoding="utf-8")
    assert 'name: { en: "Shredder", fr: "Broyeur", it: "Trituratore" }' in text and "HYPOTHÈSE" in text
    assert read_config(path)["_sha256"][:12] == call(client, "GET", "/site")["config_load"]["sha"]      # fichier = dernier chargement


def test_update_entity_and_remove_a_flow(setup):
    client, path = setup
    model = call(client, "GET", "/config/editable")
    flows = [{"code": f["code"]} for f in model["flows"] if "broyeur" in (f["from"], f["to"]) and f["resource"] != "chaleur"]
    call(client, "PATCH", "/entities/broyeur", {"name": {"en": "Scrap shredder", "fr": "Broyeur de rebuts"},
                                                "zone": "recyclage", "icon": "recycle", "flows": flows})
    e = call(client, "GET", "/entities/broyeur")
    assert len(e["inputs"]) == 2 and not e["outputs"]
    item = next(x for x in yaml.safe_load(path.read_text(encoding="utf-8"))["entities"] if x["code"] == "broyeur")
    assert item["name"] == {"en": "Scrap shredder", "fr": "Broyeur de rebuts"}


def test_update_resource_and_zone(setup):
    client, _ = setup
    call(client, "PATCH", "/resources/gaz", {"name": "Gas", "unit": "kWh", "category": "energy", "color": "#FF0000"})
    assert next(r for r in call(client, "GET", "/resources") if r["code"] == "gaz")["icon"] is None
    call(client, "PATCH", "/zones/recyclage", {"name": "Recyclage interne", "parent": "production"})
    z = next(z for z in call(client, "GET", "/zones") if z["code"] == "recyclage")
    assert z["parent_code"] == "production"


def test_a_single_name_replaces_translations_and_must_be_unique(setup):
    """Un seul nom (texte simple) depuis l'interface : il remplace les traductions de l'élément modifié, pas celles des autres ;
    un nom déjà porté par un autre élément du même type (sans casse ni espaces, toutes langues) : 409 `name_taken`, rien n'est écrit."""
    client, path = setup
    entity = lambda code: next(x for x in yaml.safe_load(path.read_text(encoding="utf-8"))["entities"] if x["code"] == code)
    before = path.read_text(encoding="utf-8")
    compressor = entity("compresseur")["name"]
    assert isinstance(compressor, dict) and compressor["fr"] == "Compresseur"
    for name in ("Compresseur", "  compresseur  ", "COMPRESSORE"):
        err = call(client, "PATCH", "/entities/chaudiere", {"name": name, "zone": "utilites"}, 409)
        assert err["code"] == "name_taken" and "compresseur" in err["detail"]
    err = call(client, "POST", "/entities", {"code": "chaudiere_bis", "name": "boiler", "zone": "utilites"}, 409)
    assert err["code"] == "name_taken"
    assert call(client, "POST", "/zones", {"code": "z_dup", "name": "utilities"}, 409)["code"] == "name_taken"
    assert path.read_text(encoding="utf-8") == before                                          # refus : fichier intact

    call(client, "PATCH", "/entities/chaudiere", {"name": "Chaudière vapeur", "zone": "utilites"})
    assert entity("chaudiere")["name"] == "Chaudière vapeur"                                   # texte simple écrit
    assert entity("compresseur")["name"] == compressor                                         # élément non modifié : traductions intactes
    node = call(client, "GET", "/entities/chaudiere")
    assert node["name"] == "Chaudière vapeur" and node["names"] is None                         # en base : texte simple, plus de traductions
    assert call(client, "GET", "/entities/compresseur")["names"]["it"] == "Compressore"
    call(client, "PATCH", "/entities/chaudiere", {"name": "CHAUDIÈRE VAPEUR", "zone": "utilites"})   # sa propre forme, autre casse : permis
    call(client, "POST", "/zones", {"code": "z_boiler", "name": "Boiler", "parent": "usine"}, 201)  # unicité par type : une zone peut s'appeler comme une machine


def test_changing_the_usage_of_an_existing_line_and_a_zone_boundary(setup):
    client, path = setup
    model = call(client, "GET", "/config/editable")
    flows = [{"code": f["code"], "usage": "storage", "max": 500} if f["resource"] == "elec" and f["to"] == "broyeur" else {"code": f["code"]}
             for f in model["flows"] if "broyeur" in (f["from"], f["to"])]
    call(client, "PATCH", "/entities/broyeur", {"name": "Broyeur", "zone": "recyclage", "flows": flows})
    elec = next(f for f in call(client, "GET", "/entities/broyeur")["inputs"] if f["resource_code"] == "elec")
    assert elec["usage"] == "storage" and elec["max_quantity"] == 500
    call(client, "POST", "/zones", {"code": "quai", "name": "Quai", "boundary": "out"}, 201)
    assert next(z for z in call(client, "GET", "/zones") if z["code"] == "quai")["boundary"] == "out"
    call(client, "POST", "/zones", {"code": "dehors", "name": "Dehors", "boundary": "ailleurs"}, 422)


def test_adding_a_single_flow(setup):
    client, path = setup
    body = {"from_entity": "compresseur", "to_entity": "broyeur", "resource": "air", "usage": "consumption", "max": 3}
    assert call(client, "POST", "/flows", body, 201)["code"] == "compresseur>broyeur:air"
    air = next(f for f in call(client, "GET", "/entities/broyeur")["inputs"] if f["resource_code"] == "air")
    assert air["usage"] == "consumption" and air["max_quantity"] == 3
    call(client, "POST", "/flows", body, 409)                                                       # déjà là
    call(client, "POST", "/flows", {**body, "to_entity": "compresseur"}, 422)                       # relie un équipement à lui-même
    call(client, "POST", "/flows", {**body, "to_entity": "inconnu"}, 422)                           # équipement inconnu
    call(client, "POST", "/flows", {"from_entity": "broyeur", "to_entity": "compresseur", "resource": "air", "loss": True}, 201)


def test_long_documentation_with_line_breaks_goes_to_the_graph(setup):
    client, path = setup
    doc = "# Notice\n\nVérifier le **filtre** chaque mois.\n\n- étape 1\n- étape 2\n" + "x" * 1500
    call(client, "PATCH", "/entities/broyeur", {"name": "Broyeur", "zone": "recyclage", "description": doc})
    node = next(n for n in call(client, "GET", "/graph")["nodes"] if n["code"] == "broyeur")
    assert node["description"] == doc
    call(client, "PATCH", "/entities/broyeur", {"name": "Broyeur", "zone": "recyclage", "description": "x" * 5001}, 422)


def test_changing_the_ends_of_a_line_keeps_its_history(setup):
    client, path = setup
    flows = [{"code": f["code"], **({"other": "silo_pse"} if f["code"] == "compresseur>broyeur:air" else {})}
             for f in call(client, "GET", "/config/editable")["flows"] if "compresseur" in (f["from"], f["to"])]
    out = call(client, "PATCH", "/entities/compresseur", {"name": "Compresseur", "zone": "utilites", "flows": flows})
    edit = next(f for f in call(client, "GET", "/config/editable")["flows"] if f["code"] == "compresseur>broyeur:air")
    assert edit["to"] == "silo_pse" and out["deactivated"]["flows"] == []                # même flux : rien n'est désactivé
    flows = [{"code": f["code"], **({"loss": True} if f["code"] == "compresseur>broyeur:air" else {})}
             for f in call(client, "GET", "/config/editable")["flows"] if "compresseur" in (f["from"], f["to"])]
    call(client, "PATCH", "/entities/compresseur", {"name": "Compresseur", "zone": "utilites", "flows": flows})
    edit = next(f for f in call(client, "GET", "/config/editable")["flows"] if f["code"] == "compresseur>broyeur:air")
    assert edit["loss"] is True and edit["max"] is None
    call(client, "PATCH", "/entities/compresseur", {"name": "Compresseur", "zone": "utilites",
                                                     "flows": [{"code": "compresseur>broyeur:air", "other": "compresseur"}]}, 422)


def test_display_order_is_saved_in_the_file_and_shown_to_everyone(setup):
    client, path = setup
    zone = "utilites"
    machines = [e["code"] for e in call(client, "GET", "/entities") if e["zone_code"] == zone]
    assert len(machines) >= 3
    wanted = list(reversed(machines))
    call(client, "PUT", "/order", {"kind": "entities", "parent": zone, "codes": wanted})
    tree = call(client, "GET", "/tree")
    node = next(z for z in _walk(tree) if z["code"] == zone)
    assert [c["code"] for c in node["children"] if c["type"] == "entity"] == wanted
    assert [e["code"] for e in call(client, "GET", "/entities") if e["zone_code"] == zone] == wanted
    assert [e["code"] for e in yaml.safe_load(path.read_text(encoding="utf-8"))["entities"] if e.get("zone") == zone] == wanted
    # ressources d'un même groupe, puis groupes entre eux
    energy = [r["code"] for r in call(client, "GET", "/resources") if r["category"] == "energy"]
    call(client, "PUT", "/order", {"kind": "resources", "parent": "energy", "codes": list(reversed(energy))})
    call(client, "PUT", "/order", {"kind": "groups", "codes": ["material", "water"]})
    rows = call(client, "GET", "/resources")
    assert [r["code"] for r in rows if r["category"] == "energy"] == list(reversed(energy))
    assert [r["category"] for r in rows][0] == "material" and rows[0]["group_position"] == 0
    assert {r["category"]: r["group_position"] for r in rows} == {"material": 0, "water": 1, "energy": 2, "utility": 3}
    # zones sœurs
    top = [z["code"] for z in call(client, "GET", "/zones") if not z["parent_code"]]
    call(client, "PUT", "/order", {"kind": "zones", "codes": list(reversed(top))})
    assert [z["code"] for z in call(client, "GET", "/zones") if not z["parent_code"]] == list(reversed(top))
    # une liste qui n'est pas celle des voisins est refusée, rien n'est écrit
    before = path.read_bytes()
    err = call(client, "PUT", "/order", {"kind": "entities", "parent": zone, "codes": machines[:-1] + ["reseau_elec"]}, 409)
    assert err["code"] == "edit_conflict" and path.read_bytes() == before
    call(client, "PUT", "/order", {"kind": "resources", "codes": ["elec"]}, 422)
    call(client, "PUT", "/order", {"kind": "groups", "codes": ["energy", "inconnu"]}, 422)


def _walk(node):
    yield node
    for child in node.get("children", []):
        yield from _walk(child)


def test_invalid_change_leaves_file_and_database_untouched(setup):
    client, path = setup
    before = path.read_bytes()
    model = call(client, "GET", "/config/editable")
    keep = [{"code": f["code"]} for f in model["flows"] if "citerne_mazout" in (f["from"], f["to"]) and f["usage"] != "storage"]
    err = call(client, "PATCH", "/entities/citerne_mazout", {"name": "Cuve", "zone": "energie", "flows": keep}, 422)      # un capteur de niveau sans stock
    assert err["code"] == "config_invalid" and any("citerne_mazout" in e for e in err["errors"])
    assert path.read_bytes() == before
    assert call(client, "GET", "/entities/citerne_mazout")["name"] != "Cuve"
    assert call(client, "POST", "/zones", {"code": "energie", "name": "Doublon"}, 409)["code"] == "edit_conflict"
    call(client, "POST", "/zones", {"code": "Zone B", "name": "Mauvais code"}, 422)
    assert call(client, "PATCH", "/entities/fantome", {"name": "?"}, 404)["code"] == "not_found"
    call(client, "POST", "/resources", {"code": "x", "name": "X", "unit": "kg", "category": "autre", "color": "#000000"}, 422)
    call(client, "POST", "/zones", {"code": "z", "name": {"de": "Zone"}}, 422)                  # langue inconnue
    assert path.read_bytes() == before


def test_deleting_hides_everywhere_and_keeps_the_history_and_the_past_bill(setup):
    client, path = setup
    before = path.read_bytes()
    with psycopg.connect(URL, autocommit=True) as conn:                                     # une heure d'achat d'électricité et une heure d'injection
        conn.execute("""INSERT INTO measurement (ts, flow_id, quantity) SELECT '2026-06-01 10:00+00', flow_id, 100 FROM flow
                        WHERE code IN ('injection_pv', 'panneau_solaire>tableau_elec:elec')""")
    bill = lambda: call(client, "GET", "/costs/bill?from=2026-06-01&to=2026-06-02&group_by=flow&granularity=total")["rows"]
    past = bill()
    assert [r["flow"] for r in past] == ["injection_pv"] and past[0]["cost"] < 0

    # refusé, en nommant ce qui bloque : zone occupée, ressource utilisée, flux lu par une estimation
    err = call(client, "DELETE", "/zones/energie", None, 409)
    assert err["code"] == "in_use" and any("solaire" in e.lower() for e in err["errors"])
    err = call(client, "DELETE", "/resources/elec", None, 409)
    assert err["code"] == "in_use" and all(" → " in e for e in err["errors"])
    err = call(client, "DELETE", "/flows/citerne_mazout>chaudiere:mazout", None, 409)
    assert err["code"] == "in_use" and any("Tableau" in e or "board" in e.lower() for e in err["errors"])
    call(client, "DELETE", "/entities/citerne_mazout", None, 409)
    call(client, "DELETE", "/entities/fantome", None, 404)
    call(client, "DELETE", "/flows/fantome", None, 404)
    assert path.read_bytes() == before

    out = call(client, "DELETE", "/entities/panneau_solaire")                              # avec ses 2 flux et le prix de l'injection
    assert out["deactivated"] == {"entities": ["panneau_solaire"], "flows": ["injection_pv", "panneau_solaire>tableau_elec:elec"]} and out["warnings"] == []
    graph = call(client, "GET", "/graph")
    assert all(n["code"] != "panneau_solaire" for n in graph["nodes"]) and all(e["code"] != "injection_pv" for e in graph["edges"])
    lines = next(r for r in call(client, "GET", "/pricing/overview")["resources"] if r["code"] == "elec")["lines"]
    assert all(ln["entity"] != "panneau_solaire" and ln["flow"] != "injection_pv" for ln in lines)
    assert bill() == past                                                                    # la facture passée ne change pas
    assert read_config(path)["_warnings"] is not None and "HYPOTHÈSE" in path.read_text(encoding="utf-8")

    call(client, "POST", "/zones", {"code": "vide", "name": "Vide"}, 201)
    call(client, "DELETE", "/zones/vide")
    assert all(z["code"] != "vide" for z in call(client, "GET", "/zones"))
    call(client, "POST", "/resources", {"code": "azote", "name": "Azote", "unit": "Nm3", "category": "utility", "color": "#123456"}, 201)
    call(client, "DELETE", "/resources/azote")
    assert next(r for r in call(client, "GET", "/resources") if r["code"] == "azote")["active"] is False      # gardée pour nommer la facture passée
    assert all(r["code"] != "azote" for r in call(client, "GET", "/graph")["resources"])

    path.write_bytes(before)                                                                 # remis dans le fichier : tout revient, historique compris
    call(client, "POST", "/zones", {"code": "retour", "name": "Retour"}, 201)
    assert any(n["code"] == "panneau_solaire" for n in call(client, "GET", "/graph")["nodes"])
    path.write_bytes(before)


def test_viewer_cannot_edit(setup):
    client, path = setup
    before = path.read_bytes()
    with TestClient(client.app) as other:
        login(other, VIEWER)
        assert other.put("/api/v1/order", json={"kind": "groups", "codes": ["energy"]}).status_code == 403
        assert other.get("/api/v1/config/editable").status_code == 403
        assert other.post("/api/v1/zones", json={"code": "z", "name": "Z"}).status_code == 403
        assert other.request("DELETE", "/api/v1/zones/energie", headers=JSON).status_code == 403
    assert path.read_bytes() == before


def test_without_config_file_the_api_stays_read_only():
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False))) as c:
        assert c.get("/api/v1/config/editable").json()["enabled"] is False
        r = c.post("/api/v1/zones", json={"code": "z", "name": "Z"})
        assert r.status_code == 409 and r.json()["code"] == "edit_disabled"
