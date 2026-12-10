"""Entrée des données réelles, partie « API » (NOTES_O.md §15.1) : POST /ingest/readings (jeton), GET /sensors, jetons (routes et CLI), réglages capteur
des sources, audit sans secret, séparation des usines, limite de débit. Le calcul horaire est dans test_ingest.py.

VRAIE base PostgreSQL de test (`TEST_DATABASE_URL`, base VIDÉE, nom en `_test`). Décor : la démo SANS ses `sources:`, horloge de l'application figée au
mercredi 28 octobre 2026 12 h 30 UTC. Rien ne vient du simulateur : toutes les lectures sont posées par le test.
"""
import datetime as dt
import hashlib
import logging
import os
import shutil
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

from flowmon import audit, cli, ingest
from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
UTC = dt.timezone.utc
F1, F4 = "tableau_elec>osmoseur:elec", "tableau_elec>formeuse:elec"
ADMIN = ("ing-admin@example.test", "ing-admin-password")
PASSWORD = "ing-password-1"
JSON = {"Content-Type": "application/json"}
NOW = dt.datetime(2026, 10, 28, 12, 30, tzinfo=UTC)
CLOCK = [NOW]
TABLES = ("audit_log sensor_reading flow_source_day flow_source_event flow_source_reading flow_source_value flow_source storage_refill storage_reading "
          "measurement price_hourly sensor conversion tariff_period tariff flow entity zone price_series resource site config_load app_session app_user")

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from flowmon.api.app import create_app  # noqa: E402
from flowmon.auth.settings import AuthSettings  # noqa: E402
from flowmon.auth.store import create_user  # noqa: E402


def at(day, hour, minute=0, second=0, month=10, year=2026):
    return dt.datetime(year, month, day, hour, minute, second, tzinfo=UTC)


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(query, params or None).fetchall()


def _drop_project_schemas(conn):
    for (name,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
        conn.execute(f'DROP SCHEMA "{name}" CASCADE')
    conn.execute("DELETE FROM project WHERE NOT is_default")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    folder = tmp_path_factory.mktemp("ing")
    path = folder / "usine.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with psycopg.connect(URL, autocommit=True) as conn:
        apply_migrations(conn)
        _drop_project_schemas(conn)
        conn.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        create_user(conn, email=ADMIN[0], password=ADMIN[1], display_name="Admin", role="admin", status="active")
        for role in ("manager", "viewer", "ouvrier"):
            create_user(conn, email=f"ing-{role}@example.test", password=PASSWORD, display_name=role, role=role, status="active")
        with conn.transaction():
            apply_config(conn, read_config(path))
    yield create_app(URL, auth=AuthSettings(enabled=True), config_path=str(path))
    with psycopg.connect(URL, autocommit=True) as conn:
        _drop_project_schemas(conn)


def login(app, email, password):
    c = TestClient(app)                                   # sans `with` : le serveur (pool) est celui du client `admin`
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def admin(app):
    with TestClient(app) as c:
        assert c.post("/api/v1/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}).status_code == 200
        c.app.state.clock = lambda: CLOCK[0]             # après le démarrage : le lancement pose l'horloge réelle
        yield c


@pytest.fixture(scope="module")
def roles(app, admin):
    return {role: login(app, f"ing-{role}@example.test", PASSWORD) for role in ("manager", "viewer", "ouvrier")}


@pytest.fixture(scope="module")
def anon(app, admin):
    return TestClient(app)                                # aucun cookie : ne parle qu'avec un jeton


def call(client, method, url, body=None, status=200, headers=None):
    r = client.request(method, "/api/v1" + url, json=body, headers=headers if headers is not None else (None if method == "GET" else JSON))
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:600]}"
    return r.json() if r.content else None


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def push(anon, token, readings, status=200, url="/ingest/readings"):
    """Envoie `readings` [(capteur, instant, valeur)] avec un jeton."""
    body = {"readings": [{"sensor": c, "ts": t.isoformat() if isinstance(t, dt.datetime) else t, "value": v} for c, t, v in readings]}
    r = anon.post("/api/v1" + url, json=body, headers=bearer(token))
    assert r.status_code == status, f"{url} -> {r.status_code} {r.text[:600]}"
    return r.json()


@pytest.fixture(scope="module")
def token(admin):
    made = call(admin, "POST", "/ingest/tokens", {"name": "Collecteur de test"}, 201)
    return made["token"]


def hourly(code):
    return {r["ts"].astimezone(UTC): r["quantity"] for r in sql(
        "SELECT v.ts, v.quantity FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = %s ORDER BY v.ts", (code,))}


