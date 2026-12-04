"""Tests de l'authentification sur une VRAIE base PostgreSQL de test (comptes, sessions, rôles, limiteur, CLI).

Ignorés sans `TEST_DATABASE_URL`. ATTENTION : les tables de comptes (`app_user`, `app_session`) sont VIDÉES avant chaque test
et la base doit avoir un nom finissant par `_test`. Ces tests n'ont besoin d'aucune donnée d'usine : l'authentification est
évaluée AVANT la lecture des données (on s'appuie sur /zones et /resources, qui répondent même sur une base vide).
"""
import datetime as dt
import logging
import os
import re
import threading

import psycopg
import psycopg.conninfo
import pytest
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import cli  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth import store  # noqa: E402
from flowmon.auth.permissions import ROLES  # noqa: E402
from flowmon.auth.ratelimit import LoginRateLimiter, RegistrationLimiter  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.tokens import hash_token  # noqa: E402
from flowmon.loader import apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

PW = "passe-de-test-1"
JSON = {"Content-Type": "application/json"}
ADMIN_FIELDS = {"id", "email", "display_name", "role", "status", "language", "created_at", "approved_at", "last_login_at",
                "must_change_password"}
ME_FIELDS = {"id", "email", "display_name", "role", "status", "language", "must_change_password", "permissions"}


# --------------------------------------------------------------------- outils
def rows(sql, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


def execute(sql, params=()):
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute(sql, params)


def make_user(email, password=PW, role="viewer", status="active", **kw):
    with psycopg.connect(URL, autocommit=True) as conn:
        return store.create_user(conn, email=email, password=password, display_name=kw.pop("display_name", email.split("@")[0]),
                                 role=role, status=status, **kw)


def u(path):
    return "/api/v1" + path


def post(c, path, body=None):
    return c.post(u(path), json=body) if body is not None else c.post(u(path), headers=JSON)


def patch(c, path, body):
    return c.patch(u(path), json=body)


def login(c, email, password=PW):
    return c.post(u("/auth/login"), json={"email": email, "password": password})


def logged_in(app, email, password=PW):
    """Nouveau navigateur (cookies séparés) connecté à `app`."""
    c = TestClient(app)
    r = login(c, email, password)
    assert r.status_code == 200, r.text
    return c


def code(r, status):
    assert r.status_code == status, f"{r.status_code} {r.text}"
    return r.json().get("code")


@pytest.fixture(autouse=True)
def clean_accounts():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)                       # une base de test créée avant la migration 002 est rattrapée
        conn.execute("TRUNCATE app_session, app_user RESTART IDENTITY CASCADE")
    yield


@pytest.fixture
def client():
    # Limite d'inscriptions relevée : les tests ordinaires créent beaucoup de comptes depuis la même adresse (testés à part plus bas).
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), registration_limiter=RegistrationLimiter(max_attempts=10_000))) as c:
        yield c


@pytest.fixture
def admin(client):
    """Un admin connecté (son propre navigateur)."""
    make_user("boss@example.test", role="admin", display_name="Boss")
    return logged_in(client.app, "boss@example.test")


# --------------------------------------------------------------------- le parcours complet
def test_full_account_journey(client, admin):
    # 1. inscription : compte en attente, rôle viewer, personne n'est connecté
    r = post(client, "/auth/register", {"email": "Newbie@Example.Test", "password": "newbie-pass-1",
                                        "display_name": "Newbie", "language": "fr"})
    assert r.status_code == 201 and r.json() == {"status": "pending"} and "set-cookie" not in r.headers
    row = rows("SELECT * FROM app_user WHERE email = 'newbie@example.test'")[0]
    assert (row["role"], row["status"], row["language"], row["must_change_password"], row["approved_at"]) == \
        ("viewer", "pending", "fr", False, None)
    assert "newbie-pass-1" not in row["password_hash"] and row["password_hash"].startswith("scrypt$")
    assert code(client.get(u("/auth/me")), 401) == "not_authenticated"

    # 2. connexion refusée tant que le compte n'est pas validé (mauvais mot de passe : 401, bon mot de passe : 403)
    assert code(login(client, "newbie@example.test", "mauvais-mot-de-passe"), 401) == "invalid_credentials"
    assert code(login(client, "NEWBIE@example.test", "newbie-pass-1"), 403) == "account_pending"
    assert code(client.get(u("/zones")), 401) == "not_authenticated"

    # 3. l'admin voit la demande et l'approuve
    pending = admin.get(u("/admin/users?status=pending")).json()["users"]
    assert [x["email"] for x in pending] == ["newbie@example.test"]
    uid = pending[0]["id"]
    r = post(admin, f"/admin/users/{uid}/approve")
    assert r.status_code == 200 and r.json()["user"]["status"] == "active" and r.json()["user"]["approved_at"]
    boss_id = rows("SELECT id FROM app_user WHERE email = 'boss@example.test'")[0]["id"]
    assert rows("SELECT approved_by FROM app_user WHERE id = %s", (uid,))[0]["approved_by"] == boss_id
    assert admin.get(u("/admin/users?status=pending")).json() == {"users": []}

    # 4. connexion, /auth/me, accès aux données
    r = login(client, "newbie@example.test", "newbie-pass-1")
    assert r.status_code == 200 and set(r.json()) == {"user"}
    me = client.get(u("/auth/me")).json()
    assert set(me) == ME_FIELDS and me["email"] == "newbie@example.test" and me["role"] == "viewer"
    assert (me["status"], me["language"], me["must_change_password"], me["permissions"]) == ("active", "fr", False, ["data.read", "finance.read"])
    assert r.json()["user"] == me
    assert client.get(u("/zones")).status_code == 200
    assert rows("SELECT last_login_at FROM app_user WHERE id = %s", (uid,))[0]["last_login_at"] is not None

    # 5. la langue se change et SURVIT à la déconnexion (elle est en base)
    r = patch(client, "/auth/me", {"language": "it"})
    assert r.status_code == 200 and r.json()["user"]["language"] == "it"
    assert post(client, "/auth/logout").status_code == 204
    assert code(client.get(u("/auth/me")), 401) == "not_authenticated"
    assert login(client, "newbie@example.test", "newbie-pass-1").json()["user"]["language"] == "it"

    # 6. changement de mot de passe : les AUTRES sessions tombent, la courante reste
    other = logged_in(client.app, "newbie@example.test", "newbie-pass-1")
    assert code(post(client, "/auth/change-password", {"current_password": "faux-faux-faux", "new_password": "nouveau-passe-2"}), 401) \
        == "invalid_credentials"
    assert code(post(client, "/auth/change-password", {"current_password": "newbie-pass-1", "new_password": "court"}), 422) \
        == "weak_password"
    assert post(client, "/auth/change-password", {"current_password": "newbie-pass-1", "new_password": "nouveau-passe-2"}).status_code == 204
    assert client.get(u("/auth/me")).status_code == 200
    assert code(other.get(u("/auth/me")), 401) == "not_authenticated"
    assert code(login(TestClient(client.app), "newbie@example.test", "newbie-pass-1"), 401) == "invalid_credentials"
    assert login(TestClient(client.app), "newbie@example.test", "nouveau-passe-2").status_code == 200

    # 7. réinitialisation par l'admin : mot de passe temporaire, sessions coupées, changement forcé
    r = post(admin, f"/admin/users/{uid}/reset-password")
    assert r.status_code == 200 and set(r.json()) == {"temporary_password"}
    temp = r.json()["temporary_password"]
    assert len(temp) >= 12 and temp != "nouveau-passe-2"
    assert code(client.get(u("/auth/me")), 401) == "not_authenticated"                    # sa session a été supprimée
    assert code(login(TestClient(client.app), "newbie@example.test", "nouveau-passe-2"), 401) == "invalid_credentials"
    forced = TestClient(client.app)
    r = login(forced, "newbie@example.test", temp)
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    assert code(forced.get(u("/zones")), 403) == "must_change_password"                  # toute route de données est bloquée...
    assert code(forced.get(u("/admin/users")), 403) == "must_change_password"
    me = forced.get(u("/auth/me"))
    assert me.status_code == 200 and me.json()["must_change_password"] is True           # ...sauf /auth/me,
    assert patch(forced, "/auth/me", {"language": "en"}).status_code == 200              # le profil
    assert code(post(forced, "/auth/change-password", {"current_password": temp, "new_password": temp}), 422) == "weak_password"
    assert post(forced, "/auth/change-password", {"current_password": temp, "new_password": "definitif-passe-3"}).status_code == 204
    assert forced.get(u("/zones")).status_code == 200                                    # et le changement qui débloque
    assert forced.get(u("/auth/me")).json()["must_change_password"] is False


