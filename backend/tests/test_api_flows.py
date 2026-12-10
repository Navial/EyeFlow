"""Page « Flux » côté API (NOTES_H.md §11.2) : GET /flows/overview et PATCH /flows/{code}, sur une VRAIE base PostgreSQL de test.

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : la base visée est VIDÉE (son nom doit finir par `_test`).
Travaille sur une copie du fichier d'usine démo (le vrai fichier n'est jamais modifié). Authentification active : un admin écrit,
un viewer lit seulement. Les mesures et les événements sont écrits ici en SQL, avec le dernier jour de données au 12 octobre 2026.
"""
import datetime as dt
import os
import shutil
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading measurement price_hourly sensor "
          "conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")
ADMIN = ("flows-admin@example.test", "flows-admin-password")
VIEWER = ("flows-viewer@example.test", "flows-viewer-password")
JSON = {"Content-Type": "application/json"}

BOILER = "tableau_elec>chaudiere:elec"          # 3 sources dans la démo (capteur + 2 estimations)
OSMOSIS = "tableau_elec>osmoseur:elec"          # mesures directes, sans source (son compteur simulé est retiré par `_seed`)
COMPRESSOR = "tableau_elec>compresseur:elec"    # { max: 37 }
AIR_LEAK = "compresseur>fuites_air:air"         # perte, mode computed
DELIVERY = "fournisseur_mazout>citerne_mazout:mazout"   # livraison déduite du niveau : mode computed, usage storage, max 10000
SOLAR_TRANSIT = "panneau_solaire>tableau_elec:elec"     # usage transit
NO_DATA = "tableau_elec>formeuse:elec"          # sans source (compteur simulé retiré par `_seed`) ni donnée
HOURS = 168
END = dt.datetime(2026, 10, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=2)))      # fin (exclue) des données : dimanche 11 octobre 24 h, heure locale
START = END - dt.timedelta(hours=HOURS)


def h(n: int) -> dt.datetime:
    return START + dt.timedelta(hours=n)


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params).fetchall()


def login(client, who):
    r = client.post("/api/v1/auth/login", json={"email": who[0], "password": who[1]})
    assert r.status_code == 200, r.text


