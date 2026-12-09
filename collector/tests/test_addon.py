"""Le module complémentaire HA reste cohérent avec le package : copie à jour, version, options connues, fins de ligne LF, aucun secret."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

import flowmon_collector
from flowmon_collector import settings

COLLECTOR = Path(__file__).resolve().parents[1]
ADDON = COLLECTOR / "ha-addon" / "flowmon_collector"
REPO = COLLECTOR.parent


def test_addon_copy_is_identical_to_the_package():
    source = {p.name: p.read_bytes() for p in (COLLECTOR / "flowmon_collector").glob("*.py")}
    copy = {p.name: p.read_bytes() for p in (ADDON / "flowmon_collector").glob("*.py")}
    assert copy == source, "copie du module complémentaire périmée : lancer `python collector/sync_addon.py`"


def test_addon_config_matches_the_package():
    yaml = pytest.importorskip("yaml")
    config = yaml.safe_load((ADDON / "config.yaml").read_text(encoding="utf-8"))
    assert config["version"] == flowmon_collector.__version__
    assert config["homeassistant_api"] is True and config["init"] is False and "image" not in config
    known = set(re.findall(r"^  ([a-z_]+) ", settings.__doc__, re.M))
    assert set(config["schema"]) <= known, set(config["schema"]) - known
    assert set(config["options"]) <= set(config["schema"])
    for lang in ("fr", "en"):
        tr = yaml.safe_load((ADDON / "translations" / f"{lang}.yaml").read_text(encoding="utf-8"))
        assert set(tr["configuration"]) == set(config["schema"])


def test_repository_file_is_at_the_root_and_no_other_config_file_confuses_the_supervisor():
    yaml = pytest.importorskip("yaml")
    assert yaml.safe_load((REPO / "repository.yaml").read_text(encoding="utf-8"))["name"]
    found = [p for p in COLLECTOR.rglob("config.*") if p.suffix in (".yaml", ".yml", ".json") and "__pycache__" not in p.parts]
    assert found == [ADDON / "config.yaml"]


def test_addon_files_use_lf_and_hold_no_secret():
    for path in [p for p in ADDON.rglob("*") if p.is_file() and "__pycache__" not in p.parts] + [REPO / "repository.yaml"]:
        data = path.read_bytes()
        assert b"\r\n" not in data, f"CRLF dans {path}"
        assert not re.search(rb"fmi_[A-Za-z0-9_-]{43}", data), f"jeton dans {path}"
    assert (ADDON / "run.sh").read_bytes().startswith(b"#!/command/with-contenv bashio\n")