def test_login_checks_the_password_before_revealing_the_account_state(client):
    make_user("pending@example.test", status="pending")
    make_user("disabled@example.test", status="disabled")
    for email, state in (("pending@example.test", "account_pending"), ("disabled@example.test", "account_disabled")):
        assert code(login(client, email, "pas-le-bon-passe"), 401) == "invalid_credentials"   # rien ne fuit sans le bon mot de passe
        assert code(login(client, email), 403) == state
    assert code(login(client, "nobody@example.test"), 401) == "invalid_credentials"           # e-mail inconnu : même réponse
    assert "set-cookie" not in login(client, "pending@example.test").headers
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 0


def test_a_session_of_a_pending_or_disabled_account_is_refused_anyway(client):
    """Cas qui ne doit pas se produire (les sessions sont supprimées), mais l'API ne doit pas s'y fier."""
    make_user("p@example.test", status="pending")
    make_user("d@example.test", status="disabled")
    for email, state in (("p@example.test", "account_pending"), ("d@example.test", "account_disabled")):
        uid = rows("SELECT id FROM app_user WHERE email = %s", (email,))[0]["id"]
        token = store.create_session(psycopg.connect(URL, autocommit=True), uid, 1)
        c = TestClient(client.app, cookies={"flowmon_session": token})
        assert code(c.get(u("/zones")), 403) == state
        assert code(c.get(u("/auth/me")), 403) == state


# --------------------------------------------------------------------- inscription
def test_register_validation_and_duplicates(client):
    good = {"email": "x@example.test", "password": "longpassword", "display_name": "X"}
    assert post(client, "/auth/register", good).status_code == 201
    assert code(post(client, "/auth/register", {**good, "email": "X@EXAMPLE.TEST"}), 409) == "email_taken"     # casse ignorée
    assert code(post(client, "/auth/register", {**good, "email": "y@example.test", "password": "1234567"}), 422) == "weak_password"
    assert code(post(client, "/auth/register", {**good, "email": "pas un mail"}), 422) == "invalid_email"
    assert code(post(client, "/auth/register", {**good, "email": "a@b"}), 422) == "invalid_email"
    assert code(post(client, "/auth/register", {**good, "email": "z@example.test", "display_name": "   "}), 422) == "invalid_display_name"
    assert code(post(client, "/auth/register", {**good, "email": "z@example.test", "language": "de"}), 422) == "validation_error"
    assert code(post(client, "/auth/register", {"email": "z@example.test"}), 422) == "validation_error"      # champs manquants
    assert code(client.post(u("/auth/register"), content=b"{pas du json", headers=JSON), 422) == "validation_error"
    assert [r["email"] for r in rows("SELECT email FROM app_user")] == ["x@example.test"]
    assert post(client, "/auth/register", {**good, "email": "w@example.test"}).status_code == 201             # sans langue : accepté
    assert rows("SELECT language FROM app_user WHERE email = 'w@example.test'")[0]["language"] is None


def test_register_cannot_choose_a_role_or_a_status(client):
    r = post(client, "/auth/register", {"email": "sneaky@example.test", "password": "longpassword", "display_name": "S",
                                        "role": "admin", "status": "active"})
    assert r.status_code == 201
    row = rows("SELECT role, status FROM app_user WHERE email = 'sneaky@example.test'")[0]
    assert (row["role"], row["status"]) == ("viewer", "pending")


