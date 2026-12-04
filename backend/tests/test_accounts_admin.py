"""Tests de l'administration des comptes (NOTES_N §7.3) : création, édition, suppression, sessions, journal d'audit `account.*` / `auth.*`.

Base PostgreSQL de test (`TEST_DATABASE_URL`, nom finissant par `_test`) : comptes, sessions et journal sont VIDÉS avant chaque test
(le journal est en ajout seul : `TRUNCATE`, jamais `DELETE`). Aucune donnée d'usine n'est nécessaire.
"""
import json
import os

import psycopg
import psycopg.conninfo
import pytest
from psycopg.rows import dict_row

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon import cli  # noqa: E402
from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth import store  # noqa: E402
from flowmon.auth.ratelimit import RegistrationLimiter  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.tokens import hash_token  # noqa: E402
from flowmon.loader import apply_migrations  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")

PW = "passe-de-test-1"
JSON = {"Content-Type": "application/json"}          # exigé sur POST / PATCH / PUT / DELETE (protection CSRF), même sans corps
SECRET_WORDS = ("password", "token", "hash", "secret")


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


def uid(email):
    return rows("SELECT id FROM app_user WHERE email = %s", (email,))[0]["id"]


def u(path):
    return "/api/v1" + path


def logged_in(app, email, password=PW, **headers):
    c = TestClient(app, headers=JSON)
    r = c.post(u("/auth/login"), json={"email": email, "password": password}, headers=headers)
    assert r.status_code == 200, r.text
    return c


def code(r, status):
    assert r.status_code == status, f"{r.status_code} {r.text}"
    return r.json().get("code")


def audit_rows(action=None):
    sql, params = "SELECT * FROM audit_log" + (" WHERE action = %s" if action else "") + " ORDER BY audit_id", ((action,) if action else ())
    return rows(sql, params)


def account_rows():
    """Entrées `account.*` (les connexions des comptes de test écrivent aussi des `auth.login`)."""
    return [r for r in audit_rows() if r["category"] == "account"]


def audit_actions():
    return [r["action"] for r in account_rows()]


@pytest.fixture(autouse=True)
def clean():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        conn.execute("TRUNCATE app_session, app_user, audit_log RESTART IDENTITY CASCADE")
    yield


@pytest.fixture
def client():
    with TestClient(create_app(URL, auth=AuthSettings(enabled=True), registration_limiter=RegistrationLimiter(max_attempts=10_000)), headers=JSON) as c:
        yield c


@pytest.fixture
def admin(client):
    make_user("boss@example.test", role="admin", display_name="Boss")
    c = logged_in(client.app, "boss@example.test")
    execute("TRUNCATE audit_log")                    # on repart d'un journal vide : la connexion de l'admin n'est pas l'objet des tests
    return c


# --------------------------------------------------------------------- migration
def test_migration_020_matches_schema_and_is_idempotent():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    migration = (root / "db" / "migrations" / "020_account_admin.sql").read_text(encoding="utf-8")
    schema = (root / "db" / "schema.sql").read_text(encoding="utf-8")
    assert migration.split("\n\n", 1)[1].strip() in schema
    from flowmon import projects
    assert "020_account_admin.sql" in projects.GLOBAL_MIGRATIONS
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        apply_migrations(conn)
        conn.execute(migration)                       # le script seul est rejouable
    cols = {r["column_name"] for r in rows("SELECT column_name FROM information_schema.columns WHERE table_name = 'app_session'")}
    assert {"session_id", "ip", "user_agent"} <= cols


def test_session_ids_are_unique_opaque_and_not_the_token_hash():
    user = make_user("a@example.test")
    with psycopg.connect(URL, autocommit=True) as conn:
        tokens = [store.create_session(conn, user["id"], 1) for _ in range(3)]
    got = rows("SELECT token_hash, session_id FROM app_session")
    assert len({r["session_id"] for r in got}) == 3
    assert {r["token_hash"] for r in got} == {hash_token(t) for t in tokens}
    assert all(r["session_id"] != r["token_hash"] and r["token_hash"] not in r["session_id"] for r in got)
    with pytest.raises(psycopg.errors.UniqueViolation):
        execute("UPDATE app_session SET session_id = (SELECT min(session_id) FROM app_session)")


