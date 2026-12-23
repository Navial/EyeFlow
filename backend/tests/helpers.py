"""Outils communs aux tests : base de test, requêtes courtes, connexion à l'API, petites fabriques."""
import datetime as dt
import os
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
import yaml
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
JSON = {"Content-Type": "application/json"}          # exigé sur POST / PATCH / PUT / DELETE (protection CSRF), même sans corps


# ----------------------------------------------------------------------------- base de test
def check_test_db():
    """Les tests VIDENT la base visée : son nom doit finir par `_test`."""
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"


def drop_project_schemas(conn):
    for (name,) in conn.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
        conn.execute(f'DROP SCHEMA "{name}" CASCADE')


def sql(query, params=()):
    with psycopg.connect(URL, autocommit=True, row_factory=dict_row) as conn:
        cur = conn.execute(query, params or None)
        return cur.fetchall() if cur.description else []


def flow_id(conn, code):
    return conn.execute("SELECT flow_id FROM flow WHERE code = %s", (code,)).fetchone()[0]


def source_id(conn, code):
    return conn.execute("SELECT source_id FROM flow_source WHERE code = %s", (code,)).fetchone()[0]


def hourly(code):
    """Valeurs horaires écrites par une source : {heure UTC: quantité}."""
    return {r["ts"].astimezone(dt.timezone.utc): r["quantity"] for r in sql(
        "SELECT v.ts, v.quantity FROM flow_source_value v JOIN flow_source s USING (source_id) WHERE s.code = %s ORDER BY v.ts", (code,))}


def make_user(email, password="passe-de-test-1", role="viewer", status="active", **kw):
    from flowmon.auth.store import create_user
    with psycopg.connect(URL, autocommit=True) as conn:
        return create_user(conn, email=email, password=password, display_name=kw.pop("display_name", email.split("@")[0]),
                           role=role, status=status, **kw)


# ----------------------------------------------------------------------------- API et ligne de commande
def login(client, who):
    r = client.post("/api/v1/auth/login", json={"email": who[0], "password": who[1]})
    assert r.status_code == 200, r.text


def open_session(app, email, password):
    """Un nouveau navigateur, connecté."""
    from fastapi.testclient import TestClient
    client = TestClient(app)
    login(client, (email, password))
    return client


def call(client, method, url, body=None, status=200, headers=None):
    r = client.request(method, "/api/v1" + url, json=body, headers=headers if headers is not None else (None if method == "GET" else JSON))
    assert r.status_code == status, f"{method} {url} -> {r.status_code} {r.text[:600]}"
    return r.json() if r.content else None


def error_code(r, status):
    assert r.status_code == status, f"{r.status_code} {r.text}"
    return r.json().get("code")


def run_cli(capsys, *argv):
    from flowmon import cli
    code = cli.main(["--database-url", URL, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


# ----------------------------------------------------------------------------- fabriques
def demo_without_sources() -> dict:
    """La démo comme décor : ses flux, sans leurs `sources:`."""
    raw = yaml.safe_load((ROOT / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    for f in raw["flows"]:
        f.pop("sources", None)
    return raw


def sensor(code="s1", **extra):
    return {"code": code, "kind": "sensor", "protocol": "modbus", **extra}


def estimate(code, method, **params):
    return {"code": code, "kind": "estimate", "method": method, "params": params}


def october(day, hour, minute=0, second=0, month=10, year=2026):
    return dt.datetime(year, month, day, hour, minute, second, tzinfo=dt.timezone.utc)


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