def test_validation_errors_never_echo_the_request_body(client):
    r = client.post(u("/auth/login"), json={"email": 5, "password": "SECRET-VALUE-123"})
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert "SECRET-VALUE-123" not in r.text
    assert all(set(e) <= {"type", "loc", "msg"} for e in r.json()["detail"])


# --------------------------------------------------------------------- cookie et jeton
def test_session_cookie_attributes_and_only_the_hash_is_stored(client):
    make_user("a@example.test")
    r = login(client, "a@example.test")
    cookie = r.headers["set-cookie"].lower()
    assert cookie.startswith("flowmon_session=")
    for part in ("httponly", "samesite=lax", "path=/", f"max-age={168 * 3600}"):
        assert part in cookie, cookie
    assert "secure" not in cookie                                   # http en local : pas de Secure par défaut
    token = client.cookies["flowmon_session"]
    assert len(token) == 43
    stored = rows("SELECT token_hash, user_id FROM app_session")
    assert [s["token_hash"] for s in stored] == [hash_token(token)] and token not in stored[0]["token_hash"]
    assert rows("SELECT count(*) AS n FROM app_session WHERE token_hash = %s", (token,))[0]["n"] == 0


def test_secure_flag_and_duration_follow_the_settings():
    make_user("a@example.test")
    with TestClient(create_app(URL, auth=AuthSettings(cookie_secure=True, session_hours=2))) as c:
        r = login(c, "a@example.test")
        cookie = r.headers["set-cookie"].lower()
        assert "secure" in cookie and "max-age=7200" in cookie and "httponly" in cookie
    s = rows("SELECT expires_at - created_at AS d FROM app_session")[0]["d"]
    assert abs(s - dt.timedelta(hours=2)) < dt.timedelta(seconds=5)


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("FLOWMON_SESSION_HOURS", "5")
    monkeypatch.setenv("FLOWMON_COOKIE_SECURE", "1")
    make_user("a@example.test")
    with TestClient(create_app(URL)) as c:                        # sans réglages explicites : variables FLOWMON_*
        monkeypatch.delenv("FLOWMON_AUTH", raising=False)
        cookie = login(c, "a@example.test").headers["set-cookie"].lower()
        assert "max-age=18000" in cookie and "secure" in cookie


def test_each_login_gets_a_new_token_and_replaces_the_previous_session(client):
    make_user("a@example.test")
    login(client, "a@example.test")
    first = client.cookies["flowmon_session"]
    login(client, "a@example.test")                                  # nouveau login avec l'ancien cookie encore présent
    second = client.cookies["flowmon_session"]
    assert first != second
    assert [s["token_hash"] for s in rows("SELECT token_hash FROM app_session")] == [hash_token(second)]
    assert code(TestClient(client.app, cookies={"flowmon_session": first}).get(u("/zones")), 401) == "not_authenticated"


def test_logout_removes_the_session_and_clears_the_cookie(client):
    make_user("a@example.test")
    login(client, "a@example.test")
    r = post(client, "/auth/logout")
    assert r.status_code == 204 and r.content == b""
    assert "flowmon_session=" in r.headers["set-cookie"] and "max-age=0" in r.headers["set-cookie"].lower()
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 0
    assert post(client, "/auth/logout").status_code == 204          # sans session : toujours 204


def test_garbage_cookies_are_just_anonymous(client):
    for value in ("", "x", "x" * 500, "../../etc/passwd", "%00", hash_token("whatever")):
        c = TestClient(client.app, cookies={"flowmon_session": value})
        assert code(c.get(u("/zones")), 401) == "not_authenticated"
        assert code(c.get(u("/auth/me")), 401) == "not_authenticated"


# --------------------------------------------------------------------- accès aux routes
def test_every_route_is_closed_without_a_session(client):
    """Filet de sécurité : toute route de l'application, sauf la liste ouverte, répond 401 sans cookie.
    Une nouvelle route ajoutée par oubli hors de la boucle d'`app.py` fera échouer ce test."""
    # logout est ouvert exprès : sans session il répond quand même 204 et efface le cookie (idempotent).
    open_routes = {("get", "/api/v1/health"), ("post", "/api/v1/auth/register"), ("post", "/api/v1/auth/login"),
                   ("post", "/api/v1/auth/logout")}
    # POST /ingest/readings n'utilise pas le cookie mais un jeton d'ingestion (`Authorization: Bearer`) : sans jeton, 401 `invalid_token` (NOTES_O.md §15.1).
    token_routes = {("post", "/api/v1/ingest/readings")}
    seen_open, closed = set(), 0
    for path, ops in client.app.openapi()["paths"].items():
        for method in ops:
            url = re.sub(r"\{[^}]+\}", "1", path)
            r = client.request(method.upper(), url, json={} if method in ("post", "patch", "put", "delete") else None)
            if (method, path) in token_routes:
                assert r.status_code == 401 and r.json()["code"] == "invalid_token", (method, path, r.text[:120])
                continue
            if (method, path) in open_routes:
                seen_open.add((method, path))
                assert r.status_code != 401, (method, path)
            else:
                assert r.status_code == 401 and r.json() == {"detail": "Authentication required", "code": "not_authenticated"}, \
                    f"{method.upper()} {path} -> {r.status_code} {r.text[:120]}"
                closed += 1
    assert seen_open == open_routes and closed >= 38      # 29 routes de données + 3 de /auth + 6 d'/admin aujourd'hui


def test_health_reports_a_database_outage_with_503(client, monkeypatch):
    class Broken:
        def connection(self, **kw):
            raise RuntimeError("base injoignable")
    monkeypatch.setattr(client.app.state, "pool", Broken())
    r = client.get(u("/health"))
    assert r.status_code == 503 and r.json() == {"status": "error", "database": False, "auth": "on"}


def test_docs_and_openapi_stay_open(client):
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_health_is_open_and_reports_the_auth_mode(client):
    r = client.get(u("/health"))
    assert r.status_code == 200 and r.json() == {"status": "ok", "database": True, "auth": "on"}