def sensor_source(admin, flow, code, sensor=None, project=None, **extra):
    q = f"?project={project}" if project else ""
    body = {"code": code, "kind": "sensor", "stale_after_hours": 3, "sensor": {"protocol": "other", "model": "Compteur d'essai", **(sensor or {})}, **extra}
    return call(admin, "POST", f"/flows/{flow}/sources{q}", body, 201)


# ============================================================================ jetons : routes
@needs_db
def test_creating_a_token_returns_the_secret_once_and_stores_only_its_hash(admin):
    made = call(admin, "POST", "/ingest/tokens", {"name": "  Home Assistant  "}, 201)
    secret = made.pop("token")
    assert secret.startswith("fmi_") and len(secret) == 47 and made["prefix"] == secret[:8]
    assert made["name"] == "Home Assistant" and made["last_used_at"] is None and made["revoked_at"] is None and made["created_at"]
    assert set(made) == {"id", "name", "prefix", "created_at", "created_by", "created_by_name", "last_used_at", "revoked_at"}
    assert admin.post("/api/v1/ingest/tokens", json={"name": "autre"}).headers["cache-control"] == "no-store"
    row = sql("SELECT * FROM ingest_token WHERE token_id = %s", (made["id"],))[0]
    assert row["token_hash"] == hashlib.sha256(secret.encode()).hexdigest() and row["project"] == "usine_demo" and row["prefix"] == secret[:8]
    assert secret not in "|".join(str(v) for v in row.values())
    listed = call(admin, "GET", "/ingest/tokens")
    assert all("token" not in t and "token_hash" not in t for t in listed)
    assert [t["id"] for t in listed] == sorted((t["id"] for t in listed), reverse=True) and made["id"] in {t["id"] for t in listed}
    for table, column in (("audit_log", "details::text"), ("audit_log", "target_label"), ("app_session", "token_hash")):
        assert sql(f"SELECT count(*) AS n FROM {table} WHERE {column} LIKE %s", (f"%{secret}%",))[0]["n"] == 0


@needs_db
def test_token_routes_need_config_edit_and_a_valid_name(admin, roles):
    for role in ("viewer", "ouvrier"):
        call(roles[role], "GET", "/ingest/tokens", None, 403)
        call(roles[role], "POST", "/ingest/tokens", {"name": "x"}, 403)
        call(roles[role], "DELETE", "/ingest/tokens/1", None, 403)
    call(roles["manager"], "GET", "/ingest/tokens")                                       # config.edit : admin et manager
    created = call(roles["manager"], "POST", "/ingest/tokens", {"name": "Posé par le manager"}, 201)
    call(roles["manager"], "DELETE", f"/ingest/tokens/{created['id']}", None, 204)
    call(admin, "POST", "/ingest/tokens", {"name": "   "}, 422)
    call(admin, "POST", "/ingest/tokens", {"name": "x" * 81}, 422)
    call(admin, "POST", "/ingest/tokens", {}, 422)
    call(admin, "POST", "/ingest/tokens", {"name": "ok", "project": "autre"}, 422)
    assert admin.post("/api/v1/ingest/tokens", content="name=x", headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 415
    assert call(admin, "DELETE", "/ingest/tokens/999999", None, 404)["code"] == "unknown_token"


@needs_db
def test_revoking_keeps_the_token_in_the_list_and_is_idempotent(admin, anon):
    made = call(admin, "POST", "/ingest/tokens", {"name": "À révoquer"}, 201)
    assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(made["token"])).status_code == 200
    mark = sql("SELECT max(audit_id) AS m FROM audit_log")[0]["m"]
    call(admin, "DELETE", f"/ingest/tokens/{made['id']}", None, 204)
    after = {t["id"]: t for t in call(admin, "GET", "/ingest/tokens")}[made["id"]]
    assert after["revoked_at"] is not None and after["last_used_at"] is not None
    call(admin, "DELETE", f"/ingest/tokens/{made['id']}", None, 204)                    # déjà révoqué : rien de plus
    entries = sql("SELECT action, target_type, target_code, target_label, details, source, project_code FROM audit_log WHERE audit_id > %s ORDER BY audit_id", (mark,))
    assert [e["action"] for e in entries] == ["config.ingest_token_revoke"]
    assert entries[0]["details"] == {"id": made["id"], "name": "À révoquer", "prefix": made["prefix"]} and entries[0]["project_code"] == "usine_demo"
    assert made["token"] not in str(entries)
    r = anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(made["token"]))
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"


