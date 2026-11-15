"""Projets (usines) : lister, créer. Voir flowmon/projects.py pour le modèle (un projet = un schéma + un fichier YAML).

Lister : toute personne qui peut lire les données (`data.read`). Créer : `config.edit` (admin, manager). Un nouveau projet est vide ;
on peut y reprendre d'un autre projet toutes les ressources (et leurs groupes) et / ou tous les équipements (et leurs zones) : jamais les flux.
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from psycopg.rows import tuple_row
from pydantic import BaseModel, ConfigDict, Field

from .. import projects
from ..config import ConfigError, parse_config
from ..loader import LoaderError, apply_config
from .auth_deps import ApiError, require_permission
from .routes_edit import project_editor
from .util import get_conn

list_router = APIRouter(tags=["Projets"])
edit_router = APIRouter(tags=["Projets"], dependencies=[Depends(require_permission("config.edit"))])


class ProjectCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=80, description="nom de l'usine ; le code (a-z, 0-9, _) en est déduit")
    copy_from: str | None = Field(None, description="code du projet dont on reprend des éléments")
    copy_resources: bool = Field(False, description="reprendre TOUTES les ressources et leurs groupes")
    copy_machines: bool = Field(False, description="reprendre TOUS les équipements et leurs zones (pas les flux)")


def _public(row: dict) -> dict:
    return {"code": row["code"], "name": row["name"], "is_default": row["is_default"]}


@list_router.get("/projects", summary="Projets (usines) ; le premier est le projet par défaut")
def list_projects(conn=Depends(get_conn)):
    return [_public(p) for p in projects.list_projects(conn)]


def _source_text(request: Request, project: dict) -> str:
    editor = getattr(request.app.state, "editor", None) if project["is_default"] else project_editor(request.app, project)
    if editor is None:
        raise ApiError(409, "edit_conflict", f"The file of project '{project['code']}' is not available: nothing to copy from")
    return editor.read()


def _write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


@edit_router.post("/projects", status_code=201, summary="Créer un projet (usine vide, ou avec des ressources / équipements repris d'un autre)")
def create_project(body: ProjectCreate, request: Request, conn=Depends(get_conn), user: dict | None = Depends(require_permission("config.edit"))):
    folder = getattr(request.app.state, "projects_dir", None)
    if folder is None:
        raise ApiError(409, "edit_disabled", "Creating projects is disabled: the API has no folder for project files "
                                             "(start it with `flowmon serve --config <file>` or set FLOWMON_PROJECTS_DIR).")
    wants_copy = body.copy_resources or body.copy_machines
    if wants_copy and not body.copy_from:
        raise ApiError(422, "edit_invalid", "`copy_from` is required to copy resources or equipment")
    with request.app.state.projects_lock:
        projects.ensure_default_project(conn)
        source_text, origin = None, None
        if wants_copy:
            origin = projects.get_project(conn, body.copy_from)
            if origin is None:
                raise ApiError(404, "not_found", f"Unknown project: {body.copy_from}")
            source_text = _source_text(request, origin)
        site = _site_of(conn, origin)
        code = projects.unique_code(conn, projects.slugify(body.name))
        text = projects.render_project_yaml(code, body.name, site["timezone"], site["currency"], source_text,
                                            copy_resources=body.copy_resources, copy_machines=body.copy_machines)
        try:
            cfg = parse_config(text.encode("utf-8"))
        except ConfigError as exc:
            raise ApiError(422, "config_invalid", "The new project's configuration would not be valid", extra={"errors": exc.errors}) from None
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ApiError(500, "edit_disabled", f"Cannot create the project folder: {exc}") from None
        file = f"{code}.yaml"
        path = folder / file
        schema = projects.create_schema(conn, code, site["timezone"])        # hors transaction (TimescaleDB), supprimé en cas d'échec
        row_factory = conn.row_factory
        conn.row_factory = tuple_row                 # le loader (partagé avec la CLI) lit des tuples, le pool des dict
        try:
            _write(path, text)
            with conn.transaction():
                with projects.use_schema(conn, schema):
                    apply_config(conn, cfg)
                conn.execute("INSERT INTO public.project (code, name, schema_name, config_file, created_by) VALUES (%s, %s, %s, %s, %s)",
                             (code, body.name, schema, file, user["id"] if user else None))
        except LoaderError as exc:
            _undo(conn, schema, path)
            raise ApiError(409, "edit_conflict", str(exc)) from None
        except BaseException:
            _undo(conn, schema, path)
            raise
        finally:
            conn.row_factory = row_factory
    return {"code": code, "name": body.name, "is_default": False}


def _site_of(conn, origin: dict | None) -> dict:
    """Fuseau et devise du nouveau projet : ceux du projet dont on reprend des éléments, sinon ceux du projet par défaut."""
    if origin is not None and not origin["is_default"]:
        row = projects._row(conn, f'SELECT timezone, currency FROM "{origin["schema_name"]}".site LIMIT 1')
        if row:
            return row
    return projects.default_site(conn)


def _undo(conn, schema: str, path: Path) -> None:
    projects.drop_schema(conn, schema)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass
