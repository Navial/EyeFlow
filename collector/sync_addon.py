#!/usr/bin/env python3
"""Recopie le package `collector/flowmon_collector` dans le module complémentaire (`collector/ha-addon/flowmon_collector/flowmon_collector`).

Pourquoi une copie : le Supervisor de Home Assistant construit l'image du module avec SEULEMENT le dossier du module comme contexte Docker ;
le Dockerfile ne peut pas lire `collector/flowmon_collector`. À relancer après chaque modification du package (un test le vérifie) :
    python collector/sync_addon.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "flowmon_collector"
TARGET = HERE / "ha-addon" / "flowmon_collector" / "flowmon_collector"


def source_files() -> list[Path]:
    return sorted(p for p in SOURCE.glob("*.py"))


def main() -> int:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)
    for path in source_files():
        TARGET.joinpath(path.name).write_bytes(path.read_bytes())
    print(f"{len(source_files())} fichier(s) copié(s) vers {TARGET.relative_to(HERE.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