def test_data_routes_work_with_a_session_of_any_role(client):
    for role in ROLES:
        make_user(f"{role}@example.test", role=role)
        c = logged_in(client.app, f"{role}@example.test")
        assert c.get(u("/zones")).status_code == 200 and c.get(u("/resources")).status_code == 200, role
        assert c.get(u("/auth/me")).json()["permissions"][0] == "data.read"


def test_admin_routes_are_forbidden_to_every_non_admin_role(client, admin):
    victim = make_user("victim@example.test", status="pending")
    routes = [("get", "/admin/users", None), ("get", "/admin/roles", None),
              ("post", f"/admin/users/{victim['id']}/approve", None), ("post", f"/admin/users/{victim['id']}/reject", None),
              ("patch", f"/admin/users/{victim['id']}", {"role": "admin"}),
              ("post", f"/admin/users/{victim['id']}/reset-password", None)]
    for role in ("manager", "ouvrier", "viewer"):
        make_user(f"{role}@example.test", role=role)
        c = logged_in(client.app, f"{role}@example.test")
        for method, path, body in routes:
            r = c.request(method.upper(), u(path), json=body if body is not None else {})
            assert r.status_code == 403 and r.json()["code"] == "forbidden", (role, method, path, r.text)
    assert rows("SELECT status, role FROM app_user WHERE id = %s", (victim["id"],)) == [{"status": "pending", "role": "viewer"}]


def test_a_role_change_applies_to_the_very_next_request(client, admin):
    user = make_user("promoted@example.test")
    c = logged_in(client.app, "promoted@example.test")
    assert code(c.get(u("/admin/users")), 403) == "forbidden"
    assert patch(admin, f"/admin/users/{user['id']}", {"role": "admin"}).status_code == 200
    assert c.get(u("/admin/users")).status_code == 200
    assert c.get(u("/auth/me")).json()["permissions"] == ["data.read", "finance.read", "finance.edit", "users.manage", "config.edit", "wiki.edit", "alerts.ack", "audit.read", "data.correct"]
    assert patch(admin, f"/admin/users/{user['id']}", {"role": "viewer"}).status_code == 200
    assert code(c.get(u("/admin/users")), 403) == "forbidden"


# --------------------------------------------------------------------- administration
def test_admin_users_list_shape_filter_and_privacy(admin):
    make_user("p@example.test", status="pending")
    make_user("d@example.test", status="disabled", role="manager")
    r = admin.get(u("/admin/users"))
    users = r.json()["users"]
    assert {x["email"] for x in users} == {"boss@example.test", "p@example.test", "d@example.test"}
    assert all(set(x) == ADMIN_FIELDS for x in users)
    assert "password_hash" not in r.text and "scrypt" not in r.text
    assert all(dt.datetime.fromisoformat(x["created_at"]).tzinfo is not None for x in users)
    for status in ("pending", "active", "disabled"):
        assert {x["status"] for x in admin.get(u(f"/admin/users?status={status}")).json()["users"]} == {status}
    assert code(admin.get(u("/admin/users?status=banned")), 422) == "validation_error"
    assert [x["id"] for x in users] == sorted(x["id"] for x in users)           # plus anciens d'abord


def test_roles_listing(admin):
    roles = admin.get(u("/admin/roles")).json()["roles"]
    assert [r["code"] for r in roles] == ["admin", "manager", "ouvrier", "viewer"]
    assert all(set(r) == {"code", "label", "permissions"} and r["label"] for r in roles)
    assert {r["code"]: r["permissions"] for r in roles} == {"admin": ["data.read", "finance.read", "finance.edit", "users.manage", "config.edit", "wiki.edit", "alerts.ack", "audit.read", "data.correct"],
                                                            "manager": ["data.read", "finance.read", "finance.edit", "config.edit", "wiki.edit", "alerts.ack", "data.correct"],
                                                            "ouvrier": ["data.read", "alerts.ack"], "viewer": ["data.read", "finance.read"]}


def test_approve_reject_and_their_edge_cases(admin):
    p = make_user("p@example.test", status="pending")
    q = make_user("q@example.test", status="pending")
    a = make_user("a@example.test", status="active")
    d = make_user("d@example.test", status="disabled")
    assert post(admin, f"/admin/users/{p['id']}/approve").json()["user"]["status"] == "active"
    again = post(admin, f"/admin/users/{p['id']}/approve")                      # deux admins qui valident : sans effet
    assert again.status_code == 200 and again.json()["user"]["status"] == "active"
    assert code(post(admin, f"/admin/users/{d['id']}/approve"), 409) == "invalid_state"
    assert code(post(admin, "/admin/users/99999/approve"), 404) == "not_found"
    assert code(post(admin, f"/admin/users/{a['id']}/reject"), 409) == "invalid_state"      # on ne supprime pas un compte validé
    assert post(admin, f"/admin/users/{q['id']}/reject").status_code == 204
    assert rows("SELECT count(*) AS n FROM app_user WHERE id = %s", (q["id"],))[0]["n"] == 0
    assert code(post(admin, f"/admin/users/{q['id']}/reject"), 404) == "not_found"
    assert code(admin.post(u("/admin/users/abc/approve"), headers=JSON), 422) == "validation_error"


def test_disabling_cuts_the_sessions_and_blocks_login_until_reenabled(client, admin):
    user = make_user("victim@example.test")
    c1, c2 = logged_in(client.app, "victim@example.test"), logged_in(client.app, "victim@example.test")
    r = patch(admin, f"/admin/users/{user['id']}", {"status": "disabled"})
    assert r.status_code == 200 and r.json()["user"]["status"] == "disabled"
    assert code(c1.get(u("/zones")), 401) == "not_authenticated" and code(c2.get(u("/auth/me")), 401) == "not_authenticated"
    assert rows("SELECT count(*) AS n FROM app_session WHERE user_id = %s", (user["id"],))[0]["n"] == 0
    assert code(login(TestClient(client.app), "victim@example.test"), 403) == "account_disabled"
    assert patch(admin, f"/admin/users/{user['id']}", {"status": "active"}).status_code == 200
    assert login(TestClient(client.app), "victim@example.test").status_code == 200