def test_create_session_truncates_the_user_agent():
    user = make_user("a@example.test")
    with psycopg.connect(URL, autocommit=True) as conn:
        store.create_session(conn, user["id"], 1, ip="10.1.2.3", user_agent="x" * 500)
        store.create_session(conn, user["id"], 1)
    got = sorted(rows("SELECT ip, user_agent FROM app_session"), key=lambda r: r["ip"] or "")
    assert got[0] == {"ip": None, "user_agent": None} and got[1]["ip"] == "10.1.2.3" and got[1]["user_agent"] == "x" * 200


# --------------------------------------------------------------------- création
def test_admin_creates_an_account_with_a_temporary_password(client, admin):
    r = admin.post(u("/admin/users"), json={"email": " New.User@Example.Test ", "display_name": "  New   User ", "role": "manager", "language": "fr"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert set(body) == {"user", "temporary_password"} and "password_hash" not in json.dumps(body)
    user, temp = body["user"], body["temporary_password"]
    assert (user["email"], user["display_name"], user["role"], user["status"], user["language"], user["must_change_password"]) == \
        ("new.user@example.test", "New User", "manager", "active", "fr", True)
    assert user["approved_at"] and rows("SELECT approved_by FROM app_user WHERE id = %s", (user["id"],))[0]["approved_by"] == uid("boss@example.test")
    # le mot de passe temporaire ouvre une session, mais il faut le changer avant tout le reste
    c = logged_in(client.app, "new.user@example.test", temp)
    assert code(c.get(u("/admin/users")), 403) == "must_change_password"
    assert c.post(u("/auth/change-password"), json={"current_password": temp, "new_password": "un-autre-passe-2"}).status_code == 204
    assert rows("SELECT must_change_password FROM app_user WHERE id = %s", (user["id"],))[0]["must_change_password"] is False
    # journal : une entrée, sans aucun secret
    entry = audit_rows("account.create")
    assert len(entry) == 1 and entry[0]["actor_email"] == "boss@example.test" and entry[0]["project_code"] is None
    assert (entry[0]["target_type"], entry[0]["target_code"], entry[0]["target_label"]) == ("user", str(user["id"]), "new.user@example.test")
    assert entry[0]["details"] == {"role": "manager", "language": "fr"} and entry[0]["source"] == "api"
    assert temp not in json.dumps(audit_rows(), default=str)


def test_create_account_errors_leave_nothing(client, admin):
    make_user("taken@example.test")
    ok = {"email": "x@example.test", "display_name": "X", "role": "viewer"}
    assert code(admin.post(u("/admin/users"), json={**ok, "email": "TAKEN@example.test"}), 409) == "email_taken"
    assert code(admin.post(u("/admin/users"), json={**ok, "email": "pas-un-email"}), 422) == "invalid_email"
    assert code(admin.post(u("/admin/users"), json={**ok, "display_name": "   "}), 422) == "invalid_display_name"
    assert code(admin.post(u("/admin/users"), json={**ok, "display_name": "n" * 101}), 422) == "invalid_display_name"
    assert code(admin.post(u("/admin/users"), json={**ok, "role": "root"}), 422) == "invalid_role"
    assert admin.post(u("/admin/users"), json={**ok, "language": "de"}).status_code == 422
    assert rows("SELECT count(*) AS n FROM app_user")[0]["n"] == 2 and audit_rows() == []


# --------------------------------------------------------------------- permissions
def test_every_new_route_needs_users_manage(client, admin):
    make_user("viewer@example.test"); make_user("manager@example.test", role="manager")
    target = uid("viewer@example.test")
    routes = [("POST", "/admin/users", {"email": "z@example.test", "display_name": "Z", "role": "viewer"}),
              ("PATCH", f"/admin/users/{target}", {"display_name": "Zed"}),
              ("DELETE", f"/admin/users/{target}?confirm=viewer@example.test", None),
              ("GET", f"/admin/users/{target}/sessions", None), ("DELETE", f"/admin/users/{target}/sessions", None),
              ("DELETE", f"/admin/users/{target}/sessions/abc", None),
              ("PUT", f"/users/{target}/alert-notifications", {"alert_email": True})]
    for email in ("viewer@example.test", "manager@example.test"):
        c = logged_in(client.app, email)
        for method, path, body in routes:
            r = c.request(method, u(path), json=body)
            assert code(r, 403) == "forbidden", (email, method, path)
    anonymous = TestClient(client.app, headers=JSON)
    for method, path, body in routes:
        assert code(anonymous.request(method, u(path), json=body), 401) == "not_authenticated", (method, path)
    assert account_rows() == [] and rows("SELECT display_name FROM app_user WHERE id = %s", (target,))[0]["display_name"] == "viewer"


def test_without_authentication_the_new_routes_say_auth_disabled():
    with TestClient(create_app(URL, auth=AuthSettings(enabled=False)), headers=JSON) as c:
        for method, path, body in [("POST", "/admin/users", {"email": "z@example.test", "display_name": "Z", "role": "viewer"}),
                                   ("PATCH", "/admin/users/1", {"display_name": "Zed"}), ("DELETE", "/admin/users/1?confirm=a@b.c", None),
                                   ("GET", "/admin/users/1/sessions", None), ("DELETE", "/admin/users/1/sessions", None),
                                   ("DELETE", "/admin/users/1/sessions/x", None), ("PUT", "/users/1/alert-notifications", {"alert_email": True})]:
            assert code(c.request(method, u(path), json=body), 403) == "auth_disabled", (method, path)


# --------------------------------------------------------------------- édition
def test_edit_name_and_email_cuts_sessions_only_when_the_email_changes(client, admin):
    make_user("jean@example.test", display_name="Jean")
    jean = logged_in(client.app, "jean@example.test")
    target = uid("jean@example.test")
    r = admin.patch(u(f"/admin/users/{target}"), json={"display_name": "  Jean-Marc "})
    assert r.status_code == 200 and r.json()["user"]["display_name"] == "Jean-Marc"
    assert jean.get(u("/auth/me")).status_code == 200                       # le nom seul ne coupe rien
    assert admin.patch(u(f"/admin/users/{target}"), json={"email": "JEAN@example.test", "display_name": "Jean-Marc"}).status_code == 200
    assert jean.get(u("/auth/me")).status_code == 200                       # même e-mail (casse ignorée) : sans effet
    r = admin.patch(u(f"/admin/users/{target}"), json={"email": "Jean.Marc@Example.Test"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "jean.marc@example.test"
    assert code(jean.get(u("/auth/me")), 401) == "not_authenticated"          # nouvel e-mail : sessions coupées
    assert logged_in(client.app, "jean.marc@example.test").get(u("/auth/me")).status_code == 200
    edits = audit_rows("account.edit")
    assert [e["details"] for e in edits] == [{"changes": {"display_name": ["Jean", "Jean-Marc"]}},
                                             {"changes": {"email": ["jean@example.test", "jean.marc@example.test"]}}]
    assert audit_actions().count("account.edit") == 2                        # le PATCH sans changement réel n'écrit rien
    assert code(admin.patch(u(f"/admin/users/{target}"), json={"email": "nope"}), 422) == "invalid_email"
    assert code(admin.patch(u(f"/admin/users/{target}"), json={"display_name": "  "}), 422) == "invalid_display_name"
    assert code(admin.patch(u("/admin/users/99999"), json={"display_name": "x"}), 404) == "not_found"


def test_edit_email_taken_rolls_back_the_whole_patch(client, admin):
    make_user("a@example.test", display_name="A"); make_user("b@example.test")
    target = uid("a@example.test")
    r = admin.patch(u(f"/admin/users/{target}"), json={"display_name": "Autre", "email": "B@example.test", "role": "manager"})
    assert code(r, 409) == "email_taken"
    row = rows("SELECT display_name, email, role FROM app_user WHERE id = %s", (target,))[0]
    assert row == {"display_name": "A", "email": "a@example.test", "role": "viewer"} and audit_rows() == []


def test_an_admin_editing_their_own_email_keeps_their_session(client, admin):
    boss = uid("boss@example.test")
    assert admin.patch(u(f"/admin/users/{boss}"), json={"email": "chef@example.test"}).status_code == 200
    assert admin.get(u("/auth/me")).json()["email"] == "chef@example.test"


def test_one_patch_one_event_per_change(client, admin):
    make_user("other@example.test", role="admin")                          # un 2e admin : rétrograder le premier est permis
    other = logged_in(client.app, "other@example.test")
    target = uid("boss@example.test")
    r = other.patch(u(f"/admin/users/{target}"), json={"role": "viewer", "status": "disabled", "display_name": "Ex-boss"})
    assert r.status_code == 200, r.text
    got = account_rows()
    assert [g["action"] for g in got] == ["account.edit", "account.role_change", "account.disable"]
    assert got[1]["details"] == {"changes": {"role": ["admin", "viewer"]}} and got[2]["details"] == {"changes": {"status": ["active", "disabled"]}}
    assert all(g["actor_email"] == "other@example.test" and g["target_code"] == str(target) for g in got)
    assert code(admin.get(u("/auth/me")), 401) == "not_authenticated"      # désactivé : sessions coupées
    make_user("c@example.test")
    assert other.patch(u(f"/admin/users/{uid('c@example.test')}"), json={"status": "disabled"}).status_code == 200
    assert other.patch(u(f"/admin/users/{uid('c@example.test')}"), json={"status": "active"}).status_code == 200
    assert audit_actions()[-2:] == ["account.disable", "account.enable"]


def test_last_admin_guard_still_applies_and_journals_nothing(client, admin):
    boss = uid("boss@example.test")
    assert code(admin.patch(u(f"/admin/users/{boss}"), json={"role": "viewer"}), 409) == "last_admin"
    assert code(admin.patch(u(f"/admin/users/{boss}"), json={"display_name": "Zed", "status": "disabled"}), 409) == "last_admin"
    assert rows("SELECT display_name, role, status FROM app_user WHERE id = %s", (boss,)) == [{"display_name": "Boss", "role": "admin", "status": "active"}]
    assert audit_rows() == []


# --------------------------------------------------------------------- suppression
def test_delete_is_refused_unless_disabled_confirmed_and_not_self(client, admin):
    make_user("active@example.test"); make_user("off@example.test", status="disabled")
    a, off, boss = uid("active@example.test"), uid("off@example.test"), uid("boss@example.test")
    assert code(admin.delete(u(f"/admin/users/{a}?confirm=active@example.test")), 409) == "invalid_state"      # actif : on désactive d'abord
    assert code(admin.delete(u(f"/admin/users/{boss}?confirm=boss@example.test")), 409) == "self_delete"
    assert code(admin.delete(u(f"/admin/users/{off}?confirm=autre@example.test")), 422) == "confirm_mismatch"
    assert code(admin.delete(u(f"/admin/users/{off}")), 422) == "confirm_mismatch"
    assert code(admin.delete(u("/admin/users/99999?confirm=x@example.test")), 404) == "not_found"
    assert rows("SELECT count(*) AS n FROM app_user")[0]["n"] == 3 and audit_rows() == []
    assert admin.delete(u(f"/admin/users/{off}?confirm=%20OFF@example.test%20")).status_code == 204              # casse et espaces ignorés
    assert [x["email"] for x in rows("SELECT email FROM app_user ORDER BY id")] == ["boss@example.test", "active@example.test"]
    entry = audit_rows("account.delete")
    assert len(entry) == 1 and entry[0]["target_label"] == "off@example.test" and entry[0]["actor_email"] == "boss@example.test"
    assert code(admin.delete(u(f"/admin/users/{off}?confirm=off@example.test")), 404) == "not_found"


def test_deleting_an_account_nulls_the_references_and_keeps_the_history(client, admin):
    make_user("off@example.test", status="disabled")
    off = uid("off@example.test")
    make_user("approved@example.test", approved_by=off)
    execute("UPDATE app_user SET approved_by = %s WHERE email = 'approved@example.test'", (off,))
    execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES ('zz', %s, now() + interval '1 hour')", (off,))
    assert admin.delete(u(f"/admin/users/{off}?confirm=off@example.test")).status_code == 204
    assert rows("SELECT approved_by FROM app_user WHERE email = 'approved@example.test'")[0]["approved_by"] is None
    assert rows("SELECT count(*) AS n FROM app_session")[0]["n"] == 1        # seulement celle de l'admin : celle du compte est partie
    # toute clé étrangère vers app_user est SET NULL (ou CASCADE pour sessions / notifications) : la suppression ne peut pas échouer
    kinds = {r["conrelid"]: r["confdeltype"] for r in rows(
        "SELECT conrelid::regclass::text AS conrelid, confdeltype FROM pg_constraint WHERE confrelid = 'app_user'::regclass AND contype = 'f'")}
    assert set(kinds.values()) <= {"n", "c"}, kinds


# --------------------------------------------------------------------- sessions
def test_sessions_list_current_and_revocation(client, admin):
    make_user("jean@example.test")
    target = uid("jean@example.test")
    chrome = logged_in(client.app, "jean@example.test", **{"User-Agent": "Mozilla/5.0 Chrome/120 " + "x" * 400})
    phone = logged_in(client.app, "jean@example.test", **{"User-Agent": "Mozilla/5.0 (iPhone) Safari"})
    r = admin.get(u(f"/admin/users/{target}/sessions"))
    assert r.status_code == 200
    sessions = r.json()
    assert len(sessions) == 2 and all(set(s) == {"id", "created_at", "last_seen_at", "expires_at", "ip", "user_agent", "current"} for s in sessions)
    assert all(s["current"] is False and s["ip"] == "testclient" for s in sessions)
    assert sorted(len(s["user_agent"]) for s in sessions) == [len("Mozilla/5.0 (iPhone) Safari"), 200]
    text = r.text
    for secret in [x["token_hash"] for x in rows("SELECT token_hash FROM app_session")] + [c.cookies.get("flowmon_session") for c in (chrome, phone, admin)]:
        assert secret not in text
    assert "token_hash" not in text
    # `current` : la session de l'appelant, vue depuis son propre compte (un admin qui regarde ses propres sessions)
    boss = uid("boss@example.test")
    own = admin.get(u(f"/admin/users/{boss}/sessions")).json()
    assert len(own) == 1 and own[0]["current"] is True
    # révoquer UNE session : l'autre reste
    ids = {s["user_agent"][:20]: s["id"] for s in sessions}
    assert admin.delete(u(f"/admin/users/{target}/sessions/{ids['Mozilla/5.0 (iPhone)']}")).status_code == 204
    assert code(phone.get(u("/auth/me")), 401) == "not_authenticated" and chrome.get(u("/auth/me")).status_code == 200
    assert len(admin.get(u(f"/admin/users/{target}/sessions")).json()) == 1
    # session inconnue, déjà révoquée, ou d'un AUTRE compte : 404
    assert code(admin.delete(u(f"/admin/users/{target}/sessions/{ids['Mozilla/5.0 (iPhone)']}")), 404) == "not_found"
    boss_session = own[0]["id"]
    assert code(admin.delete(u(f"/admin/users/{target}/sessions/{boss_session}")), 404) == "not_found"
    assert admin.get(u("/auth/me")).status_code == 200
    # toutes
    logged_in(client.app, "jean@example.test")
    assert admin.delete(u(f"/admin/users/{target}/sessions")).status_code == 204
    assert admin.get(u(f"/admin/users/{target}/sessions")).json() == [] and code(chrome.get(u("/auth/me")), 401) == "not_authenticated"
    assert admin.delete(u(f"/admin/users/{target}/sessions")).status_code == 204          # rien à couper : accepté, sans entrée
    assert code(admin.get(u("/admin/users/99999/sessions")), 404) == "not_found"
    assert code(admin.delete(u("/admin/users/99999/sessions")), 404) == "not_found"
    revokes = audit_rows("account.session_revoke")
    assert [r["details"]["scope"] for r in revokes] == ["one", "all"]
    assert revokes[1]["details"]["count"] == 2 and all(r["target_label"] == "jean@example.test" for r in revokes)


def test_expired_sessions_are_not_listed(client, admin):
    user = make_user("jean@example.test")
    execute("INSERT INTO app_session (token_hash, user_id, expires_at) VALUES ('old', %s, now() - interval '1 hour')", (user["id"],))
    assert admin.get(u(f"/admin/users/{user['id']}/sessions")).json() == []


# --------------------------------------------------------------------- journal des autres actions de comptes et d'authentification
def test_registration_login_and_password_events(client, admin):
    r = client.post(u("/auth/register"), json={"email": "new@example.test", "password": "newbie-pass-1", "display_name": "New", "language": "it"})
    assert r.status_code == 201
    assert client.post(u("/auth/register"), json={"email": "new@example.test", "password": "newbie-pass-1", "display_name": "New"}).status_code == 409
    reg = audit_rows("account.register")
    assert len(reg) == 1 and reg[0]["actor_id"] is None and reg[0]["target_label"] == "new@example.test" and reg[0]["details"] == {"language": "it"}
    new = uid("new@example.test")
    # connexion bloquée (bon mot de passe, compte en attente) et échec (mauvais mot de passe sur compte existant) ; e-mail inconnu : rien
    login = lambda e, p: client.post(u("/auth/login"), json={"email": e, "password": p})
    assert code(login("new@example.test", "newbie-pass-1"), 403) == "account_pending"
    assert code(login("new@example.test", "faux-faux-faux"), 401) == "invalid_credentials"
    assert code(login("inconnu@example.test", "faux-faux-faux"), 401) == "invalid_credentials"
    blocked, failed = audit_rows("auth.login_blocked"), audit_rows("auth.login_failed")
    assert [b["details"] for b in blocked] == [{"reason": "pending"}] and len(failed) == 1
    assert all(x["target_label"] == "new@example.test" and x["ip"] == "testclient" and x["actor_id"] is None for x in blocked + failed)
    assert len(audit_rows()) == 3
    # approbation, puis connexion réussie
    assert admin.post(u(f"/admin/users/{new}/approve")).status_code == 200
    assert admin.post(u(f"/admin/users/{new}/approve")).status_code == 200            # déjà actif : sans effet, sans nouvelle entrée
    assert len(audit_rows("account.approve")) == 1
    assert audit_rows("account.approve")[0]["details"] == {"changes": {"status": ["pending", "active"]}}
    c = logged_in(client.app, "new@example.test", "newbie-pass-1")
    ok = audit_rows("auth.login")
    assert len(ok) == 1 and ok[0]["actor_email"] == "new@example.test" and ok[0]["ip"] == "testclient"
    # changement de mot de passe
    assert c.post(u("/auth/change-password"), json={"current_password": "newbie-pass-1", "new_password": "nouveau-passe-2"}).status_code == 204
    assert c.post(u("/auth/change-password"), json={"current_password": "faux", "new_password": "nouveau-passe-3"}).status_code == 401
    assert [r["actor_email"] for r in audit_rows("auth.password_change")] == ["new@example.test"]
    # compte désactivé : bon mot de passe -> bloqué avec raison
    assert admin.patch(u(f"/admin/users/{new}"), json={"status": "disabled"}).status_code == 200
    assert code(login("new@example.test", "nouveau-passe-2"), 403) == "account_disabled"
    assert audit_rows("auth.login_blocked")[-1]["details"] == {"reason": "disabled"}


def test_other_account_actions_are_journaled(client, admin):
    make_user("p@example.test", status="pending"); make_user("q@example.test", role="viewer")
    p, q = uid("p@example.test"), uid("q@example.test")
    assert admin.post(u(f"/admin/users/{p}/reject")).status_code == 204
    assert admin.patch(u(f"/admin/users/{q}"), json={"role": "ouvrier"}).status_code == 200
    r = admin.post(u(f"/admin/users/{q}/reset-password"))
    temp = r.json()["temporary_password"]
    assert code(admin.post(u("/admin/users/99999/reset-password")), 404) == "not_found"
    r = admin.put(u(f"/users/{q}/alert-notifications"), json={"alert_email": True, "alert_min_severity": "critical"})
    assert r.status_code == 200
    assert admin.put(u(f"/users/{q}/alert-notifications"), json={"alert_email": True}).status_code == 200          # rien de changé : rien d'écrit
    assert code(admin.put(u("/users/99999/alert-notifications"), json={"alert_email": True}), 404) == "not_found"
    got = {a["action"]: a for a in audit_rows()}
    assert list(got) == ["account.reject", "account.role_change", "account.reset_password", "account.alert_settings"]
    assert got["account.reject"]["target_label"] == "p@example.test" and got["account.reject"]["details"] == {}
    assert got["account.role_change"]["details"] == {"changes": {"role": ["viewer", "ouvrier"]}}
    assert got["account.alert_settings"]["details"]["changes"]["alert_email"] == [False, True]
    assert got["account.alert_settings"]["details"]["changes"]["alert_min_severity"][1] == "critical"
    assert all(x["actor_email"] == "boss@example.test" and x["project_code"] is None and x["target_code"] in (str(p), str(q))
               for x in got.values())
    dump = json.dumps(audit_rows(), default=str).lower()
    assert temp.lower() not in dump
    for word in SECRET_WORDS:
        assert word not in json.dumps([x["details"] for x in audit_rows()]).lower(), word


def test_no_secret_in_any_audit_details(client, admin):
    admin.post(u("/admin/users"), json={"email": "x@example.test", "display_name": "X", "role": "viewer"})
    make_user("y@example.test")
    admin.post(u(f"/admin/users/{uid('y@example.test')}/reset-password"))
    for r in audit_rows():
        blob = json.dumps({k: v for k, v in r.items() if k not in ("ts",)}, default=str).lower()
        for word in SECRET_WORDS:
            assert word not in json.dumps(r["details"]).lower()
        assert "scrypt" not in blob


# --------------------------------------------------------------------- ligne de commande
def run_cli(capsys, *argv):
    code_ = cli.main(["--database-url", URL, *argv])
    out = capsys.readouterr()
    return code_, out.out, out.err


def test_cli_create_user_and_reset_password_are_journaled(capsys, client):
    assert run_cli(capsys, "create-user", "--email", "chef@example.test", "--name", "Chef", "--role", "admin", "--password", "chef-passe-1")[0] == 0
    assert run_cli(capsys, "create-user", "--email", "chef@example.test", "--if-missing", "--password", "chef-passe-1")[0] == 0   # rien à faire
    code_, out, _ = run_cli(capsys, "reset-password", "--email", "chef@example.test")
    assert code_ == 0
    temp = [ln.strip() for ln in out.splitlines() if ln.startswith("    ")][0]
    entries = audit_rows()
    assert [(e["action"], e["source"], e["actor_id"], e["ip"], e["target_label"]) for e in entries] == \
        [("account.create", "cli", None, None, "chef@example.test"), ("account.reset_password", "cli", None, None, "chef@example.test")]
    assert entries[0]["details"] == {"role": "admin", "language": None}
    dump = json.dumps(entries, default=str)
    assert temp not in dump and "chef-passe-1" not in dump
    # une création refusée (e-mail pris) ne laisse aucune entrée
    assert run_cli(capsys, "create-user", "--email", "chef@example.test", "--password", "chef-passe-1")[0] != 0
    assert len(audit_rows()) == 2
