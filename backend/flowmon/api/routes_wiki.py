"""Documentation (mini-wiki) : lire et chercher (data.read) ; écrire, traduire, supprimer (wiki.edit).

* GET    /wiki/config                              {auto_translation} : la traduction automatique est-elle disponible ?
* GET    /wiki/pages?lang=fr[&q=...]               liste des pages, ou résultats de recherche (avec extrait) ;
* GET    /wiki/pages/{id}?lang=fr                  une page : ses versions + le texte de la langue demandée (sinon la langue source) ;
* POST   /wiki/pages                               créer une page {source_lang, title, body} ;
* PUT    /wiki/pages/{id}/versions/{lang}          créer ou modifier une version {title, body, base_rev} (409 si modifiée entre-temps) ;
* DELETE /wiki/pages/{id}/versions/{lang}          supprimer une traduction (pas la version source) ;
* POST   /wiki/pages/{id}/versions/{lang}/auto     traduction automatique de la version source (marquée « auto ») ;
* PUT    /wiki/pages/{id}/move                     déplacer la page {parent_id, before_id} (arborescence) ;
* DELETE /wiki/pages/{id}                          supprimer la page (ses sous-pages remontent d'un niveau) ;
* GET    /wiki/equipment/{code}?lang=fr             la fiche (description) d'un équipement : {page: null} s'il n'en a pas encore ;
* PUT    /wiki/equipment/{code}                    écrire sa description {lang, body, base_rev} : crée la page à la première description ;
* POST   /wiki/images                              envoyer une image {name, data en base64} -> {id, url} ;
* GET    /wiki/images/{id}                         l'image (mise en cache : une image ne change jamais).

La logique est dans flowmon/wiki.py et flowmon/wiki_translate.py ; ici l'accès, la validation et la forme des réponses.
"""
from __future__ import annotations

from contextlib import contextmanager

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel, ConfigDict, Field

from .. import wiki, wiki_translate
from .auth_deps import ApiError, require_permission
from .util import get_conn

router = APIRouter(tags=["Documentation"])
edit_router = APIRouter(tags=["Documentation"], dependencies=[Depends(require_permission("wiki.edit"))])


@contextmanager
def _errors():
    try:
        yield
    except wiki.WikiError as exc:
        raise ApiError(exc.status, exc.code, exc.detail) from None


class PageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_lang: str = Field(description="langue dans laquelle la page est écrite : en, fr ou it")
    title: str = Field(max_length=wiki.MAX_TITLE * 2)
    body: str = Field("", max_length=wiki.MAX_BODY * 2, description="Markdown")


    parent_id: int | None = Field(None, ge=1, description="page parente (absent = racine)")


class PageMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parent_id: int | None = Field(None, ge=1, description="nouvelle page parente (absent = racine)")
    before_id: int | None = Field(None, ge=1, description="page sœur devant laquelle placer celle-ci (absent = à la fin)")


class ImageUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field("image", max_length=200)
    data: str = Field(max_length=int(wiki.MAX_IMAGE_BYTES * 1.4) + 100, description="contenu de l'image encodé en base64")


class VersionSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(max_length=wiki.MAX_TITLE * 2)
    body: str = Field("", max_length=wiki.MAX_BODY * 2, description="Markdown")
    base_rev: int | None = Field(None, ge=1, description="`rev` de la version telle qu'on l'a lue ; absent pour créer la version")


class EquipmentSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lang: str = Field(description="langue de la version écrite : en, fr ou it")
    body: str = Field("", max_length=wiki.MAX_BODY * 2, description="Markdown ; vide sur un équipement sans fiche : rien n'est créé")
    base_rev: int | None = Field(None, ge=1, description="`rev` de la version telle qu'on l'a lue ; absent quand la version n'existe pas encore")


class AutoBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    overwrite: bool = Field(False, description="remplacer une version écrite ou relue par une personne")


def _translator(request: Request, source: str, target: str):
    factory = getattr(request.app.state, "wiki_translator", None)       # tests : traducteur de substitution
    if factory is not None:
        return factory(source, target)
    if not wiki_translate.available():
        raise ApiError(503, "translation_unavailable", "Automatic translation is not configured on this server")
    return wiki_translate.deepl_translator(source, target)


@router.get("/wiki/config", summary="Réglages de la documentation (traduction automatique disponible ?)")
def config(request: Request):
    return {"auto_translation": getattr(request.app.state, "wiki_translator", None) is not None or wiki_translate.available()}


@router.get("/wiki/pages", summary="Pages de documentation, ou résultats d'une recherche")
def pages(lang: str = Query("en", description="langue de l'interface : titres et préférence de recherche"),
          q: str | None = Query(None, max_length=200), conn=Depends(get_conn)):
    with _errors():
        rows = wiki.search(conn, q, lang) if q and q.strip() else wiki.list_pages(conn, lang)
    return {"meta": {"lang": lang, "q": (q or "").strip() or None}, "rows": rows}