def test_patch_user_validation(admin):
    user = make_user("v@example.test")
    assert code(patch(admin, f"/admin/users/{user['id']}", {"role": "superboss"}), 422) == "invalid_role"
    assert code(patch(admin, f"/admin/users/{user['id']}", {"role": "Admin"}), 422) == "invalid_role"        # casse exacte
    assert code(patch(admin, f"/admin/users/{user['id']}", {"status": "pending"}), 422) == "validation_error"
    assert code(patch(admin, "/admin/users/99999", {"role": "viewer"}), 404) == "not_found"
    r = patch(admin, f"/admin/users/{user['id']}", {})                           # rien à changer : sans effet
    assert r.status_code == 200 and r.json()["user"]["role"] == "viewer"
    r = patch(admin, f"/admin/users/{user['id']}", {"role": "ouvrier", "status": "disabled"})
    assert (r.json()["user"]["role"], r.json()["user"]["status"]) == ("ouvrier", "disabled")


def test_patch_status_active_also_approves_a_pending_account(admin):
    pending = make_user("p@example.test", status="pending")
    r = patch(admin, f"/admin/users/{pending['id']}", {"status": "active", "role": "ouvrier"})
    user = r.json()["user"]
    assert (user["status"], user["role"]) == ("active", "ouvrier") and user["approved_at"]
    boss = rows("SELECT id FROM app_user WHERE email = 'boss@example.test'")[0]["id"]
    assert rows("SELECT approved_by FROM app_user WHERE id = %s", (pending["id"],))[0]["approved_by"] == boss
    assert login(TestClient(admin.app), "p@example.test").status_code == 200


def test_reset_password_requires_an_existing_user_and_gives_a_fresh_password_each_time(admin):
    user = make_user("v@example.test")
    first = post(admin, f"/admin/users/{user['id']}/reset-password").json()["temporary_password"]
    second = post(admin, f"/admin/users/{user['id']}/reset-password").json()["temporary_password"]
    assert first != second and len(second) >= 12
    assert rows("SELECT must_change_password FROM app_user WHERE id = %s", (user["id"],))[0]["must_change_password"] is True
    assert code(post(admin, "/admin/users/99999/reset-password"), 404) == "not_found"
    assert first not in str(rows("SELECT password_hash FROM app_user"))          # jamais stocké en clair


def test_last_admin_guard(client, admin):
    boss = rows("SELECT id FROM app_user WHERE email = 'boss@example.test'")[0]["id"]
    assert code(patch(admin, f"/admin/users/{boss}", {"status": "disabled"}), 409) == "last_admin"
    assert code(patch(admin, f"/admin/users/{boss}", {"role": "manager"}), 409) == "last_admin"
    assert code(patch(admin, f"/admin/users/{boss}", {"role": "manager", "status": "disabled"}), 409) == "last_admin"
    assert patch(admin, f"/admin/users/{boss}", {"role": "admin", "status": "active"}).status_code == 200    # sans changement : permis
    # Un admin désactivé ou en attente n'est pas un « admin actif » : le garde-fou tient toujours.
    make_user("sleeping@example.test", role="admin", status="disabled")
    make_user("waiting@example.test", role="admin", status="pending")
    assert code(patch(admin, f"/admin/users/{boss}", {"role": "viewer"}), 409) == "last_admin"
    # Avec un second admin ACTIF, le premier peut se rétrograder ; le second devient alors le dernier.
    second = make_user("second@example.test", role="admin")
    assert patch(admin, f"/admin/users/{boss}", {"role": "viewer"}).status_code == 200
    assert code(admin.get(u("/admin/users")), 403) == "forbidden"
    boss2 = logged_in(client.app, "second@example.test")
    assert code(patch(boss2, f"/admin/users/{second['id']}", {"status": "disabled"}), 409) == "last_admin"
    assert rows("SELECT count(*) AS n FROM app_user WHERE role = 'admin' AND status = 'active'")[0]["n"] == 1


def test_two_admins_cannot_demote_each_other_at_the_same_time(client):
    """Course : sans verrou, chaque requête verrait « l'autre est encore admin » et il n'en resterait aucun."""
    for round_ in range(12):
        execute("TRUNCATE app_session, app_user RESTART IDENTITY CASCADE")
        a, b = make_user("a@example.test", role="admin"), make_user("b@example.test", role="admin")
        ca, cb = logged_in(client.app, "a@example.test"), logged_in(client.app, "b@example.test")
        barrier, results = threading.Barrier(2), {}

        def attempt(name, c, target):
            barrier.wait()
            results[name] = patch(c, f"/admin/users/{target}", {"role": "viewer"}).status_code
        threads = [threading.Thread(target=attempt, args=("a", ca, b["id"])),
                   threading.Thread(target=attempt, args=("b", cb, a["id"]))]
        [t.start() for t in threads]
        [t.join() for t in threads]
        n = rows("SELECT count(*) AS n FROM app_user WHERE role = 'admin' AND status = 'active'")[0]["n"]
        assert n >= 1, (round_, results)
        assert sorted(results.values()) in ([200, 200], [200, 403], [200, 409]), (round_, results)   # jamais deux succès qui vident