@needs_db
def test_token_create_is_audited_with_name_and_prefix_never_the_secret(admin):
    mark = sql("SELECT max(audit_id) AS m FROM audit_log")[0]["m"]
    made = call(admin, "POST", "/ingest/tokens", {"name": "Audité"}, 201)
    entry = sql("SELECT * FROM audit_log WHERE audit_id > %s", (mark,))
    assert len(entry) == 1 and entry[0]["action"] == "config.ingest_token_create" and entry[0]["category"] == "config" and entry[0]["actor_email"] == ADMIN[0]
    assert entry[0]["details"] == {"id": made["id"], "name": "Audité", "prefix": made["prefix"]} and entry[0]["source"] == "api"
    assert made["token"] not in str(entry) and entry[0]["target_type"] == "ingest_token" and entry[0]["target_code"] == str(made["id"])
    assert "config.ingest_token_create" in audit.ACTIONS and "config.ingest_token_revoke" in audit.ACTIONS
    with pytest.raises(ValueError, match="secret"):                                       # le garde-fou de l'audit refuse une clé qui ressemble à un secret
        audit.record(None, None, "config.ingest_token_create", details={"token": "x"})


# ============================================================================ POST /ingest/readings : accès
@needs_db
def test_every_missing_bad_unknown_or_revoked_token_gets_the_same_401(admin, anon, token):
    unknown = "fmi_" + "A" * 43
    bodies = []
    for headers in ({}, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"}, {"Authorization": "Bearer nope"}, {"Authorization": "Bearer " + "x" * 5000},
                    {"Authorization": f"Bearer {unknown}"}, {"Authorization": f"Bearer {token[:-1]}"}, {"Authorization": f"bearer {token}x"}):
        r = anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=headers)
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer", headers
        bodies.append(r.json())
    assert all(b == {"detail": "Invalid or missing ingestion token", "code": "invalid_token"} for b in bodies)
    r = admin.post("/api/v1/ingest/readings", json={"readings": []})                         # un compte connecté (cookie) n'est PAS un jeton
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"
    assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers={**bearer(token), "Cookie": "flowmon_session=abc"}).status_code == 200
    assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(token)).json() == {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": []}
    r = anon.post("/api/v1/ingest/readings", content="readings=1", headers={**bearer(token), "Content-Type": "text/plain"})
    assert r.status_code == 415
    assert anon.post("/api/v1/ingest/readings", json={"readings": "x"}, headers=bearer(token)).status_code == 422
    assert anon.post("/api/v1/ingest/readings", json={}, headers=bearer(token)).status_code == 422
    assert anon.post("/api/v1/ingest/readings", json={"readings": [], "extra": 1}, headers=bearer(token)).status_code == 422


@needs_db
def test_the_token_is_only_accepted_by_the_ingestion_route_and_updates_last_used_at(admin, anon, token):
    for path in ("/sensors", "/site", "/ingest/tokens", "/resources"):
        assert anon.get("/api/v1" + path, headers=bearer(token)).status_code == 401, path
    listed = {t["prefix"]: t for t in call(admin, "GET", "/ingest/tokens")}
    used = listed[token[:8]]["last_used_at"]
    assert used is not None
    CLOCK[0] = NOW + dt.timedelta(minutes=7)
    try:
        assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(token)).status_code == 200
        newer = {t["prefix"]: t for t in call(admin, "GET", "/ingest/tokens")}[token[:8]]["last_used_at"]
        assert dt.datetime.fromisoformat(newer) == NOW + dt.timedelta(minutes=7)
    finally:
        CLOCK[0] = NOW


