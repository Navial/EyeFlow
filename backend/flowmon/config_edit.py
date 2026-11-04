"""Modifications ciblées du fichier d'usine (YAML), faites depuis l'interface.

Le fichier reste la référence (relu par `flowmon load-config`) : ses commentaires, ses alignements et ses marques
HYPOTHÈSE doivent survivre à une modification. On ne réécrit donc jamais le fichier entier : seul le texte de
l'élément concerné change, repéré grâce aux positions que donne PyYAML.
  * modifier = remplacer le texte de l'élément par `{ clé: valeur, ... }` (coupé sur plusieurs lignes si trop long) ;
  * ajouter  = insérer une ligne après le dernier élément de la section ;
  * retirer  = supprimer les lignes de l'élément (les commentaires qui le précèdent restent).
Chaque élément écrit est relu et comparé à ce qu'on voulait écrire.

Les fonctions `upsert_*` prennent le texte du fichier et retournent le nouveau texte ; rien n'est validé ici
(c'est le rôle de `config.parse_config`) ni écrit sur disque (voir `api/routes_edit.py`).
"""
from __future__ import annotations

import json
import re

import yaml

from .config import default_flow_code

CODE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PLAIN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]*$")
_RESERVED = {"y", "n", "yes", "no", "on", "off", "true", "false", "null"}
_QUOTED_KEYS = {"name", "description", "note"}      # textes libres : toujours entre guillemets, comme dans le fichier
MAX_WIDTH = 130

RESOURCE_KEYS = ("code", "name", "unit", "category", "color", "icon", "valuation", "description")
ZONE_KEYS = ("code", "name", "parent", "description")
ENTITY_KEYS = ("code", "name", "kind", "type", "zone", "display", "description", "attributes")


class EditError(ValueError):
    """Modification impossible (élément introuvable, code déjà pris, fichier d'une forme inattendue)."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ----------------------------------------------------------------------------- écriture d'un élément
def _number(value) -> str:
    text = repr(value)
    if isinstance(value, float) and ("e" in text or "n" in text):      # PyYAML lit 1e-05 comme du texte
        text = format(value, ".12f").rstrip("0")
        text += "0" if text.endswith(".") else ""
    return text


def _key(key: str) -> str:
    return key if _PLAIN_RE.match(key) and key.lower() not in _RESERVED else json.dumps(key, ensure_ascii=False)


def _value(key: str, value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _number(value)
    if isinstance(value, str):
        if key not in _QUOTED_KEYS and _PLAIN_RE.match(value) and value.lower() not in _RESERVED:
            return value
        return json.dumps(value, ensure_ascii=False)        # une chaîne JSON est une chaîne YAML entre guillemets valide
    if isinstance(value, dict):
        # Les traductions d'un texte libre (name: { en: "...", fr: "..." }) restent entre guillemets, comme le texte lui-même.
        parts = [f"{_key(k)}: {_value(key if key in _QUOTED_KEYS else k, v)}" for k, v in value.items() if v is not None]
        return "{ " + ", ".join(parts) + " }" if parts else "{}"
    if isinstance(value, list):
        return "[" + ", ".join(_value(key, v) for v in value) + "]"
    raise EditError(f"valeur non prise en charge pour `{key}` : {value!r}")


def render_item(item: dict, column: int) -> str:
    """`{ clé: valeur, ... }` ; `column` = colonne de l'accolade (les lignes suivantes sont alignées dessous)."""
    parts = [f"{_key(k)}: {_value(k, v)}" for k, v in item.items() if v is not None]
    lines, current, width = [], [], column + 2
    for part in parts:
        if current and width + len(part) + 2 > MAX_WIDTH:
            lines.append(current)
            current, width = [], column + 2
        current.append(part)
        width += len(part) + 2
    lines.append(current)
    return "{ " + (",\n" + " " * (column + 2)).join(", ".join(line) for line in lines) + " }"


def _clean(value):
    """Ce que PyYAML relira de `render_item` (les valeurs None ne sont pas écrites)."""
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


