"""Journal d'audit (NOTES_N.md §7.2) sur une VRAIE base PostgreSQL de test (TEST_DATABASE_URL, base VIDÉE, nom en `_test`).

Couvre : la table en ajout seul, `audit.record`, les routes `GET /admin/audit` et `/admin/audit/facets` (filtres, curseur, permissions),
une entrée du bon code pour chaque route de configuration journalisée, aucune entrée quand la route échoue, la même transaction que le
changement, l'absence de secret, et le garde-fou de couverture (`AUDITED_ROUTES` / `NOT_AUDITED_ROUTES`).

ATTENTION : le journal est en ajout seul (déclencheur) : un nettoyage fait `TRUNCATE audit_log`, jamais `DELETE`.
Les tests de scénario partagent un état (un seul module, dans l'ordre du fichier) : `EXERCISED` se remplit au fil des appels et le test de
couverture final vérifie que chaque route journalisée a été appelée.
"""
import json
import re
import shutil

import psycopg
import psycopg.conninfo
import pytest
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import audit  # noqa: E402
from flowmon.api import routes_audit  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402
from flowmon.config import read_config  # noqa: E402
from flowmon.loader import apply_config, apply_migrations  # noqa: E402
from helpers import ROOT, URL, check_test_db, drop_project_schemas, login, needs_db, sql as execute, sql as rows  # noqa: E402

DEMO = ROOT / "config" / "usine_demo.yaml"
TABLES = ("audit_log alert_notification alert alert_rule site_hours site_closure flow_source_event flow_source_reading flow_source_value flow_source "
          "storage_delivery storage_gauge storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity "
          "zone price_series resource site config_load app_session app_user")
ADMIN = ("audit-admin@example.test", "audit-admin-password")
MANAGER = ("audit-manager@example.test", "audit-manager-password")
VIEWER = ("audit-viewer@example.test", "audit-viewer-password")
F4, F5 = "tableau_elec>formeuse:elec", "compresseur>premousseur:air"
SECRET = "s3cret-pw-9f2c"
API = "/api/v1"

# ============================================================================ garde-fou de couverture
# Routes d'ÉCRITURE journalisées : (méthode, chemin sans /api/v1) -> codes d'action qu'elles peuvent écrire.
AUDITED_ROUTES: dict[tuple[str, str], tuple[str, ...]] = {
    ("POST", "/resources"): ("config.resource_add",),
    ("PATCH", "/resources/{code}"): ("config.resource_edit",),
    ("POST", "/zones"): ("config.zone_add",),
    ("PATCH", "/zones/{code}"): ("config.zone_edit",),
    ("POST", "/entities"): ("config.entity_add",),
    ("PATCH", "/entities/{code}"): ("config.entity_edit",),
    ("POST", "/flows"): ("config.flow_add",),
    ("PATCH", "/flows/{code}"): ("config.flow_edit",),
    ("DELETE", "/resources/{code}"): ("config.resource_delete",),
    ("DELETE", "/zones/{code}"): ("config.zone_delete",),
    ("DELETE", "/entities/{code}"): ("config.entity_delete",),
    ("DELETE", "/flows/{code}"): ("config.flow_delete",),
    ("PUT", "/order"): ("config.order",),
    ("PATCH", "/site"): ("config.site_edit", "config.timezone_change"),
    ("PUT", "/site/schedule"): ("config.schedule_edit",),
    ("PUT", "/alerts/rules/{rule}"): ("config.alert_rule_edit",),
    ("POST", "/flows/{code}/sources"): ("config.source_add",),
    ("PUT", "/sources/{code}"): ("config.source_edit",),
    ("DELETE", "/sources/{code}"): ("config.source_delete",),
    ("PUT", "/flows/{code}/sources/order"): ("config.source_reorder",),
    ("POST", "/sources/{code}/readings"): ("config.reading_add",),
    ("DELETE", "/sources/{code}/readings/{reading_id}"): ("config.reading_delete",),
    ("PUT", "/sources/{code}/days/{day}"): ("config.source_day_set",),
    ("DELETE", "/sources/{code}/days/{day}"): ("config.source_day_delete",),
    ("POST", "/pricing/versions"): ("config.price_version_add",),
    ("PUT", "/pricing/versions/{version_id}"): ("config.price_version_edit",),
    ("DELETE", "/pricing/versions/{version_id}"): ("config.price_version_delete",),
    ("POST", "/pricing/series"): ("config.price_series_add",),
    ("PUT", "/pricing/series/{code}"): ("config.price_series_edit",),
    ("DELETE", "/pricing/series/{code}"): ("config.price_series_delete",),
    ("PUT", "/pricing/series/{code}/values"): ("config.price_values_edit",),
    ("POST", "/storage/{code}/deliveries"): ("config.delivery_add",),
    ("POST", "/storage/{code}/deliveries/{delivery_id}/price"): ("config.delivery_price",),
    ("DELETE", "/storage/{code}/deliveries/{delivery_id}"): ("config.delivery_delete",),
    ("POST", "/storage/{code}/gauges"): ("config.gauge_add",),
    ("DELETE", "/storage/{code}/gauges/{gauge_id}"): ("config.gauge_delete",),
    ("POST", "/storage/refills/{refill_id}/price"): ("config.refill_price",),
    ("POST", "/storage/refills/{refill_id}/dismiss"): ("config.refill_dismiss",),
    ("POST", "/projects"): ("config.project_create",),
    ("POST", "/projects/{code}/delete"): ("config.project_delete",),
    ("POST", "/alert-recipients"): ("config.alert_recipient_add",),
    ("PATCH", "/alert-recipients/{recipient_id}"): ("config.alert_recipient_edit",),
    ("DELETE", "/alert-recipients/{recipient_id}"): ("config.alert_recipient_remove",),
}

# Routes d'écriture volontairement NON journalisées, avec la raison (NOTES_N §7.2 : « NON journalisés »).
NOT_AUDITED_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/alerts/{alert_id}/ack"): "acquitter une alerte : déjà stocké sur l'alerte (ack_user, ack_at)",
    ("POST", "/alerts/{alert_id}/unack"): "annuler un acquittement : même raison que l'acquittement",
    ("POST", "/wiki/pages"): "documentation : l'historique de versions existe (wiki_translation.rev, updated_by)",
    ("PUT", "/wiki/pages/{page_id}/versions/{lang}"): "documentation : historique de versions",
    ("DELETE", "/wiki/pages/{page_id}/versions/{lang}"): "documentation : historique de versions",
    ("POST", "/wiki/pages/{page_id}/versions/{lang}/auto"): "documentation : traduction automatique, historique de versions",
    ("PUT", "/wiki/equipment/{code}"): "documentation : historique de versions",
    ("PUT", "/wiki/pages/{page_id}/move"): "documentation : déplacement dans l'arborescence",
    ("POST", "/ingest/readings"): "lectures de capteurs (jeton d'ingestion, sans compte) : chaque lecture porte son instant de réception ; trop fréquent pour le journal",
    ("POST", "/wiki/images"): "documentation : image (sha256 et auteur stockés)",
    ("DELETE", "/wiki/pages/{page_id}"): "documentation : suppression d'une page",
    ("PATCH", "/auth/me"): "langue et nom d'affichage de SON propre compte",
    ("POST", "/auth/logout"): "la déconnexion n'est pas journalisée (bruit)",
}

