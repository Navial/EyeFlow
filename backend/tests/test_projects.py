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
    assert "CREATE TABLE measurement" in plain and "CREATE VIEW measurement_daily" in plain and "create_hypertable('measurement'" not in plain
    assert "pg_extension WHERE extname = 'timescaledb'" in plain              # `sensor_reading` : hypertable seulement si l'extension existe (migration 024, instruction conditionnelle)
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
MANAGER = ("proj-manager@example.test", "proj-manager-password")
THROTTLED = ("proj-throttled@example.test", "proj-throttled-password")       # admin dédié : ses échecs ne bloquent pas ADMIN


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
        create_user(conn, email=MANAGER[0], password=MANAGER[1], display_name="Manager", role="manager", status="active")
        create_user(conn, email=THROTTLED[0], password=THROTTLED[1], display_name="Throttled", role="admin", status="active")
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


@pytest.fixture(scope="module")
def manager(env):
    c = _client(env[0], MANAGER)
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
        assert r.json()[0] == {"code": "usine_demo", "name": "Usine démo (fictive)", "is_default": True}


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
    assert site["counts"] == {"entities": 24, "flows": 0, "zones": 6, "resources": 13}
    assert len(admin.get("/api/v1/resources?project=usine_sud").json()) == 13
    assert admin.get("/api/v1/graph?project=usine_sud").json()["edges"] == []


@needs_db
def test_import_only_resources_or_only_machines(admin):
    create(admin, {"name": "Seulement ressources", "copy_from": "usine_demo", "copy_resources": True})
    create(admin, {"name": "Seulement machines", "copy_from": "usine_demo", "copy_machines": True})
    a = admin.get("/api/v1/site?project=seulement_ressources").json()["counts"]
    b = admin.get("/api/v1/site?project=seulement_machines").json()["counts"]
    assert (a["resources"], a["entities"], a["zones"]) == (13, 0, 0)
    assert (b["resources"], b["entities"], b["zones"]) == (0, 24, 6)


@needs_db
def test_copy_from_another_project_not_only_the_default(admin):
    create(admin, {"name": "Copie de Sud", "copy_from": "usine_sud", "copy_resources": True, "copy_machines": True})
    assert admin.get("/api/v1/site?project=copie_de_sud").json()["counts"]["entities"] == 24


@needs_db
def test_two_names_with_the_same_slug_get_a_free_code(admin):
    first = create(admin, {"name": "Doublon"})
    second = create(admin, {"name": "Doublon !"})                 # nom différent, même code de base : le second prend un code libre
    assert (first["code"], second["code"]) == ("doublon", "doublon_2")


@needs_db
def test_the_same_name_is_refused_with_name_taken(admin):
    """Le nom d'une usine est unique (casse, accents et espaces en trop ignorés) : voir aussi test_api_site.py."""
    create(admin, {"name": "Nom Pris"})
    r = admin.post("/api/v1/projects", json={"name": " NOM   pris "})
    assert r.status_code == 409 and r.json()["code"] == "name_taken"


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
        assert len(admin.get("/api/v1/resources").json()) == 13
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


# ----------------------------------------------------------------------------- POST /projects/{code}/delete (NOTES_O §9.3)
API = "/api/v1"


def _delete(client, code, body):
    return client.post(f"{API}/projects/{code}/delete", json=body)


def _project_exists(code, folder) -> tuple[bool, bool, bool]:
    """(ligne de la liste, schéma, fichier YAML) : les trois ensemble, ou aucun."""
    with psycopg.connect(URL, autocommit=True) as conn:
        row = conn.execute("SELECT 1 FROM public.project WHERE code = %s", (code,)).fetchone() is not None
        schema = conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (f"p_{code}",)).fetchone() is not None
    return row, schema, (folder / f"{code}.yaml").is_file()


def _delete_entries(code) -> int:
    with psycopg.connect(URL, autocommit=True) as conn:
        return conn.execute("SELECT count(*) FROM audit_log WHERE action = 'config.project_delete' AND project_code = %s", (code,)).fetchone()[0]


