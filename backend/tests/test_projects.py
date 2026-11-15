"""Projets (plusieurs usines dans une base) : un schéma PostgreSQL + un fichier YAML par projet (voir flowmon/projects.py).

Les tests sans base (codes, découpage SQL, fichier d'un nouveau projet) tournent toujours ; les autres exigent `TEST_DATABASE_URL`
(base VIDÉE, nom finissant par `_test`, comme test_api.py). Les schémas `p_*` créés ici sont supprimés avant et après.
"""
import os
import shutil
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import projects  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import parse_config, read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "config" / "usine_demo.yaml"


# ----------------------------------------------------------------------------- sans base
def test_slugify_gives_a_valid_code():
    assert projects.slugify("Usine Nord") == "usine_nord"
    assert projects.slugify("Café  de l'Été !") == "cafe_de_l_ete"
    assert projects.slugify("2e usine") == "projet_2e_usine"
    assert projects.slugify("???") == "projet"
    assert projects.slugify("x" * 80) == "x" * 30
    for name in ("Usine Nord", "2e usine", "???", "é" * 50):
        assert projects.CODE_RE.match(projects.slugify(name))


def test_split_sql_ignores_comments_and_semicolons_in_strings():
    script = "-- commentaire ; avec point-virgule\nCREATE TABLE a (x TEXT DEFAULT 'a;b''c');\n\nINSERT INTO a VALUES ('--x'); -- fin\nSELECT 1"
    assert projects.split_sql(script) == ["CREATE TABLE a (x TEXT DEFAULT 'a;b''c')", "INSERT INTO a VALUES ('--x')", "SELECT 1"]


def test_project_ddl_has_no_shared_tables_and_follows_the_time_zone():
    plain = "\n".join(projects.schema_statements("Europe/Rome", timescale=False))
    for shared in ("CREATE TABLE IF NOT EXISTS app_user", "CREATE TABLE IF NOT EXISTS app_session", "CREATE TABLE IF NOT EXISTS role",
                   "CREATE TABLE IF NOT EXISTS project"):
        assert shared not in plain
    assert "CREATE TABLE measurement" in plain and "CREATE VIEW measurement_daily" in plain and "create_hypertable" not in plain
    assert "Europe/Rome" in plain and "Europe/Brussels" not in plain
    with_ts = "\n".join(projects.schema_statements("Europe/Brussels", timescale=True))
    assert "create_hypertable" in with_ts and "CREATE EXTENSION" not in with_ts and "CREATE TABLE IF NOT EXISTS app_user" not in with_ts


def test_new_project_file_is_valid_and_empty():
    text = projects.render_project_yaml("nord", 'Usine "Nord"', "Europe/Brussels", "EUR")
    cfg = parse_config(text.encode())
    assert cfg["site"]["code"] == "nord" and cfg["site"]["name"] == 'Usine "Nord"'
    assert not (cfg["resources"] or cfg["zones"] or cfg["entities"] or cfg["flows"] or cfg["tariffs"] or cfg["price_series"])


@pytest.mark.parametrize("res, mach", [(True, False), (False, True), (True, True), (False, False)])
def test_import_copies_only_what_is_asked_and_never_flows(res, mach):
    source = DEMO.read_text(encoding="utf-8")
    src = parse_config(source.encode())
    cfg = parse_config(projects.render_project_yaml("nord", "Nord", "Europe/Brussels", "EUR", source,
                                                    copy_resources=res, copy_machines=mach).encode())
    assert [r["code"] for r in cfg["resources"]] == ([r["code"] for r in src["resources"]] if res else [])
    assert [z["code"] for z in cfg["zones"]] == ([z["code"] for z in src["zones"]] if mach else [])
    assert [e["code"] for e in cfg["entities"]] == ([e["code"] for e in src["entities"]] if mach else [])
    assert cfg["flows"] == [] and cfg["tariffs"] == [] and cfg["price_series"] == [] and cfg["conversions"] == []