# Routes journalisées dont l'entrée est vérifiée dans d'autres fichiers de test (test_accounts_admin.py, test_data_corrections.py).
# Le test de couverture exige qu'elles existent et que leurs codes soient dans le catalogue.
AUDITED_IN_OTHER_TESTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("POST", "/auth/register"): ("account.register",),
    ("POST", "/auth/login"): ("auth.login", "auth.login_failed", "auth.login_blocked"),
    ("POST", "/auth/change-password"): ("auth.password_change",),
    ("POST", "/admin/users"): ("account.create",),
    ("PATCH", "/admin/users/{user_id}"): ("account.edit", "account.role_change", "account.disable", "account.enable", "account.approve"),
    ("DELETE", "/admin/users/{user_id}"): ("account.delete",),
    ("POST", "/admin/users/{user_id}/approve"): ("account.approve",),
    ("POST", "/admin/users/{user_id}/reject"): ("account.reject",),
    ("POST", "/admin/users/{user_id}/reset-password"): ("account.reset_password",),
    ("DELETE", "/admin/users/{user_id}/sessions"): ("account.session_revoke",),
    ("DELETE", "/admin/users/{user_id}/sessions/{session_id}"): ("account.session_revoke",),
    ("POST", "/data/corrections"): ("data.correct",),
    ("POST", "/data/corrections/{correction_id}/restore"): ("data.restore",),
    ("POST", "/ingest/tokens"): ("config.ingest_token_create",),                       # test_ingest_api.py
    ("POST", "/sensors"): ("config.sensor_add", "config.source_add"),                 # test_admin_sensors.py (capteur d'un flux : journal de sa source)
    ("PUT", "/sensors/{code}"): ("config.sensor_edit", "config.source_edit"),         # test_admin_sensors.py
    ("DELETE", "/sensors/{code}"): ("config.sensor_delete", "config.source_delete"),  # test_admin_sensors.py
    ("DELETE", "/ingest/tokens/{token_id}"): ("config.ingest_token_revoke",),
}
NOT_AUDITED_ROUTES.update({
    ("POST", "/auth/logout"): "déconnexion : bruit, non journalisée (décision NOTES_N §7.2)",
    ("PATCH", "/auth/me"): "réglage de SON propre profil (langue, nom d'affichage)",
})


def _write_routes(app) -> set[tuple[str, str]]:
    """(méthode, chemin sans /api/v1) de toute route d'écriture, lus dans le schéma OpenAPI (FastAPI range les routeurs inclus dans des
    objets paresseux : `app.routes` ne les déplie pas)."""
    app.openapi_schema = None                                                  # le schéma mis en cache ignorerait un routeur inclus depuis
    found = set()
    for path, methods in app.openapi()["paths"].items():
        if path.startswith(API + "/"):
            found |= {(m.upper(), path[len(API):]) for m in methods if m.upper() in ("POST", "PUT", "PATCH", "DELETE")}
    return found


# ============================================================================ outils
def last_id() -> int:
    return rows("SELECT COALESCE(max(audit_id), 0) AS n FROM audit_log")[0]["n"]


def since(mark: int) -> list[dict]:
    return rows("SELECT * FROM audit_log WHERE audit_id > %s ORDER BY audit_id", (mark,))


def register_audit_router(app):
    """`app.py` enregistre le routeur à l'intégration ; en attendant (ou après), on s'assure qu'il l'est une fois."""
    if not any(getattr(r, "original_router", None) is routes_audit.router for r in app.router.routes):
        app.include_router(routes_audit.router, prefix=API)
    return app


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    check_test_db()
    folder = tmp_path_factory.mktemp("audit")
    path = folder / "usine.yaml"
    shutil.copy(DEMO, path)
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        drop_project_schemas(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        for who, role in ((ADMIN, "admin"), (MANAGER, "manager"), (VIEWER, "viewer")):
            create_user(conn, email=who[0], password=who[1], display_name=role.capitalize(), role=role, status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
    app = register_audit_router(create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path), projects_dir=str(folder / "projects")))
    yield {"app": app, "path": path, "folder": folder}
    with psycopg.connect(URL, autocommit=True) as conn:
        drop_project_schemas(conn)
        conn.execute("DELETE FROM project WHERE NOT is_default")


def client_for(env, who):
    c = TestClient(env["app"])
    c.__enter__()
    login(c, who)
    return c


@pytest.fixture(scope="module")
def admin(env):
    c = client_for(env, ADMIN)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def manager(env):
    c = client_for(env, MANAGER)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def viewer(env):
    c = client_for(env, VIEWER)
    yield c
    c.__exit__(None, None, None)


@pytest.fixture(scope="module")
def default_project(env, admin):
    admin.get(f"{API}/projects")                                          # enregistre le projet par défaut
    return rows("SELECT code FROM public.project WHERE is_default")[0]["code"]


EXERCISED: set[tuple[str, str]] = set()


def send(client, method, url, body=None):
    """Une écriture sans corps (DELETE...) doit quand même annoncer `Content-Type: application/json` (protection CSRF de l'API : 415 sinon)."""
    return client.request(method, API + url, json=body, headers={"Content-Type": "application/json"} if body is None else None)


def act(client, method, template, url, body, status, action, *, project, target=None):
    """Appelle la route, exige exactement UNE nouvelle entrée du code `action` pour le projet `project` ; la rend."""
    mark = last_id()
    r = send(client, method, url, body)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:300]}"
    new = since(mark)
    assert [e["action"] for e in new] == [action], f"{method} {url} : entrées {[e['action'] for e in new]}"
    entry = new[0]
    assert entry["project_code"] == project and entry["category"] == action.split(".")[0] and entry["source"] == "api"
    assert entry["actor_email"] == ADMIN[0] and entry["actor_name"] == "Admin" and entry["actor_id"] is not None and entry["ip"]
    if target is not None:
        assert (entry["target_type"], entry["target_code"]) == target, entry
    EXERCISED.add((method, template))
    return entry


def refuses(client, method, url, body, status):
    """Écriture refusée (422, 403, 404, 409) : AUCUNE entrée."""
    mark = last_id()
    r = send(client, method, url, body)
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:300]}"
    assert since(mark) == [], f"{method} {url} a laissé une entrée malgré le refus"


# ============================================================================ schéma
def test_migration_019_and_the_global_block_of_schema_sql_are_identical():
    migration = (ROOT / "db" / "migrations" / "019_audit_log.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    body = migration.split("\n\n", 1)[1].strip()
    assert body in schema
    block = re.search(r"-- \[\[GLOBAL:BEGIN\]\].*?-- \[\[GLOBAL:END\]\]", schema, re.S).group(0)
    assert body in block and block.rstrip().endswith(body + "\n-- [[GLOBAL:END]]")          # à la FIN du bloc commun
    assert "\r" not in migration
    from flowmon import projects
    assert "019_audit_log.sql" in projects.GLOBAL_MIGRATIONS and "019_audit_log.sql" not in projects.project_migrations()


def test_the_catalogue_is_complete_and_categories_follow_the_prefix():
    assert len(audit.ACTIONS) == 68 and all(code.split(".")[0] == cat for code, cat in audit.ACTIONS.items())
    assert set(audit.ACTIONS.values()) == {"auth", "account", "config", "data"}
    for code in ("auth.login", "auth.login_failed", "auth.login_blocked", "auth.password_change", "account.register", "account.session_revoke",
                 "account.alert_settings", "config.resource_add", "config.order", "config.price_values_edit", "config.refill_dismiss",
                 "config.project_delete", "data.correct", "data.restore", "data.purge_simulated"):
        assert code in audit.ACTIONS, code


@needs_db
def test_the_table_is_append_only_but_truncate_works(env):
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        apply_migrations(conn)                                                # idempotente : rejouée deux fois sans erreur
        conn.execute("INSERT INTO audit_log (category, action) VALUES ('config', 'config.order')")
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute("UPDATE audit_log SET action = 'config.zone_add'")
        with pytest.raises(psycopg.errors.RestrictViolation):
            conn.execute("DELETE FROM audit_log")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO audit_log (category, action) VALUES ('autre', 'x')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO audit_log (category, action, source) VALUES ('auth', 'auth.login', 'web')")
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] >= 1             # rien n'a été modifié ni supprimé
        conn.execute("TRUNCATE audit_log")                                                    # le nettoyage des tests
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == 0
        fks = conn.execute("""SELECT count(*) FROM pg_constraint WHERE conrelid = 'audit_log'::regclass AND contype = 'f'""").fetchone()[0]
        assert fks == 0                                                                       # ni sur actor_id ni sur project_code