@router.get("/wiki/pages/{page_id}", summary="Une page et ses versions")
def page(page_id: int, lang: str | None = Query(None), conn=Depends(get_conn)):
    with _errors():
        return wiki.get_page(conn, page_id, lang)


@edit_router.post("/wiki/pages", status_code=201, summary="Créer une page")
def create(body: PageCreate, conn=Depends(get_conn), user=Depends(require_permission("wiki.edit"))):
    with _errors():
        page_id = wiki.create_page(conn, user["id"] if user else None, body.source_lang, body.title, body.body, body.parent_id)
        return wiki.get_page(conn, page_id)


@edit_router.put("/wiki/pages/{page_id}/versions/{lang}", summary="Créer ou modifier la version d'une langue")
def save(page_id: int, lang: str, body: VersionSave, conn=Depends(get_conn), user=Depends(require_permission("wiki.edit"))):
    with _errors():
        wiki.save_version(conn, page_id, lang, body.title, body.body, body.base_rev, user["id"] if user else None)
        return wiki.get_page(conn, page_id, lang)


@edit_router.delete("/wiki/pages/{page_id}/versions/{lang}", summary="Supprimer une traduction")
def delete_version(page_id: int, lang: str, conn=Depends(get_conn)):
    with _errors():
        wiki.delete_version(conn, page_id, lang)
        return wiki.get_page(conn, page_id)


@edit_router.post("/wiki/pages/{page_id}/versions/{lang}/auto", summary="Traduire automatiquement la version source")
def auto_translate(page_id: int, lang: str, request: Request, body: AutoBody | None = None, conn=Depends(get_conn),
                   user=Depends(require_permission("wiki.edit"))):
    body = body or AutoBody()
    with _errors():
        if lang not in wiki.LANGS:
            raise wiki.WikiError(422, "wiki_invalid", f"Unknown language '{lang}'")
        source = wiki.source_version(conn, page_id)
        if lang == source["lang"]:
            raise wiki.WikiError(409, "wiki_source_version", "This is the source language: there is nothing to translate")
        current = wiki.get_page(conn, page_id, lang)
        existing = next((v for v in current["versions"] if v["lang"] == lang), None)
        if existing is not None and existing["origin"] == "manual" and not body.overwrite:
            raise wiki.WikiError(409, "wiki_overwrite", "A version written by a person exists: confirm to replace it")
        translator = _translator(request, source["lang"], lang)
        try:
            title, text = wiki_translate.translate_page(source["title"], source["body"], translator)
        except wiki_translate.TranslationError as exc:
            raise ApiError(502, "translation_failed", str(exc)) from None
        wiki.save_version(conn, page_id, lang, title, text, existing["rev"] if existing else None, user["id"] if user else None, origin="auto")
        return wiki.get_page(conn, page_id, lang)


@router.get("/wiki/equipment/{code}", summary="Fiche (description) d'un équipement")
def equipment(code: str, lang: str = Query("en"), conn=Depends(get_conn)):
    with _errors():
        return wiki.equipment_doc(conn, code, lang)


@edit_router.put("/wiki/equipment/{code}", summary="Écrire la description d'un équipement (crée sa page à la première description)")
def save_equipment(code: str, body: EquipmentSave, conn=Depends(get_conn), user=Depends(require_permission("wiki.edit"))):
    with _errors():
        return wiki.save_equipment_doc(conn, code, body.lang, body.body, body.base_rev, user["id"] if user else None)


@edit_router.put("/wiki/pages/{page_id}/move", summary="Déplacer une page dans l'arborescence")
def move(page_id: int, body: PageMove, conn=Depends(get_conn)):
    with _errors():
        wiki.move_page(conn, page_id, body.parent_id, body.before_id)
        return wiki.get_page(conn, page_id)


@edit_router.post("/wiki/images", status_code=201, summary="Envoyer une image")
def upload_image(body: ImageUpload, conn=Depends(get_conn), user=Depends(require_permission("wiki.edit"))):
    with _errors():
        return wiki.store_image(conn, user["id"] if user else None, body.name, body.data)


@router.get("/wiki/images/{image_id}", summary="Une image de la documentation")
def image(image_id: int, request: Request, conn=Depends(get_conn)):
    with _errors():
        row = wiki.get_image(conn, image_id)
    etag = f'"{row["sha256"][:32]}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff",
               "Content-Security-Policy": "default-src 'none'; sandbox"}
    if request.headers.get("if-none-match") == etag:
        return RawResponse(status_code=304, headers=headers)
    return RawResponse(content=bytes(row["data"]), media_type=row["content_type"], headers=headers)


@edit_router.delete("/wiki/pages/{page_id}", status_code=204, summary="Supprimer la page")
def delete(page_id: int, conn=Depends(get_conn)):
    with _errors():
        wiki.delete_page(conn, page_id)
    return Response(status_code=204)