def call(client, method, url, body=None, status=200):
    r = client.request(method, "/api/v1" + url, json=body, headers=None if method == "GET" else JSON)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:500]}"
    return r.json() if r.content else None


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    path = tmp_path_factory.mktemp("cfg") / "usine.yaml"
    shutil.copy(ROOT / "config" / "usine_demo.yaml", path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        create_user(conn, email=VIEWER[0], password=VIEWER[1], display_name="Viewer", role="viewer", status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
        _seed(conn)
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    read_only = create_app(URL, auth=AuthSettings(enabled=True))                       # sans fichier d'usine : l'édition est désactivée
    with TestClient(app) as admin, TestClient(app) as viewer, TestClient(read_only) as locked:
        login(admin, ADMIN)
        login(viewer, VIEWER)
        login(locked, ADMIN)
        anonymous = TestClient(app)                                                          # sans `with` : ne démarre ni n'arrête la vie de l'application
        yield {"admin": admin, "viewer": viewer, "locked": locked, "anonymous": anonymous, "path": path, "app": app}


def _seed(conn):
    """Chaudière : 168 h de référence, capteur jusqu'à l'heure 161 (quantité 10, qualité 0) puis estimation nominale (quantité 6, qualité 1) ; un événement de
    bascule et un de dérive EN COURS, un événement fermé (non compté). Osmoseur : mesures directes dont la moitié estimées. Un flux n'a aucune donnée."""
    ids = {r[0]: r[1] for r in conn.execute("SELECT code, source_id FROM flow_source").fetchall()}
    # Dans la démo, tout flux mesuré a un capteur simulé (NOTES_L.md §A) ; ces deux-là en sont privés pour tester les flux « sans source » (source retirée).
    conn.execute("UPDATE flow_source SET status = 'retired' WHERE code IN ('cpt_osmoseur_elec', 'cpt_formeuse_elec')")
    flow = {r[0]: r[1] for r in conn.execute("SELECT code, flow_id FROM flow").fetchall()}
    conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, quality, origin, source_id)
                    SELECT g, %s, CASE WHEN i < 162 THEN 10 ELSE 6 END, CASE WHEN i < 162 THEN 0 ELSE 1 END,
                           CASE WHEN i < 162 THEN 'simulated' ELSE 'computed' END, CASE WHEN i < 162 THEN %s ELSE %s END
                    FROM generate_series(0, %s) i, LATERAL (SELECT %s::timestamptz + i * interval '1 hour' AS g) t""",
                 (flow[BOILER], ids["cpt_chaudiere_elec"], ids["est_chaudiere_nominale"], HOURS - 1, START))
    conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, quality, origin)
                    SELECT %s::timestamptz + i * interval '1 hour', %s, 5, CASE WHEN i %% 2 = 0 THEN 1 ELSE 0 END, 'simulated' FROM generate_series(0, %s) i""",
                 (START, flow[OSMOSIS], HOURS - 1))
    for kind, source, started, ended in (("fallback", "cpt_chaudiere_elec", h(162), None), ("drift", "est_chaudiere_profil", h(150), None),
                                         ("drift", "est_chaudiere_nominale", h(10), h(20)), ("fallback", "cpt_chaudiere_elec", h(30), h(40))):
        conn.execute("INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail) VALUES (%s, %s, %s, %s, %s, '{}')",
                     (flow[BOILER], ids[source], kind, started, ended))
    conn.execute("""INSERT INTO flow_source (code, flow_id, kind, params, priority, status, method, origin) VALUES
                    ('est_retiree', %s, 'estimate', '{"quantity_per_hour": 1}', 9, 'retired', 'fixed_rate', 'app')""", (flow[BOILER],))


# =========================================================================== GET /flows/overview
def test_the_overview_lists_every_active_flow_with_its_route_usage_and_unit(setup):
    rows = call(setup["admin"], "GET", "/flows/overview")
    assert len(rows) == 37 and len({r["code"] for r in rows}) == 37
    by = {r["code"]: r for r in rows}
    for r in rows:
        assert set(r) >= {"code", "resource", "from", "to", "from_name", "to_name", "loss", "usage", "max", "description", "mode", "unit", "sources_count",
                          "active_sources_count", "reference_kind", "reference_source", "estimated_share", "open_events", "has_data"}
        assert set(r["open_events"]) == {"fallback", "drift"}
    c = by[COMPRESSOR]
    assert (c["resource"], c["from"], c["to"], c["loss"], c["usage"], c["max"], c["mode"], c["unit"]) == ("elec", "tableau_elec", "compresseur", False, "consumption", 37, "measured", "kWh")
    assert by[AIR_LEAK]["loss"] is True and by[AIR_LEAK]["mode"] == "computed" and by[AIR_LEAK]["max"] is None
    d = by[DELIVERY]
    assert (d["usage"], d["max"], d["mode"], d["unit"]) == ("storage", 10000, "computed", "L")
    assert by[SOLAR_TRANSIT]["usage"] == "transit" and by[SOLAR_TRANSIT]["max"] is None
    assert by["injection_pv"]["description"] == "Solar surplus fed into the grid" and by["injection_pv"]["descriptions"]["fr"].startswith("Injection")
    assert c["from_name"] and c["from_names"] is not None and c["to_names"] is not None                      # nom + traductions, comme ailleurs
    assert by[SOLAR_TRANSIT]["from_names"]["fr"] and by[SOLAR_TRANSIT]["to_names"]["en"]
    assert [r["code"] for r in rows] == [r["code"] for r in sql("SELECT code FROM flow WHERE active ORDER BY flow_id")]       # ordre du fichier