# ----------------------------------------------------------------------------- repérage dans le texte
def _end(node) -> int:
    """Fin exacte d'un nœud : pour un bloc, PyYAML compte aussi les commentaires et lignes vides qui suivent."""
    if isinstance(node, yaml.MappingNode) and not node.flow_style and node.value:
        return _end(node.value[-1][1])
    if isinstance(node, yaml.SequenceNode) and not node.flow_style and node.value:
        return _end(node.value[-1])
    return node.end_mark.index


def _section(text: str, section: str):
    """(nœud de la clé, nœud de la valeur) de la section de premier niveau, ou (None, None)."""
    try:
        root = yaml.compose(text)
    except yaml.YAMLError as exc:
        raise EditError(f"fichier YAML illisible : {exc}") from exc
    if not isinstance(root, yaml.MappingNode):
        raise EditError("le fichier doit contenir un dictionnaire YAML")
    for key, value in root.value:
        if isinstance(key, yaml.ScalarNode) and key.value == section:
            return key, value
    return None, None


def _items(text: str, section: str) -> list:
    _, node = _section(text, section)
    if isinstance(node, yaml.SequenceNode):
        return node.value
    return []


def _check(text: str, section: str, index: int, item: dict) -> str:
    written = (yaml.safe_load(text) or {}).get(section) or []
    if index >= len(written) or written[index] != _clean(item):
        raise EditError(f"écriture de l'élément de `{section}` incorrecte (relu : {written[index] if index < len(written) else None!r})")
    return text


def replace_item(text: str, section: str, index: int, item: dict) -> str:
    node = _items(text, section)[index]
    start, end = node.start_mark.index, _end(node)
    out = text[:start] + render_item(item, node.start_mark.column) + text[end:]
    return _check(out, section, index, item)


def append_item(text: str, section: str, item: dict) -> str:
    key, node = _section(text, section)
    if key is None:                                           # section absente : ajoutée en fin de fichier
        out = text.rstrip("\n") + f"\n\n{section}:\n  - {render_item(item, 4)}\n"
        return _check(out, section, 0, item)
    if isinstance(node, yaml.SequenceNode) and node.value and not node.flow_style:
        last = node.value[-1]
        line_start = text.rfind("\n", 0, last.start_mark.index) + 1
        prefix = text[line_start:last.start_mark.index]
        if prefix.strip() != "-":
            raise EditError(f"section `{section}` : forme de liste inattendue (attendu « - » en début de ligne)")
        dash = prefix.index("-")
        end = _end(last)
        line_end = text.find("\n", end)
        line_end = len(text) if line_end < 0 else line_end      # après un éventuel commentaire de fin de ligne
        out = text[:line_end] + "\n" + " " * dash + "- " + render_item(item, dash + 2) + text[line_end:]
        return _check(out, section, len(node.value), item)
    empty = (isinstance(node, yaml.ScalarNode) and node.value in ("", "~", "null")) or \
            (isinstance(node, yaml.SequenceNode) and not node.value)
    if not empty:
        raise EditError(f"section `{section}` : liste en style bloc attendue (une ligne « - » par élément)")
    colon = text.index(":", key.end_mark.index) + 1
    end = node.end_mark.index if isinstance(node, yaml.SequenceNode) else colon
    out = text[:colon] + "\n  - " + render_item(item, 4) + text[end:]
    return _check(out, section, 0, item)


def remove_item(text: str, section: str, index: int) -> str:
    node = _items(text, section)[index]
    line_start = text.rfind("\n", 0, node.start_mark.index) + 1
    if text[line_start:node.start_mark.index].strip() != "-":
        raise EditError(f"section `{section}` : forme de liste inattendue (attendu « - » en début de ligne)")
    end = _end(node)
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end + 1
    return text[:line_start] + text[line_end:]


# ----------------------------------------------------------------------------- éléments par code
def load(text: str) -> dict:
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise EditError("le fichier doit contenir un dictionnaire YAML")
    return data


def _list(data: dict, section: str) -> list:
    return [x for x in (data.get(section) or [])]


def find(data: dict, section: str, code: str) -> int | None:
    for i, item in enumerate(_list(data, section)):
        if isinstance(item, dict) and item.get("code") == code:
            return i
    return None


