"""Édition de la configuration depuis l'interface : ressources, zones, entités (et leurs flux).

Le fichier d'usine reste la référence. Une modification suit le même chemin que `check-config` puis `load-config` :
texte du fichier modifié (config_edit) -> validation complète (config.parse_config) -> chargement en base
(loader.apply_config) -> écriture du fichier. Le tout dans UNE transaction : si une étape échoue, ni la base ni le
fichier ne changent. Activé seulement quand l'API connaît le fichier (`flowmon serve --config <fichier>`).
"""
from __future__ import annotations

import datetime as dt
import os
import threading
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.rows import tuple_row
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import audit
from .. import config_edit as ce
from .. import projects
from ..config import (DEFAULT_GROUP_ORDER, I18N_LANGS, RESOURCE_CATEGORIES, SITE_DESCRIPTION_MAX, SITE_NAME_MAX, ConfigError, default_flow_code,
                      parse_config)
from ..live import utc_now
from ..loader import LoaderError, apply_config
from ..source_names import source_names
from .auth_deps import ApiError, require_permission
from .util import get_conn

# Lire le contenu modifiable et écrire : permission `config.edit` (admin, manager). Routeur inclus hors de la boucle `data.read`.
router = APIRouter(tags=["Édition de la configuration"], dependencies=[Depends(require_permission("config.edit"))])

CODE = r"^[a-z][a-z0-9_]*$"
ICON = r"^[a-z0-9-]+$"
BOM = b"\xef\xbb\xbf"


class ConfigEditor:
    """Fichier d'usine modifiable. Un verrou sérialise les modifications (lecture, écriture, chargement)."""

    def __init__(self, path):
        self.path = Path(path).resolve()
        self.lock = threading.Lock()
        self.summary: dict = {}

    def read(self) -> str:
        return self.path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")

    def change(self, conn, mutate: Callable[[str], str], after: Callable[[str, str], None] | None = None, now: dt.datetime | None = None) -> dict:
        """`after(ancien_texte, nouveau_texte)` : appelé DANS la transaction, après le chargement en base et AVANT l'écriture du fichier
        (c'est là qu'on journalise : si le journal échoue, ni la base ni le fichier ne changent)."""
        with self.lock:
            raw = self.path.read_bytes()
            text = raw.decode("utf-8-sig")
            crlf = "\r\n" in text                       # on garde les fins de ligne et l'éventuel BOM du fichier
            old = text.replace("\r\n", "\n")
            new = mutate(old)
            data = (BOM if raw.startswith(BOM) else b"") + (new.replace("\n", "\r\n") if crlf else new).encode("utf-8")
            cfg = parse_config(data)                    # ConfigError : rien n'est écrit
            written = False
            row_factory = conn.row_factory
            conn.row_factory = tuple_row                 # le loader (partagé avec la CLI) lit des tuples, le pool des dict
            try:
                with conn.transaction():
                    summary = apply_config(conn, cfg, now=now)
                    self.summary = summary                # lu par `after` (même verrou) : détail du chargement, dont le changement de fuseau
                    if after is not None:
                        after(old, new)
                    tmp = self.path.with_name(self.path.name + ".tmp")
                    tmp.write_bytes(data)
                    os.replace(tmp, self.path)
                    written = True
            except BaseException:
                if written:                              # la base a refusé au dernier moment : on remet le fichier
                    self.path.write_bytes(raw)
                raise
            finally:
                conn.row_factory = row_factory
        return {"file": self.path.name, "warnings": cfg["_warnings"] + summary["warnings"],
                "deactivated": {k: summary[k]["deactivated"] for k in ("entities", "flows")},
                "reactivated": {k: summary[k]["reactivated"] for k in ("entities", "flows")}, "_cfg": cfg}


def project_editor(app, project: dict) -> ConfigEditor | None:
    """Éditeur du fichier d'un projet (dossier des projets, voir projects.py) ; None si le dossier ou le fichier manque."""
    folder = getattr(app.state, "projects_dir", None)
    if folder is None or not project.get("config_file") or not (folder / project["config_file"]).is_file():
        return None
    path = (folder / project["config_file"]).resolve()
    return app.state.editors.setdefault(path, ConfigEditor(path))