def test_import_keeps_the_display_order_of_resources():
    text = DEMO.read_text(encoding="utf-8").replace("groups: [", "groups: [")
    if "\ngroups:" not in text:
        text = text.replace("\nresources:", "\ngroups: [material, energy, utility, water]\n\nresources:", 1)
    cfg = parse_config(projects.render_project_yaml("nord", "Nord", "Europe/Brussels", "EUR", text, copy_resources=True).encode())
    assert cfg["groups"] == ["material", "energy", "utility", "water"]


# ----------------------------------------------------------------------------- avec base
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
TABLES = ("storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series "
          "resource site config_load app_session app_user")
ADMIN = ("proj-admin@example.test", "proj-admin-password")
VIEWER = ("proj-viewer@example.test", "proj-viewer-password")


def _drop_project_schemas(conn):
    for (name,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
        conn.execute(f'DROP SCHEMA "{name}" CASCADE')
    conn.execute("DELETE FROM project")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    folder = tmp_path_factory.mktemp("proj")
    cfg_path = folder / "usine.yaml"
    shutil.copy(DEMO, cfg_path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        _drop_project_schemas(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        create_user(conn, email=VIEWER[0], password=VIEWER[1], display_name="Viewer", role="viewer", status="active")
        with conn.transaction():
            apply_config(conn, read_config(cfg_path))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(cfg_path))
    yield app, folder / "projects", cfg_path
    with psycopg.connect(URL, autocommit=True) as conn:
        _drop_project_schemas(conn)


def _client(app, who):
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/v1/auth/login", json={"email": who[0], "password": who[1]})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def admin(env):
    c = _client(env[0], ADMIN)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def viewer(env):
    c = _client(env[0], VIEWER)
    yield c
    c.__exit__(None, None, None)


def create(client, body, status=201):
    r = client.post("/api/v1/projects", json=body)
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    return r.json()


@needs_db
def test_default_project_is_listed_first(admin, viewer):
    for c in (admin, viewer):                    # lister : tout compte qui lit les données
        r = c.get("/api/v1/projects")
        assert r.status_code == 200
        assert r.json()[0] == {"code": "usine_demo", "name": "Demo plant (fictitious)", "is_default": True}


@needs_db
def test_only_config_editors_create_projects(viewer):
    create(viewer, {"name": "Interdit"}, 403)


@needs_db
def test_empty_project_has_nothing_from_the_default_project(admin, env):
    p = create(admin, {"name": "Usine Nord"})
    assert p == {"code": "usine_nord", "name": "Usine Nord", "is_default": False}
    site = admin.get("/api/v1/site?project=usine_nord").json()
    assert site["name"] == "Usine Nord" and site["counts"] == {"entities": 0, "flows": 0, "zones": 0, "resources": 0}
    assert site["editing"] == {"enabled": True} and site["live"]["enabled"] is False
    for path in ("resources", "zones", "tree", "graph", "series", "totals", "entities", "losses"):
        assert admin.get(f"/api/v1/{path}?project=usine_nord").status_code == 200, path
    assert admin.get("/api/v1/resources?project=usine_nord").json() == []
    assert (env[1] / "usine_nord.yaml").is_file()
    assert [x["code"] for x in admin.get("/api/v1/projects").json()] == ["usine_demo", "usine_nord"]


@needs_db
def test_import_resources_and_machines_but_no_flows(admin):
    create(admin, {"name": "Usine Sud", "copy_from": "usine_demo", "copy_resources": True, "copy_machines": True})
    site = admin.get("/api/v1/site?project=usine_sud").json()
    assert site["counts"] == {"entities": 21, "flows": 0, "zones": 6, "resources": 12}
    assert len(admin.get("/api/v1/resources?project=usine_sud").json()) == 12
    assert admin.get("/api/v1/graph?project=usine_sud").json()["edges"] == []


@needs_db
def test_import_only_resources_or_only_machines(admin):
    create(admin, {"name": "Seulement ressources", "copy_from": "usine_demo", "copy_resources": True})
    create(admin, {"name": "Seulement machines", "copy_from": "usine_demo", "copy_machines": True})
    a = admin.get("/api/v1/site?project=seulement_ressources").json()["counts"]
    b = admin.get("/api/v1/site?project=seulement_machines").json()["counts"]
    assert (a["resources"], a["entities"], a["zones"]) == (12, 0, 0)
    assert (b["resources"], b["entities"], b["zones"]) == (0, 21, 6)


@needs_db
def test_copy_from_another_project_not_only_the_default(admin):
    create(admin, {"name": "Copie de Sud", "copy_from": "usine_sud", "copy_resources": True, "copy_machines": True})
    assert admin.get("/api/v1/site?project=copie_de_sud").json()["counts"]["entities"] == 21


@needs_db
def test_same_name_gets_a_free_code(admin):
    first = create(admin, {"name": "Doublon"})
    second = create(admin, {"name": "Doublon"})
    assert (first["code"], second["code"]) == ("doublon", "doublon_2")


@needs_db
def test_invalid_creation_requests(admin, env):
    create(admin, {"name": "x", "copy_resources": True}, 422)                                   # pas de projet source
    create(admin, {"name": "x", "copy_from": "nope", "copy_machines": True}, 404)
    create(admin, {"name": "   "}, 422)
    create(admin, {"name": "x", "surprise": 1}, 422)
    assert not (env[1] / "x.yaml").exists()
    assert "x" not in [p["code"] for p in admin.get("/api/v1/projects").json()]


@needs_db
def test_unknown_project_is_a_404(admin):
    assert admin.get("/api/v1/site?project=nope").status_code == 404


@needs_db
def test_editing_a_project_never_touches_the_default_one(admin, env):
    r = admin.post("/api/v1/resources?project=usine_nord", json={"code": "gaz", "name": "Gaz", "unit": "kWh", "category": "energy", "color": "#FF7043"})
    assert r.status_code == 201, r.text
    assert [x["code"] for x in admin.get("/api/v1/resources?project=usine_nord").json()] == ["gaz"]
    assert "gaz" not in [x["code"] for x in admin.get("/api/v1/resources").json()]
    assert "code: gaz" in (env[1] / "usine_nord.yaml").read_text(encoding="utf-8").replace("{ code: gaz", "code: gaz")
    assert "gaz" not in env[2].read_text(encoding="utf-8")
    # le projet par défaut garde son propre fichier modifiable, et réciproquement
    assert admin.get("/api/v1/config/editable?project=usine_nord").json()["file"] == "usine_nord.yaml"
    assert admin.get("/api/v1/config/editable").json()["file"] == "usine.yaml"


@needs_db
def test_flow_and_order_edits_work_inside_a_project(admin):
    for code, name in (("a", "A"), ("b", "B")):
        r = admin.post("/api/v1/zones?project=usine_nord", json={"code": f"z_{code}", "name": name})
        assert r.status_code == 201, r.text
    r = admin.put("/api/v1/order?project=usine_nord", json={"kind": "zones", "codes": ["z_b", "z_a"]})
    assert r.status_code == 200, r.text
    assert [z["code"] for z in admin.get("/api/v1/zones?project=usine_nord").json()] == ["z_b", "z_a"]


@needs_db
def test_connections_go_back_to_the_pool_on_the_default_project(admin):
    # beaucoup de requêtes alternées : si un search_path de projet « fuyait » dans une connexion rendue au pool, le projet
    # par défaut verrait les 0 ressources de Nord (ou l'inverse)
    for _ in range(25):
        assert len(admin.get("/api/v1/resources").json()) == 12
        assert [r["code"] for r in admin.get("/api/v1/resources?project=usine_nord").json()] == ["gaz"]


@needs_db
def test_measurements_stay_in_their_project(env):
    with psycopg.connect(URL, autocommit=True) as conn:
        with projects.use_schema(conn, "p_usine_sud"):
            conn.execute("SELECT count(*) FROM measurement")
        assert conn.execute("SELECT count(*) FROM measurement").fetchone()[0] == 0
        (n,) = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'p_usine_sud'").fetchone()
        (m,) = conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'p_usine_sud' AND tablename IN ('app_user', 'project')").fetchone()
        assert n >= 15 and m == 0                  # les comptes et les projets restent dans public


@needs_db
def test_migrations_reach_project_schemas_and_are_recorded(env):
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)                      # relançable, et rattrape les schémas de projets
        with projects.use_schema(conn, "p_usine_nord"):
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migration").fetchall()}
        assert done == set(projects.project_migrations()) and "002_auth.sql" not in done and "006_projects.sql" not in done
        # un script en attente est appliqué et noté
        folder = ROOT / "db" / "migrations"
        extra = folder / "999_test_only.sql"
        extra.write_text("CREATE TABLE IF NOT EXISTS probe_999 (x INT);\n", encoding="utf-8")
        try:
            apply_migrations(conn)
            with projects.use_schema(conn, "p_usine_nord"):
                assert conn.execute("SELECT to_regclass('probe_999')").fetchone()[0] is not None
            assert conn.execute("SELECT to_regclass('public.probe_999')").fetchone()[0] is not None
        finally:
            extra.unlink()
            conn.execute("DROP TABLE IF EXISTS public.probe_999")
            for (s,) in conn.execute("SELECT schema_name FROM project WHERE NOT is_default").fetchall():
                conn.execute(f'DROP TABLE IF EXISTS "{s}".probe_999')
                conn.execute(f'DELETE FROM "{s}".schema_migration WHERE name = %s', ("999_test_only.sql",))


@needs_db
def test_load_config_reloads_hand_edited_project_files(env):
    _, folder, _ = env
    path = folder / "usine_nord.yaml"
    original = path.read_text(encoding="utf-8")
    path.write_text(original.replace("flows: []", 'flows: []\n').replace("resources:", "resources:\n  - { code: eau, name: \"Eau\", unit: m3, category: water, color: \"#3498DB\" }", 1), encoding="utf-8")
    try:
        with psycopg.connect(URL, autocommit=True) as conn:
            with conn.transaction():
                results = dict(projects.sync_project_files(conn, folder))
            assert results["usine_nord"].startswith("rechargé"), results
            assert results["usine_sud"].startswith("rechargé")
            with projects.use_schema(conn, "p_usine_nord"):
                assert {r[0] for r in conn.execute("SELECT code FROM resource").fetchall()} == {"eau", "gaz"}
        # un fichier invalide ne bloque pas les autres projets
        path.write_text("version: 1\nsite: {}\n", encoding="utf-8")
        with psycopg.connect(URL, autocommit=True) as conn:
            with conn.transaction():
                results = dict(projects.sync_project_files(conn, folder))
        assert results["usine_nord"].startswith("NON rechargé") and results["usine_sud"].startswith("rechargé")
    finally:
        path.write_text(original, encoding="utf-8")


@needs_db
def test_creation_is_disabled_without_a_projects_folder(env, monkeypatch):
    monkeypatch.delenv("FLOWMON_PROJECTS_DIR", raising=False)
    app = create_app(URL, auth=AuthSettings(enabled=True))          # ni fichier d'usine ni dossier : lecture seule
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        r = c.post("/api/v1/projects", json={"name": "Impossible"})
        assert r.status_code == 409 and r.json()["code"] == "edit_disabled"
        assert c.get("/api/v1/projects").status_code == 200


@needs_db
def test_failed_creation_leaves_nothing_behind(admin, env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("panne simulée")
    monkeypatch.setattr("flowmon.api.routes_projects.apply_config", boom)
    with pytest.raises(RuntimeError):
        admin.post("/api/v1/projects", json={"name": "Raté"})
    with psycopg.connect(URL, autocommit=True) as conn:
        assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'p_rate'").fetchone() is None
        assert conn.execute("SELECT 1 FROM project WHERE code = 'rate'").fetchone() is None
    assert not (env[1] / "rate.yaml").exists()