@needs_db
def test_delete_with_the_right_password_removes_everything_and_is_audited(admin, env):
    code = create(admin, {"name": "Suppression ok"})["code"]
    assert _project_exists(code, env[1]) == (True, True, True)
    r = _delete(admin, code, {"confirm": code, "password": ADMIN[1]})
    assert r.status_code == 204 and r.content == b""
    assert _project_exists(code, env[1]) == (False, False, False)
    assert code not in [p["code"] for p in admin.get(f"{API}/projects").json()]
    with psycopg.connect(URL, autocommit=True) as conn:
        rows = conn.execute("SELECT actor_email, target_code, details::text FROM audit_log WHERE action = 'config.project_delete' AND project_code = %s", (code,)).fetchall()
    assert len(rows) == 1 and rows[0][0] == ADMIN[0] and rows[0][1] == code
    assert ADMIN[1] not in rows[0][2]                                              # le mot de passe n'est jamais journalisé


@needs_db
def test_delete_with_a_wrong_password_deletes_nothing_and_writes_no_entry(admin, env):
    code = create(admin, {"name": "Mauvais mot de passe"})["code"]
    for bad in ("pas-le-bon", "", ADMIN[1].upper()):
        r = _delete(admin, code, {"confirm": code, "password": bad})
        assert r.status_code == 401 and r.json()["code"] == "invalid_credentials", r.text
        assert bad not in r.text or bad == ""
    assert _project_exists(code, env[1]) == (True, True, True) and _delete_entries(code) == 0
    assert admin.get(f"{API}/resources?project={code}").status_code == 200
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204          # le bon mot de passe remet le compteur à zéro
    assert _delete_entries(code) == 1


@needs_db
def test_a_missing_or_malformed_password_is_a_422(admin, env):
    code = create(admin, {"name": "Sans mot de passe"})["code"]
    for body in ({"confirm": code}, {"confirm": code, "password": None}, {"confirm": code, "password": 123},
                 {"confirm": code, "password": ADMIN[1], "extra": 1}, {"password": ADMIN[1]}, {}):
        r = _delete(admin, code, body)
        assert r.status_code == 422, (body, r.text)
        assert ADMIN[1] not in r.text                                                  # la réponse ne recopie pas le corps
    assert _project_exists(code, env[1]) == (True, True, True) and _delete_entries(code) == 0
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204


@needs_db
def test_a_wrong_confirm_code_is_a_422_even_with_the_right_password(admin, env):
    code = create(admin, {"name": "Mauvais code"})["code"]
    for confirm in ("autre", "", code.upper(), f" {code}"):
        r = _delete(admin, code, {"confirm": confirm, "password": ADMIN[1]})
        assert r.status_code == 422 and r.json()["code"] == "edit_invalid", r.text
    assert _project_exists(code, env[1]) == (True, True, True) and _delete_entries(code) == 0
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204


@needs_db
def test_the_default_project_and_unknown_projects_are_refused_before_the_password(admin, env):
    r = _delete(admin, "usine_demo", {"confirm": "usine_demo", "password": ADMIN[1]})
    assert r.status_code == 409 and r.json()["code"] == "edit_conflict"
    r = _delete(admin, "usine_demo", {"confirm": "usine_demo", "password": "faux"})            # 409 d'abord : le mot de passe n'est pas examiné
    assert r.status_code == 409
    r = _delete(admin, "inconnu", {"confirm": "inconnu", "password": ADMIN[1]})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert _delete(admin, "inconnu", {"confirm": "inconnu", "password": "faux"}).status_code == 404
    assert len(admin.get(f"{API}/resources").json()) == 13 and env[2].is_file() and _delete_entries("usine_demo") == 0


