"""Tests PURS (sans base) de l'authentification : mots de passe, jetons, permissions, limiteur, réglages, garde ASGI."""
import base64
import hashlib
import re
import string
from pathlib import Path

import pytest

from flowmon.auth import permissions as perms
from flowmon.auth.passwords import (MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, READABLE_ALPHABET, WeakPassword,
                                    check_password_policy, dummy_hash, generate_temporary_password, hash_password,
                                    verify_password)
from flowmon.auth.ratelimit import LoginRateLimiter
from flowmon.auth.settings import AuthSettings, SettingsError
from flowmon.auth.tokens import hash_token, new_token, plausible_token

ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------- hachage des mots de passe
def test_hash_has_the_documented_format():
    stored = hash_password("correct horse")
    scheme, n, r, p, salt, digest = stored.split("$")
    assert (scheme, n, r, p) == ("scrypt", str(2 ** 14), "8", "1")
    assert len(base64.b64decode(salt, validate=True)) == 16
    assert len(base64.b64decode(digest, validate=True)) == 32
    assert "correct horse" not in stored


def test_hash_is_salted_and_verifies():
    a, b = hash_password("same password"), hash_password("same password")
    assert a != b                                              # sel aléatoire : deux hachages du même mot de passe diffèrent
    assert verify_password("same password", a) and verify_password("same password", b)
    assert not verify_password("same passwor", a)
    assert not verify_password("Same password", a)
    assert not verify_password("", a)


def test_unicode_passwords_round_trip():
    stored = hash_password("mot de passe é à ü 日本語 🔑")
    assert verify_password("mot de passe é à ü 日本語 🔑", stored)
    assert not verify_password("mot de passe e a u 日本語 🔑", stored)