# ============================================================================ POST /ingest/readings : lots
@needs_db
def test_a_batch_is_accepted_line_by_line_and_the_hours_reach_the_flow_values(admin, anon, token):
    sensor_source(admin, F4, "cpt_idx", {"nature": "index", "factor": 2})
    sensor_source(admin, F1, "cpt_deb", {"nature": "rate", "max_gap_minutes": 30})
    out = push(anon, token, [("cpt_idx", at(28, 8), 1000.0), ("cpt_idx", at(28, 9), 1010.0), ("cpt_idx", at(28, 10), 1030.0), ("cpt_idx", at(28, 11), 1031.5),
                             ("cpt_deb", at(28, 9, 0), 4.0), ("cpt_deb", at(28, 9, 30), 8.0), ("cpt_deb", at(28, 10, 0), 8.0)])
    assert out == {"accepted": 7, "duplicates": 0, "updated": 0, "rejected": []}
    assert hourly("cpt_idx") == {at(28, 8): 20.0, at(28, 9): 40.0, at(28, 10): 3.0}               # x 2 (facteur) ; 11 h -> 12 h incomplète
    assert hourly("cpt_deb") == {at(28, 9): 6.0}
    ref = sql("""SELECT m.ts, m.quantity, m.quality, m.origin, s.code AS source FROM measurement m JOIN flow f USING (flow_id)
                 JOIN flow_source s ON s.source_id = m.source_id WHERE f.code = %s ORDER BY m.ts""", (F4,))
    assert [(r["quantity"], r["quality"], r["origin"], r["source"]) for r in ref] == [(20.0, 0, "sensor", "cpt_idx"), (40.0, 0, "sensor", "cpt_idx"), (3.0, 0, "sensor", "cpt_idx")]
    listed = call(admin, "GET", f"/flows/{F4}/sources?from=2026-10-28&to=2026-10-29")
    src = {s["code"]: s for s in listed["sources"]}["cpt_idx"]
    assert src["stats"]["hours"] == 3 and src["stats"]["total"] == 63.0 and src["sensor"]["nature"] == "index" and src["sensor"]["factor"] == 2
    assert listed["current_reference"] == "cpt_idx" and listed["reference_shares"]["sensor"] == 1.0
    totals = call(admin, "GET", f"/totals?flows={F4}&from=2026-10-28&to=2026-10-29")["rows"][0]           # la valeur est visible dans les lectures de l'application
    assert totals["flow_code"] == F4 and totals["total"] == 63.0 and totals["hours"] == 3
    series = call(admin, "GET", f"/series?flows={F4}&from=2026-10-28&to=2026-10-29")["series"][0]
    assert [p[1] if isinstance(p, list) else p.get("v", p.get("quantity")) for p in series["points"]] == [20.0, 40.0, 3.0]
    assert sql("SELECT count(*) AS n FROM measurement WHERE source_id IS NULL")[0]["n"] == 0


@needs_db
def test_replays_and_corrections_are_counted_and_nothing_is_rewritten(admin, anon, token):
    stored = sql("SELECT sensor_id, ts, value, received_at FROM sensor_reading ORDER BY sensor_id, ts")
    CLOCK[0] = NOW + dt.timedelta(minutes=3)
    try:
        same = push(anon, token, [("cpt_idx", at(28, 9), 1010.0), ("cpt_idx", at(28, 10), 1030.0)])
    finally:
        CLOCK[0] = NOW
    assert same == {"accepted": 0, "duplicates": 2, "updated": 0, "rejected": []}
    assert sql("SELECT sensor_id, ts, value, received_at FROM sensor_reading ORDER BY sensor_id, ts") == stored                  # un rejeu n'écrit rien
    out = push(anon, token, [("cpt_idx", at(28, 10), 1025.0), ("cpt_idx", at(28, 12, 0), 1040.0)])
    assert out["updated"] == 1 and out["accepted"] == 1
    values = hourly("cpt_idx")
    assert values[at(28, 9)] == 30.0 and values[at(28, 10)] == 2 * (1031.5 - 1025.0)


@needs_db
def test_every_rejection_reason_and_a_partly_invalid_batch(admin, anon, token):
    level = sql("SELECT code FROM sensor WHERE entity_code IS NOT NULL ORDER BY code")[0]["code"]
    sensor_source(admin, "tableau_elec>compresseur:elec", "cpt_sim", {"protocol": "simulated"})
    now = CLOCK[0]
    batch = [
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat(), "value": 900.0},                         # 0 : valide
        {"sensor": "inconnu", "ts": at(28, 6).isoformat(), "value": 1},                              # 1
        {"sensor": level, "ts": at(28, 6).isoformat(), "value": 1},                                  # 2 : capteur de niveau SIMULÉ d'un stock
        {"sensor": "cpt_sim", "ts": at(28, 6).isoformat(), "value": 1},                              # 3 : capteur simulé
        {"sensor": "cpt_idx", "ts": "2026-10-28T06:00:00", "value": 1},                              # 4 : sans fuseau
        {"sensor": "cpt_idx", "ts": "hier", "value": 1},                                             # 5
        {"sensor": "cpt_idx", "value": 1},                                                           # 6 : ts absent
        {"sensor": "cpt_idx", "ts": (now + dt.timedelta(minutes=6)).isoformat(), "value": 1},        # 7 : futur
        {"sensor": "cpt_idx", "ts": (now - dt.timedelta(days=401)).isoformat(), "value": 1},         # 8 : trop ancien
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat(), "value": -1},                             # 9 : index négatif
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat(), "value": "12"},                           # 10 : texte
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat(), "value": True},                           # 11 : booléen
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat()},                                          # 12 : valeur absente
        {"sensor": "cpt_idx", "ts": at(28, 6).isoformat(), "value": None},                           # 13
        "n'importe quoi",                                                                            # 14 : pas un objet
        {"sensor": 12, "ts": at(28, 6).isoformat(), "value": 1},                                     # 15
        {"sensor": "cpt_idx", "ts": (now + dt.timedelta(minutes=4)).isoformat(), "value": 1040.0},   # 16 : futur toléré (5 min)
    ]
    r = anon.post("/api/v1/ingest/readings", json={"readings": batch}, headers=bearer(token))
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["accepted"], out["duplicates"], out["updated"]) == (2, 0, 0)
    reasons = {x["index"]: (x["sensor"], x["reason"]) for x in out["rejected"]}
    assert reasons == {1: ("inconnu", "unknown_sensor"), 2: (level, "not_ingestable"), 3: ("cpt_sim", "not_ingestable"), 4: ("cpt_idx", "bad_ts"),
                       5: ("cpt_idx", "bad_ts"), 6: ("cpt_idx", "bad_ts"), 7: ("cpt_idx", "future_ts"), 8: ("cpt_idx", "too_old"), 9: ("cpt_idx", "bad_value"),
                       10: ("cpt_idx", "bad_value"), 11: ("cpt_idx", "bad_value"), 12: ("cpt_idx", "bad_value"), 13: ("cpt_idx", "bad_value"),
                       14: (None, "unknown_sensor"), 15: (None, "unknown_sensor")}
    assert [x["index"] for x in out["rejected"]] == sorted(reasons)
    nan = anon.post("/api/v1/ingest/readings", content='{"readings": [{"sensor": "cpt_idx", "ts": "2026-10-28T05:00:00Z", "value": NaN}, '
                    '{"sensor": "cpt_idx", "ts": "2026-10-28T05:00:00Z", "value": Infinity}]}', headers={**bearer(token), **JSON})
    assert nan.status_code == 200 and [x["reason"] for x in nan.json()["rejected"]] == ["bad_value", "bad_value"]
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code IN ('cpt_sim', %s)", (level,))[0]["n"] == 0


