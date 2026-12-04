"""Paramètres de l'usine (NOTES_N.md §2) sur une VRAIE base de test (TEST_DATABASE_URL, base VIDÉE, nom finissant par `_test`) :
GET /site/settings, PATCH /site, création d'un projet avec fuseau et devise, DELETE /projects/{code}."""
import os
import shutil
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import projects  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series "
          "resource site config_load app_session app_user")
ADMIN = ("site-admin@example.test", "site-admin-password")
MANAGER = ("site-manager@example.test", "site-manager-password")
VIEWER = ("site-viewer@example.test", "site-viewer-password")
API = "/api/v1"


def _drop_project_schemas(conn):
    for (name,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
        conn.execute(f'DROP SCHEMA "{name}" CASCADE')
    conn.execute("DELETE FROM project")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    folder = tmp_path_factory.mktemp("site")
    cfg_path = folder / "usine.yaml"
    shutil.copy(ROOT / "config" / "usine_demo.yaml", cfg_path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        _drop_project_schemas(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        for who, role in ((ADMIN, "admin"), (MANAGER, "manager"), (VIEWER, "viewer")):
            create_user(conn, email=who[0], password=who[1], display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, read_config(cfg_path))
    app = create_app(URL, auth=AuthSettings(enabled=True), config_path=str(cfg_path))
    yield app, folder / "projects", cfg_path
    with psycopg.connect(URL, autocommit=True) as conn:
        _drop_project_schemas(conn)


def _client(app, who):
    c = TestClient(app)
    c.__enter__()
    assert c.post(f"{API}/auth/login", json={"email": who[0], "password": who[1]}).status_code == 200
    return c


@pytest.fixture(scope="module")
def admin(env):
    c = _client(env[0], ADMIN)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def manager(env):
    c = _client(env[0], MANAGER)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def viewer(env):
    c = _client(env[0], VIEWER)
    yield c
    c.__exit__(None, None, None)


def delete(client, url, password=ADMIN[1]):
    """Suppression d'un projet : `url` garde l'ancienne forme `/projects/{code}?confirm=...` ; la requête part vers la route actuelle
    `POST /projects/{code}/delete` avec `{confirm, password}` (mot de passe du compte connecté, ignoré sans authentification).
    Le détail de la route (mot de passe, ralentissement, audit) est testé dans test_projects.py."""
    path, _, query = url.partition("?")
    body = {"password": password}
    if query.startswith("confirm="):
        body["confirm"] = query[len("confirm="):]
    return client.post(f"{path}/delete", json=body)


def make(client, body, status=201):
    r = client.post(f"{API}/projects", json=body)
    assert r.status_code == status, f"{r.status_code} {r.text[:300]}"
    return r.json()


def project_names(client):
    return {p["code"]: p["name"] for p in client.get(f"{API}/projects").json()}


# ----------------------------------------------------------------------------- GET /site/settings
def test_settings_of_the_default_project(admin, viewer, env):
    for c in (admin, viewer):                                              # lecture : data.read
        r = c.get(f"{API}/site/settings")
        assert r.status_code == 200, r.text
    s = r.json()
    assert set(s) == {"project", "code", "is_default", "name", "description", "timezone", "currency", "sampling_interval_minutes",
                      "data_start", "data_end", "simulated", "editable", "can_delete"}
    assert (s["project"], s["code"], s["is_default"], s["can_delete"], s["editable"]) == ("usine_demo", "usine_demo", True, False, True)
    assert s["name"] == "Usine démo (fictive)" and "names" not in s                  # un nom unique, non traduit (NOTES_N.md §6)
    assert (s["description"], s["timezone"], s["currency"], s["sampling_interval_minutes"]) == (None, "Europe/Brussels", "EUR", 60)
    assert (s["data_start"], s["data_end"], s["simulated"]) == (None, None, False)          # base sans mesure : jamais 0 ni date inventée


def test_settings_report_the_data_period_and_simulated_data(admin):
    with psycopg.connect(URL, autocommit=True) as conn:
        flow = conn.execute("SELECT flow_id FROM flow ORDER BY flow_id LIMIT 1").fetchone()[0]
        conn.execute("INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES ('2026-03-01T10:00:00Z', %s, 1, 'sensor'), "
                     "('2026-03-02T11:00:00Z', %s, 2, 'sensor')", (flow, flow))
        try:
            s = admin.get(f"{API}/site/settings").json()
            assert (s["data_start"], s["data_end"], s["simulated"]) == ("2026-03-01T10:00:00Z", "2026-03-02T12:00:00Z", False)
            conn.execute("UPDATE measurement SET origin = 'simulated' WHERE quantity = 2")
            assert admin.get(f"{API}/site/settings").json()["simulated"] is True
        finally:
            conn.execute("DELETE FROM measurement")


SIMULATED_ROW = {      # une ligne simulée par table de données (NOTES_O.md §11.1), insérée seule : la pastille « Données simulées » doit s'allumer pour chacune
    "measurement": "INSERT INTO measurement (ts, flow_id, quantity, origin) VALUES ('2026-03-01T10:00:00Z', {flow}, 1, 'simulated')",
    "flow_source_value": "INSERT INTO flow_source_value (source_id, ts, quantity, quality, origin) VALUES ({source}, '2026-03-01T10:00:00Z', 1, 0, 'simulated')",
    "flow_source_reading": "INSERT INTO flow_source_reading (source_id, ts, index_value, origin) VALUES ({source}, '2026-03-01T10:00:00Z', 1, 'simulated')",
    "price_hourly": "INSERT INTO price_hourly (series_code, ts, price, origin) VALUES ('{series}', '2026-03-01T10:00:00Z', 0.1, 'simulated')",
    "storage_reading": "INSERT INTO storage_reading (entity_code, resource_code, ts, level, origin) VALUES ('{entity}', '{resource}', '2026-03-01T10:00:00Z', 1, 'simulated')",
    "storage_refill": "INSERT INTO storage_refill (entity_code, resource_code, ts, quantity, origin) VALUES ('{entity}', '{resource}', '2026-03-01T10:00:00Z', 1, 'simulated')",
    "storage_delivery": "INSERT INTO storage_delivery (entity_code, resource_code, ts, quantity, origin) VALUES ('{entity}', '{resource}', '2026-03-01T10:00:00Z', 1, 'simulated')",
    "storage_gauge": "INSERT INTO storage_gauge (entity_code, resource_code, ts, level, origin) VALUES ('{entity}', '{resource}', '2026-03-01T10:00:00Z', 1, 'simulated')",
}


@pytest.mark.parametrize("table", sorted(SIMULATED_ROW))
def test_settings_simulated_is_true_when_any_of_the_eight_data_tables_holds_a_simulated_row(admin, table):
    """`simulated` couvre les 8 tables d'origine, pas la seule `measurement` : sinon la pastille disparaîtrait après une purge partielle ou si seuls des prix restent."""
    with psycopg.connect(URL, autocommit=True) as conn:
        ids = {"flow": conn.execute("SELECT flow_id FROM flow ORDER BY flow_id LIMIT 1").fetchone()[0],
               "source": conn.execute("SELECT min(source_id) FROM flow_source").fetchone()[0],
               "series": conn.execute("SELECT min(series_code) FROM price_series").fetchone()[0],
               "entity": conn.execute("SELECT min(code) FROM entity").fetchone()[0], "resource": conn.execute("SELECT min(code) FROM resource").fetchone()[0]}
        assert all(v is not None for v in ids.values()), ids
        try:
            assert admin.get(f"{API}/site/settings").json()["simulated"] is False             # aucune ligne simulée nulle part
            conn.execute(SIMULATED_ROW[table].format(**ids))
            s = admin.get(f"{API}/site/settings").json()
            assert s["simulated"] is True, table
            assert (s["data_start"], s["data_end"]) == (("2026-03-01T10:00:00Z", "2026-03-01T11:00:00Z") if table == "measurement" else (None, None))   # la période reste celle des mesures
            conn.execute(f"UPDATE {table} SET origin = '{'detected' if table == 'storage_refill' else 'manual'}'")           # même ligne, plus simulée
            assert admin.get(f"{API}/site/settings").json()["simulated"] is False, table
        finally:
            conn.execute(f"DELETE FROM {table}")


def test_settings_of_a_created_project_and_unknown_project(admin):
    make(admin, {"name": "Usine Réglages"})
    s = admin.get(f"{API}/site/settings?project=usine_reglages").json()
    assert (s["project"], s["code"], s["is_default"], s["can_delete"], s["editable"]) == ("usine_reglages", "usine_reglages", False, True, True)
    assert s["name"] == "Usine Réglages" and "names" not in s and s["description"] is None and s["simulated"] is False
    assert admin.get(f"{API}/site/settings?project=nope").status_code == 404


def test_settings_editable_is_false_when_the_file_is_missing(admin, env):
    make(admin, {"name": "Sans fichier"})
    path = env[1] / "sans_fichier.yaml"
    saved = path.read_text(encoding="utf-8")
    path.unlink()
    try:
        assert admin.get(f"{API}/site/settings?project=sans_fichier").json()["editable"] is False
        r = admin.patch(f"{API}/site?project=sans_fichier", json={"description": "x"})
        assert r.status_code == 409 and r.json()["code"] == "edit_conflict"
    finally:
        path.write_text(saved, encoding="utf-8")


# ----------------------------------------------------------------------------- PATCH /site
def test_patch_site_updates_file_table_and_project_list(admin, env):
    r = admin.patch(f"{API}/site", json={"name": "  Usine démo modifiée ", "description": "Ligne 1\n\n**Atelier** nord"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["name"] == "Usine démo modifiée" and "names" not in s
    assert s["description"] == "Ligne 1\n\n**Atelier** nord" and s["project"] == "usine_demo" and s["code"] == "usine_demo"
    assert s == admin.get(f"{API}/site/settings").json()
    site = yaml.safe_load(env[2].read_text(encoding="utf-8"))["site"]                    # le fichier est la référence : une chaîne
    assert site["name"] == "Usine démo modifiée" and site["description"] == "Ligne 1\n\n**Atelier** nord"
    assert site["hours"] and site["timezone"] == "Europe/Brussels"
    assert "# Horaires d'ouverture" in env[2].read_text(encoding="utf-8")                   # commentaires conservés
    assert project_names(admin)["usine_demo"] == "Usine démo modifiée"
    assert admin.get(f"{API}/site").json()["name"] == "Usine démo modifiée"
    with psycopg.connect(URL, autocommit=True) as conn:
        assert conn.execute("SELECT name, name_i18n FROM site").fetchone() == ("Usine démo modifiée", None)
    # seule une description : le nom ne bouge pas ; null la retire
    s = admin.patch(f"{API}/site", json={"description": None}).json()
    assert s["description"] is None and s["name"] == "Usine démo modifiée"
    assert "description" not in yaml.safe_load(env[2].read_text(encoding="utf-8"))["site"]
    assert admin.patch(f"{API}/site", json={}).json()["name"] == "Usine démo modifiée"          # corps vide : rien ne change
    assert admin.patch(f"{API}/site", json={"name": "Usine démo (fictive)"}).json()["name"] == "Usine démo (fictive)"


def test_patch_site_of_another_project_leaves_the_default_alone(admin, env):
    make(admin, {"name": "Usine Patch"})
    r = admin.patch(f"{API}/site?project=usine_patch", json={"name": "Usine Patch FR", "description": "Texte"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Usine Patch FR" and r.json()["code"] == "usine_patch"          # le CODE ne change jamais
    assert project_names(admin)["usine_patch"] == "Usine Patch FR"
    assert yaml.safe_load((env[1] / "usine_patch.yaml").read_text(encoding="utf-8"))["site"]["name"] == "Usine Patch FR"
    assert admin.get(f"{API}/site/settings").json()["description"] is None
    assert project_names(admin)["usine_demo"] == "Usine démo (fictive)"


def test_patch_site_rejects_invalid_requests_and_changes_nothing(admin, env):
    before = env[2].read_text(encoding="utf-8")
    for body in ({"name": ""}, {"name": "   "}, {"name": None}, {"name": "x" * 81}, {"names": {"fr": "Nom"}}, {"name": {"fr": "Nom"}},
                 {"description": "x" * 5001}, {"surprise": 1}, {"code": "autre"}):
        r = admin.patch(f"{API}/site", json=body)
        assert r.status_code == 422, (body, r.text)
    assert admin.patch(f"{API}/site", json={"name": "x" * 80}).status_code == 200
    assert admin.patch(f"{API}/site", json={"name": "Usine démo (fictive)", "description": "x" * 5000}).status_code == 200
    admin.patch(f"{API}/site", json={"description": None})
    assert env[2].read_text(encoding="utf-8") == before                                       # rien n'a bougé dans le fichier
    assert admin.get(f"{API}/site/settings").json()["code"] == "usine_demo"                     # le code ne change jamais


# ----------------------------------------------------------------------------- unicité du nom (NOTES_N.md §6)
def test_normalize_name_ignores_case_accents_and_extra_spaces():
    n = projects.normalize_name
    assert n("  Usine   Démo\t(Fictive) ") == n("usine demo (fictive)") == "usine demo (fictive)"
    assert n("ÉTÉ") == n("ete") and n("Straße") == n("STRASSE") and n("Œuvre") != n("") and n("") == ""


def test_create_project_refuses_a_name_already_taken_whatever_case_accents_spaces(admin, env):
    make(admin, {"name": "Usine Unique"})
    before = set(project_names(admin))
    for name in ("Usine Unique", "usine unique", "USINE UNIQUE", "  Usine   Unique ", "Üsiné Unique"):
        r = admin.post(f"{API}/projects", json={"name": name})
        assert r.status_code == 409 and r.json()["code"] == "name_taken", (name, r.text)
    # le projet par défaut compte aussi, sous son nom actuel
    r = admin.post(f"{API}/projects", json={"name": "USINE DEMO (FICTIVE)"})
    assert r.status_code == 409 and r.json()["code"] == "name_taken"
    assert set(project_names(admin)) == before and not (env[1] / "usine_unique_2.yaml").exists()      # rien n'a été créé (ni schéma, ni fichier)
    with psycopg.connect(URL, autocommit=True) as conn:
        assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'p_usine_unique_2'").fetchone() is None
    assert make(admin, {"name": "Usine Unique 2"})["code"] == "usine_unique_2"                  # un nom différent passe


def test_patch_site_refuses_another_projects_name_but_accepts_its_own(admin, env):
    make(admin, {"name": "Alpha Plant"})
    make(admin, {"name": "Bêta Plant"})
    for name in ("alpha plant", " ALPHA   PLANT ", "Álpha Plánt", "Usine Démo (Fictive)", "usine demo (fictive)"):     # un autre projet, dont le défaut
        r = admin.patch(f"{API}/site?project=beta_plant", json={"name": name})
        assert r.status_code == 409 and r.json()["code"] == "name_taken", (name, r.text)
    r = admin.patch(f"{API}/site", json={"name": "bêta plant"})                                    # le projet par défaut ne peut pas prendre celui d'un autre
    assert r.status_code == 409 and r.json()["code"] == "name_taken"
    assert admin.get(f"{API}/site/settings?project=beta_plant").json()["name"] == "Bêta Plant"
    assert yaml.safe_load((env[1] / "beta_plant.yaml").read_text(encoding="utf-8"))["site"]["name"] == "Bêta Plant"     # fichier intact
    assert project_names(admin)["beta_plant"] == "Bêta Plant"
    # renommer avec son propre nom (même forme, autre casse / accents) n'est PAS un conflit ; le code ne change pas
    for name in ("Bêta Plant", "beta plant", "  BÊTA   PLANT  ", "Beta Plant"):
        r = admin.patch(f"{API}/site?project=beta_plant", json={"name": name})
        assert r.status_code == 200, (name, r.text)
        assert r.json()["name"] == name.strip() and r.json()["code"] == "beta_plant" and r.json()["project"] == "beta_plant"
    assert project_names(admin)["beta_plant"] == "Beta Plant"
    # libérer un nom le rend disponible
    assert admin.patch(f"{API}/site?project=alpha_plant", json={"name": "Alpha Renommée"}).status_code == 200
    assert admin.patch(f"{API}/site?project=beta_plant", json={"name": "Alpha Plant"}).status_code == 200
    # le projet par défaut peut se renommer avec son propre nom (casse différente) puis le retrouver
    assert admin.patch(f"{API}/site", json={"name": "USINE DÉMO (FICTIVE)"}).status_code == 200
    assert admin.patch(f"{API}/site", json={"name": "Usine démo (fictive)"}).status_code == 200


def test_patch_site_name_taken_leaves_description_untouched(admin, env):
    before = env[2].read_text(encoding="utf-8")
    make(admin, {"name": "Autre Usine"})
    r = admin.patch(f"{API}/site", json={"name": "autre usine", "description": "ne doit pas être écrite"})
    assert r.status_code == 409 and r.json()["code"] == "name_taken"
    assert env[2].read_text(encoding="utf-8") == before and admin.get(f"{API}/site/settings").json()["description"] is None


def test_a_yaml_with_the_old_name_dictionary_is_still_loaded(admin, env):
    """Compatibilité : un ancien `site.name: { en, fr, it }` se charge, seule la valeur `en` est gardée, `name_i18n` reste NULL."""
    cfg = read_config(ROOT / "config" / "usine_demo.yaml")
    cfg["site"]["name"] = {"en": "Demo plant (fictitious)", "fr": "Usine démo (fictive)", "it": "Stabilimento demo (fittizio)"}
    cfg["_sha256"] = "1" * 64
    try:
        with psycopg.connect(URL, autocommit=True) as conn:
            with conn.transaction():
                apply_config(conn, cfg)
            assert conn.execute("SELECT name, name_i18n FROM site").fetchone() == ("Demo plant (fictitious)", None)
        s = admin.get(f"{API}/site/settings").json()
        assert s["name"] == "Demo plant (fictitious)" and "names" not in s
        assert admin.get(f"{API}/site").json()["name"] == "Demo plant (fictitious)"
    finally:
        with psycopg.connect(URL, autocommit=True) as conn:
            with conn.transaction():
                apply_config(conn, read_config(ROOT / "config" / "usine_demo.yaml"))
                conn.execute("DELETE FROM config_load WHERE sha256 = %s", ("1" * 64,))
    assert admin.get(f"{API}/site/settings").json()["name"] == "Usine démo (fictive)"


def test_patch_site_needs_config_edit(manager, viewer):
    assert viewer.patch(f"{API}/site", json={"description": "x"}).status_code == 403
    assert manager.patch(f"{API}/site", json={"description": "Par un manager"}).status_code == 200
    assert manager.patch(f"{API}/site", json={"description": None}).status_code == 200


# ----------------------------------------------------------------------------- POST /projects : fuseau et devise
def test_create_project_with_time_zone_and_currency(admin, env):
    p = make(admin, {"name": "Usine Rome", "timezone": "Europe/Rome", "currency": "CHF"})
    s = admin.get(f"{API}/site/settings?project={p['code']}").json()
    assert (s["timezone"], s["currency"]) == ("Europe/Rome", "CHF")
    text = (env[1] / f"{p['code']}.yaml").read_text(encoding="utf-8")
    assert "timezone: Europe/Rome" in text and "currency: CHF" in text
    with psycopg.connect(URL, autocommit=True) as conn:
        with projects.use_schema(conn, "p_usine_rome"):
            assert "Europe/Rome" in conn.execute("SELECT pg_get_viewdef('measurement_daily'::regclass)").fetchone()[0]


def test_create_project_defaults_come_from_the_source_project(admin):
    make(admin, {"name": "Source Rome", "timezone": "Europe/Rome", "currency": "CHF"})
    make(admin, {"name": "Copie Rome", "copy_from": "source_rome", "copy_resources": True})
    make(admin, {"name": "Copie Rome Londres", "copy_from": "source_rome", "copy_resources": True, "timezone": "Europe/London"})
    make(admin, {"name": "Défauts"})
    got = {c: admin.get(f"{API}/site/settings?project={c}").json() for c in ("copie_rome", "copie_rome_londres", "defauts")}
    assert (got["copie_rome"]["timezone"], got["copie_rome"]["currency"]) == ("Europe/Rome", "CHF")
    assert (got["copie_rome_londres"]["timezone"], got["copie_rome_londres"]["currency"]) == ("Europe/London", "CHF")
    assert (got["defauts"]["timezone"], got["defauts"]["currency"]) == ("Europe/Brussels", "EUR")


@pytest.mark.parametrize("body", [{"timezone": "Mars/Olympus"}, {"timezone": "Europe"}, {"timezone": ""}, {"timezone": "../etc/passwd"},
                                  {"currency": "eur"}, {"currency": "EURO"}, {"currency": ""}, {"currency": "E1R"}])
def test_create_project_rejects_a_bad_time_zone_or_currency(admin, env, body):
    before = set(project_names(admin))
    r = admin.post(f"{API}/projects", json={"name": "Refusé", **body})
    assert r.status_code == 422, r.text
    assert set(project_names(admin)) == before and not (env[1] / "refuse.yaml").exists()
    with psycopg.connect(URL, autocommit=True) as conn:
        assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'p_refuse'").fetchone() is None


# ----------------------------------------------------------------------------- DELETE /projects/{code}
def test_delete_project_removes_schema_file_and_row(admin, env):
    p = make(admin, {"name": "À supprimer"})
    code = p["code"]
    admin.post(f"{API}/resources?project={code}", json={"code": "gaz", "name": "Gaz", "unit": "kWh", "category": "energy", "color": "#FF7043"})
    assert (env[1] / f"{code}.yaml").is_file()
    assert delete(admin, f"{API}/projects/{code}").status_code == 422                       # sans confirmation
    assert delete(admin, f"{API}/projects/{code}?confirm=autre").status_code == 422
    assert delete(admin, f"{API}/projects/{code}?confirm=").status_code == 422
    assert code in project_names(admin) and (env[1] / f"{code}.yaml").is_file()
    r = delete(admin, f"{API}/projects/{code}?confirm={code}")
    assert r.status_code == 204 and r.content == b""
    assert code not in project_names(admin) and not (env[1] / f"{code}.yaml").exists()
    with psycopg.connect(URL, autocommit=True) as conn:
        assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = %s", (f"p_{code}",)).fetchone() is None
        assert conn.execute("SELECT 1 FROM project WHERE code = %s", (code,)).fetchone() is None
    assert admin.get(f"{API}/site/settings?project={code}").status_code == 404
    assert delete(admin, f"{API}/projects/{code}?confirm={code}").status_code == 404           # déjà supprimé
    assert make(admin, {"name": "À supprimer"})["code"] == code                               # le code est de nouveau libre
    assert delete(admin, f"{API}/projects/{code}?confirm={code}").status_code == 204


def test_delete_works_when_the_file_is_already_gone(admin, env):
    code = make(admin, {"name": "Fichier perdu"})["code"]
    (env[1] / f"{code}.yaml").unlink()
    assert delete(admin, f"{API}/projects/{code}?confirm={code}").status_code == 204
    assert code not in project_names(admin)


def test_default_project_cannot_be_deleted(admin, env):
    for url in (f"{API}/projects/usine_demo?confirm=usine_demo", f"{API}/projects/usine_demo"):
        r = delete(admin, url)
        assert r.status_code in (409, 422), r.text
    r = delete(admin, f"{API}/projects/usine_demo?confirm=usine_demo")
    assert r.status_code == 409 and r.json()["code"] == "edit_conflict"
    assert delete(admin, f"{API}/projects/nope?confirm=nope").status_code == 404
    assert len(admin.get(f"{API}/resources").json()) == 13 and env[2].is_file()


def test_delete_needs_users_manage(manager, viewer, admin):
    code = make(admin, {"name": "Protégé"})["code"]
    for c in (manager, viewer):                                                            # le manager peut créer, pas supprimer
        r = delete(c, f"{API}/projects/{code}?confirm={code}")
        assert r.status_code == 403 and r.json()["code"] == "forbidden"
    assert code in project_names(admin)
    assert delete(admin, f"{API}/projects/{code}?confirm={code}").status_code == 204


def test_delete_never_touches_a_file_outside_the_projects_folder(admin, env):
    code = make(admin, {"name": "Hors dossier"})["code"]
    outside = env[1].parent / "outside.yaml"
    outside.write_text("x", encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("UPDATE project SET config_file = '../outside.yaml' WHERE code = %s", (code,))
    assert delete(admin, f"{API}/projects/{code}?confirm={code}").status_code == 204
    assert outside.is_file()


def test_without_authentication_everything_is_open_including_delete(env):
    app = create_app(URL, auth=AuthSettings(enabled=False), config_path=str(env[2]))
    with TestClient(app) as c:
        code = make(c, {"name": "Sans compte"})["code"]
        assert c.get(f"{API}/site/settings?project={code}").status_code == 200
        assert c.patch(f"{API}/site?project={code}", json={"description": "libre"}).status_code == 200
        assert delete(c, f"{API}/projects/{code}?confirm={code}").status_code == 204
        assert delete(c, f"{API}/projects/usine_demo?confirm=usine_demo").status_code == 409