def test_verify_reads_a_hash_built_independently():
    """Garde-fou du format : un hachage fabriqué à la main avec hashlib.scrypt doit être reconnu."""
    salt = bytes(range(16))
    digest = hashlib.scrypt(b"known answer", salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    stored = "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()
    assert verify_password("known answer", stored)
    assert not verify_password("known answer!", stored)


@pytest.mark.parametrize("garbage", [
    "", "scrypt", "plaintext", "scrypt$1$2$3$4", "scrypt$x$8$1$AAAA$AAAA", "bcrypt$16384$8$1$AAAA$AAAA",
    "scrypt$16384$8$1$!!!$AAAA", "scrypt$16384$8$1$AAAA$", "scrypt$16385$8$1$AAAA$AAAA",       # n pas une puissance de 2
    "scrypt$0$8$1$AAAA$AAAA", "scrypt$2147483648$8$1$AAAA$AAAA", "scrypt$16384$9999$1$AAAA$AAAA",   # paramètres hors bornes
    "scrypt$16384$8$1$AAAA$AAAA$extra", "\x00\x01", "scrypt$16384$8$1$AAAA$AAAA ",
])
def test_verify_never_raises_on_a_damaged_hash(garbage):
    assert verify_password("anything", garbage) is False


def test_verify_refuses_absurdly_long_passwords_without_hashing():
    stored = hash_password("x" * MAX_PASSWORD_LENGTH)
    assert verify_password("x" * MAX_PASSWORD_LENGTH, stored)
    assert not verify_password("x" * (MAX_PASSWORD_LENGTH + 1), stored)


def test_dummy_hash_is_valid_and_stable():
    assert dummy_hash() == dummy_hash() and dummy_hash().startswith("scrypt$")
    assert not verify_password("anything", dummy_hash())


# --------------------------------------------------------------------- politique
def test_password_policy_boundaries():
    check_password_policy("a" * MIN_PASSWORD_LENGTH)
    check_password_policy("é" * MAX_PASSWORD_LENGTH)          # on compte des caractères, pas des octets
    for bad in ("", "a" * (MIN_PASSWORD_LENGTH - 1), "a" * (MAX_PASSWORD_LENGTH + 1)):
        with pytest.raises(WeakPassword):
            check_password_policy(bad)
    with pytest.raises(WeakPassword):
        check_password_policy(None)                            # type: ignore[arg-type]


def test_weak_password_message_is_english_and_mentions_the_rule():
    with pytest.raises(WeakPassword, match="at least 8 characters"):
        check_password_policy("1234567")


def test_temporary_password_is_long_readable_and_random():
    values = {generate_temporary_password() for _ in range(200)}
    assert len(values) == 200
    for v in values:
        assert re.fullmatch(r"[A-Za-z0-9]{4}(-[A-Za-z0-9]{4}){2}", v) and len(v) >= 12
        assert not set(v) & set("0O1lI")                        # caractères ambigus exclus
        check_password_policy(v)
    assert set(READABLE_ALPHABET) <= set(string.ascii_letters + string.digits)


# --------------------------------------------------------------------- jetons
def test_tokens_are_random_urlsafe_and_hashed():
    tokens = {new_token() for _ in range(500)}
    assert len(tokens) == 500
    for t in list(tokens)[:20]:
        assert len(t) == 43 and re.fullmatch(r"[A-Za-z0-9_-]+", t)           # 32 octets en base64 URL-safe
        h = hash_token(t)
        assert h == hashlib.sha256(t.encode()).hexdigest() and len(h) == 64 and t not in h
    assert hash_token("a") != hash_token("b") and hash_token("a") == hash_token("a")


def test_plausible_token_bounds():
    assert plausible_token(new_token())
    assert not plausible_token(None) and not plausible_token("") and not plausible_token("x" * 129)


# --------------------------------------------------------------------- permissions
def test_every_role_has_permissions_and_only_declared_ones():
    assert set(perms.ROLE_PERMISSIONS) == set(perms.ROLES) == {"admin", "manager", "ouvrier", "viewer"}
    for role, granted in perms.ROLE_PERMISSIONS.items():
        assert granted <= set(perms.PERMISSIONS), role


def test_data_read_for_everyone_users_manage_for_admin_only():
    assert all("data.read" in perms.permissions_for(r) for r in perms.ROLES)
    assert [r for r in perms.ROLES if "users.manage" in perms.permissions_for(r)] == ["admin"]
    assert perms.permissions_for("admin") == ["data.read", "finance.read", "finance.edit", "users.manage", "config.edit", "wiki.edit", "alerts.ack", "audit.read", "data.correct"]       # ordre du registre
    assert perms.permissions_for("viewer") == ["data.read", "finance.read"]
    assert perms.permissions_for("ouvrier") == ["data.read", "alerts.ack"]                                  # l'ouvrier ne voit aucun euro
    assert [r for r in perms.ROLES if "config.edit" in perms.permissions_for(r)] == ["admin", "manager"]
    assert [r for r in perms.ROLES if "finance.read" in perms.permissions_for(r)] == ["admin", "manager", "viewer"]
    assert [r for r in perms.ROLES if "audit.read" in perms.permissions_for(r)] == ["admin"]                  # le journal d'audit : admin seul (NOTES_N §7.2)
    assert [r for r in perms.ROLES if "data.correct" in perms.permissions_for(r)] == ["admin", "manager"]       # corriger une valeur horaire (NOTES_N §7.4)


def test_unknown_role_has_no_permission_and_unknown_permission_is_an_error():
    assert perms.permissions_for("hacker") == [] and not perms.has_permission("hacker", "data.read")
    assert perms.has_permission("admin", "users.manage") and not perms.has_permission("viewer", "users.manage")
    with pytest.raises(KeyError):
        perms.has_permission("admin", "users.manage ")       # faute de frappe : jamais un refus ou un accès silencieux


def test_role_sort_key_follows_the_registry():
    assert sorted(["viewer", "zzz", "admin", "ouvrier", "manager"], key=perms.role_sort_key) == \
        ["admin", "manager", "ouvrier", "viewer", "zzz"]


def test_require_permission_validates_the_name_at_declaration_time():
    from flowmon.api.auth_deps import require_permission
    assert require_permission("data.read") is require_permission("data.read")    # même objet : FastAPI ne l'exécute qu'une fois
    with pytest.raises(ValueError, match="permission inconnue"):
        require_permission("data.raed")


def test_roles_of_the_code_are_seeded_by_the_migration_and_schema():
    migration = (ROOT / "db" / "migrations" / "002_auth.sql").read_text(encoding="utf-8")
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    for role in perms.ROLES:
        assert f"('{role}'," in migration, role
    # schema.sql (bases neuves) = migration 002 (bases existantes) : même contenu, sans l'en-tête de commentaire.
    body = migration.split("\n\n", 1)[1].strip()
    assert body in schema
    assert "CREATE TABLE IF NOT EXISTS app_user" in migration and "ON CONFLICT (code) DO NOTHING" in migration


# --------------------------------------------------------------------- limiteur de débit
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def make_limiter(**kw):
    clock = Clock()
    return LoginRateLimiter(clock=clock, **kw), clock


def test_five_failures_block_for_sixty_seconds():
    lim, clock = make_limiter()
    key = lim.key("10.0.0.1", "Alice@Example.be")
    for _ in range(4):
        lim.record_failure(key)
        assert lim.retry_after(key) == 0
    lim.record_failure(key)                                    # 5e échec
    assert lim.retry_after(key) == 60
    clock.now += 59.5
    assert lim.retry_after(key) == 1                           # arrondi au-dessus
    clock.now += 0.6
    assert lim.retry_after(key) == 0                           # blocage terminé
    for _ in range(4):                                         # nouveau cycle : 5 essais de nouveau
        lim.record_failure(key)
    assert lim.retry_after(key) == 0
    lim.record_failure(key)
    assert lim.retry_after(key) == 60


def test_success_resets_the_counter():
    lim, _ = make_limiter()
    key = lim.key("ip", "a@b.c")
    for _ in range(4):
        lim.record_failure(key)
    lim.record_success(key)
    for _ in range(4):
        lim.record_failure(key)
    assert lim.retry_after(key) == 0


def test_keys_are_per_ip_and_email_and_ignore_case():
    lim, _ = make_limiter()
    for _ in range(5):
        lim.record_failure(lim.key("1.1.1.1", "a@b.c"))
    assert lim.retry_after(lim.key("1.1.1.1", "  A@B.C ")) == 60      # même e-mail, casse et espaces ignorés
    assert lim.retry_after(lim.key("2.2.2.2", "a@b.c")) == 0          # autre adresse IP
    assert lim.retry_after(lim.key("1.1.1.1", "x@b.c")) == 0          # autre e-mail
    assert lim.retry_after(lim.key(None, "a@b.c")) == 0


def test_old_failures_do_not_accumulate():
    lim, clock = make_limiter()
    key = lim.key("ip", "a@b.c")
    for _ in range(4):
        lim.record_failure(key)
    clock.now += 16 * 60                                       # au-delà de la fenêtre de 15 minutes
    lim.record_failure(key)
    assert lim.retry_after(key) == 0
    for _ in range(3):
        lim.record_failure(key)
    assert lim.retry_after(key) == 0
    lim.record_failure(key)
    assert lim.retry_after(key) == 60


def test_limiter_memory_is_bounded():
    lim, clock = make_limiter(max_entries=100)
    for i in range(1000):
        clock.now += 1
        lim.record_failure(lim.key("ip", f"user{i}@x.y"))
    assert len(lim._entries) <= 100


# --------------------------------------------------------------------- réglages
def test_settings_defaults():
    s = AuthSettings.from_env({})
    assert (s.enabled, s.session_hours, s.cookie_secure, s.session_seconds) == (True, 168, False, 168 * 3600)


@pytest.mark.parametrize("raw,expected", [("off", False), ("OFF", False), ("0", False), ("false", False), ("on", True),
                                         ("1", True), ("", True), (" off ", False)])
def test_flowmon_auth_values(raw, expected):
    assert AuthSettings.from_env({"FLOWMON_AUTH": raw}).enabled is expected


def test_unreadable_settings_refuse_to_start_instead_of_guessing():
    for env in ({"FLOWMON_AUTH": "disabled"}, {"FLOWMON_AUTH": "of"}, {"FLOWMON_COOKIE_SECURE": "maybe"},
                {"FLOWMON_SESSION_HOURS": "abc"}, {"FLOWMON_SESSION_HOURS": "0"}, {"FLOWMON_SESSION_HOURS": "-5"}):
        with pytest.raises(SettingsError):
            AuthSettings.from_env(env)


def test_settings_cookie_and_duration():
    s = AuthSettings.from_env({"FLOWMON_COOKIE_SECURE": "1", "FLOWMON_SESSION_HOURS": "12"})
    assert s.cookie_secure is True and s.session_hours == 12 and s.session_seconds == 43200


# --------------------------------------------------------------------- garde ASGI (CSRF) : sans base
def _guarded_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from flowmon.api.middleware import ApiGuardMiddleware
    app = FastAPI()

    @app.api_route("/api/v1/auth/echo", methods=["GET", "POST", "PATCH", "DELETE", "PUT"])
    def echo():
        return {"ok": True}

    @app.api_route("/api/v1/zones", methods=["GET", "POST"])
    def zones():
        return {"ok": True}

    @app.post("/other")
    def other():
        return {"ok": True}
    app.add_middleware(ApiGuardMiddleware)
    return TestClient(app)


@pytest.mark.parametrize("method", ["post", "patch", "delete", "put"])
def test_mutating_requests_need_json_content_type(method):
    c = _guarded_client()
    for headers in ({}, {"Content-Type": "text/plain"}, {"Content-Type": "application/x-www-form-urlencoded"},
                    {"Content-Type": "multipart/form-data; boundary=x"}, {"Content-Type": "application/jsonx"}):
        r = c.request(method.upper(), "/api/v1/auth/echo", headers=headers, content=b"{}")
        assert r.status_code == 415, headers
        assert r.json() == {"detail": "Content-Type must be application/json", "code": "unsupported_media_type"}
    for ct in ("application/json", "application/json; charset=utf-8", "Application/JSON"):
        assert c.request(method.upper(), "/api/v1/auth/echo", headers={"Content-Type": ct}, content=b"{}").status_code == 200, ct


def test_get_and_non_api_paths_are_not_constrained():
    c = _guarded_client()
    assert c.get("/api/v1/zones").status_code == 200
    assert c.post("/other", content=b"x", headers={"Content-Type": "text/plain"}).status_code == 200


def test_account_responses_are_never_cached():
    c = _guarded_client()
    assert c.get("/api/v1/auth/echo").headers["cache-control"] == "no-store"
    assert "cache-control" not in c.get("/api/v1/zones").headers
