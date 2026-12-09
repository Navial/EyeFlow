"""Application FastAPI : lecture des données de la base flowmon + comptes et authentification."""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ..auth import store
from ..auth.ratelimit import MAX_PENDING_ACCOUNTS, LoginRateLimiter, RegistrationLimiter
from ..auth.settings import AuthSettings
from ..live import DEFAULT_MARGIN, LiveSettings, LiveSimulator, configure_logging, settings_from_env, utc_now
from .. import scheduler as periodic

DEFAULT_URL = "postgresql://flowmon:flowmon@127.0.0.1:5432/flowmon"
log = logging.getLogger("flowmon.auth")

AUTH_OFF_WARNING = ("AUTHENTIFICATION DÉSACTIVÉE (FLOWMON_AUTH=off) : toutes les routes sont ouvertes à quiconque peut joindre "
                    "ce serveur, y compris l'administration des comptes. À réserver au développement local.")


def create_app(database_url: str | None = None, live: LiveSettings | None = None, *, auth: AuthSettings | None = None,
               limiter: LoginRateLimiter | None = None,
               registration_limiter: RegistrationLimiter | None = None, max_pending: int | None = None, config_path=None,
               projects_dir=None, scheduler: "periodic.SchedulerSettings | None" = None) -> FastAPI:
    """`auth` : réglages d'authentification (défaut : variables FLOWMON_AUTH, FLOWMON_SESSION_HOURS, FLOWMON_COOKIE_SECURE).
    `live` : réglages du simulateur en continu (live.py). None = pas de simulation (cas des tests de l'API).
    `scheduler` : réglages de l'évaluation périodique (scheduler.py : sources et alertes de chaque projet, toutes les heures). None = pas de boucle
    (cas des tests de l'API ; `flowmon serve` et `app_factory` la lancent sauf FLOWMON_SCHEDULER=off / --no-scheduler).
    `config_path` : fichier d'usine modifiable depuis l'interface (routes_edit.py, permission config.edit). None = lecture seule.
    `projects_dir` : dossier des fichiers de projets (autres usines, voir projects.py) ; défaut : FLOWMON_PROJECTS_DIR, sinon `projects/`
    à côté du fichier d'usine, sinon (ni fichier ni variable) la création de projets est désactivée."""
    url = database_url or os.environ.get("DATABASE_URL", DEFAULT_URL)
    settings = auth if auth is not None else AuthSettings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = ConnectionPool(url, min_size=1, max_size=8, open=False,
                              kwargs={"row_factory": dict_row, "autocommit": True,
                                      "options": "-c jit=off"})   # le JIT ralentit ces requêtes courtes
        pool.open(wait=True, timeout=10)
        app.state.pool = pool
        if not settings.enabled:
            log.warning(AUTH_OFF_WARNING)
        else:
            try:                                                   # nettoyage des sessions expirées au démarrage
                with pool.connection() as conn:
                    store.purge_expired_sessions(conn)
            except psycopg.Error as exc:
                log.error("Tables d'authentification illisibles (%s) : appliquer les migrations (flowmon load-config ou "
                          "db/migrations/002_auth.sql).", str(exc).splitlines()[0])
        # Simulateur en continu : fil daemon avec sa propre connexion, jamais bloquant pour l'API ;
        # une erreur y est journalisée et réessayée, elle ne remonte pas ici.
        simulator = None
        if live is not None:
            configure_logging()
            simulator = LiveSimulator(url, live)
            simulator.start_background()
        app.state.live = simulator
        # Évaluation périodique : fil démon avec sa propre connexion ; laisse le projet par défaut à la simulation si elle tourne ici.
        evaluator = None
        if scheduler is not None:
            configure_logging()
            evaluator = periodic.Scheduler(url, scheduler, simulation_active=lambda: simulator is not None)
            evaluator.start_background()
        app.state.scheduler = evaluator
        app.state.live_margin = live.margin if live is not None else DEFAULT_MARGIN
        app.state.clock = live.clock if live is not None else utc_now       # horloge unique (injectable dans les tests)
        try:
            yield
        finally:
            if evaluator is not None:
                evaluator.stop()
            if simulator is not None:
                simulator.stop()
            pool.close()

    app = FastAPI(title="flowmon API", version="0.2.0", lifespan=lifespan,
                  description="Monitoring des flux d'une usine. Périodes en dates locales de l'usine "
                              "(`from` inclus, `to` exclu). Coûts calculés à la lecture, au prix en vigueur à l'heure de la mesure. "
                              "Authentification par cookie de session `flowmon_session` (POST /auth/login) ; "
                              "les requêtes qui modifient exigent `Content-Type: application/json`.")
    app.state.auth_settings = settings
    app.state.login_limiter = limiter or LoginRateLimiter()
    app.state.registration_limiter = registration_limiter or RegistrationLimiter()
    app.state.max_pending = MAX_PENDING_ACCOUNTS if max_pending is None else max_pending
    from .. import ingest
    app.state.ingest_limiter = ingest.RateLimiter()          # limite de débit par jeton d'ingestion (60 appels / minute), en mémoire

    from .auth_deps import ApiError, require_permission
    from .middleware import ApiGuardMiddleware

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError):
        return JSONResponse({**exc.extra, "detail": exc.detail, "code": exc.code}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, exc: RequestValidationError):
        # Même forme que FastAPI (`detail` = liste d'erreurs) + `code`. Le champ `input` est retiré : il recopierait le
        # corps de la requête, donc les mots de passe, dans la réponse (et dans tout ce qui l'affiche ou la journalise).
        errors = [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]
        return JSONResponse({"detail": jsonable_encoder(errors), "code": "validation_error"}, status_code=422)

    # Ordre : le dernier ajouté est le plus extérieur. CORS à l'extérieur pour que même un 415 porte ses en-têtes CORS.
    app.add_middleware(ApiGuardMiddleware)
    origins = [o.strip() for o in os.environ.get(
        "FLOWMON_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    if "*" in origins:   # jamais de joker avec des cookies : n'importe quel site pourrait lire l'API au nom de l'utilisateur
        log.warning("FLOWMON_CORS_ORIGINS : le joker '*' est ignoré (incompatible avec l'authentification par cookie).")
        origins = [o for o in origins if o != "*"]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["*"])

    from .. import projects
    from . import (routes_admin, routes_alerts, routes_analysis, routes_auth, routes_core, routes_costs, routes_edit, routes_flows, routes_graph,
                   routes_pricing, routes_projects, routes_sources, routes_storage, routes_users, routes_wiki,
                   routes_audit, routes_data, routes_ingest)
    app.state.editor = routes_edit.ConfigEditor(config_path) if config_path else None
    app.state.projects_dir = projects.projects_dir(config_path, projects_dir)
    app.state.editors = {}                       # éditeurs des fichiers de projets, créés à la demande (routes_edit.project_editor)
    app.state.projects_lock = threading.Lock()   # une création de projet à la fois
    data_read = [Depends(require_permission("data.read"))]
    # Toute route de données exige la permission `data.read`. Une nouvelle route de données DOIT être dans cette boucle
    # (ou porter elle-même Depends(require_permission(...))) : un test vérifie que rien n'est ouvert par oubli.
    for module in (routes_core, routes_graph, routes_analysis, routes_admin, routes_storage, routes_wiki, routes_sources,
                   routes_flows, routes_alerts, routes_data, routes_ingest):
        app.include_router(module.router, prefix="/api/v1", dependencies=data_read)
    app.include_router(routes_projects.list_router, prefix="/api/v1", dependencies=data_read)
    # Écran Facture (ex-Coûts), tarifs, prix du marché : en plus de `data.read`, la permission `finance.read` (pas l'ouvrier). Les routes de
    # données qui mêlent quantités et euros (/graph, flux et bilan d'un équipement, pertes...) retirent les euros elles-mêmes.
    finance_read = data_read + [Depends(require_permission("finance.read"))]
    app.include_router(routes_costs.router, prefix="/api/v1", dependencies=finance_read)
    app.include_router(routes_pricing.router, prefix="/api/v1", dependencies=finance_read)      # écriture : finance.edit, déclaré route par route
    # Routes ouvertes ou gérant elles-mêmes leur accès : /health, /auth/* (register et login ouverts, le reste exige une session)
    # /admin/users... (permission users.manage déclarée dans le routeur) et l'édition de la configuration (config.edit, idem).
    for router in (routes_auth.health_router, routes_auth.router, routes_users.router, routes_edit.router, routes_projects.edit_router, routes_projects.admin_router, routes_wiki.edit_router,
                   routes_sources.edit_router, routes_flows.edit_router, routes_audit.router, routes_ingest.tokens_router, routes_ingest.ingest_router):
        app.include_router(router, prefix="/api/v1")
    return app


def app_factory() -> FastAPI:
    """Pour uvicorn : `uvicorn flowmon.api.app:app_factory --factory [--workers N]`.

    Simulation en continu ÉTEINTE par défaut ; FLOWMON_SIMULATION=on la lance (valeur inconnue, ou ancienne FLOWMON_LIVE présente :
    erreur au démarrage). Autres réglages : FLOWMON_CONFIG, FLOWMON_SIM_CONFIG, FLOWMON_LIVE_DAYS, FLOWMON_LIVE_MARGIN. Avec plusieurs
    workers, un verrou consultatif PostgreSQL désigne l'unique worker qui écrit. Évaluation périodique (scheduler.py) ALLUMÉE par défaut :
    FLOWMON_SCHEDULER=off la coupe (valeur inconnue : erreur au démarrage), FLOWMON_SCHEDULER_HOURS règle sa fenêtre ; un verrou consultatif désigne
    l'unique worker qui fait les passes.
    """
    return create_app(live=settings_from_env(), config_path=os.environ.get("FLOWMON_CONFIG") or None, scheduler=periodic.settings_from_env())
