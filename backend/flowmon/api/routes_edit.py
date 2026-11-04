"""Édition de la configuration depuis l'interface : ressources, zones, entités (et leurs flux).

Le fichier d'usine reste la référence. Une modification suit le même chemin que `check-config` puis `load-config` :
texte du fichier modifié (config_edit) -> validation complète (config.parse_config) -> chargement en base
(loader.apply_config) -> écriture du fichier. Le tout dans UNE transaction : si une étape échoue, ni la base ni le
fichier ne changent. Activé seulement quand l'API connaît le fichier (`flowmon serve --config <fichier>`).
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from psycopg.rows import tuple_row
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import config_edit as ce
from ..config import I18N_LANGS, RESOURCE_CATEGORIES, ConfigError, parse_config
from ..loader import LoaderError, apply_config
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

    def read(self) -> str:
        return self.path.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")

    def change(self, conn, mutate: Callable[[str], str]) -> dict:
        with self.lock:
            raw = self.path.read_bytes()
            text = raw.decode("utf-8-sig")
            crlf = "\r\n" in text                       # on garde les fins de ligne et l'éventuel BOM du fichier
            new = mutate(text.replace("\r\n", "\n"))
            data = (BOM if raw.startswith(BOM) else b"") + (new.replace("\n", "\r\n") if crlf else new).encode("utf-8")
            cfg = parse_config(data)                    # ConfigError : rien n'est écrit
            written = False
            row_factory = conn.row_factory
            conn.row_factory = tuple_row                 # le loader (partagé avec la CLI) lit des tuples, le pool des dict
            try:
                with conn.transaction():
                    summary = apply_config(conn, cfg)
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


def editor_of(request: Request) -> ConfigEditor | None:
    return getattr(request.app.state, "editor", None)


EDIT_CODES = {404: "not_found", 409: "edit_conflict", 422: "edit_invalid"}


def _apply(request: Request, conn, mutate: Callable[[str], str]) -> dict:
    """Erreurs au format du contrat `{detail, code}` (l'interface traduit à partir du code) :
    edit_disabled (409), not_found (404), edit_conflict (409 : code déjà pris, autre usine), edit_invalid (422),
    config_invalid (422, + `errors` : la liste des erreurs de validation, en français comme `flowmon check-config`)."""
    editor = editor_of(request)
    if editor is None:
        raise ApiError(409, "edit_disabled", "Editing is disabled: the API does not know the factory file "
                                            "(start it with `flowmon serve --config <file>`).")
    try:
        result = editor.change(conn, mutate)
    except ce.EditError as exc:
        raise ApiError(exc.status, EDIT_CODES.get(exc.status, "edit_invalid"), str(exc)) from None
    except ConfigError as exc:
        raise ApiError(422, "config_invalid", "The configuration would no longer be valid", extra={"errors": exc.errors}) from None
    except LoaderError as exc:
        raise ApiError(409, "edit_conflict", str(exc)) from None
    cfg = result.pop("_cfg")
    live = getattr(request.app.state, "live", None)
    if live is not None:                         # la simulation en continu suit la nouvelle configuration
        live.reload_config(cfg)
    return result


# ----------------------------------------------------------------------------- corps des requêtes
class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


def _check_name(value):
    """Nom : un texte, ou un dictionnaire {en, fr, it} (au moins une langue) comme dans le fichier d'usine."""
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
    name: str | dict[str, str] = Field(description="texte, ou {en, fr, it} (au moins une langue)")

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
    description: str | None = Field(None, max_length=500)


class ZoneCreate(ZoneIn):
    code: str = Field(pattern=CODE, max_length=60)


class FlowIn(_In):
    code: str | None = Field(None, description="flux existant à garder tel quel ; vide = nouveau flux")
    direction: Literal["in", "out"] | None = Field(None, description="in = entrée de l'entité, out = sortie")
    resource: str | None = None
    other: str | None = Field(None, description="entité à l'autre bout du flux")
    loss: bool = False
    description: str | None = Field(None, max_length=500)


class EntityIn(_Named):
    kind: Literal["source", "machine", "distribution", "storage", "sink"]
    type: str | None = Field(None, pattern=r"^[a-z0-9_]*$", max_length=60, description="type libre (compresseur...)")
    zone: str | None = None
    icon: str | None = Field(None, pattern=ICON)
    description: str | None = Field(None, max_length=500)
    attributes: dict[str, str | int | float | bool] = Field(default_factory=dict)
    flows: list[FlowIn] | None = Field(None, description="liste COMPLÈTE des flux de l'entité ; absent = inchangés")

    @field_validator("attributes")
    @classmethod
    def _attributes(cls, v):
        bad = [k for k in v if not ce.CODE_RE.match(k)]
        if bad:
            raise ValueError(f"nom de caractéristique invalide : {', '.join(bad)} (minuscules sans accents, chiffres et _)")
        return v


class EntityCreate(EntityIn):
    code: str = Field(pattern=CODE, max_length=60)


def _fields(body: _In) -> dict:
    return body.model_dump(exclude={"code", "flows"})


def _flows(body: EntityIn) -> list[dict] | None:
    return None if body.flows is None else [f.model_dump() for f in body.flows]


# ----------------------------------------------------------------------------- routes
@router.get("/config/editable", summary="Contenu modifiable du fichier d'usine (ressources, zones, entités, flux)")
def editable(request: Request):
    editor = editor_of(request)
    if editor is None:
        return {"enabled": False, "file": None, "reason": "no_config_file"}
    data = ce.load(editor.read())
    pick = lambda section: [x for x in data.get(section) or [] if isinstance(x, dict)]
    flows = [{"code": ce.flow_code(f), "from": f.get("from"), "to": f.get("to"), "resource": f.get("resource"),
              "loss": bool(f.get("loss")), "description": f.get("description")} for f in pick("flows")]
    return {"enabled": True, "file": editor.path.name, "reason": None, "resources": pick("resources"),
            "zones": pick("zones"), "entities": pick("entities"), "flows": flows}


@router.post("/resources", status_code=201, summary="Ajouter une ressource (écrite dans le fichier et chargée en base)")
def create_resource(body: ResourceCreate, request: Request, conn=Depends(get_conn)):
    return {"code": body.code, **_apply(request, conn, lambda t: ce.upsert_resource(t, body.code, _fields(body), True))}


@router.patch("/resources/{code}", summary="Modifier une ressource")
def update_resource(code: str, body: ResourceIn, request: Request, conn=Depends(get_conn)):
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_resource(t, code, _fields(body), False))}


@router.post("/zones", status_code=201, summary="Ajouter une zone")
def create_zone(body: ZoneCreate, request: Request, conn=Depends(get_conn)):
    return {"code": body.code, **_apply(request, conn, lambda t: ce.upsert_zone(t, body.code, _fields(body), True))}


@router.patch("/zones/{code}", summary="Modifier une zone")
def update_zone(code: str, body: ZoneIn, request: Request, conn=Depends(get_conn)):
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_zone(t, code, _fields(body), False))}


@router.post("/entities", status_code=201, summary="Ajouter une machine, source, stock, sortie... avec ses flux")
def create_entity(body: EntityCreate, request: Request, conn=Depends(get_conn)):
    return {"code": body.code,
            **_apply(request, conn, lambda t: ce.upsert_entity(t, body.code, _fields(body), _flows(body), True))}


@router.patch("/entities/{code}", summary="Modifier une entité et ses flux (un flux retiré est désactivé, son historique reste)")
def update_entity(code: str, body: EntityIn, request: Request, conn=Depends(get_conn)):
    return {"code": code, **_apply(request, conn, lambda t: ce.upsert_entity(t, code, _fields(body), _flows(body), False))}