@needs_db
def test_a_batch_of_5000_is_accepted_and_5001_is_refused_whole(admin, anon, token):
    sensor_source(admin, "tableau_elec>chaudiere:elec", "cpt_big", {"nature": "rate", "max_gap_minutes": 5})
    start = at(1, 0, month=10)
    full = [("cpt_big", start + dt.timedelta(seconds=10 * i), float(i % 7)) for i in range(5000)]
    out = push(anon, token, full)
    assert out["accepted"] == 5000 and out["rejected"] == []
    r = anon.post("/api/v1/ingest/readings", json={"readings": [{"sensor": "cpt_big", "ts": (start + dt.timedelta(days=2, seconds=i)).isoformat(), "value": 1.0}
                                                                for i in range(5001)]}, headers=bearer(token))
    assert r.status_code == 413 and r.json()["code"] == "batch_too_large"
    assert sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'cpt_big'")[0]["n"] == 5000      # rien écrit par le lot refusé


@needs_db
def test_the_rate_limit_is_per_token_with_retry_after(admin, anon, app):
    first = call(admin, "POST", "/ingest/tokens", {"name": "limité 1"}, 201)["token"]
    second = call(admin, "POST", "/ingest/tokens", {"name": "limité 2"}, 201)["token"]
    clock = [1000.0]
    saved = app.state.ingest_limiter
    app.state.ingest_limiter = ingest.RateLimiter(limit=3, window=60.0, clock=lambda: clock[0])
    try:
        for _ in range(3):
            assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(first)).status_code == 200
        r = anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(first))
        assert r.status_code == 429 and r.json()["code"] == "rate_limited" and 1 <= int(r.headers["retry-after"]) <= 60
        assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(second)).status_code == 200      # l'autre jeton n'est pas touché
        assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer("fmi_" + "B" * 43)).status_code == 401
        clock[0] += 61
        assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(first)).status_code == 200
    finally:
        app.state.ingest_limiter = saved
    assert ingest.RATE_LIMIT_CALLS == 60 and ingest.RATE_LIMIT_WINDOW == 60.0                    # 60 appels par minute par défaut


@needs_db
def test_a_secret_never_shows_up_in_the_logs(admin, anon, caplog):
    made = call(admin, "POST", "/ingest/tokens", {"name": "journaux"}, 201)
    secret = made["token"]
    with caplog.at_level(logging.DEBUG):
        anon.post("/api/v1/ingest/readings", json={"readings": [{"sensor": "cpt_idx", "ts": at(28, 5).isoformat(), "value": 1.0}]}, headers=bearer(secret))
        anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(secret[:-1] + "Z"))
        call(admin, "DELETE", f"/ingest/tokens/{made['id']}", None, 204)
        anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(secret))
    assert secret not in caplog.text and ingest.hash_secret(secret) not in caplog.text