def test_sources_value_provenance_and_open_events_are_summarised_per_flow(setup):
    by = {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}                          # lecture : tout compte avec data.read
    b = by[BOILER]
    assert (b["sources_count"], b["active_sources_count"]) == (3, 3)                                      # la source retirée n'est pas comptée
    assert (b["reference_kind"], b["reference_source"]) == ("estimate", "est_chaudiere_nominale")         # la dernière valeur vient de l'estimation
    assert b["estimated_share"] == pytest.approx((6 * 6) / (162 * 10 + 6 * 6))                              # part de la QUANTITÉ estimée sur les 7 derniers jours
    assert b["open_events"] == {"fallback": 1, "drift": 1} and b["has_data"] is True                       # les événements fermés ne comptent pas
    o = by[OSMOSIS]
    assert (o["sources_count"], o["active_sources_count"], o["reference_kind"], o["reference_source"]) == (0, 0, None, None)      # mesures directes : pas de source
    assert o["estimated_share"] == pytest.approx(0.5) and o["open_events"] == {"fallback": 0, "drift": 0} and o["has_data"] is True
    n = by[NO_DATA]
    assert n["has_data"] is False and n["estimated_share"] == 0 and n["reference_kind"] is None and n["sources_count"] == 0       # rien d'inventé : absent = 0 / null
    assert by["eau_ville>adoucisseur:eau_brute"]["sources_count"] == 3


def test_the_overview_flags_a_reference_that_comes_from_a_simulated_sensor_and_the_site_says_the_data_is_simulated(setup):
    """NOTES_L.md §A : badge « Simulé » dans la liste des flux (référence issue d'un capteur au protocole `simulated`), mention « Données simulées » à l'écran."""
    by = {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}
    assert by[BOILER]["simulated"] is False and by[OSMOSIS]["simulated"] is False and by[NO_DATA]["simulated"] is False      # estimation, mesure directe, aucune donnée
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("""INSERT INTO measurement (ts, flow_id, quantity, quality, origin, source_id)
                        SELECT %s::timestamptz + i * interval '1 hour', f.flow_id, 7, 0, 'simulated', s.source_id
                        FROM generate_series(0, %s) i, flow f JOIN flow_source s ON s.flow_id = f.flow_id WHERE f.code = %s AND s.code = 'cpt_compresseur_elec'""",
                     (START, HOURS - 1, COMPRESSOR))
    assert {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}[COMPRESSOR]["simulated"] is True
    assert call(setup["viewer"], "GET", "/site")["measurements"]["simulated"] is True