def editor_of(request: Request) -> ConfigEditor | None:
    """Éditeur du projet de la requête : le fichier d'usine (`--config`) pour le projet par défaut, le fichier du projet sinon.
    `request.state.project` est posé par get_conn : la route doit dépendre de la connexion."""
    project = getattr(request.state, "project", None)
    if project is None or project["is_default"]:
        return getattr(request.app.state, "editor", None)
    return project_editor(request.app, project)


def is_default_project(request: Request) -> bool:
    project = getattr(request.state, "project", None)
    return project is None or project["is_default"]


EDIT_CODES = {404: "not_found", 409: "edit_conflict", 422: "edit_invalid"}


def _apply(request: Request, conn, mutate: Callable[[str], str], actor: dict | None = None,
           audit_with: Callable[[dict, dict], tuple | None] | None = None, always_call: bool = False) -> dict:
    """Erreurs au format du contrat `{detail, code}` (l'interface traduit à partir du code) :
    edit_disabled (409), not_found (404), edit_conflict (409 : code déjà pris, autre usine), name_taken (409 : nom déjà porté par un autre élément
    du même type, sans casse ni espaces en début / fin, toutes langues confondues), edit_invalid (422),
    config_invalid (422, + `errors` : la liste des erreurs de validation, en français comme `flowmon check-config`).

    Journal d'audit (NOTES_N.md §7.2) : `audit_with(avant, après)` reçoit le contenu YAML avant et après la modification et rend
    `(action, cible, details)` (ou None : rien de changé, rien à journaliser) ; l'entrée est écrite dans la transaction du chargement.
    `always_call` : appeler `audit_with` même quand le contenu YAML ne change pas (changement de fuseau dont le fichier a déjà la nouvelle valeur : la base, elle, doit suivre)."""
    editor = editor_of(request)
    if editor is None:
        raise ApiError(409, "edit_disabled", "Editing is disabled: the API does not know the factory file "
                                            "(start it with `flowmon serve --config <file>`).")
    project = audit.project_code(request, conn) if audit_with is not None else None

    def journal(old_text: str, new_text: str) -> None:
        before, after = ce.load(old_text), ce.load(new_text)
        spec = None if before == after and not always_call else audit_with(before, after)
        if spec is not None:
            action, target, details = spec
            audit.record(conn, actor, action, project=project, target=target, details=details, request=request)

    try:
        result = editor.change(conn, mutate, journal if audit_with is not None else None, now=getattr(request.app.state, "clock", utc_now)())
    except ce.EditError as exc:
        raise ApiError(exc.status, exc.code or EDIT_CODES.get(exc.status, "edit_invalid"), str(exc), extra={"errors": exc.errors} if exc.errors else None) from None
    except ConfigError as exc:
        raise ApiError(422, "config_invalid", "The configuration would no longer be valid", extra={"errors": exc.errors}) from None
    except LoaderError as exc:
        raise ApiError(409, "edit_conflict", str(exc)) from None
    cfg = result.pop("_cfg")
    live = getattr(request.app.state, "live", None)
    if live is not None and is_default_project(request):   # la simulation en continu (projet par défaut seulement) suit la nouvelle configuration
        live.reload_config(cfg)
    return result


# ----------------------------------------------------------------------------- corps des requêtes
class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


def _check_name(value):
    """Nom : un texte (ce qu'envoie l'interface : un seul nom, valable pour toutes les langues), ou encore un dictionnaire {en, fr, it}
    (au moins une langue ; accepté pour les scripts, comme dans le fichier d'usine). Unique par type d'élément (409 `name_taken`, config_edit)."""
    if isinstance(value, str):
        if not value.strip():
            raise ValueError("nom obligatoire")
        return value.strip()
    names = {k: v.strip() for k, v in value.items() if isinstance(v, str) and v.strip()}
    unknown = [k for k in names if k not in I18N_LANGS]
    if unknown or not names:
        raise ValueError(f"nom : au moins une langue parmi {', '.join(I18N_LANGS)}")
    return names


class _Named(_In):
    name: str | dict[str, str] = Field(description="un texte, valable pour toutes les langues (remplace d'éventuelles traductions) ; {en, fr, it} accepté. "
                                                   "Unique par type d'élément : 409 `name_taken`")

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _check_name(v)