@needs_db
def test_deleting_the_actor_account_leaves_the_journal_untouched(env):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        user = create_user(conn, email="ephemere@example.test", password="ephemere-pw-1", display_name="Éphémère", role="viewer", status="active")
        audit.record(conn, user, "config.order", project="p", details={"kind": "zones"})
        conn.execute("DELETE FROM app_user WHERE id = %s", (user["id"],))                     # ne doit pas échouer (pas de clé étrangère)
        row = conn.execute("SELECT actor_id, actor_email, actor_name FROM audit_log WHERE actor_id = %s", (user["id"],)).fetchone()
        assert row == {"actor_id": user["id"], "actor_email": "ephemere@example.test", "actor_name": "Éphémère"}      # les copies survivent


# ============================================================================ audit.record
@needs_db
def test_record_derives_the_category_copies_the_actor_and_stores_the_target(env):
    mark = last_id()
    with psycopg.connect(URL, autocommit=True) as conn:
        audit.record(conn, {"id": 7, "email": "a@x.test", "display_name": "Alice"}, "config.zone_edit", project="usine",
                     target=("zone", "z1", "Zone un"), details={"changes": {"name": ["A", "B"]}})
        audit.record(conn, None, "auth.login_failed", source="cli")
        audit.record(conn, None, "account.create", target=("user", "3", None))
    a, b, c = since(mark)
    assert (a["category"], a["actor_id"], a["actor_email"], a["actor_name"], a["project_code"], a["source"]) == ("config", 7, "a@x.test", "Alice", "usine", "api")
    assert (a["target_type"], a["target_code"], a["target_label"], a["details"]) == ("zone", "z1", "Zone un", {"changes": {"name": ["A", "B"]}})
    assert (b["category"], b["actor_id"], b["actor_email"], b["source"], b["ip"], b["details"]) == ("auth", None, None, "cli", None, {})
    assert (c["category"], c["project_code"], c["target_label"]) == ("account", None, None)


@needs_db
def test_record_refuses_an_unknown_action_a_unknown_source_and_anything_that_looks_like_a_secret(env):
    mark = last_id()
    with psycopg.connect(URL, autocommit=True) as conn:
        with pytest.raises(ValueError):
            audit.record(conn, None, "config.inventee")
        with pytest.raises(ValueError):
            audit.record(conn, None, "config.order", source="web")
        for key in ("password", "new_password", "token_value", "password_hash", "smtp_pass", "client_secret", "api_key", "Token"):
            with pytest.raises(ValueError):
                audit.record(conn, None, "account.edit", details={"changes": {key: ["a", "b"]}})
        with pytest.raises(ValueError):
            audit.record(conn, None, "account.edit", details={"nested": [{"deep": {"secret": 1}}]})
    assert since(mark) == []


def test_diff_keeps_only_changed_whitelisted_fields_and_json_safe_values():
    import datetime as dt
    import decimal
    before = {"name": "A", "unit": "kWh", "price": decimal.Decimal("1.5"), "since": dt.date(2026, 1, 1), "secret": "x", "same": 1}
    after = {"name": "B", "unit": "kWh", "price": decimal.Decimal("2"), "since": dt.date(2026, 1, 1), "secret": "y", "same": 1}
    assert audit.diff(before, after, ("name", "unit", "price", "since", "same")) == {"name": ["A", "B"], "price": [1.5, 2.0]}
    assert audit.diff(before, None, ("name", "since")) == {"name": ["A", None], "since": ["2026-01-01", None]}
    assert audit.added({"name": "A", "icon": None, "desc": ""}, ("name", "icon", "desc")) == {"name": [None, "A"]}
    assert audit.diff({"d": "x" * 500}, {"d": "y"}, ("d",))["d"][0] == "x" * 300 + "…"
    assert audit.label_of({"en": "Gas", "fr": "Gaz"}) == "Gaz" and audit.label_of("Gaz") == "Gaz" and audit.label_of(None) is None


# ============================================================================ permissions
@needs_db
def test_reading_the_journal_needs_audit_read(env, admin, manager, viewer):
    for path in ("/admin/audit", "/admin/audit/facets"):
        anonymous = TestClient(env["app"])
        r = anonymous.get(API + path)
        assert (r.status_code, r.json()["code"]) == (401, "not_authenticated")
        for who in (viewer, manager):                                         # le responsable gère la configuration mais ne lit pas le journal
            r = who.get(API + path)
            assert (r.status_code, r.json()["code"]) == (403, "forbidden")
        assert admin.get(API + path).status_code == 200
    r = viewer.get(f"{API}/admin/audit?project=none")                          # `project` est un filtre : jamais un 404 « projet inconnu »
    assert r.status_code == 403


@needs_db
def test_without_authentication_the_journal_is_closed_but_changes_are_still_recorded(env):
    app = register_audit_router(create_app(URL, auth=AuthSettings(enabled=False), config_path=str(env["path"]), projects_dir=str(env["folder"] / "projects")))
    with TestClient(app) as c:
        r = c.get(API + "/admin/audit")
        assert (r.status_code, r.json()["code"]) == (403, "auth_disabled")
        mark = last_id()
        assert c.post(API + "/zones", json={"code": "zone_sans_compte", "name": "Sans compte"}).status_code == 201
        (entry,) = since(mark)
        assert entry["action"] == "config.zone_add" and entry["actor_id"] is None and entry["actor_email"] is None
        assert c.patch(API + "/zones/zone_sans_compte", json={"name": "Sans compte 2"}).status_code == 200
        assert since(mark)[-1]["action"] == "config.zone_edit"


