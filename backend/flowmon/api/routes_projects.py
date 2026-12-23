"""Projets (usines) : lister, créer, supprimer. Voir flowmon/projects.py pour le modèle (un projet = un schéma + un fichier YAML).

Lister : toute personne qui peut lire les données (`data.read`). Créer : `config.edit` (admin, manager). Supprimer : `POST /projects/{code}/delete` (`users.manage`) avec `{confirm, password}` (NOTES_O §9.3). Un nouveau projet est vide ;
on peut y reprendre d'un autre projet toutes les ressources (et leurs groupes) et / ou tous les équipements (et leurs zones) : jamais les flux.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from psycopg.rows import tuple_row
from pydantic import BaseModel, ConfigDict, Field

from .. import audit, projects, wiki, wiki_seed
from ..config import ConfigError, parse_config
from ..loader import LoaderError, apply_config
from ..auth.ratelimit import LoginRateLimiter
from .auth_deps import ApiError, auth_settings, login_limiter, optional_session, require_permission
from .routes_auth import check_account_password
from .routes_edit import project_editor
from .util import get_conn

list_router = APIRouter(tags=["Projets"])
edit_router = APIRouter(tags=["Projets"], dependencies=[Depends(require_permission("config.edit"))])
admin_router = APIRouter(tags=["Projets"])        # supprimer : users.manage, déclaré route par route (voir `can_delete_projects`)
log = logging.getLogger("flowmon.projects")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class ProjectCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=80, description="nom de l'usine ; le code (a-z, 0-9, _) en est déduit")
    copy_from: str | None = Field(None, description="code du projet dont on reprend des éléments")
    copy_resources: bool = Field(False, description="reprendre TOUTES les ressources et leurs groupes")
    copy_machines: bool = Field(False, description="reprendre TOUS les équipements et leurs zones (pas les flux)")
    timezone: str | None = Field(None, max_length=64, description="fuseau horaire IANA (ex. Europe/Brussels) ; défaut : celui du projet source, sinon du projet par défaut")
    currency: str | None = Field(None, description="devise, 3 lettres majuscules (ex. EUR) ; défaut : celle du projet source, sinon du projet par défaut")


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
    try:
        timezone = projects.check_timezone(body.timezone) if body.timezone is not None else None
    except projects.ProjectError as exc:
        raise ApiError(exc.status, exc.code, str(exc)) from None
    if body.currency is not None and not CURRENCY_RE.match(body.currency):
        raise ApiError(422, "edit_invalid", "currency: 3 uppercase letters expected (e.g. EUR)")
    wants_copy = body.copy_resources or body.copy_machines
    if wants_copy and not body.copy_from:
        raise ApiError(422, "edit_invalid", "`copy_from` is required to copy resources or equipment")
    with request.app.state.projects_lock:
        projects.ensure_default_project(conn)
        if projects.name_taken(conn, body.name):          # le nom d'une usine est unique (insensible à la casse, aux accents, aux espaces en trop)
            raise ApiError(409, "name_taken", f"A factory is already named '{body.name}' (names are compared ignoring case, accents and extra spaces)")
        source_text, origin = None, None
        if wants_copy:
            origin = projects.get_project(conn, body.copy_from)
            if origin is None:
                raise ApiError(404, "not_found", f"Unknown project: {body.copy_from}")
            source_text = _source_text(request, origin)
        site = _site_of(conn, origin)
        site = {"timezone": timezone or site["timezone"], "currency": body.currency or site["currency"]}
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
                audit.record(conn, user, "config.project_create", project=code, target=("project", code, body.name), request=request, details={
                    "timezone": site["timezone"], "currency": site["currency"],
                    "copy_from": body.copy_from if wants_copy else None, "copy_resources": body.copy_resources, "copy_machines": body.copy_machines})
        except LoaderError as exc:
            _undo(conn, schema, path)
            raise ApiError(409, "edit_conflict", str(exc)) from None
        except BaseException:
            _undo(conn, schema, path)
            raise
        finally:
            conn.row_factory = row_factory
    _load_docs(conn, schema, code)
    return {"code": code, "name": body.name, "is_default": False}


def _load_docs(conn, schema: str, code: str) -> None:
    """Pages de documentation livrées avec l'application. Un échec n'annule pas la création : `flowmon load-docs` les recharge."""
    try:
        with projects.use_schema(conn, schema):
            wiki_seed.load(conn)
            wiki.adopt_entity_descriptions(conn)
    except Exception:
        log.warning("documentation non chargée pour le projet '%s'", code, exc_info=True)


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


def can_delete_projects(request: Request, session=Depends(optional_session)):
    """`users.manage` ; sans authentification (`--no-auth`) tout est ouvert comme les autres routes d'édition (la permission, elle, est
    réservée aux comptes : `require_permission` la refuserait avec `auth_disabled`)."""
    if not auth_settings(request).enabled:
        return None
    return require_permission("users.manage")(request, session)


class ProjectDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: str = Field(max_length=200, description="doit être identique au code du projet")
    password: str | None = Field(None, max_length=1024, description="mot de passe du compte connecté (ignoré, donc facultatif, sans authentification)")


@admin_router.post("/projects/{code}/delete", status_code=204, response_class=Response,
                   summary="Supprimer un projet (schéma, mesures, fichier et ligne de la liste) ; jamais le projet par défaut ; exige le code ET le mot de passe du compte")
def delete_project(code: str, body: ProjectDelete, request: Request, conn=Depends(get_conn), user: dict | None = Depends(can_delete_projects),
                   limiter: LoginRateLimiter = Depends(login_limiter)):
    with request.app.state.projects_lock:
        project = projects.get_project(conn, code)
        if project is None:
            raise ApiError(404, "not_found", f"Unknown project: {code}")
        if project["is_default"]:
            raise ApiError(409, "edit_conflict", "The default project cannot be deleted")
        if body.confirm != project["code"]:
            raise ApiError(422, "edit_invalid", "`confirm` must be the code of the project to delete")
        if user is not None:                              # avec comptes : 2e confirmation par le mot de passe de la session ; --no-auth : rien à demander
            if body.password is None:
                raise ApiError(422, "edit_invalid", "`password` (the password of the signed-in account) is required")
            check_account_password(conn, request, user, body.password, limiter)
        with conn.transaction():
            projects.drop_schema(conn, project["schema_name"])
            conn.execute("DELETE FROM public.project WHERE code = %s", (project["code"],))
            audit.record(conn, user, "config.project_delete", project=project["code"], target=("project", project["code"], project["name"]), request=request)
        folder = getattr(request.app.state, "projects_dir", None)
        if folder is not None and project.get("config_file"):
            path = (folder / project["config_file"]).resolve()
            request.app.state.editors.pop(path, None)
            if path.parent == folder.resolve():          # jamais un fichier hors du dossier des projets
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    log.warning("Projet '%s' supprimé, mais son fichier %s n'a pas pu l'être : %s", code, path, exc)
        log.info("Projet '%s' supprimé par %s", code, user["email"] if user else "(sans authentification)")
    return Response(status_code=204)