@needs_db
def test_only_users_manage_can_delete_and_the_permission_comes_first(admin, manager, viewer, env):
    code = create(admin, {"name": "Protégé par le rôle"})["code"]
    for c in (manager, viewer):
        for body in ({"confirm": code, "password": ADMIN[1]}, {"confirm": code, "password": "faux"}, {"confirm": code}):
            r = _delete(c, code, body)
            assert r.status_code == 403 and r.json()["code"] == "forbidden", (body, r.text)
        assert _delete(c, "inconnu", {"confirm": "inconnu", "password": "x"}).status_code == 403
    assert _project_exists(code, env[1]) == (True, True, True) and _delete_entries(code) == 0
    anonymous = TestClient(env[0])                                                     # sans session ni `with` : 401, rien n'est supprimé
    r = _delete(anonymous, code, {"confirm": code, "password": ADMIN[1]})
    assert r.status_code == 401 and r.json()["code"] == "not_authenticated"
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204


@needs_db
def test_the_password_of_another_account_is_not_accepted(admin, env):
    """Le mot de passe vérifié est celui du compte de la session, pas celui d'un autre compte."""
    code = create(admin, {"name": "Autre compte"})["code"]
    r = _delete(admin, code, {"confirm": code, "password": VIEWER[1]})
    assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    assert _project_exists(code, env[1]) == (True, True, True)
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204


@needs_db
def test_repeated_wrong_passwords_are_slowed_down_like_the_login(env):
    app = env[0]
    c = _client(app, THROTTLED)                                                        # sans `with` : fermer le client fermerait le pool partagé
    code = create(c, {"name": "Essais limités"})["code"]
    for _ in range(5):                                                             # MAX_FAILURES : 5 échecs, puis 60 s de blocage
        assert _delete(c, code, {"confirm": code, "password": "faux"}).status_code == 401
    r = _delete(c, code, {"confirm": code, "password": THROTTLED[1]})              # même le BON mot de passe est refusé pendant le blocage
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts" and int(r.headers["Retry-After"]) > 0
    assert _project_exists(code, env[1]) == (True, True, True) and _delete_entries(code) == 0
    assert c.post(f"{API}/auth/change-password", json={"current_password": THROTTLED[1], "new_password": "autre-mot-de-passe"}).status_code == 429   # mécanisme partagé
    app.state.login_limiter._entries.clear()                                       # fin du blocage (on n'attend pas 60 s)
    assert _delete(c, code, {"confirm": code, "password": THROTTLED[1]}).status_code == 204


@needs_db
def test_without_authentication_no_password_is_asked(env):
    app = create_app(URL, auth=AuthSettings(enabled=False), config_path=str(env[2]))
    with TestClient(app) as c:
        a = create(c, {"name": "Sans compte A"})["code"]
        b = create(c, {"name": "Sans compte B"})["code"]
        assert _delete(c, a, {"confirm": "autre"}).status_code == 422                  # le code reste exigé
        assert _project_exists(a, env[1]) == (True, True, True)
        assert _delete(c, a, {"confirm": a}).status_code == 204                        # pas de mot de passe
        assert _project_exists(a, env[1]) == (False, False, False)
        assert _delete(c, b, {"confirm": b, "password": "ignoré"}).status_code == 204  # un mot de passe fourni est ignoré (jamais vérifié)
        assert _delete(c, "usine_demo", {"confirm": "usine_demo"}).status_code == 409
        assert _delete(c, "inconnu", {"confirm": "inconnu"}).status_code == 404


@needs_db
def test_the_old_delete_route_is_gone(admin, env):
    code = create(admin, {"name": "Ancienne route"})["code"]
    for url in (f"{API}/projects/{code}?confirm={code}", f"{API}/projects/{code}"):
        r = admin.request("DELETE", url, headers={"Content-Type": "application/json"})
        assert r.status_code in (404, 405), r.text
    assert _project_exists(code, env[1]) == (True, True, True)
    assert "delete" not in admin.get(f"{API}/openapi.json").json().get("paths", {}).get(f"{API}/projects/{{code}}", {})
    assert _delete(admin, code, {"confirm": code, "password": ADMIN[1]}).status_code == 204