# ============================================================================ une entrée par route journalisée
@needs_db
def test_resource_zone_entity_and_flow_edits(env, admin, viewer, default_project):
    P = default_project
    gas = {"code": "gaz", "name": {"en": "Natural gas", "fr": "Gaz naturel"}, "unit": "kWh", "category": "energy", "color": "#FF7043", "icon": "flame"}
    e = act(admin, "POST", "/resources", "/resources", gas, 201, "config.resource_add", project=P, target=("resource", "gaz"))
    assert e["target_label"] == "Gaz naturel" and e["details"]["changes"]["unit"] == [None, "kWh"] and e["details"]["changes"]["color"] == [None, "#FF7043"]
    e = act(admin, "PATCH", "/resources/{code}", "/resources/gaz", {**{k: v for k, v in gas.items() if k != "code"}, "unit": "MWh", "color": "#112233"}, 200,
            "config.resource_edit", project=P, target=("resource", "gaz"))
    assert e["details"] == {"changes": {"unit": ["kWh", "MWh"], "color": ["#FF7043", "#112233"]}}                      # champs MODIFIÉS seulement
    refuses(admin, "PATCH", "/resources/gaz", {"name": {"en": "Natural gas", "fr": "Gaz naturel"}, "unit": "MWh", "category": "energy", "color": "#112233",
                                                "icon": "flame"}, 200)                                                  # rien ne change : rien à journaliser
    refuses(admin, "POST", "/resources", {**gas, "color": "rouge"}, 422)
    refuses(admin, "POST", "/resources", gas, 409)                                                                      # code déjà pris
    refuses(admin, "PATCH", "/resources/inconnue", {"name": "x", "unit": "x", "category": "energy", "color": "#000000"}, 404)
    refuses(viewer, "POST", "/resources", {**gas, "code": "gaz2"}, 403)

    e = act(admin, "POST", "/zones", "/zones", {"code": "recyclage", "name": "Recyclage", "parent": "usine"}, 201, "config.zone_add", project=P, target=("zone", "recyclage"))
    assert e["details"]["changes"]["parent"] == [None, "usine"]
    e = act(admin, "PATCH", "/zones/{code}", "/zones/recyclage", {"name": "Recyclage interne", "parent": "production"}, 200, "config.zone_edit", project=P)
    assert e["details"]["changes"] == {"name": ["Recyclage", "Recyclage interne"], "parent": ["usine", "production"]}
    refuses(admin, "POST", "/zones", {"code": "z_mauvaise", "name": "X", "boundary": "ailleurs"}, 422)

    e = act(admin, "POST", "/entities", "/entities", {"code": "broyeur", "name": {"en": "Shredder", "fr": "Broyeur"}, "zone": "recyclage", "icon": "recycle",
            "flows": [{"direction": "in", "resource": "elec", "other": "tableau_elec", "max": 15},
                      {"direction": "out", "resource": "chaleur", "other": "pertes_chaleur", "loss": True}]}, 201,
            "config.entity_add", project=P, target=("entity", "broyeur"))
    assert e["details"]["changes"]["zone"] == [None, "recyclage"] and len(e["details"]["flows_added"]) == 2
    flows = [{"code": f} for f in e["details"]["flows_added"] if f.endswith(":elec")]
    e = act(admin, "PATCH", "/entities/{code}", "/entities/broyeur", {"name": {"en": "Shredder", "fr": "Broyeur de rebuts"}, "zone": "recyclage", "flows": flows}, 200,
            "config.entity_edit", project=P, target=("entity", "broyeur"))
    assert e["details"]["changes"]["name"] == [{"en": "Shredder", "fr": "Broyeur"}, {"en": "Shredder", "fr": "Broyeur de rebuts"}]
    assert len(e["details"]["flows_removed"]) == 1

    body = {"from_entity": "compresseur", "to_entity": "broyeur", "resource": "air", "usage": "consumption", "max": 3}
    e = act(admin, "POST", "/flows", "/flows", body, 201, "config.flow_add", project=P, target=("flow", "compresseur>broyeur:air"))
    assert e["details"]["changes"]["max"] == [None, 3] and e["details"]["changes"]["from"] == [None, "compresseur"]
    e = act(admin, "PATCH", "/flows/{code}", "/flows/compresseur>broyeur:air", {"max": 5}, 200, "config.flow_edit", project=P, target=("flow", "compresseur>broyeur:air"))
    assert e["details"]["changes"] == {"max": [3, 5]}
    refuses(admin, "PATCH", "/flows/compresseur>broyeur:air", {"max": -1}, 422)
    refuses(admin, "POST", "/flows", body, 409)

    editable = admin.get(f"{API}/config/editable").json()
    energy = [r["code"] for r in editable["resources"] if r.get("category") == "energy"]
    e = act(admin, "PUT", "/order", "/order", {"kind": "resources", "parent": "energy", "codes": list(reversed(energy))}, 200, "config.order", project=P)
    assert e["details"]["kind"] == "resources" and e["details"]["codes"] == list(reversed(energy))
    refuses(admin, "PUT", "/order", {"kind": "groups", "codes": ["inconnu"]}, 422)

    refuses(admin, "DELETE", "/zones/recyclage", None, 409)                                                             # le broyeur y est encore
    refuses(viewer, "DELETE", "/flows/compresseur>broyeur:air", None, 403)
    act(admin, "DELETE", "/flows/{code}", "/flows/compresseur>broyeur:air", None, 200, "config.flow_delete", project=P, target=("flow", "compresseur>broyeur:air"))
    e = act(admin, "DELETE", "/entities/{code}", "/entities/broyeur", None, 200, "config.entity_delete", project=P, target=("entity", "broyeur"))
    assert e["target_label"] == "Broyeur de rebuts" and e["details"] == {"flows_removed": ["tableau_elec>broyeur:elec"]}
    act(admin, "DELETE", "/zones/{code}", "/zones/recyclage", None, 200, "config.zone_delete", project=P, target=("zone", "recyclage"))
    act(admin, "DELETE", "/resources/{code}", "/resources/gaz", None, 200, "config.resource_delete", project=P, target=("resource", "gaz"))


@needs_db
def test_site_schedule_and_alert_rule(env, admin, default_project):
    P = default_project
    e = act(admin, "PATCH", "/site", "/site", {"name": "Usine démo (audit)", "description": "Texte de test"}, 200, "config.site_edit", project=P, target=("site", P))
    assert e["details"]["changes"]["description"] == [None, "Texte de test"] and e["details"]["changes"]["name"][1] == "Usine démo (audit)"
    refuses(admin, "PATCH", "/site", {"name": ""}, 422)
    week = {str(d): [["06:00", "22:00"]] for d in range(1, 6)} | {"6": [], "7": []}
    e = act(admin, "PUT", "/site/schedule", "/site/schedule", {"weekly": week, "closures": [{"from": "2026-12-24", "to": "2027-01-02", "label": "Fêtes", "kind": "closed"}]},
            200, "config.schedule_edit", project=P)
    assert set(e["details"]["changes"]) == {"weekly", "closures"} and e["details"]["changes"]["closures"][1][0]["label"] == "Fêtes"
    refuses(admin, "PUT", "/site/schedule", {"weekly": {"9": [["25:00", "26:00"]]}}, 422)
    e = act(admin, "PUT", "/alerts/rules/{rule}", "/alerts/rules/no_data", {"enabled": False, "params": {"hours": 6}}, 200, "config.alert_rule_edit", project=P,
            target=("alert_rule", "no_data"))
    assert e["details"]["changes"] == {"enabled": [True, False], "params.hours": [3, 6]}
    refuses(admin, "PUT", "/alerts/rules/no_data", {"params": {"hours": 9999}}, 422)
    refuses(admin, "PUT", "/alerts/rules/inconnue", {"enabled": True}, 404)