class ResourceIn(_Named):
    unit: str = Field(min_length=1, max_length=20, description="unité des mesures et des tarifs (kWh, m3, kg...)")
    category: str = Field(description="energy | utility | water | material (= groupe dans les filtres)")
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$", description="couleur des flèches, #RRGGBB")
    icon: str | None = Field(None, pattern=ICON, description="pictogramme Lucide (ex. zap)")
    valuation: Literal["tariff"] | None = Field(None, description="tariff = valeur en euros au tarif en vigueur")
    description: str | None = Field(None, max_length=500)

    @field_validator("category")
    @classmethod
    def _category(cls, v):
        if v not in RESOURCE_CATEGORIES:
            raise ValueError(f"catégorie inconnue (attendu : {', '.join(sorted(RESOURCE_CATEGORIES))})")
        return v


class ResourceCreate(ResourceIn):
    code: str = Field(pattern=CODE, max_length=60)


class ZoneIn(_Named):
    parent: str | None = Field(None, description="code de la zone parente (vide = zone de premier niveau)")
    boundary: Literal["in", "out"] | None = Field(None, description="frontière de l'usine : in = extérieur d'où l'on reçoit, out = extérieur où l'on envoie ; vide = zone intérieure")
    description: str | None = Field(None, max_length=500)


class ZoneCreate(ZoneIn):
    code: str = Field(pattern=CODE, max_length=60)


class FlowIn(_In):
    code: str | None = Field(None, description="flux existant à garder tel quel ; vide = nouveau flux")
    direction: Literal["in", "out"] | None = Field(None, description="in = entrée de l'entité, out = sortie")
    resource: str | None = None
    other: str | None = Field(None, description="entité à l'autre bout du flux ; sur un flux existant, la remplace (le flux garde son historique)")
    loss: bool | None = Field(None, description="sortie seulement : perte ; sur un flux existant, absent = inchangé")
    description: str | None = Field(None, max_length=500)
    usage: Literal["consumption", "transit", "storage"] | None = Field(
        None, description="entrée seulement : consommation (défaut), transit ou stockage ; sur un flux existant, remplace son usage")
    max: float | None = Field(None, gt=0, description="consommation maximale par heure, ou capacité du stock (unité de la ressource)")
    no_max: bool = Field(False, description="flux existant seulement : retire le maximum")


class FlowCreate(_In):
    from_entity: str = Field(description="équipement d'origine")
    to_entity: str = Field(description="équipement de destination")
    resource: str
    loss: bool = False
    description: str | None = Field(None, max_length=500)
    usage: Literal["consumption", "transit", "storage"] | None = Field(None, description="comment la destination utilise le flux (défaut : consommation)")
    max: float | None = Field(None, gt=0, description="consommation maximale par heure, ou capacité du stock")


class EntityIn(_Named):
    zone: str | None = None
    icon: str | None = Field(None, pattern=ICON)
    description: str | None = Field(None, max_length=5000, description="documentation de l'équipement, en mini-Markdown (une seule langue)")
    flows: list[FlowIn] | None = Field(None, description="liste COMPLÈTE des flux de l'équipement ; absent = inchangés")


class EntityCreate(EntityIn):
    code: str = Field(pattern=CODE, max_length=60)


def _fields(body: _In) -> dict:
    return body.model_dump(exclude={"code", "flows"})


def _flows(body: EntityIn) -> list[dict] | None:
    return None if body.flows is None else [f.model_dump() for f in body.flows]


# ----------------------------------------------------------------------------- journal d'audit (listes blanches de champs)
RESOURCE_FIELDS = ("name", "unit", "category", "color", "icon", "valuation", "description")
ZONE_FIELDS = ("name", "parent", "boundary", "description")
ENTITY_FIELDS = ("name", "zone", "icon", "description")
FLOW_FIELDS = ("from", "to", "resource", "usage", "max", "low_pct", "loss", "description")


def _item_of(data: dict, section: str, code: str) -> dict | None:
    index = ce.find(data, section, code)
    return None if index is None else data[section][index]


