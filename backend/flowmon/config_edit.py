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

import datetime as dt
import json
import re
import unicodedata

import yaml

from .audit import label_of
from .config import default_flow_code

CODE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PLAIN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_\-]*$")
_TZ_PLAIN_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-/]*$")
_RESERVED = {"y", "n", "yes", "no", "on", "off", "true", "false", "null"}
_QUOTED_KEYS = {"name", "description", "note"}      # textes libres : toujours entre guillemets, comme dans le fichier
MAX_WIDTH = 130

RESOURCE_KEYS = ("code", "name", "unit", "category", "color", "icon", "valuation", "description")
ZONE_KEYS = ("code", "name", "parent", "boundary", "description")
ENTITY_KEYS = ("code", "name", "zone", "display", "description")


class EditError(ValueError):
    """Modification impossible (élément introuvable, code déjà pris, fichier d'une forme inattendue)."""

    def __init__(self, message: str, status: int = 422, code: str | None = None, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or []      # ce qui bloque, nommé (code `in_use`)
        self.status = status
        self.code = code                # code d'erreur de l'API quand il est plus précis que celui du statut (ex. `name_taken`)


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
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value.isoformat()                            # AAAA-MM-JJ : PyYAML le relit comme une date (dates de validité des sources d'un flux)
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


# ----------------------------------------------------------------------------- noms uniques (par type d'élément)
def name_key(text: str) -> str:
    """Forme de comparaison d'un nom : sans tenir compte de la casse ni des espaces en début / fin (« Compresseur » = « compresseur  »)."""
    return unicodedata.normalize("NFC", text).strip().casefold()


def name_variants(value) -> set[str]:
    """Toutes les formes d'un nom du fichier : le texte simple, ou chacune de ses traductions {en, fr, it}."""
    if isinstance(value, str):
        return {name_key(value)} if value.strip() else set()
    if isinstance(value, dict):
        return {name_key(v) for v in value.values() if isinstance(v, str) and v.strip()}
    return set()


def check_unique_name(data: dict, section: str, code: str, name, label: str, before=None) -> None:
    """Refuse (EditError 409 `name_taken`) un nom déjà porté par un AUTRE élément de la même section, comparé à toutes ses langues.

    Règle de l'interface seulement (pas de `check-config`) : un fichier qui contient déjà des doublons reste chargeable. Elle ne s'applique
    qu'à un nom qui CHANGE : une forme déjà portée par l'élément lui-même (`before`, son nom actuel) est acceptée telle quelle."""
    wanted = name_variants(name) - name_variants(before)
    if not wanted:
        return
    for item in _list(data, section):
        if not isinstance(item, dict) or item.get("code") == code:
            continue
        clash = wanted & name_variants(item.get("name"))
        if clash:
            shown = name.strip() if isinstance(name, str) else ", ".join(v for v in name.values() if isinstance(v, str))
            raise EditError(f"{label} : le nom « {shown} » est déjà pris par '{item.get('code')}' (comparaison sans casse ni espaces "
                            "en début / fin, dans toutes les langues)", 409, "name_taken")


def _upsert(text: str, section: str, code: str, fields: dict, order: tuple[str, ...], create: bool, label: str) -> str:
    """Le nom (`fields["name"]`) est écrit tel qu'envoyé : un texte simple remplace d'éventuelles traductions du fichier."""
    data = load(text)
    index = find(data, section, code)
    if create:
        if index is not None:
            raise EditError(f"{label} '{code}' existe déjà dans le fichier", 409)
        if not CODE_RE.match(code):
            raise EditError(f"code '{code}' invalide : minuscules sans accents, chiffres et _ (ex. 'compresseur_2')")
        if fields.get("name"):
            check_unique_name(data, section, code, fields["name"], label)
        return append_item(text, section, _merge({"code": code}, fields, order))
    if index is None:
        raise EditError(f"{label} '{code}' introuvable dans le fichier", 404)
    existing = _list(data, section)[index]
    if fields.get("name"):
        check_unique_name(data, section, code, fields["name"], label, existing.get("name"))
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


def _edit_flow(text: str, entity: str, flow: str, usage: str | None = None, maximum=None, clear_max: bool = False,
               other: str | None = None, loss: bool | None = None) -> str:
    """Modifie un flux existant du fichier, vu depuis `entity` (l'un de ses deux bouts).

    - usage / maximum : « consumption » = valeur par défaut (la clé est retirée) ; `clear_max` retire le maximum ;
    - `other` : nouvelle entité à l'AUTRE bout (l'origine si `entity` est la destination, sinon la destination). Le flux GARDE son code :
      on l'écrit dans le fichier s'il était implicite, pour que l'historique, les capteurs et les tarifs suivent le flux ;
    - `loss` : marque ou démarque une perte (une perte n'a ni usage ni maximum)."""
    data = load(text)
    for index, f in enumerate(_list(data, "flows")):
        if flow_code(f) != flow:
            continue
        item = dict(f)
        if other is not None and other != item.get("from" if item.get("to") == entity else "to"):
            if other == entity:
                raise EditError("un flux ne peut pas relier un équipement à lui-même")
            item = {"code": flow, **{k: v for k, v in item.items() if k != "code"}}
            item["from" if f.get("to") == entity else "to"] = other
        if loss is not None:
            if loss:
                item["loss"] = True
                item.pop("usage", None)
                item.pop("max", None)
            else:
                item.pop("loss", None)
        if usage and not item.get("loss"):
            if usage == "consumption":
                item.pop("usage", None)
            else:
                item["usage"] = usage
        if clear_max:
            item.pop("max", None)
        if maximum is not None and not item.get("loss"):
            item["max"] = maximum
        if usage == "transit":
            item.pop("max", None)
        if item.get("loss") or item.get("usage") != "storage":      # le seuil de stock bas ne vaut que pour l'entrée d'un stock
            item.pop("low_pct", None)
        return text if item == f else replace_item(text, "flows", index, item)
    raise EditError(f"flux inconnu : {flow}", 404)


def update_flow(text: str, flow: str, fields: dict) -> str:
    """Modifie un flux existant du fichier, désigné par son code (le trajet : de / vers / ressource, ne change jamais).

    `fields` ne contient que ce qui change, parmi `usage` (consumption|transit|storage), `max` (nombre > 0, None = retirer), `loss` (bool),
    `low_pct` (seuil de stock bas, % de la capacité, 0 < x < 100 ; None = retirer ; réservé à l'usage « stockage »), `description` (texte ou {en, fr, it} ; None ou vide = retirer). Mêmes règles que le formulaire d'un équipement (`_edit_flow`) :
    « consumption » est la valeur par défaut (la clé est retirée) ; une perte n'a ni usage ni maximum ; un flux en transit n'a pas de maximum.
    Les règles sont ici appliquées au résultat final : un usage ou un maximum demandé pour une perte, ou un maximum demandé pour un flux
    en transit, est refusé (EditError 422) au lieu d'être ignoré en silence. Les clés que la page ne gère pas (sources, capteur, mode...)
    sont conservées. Flux inconnu : EditError 404."""
    data = load(text)
    for index, f in enumerate(_list(data, "flows")):
        if flow_code(f) != flow:
            continue
        item = dict(f)
        loss = bool(fields["loss"]) if "loss" in fields else bool(item.get("loss"))
        usage = (fields["usage"] if "usage" in fields else item.get("usage")) or "consumption"
        if loss and ("usage" in fields and fields["usage"] not in (None, "consumption")):
            raise EditError("une perte n'a pas d'usage (elle ne sert pas d'entrée à la destination)")
        if loss and fields.get("max") is not None:
            raise EditError("une perte n'a pas de maximum")
        if usage == "transit" and fields.get("max") is not None:
            raise EditError("un flux en transit n'a pas de maximum (rien n'y est consommé)")
        if "loss" in fields:
            if loss:
                item["loss"] = True
            else:
                item.pop("loss", None)
        if "usage" in fields:
            if usage == "consumption":
                item.pop("usage", None)
            else:
                item["usage"] = usage
        if "max" in fields:
            if fields["max"] is None:
                item.pop("max", None)
            else:
                m = fields["max"]
                item["max"] = int(m) if isinstance(m, float) and m.is_integer() else m      # 40.0 -> 40 (le JSON des navigateurs ne distingue pas)
        if loss:                                    # une perte n'a ni usage ni maximum
            item.pop("usage", None)
            item.pop("max", None)
        elif usage == "transit":
            item.pop("max", None)
        if fields.get("low_pct") is not None and (loss or usage != "storage"):
            raise EditError("le seuil de stock bas ne vaut que pour un flux d'usage « stockage » (entrée d'un stock)")
        if "low_pct" in fields:
            if fields["low_pct"] is None:
                item.pop("low_pct", None)
            else:
                value = fields["low_pct"]
                item["low_pct"] = int(value) if isinstance(value, float) and value.is_integer() else value
        if loss or usage != "storage":              # le seuil de stock bas n'a de sens que sur l'entrée d'un stock
            item.pop("low_pct", None)
        if "description" in fields:
            if fields["description"] in (None, "", {}):
                item.pop("description", None)
            else:
                item["description"] = fields["description"]
        return text if item == f else replace_item(text, "flows", index, item)
    raise EditError(f"flux inconnu : {flow}", 404)


def add_flow(text: str, source: str, target: str, resource: str, loss: bool = False, usage: str | None = None,
             maximum: float | None = None, description: str | None = None) -> str:
    """Ajoute un flux seul entre deux équipements existants (les entités et la ressource sont vérifiées au chargement).
    L'usage et le maximum ne valent que pour une entrée qui n'est pas une perte (comme dans `upsert_entity`)."""
    if source == target:
        raise EditError("un flux ne peut pas relier un équipement à lui-même")
    item = {"from": source, "to": target, "resource": resource}
    if loss:
        item["loss"] = True
    elif usage and usage != "consumption":
        item["usage"] = usage
    if not loss and maximum is not None and usage != "transit":
        item["max"] = maximum
    if description:
        item["description"] = description
    if flow_code(item) in {flow_code(f) for f in _list(load(text), "flows")}:
        raise EditError(f"ce flux existe déjà : {flow_code(item)}", 409)
    return append_item(text, "flows", item)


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
    text = _drop_flows(text, known - keep)
    for f in flows:
        if f.get("code"):
            if f.get("usage") or f.get("max") is not None or f.get("no_max") or f.get("other") or f.get("loss") is not None:
                text = _edit_flow(text, code, f["code"], f.get("usage"), f.get("max"), bool(f.get("no_max")), f.get("other"), f.get("loss"))
            continue
        if f.get("direction") not in ("in", "out"):
            raise EditError("flux : `direction` doit valoir in (entrée) ou out (sortie)")
        src, dst = (f.get("other"), code) if f["direction"] == "in" else (code, f.get("other"))
        item = {"from": src, "to": dst, "resource": f.get("resource")}
        if f.get("loss"):
            item["loss"] = True
        if f["direction"] == "in" and not f.get("loss"):
            if f.get("usage") and f["usage"] != "consumption":
                item["usage"] = f["usage"]
            if f.get("max") is not None:
                item["max"] = f["max"]
        if f.get("description"):
            item["description"] = f["description"]
        text = append_item(text, "flows", item)
    return text


# ----------------------------------------------------------------------------- suppressions
def _drop(text: str, section: str, gone) -> str:
    """Retire du fichier les éléments de la section pour lesquels `gone(élément)` est vrai (du dernier au premier : les positions restent justes)."""
    for index, item in reversed(list(enumerate(_list(load(text), section)))):
        if isinstance(item, dict) and gone(item):
            text = remove_item(text, section, index)
    return text


def _drop_flows(text: str, codes: set[str]) -> str:
    """Flux et tarifs qui ne valent que pour eux (un tarif déjà chargé reste en base : les coûts passés ne changent pas)."""
    if not codes:
        return text
    return _drop(_drop(text, "tariffs", lambda t: t.get("flow") in codes), "flows", lambda f: flow_code(f) in codes)


def _must_exist(data: dict, section: str, code: str, label: str) -> None:
    if find(data, section, code) is None:
        raise EditError(f"{label} '{code}' introuvable dans le fichier", 404)


def _refuse_if_used(label: str, code: str, users: list[str]) -> None:
    if users:
        raise EditError(f"{label} '{code}' : encore utilisé(e)", 409, "in_use", users)


def remove_flow(text: str, code: str) -> str:
    if code not in {flow_code(f) for f in _list(load(text), "flows")}:
        raise EditError(f"flux inconnu : {code}", 404)
    return _drop_flows(text, {code})


def remove_entity(text: str, code: str) -> str:
    """Équipement, ses flux, ses rendements et les tarifs qui ne valent que pour lui."""
    data = load(text)
    _must_exist(data, "entities", code, "équipement")
    text = _drop_flows(text, {f["code"] for f in entity_flows(data, code)})
    text = _drop(text, "conversions", lambda c: c.get("entity") == code)
    text = _drop(text, "tariffs", lambda t: t.get("entity") == code)
    return remove_item(text, "entities", find(load(text), "entities", code))


def remove_zone(text: str, code: str) -> str:
    """Zone vide seulement : supprimer une zone ne supprime jamais ce qu'elle contient."""
    data = load(text)
    _must_exist(data, "zones", code, "zone")
    inside = [z for z in _list(data, "zones") if z.get("parent") == code] + [e for e in _list(data, "entities") if e.get("zone") == code]
    _refuse_if_used("zone", code, [label_of(x.get("name")) or x["code"] for x in inside])
    return remove_item(text, "zones", find(data, "zones", code))


def remove_resource(text: str, code: str) -> str:
    """Ressource que plus aucun flux ne transporte, avec ses rendements, ses tarifs et ses séries de prix."""
    data = load(text)
    _must_exist(data, "resources", code, "ressource")
    names = {e["code"]: label_of(e.get("name")) or e["code"] for e in _list(data, "entities")}
    _refuse_if_used("ressource", code, [f"{names.get(f['from'], f['from'])} → {names.get(f['to'], f['to'])}"
                                        for f in _list(data, "flows") if f.get("resource") == code])
    text = _drop(text, "conversions", lambda c: code in (c.get("input"), c.get("output")))
    for section in ("tariffs", "price_series"):
        text = _drop(text, section, lambda x: x.get("resource") == code)
    return remove_item(text, "resources", find(load(text), "resources", code))


# ----------------------------------------------------------------------------- ordre d'affichage
def _span(text: str, node) -> tuple[int, int]:
    """Lignes entières occupées par un élément de liste : de son « - » à la fin de sa dernière ligne (saut de ligne compris)."""
    line_start = text.rfind("\n", 0, node.start_mark.index) + 1
    if text[line_start:node.start_mark.index].strip() != "-":
        raise EditError("forme de liste inattendue (attendu « - » en début de ligne)")
    line_end = text.find("\n", _end(node))
    return line_start, len(text) if line_end < 0 else line_end + 1


def reorder_items(text: str, section: str, codes: list[str], siblings) -> str:
    """Remet dans l'ordre `codes` des éléments de `section` qui sont des FRÈRES (`siblings(item)` vrai) : ils gardent les mêmes
    emplacements dans le fichier, seuls leurs textes (commentaires de fin de ligne compris) changent de place.
    `codes` peut ne citer qu'une PARTIE des frères (l'interface n'affiche ni les zones vides ni les équipements désactivés) ;
    les autres ne bougent pas. Un code qui n'est pas un frère, ou cité deux fois, est refusé."""
    if not text.endswith("\n"):
        text += "\n"
    items = _items(text, section)
    data = (load(text).get(section)) or []
    place = {item.get("code"): i for i, item in enumerate(data) if isinstance(item, dict) and siblings(item)}
    if len(set(codes)) != len(codes) or any(c not in place for c in codes):
        raise EditError("l'ordre demandé cite un élément inconnu, qui n'est pas voisin des autres ou en double (la liste a changé : rechargez la page)", 409)
    slots = sorted(place[c] for c in codes)
    current = [data[i]["code"] for i in slots]
    if list(codes) == current:
        return text
    spans = [_span(text, node) for node in items]
    chunk = {data[i]["code"]: text[spans[i][0]:spans[i][1]] for i in slots}
    out, cursor = [], 0
    for slot, code in zip(slots, codes):
        start, end = spans[slot]
        out.append(text[cursor:start])
        out.append(chunk[code])
        cursor = end
    out.append(text[cursor:])
    result = "".join(out)
    wanted = set(codes)
    written = [x.get("code") for x in (load(result).get(section) or []) if isinstance(x, dict) and x.get("code") in wanted]
    if written != list(codes):                      # les frères gardent leurs emplacements : relus dans l'ordre du fichier, ils suivent `codes`
        raise EditError("réécriture de l'ordre incorrecte")
    return result


def set_groups(text: str, order: list[str]) -> str:
    """Écrit la clé `groups: [..]` (ordre d'affichage des groupes de ressources) : remplacée si elle existe, sinon ajoutée avant `resources`."""
    line = "groups: [" + ", ".join(order) + "]"
    key, node = _section(text, "groups")
    if key is not None:
        out = text[:key.start_mark.index] + line + text[_end(node):]
    else:
        rkey, _ = _section(text, "resources")
        if rkey is None:
            out = text.rstrip("\n") + "\n\n" + line + "\n"
        else:
            at = text.rfind("\n", 0, rkey.start_mark.index) + 1
            out = text[:at] + "# Ordre d'affichage des groupes de ressources (modifiable depuis l'interface)\n" + line + "\n\n" + text[at:]
    if (load(out).get("groups") or []) != list(order):
        raise EditError("écriture de `groups` incorrecte")
    return out


# ----------------------------------------------------------------------------- site (nom, description)
def _site_keys(text: str):
    """(nœud `site`, {clé: (nœud clé, nœud valeur)}) ; le bloc `site:` doit être un dictionnaire en style bloc (comme dans tous les fichiers produits ici)."""
    _, node = _section(text, "site")
    if not isinstance(node, yaml.MappingNode):
        raise EditError("section `site` introuvable ou illisible dans le fichier")
    if node.flow_style:
        raise EditError("la section `site` est écrite sur une ligne `{ ... }` : réécrivez-la en bloc (une clé par ligne) pour pouvoir la modifier")
    return node, {k.value: (k, v) for k, v in node.value if isinstance(k, yaml.ScalarNode)}


def _line_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """Lignes entières de `start` à `end` (saut de ligne final compris)."""
    first = text.rfind("\n", 0, start) + 1
    last = text.find("\n", end)
    return first, len(text) if last < 0 else last + 1


def update_site(text: str, fields: dict) -> str:
    """Change `site.name` (UN texte, 1 à 80 caractères : le nom d'une usine n'est pas traduit, NOTES_N.md §6), `site.description`
    (texte ; None ou "" = retirer la clé) et / ou `site.timezone` (nom IANA, obligatoire : la clé n'est jamais retirée).

    Seules les clés citées dans `fields` bougent ; les commentaires, l'ordre et les autres clés (horaires, fuseau...) restent tels quels.
    `name` est toujours écrit comme une chaîne : un ancien dictionnaire {en, fr, it} du fichier est remplacé par ce texte."""
    if not text.endswith("\n"):
        text += "\n"
    unknown = set(fields) - {"name", "description", "timezone"}
    if unknown:
        raise EditError(f"champ du site non modifiable : {', '.join(sorted(unknown))}")
    expected = {}
    for key in ("name", "description", "timezone"):
        if key not in fields:
            continue
        value = fields[key]
        if key == "timezone":                                           # nom IANA (la route l'a validé) ; écrit sans guillemets quand c'est possible, comme à la création du projet
            if not isinstance(value, str) or not value.strip():
                raise EditError("le fuseau horaire de l'usine est un texte non vide")
            value = value.strip()
        elif key == "name":
            if not isinstance(value, str) or not value.strip():
                raise EditError("le nom de l'usine est un texte non vide")
            value = value.strip()
            if len(value) > 80:
                raise EditError("le nom de l'usine : 80 caractères au plus")
        elif not value:
            value = None
        expected[key] = value
        _, keys = _site_keys(text)
        entry = keys.get(key)
        if value is None:                                               # retirer la clé (lignes entières de `description`)
            if entry is not None:
                first, last = _line_bounds(text, entry[0].start_mark.index, _end(entry[1]))
                text = text[:first] + text[last:]
            continue
        rendered = value if key == "timezone" and _TZ_PLAIN_RE.match(value) and value.lower() not in _RESERVED else _value(key, value)
        if entry is not None:                                           # remplacer la valeur, ce qui suit sur la ligne (commentaire) reste
            text = text[:entry[1].start_mark.index] + rendered + text[_end(entry[1]):]
        else:                                                           # ajouter après `name`, sinon après `code`, sinon en fin de bloc, même indentation
            anchor = keys.get("name") or keys.get("code")
            before = anchor[1] if anchor else list(keys.values())[-1][1] if keys else None
            if before is None:
                raise EditError("section `site` vide : impossible d'y ajouter une clé")
            indent = " " * (list(keys.values())[0][0].start_mark.column)
            _, last = _line_bounds(text, before.start_mark.index, _end(before))
            text = text[:last] + f"{indent}{key}: {rendered}\n" + text[last:]
    written = load(text).get("site") or {}
    for key, value in expected.items():
        if written.get(key) != value:
            raise EditError(f"écriture de `site.{key}` incorrecte (relu : {written.get(key)!r})")
    return text