def flow_code(flow: dict) -> str | None:
    if not isinstance(flow, dict):
        return None
    if flow.get("code"):
        return flow["code"]
    return default_flow_code(flow) if all(k in flow for k in ("from", "to", "resource")) else None


def _merge(existing: dict, fields: dict, order: tuple[str, ...]) -> dict:
    """Garde la place des clés existantes et les clés que le formulaire ne gère pas ; une valeur vide retire la clé."""
    item = dict(existing)
    for key in order:
        if key not in fields:
            continue
        value = fields[key]
        if value is None or value == "" or value == {}:
            item.pop(key, None)
        else:
            item[key] = value
    return item


def _upsert(text: str, section: str, code: str, fields: dict, order: tuple[str, ...], create: bool, label: str) -> str:
    data = load(text)
    index = find(data, section, code)
    if create:
        if index is not None:
            raise EditError(f"{label} '{code}' existe déjà dans le fichier", 409)
        if not CODE_RE.match(code):
            raise EditError(f"code '{code}' invalide : minuscules sans accents, chiffres et _ (ex. 'compresseur_2')")
        return append_item(text, section, _merge({"code": code}, fields, order))
    if index is None:
        raise EditError(f"{label} '{code}' introuvable dans le fichier", 404)
    existing = _list(data, section)[index]
    item = _merge(existing, fields, order)
    return text if item == existing else replace_item(text, section, index, item)   # inchangé : alignements gardés


def upsert_resource(text: str, code: str, fields: dict, create: bool) -> str:
    return _upsert(text, "resources", code, fields, RESOURCE_KEYS, create, "ressource")


def upsert_zone(text: str, code: str, fields: dict, create: bool) -> str:
    return _upsert(text, "zones", code, fields, ZONE_KEYS, create, "zone")


def entity_flows(data: dict, code: str) -> list[dict]:
    """Flux du fichier qui touchent l'entité, avec leur code (déduit quand il n'est pas écrit)."""
    out = []
    for f in _list(data, "flows"):
        if isinstance(f, dict) and code in (f.get("from"), f.get("to")):
            out.append({**f, "code": flow_code(f)})
    return out


def upsert_entity(text: str, code: str, fields: dict, flows: list[dict] | None, create: bool) -> str:
    """Entité + ses flux. `flows` = liste COMPLÈTE voulue : un flux existant est désigné par son `code` (laissé
    tel quel), un nouveau par `direction` (in/out), `resource`, `other`, `loss`, `description`. Un flux existant
    absent de la liste est retiré du fichier (le chargement le désactive, son historique reste). None = ne pas toucher."""
    fields = dict(fields)
    data = load(text)
    if "icon" in fields:
        index = find(data, "entities", code)
        display = dict((_list(data, "entities")[index].get("display") or {}) if index is not None else {})
        icon = fields.pop("icon")
        if icon:
            display["icon"] = icon
        else:
            display.pop("icon", None)
        fields["display"] = display
    text = _upsert(text, "entities", code, fields, ENTITY_KEYS, create, "entité")
    if flows is None:
        return text

    keep = {f["code"] for f in flows if f.get("code")}
    known = {f["code"] for f in entity_flows(load(text), code)}
    unknown = keep - known
    if unknown:
        raise EditError(f"flux inconnu(s) pour '{code}' : {', '.join(sorted(unknown))}", 404)
    while True:                                   # un retrait à la fois : les positions changent après chaque retrait
        data = load(text)
        stale = [i for i, f in enumerate(_list(data, "flows"))
                 if isinstance(f, dict) and code in (f.get("from"), f.get("to")) and flow_code(f) not in keep]
        if not stale:
            break
        text = remove_item(text, "flows", stale[-1])
    for f in flows:
        if f.get("code"):
            continue
        if f.get("direction") not in ("in", "out"):
            raise EditError("flux : `direction` doit valoir in (entrée) ou out (sortie)")
        src, dst = (f.get("other"), code) if f["direction"] == "in" else (code, f.get("other"))
        item = {"from": src, "to": dst, "resource": f.get("resource")}
        if f.get("loss"):
            item["loss"] = True
        if f.get("description"):
            item["description"] = f["description"]
        text = append_item(text, "flows", item)
    return text