# ============================================================================ GET /sensors
@needs_db
def test_sensors_list_keeps_its_fields_and_adds_the_reception_state(admin, anon, token, roles):
    CLOCK[0] = at(28, 12, 30)
    sensor_source(admin, "tableau_elec>premousseur:elec", "cpt_never", {"nature": "rate"})
    sensor_source(admin, "tableau_elec>osmoseur:elec", "cpt_silent", stale_after_hours=2)
    push(anon, token, [("cpt_silent", at(28, 7), 5.0)])
    rows = {r["code"]: r for r in call(roles["viewer"], "GET", "/sensors")}                         # data.read suffit
    old_keys = {"code", "model", "protocol", "status", "installed_at", "notes", "flow_code", "measurement_mode", "level_entity", "level_resource",
                "last_ts", "last_origin", "hours_since_last"}
    new_keys = {"unit", "nature", "factor", "rollover", "max_gap_minutes", "ingestable", "last_reading", "reading_count", "last_hour", "state", "source_code",
                "kind"}
    names_keys = {"from_name", "from_names", "to_name", "to_names", "level_entity_name", "level_entity_names"}
    assert old_keys | new_keys | names_keys == set(rows["cpt_idx"])
    idx = rows["cpt_idx"]
    assert idx["flow_code"] == F4 and idx["unit"] == "kWh" and idx["nature"] == "index" and idx["factor"] == 2 and idx["rollover"] is None
    assert idx["max_gap_minutes"] == 15 and idx["ingestable"] is True and idx["state"] == "ok" and idx["source_code"] == "cpt_idx"
    assert idx["reading_count"] >= 5 and idx["last_reading"]["value"] == 1040.0 and idx["last_reading"]["ts"].startswith("2026-10-28T13:34")
    assert idx["last_reading"]["received_at"].startswith("2026-10-28T13:30")
    assert idx["last_hour"].startswith("2026-10-28T12:00")                                           # heure locale (UTC+1) : la dernière heure agrégée est 11 h UTC
    assert idx["from_name"] and idx["to_name"] and idx["level_entity_name"] is None       # le capteur d'un flux dit entre quels équipements il mesure
    assert rows["cpt_never"]["state"] == "never" and rows["cpt_never"]["reading_count"] == 0 and rows["cpt_never"]["last_reading"] is None
    assert rows["cpt_never"]["last_hour"] is None and rows["cpt_never"]["nature"] == "rate"
    assert rows["cpt_silent"]["state"] == "silent"                                                    # 7 h, il y a plus de 2 h (stale_after_hours de sa source)
    sim = rows["cpt_sim"]
    assert sim["ingestable"] is False and sim["state"] is None and sim["last_reading"] is None
    level = next(r for r in rows.values() if r["level_entity"])
    assert level["ingestable"] is False and level["state"] is None and level["nature"] is None and level["flow_code"] is None
    assert level["level_entity_name"] and level["from_name"] is None and level["to_name"] is None       # un capteur de niveau dit de quel stock il vient
    assert level["kind"] == "level" and idx["kind"] == "flow" and level["factor"] is None                  # capteur de niveau simulé : rien à régler
    CLOCK[0] = NOW


# ============================================================================ réglages capteur dans l'API des sources
@needs_db
def test_the_reception_settings_are_part_of_the_source_contract(admin):
    made = sensor_source(admin, "tableau_elec>formeuse:elec", "cpt_set", {"nature": "index", "factor": 0.001, "rollover": 99999, "max_gap_minutes": 20})
    assert made["sensor"]["nature"] == "index" and made["sensor"]["factor"] == 0.001 and made["sensor"]["rollover"] == 99999 and made["sensor"]["max_gap_minutes"] == 20
    default = sensor_source(admin, "tableau_elec>formeuse:elec", "cpt_def")
    assert {k: default["sensor"][k] for k in ("nature", "factor", "rollover", "max_gap_minutes")} == {"nature": "index", "factor": 1, "rollover": None, "max_gap_minutes": 15}
    bad = {"nature": "pulses", "factor": 0, "rollover": -1, "max_gap_minutes": 0}
    for field, value in bad.items():
        r = call(admin, "POST", f"/flows/{F4}/sources", {"code": f"x_{field}", "kind": "sensor", "sensor": {"protocol": "other", field: value}}, 422)
        assert r["code"] == "source_invalid" and any(field in e for e in r["errors"]), (field, r)
    r = call(admin, "POST", f"/flows/{F4}/sources", {"code": "x_rate_rollover", "kind": "sensor", "sensor": {"protocol": "other", "nature": "rate", "rollover": 100}}, 422)
    assert r["code"] == "source_invalid" and any("rollover" in e for e in r["errors"])
    for field, value in (("factor", "2"), ("max_gap_minutes", 2.5), ("max_gap_minutes", "15"), ("factor", True)):
        assert call(admin, "POST", f"/flows/{F4}/sources", {"code": "x_type", "kind": "sensor", "sensor": {"protocol": "other", field: value}}, 422)["code"] == "validation_error"
    assert sql("SELECT count(*) AS n FROM sensor WHERE code LIKE 'x\\_%'")[0]["n"] == 0
    call(admin, "POST", f"/flows/{F4}/sources", {"code": "est_x", "kind": "estimate", "method": "fixed_rate", "params": {"quantity_per_hour": 1}, "sensor": {"protocol": "other"}}, 422)