@needs_db
def test_sources_and_readings(env, admin, viewer, default_project):
    P = default_project
    e = act(admin, "POST", "/flows/{code}/sources", f"/flows/{F5}/sources", {"code": "est_air_fixe", "kind": "estimate", "method": "fixed_rate", "name": "Air fixe",
            "params": {"quantity_per_hour": 6}}, 201, "config.source_add", project=P, target=("source", "est_air_fixe"))
    assert e["details"]["flow"] == F5 and e["details"]["changes"]["method"] == [None, "fixed_rate"] and e["details"]["changes"]["params"] == [None, {"quantity_per_hour": 6}]
    e = act(admin, "PUT", "/sources/{code}", "/sources/est_air_fixe", {"params": {"quantity_per_hour": 8}, "stale_after_hours": 5}, 200, "config.source_edit", project=P)
    assert e["details"]["changes"]["params"] == [{"quantity_per_hour": 6}, {"quantity_per_hour": 8}] and e["details"]["changes"]["stale_after_hours"] == [3, 5]
    refuses(admin, "PUT", "/sources/est_air_fixe", {"name": "Air fixe"}, 200)                                   # rien ne change
    refuses(admin, "PUT", "/sources/est_air_fixe", {"status": "dormant"}, 422)
    refuses(viewer, "PUT", "/sources/est_air_fixe", {"name": "x"}, 403)
    # un capteur : l'adresse et les identifiants de connexion n'entrent JAMAIS dans le journal
    e = act(admin, "POST", "/flows/{code}/sources", f"/flows/{F5}/sources", {"code": "cpt_air", "kind": "sensor", "sensor": {
            "protocol": "mqtt", "model": "Débitmètre", "connection": {"host": "10.9.9.9", "username": "bob", "password": SECRET}}}, 201, "config.source_add", project=P)
    blob = json.dumps(e["details"]).lower()
    assert SECRET not in blob and "10.9.9.9" not in blob and "password" not in blob and "connection" not in blob
    assert e["details"]["changes"]["sensor_protocol"] == [None, "mqtt"] and e["details"]["changes"]["sensor_model"] == [None, "Débitmètre"]
    live = rows("""SELECT s.code, s.status FROM flow_source s JOIN flow f USING (flow_id) WHERE f.code = %s AND s.status <> 'retired'
                   ORDER BY s.priority, s.source_id""", (F5,))
    previous = [r["code"] for r in live]
    wanted = [r["code"] for r in reversed(live) if r["status"] in ("active", "planned")]
    final = wanted + [c for c in previous if c not in wanted]
    assert len(wanted) >= 3 and wanted != previous
    e = act(admin, "PUT", "/flows/{code}/sources/order", f"/flows/{F5}/sources/order", {"codes": wanted}, 200, "config.source_reorder", project=P, target=("flow", F5))
    assert e["details"]["changes"] == {"order": [previous, final]}
    refuses(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": wanted}, 200)                                  # même ordre : rien ne change, rien à journaliser
    refuses(admin, "PUT", f"/flows/{F5}/sources/order", {"codes": ["cpt_air"]}, 422)                            # les autres sources actives manquent
    e = act(admin, "DELETE", "/sources/{code}", "/sources/cpt_air", None, 204, "config.source_delete", project=P, target=("source", "cpt_air"))
    assert e["details"]["changes"] == {"status": ["active", "retired"]} and e["details"]["kind"] == "sensor"
    act(admin, "POST", "/flows/{code}/sources", f"/flows/{F4}/sources", {"code": "rel_formeuse", "kind": "manual", "params": {"distribute": "flat"}}, 201, "config.source_add", project=P)
    e = act(admin, "POST", "/sources/{code}/readings", "/sources/rel_formeuse/readings", {"ts": "2026-10-05T08:00", "index_value": 1000.5}, 201, "config.reading_add",
            project=P, target=("source", "rel_formeuse"))
    reading_id = e["details"]["reading_id"]
    assert e["details"]["index_value"] == 1000.5 and e["details"]["flow"] == F4
    refuses(admin, "POST", "/sources/rel_formeuse/readings", {"ts": "2026-10-05T08:00", "index_value": 5}, 422)      # déjà un relevé à cet instant
    refuses(admin, "POST", "/sources/rel_formeuse/readings", {"ts": "2026-10-09", "index_value": -1}, 422)
    e = act(admin, "DELETE", "/sources/{code}/readings/{reading_id}", f"/sources/rel_formeuse/readings/{reading_id}", None, 204, "config.reading_delete", project=P)
    assert e["details"]["reading_id"] == reading_id and e["details"]["index_value"] == 1000.5
    refuses(admin, "DELETE", f"/sources/rel_formeuse/readings/{reading_id}", None, 404)
    # valeur estimée du jour (NOTES_O.md §13.1) : une source manuelle `entry: day`
    act(admin, "POST", "/flows/{code}/sources", f"/flows/{F5}/sources", {"code": "jour_air", "kind": "manual", "params": {"entry": "day"}}, 201, "config.source_add", project=P)
    e = act(admin, "PUT", "/sources/{code}/days/{day}", "/sources/jour_air/days/2026-10-05", {"quantity": 240}, 200, "config.source_day_set", project=P, target=("source", "jour_air"))
    assert e["details"] == {"flow": F5, "day": "2026-10-05", "changes": {"quantity": [None, 240.0]}}
    refuses(admin, "PUT", "/sources/jour_air/days/2026-10-05", {"quantity": 240}, 200)                           # même quantité : rien ne change
    refuses(admin, "PUT", "/sources/jour_air/days/2026-10-05", {"quantity": -1}, 422)
    refuses(admin, "PUT", "/sources/jour_air/days/2099-01-01", {"quantity": 1}, 422)                              # jour futur
    refuses(viewer, "PUT", "/sources/jour_air/days/2026-10-06", {"quantity": 1}, 403)
    e = act(admin, "DELETE", "/sources/{code}/days/{day}", "/sources/jour_air/days/2026-10-05", None, 204, "config.source_day_delete", project=P, target=("source", "jour_air"))
    assert e["details"]["changes"] == {"quantity": [240.0, None]}
    refuses(admin, "DELETE", "/sources/jour_air/days/2026-10-05", None, 404)


@needs_db
def test_prices_and_series(env, admin, viewer, default_project):
    P = default_project
    base = {"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 2.0, "label": "Nouveau contrat"}
    e = act(admin, "POST", "/pricing/versions", "/pricing/versions", base, 201, "config.price_version_add", project=P)
    version = int(e["target_code"])
    assert e["target_type"] == "price_version" and e["target_label"] == "Nouveau contrat" and e["details"]["resource"] == "polystyrene"
    assert e["details"]["changes"]["rhythm"] == [None, "fixed"] and e["details"]["changes"]["periods"][1][0]["unit_price"] == 2.0
    e = act(admin, "PUT", "/pricing/versions/{version_id}", f"/pricing/versions/{version}", {**{k: v for k, v in base.items() if k != "resource"}, "unit_price": 2.3},
            200, "config.price_version_edit", project=P, target=("price_version", str(version)))
    assert list(e["details"]["changes"]) == ["periods"]                                                         # seul le prix a changé
    assert e["details"]["changes"]["periods"][0][0]["unit_price"] == 2.0 and e["details"]["changes"]["periods"][1][0]["unit_price"] == 2.3
    refuses(admin, "POST", "/pricing/versions", {**base, "unit_price": -1}, 422)
    refuses(admin, "POST", "/pricing/versions", {**base, "resource": "zzz"}, 404)
    refuses(admin, "PUT", "/pricing/versions/999999", {"rhythm": "fixed", "valid_from": "2026-10-01", "unit_price": 1}, 404)
    refuses(viewer, "POST", "/pricing/versions", base, 403)
    e = act(admin, "DELETE", "/pricing/versions/{version_id}", f"/pricing/versions/{version}", None, 204, "config.price_version_delete", project=P)
    assert e["details"]["changes"]["rhythm"] == ["fixed", None]
    refuses(admin, "DELETE", f"/pricing/versions/{version}", None, 404)

    e = act(admin, "POST", "/pricing/series", "/pricing/series", {"name": "Indice gaz mensuel", "resource": "elec", "description": "test"}, 201, "config.price_series_add", project=P)
    code = e["target_code"]
    assert e["target_label"] == "Indice gaz mensuel" and e["details"]["changes"] == {"name": [None, "Indice gaz mensuel"], "description": [None, "test"]}
    e = act(admin, "PUT", "/pricing/series/{code}", f"/pricing/series/{code}", {"name": "Indice gaz trimestriel"}, 200, "config.price_series_edit", project=P, target=("price_series", code))
    assert e["details"]["changes"] == {"name": ["Indice gaz mensuel", "Indice gaz trimestriel"]}
    values = {"granularity": "day", "values": [{"t": "2026-10-19", "price": 0.1}, {"t": "2026-10-20", "price": 0.3}]}
    e = act(admin, "PUT", "/pricing/series/{code}/values", f"/pricing/series/{code}/values", values, 200, "config.price_values_edit", project=P, target=("price_series", code))
    assert e["details"]["count"] == 2 and e["details"]["granularity"] == "day" and e["details"]["values"][0] == {"t": "2026-10-19", "price": 0.1}
    refuses(admin, "PUT", f"/pricing/series/{code}/values", {"granularity": "mois", "values": [{"t": "2026-10-19", "price": 1}]}, 422)
    refuses(admin, "PUT", "/pricing/series/spot_be", {"name": "x"}, 409)                                          # série du fichier d'usine
    e = act(admin, "DELETE", "/pricing/series/{code}", f"/pricing/series/{code}", None, 204, "config.price_series_delete", project=P)
    assert e["details"]["changes"]["name"] == ["Indice gaz trimestriel", None]


@needs_db
def test_deliveries_gauges_and_refills(env, admin, viewer, default_project):
    P = default_project
    e = act(admin, "POST", "/storage/{code}/deliveries", "/storage/stock_sel/deliveries", {"t": "2026-09-02T08:00", "quantity": 500}, 201, "config.delivery_add", project=P)
    delivery = int(e["target_code"])
    assert (e["target_type"], e["target_label"]) == ("delivery", "stock_sel") and e["details"]["quantity"] == 500 and e["details"]["unit_price"] is None
    e = act(admin, "POST", "/storage/{code}/deliveries/{delivery_id}/price", f"/storage/stock_sel/deliveries/{delivery}/price", {"unit_price": 0.25}, 200,
            "config.delivery_price", project=P, target=("delivery", str(delivery)))
    assert e["details"]["changes"] == {"unit_price": [None, 0.25]}
    refuses(admin, "POST", f"/storage/stock_sel/deliveries/{delivery}/price", {"unit_price": -1}, 422)
    refuses(admin, "POST", "/storage/stock_sel/deliveries", {"t": "2999-01-01T08:00", "quantity": 5}, 422)             # dans le futur
    refuses(admin, "POST", "/storage/stock_sel/deliveries", {"t": "2026-09-02T08:00", "quantity": 5}, 409)             # déjà une livraison à cet instant
    refuses(viewer, "POST", "/storage/stock_sel/deliveries", {"t": "2026-09-03T08:00", "quantity": 5}, 403)
    e = act(admin, "DELETE", "/storage/{code}/deliveries/{delivery_id}", f"/storage/stock_sel/deliveries/{delivery}", None, 204, "config.delivery_delete", project=P)
    assert e["details"]["unit_price"] == 0.25
    refuses(admin, "DELETE", f"/storage/stock_sel/deliveries/{delivery}", None, 404)

    e = act(admin, "POST", "/storage/{code}/gauges", "/storage/stock_sel/gauges", {"t": "2026-09-03T08:00", "level": 300}, 201, "config.gauge_add", project=P)
    gauge = int(e["target_code"])
    assert e["details"]["level"] == 300 and e["details"]["entity"] == "stock_sel"
    refuses(admin, "POST", "/storage/stock_sel/gauges", {"t": "2026-09-03T09:00", "level": -5}, 422)
    e = act(admin, "DELETE", "/storage/{code}/gauges/{gauge_id}", f"/storage/stock_sel/gauges/{gauge}", None, 204, "config.gauge_delete", project=P)
    assert e["details"]["level"] == 300

    ids = [rows("""INSERT INTO storage_refill (entity_code, resource_code, ts, quantity, hours, level_before, level_after)
                   VALUES ('citerne_mazout', 'mazout', %s, 1000, 1, 100, 1100) RETURNING refill_id""", (f"2026-09-0{n}T08:00+02",))[0]["refill_id"] for n in (1, 2)]
    e = act(admin, "POST", "/storage/refills/{refill_id}/price", f"/storage/refills/{ids[0]}/price", {"unit_price": 0.9}, 200, "config.refill_price", project=P,
            target=("refill", str(ids[0])))
    assert e["details"]["changes"] == {"unit_price": [None, 0.9]} and e["details"]["entity"] == "citerne_mazout"
    e = act(admin, "POST", "/storage/refills/{refill_id}/price", f"/storage/refills/{ids[0]}/price", {"total_price": 1000}, 200, "config.refill_price", project=P)
    assert e["details"]["changes"] == {"unit_price": [0.9, 1.0]}                                                  # corriger un prix : ancien et nouveau
    refuses(admin, "POST", f"/storage/refills/{ids[0]}/price", {"unit_price": 1, "total_price": 2}, 422)
    refuses(admin, "POST", "/storage/refills/999999/price", {"unit_price": 1}, 404)
    e = act(admin, "POST", "/storage/refills/{refill_id}/dismiss", f"/storage/refills/{ids[1]}/dismiss", None, 200, "config.refill_dismiss", project=P,
            target=("refill", str(ids[1])))
    assert e["details"]["changes"] == {"status": ["pending", "dismissed"]}


@needs_db
def test_alert_recipients(env, admin, default_project):
    P = default_project
    rows("DELETE FROM alert_recipient WHERE project = %s", (P,))
    other = rows("SELECT id FROM app_user WHERE email = %s", (VIEWER[0],))[0]["id"]
    e = act(admin, "POST", "/alert-recipients", "/alert-recipients", {"user_id": other, "min_severity": "critical"}, 201, "config.alert_recipient_add", project=P)
    assert e["target_type"] == "alert_recipient" and e["target_label"] == "Viewer" and e["details"] == {"kind": "account", "min_severity": "critical"}
    rid = rows("SELECT recipient_id FROM alert_recipient WHERE project = %s", (P,))[0]["recipient_id"]
    e = act(admin, "PATCH", "/alert-recipients/{recipient_id}", f"/alert-recipients/{rid}", {"min_severity": "info"}, 200, "config.alert_recipient_edit", project=P,
            target=("alert_recipient", str(rid)))
    assert e["details"]["changes"] == {"min_severity": ["critical", "info"]}
    mark = last_id()
    assert admin.patch(f"{API}/alert-recipients/{rid}", json={"min_severity": "info"}).status_code == 200
    assert since(mark) == []                                                                                    # rien de changé : rien de journalisé
    e = act(admin, "DELETE", "/alert-recipients/{recipient_id}", f"/alert-recipients/{rid}", None, 204, "config.alert_recipient_remove", project=P,
            target=("alert_recipient", str(rid)))
    assert e["details"] == {"kind": "account", "min_severity": "info"}


@needs_db
def test_projects_create_edit_inside_and_delete_keep_their_entries(env, admin, viewer, default_project):
    mark = last_id()
    r = admin.post(f"{API}/projects", json={"name": "Usine Audit"})
    assert r.status_code == 201, r.text
    (created,) = since(mark)
    assert (created["action"], created["project_code"], created["target_code"], created["target_label"]) == ("config.project_create", "usine_audit", "usine_audit", "Usine Audit")
    assert created["details"]["copy_resources"] is False and created["details"]["timezone"]
    EXERCISED.add(("POST", "/projects"))
    refuses(admin, "POST", "/projects", {"name": "usine  AUDIT"}, 409)                                          # nom déjà pris
    refuses(viewer, "POST", "/projects", {"name": "Interdit"}, 403)
    # une modification DANS ce projet porte le code de CE projet, pas celui du projet par défaut
    e = act(admin, "POST", "/resources", "/resources?project=usine_audit",
            {"code": "eau", "name": "Eau", "unit": "m3", "category": "water", "color": "#2196F3"}, 201, "config.resource_add", project="usine_audit")
    assert e["target_code"] == "eau"
    assert admin.get(f"{API}/resources?project=usine_audit").json()[0]["code"] == "eau"
    assert all(x["code"] != "eau" for x in admin.get(f"{API}/resources").json())                                # le projet par défaut n'a pas bougé
    pw = ADMIN[1]
    refuses(admin, "POST", "/projects/usine_audit/delete", {"confirm": "autre", "password": pw}, 422)
    refuses(admin, "POST", "/projects/usine_audit/delete", {"confirm": "usine_audit", "password": "mauvais-mot-de-passe"}, 401)     # 2e confirmation refusée
    refuses(admin, "POST", "/projects/usine_audit/delete", {"confirm": "usine_audit"}, 422)                                         # mot de passe absent
    refuses(viewer, "POST", "/projects/usine_audit/delete", {"confirm": "usine_audit", "password": VIEWER[1]}, 403)
    refuses(admin, "POST", f"/projects/{default_project}/delete", {"confirm": default_project, "password": pw}, 409)
    refuses(admin, "POST", "/projects/inconnu/delete", {"confirm": "inconnu", "password": pw}, 404)
    mark = last_id()
    assert send(admin, "POST", "/projects/usine_audit/delete", {"confirm": "usine_audit", "password": pw}).status_code == 204
    (deleted,) = since(mark)
    assert (deleted["action"], deleted["project_code"], deleted["target_code"], deleted["target_label"]) == ("config.project_delete", "usine_audit", "usine_audit", "Usine Audit")
    assert pw not in str(deleted) and "mauvais-mot-de-passe" not in str(deleted)                                  # jamais de mot de passe dans le journal
    EXERCISED.add(("POST", "/projects/{code}/delete"))
    r = admin.get(f"{API}/admin/audit?project=usine_audit").json()                                              # le journal survit au projet supprimé
    assert [x["action"] for x in r["rows"]] == ["config.project_delete", "config.resource_add", "config.project_create"]
    facets = admin.get(f"{API}/admin/audit/facets").json()
    assert {"code": "usine_audit", "name": "usine_audit"} in facets["projects"]                                   # projet supprimé : repli sur le code


# ============================================================================ même transaction que le changement
@needs_db
def test_a_failing_journal_cancels_the_change(env, admin, monkeypatch, default_project):
    """Pas d'entrée sans changement, pas de changement sans entrée : si `record` échoue, rien n'est écrit (base, fichier)."""
    app = env["app"]
    text_before = env["path"].read_text(encoding="utf-8")

    def boom(*args, **kwargs):
        raise RuntimeError("journal indisponible")
    c = TestClient(app, raise_server_exceptions=False)                    # pas de `with` : la fin du bloc fermerait le pool partagé du module
    login(c, ADMIN)                                                       # (la connexion journalise aussi : on la fait avant la panne)
    monkeypatch.setattr(audit, "record", boom)
    mark = last_id()
    assert c.post(f"{API}/resources", json={"code": "inachevee", "name": "X", "unit": "u", "category": "utility", "color": "#000000"}).status_code == 500
    assert c.post(f"{API}/pricing/versions", json={"resource": "polystyrene", "rhythm": "fixed", "valid_from": "2026-11-01", "unit_price": 9.0}).status_code == 500
    assert c.post(f"{API}/storage/stock_sel/gauges", json={"t": "2026-09-04T08:00", "level": 10}).status_code == 500
    assert since(mark) == []
    assert env["path"].read_text(encoding="utf-8") == text_before                                                # le fichier n'a pas été écrit
    assert rows("SELECT 1 FROM resource WHERE code = 'inachevee'") == []
    assert rows("SELECT 1 FROM tariff WHERE valid_from = '2026-11-01T00:00+01' AND origin = 'app'") == []
    assert rows("SELECT 1 FROM storage_gauge WHERE entity_code = 'stock_sel' AND level = 10") == []


# ============================================================================ aucun secret
@needs_db
def test_no_entry_holds_a_secret(env):
    entries = rows("SELECT * FROM audit_log")
    assert len(entries) >= 30
    for entry in entries:
        blob = json.dumps(entry["details"], default=str).lower()
        for word in ("password", "token", "hash", "secret", SECRET):
            assert word not in blob, (entry["action"], word)


# ============================================================================ lecture : filtres, curseur, facettes
@pytest.fixture
def fresh_log(env):
    execute("TRUNCATE audit_log RESTART IDENTITY")
    yield
    execute("TRUNCATE audit_log RESTART IDENTITY")


def seed(ts, action, *, actor=None, project=None, label=None, target_type=None, details=None, ip="10.0.0.1", source="api"):
    email, name = ("%s@example.test" % actor.lower(), actor) if actor else (None, None)
    execute("""INSERT INTO audit_log (ts, actor_id, actor_email, actor_name, source, category, action, project_code, target_type, target_code, target_label, details, ip)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s)""",
            (ts, None if actor is None else sum(map(ord, actor)), email, name, source, action.split(".")[0], action, project, target_type,
             None if target_type is None else "code", label, json.dumps(details or {}), ip))


def read(admin, query="") -> dict:
    r = admin.get(f"{API}/admin/audit?{query}")
    assert r.status_code == 200, r.text
    return r.json()


@needs_db
def test_the_response_shape_and_the_order(env, admin, fresh_log):
    seed("2026-11-20T10:00:00+00:00", "config.zone_add", actor="Alice", project="usine", target_type="zone", label="Zone A", details={"changes": {"name": [None, "A"]}})
    seed("2026-11-21T10:00:00+00:00", "auth.login_failed", actor="Bob", ip=None)
    seed("2026-11-22T10:00:00+00:00", "account.create", source="cli", ip=None)
    out = read(admin)
    assert set(out) == {"rows", "next_before"} and out["next_before"] is None
    assert [r["action"] for r in out["rows"]] == ["account.create", "auth.login_failed", "config.zone_add"]            # du plus récent au plus ancien (id décroissant)
    first, second, third = out["rows"]
    assert set(third) == {"id", "ts", "actor", "source", "category", "action", "project", "target", "details", "ip"}
    assert third["ts"] == "2026-11-20T10:00:00Z" and third["actor"] == {"id": sum(map(ord, "Alice")), "email": "alice@example.test", "name": "Alice"}
    assert third["target"] == {"type": "zone", "code": "code", "label": "Zone A"} and third["project"] == "usine" and third["details"]["changes"]["name"] == [None, "A"]
    assert first["actor"] is None and first["target"] is None and first["source"] == "cli" and first["ip"] is None and first["project"] is None


@needs_db
def test_filters(env, admin, fresh_log):
    seed("2026-11-01T08:00:00+00:00", "config.zone_add", actor="Alice", project="nord", label="Zone Café", target_type="zone")
    seed("2026-11-02T08:00:00+00:00", "config.zone_edit", actor="Alice", project="sud", label="Zone 100%", target_type="zone")
    seed("2026-11-03T08:00:00+00:00", "auth.login", actor="Bob")
    seed("2026-11-04T08:00:00+00:00", "account.approve", actor="Bob", label="carol@example.test", target_type="user")
    seed("2026-11-05T08:00:00+00:00", "config.order", actor="Carol_X", project="nord")
    actions = lambda query: [r["action"] for r in read(admin, query)["rows"]]
    assert actions("category=config") == ["config.order", "config.zone_edit", "config.zone_add"]
    assert actions("category=auth") == ["auth.login"] and actions("category=data") == []
    assert actions("action=config.zone_edit") == ["config.zone_edit"]
    assert actions(f"actor={sum(map(ord, 'Bob'))}") == ["account.approve", "auth.login"]
    assert actions("project=nord") == ["config.order", "config.zone_add"] and actions("project=sud") == ["config.zone_edit"]
    assert actions("project=none") == ["account.approve", "auth.login"]                                         # actions communes (sans usine)
    assert actions("project=supprime") == []                                                                     # un code inconnu : liste vide, jamais 404
    assert actions("from=2026-11-03T08:00:00Z") == ["config.order", "account.approve", "auth.login"]              # `from` inclus
    assert actions("to=2026-11-03T08:00:00Z") == ["config.zone_edit", "config.zone_add"]                         # `to` exclu
    assert actions("from=2026-11-02T00:00:00%2B00:00&to=2026-11-05T00:00:00Z") == ["account.approve", "auth.login", "config.zone_edit"]
    assert actions("from=2026-11-04") == ["config.order", "account.approve"]                                      # sans heure : minuit UTC
    assert actions("q=alice") == ["config.zone_edit", "config.zone_add"]                                           # nom ou e-mail de l'auteur (sans casse)
    assert actions("q=caf%C3%A9") == ["config.zone_add"] and actions("q=carol%40example") == ["account.approve"]    # libellé de la cible
    assert actions("q=100%25") == ["config.zone_edit"] and actions("q=%25") == ["config.zone_edit"]                 # `%` et `_` sont des caractères ordinaires
    assert actions("q=Carol_X") == ["config.order"] and actions("q=Carol_") == ["config.order"] and actions("q=Carol__") == []
    assert actions("category=config&project=nord&q=alice") == ["config.zone_add"]                                  # filtres cumulés
    for bad in ("category=autre", "from=hier", "to=2026-13-45", "limit=0", "limit=201", "before=0", "actor=abc"):
        assert admin.get(f"{API}/admin/audit?{bad}").status_code == 422, bad
    assert admin.get(f"{API}/admin/audit?category=autre").json()["code"] == "invalid_category"
    assert admin.get(f"{API}/admin/audit?from=hier").json()["code"] == "invalid_date"


@needs_db
def test_cursor_walks_the_whole_journal_without_gap_or_repeat(env, admin, fresh_log):
    for n in range(1, 8):
        seed(f"2026-11-{n:02d}T08:00:00+00:00", "config.order", details={"n": n})
    seen, before, pages = [], None, 0
    while True:
        out = read(admin, "limit=3" + ("" if before is None else f"&before={before}"))
        seen += [r["details"]["n"] for r in out["rows"]]
        pages += 1
        before = out["next_before"]
        if before is None:
            break
    assert seen == [7, 6, 5, 4, 3, 2, 1] and pages == 3
    assert read(admin, "limit=7")["next_before"] is None and read(admin, "limit=6")["next_before"] is not None      # exactement la dernière page : pas de page vide en plus
    assert len(read(admin)["rows"]) == 7                                                                              # défaut : 50
    top = read(admin, "limit=2")
    assert top["next_before"] == top["rows"][-1]["id"]
    assert [r["details"]["n"] for r in read(admin, f"limit=2&before={top['next_before']}")["rows"]] == [5, 4]


@needs_db
def test_facets_come_from_the_journal_itself(env, admin, fresh_log):
    assert read_facets(admin) == {"actors": [], "projects": [], "actions": []}
    seed("2026-11-01T08:00:00+00:00", "config.zone_add", actor="Alice", project="usine_demo")
    seed("2026-11-02T08:00:00+00:00", "config.zone_edit", actor="Alice", project="gone")
    seed("2026-11-03T08:00:00+00:00", "auth.login", actor="Bob")
    seed("2026-11-04T08:00:00+00:00", "account.create")
    facets = read_facets(admin)
    assert facets["actors"] == [{"id": sum(map(ord, "Alice")), "email": "alice@example.test", "name": "Alice"},
                                {"id": sum(map(ord, "Bob")), "email": "bob@example.test", "name": "Bob"}]               # un seul par compte, comptes supprimés compris
    assert facets["actions"] == ["account.create", "auth.login", "config.zone_add", "config.zone_edit"]
    assert facets["projects"] == [{"code": "gone", "name": "gone"}, {"code": "usine_demo", "name": rows("SELECT name FROM public.project WHERE code = 'usine_demo'")[0]["name"]}] \
        or [p["code"] for p in facets["projects"]] == ["gone", "usine_demo"]


def read_facets(admin) -> dict:
    r = admin.get(f"{API}/admin/audit/facets")
    assert r.status_code == 200, r.text
    return r.json()


# ============================================================================ couverture des routes d'écriture
@needs_db
def test_every_write_route_is_audited_or_explicitly_not(env):
    """Une nouvelle route d'écriture sans décision fait échouer la suite."""
    routes = _write_routes(env["app"])
    undecided = sorted(k for k in routes if k not in AUDITED_ROUTES and k not in NOT_AUDITED_ROUTES and k not in AUDITED_IN_OTHER_TESTS)
    assert undecided == [], f"routes d'écriture sans décision d'audit (AUDITED_ROUTES ou NOT_AUDITED_ROUTES) : {undecided}"
    stale = sorted(k for k in list(AUDITED_ROUTES) + list(NOT_AUDITED_ROUTES) + list(AUDITED_IN_OTHER_TESTS) if k not in routes)
    assert stale == [], f"entrées qui ne correspondent à aucune route : {stale}"
    assert not set(AUDITED_ROUTES) & set(NOT_AUDITED_ROUTES)
    assert not set(AUDITED_IN_OTHER_TESTS) & (set(AUDITED_ROUTES) | set(NOT_AUDITED_ROUTES))
    for key, codes in AUDITED_IN_OTHER_TESTS.items():
        assert codes and all(code in audit.ACTIONS for code in codes), key
    assert all(reason.strip() for reason in NOT_AUDITED_ROUTES.values())
    for key, codes in AUDITED_ROUTES.items():
        assert codes and all(code in audit.ACTIONS for code in codes), key


@needs_db
def test_every_audited_route_was_called_and_wrote_its_entry(env):
    if not EXERCISED:
        pytest.skip("à lancer avec tout le module : les routes sont appelées par les tests de scénario ci-dessus")
    normalise = lambda template: template.split("?")[0]
    called = {(m, normalise(t)) for m, t in EXERCISED}
    missing = sorted(k for k in AUDITED_ROUTES if k not in called)
    assert missing == [], f"routes journalisées jamais appelées par les tests : {missing}"