# --------------------------------------------------------------------- profil
def test_patch_me_semantics(client):
    make_user("a@example.test", display_name="Alice", language="fr")
    login(client, "a@example.test")
    assert patch(client, "/auth/me", {}).json()["user"]["language"] == "fr"                          # rien envoyé : rien ne change
    assert patch(client, "/auth/me", {"display_name": "  Alice   B.  "}).json()["user"]["display_name"] == "Alice B."
    assert patch(client, "/auth/me", {"display_name": None}).json()["user"]["display_name"] == "Alice B."    # null : ignoré
    assert code(patch(client, "/auth/me", {"display_name": "   "}), 422) == "invalid_display_name"
    assert patch(client, "/auth/me", {"language": None}).json()["user"]["language"] is None             # null : efface
    assert patch(client, "/auth/me", {"language": "en"}).json()["user"]["language"] == "en"
    assert code(patch(client, "/auth/me", {"language": "de"}), 422) == "validation_error"
    assert set(patch(client, "/auth/me", {"language": "it"}).json()["user"]) == ME_FIELDS
    # le rôle et le statut ne se changent pas par ce chemin
    assert patch(client, "/auth/me", {"role": "admin", "status": "pending"}).status_code == 200
    assert client.get(u("/auth/me")).json()["role"] == "viewer" and client.get(u("/auth/me")).json()["status"] == "active"
    anonymous = TestClient(client.app)
    assert code(patch(anonymous, "/auth/me", {"language": "fr"}), 401) == "not_authenticated"


# --------------------------------------------------------------------- expiration
def test_expired_session_is_refused_and_deleted_on_the_fly(client):
    make_user("a@example.test")
    login(client, "a@example.test")
    assert client.get(u("/zones")).status_code == 200
    execute("UPDATE app_session SET expires_at = now() - interval '1 second'")
    assert code(client.get(u("/zones")), 401) == "not_authenticated"
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 0                  # supprimée au passage


def test_expired_sessions_are_purged_at_startup_and_at_login():
    a = make_user("a@example.test")
    with psycopg.connect(URL, autocommit=True) as conn:
        for i in range(3):
            conn.execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES (%s, %s, now() - interval '1 hour')",
                         (f"old{i}", a["id"]))
        conn.execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES ('fresh', %s, now() + interval '1 hour')", (a["id"],))
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True))) as c:            # démarrage
        assert [r["token_hash"] for r in rows("SELECT token_hash FROM app_session")] == ["fresh"]
        execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES ('old9', %s, now() - interval '1 minute')", (a["id"],))
        login(c, "a@example.test")                                                       # à la volée, à chaque connexion
        assert "old9" not in {r["token_hash"] for r in rows("SELECT token_hash FROM app_session")}


def test_last_seen_is_refreshed_at_most_once_a_minute(client):
    make_user("a@example.test")
    login(client, "a@example.test")
    execute("UPDATE app_session SET last_seen_at = now() - interval '10 minutes'")
    client.get(u("/auth/me"))
    seen = rows("SELECT last_seen_at, now() - last_seen_at AS age FROM app_session")[0]
    assert seen["age"] < dt.timedelta(seconds=30)
    client.get(u("/auth/me"))
    assert rows("SELECT last_seen_at FROM app_session")[0]["last_seen_at"] == seen["last_seen_at"]       # pas réécrit à chaque requête


# --------------------------------------------------------------------- limitation de débit
def test_login_rate_limit_blocks_after_five_failures_then_recovers():
    now = [1000.0]
    limiter = LoginRateLimiter(clock=lambda: now[0])
    make_user("a@example.test")
    make_user("b@example.test")
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), limiter=limiter)) as c:
        for _ in range(5):
            assert code(login(c, "a@example.test", "faux-faux-faux"), 401) == "invalid_credentials"
        r = login(c, "a@example.test", "faux-faux-faux")
        assert code(r, 429) == "too_many_attempts" and 1 <= int(r.headers["retry-after"]) <= 60
        r = login(c, "A@example.test", PW)                                                # même le BON mot de passe, tant que bloqué
        assert code(r, 429) == "too_many_attempts" and "set-cookie" not in r.headers
        assert login(c, "b@example.test").status_code == 200                              # un autre e-mail n'est pas touché
        now[0] += 61
        assert login(c, "a@example.test").status_code == 200                              # le blocage est levé


def test_unknown_emails_are_limited_too_and_a_success_resets_the_counter():
    make_user("a@example.test")
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), limiter=LoginRateLimiter())) as c:
        for _ in range(5):
            login(c, "ghost@example.test", "whatever-123")
        assert code(login(c, "ghost@example.test", "whatever-123"), 429) == "too_many_attempts"
        for _ in range(4):
            login(c, "a@example.test", "faux-faux-faux")
        assert login(c, "a@example.test").status_code == 200                              # succès : compteur remis à zéro
        for _ in range(4):
            login(c, "a@example.test", "faux-faux-faux")
        assert code(login(c, "a@example.test", "faux-faux-faux"), 401) == "invalid_credentials"   # 5e échec : encore 401


def test_registration_limiter_counts_each_address_in_a_sliding_window():
    now = [0.0]
    lim = RegistrationLimiter(max_attempts=2, window_seconds=100, clock=lambda: now[0])
    assert lim.hit("1.1.1.1") == 0
    now[0] = 30
    assert lim.hit("1.1.1.1") == 0
    assert lim.hit("2.2.2.2") == 0                                  # une autre adresse n'est pas touchée
    now[0] = 40
    assert lim.hit("1.1.1.1") == 60                                 # refusée : la plus ancienne demande sort de la fenêtre à t = 100
    now[0] = 99
    assert lim.hit("1.1.1.1") == 1
    now[0] = 101
    assert lim.hit("1.1.1.1") == 0                                  # la 1re demande est sortie de la fenêtre (la refusée n'a pas compté)


def test_register_is_limited_per_address_and_every_attempt_counts():
    now = [0.0]
    lim = RegistrationLimiter(max_attempts=3, window_seconds=3600, clock=lambda: now[0])
    good = {"email": "a@example.test", "password": "longpassword", "display_name": "A"}
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), registration_limiter=lim)) as c:
        assert post(c, "/auth/register", good).status_code == 201
        assert code(post(c, "/auth/register", good), 409) == "email_taken"                  # un échec compte aussi (pas de sondage d'e-mails)
        assert code(post(c, "/auth/register", {**good, "email": "pas un mail"}), 422) == "invalid_email"
        r = post(c, "/auth/register", {**good, "email": "b@example.test"})
        assert code(r, 429) == "too_many_registrations" and 1 <= int(r.headers["retry-after"]) <= 3600
        assert rows("SELECT 1 FROM app_user WHERE email = 'b@example.test'") == []             # refusée : rien n'est créé
        now[0] = 3601
        assert post(c, "/auth/register", {**good, "email": "b@example.test"}).status_code == 201