def test_the_overview_says_which_source_gives_the_value_and_which_sensor_does_not_speak(setup):
    """Liste des flux : nom de la source de référence ; capteur en service jamais reçu (`never`) ou muet depuis N heures (`silent`) ; rien d'inventé sans capteur."""
    by = {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}
    name = sql("SELECT name FROM flow_source WHERE code = 'est_chaudiere_nominale'")[0]["name"]
    assert by[BOILER]["reference_name"] == name
    assert by[OSMOSIS]["reference_name"] is None and by[OSMOSIS]["sensor_issue"] is None and by[NO_DATA]["sensor_issue"] is None      # sans source : rien à dire du capteur
    assert by[COMPRESSOR]["sensor_issue"] == {"state": "never", "hours": None}                               # capteur en service qui n'a jamais fourni de valeur
    ids = {r["code"]: r["source_id"] for r in sql("SELECT code, source_id FROM flow_source")}
    with psycopg.connect(URL, autocommit=True) as conn:                                                    # le capteur a parlé jusqu'à l'heure 150 (incluse)
        conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity) SELECT %s, %s::timestamptz + i * interval '1 hour', 7 FROM generate_series(0, 150) i""",
                     (ids["cpt_compresseur_elec"], START))
    try:
        issue = {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}[COMPRESSOR]["sensor_issue"]
        assert issue == {"state": "silent", "hours": HOURS - 151}                                              # muet depuis la fin de sa dernière valeur
        with psycopg.connect(URL, autocommit=True) as conn:                                                # il parle de nouveau jusqu'à la fin des données
            conn.execute("""INSERT INTO flow_source_value (source_id, ts, quantity) SELECT %s, %s::timestamptz + i * interval '1 hour', 7 FROM generate_series(151, %s) i""",
                         (ids["cpt_compresseur_elec"], START, HOURS - 1))
        assert {r["code"]: r for r in call(setup["viewer"], "GET", "/flows/overview")}[COMPRESSOR]["sensor_issue"] is None
    finally:
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("DELETE FROM flow_source_value WHERE source_id = %s", (ids["cpt_compresseur_elec"],))


def test_a_flow_that_is_no_longer_active_is_not_listed(setup):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("UPDATE flow SET active = FALSE WHERE code = %s", (NO_DATA,))
    try:
        rows = call(setup["admin"], "GET", "/flows/overview")
        assert len(rows) == 36 and NO_DATA not in {r["code"] for r in rows}
    finally:
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("UPDATE flow SET active = TRUE WHERE code = %s", (NO_DATA,))
    assert len(call(setup["admin"], "GET", "/flows/overview")) == 37


def test_the_overview_uses_a_fixed_number_of_queries_whatever_the_number_of_flows(setup, monkeypatch):
    queries = []
    real = psycopg.Connection.execute

    def counting(self, query, *a, **kw):
        queries.append(str(query)[:60])
        return real(self, query, *a, **kw)
    monkeypatch.setattr(psycopg.Connection, "execute", counting)
    call(setup["admin"], "GET", "/flows/overview")
    full = len(queries)
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("UPDATE flow SET active = FALSE WHERE code IN (SELECT code FROM flow ORDER BY flow_id LIMIT 20)")
    try:
        queries.clear()
        assert len(call(setup["admin"], "GET", "/flows/overview")) == 17
        assert len(queries) == full
    finally:
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("UPDATE flow SET active = TRUE")
    assert full <= 12, queries                                                                         # pas de requête par flux


def test_the_overview_needs_a_session_and_carries_no_euro(setup):
    assert setup["anonymous"].get("/api/v1/flows/overview").status_code == 401
    text = setup["viewer"].get("/api/v1/flows/overview").text
    assert "cost" not in text and "price" not in text


# =========================================================================== PATCH /flows/{code}
def flow_in_file(path, code):
    from flowmon import config_edit as ce
    return next(f for f in yaml.safe_load(path.read_text(encoding="utf-8"))["flows"] if ce.flow_code(f) == code)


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


def test_patching_the_maximum_rewrites_the_file_and_reloads_the_database(setup):
    admin, path = setup["admin"], setup["path"]
    before = path.read_text(encoding="utf-8")
    out = call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"max": 40})
    assert out["code"] == COMPRESSOR and out["file"] == "usine.yaml" and out["warnings"] is not None and set(out["deactivated"]) == {"entities", "flows"}
    assert flow_in_file(path, COMPRESSOR)["max"] == 40
    old_block, new_block = changed_region(before, path.read_text(encoding="utf-8"))               # l'éditeur réécrit le flux en entier (une seule plage de lignes, avec ses sources)
    assert "cpt_compresseur_elec" in "\n".join(new_block) and new_block[0].startswith("  - { from: tableau_elec, to: compresseur, resource: elec, max: 40")
    assert old_block[0].startswith("  - from: tableau_elec") and any("compresseur" in l for l in old_block) and len(old_block) <= 8
    assert sql("SELECT max_quantity FROM flow WHERE code = %s", (COMPRESSOR,))[0]["max_quantity"] == 40
    row = next(r for r in call(admin, "GET", "/flows/overview") if r["code"] == COMPRESSOR)
    assert row["max"] == 40
    assert next(f for f in call(admin, "GET", "/config/editable")["flows"] if f["code"] == COMPRESSOR)["max"] == 40
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"max": None})                                      # null : retire le maximum
    assert "max" not in flow_in_file(path, COMPRESSOR) and sql("SELECT max_quantity FROM flow WHERE code = %s", (COMPRESSOR,))[0]["max_quantity"] is None
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"max": 37})                                        # remis comme avant
    assert flow_in_file(path, COMPRESSOR)["max"] == 37 and flow_in_file(path, COMPRESSOR)["sources"][0]["code"] == "cpt_compresseur_elec"
    assert len(changed_region(before, path.read_text(encoding="utf-8"))[1]) <= 3                  # seule la présentation du flux (réécrit par l'éditeur) diffère


def test_patching_usage_loss_and_description_follows_the_rules_of_the_form(setup):
    admin, path = setup["admin"], setup["path"]
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"usage": "transit"})                               # un flux en transit n'a pas de maximum : retiré
    assert flow_in_file(path, COMPRESSOR)["usage"] == "transit" and "max" not in flow_in_file(path, COMPRESSOR)
    assert sql("SELECT usage, max_quantity FROM flow WHERE code = %s", (COMPRESSOR,))[0] == {"usage": "transit", "max_quantity": None}
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"usage": "consumption", "max": 37, "description": "Moteur principal"})
    item = flow_in_file(path, COMPRESSOR)
    assert "usage" not in item and item["max"] == 37 and item["description"] == "Moteur principal"
    assert next(r for r in call(admin, "GET", "/flows/overview") if r["code"] == COMPRESSOR)["description"] == "Moteur principal"
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"description": {"en": "Main motor", "fr": "Moteur principal", "it": " "}})      # traductions : les vides sont écartés
    assert flow_in_file(path, COMPRESSOR)["description"] == {"en": "Main motor", "fr": "Moteur principal"}
    row = next(r for r in call(admin, "GET", "/flows/overview") if r["code"] == COMPRESSOR)
    assert row["description"] == "Main motor" and row["descriptions"]["fr"] == "Moteur principal"
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"description": None})
    assert "description" not in flow_in_file(path, COMPRESSOR)
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"loss": True})                                     # une perte n'a ni usage ni maximum
    assert flow_in_file(path, COMPRESSOR)["loss"] is True and "max" not in flow_in_file(path, COMPRESSOR)
    assert next(r for r in call(admin, "GET", "/flows/overview") if r["code"] == COMPRESSOR)["loss"] is True
    call(admin, "PATCH", f"/flows/{COMPRESSOR}", {"loss": False, "max": 37})
    assert "loss" not in flow_in_file(path, COMPRESSOR) and flow_in_file(path, COMPRESSOR)["max"] == 37


def test_a_flow_with_sources_keeps_them_and_its_history_when_patched(setup):
    admin, path = setup["admin"], setup["path"]
    n_sources = sql("SELECT count(*) AS n FROM flow_source WHERE status <> 'retired'")[0]["n"]
    n_values = sql("SELECT count(*) AS n FROM measurement")[0]["n"]
    before = flow_in_file(path, BOILER)["sources"]
    call(admin, "PATCH", f"/flows/{BOILER}", {"description": "Brûleur et pompes"})
    assert flow_in_file(path, BOILER)["sources"] == before
    assert sql("SELECT count(*) AS n FROM flow_source WHERE status <> 'retired'")[0]["n"] == n_sources
    assert sql("SELECT count(*) AS n FROM measurement")[0]["n"] == n_values                         # l'historique reste
    assert next(r for r in call(admin, "GET", "/flows/overview") if r["code"] == BOILER)["sources_count"] == 3


def test_an_unknown_flow_answers_404(setup):
    r = call(setup["admin"], "PATCH", "/flows/nimporte>quoi:elec", {"max": 3}, 404)
    assert r["code"] == "not_found" and "nimporte>quoi:elec" in r["detail"]


@pytest.mark.parametrize("body", [
    {"max": 0}, {"max": -5}, {"usage": "bogus"}, {"loss": "peut-être"}, {"description": "x" * 501}, {"description": {"de": "Text"}},
    {"from": "autre"}, {"to": "autre"}, {"resource": "air"}, {"code": "autre"},                      # le trajet ne se change pas : champ inconnu
    {"max": "beaucoup"}])
def test_invalid_values_and_the_route_of_the_flow_are_refused_with_422(setup, body):
    path = setup["path"]
    before = path.read_text(encoding="utf-8")
    r = call(setup["admin"], "PATCH", f"/flows/{COMPRESSOR}", body, 422)
    assert r["code"] == "validation_error"
    assert path.read_text(encoding="utf-8") == before                                                # rien n'est écrit


@pytest.mark.parametrize("body, text", [
    ({"usage": "transit", "max": 10}, "transit"), ({"loss": True, "usage": "storage"}, "perte"), ({"loss": True, "max": 4}, "perte"),
    ({"usage": None}, "usage"), ({"loss": None}, "loss")])
def test_contradictory_values_are_refused_with_422_and_nothing_is_written(setup, body, text):
    path = setup["path"]
    before = path.read_text(encoding="utf-8")
    r = call(setup["admin"], "PATCH", f"/flows/{COMPRESSOR}", body, 422)
    assert r["code"] == "edit_invalid" and text in r["detail"]
    assert path.read_text(encoding="utf-8") == before
    assert sql("SELECT max_quantity FROM flow WHERE code = %s", (COMPRESSOR,))[0]["max_quantity"] == 37


def test_a_change_that_makes_the_whole_file_invalid_is_refused_with_the_list_of_errors(setup):
    """Deux entrées « stockage » de la même ressource pour un même stock : la capacité n'est donnée qu'une fois (règle de la validation du fichier).
    Le 2e changement est refusé (rien n'est écrit, ni fichier ni base) ; le 1er, seul, est valide."""
    admin, path = setup["admin"], setup["path"]
    original = path.read_text(encoding="utf-8")
    first, second = "eau_ville>adoucisseur:eau_brute", "eau_pluie>adoucisseur:eau_brute"
    call(admin, "PATCH", f"/flows/{first}", {"usage": "storage", "max": 100})
    try:
        before = path.read_text(encoding="utf-8")
        bad = call(admin, "PATCH", f"/flows/{second}", {"usage": "storage", "max": 200}, 422)
        assert bad["code"] == "config_invalid" and any("capacité" in e for e in bad["errors"])
        assert path.read_text(encoding="utf-8") == before
        assert sql("SELECT usage, max_quantity FROM flow WHERE code = %s", (second,))[0] == {"usage": "consumption", "max_quantity": None}
    finally:
        path.write_text(original, encoding="utf-8")
        with psycopg.connect(URL, autocommit=True) as conn:
            conn.execute("UPDATE flow SET usage = 'consumption', max_quantity = NULL WHERE code = %s", (first,))


def test_only_those_who_may_edit_the_configuration_can_patch(setup):
    path = setup["path"]
    before = path.read_text(encoding="utf-8")
    assert setup["viewer"].patch(f"/api/v1/flows/{COMPRESSOR}", json={"max": 50}).status_code == 403
    assert setup["anonymous"].patch(f"/api/v1/flows/{COMPRESSOR}", json={"max": 50}, headers=JSON).status_code == 401
    assert path.read_text(encoding="utf-8") == before


def test_editing_is_disabled_when_the_api_does_not_know_the_factory_file(setup):
    r = call(setup["locked"], "PATCH", f"/flows/{COMPRESSOR}", {"max": 50}, 409)
    assert r["code"] == "edit_disabled"
    assert setup["locked"].get("/api/v1/flows/overview").status_code == 200                           # la lecture n'en dépend pas


def test_the_json_content_type_is_required_to_write(setup):
    r = setup["admin"].patch(f"/api/v1/flows/{COMPRESSOR}", content='{"max": 50}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