def _audit_item(section: str, noun: str, fields: tuple[str, ...], code: str, create: bool):
    """Journal d'une ressource, d'une zone ou d'un équipement : champs de la liste blanche changés (ou, à la création, renseignés)."""
    def build(before: dict, after: dict):
        old, new = _item_of(before, section, code), _item_of(after, section, code)
        changes = audit.added(new, fields) if create else audit.diff(old, new, fields)
        details: dict = {"changes": changes}
        if noun == "entity":                                                       # flux de l'équipement : ajoutés, retirés, modifiés
            old_flows = {f["code"]: f for f in ce.entity_flows(before, code)}
            new_flows = {f["code"]: f for f in ce.entity_flows(after, code)}
            for flow_code in sorted(new_flows.keys() & old_flows.keys()):
                for field, value in audit.diff(old_flows[flow_code], new_flows[flow_code], FLOW_FIELDS).items():
                    changes[f"flow {flow_code}: {field}"] = value
            for key, codes in (("flows_added", sorted(new_flows.keys() - old_flows.keys())), ("flows_removed", sorted(old_flows.keys() - new_flows.keys()))):
                if codes:
                    details[key] = codes
        if not create and not changes and len(details) == 1:
            return None
        return (f"config.{noun}_{'add' if create else 'edit'}", (noun, code, audit.label_of((new or {}).get("name"))), details)
    return build


# ----------------------------------------------------------------------------- routes
@router.get("/config/editable", summary="Contenu modifiable du fichier d'usine (ressources, zones, entités, flux)")
def editable(request: Request, conn=Depends(get_conn)):
    editor = editor_of(request)
    if editor is None:
        return {"enabled": False, "file": None, "reason": "no_config_file"}
    data = ce.load(editor.read())
    pick = lambda section: [x for x in data.get(section) or [] if isinstance(x, dict)]
    flows = [{"code": ce.flow_code(f), "from": f.get("from"), "to": f.get("to"), "resource": f.get("resource"),
              "loss": bool(f.get("loss")), "description": f.get("description"),
              "usage": f.get("usage") or "consumption", "max": f.get("max"), "low_pct": f.get("low_pct")} for f in pick("flows")]
    return {"enabled": True, "file": editor.path.name, "reason": None, "resources": pick("resources"),
            "zones": pick("zones"), "entities": pick("entities"), "flows": flows}


@router.post("/resources", status_code=201, summary="Ajouter une ressource (écrite dans le fichier et chargée en base)")
def create_resource(body: ResourceCreate, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return {"code": body.code, **_apply(request, conn, lambda t: ce.upsert_resource(t, body.code, _fields(body), True), user,
                                        _audit_item("resources", "resource", RESOURCE_FIELDS, body.code, True))}


@router.patch("/resources/{code}", summary="Modifier une ressource")
def update_resource(code: str, body: ResourceIn, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_resource(t, code, _fields(body), False), user,
                                   _audit_item("resources", "resource", RESOURCE_FIELDS, code, False))}


@router.post("/zones", status_code=201, summary="Ajouter une zone")
def create_zone(body: ZoneCreate, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return {"code": body.code, **_apply(request, conn, lambda t: ce.upsert_zone(t, body.code, _fields(body), True), user,
                                        _audit_item("zones", "zone", ZONE_FIELDS, body.code, True))}


@router.patch("/zones/{code}", summary="Modifier une zone")
def update_zone(code: str, body: ZoneIn, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_zone(t, code, _fields(body), False), user,
                                   _audit_item("zones", "zone", ZONE_FIELDS, code, False))}


