"""`flowmon load-project FICHIER` : installe une usine supplémentaire depuis un fichier YAML (l'usine pilote), sans passer par l'interface.

VRAIE base de test (TEST_DATABASE_URL, base VIDÉE, nom en `_test`). Le fichier testé est celui du dépôt : config/projects/usine_pilote.yaml.
"""
import os
from pathlib import Path

import psycopg
import psycopg.conninfo
import pytest
from psycopg.rows import dict_row

from flowmon import cli
from flowmon.config import read_config
from flowmon.loader import apply_config, apply_migrations

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL non défini (base de test PostgreSQL requise)")
ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "config" / "projects" / "usine_pilote.yaml"
TABLES = ("audit_log alert_notification alert alert_rule site_hours site_closure flow_source_event flow_source_reading flow_source_value flow_source "
          "storage_delivery storage_gauge storage_refill storage_reading measurement price_hourly sensor conversion tariff_period tariff flow entity "
          "zone price_series resource site config_load app_session app_user")


@pytest.fixture
def conn():
    name = psycopg.conninfo.conninfo_to_dict(URL).get("dbname") or ""
    assert name.endswith("_test"), f"refus de vider la base '{name}' : le nom doit finir par _test"
    with psycopg.connect(URL, autocommit=True) as c:
        apply_migrations(c)
        for row in c.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 'p\\_%'").fetchall():
            c.execute(f'DROP SCHEMA "{row[0]}" CASCADE')
        c.execute("DELETE FROM project")
        c.execute(f"TRUNCATE {TABLES.replace(' ', ', ')} RESTART IDENTITY CASCADE")
        with c.transaction():
            apply_config(c, read_config(ROOT / "config" / "usine_demo.yaml"))
        c.row_factory = dict_row                        # le loader lit des tuples ; les tests, des dictionnaires
        yield c


def run(*args):
    return cli.main(["--database-url", URL, *args])


def test_the_pilot_file_is_valid_and_has_no_simulated_sensor():
    cfg = read_config(PILOT)
    assert cfg["site"]["code"] == "usine_pilote"
    text = PILOT.read_text(encoding="utf-8")
    assert "simulated" not in text.replace("sans simulation", "").replace("simulation", "")      # aucun capteur simulé : `protocol: simulated`, `status: simulated`
    assert len(cfg["flows"]) == 37 and not cfg["price_series"]


def test_load_project_creates_a_separate_factory_then_reloads_it(conn, tmp_path, capsys):
    folder = tmp_path / "projects"
    assert run("load-project", str(PILOT), "--projects-dir", str(folder)) == 0
    assert "créé" in capsys.readouterr().out
    assert (folder / "usine_pilote.yaml").is_file()                                   # le fichier est copié dans le dossier des projets
    project = conn.execute("SELECT code, schema_name, config_file, is_default FROM project WHERE code = 'usine_pilote'").fetchone()
    assert project["schema_name"] == "p_usine_pilote" and not project["is_default"] and project["config_file"] == "usine_pilote.yaml"
    assert conn.execute('SELECT count(*) AS n FROM "p_usine_pilote".flow').fetchone()["n"] == 37
    assert conn.execute("SELECT count(*) AS n FROM public.flow").fetchone()["n"] > 0        # la démo (projet par défaut) n'est pas touchée
    assert run("load-project", str(PILOT), "--projects-dir", str(folder)) == 0                # recharger : sans effet, sans doublon
    assert "rechargé" in capsys.readouterr().out
    assert conn.execute("SELECT count(*) AS n FROM project WHERE code = 'usine_pilote'").fetchone()["n"] == 1


def test_load_project_refuses_the_default_project_and_a_missing_folder(conn, tmp_path, monkeypatch, capsys):
    assert run("load-project", str(ROOT / "config" / "usine_demo.yaml"), "--projects-dir", str(tmp_path)) == 1
    assert "projet par défaut" in capsys.readouterr().err
    monkeypatch.delenv("FLOWMON_PROJECTS_DIR", raising=False)
    assert run("load-project", str(PILOT)) == 1
    assert "dossier des projets" in capsys.readouterr().err