@needs_db
def test_changing_the_settings_recomputes_the_hours_and_is_audited_without_the_connection(admin, anon, token):
    sensor_source(admin, "tableau_elec>compresseur:elec", "cpt_chg", {"factor": 1})
    push(anon, token, [("cpt_chg", at(27, 6), 0.0), ("cpt_chg", at(27, 7), 10.0), ("cpt_chg", at(27, 8), 25.0)])
    assert hourly("cpt_chg") == {at(27, 6): 10.0, at(27, 7): 15.0}
    mark = sql("SELECT max(audit_id) AS m FROM audit_log")[0]["m"]
    r = call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"factor": 10, "connection": {"password": "ne-pas-journaliser"}}})
    assert r["sensor"]["factor"] == 10
    assert hourly("cpt_chg") == {at(27, 6): 100.0, at(27, 7): 150.0}
    ref = sql("SELECT m.quantity FROM measurement m JOIN flow f USING (flow_id) WHERE f.code = 'tableau_elec>compresseur:elec' ORDER BY ts")
    assert [x["quantity"] for x in ref] == [100.0, 150.0]
    entry = sql("SELECT details FROM audit_log WHERE audit_id > %s AND action = 'config.source_edit'", (mark,))[0]["details"]
    assert entry["changes"]["sensor_factor"] == [1, 10] and "ne-pas-journaliser" not in str(entry) and "connection" not in str(entry)
    call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"nature": "rate", "rollover": None, "max_gap_minutes": 30}})
    assert hourly("cpt_chg") == {}                                                                      # en débit avec 30 min : des lectures horaires ne couvrent pas l'heure, aucune valeur (jamais 0)
    call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"max_gap_minutes": 60}})
    assert hourly("cpt_chg") == {at(27, 6): 0.0, at(27, 7): 100.0, at(27, 8): 250.0}                  # à 60 min : chaque lecture tient toute son heure (valeur x 10, un débit)
    call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"nature": "index", "max_gap_minutes": 15}})
    assert hourly("cpt_chg") == {at(27, 6): 100.0, at(27, 7): 150.0}
    call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"rollover": 5}}, 200)
    call(admin, "PUT", "/sources/cpt_chg", {"sensor": {"nature": "rate"}}, 422)                        # un rebouclage déclaré n'a pas de sens pour un débit


# ============================================================================ séparation des usines
@needs_db
def test_a_token_only_reaches_its_own_factory_and_dies_with_it(admin, anon, token):
    made = call(admin, "POST", "/projects", {"name": "Usine B", "copy_from": "usine_demo", "copy_resources": True}, 201)
    code = made["code"]
    call(admin, "POST", f"/zones?project={code}", {"code": "zone_b", "name": "Zone B"}, 201)
    for entity in ("source_b", "machine_b"):
        call(admin, "POST", f"/entities?project={code}", {"code": entity, "name": entity, "zone": "zone_b"}, 201)
    flow_b = call(admin, "POST", f"/flows?project={code}", {"from_entity": "source_b", "to_entity": "machine_b", "resource": "elec"}, 201)["code"]
    sensor_source(admin, flow_b, "cpt_b_only", {"nature": "index"}, project=code)
    token_b = call(admin, "POST", f"/ingest/tokens?project={code}", {"name": "Collecteur B"}, 201)["token"]
    assert [t["name"] for t in call(admin, "GET", f"/ingest/tokens?project={code}")] == ["Collecteur B"]
    assert "Collecteur B" not in [t["name"] for t in call(admin, "GET", "/ingest/tokens")]
    assert sql("SELECT project FROM ingest_token WHERE prefix = %s", (token_b[:8],))[0]["project"] == code
    readings = [("cpt_idx", at(26, 6), 1.0), ("cpt_b_only", at(26, 6), 1.0)]
    out_a = push(anon, token, readings)                                                                   # jeton de l'usine A
    assert [(x["sensor"], x["reason"]) for x in out_a["rejected"]] == [("cpt_b_only", "unknown_sensor")] and out_a["accepted"] == 1
    out_b = push(anon, token_b, readings)                                                                 # jeton de l'usine B (`?project=` ignoré)
    assert [(x["sensor"], x["reason"]) for x in out_b["rejected"]] == [("cpt_idx", "unknown_sensor")] and out_b["accepted"] == 1
    out_b2 = push(anon, token_b, [("cpt_b_only", at(26, 7), 2.0)], url=f"/ingest/readings?project=usine_demo")
    assert out_b2["accepted"] == 1 and out_b2["rejected"] == []
    n_b = sql(f'SELECT count(*) AS n FROM "p_{code}".sensor_reading')[0]["n"]
    n_a_before = sql("SELECT count(*) AS n FROM sensor_reading r JOIN sensor s USING (sensor_id) WHERE s.code = 'cpt_b_only'")[0]["n"]
    assert n_b == 2 and n_a_before == 0
    assert hourly_b(code, "cpt_b_only") == {at(26, 6): 1.0}
    call(admin, "POST", f"/projects/{code}/delete", {"confirm": code, "password": ADMIN[1]}, 204)
    assert sql("SELECT count(*) AS n FROM ingest_token WHERE project = %s", (code,))[0]["n"] == 0
    r = anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(token_b))
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"