def test_register_stops_when_too_many_accounts_wait_for_approval():
    lim = RegistrationLimiter(max_attempts=10_000)
    good = {"email": "a@example.test", "password": "longpassword", "display_name": "A"}
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), registration_limiter=lim, max_pending=2)) as c:
        assert post(c, "/auth/register", good).status_code == 201
        assert post(c, "/auth/register", {**good, "email": "b@example.test"}).status_code == 201
        r = post(c, "/auth/register", {**good, "email": "c@example.test"})
        assert code(r, 503) == "registrations_full"
        make_user("boss@example.test", role="admin", display_name="Boss")                 # les comptes actifs ne comptent pas
        admin = logged_in(c.app, "boss@example.test")
        pid = rows("SELECT id FROM app_user WHERE email = 'a@example.test'")[0]["id"]
        assert post(admin, f"/admin/users/{pid}/approve").status_code == 200
        assert post(c, "/auth/register", {**good, "email": "c@example.test"}).status_code == 201     # une place s'est libérée


def test_wrong_current_password_on_change_password_is_limited_too(client):
    make_user("a@example.test")
    login(client, "a@example.test")
    for _ in range(5):
        assert code(post(client, "/auth/change-password", {"current_password": "faux-faux-faux", "new_password": "nouveau-passe-2"}), 401) \
            == "invalid_credentials"
    r = post(client, "/auth/change-password", {"current_password": PW, "new_password": "nouveau-passe-2"})
    assert code(r, 429) == "too_many_attempts" and "retry-after" in r.headers


