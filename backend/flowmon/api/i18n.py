"""Noms traduits renvoyés par l'API.

Partout où l'API renvoie un `name`, elle ajoute `names` : `{"en": ..., "fr": ..., "it": ...}` (les langues fournies par le
fichier d'usine), ou `null` quand le fichier ne donne qu'un texte simple (valable pour toutes les langues). `name` reste
une chaîne : l'anglais s'il est fourni, sinon le texte donné. Le navigateur choisit `names[lang] ?? name`.

Les formulaires de l'interface n'écrivent plus que des noms simples (un seul champ « Nom », unique par type d'élément : 409 `name_taken`,
voir `config_edit.check_unique_name`) : un élément enregistré depuis l'application a donc `names = null`. Les traductions qui restent
viennent du fichier (éléments jamais modifiés depuis l'application) et sont toujours servies.

Les traductions sont lues en une requête par appel d'API (quelques dizaines de lignes) : pas de cache à invalider quand
`flowmon load-config` change un nom.
"""
from __future__ import annotations

from fastapi import Depends

from .util import get_conn

# La zone fictive qui regroupe les entités sans zone (arbre, graphe par zones) : seul nom produit par l'API elle-même.
NO_ZONE_NAME = "No zone"
NO_ZONE_NAMES = {"en": "No zone", "fr": "Sans zone", "it": "Senza zona"}


class Names:
    """Traductions de la base : `names.of('entity', 'chaudiere')` -> {"en": ..., "fr": ..., "it": ...} ou None."""

    def __init__(self, rows):
        self._names: dict[tuple[str, str], dict | None] = {}
        self._flow: dict[str, tuple[str | None, dict | None]] = {}
        for r in rows:
            if r["kind"] == "flow_description":
                self._flow[r["code"]] = (r["text"], r["names"])
            else:
                self._names[(r["kind"], r["code"])] = r["names"]

    @classmethod
    def load(cls, conn) -> "Names":
        rows = conn.execute(
            """SELECT 'site' AS kind, code, name AS text, name_i18n AS names FROM site
               UNION ALL SELECT 'resource', code, name, name_i18n FROM resource
               UNION ALL SELECT 'zone', code, name, name_i18n FROM zone
               UNION ALL SELECT 'entity', code, name, name_i18n FROM entity
               UNION ALL SELECT 'flow', code, name, name_i18n FROM flow
               UNION ALL SELECT 'flow_description', code, description, description_i18n FROM flow""").fetchall()
        return cls(rows)

    def of(self, kind: str, code) -> dict | None:
        if kind == "zone" and code == "_none":
            return NO_ZONE_NAMES
        return self._names.get((kind, code))

    def flow_description(self, code) -> tuple[str | None, dict | None]:
        """(description, traductions) d'un flux."""
        return self._flow.get(code, (None, None))

    def add(self, rows, kind: str, code_key: str = "code", name_key: str = "names"):
        """Ajoute `rows[i][name_key]` (les traductions de l'élément `kind` dont le code est `rows[i][code_key]`) ; renvoie `rows`."""
        for row in rows:
            row[name_key] = self.of(kind, row.get(code_key))
        return rows


def get_names(conn=Depends(get_conn)) -> Names:
    """Dépendance FastAPI : les traductions de l'usine pour cette requête."""
    return Names.load(conn)