def hourly_b(code, source):
    return {r["ts"].astimezone(UTC): r["quantity"] for r in sql(
        f'SELECT v.ts, v.quantity FROM "p_{code}".flow_source_value v JOIN "p_{code}".flow_source s USING (source_id) WHERE s.code = %s', (source,))}


# ============================================================================ ligne de commande
@needs_db
def test_cli_create_list_revoke_and_the_token_works_on_the_api(admin, anon, capsys):
    base = ["--database-url", URL, "ingest-token"]
    assert cli.main([*base, "create", "--name", "Collecteur CLI"]) == 0
    out = capsys.readouterr().out
    secret = next(line for line in out.splitlines() if line.startswith("fmi_"))
    assert len(secret) == 47 and "ne sera plus jamais affiché" in out
    assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(secret)).status_code == 200
    assert cli.main([*base, "list"]) == 0
    listing = capsys.readouterr().out
    assert "Collecteur CLI" in listing and secret[:8] in listing and secret not in listing and "actif" in listing
    token_id = sql("SELECT token_id FROM ingest_token WHERE prefix = %s", (secret[:8],))[0]["token_id"]
    assert cli.main([*base, "revoke", str(token_id)]) == 0
    assert "révoqué" in capsys.readouterr().out
    assert anon.post("/api/v1/ingest/readings", json={"readings": []}, headers=bearer(secret)).status_code == 401
    assert cli.main([*base, "revoke", str(token_id)]) == 0 and "déjà révoqué" in capsys.readouterr().out
    assert cli.main([*base, "revoke", "999999"]) == 1 and "inconnu" in capsys.readouterr().err
    assert cli.main([*base, "create", "--name", "   "]) == 1 and "--name" in capsys.readouterr().err
    assert cli.main([*base, "list", "--project", "n_existe_pas"]) == 1 and "projet inconnu" in capsys.readouterr().err
    entries = sql("SELECT action, source, actor_id, details, ip FROM audit_log WHERE source = 'cli' AND action LIKE 'config.ingest_token%' ORDER BY audit_id")
    assert [(e["action"], e["actor_id"], e["ip"]) for e in entries] == [("config.ingest_token_create", None, None), ("config.ingest_token_revoke", None, None)]
    assert secret not in str(entries) and entries[0]["details"]["name"] == "Collecteur CLI"
    assert cli.main([*base, "list", "--project", "usine_demo"]) == 0
    assert secret not in capsys.readouterr().out


# ============================================================================ rien d'ouvert par oubli
@needs_db
def test_only_the_ingestion_route_takes_a_token_and_every_other_new_route_needs_a_session(app, anon):
    paths = app.openapi()["paths"]
    assert "/api/v1/ingest/readings" in paths and "/api/v1/ingest/tokens" in paths and "/api/v1/ingest/tokens/{token_id}" in paths
    for method, url in (("get", "/api/v1/ingest/tokens"), ("post", "/api/v1/ingest/tokens"), ("delete", "/api/v1/ingest/tokens/1"), ("get", "/api/v1/sensors")):
        r = anon.request(method.upper(), url, json={"name": "x"} if method == "post" else None, headers=JSON if method != "get" else None)
        assert r.status_code == 401 and r.json()["code"] == "not_authenticated", (method, url, r.text)