# --------------------------------------------------------------------- CSRF
def test_modifying_requests_without_json_content_type_are_refused(client, admin):
    make_user("a@example.test")
    attempts = [("/auth/login", b'{"email":"a@example.test","password":"%s"}' % PW.encode()), ("/auth/logout", b""),
                ("/auth/register", b"{}"), ("/admin/users/1/approve", b"")]
    for ct in (None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
        for path, body in attempts:
            headers = {"Content-Type": ct} if ct else {}
            for c in (client, admin):
                r = c.post(u(path), content=body, headers=headers)
                assert code(r, 415) == "unsupported_media_type", (path, ct)
        assert code(admin.patch(u("/auth/me"), content=b'{"language":"fr"}', headers={"Content-Type": ct or "text/plain"}), 415) \
            == "unsupported_media_type"
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 1                   # seulement la session de l'admin
    assert client.post(u("/auth/login"), content=b'{"email":"a@example.test","password":"%s"}' % PW.encode(),
                       headers={"Content-Type": "application/json; charset=utf-8"}).status_code == 200


def test_cors_allows_credentials_for_listed_origins_only(client):
    ok = client.options(u("/auth/login"), headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                                                   "Access-Control-Request-Headers": "content-type"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert ok.headers["access-control-allow-credentials"] == "true"
    bad = client.options(u("/auth/login"), headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
    refused = client.post(u("/auth/logout"), headers={"Origin": "http://localhost:5173", "Content-Type": "text/plain"})
    assert refused.status_code == 415 and refused.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_account_responses_are_not_cacheable(client, admin):
    assert admin.get(u("/auth/me")).headers["cache-control"] == "no-store"
    assert admin.get(u("/admin/users")).headers["cache-control"] == "no-store"
    assert client.get(u("/auth/me")).headers["cache-control"] == "no-store"            # même une erreur 401


# --------------------------------------------------------------------- mode sans authentification
def test_auth_off_mode(caplog):
    make_user("a@example.test")
    with caplog.at_level(logging.WARNING, logger="flowmon.auth"):
        with TestClient(create_app(URL, auth=AuthSettings(enabled=False))) as c:
            assert "AUTHENTIFICATION DÉSACTIVÉE" in caplog.text                         # avertissement visible au démarrage
            assert c.get(u("/health")).json() == {"status": "ok", "database": True, "auth": "off"}
            assert c.get(u("/zones")).status_code == 200 and c.get(u("/resources")).status_code == 200      # données ouvertes
            assert code(c.get(u("/auth/me")), 401) == "not_authenticated"                # /auth/me : toujours 401 dans ce mode
            assert c.get(u("/zones")).status_code == 200
            for path in ("/admin/users", "/admin/roles"):                                # données ouvertes, MAIS pas la gestion des comptes
                assert code(c.get(u(path)), 403) == "auth_disabled", path
            assert code(post(c, "/admin/users/1/approve"), 403) == "auth_disabled"
            r = login(c, "a@example.test")                                              # la connexion fonctionne mais ne sert à rien
            assert r.status_code == 200 and code(c.get(u("/auth/me")), 401) == "not_authenticated"
            assert code(c.post(u("/auth/logout"), content=b"", headers={"Content-Type": "text/plain"}), 415)   # le garde CSRF reste actif


def test_auth_off_via_environment(monkeypatch):
    monkeypatch.setenv("FLOWMON_AUTH", "off")
    with TestClient(create_app(URL)) as c:
        assert c.get(u("/health")).json()["auth"] == "off" and c.get(u("/zones")).status_code == 200


def test_unreadable_flowmon_auth_value_refuses_to_start(monkeypatch):
    from flowmon.auth.settings import SettingsError
    monkeypatch.setenv("FLOWMON_AUTH", "disabled")
    with pytest.raises(SettingsError):
        create_app(URL)


def test_serve_no_auth_flag_is_wired():
    args = cli.build_parser().parse_args(["serve", "--no-auth", "--port", "9"])
    assert args.no_auth is True and args.func is cli.cmd_serve
    assert cli.build_parser().parse_args(["serve"]).no_auth is False


# --------------------------------------------------------------------- migration
def test_migration_is_idempotent_and_seeds_the_roles():
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        applied = apply_migrations(conn)
        assert "002_auth.sql" in applied and apply_migrations(conn) == applied              # rejouable sans erreur
        assert [r["code"] for r in conn.execute("SELECT code FROM role ORDER BY code").fetchall()] == sorted(ROLES)
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO app_user (email, display_name, password_hash) VALUES ('Upper@Example.test', 'x', 'x')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO app_user (email, display_name, password_hash, status) VALUES ('a@b.c', 'x', 'x', 'weird')")
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO app_user (email, display_name, password_hash, language) VALUES ('a@b.c', 'x', 'x', 'de')")
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute("INSERT INTO app_user (email, display_name, password_hash, role) VALUES ('a@b.c', 'x', 'x', 'root')")


def test_deleting_a_user_deletes_their_sessions():
    user = make_user("a@example.test")
    execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES ('h', %s, now() + interval '1 hour')", (user["id"],))
    execute("DELETE FROM app_user WHERE id = %s", (user["id"],))
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 0


# --------------------------------------------------------------------- ligne de commande
def run_cli(capsys, *argv):
    code_ = cli.main(["--database-url", URL, *argv])
    out = capsys.readouterr()
    return code_, out.out, out.err


def test_cli_create_list_and_reset(capsys, client):
    code_, out, _ = run_cli(capsys, "create-user", "--email", "Chef@Example.Test", "--name", "Le Chef", "--role", "admin",
                            "--password", "chef-passe-1")
    assert code_ == 0 and "chef@example.test" in out and "admin" in out
    row = rows("SELECT * FROM app_user")[0]
    assert (row["status"], row["role"], row["display_name"], row["must_change_password"]) == ("active", "admin", "Le Chef", False)
    assert row["approved_at"] is not None
    assert login(client, "chef@example.test", "chef-passe-1").status_code == 200       # le compte créé par la CLI se connecte

    code_, out, _ = run_cli(capsys, "create-user", "--email", "ouvrier@example.test", "--role", "ouvrier", "--password", "ouvrier-passe-1")
    assert code_ == 0
    assert rows("SELECT display_name, role FROM app_user WHERE email = 'ouvrier@example.test'") == [{"display_name": "ouvrier", "role": "ouvrier"}]

    code_, out, _ = run_cli(capsys, "list-users")
    assert code_ == 0 and "chef@example.test" in out and "ouvrier@example.test" in out and "2 compte(s)" in out

    code_, out, _ = run_cli(capsys, "reset-password", "--email", "OUVRIER@example.test")
    assert code_ == 0
    temp = re.search(r"^\s+([A-Za-z0-9]{4}(?:-[A-Za-z0-9]{4}){2})\s*$", out, re.M).group(1)
    assert rows("SELECT must_change_password FROM app_user WHERE email = 'ouvrier@example.test'")[0]["must_change_password"] is True
    c = TestClient(client.app)
    assert login(c, "ouvrier@example.test", temp).json()["user"]["must_change_password"] is True
    code_, out, _ = run_cli(capsys, "list-users")
    assert "active*" in out and "doit changer son mot de passe" in out


def test_cli_create_user_if_missing_is_rerunnable_and_keeps_the_existing_account(capsys, client):
    args = ("create-user", "--email", "seb@example.test", "--role", "admin", "--password", "premier-passe-1", "--if-missing")
    assert run_cli(capsys, *args)[0] == 0
    before = rows("SELECT id, password_hash FROM app_user")
    code_, out, _ = run_cli(capsys, "create-user", "--email", "SEB@example.test", "--role", "viewer", "--password", "autre-passe-123", "--if-missing")
    assert code_ == 0 and "existe déjà" in out
    assert rows("SELECT id, password_hash FROM app_user") == before and len(before) == 1       # ni doublon, ni mot de passe écrasé
    assert rows("SELECT role FROM app_user")[0]["role"] == "admin"
    assert login(client, "seb@example.test", "premier-passe-1").status_code == 200


def test_cli_errors_are_clean_messages_with_exit_code_1(capsys):
    assert run_cli(capsys, "create-user", "--email", "a@example.test", "--password", "bon-passe-123")[0] == 0
    code_, _, err = run_cli(capsys, "create-user", "--email", "A@example.test", "--password", "bon-passe-123")
    assert code_ == 1 and "existe déjà" in err and "Traceback" not in err
    code_, _, err = run_cli(capsys, "create-user", "--email", "b@example.test", "--password", "court")
    assert code_ == 1 and "8 caractères" in err
    code_, _, err = run_cli(capsys, "create-user", "--email", "pas-un-mail", "--password", "bon-passe-123")
    assert code_ == 1 and "invalide" in err
    code_, _, err = run_cli(capsys, "reset-password", "--email", "ghost@example.test")
    assert code_ == 1 and "aucun compte" in err
    with pytest.raises(SystemExit):                                                    # argparse refuse un rôle inconnu
        cli.main(["--database-url", URL, "create-user", "--email", "c@example.test", "--role", "root", "--password", "x" * 9])
    assert rows("SELECT count(*) AS n FROM app_user")[0]["n"] == 1


def test_cli_password_prompt_is_confirmed_and_not_echoed(capsys, monkeypatch):
    answers = iter(["prompted-pass-1", "prompted-pass-1"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    code_, out, _ = run_cli(capsys, "create-user", "--email", "prompt@example.test")
    assert code_ == 0 and "prompted-pass-1" not in out
    assert store.get_user_by_email(psycopg.connect(URL, autocommit=True), "prompt@example.test")["status"] == "active"
    answers = iter(["one-password-1", "another-pass-2"])
    code_, _, err = run_cli(capsys, "create-user", "--email", "prompt2@example.test")
    assert code_ == 1 and "diffèrent" in err
    assert rows("SELECT count(*) AS n FROM app_user WHERE email = 'prompt2@example.test'")[0]["n"] == 0


def test_cli_list_users_on_an_empty_table(capsys):
    code_, out, _ = run_cli(capsys, "list-users")
    assert code_ == 0 and "Aucun compte" in out and "--role admin" in out