@router.post("/entities", status_code=201, summary="Ajouter un équipement (chaudière, réseau, stock, sortie...) avec ses flux")
def create_entity(body: EntityCreate, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return {"code": body.code,
            **_apply(request, conn, lambda t: ce.upsert_entity(t, body.code, _fields(body), _flows(body), True), user,
                     _audit_item("entities", "entity", ENTITY_FIELDS, body.code, True))}


@router.post("/flows", status_code=201, summary="Ajouter un flux seul entre deux équipements")
def create_flow(body: FlowCreate, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    code = default_flow_code({"from": body.from_entity, "to": body.to_entity, "resource": body.resource})
    shown = audit.added({"from": body.from_entity, "to": body.to_entity, "resource": body.resource, "loss": body.loss or None, "usage": body.usage,
                         "max": body.max, "description": body.description}, FLOW_FIELDS)
    return {"code": code, **_apply(request, conn, lambda t: ce.add_flow(
        t, body.from_entity, body.to_entity, body.resource, body.loss, body.usage, body.max, body.description), user,
        lambda before, after: ("config.flow_add", ("flow", code, None), {"changes": shown}))}


@router.patch("/entities/{code}", summary="Modifier un équipement et ses flux (un flux retiré est désactivé, son historique reste)")
def update_entity(code: str, body: EntityIn, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    if body.flows is not None:
        _refuse_if_estimated_from(conn, set(_file_flows(request, code)) - {f.code for f in body.flows})
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_entity(t, code, _fields(body), _flows(body), False), user,
                                   _audit_item("entities", "entity", ENTITY_FIELDS, code, False))}


# ----------------------------------------------------------------------------- suppressions
def _refuse_if_estimated_from(conn, codes: set[str]) -> None:
    """Une estimation d'un AUTRE flux qui lit un flux supprimé s'arrêterait sans bruit : on refuse, en nommant ces estimations (409 `in_use`)."""
    rows = conn.execute("""SELECT s.code, s.params, fe.name AS from_name, te.name AS to_name FROM flow_source s
                            JOIN flow f ON f.flow_id = s.flow_id JOIN entity fe ON fe.code = f.from_entity JOIN entity te ON te.code = f.to_entity
                           WHERE f.active AND s.kind = 'estimate' AND s.status <> 'retired' AND f.code <> ALL(%s::text[]) ORDER BY s.code""", (list(codes),)).fetchall()
    used = [r for r in rows if codes & {(r["params"] or {}).get("flow"), (r["params"] or {}).get("running_flow"), *((r["params"] or {}).get("ignore") or [])}]
    if used:
        labels = source_names(conn)
        raise ApiError(409, "in_use", "Another flow is estimated from this one",
                       extra={"errors": [f"{labels[r['code']]['name']} ({r['from_name']} → {r['to_name']})" for r in used]})


def _file_flows(request: Request, entity: str) -> list[str]:
    editor = editor_of(request)
    return [] if editor is None else [f["code"] for f in ce.entity_flows(ce.load(editor.read()), entity)]


def _delete(request: Request, conn, user, noun: str, section: str, code: str, remove: Callable[[str, str], str], flows: list[str]) -> dict:
    """Retire l'élément du fichier et le masque partout. Rien n'est effacé en base : les mesures et la facture passée restent."""
    _refuse_if_estimated_from(conn, set(flows))

    def journal(before: dict, after: dict):
        item = _item_of(before, section, code) or {}
        return (f"config.{noun}_delete", (noun, code, audit.label_of(item.get("name"))), {"flows_removed": sorted(flows)} if noun == "entity" and flows else {})
    return {"code": code, **_apply(request, conn, lambda text: remove(text, code), user, journal)}


@router.delete("/resources/{code}", summary="Supprimer une ressource qu'aucun flux n'utilise (409 `in_use` sinon) ; son historique reste en base")
def delete_resource(code: str, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return _delete(request, conn, user, "resource", "resources", code, ce.remove_resource, [])


@router.delete("/zones/{code}", summary="Supprimer une zone vide (409 `in_use` sinon)")
def delete_zone(code: str, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return _delete(request, conn, user, "zone", "zones", code, ce.remove_zone, [])


@router.delete("/entities/{code}", summary="Supprimer un équipement et ses flux ; leurs mesures restent en base")
def delete_entity(code: str, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return _delete(request, conn, user, "entity", "entities", code, ce.remove_entity, _file_flows(request, code))


@router.delete("/flows/{code}", summary="Supprimer un flux ; ses mesures restent en base")
def delete_flow(code: str, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    return _delete(request, conn, user, "flow", "flows", code, ce.remove_flow, [code])


class OrderIn(_In):
    kind: Literal["resources", "groups", "zones", "entities"] = Field(description="ce qu'on ordonne")
    parent: str | None = Field(None, description="resources : groupe (catégorie) ; zones : zone parente (absent = racine) ; entities : zone")
    codes: list[str] = Field(min_length=1, max_length=1000, description="codes des éléments VOISINS, dans le nouvel ordre")


@router.put("/order", summary="Changer l'ordre d'affichage de ressources, groupes, zones ou équipements voisins (réécrit l'ordre dans le fichier)")
def set_order(body: OrderIn, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    ordered = lambda before, after: ("config.order", None, {"kind": body.kind, "parent": body.parent, "codes": body.codes})
    if body.kind == "groups":
        if len(set(body.codes)) != len(body.codes) or any(c not in RESOURCE_CATEGORIES for c in body.codes):
            raise ApiError(422, "edit_invalid", f"groups: expected distinct groups among {', '.join(sorted(RESOURCE_CATEGORIES))}")
        order = body.codes + [g for g in DEFAULT_GROUP_ORDER if g not in body.codes]
        return _apply(request, conn, lambda t: ce.set_groups(t, order), user, ordered)
    if body.kind == "resources":
        if not body.parent:
            raise ApiError(422, "edit_invalid", "resources: `parent` (the group) is required")
        siblings = lambda item: (item.get("category") or "utility") == body.parent
    elif body.kind == "zones":
        siblings = lambda item: (item.get("parent") or None) == (body.parent or None)
    else:
        siblings = lambda item: (item.get("zone") or None) == (body.parent or None)
    return _apply(request, conn, lambda t: ce.reorder_items(t, body.kind, body.codes, siblings), user, ordered)


# ----------------------------------------------------------------------------- paramètres de l'usine (NOTES_N.md §2)
def _utc_iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")


# Les 8 tables de données qui portent `origin` (NOTES_O.md §11) : la pastille « Données simulées » reste juste si seules des lignes d'une autre table
# sont simulées (prix, relevés d'index...) ou après une purge partielle.
SIMULATED_TABLES = ("measurement", "flow_source_value", "price_hourly", "storage_reading", "storage_refill", "storage_delivery", "storage_gauge",
                    "flow_source_reading")


def has_simulated_data(conn) -> bool:
    """Au moins une ligne `origin = 'simulated'` dans l'une des 8 tables de données ? (EXISTS : s'arrête à la première ligne trouvée, par table.)"""
    sql = "SELECT " + " OR ".join(f"EXISTS (SELECT 1 FROM {table} WHERE origin = 'simulated')" for table in SIMULATED_TABLES) + " AS simulated"
    return bool(conn.execute(sql).fetchone()["simulated"])


def site_settings(request: Request, conn) -> dict:
    """Réglages du projet de la requête (GET /site/settings, réponse de PATCH /site)."""
    site = conn.execute("SELECT code, name, description, timezone, currency, sampling_interval_minutes FROM site").fetchone()
    if site is None:
        raise HTTPException(503, "Base vide : charger d'abord l'usine (flowmon load-config <fichier>).")
    project = getattr(request.state, "project", None)
    if project is None:
        row = conn.execute("SELECT code, is_default FROM public.project WHERE is_default").fetchone()
        project = row or {"code": site["code"], "is_default": True}
    cov = conn.execute("SELECT min(ts) AS first, max(ts) AS last FROM measurement").fetchone()
    editor = editor_of(request)
    return {
        "project": project["code"], "code": site["code"], "is_default": bool(project["is_default"]),
        "name": site["name"], "description": site["description"],
        "timezone": site["timezone"], "currency": site["currency"], "sampling_interval_minutes": site["sampling_interval_minutes"],
        "data_start": _utc_iso(cov["first"]),
        "data_end": _utc_iso(None if cov["last"] is None else cov["last"] + dt.timedelta(hours=1)),    # fin EXCLUE : heure qui suit la dernière mesure (comme /site.measurements.end_exclusive)
        "simulated": has_simulated_data(conn),
        "editable": editor is not None and editor.path.is_file(),
        "can_delete": not project["is_default"],
    }


class SitePatch(_In):
    name: str | None = Field(None, min_length=1, max_length=SITE_NAME_MAX, description="nom de l'usine : un texte unique (non traduit), UNIQUE entre les projets (409 `name_taken`)")
    description: str | None = Field(None, max_length=SITE_DESCRIPTION_MAX, description="mini-Markdown, une seule langue ; null ou vide = aucune description")
    timezone: str | None = Field(None, max_length=64, description="fuseau horaire IANA (ex. Europe/Brussels) : redécoupe les jours (NOTES_O.md §13.2) ; 422 `edit_invalid` si inconnu, "
                                                                  "409 `simulation_running` si la simulation en continu écrit dans ce projet")


def simulation_running(request: Request, conn) -> bool:
    """La simulation en continu écrit-elle dans ce projet ? Elle n'écrit que dans le projet par défaut : fil de CE processus encore actif, ou verrou consultatif
    tenu par un autre processus (`flowmon simulate --live`, un autre `serve --simulate`). Un autre projet : jamais."""
    if not is_default_project(request):
        return False
    live = getattr(request.app.state, "live", None)
    if live is not None and live.status in ("starting", "standby", "running", "error") and not live.stopped:
        return True
    return projects.simulation_lock_held(conn)


@router.patch("/site", summary="Modifier le nom et la description de l'usine : fichier du projet, table `site` et nom dans la liste des projets")
def update_site(body: SitePatch, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    editor = editor_of(request)
    if editor is None or not editor.path.is_file():
        raise ApiError(409, "edit_conflict", "The factory file is not available: the site cannot be edited")
    sent = body.model_fields_set
    if "name" in sent and body.name is None:
        raise ApiError(422, "edit_invalid", "name: a non-empty text is required")
    if "timezone" in sent and body.timezone is None:
        raise ApiError(422, "edit_invalid", "timezone: a time zone name is required")
    project = getattr(request.state, "project", None)
    with request.app.state.projects_lock:                   # l'unicité du nom se vérifie et s'écrit sans qu'un autre projet ne se crée entre-temps
        old_tz = conn.execute("SELECT timezone FROM site").fetchone()
        old_tz = None if old_tz is None else (old_tz["timezone"] if isinstance(old_tz, dict) else old_tz[0])
        new_tz = None
        if "timezone" in sent:
            try:
                new_tz = projects.check_timezone(body.timezone.strip())
            except projects.ProjectError as exc:
                raise ApiError(exc.status, exc.code, str(exc)) from None
            if new_tz == old_tz:
                new_tz = None                               # inchangé : rien à redécouper
        if new_tz is not None and simulation_running(request, conn):
            raise ApiError(409, "simulation_running", "The continuous simulation is writing into this factory: stop it before changing the time zone")
        if "name" in sent:
            if projects.name_taken(conn, body.name, exclude_code=None if project is None else project["code"], exclude_default=project is None):
                raise ApiError(409, "name_taken", f"A factory is already named '{body.name}' (names are compared ignoring case, accents and extra spaces)")

        def mutate(text: str) -> str:
            fields: dict = {}
            if "name" in sent:
                fields["name"] = body.name
            if "description" in sent:
                fields["description"] = (body.description or "").strip() or None
            if new_tz is not None:
                fields["timezone"] = new_tz
            return ce.update_site(text, fields) if fields else text

        moved_tz: list[bool] = []

        def journal(before: dict, after: dict):
            """Appelée DANS la transaction du chargement, après l'écriture de `site` : le changement de fuseau (agrégat, dates, répartitions) en fait partie."""
            old, new = before.get("site") or {}, after.get("site") or {}
            moved = editor.summary.get("timezone_change")             # posé par le chargement (loader.apply_config) quand le fuseau de la base change
            moved_tz.append(bool(moved))
            if moved:
                audit.record(conn, user, "config.timezone_change", project=audit.project_code(request, conn), request=request,
                             target=("site", new.get("code"), audit.label_of(new.get("name"))), details=projects.timezone_audit_details(moved))
            changes = audit.diff(old, new, ("name", "description"))
            return ("config.site_edit", ("site", new.get("code"), audit.label_of(new.get("name"))), {"changes": changes}) if changes else None

        try:
            _apply(request, conn, mutate, user, journal, always_call=True)
        except OSError as exc:
            raise ApiError(409, "edit_conflict", f"The factory file cannot be read or written: {exc.strerror or exc}") from None
        if any(moved_tz):                     # agrégat continu TimescaleDB : rafraîchi APRÈS la transaction (l'appel l'interdit dans un bloc) ; sans TimescaleDB : rien
            projects.refresh_daily_aggregate(conn)
        if "name" in sent:                    # nom affiché dans la liste des projets (table commune)
            if project is None:
                conn.execute("UPDATE public.project SET name = %s WHERE is_default", (body.name,))
            else:
                conn.execute("UPDATE public.project SET name = %s WHERE code = %s", (body.name, project["code"]))
    return site_settings(request, conn)
