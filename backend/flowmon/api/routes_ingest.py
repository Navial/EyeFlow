"""Entrée des données réelles (NOTES_O.md §15.1) : réception des lectures de capteurs, état des capteurs, jetons d'ingestion.

* `POST /ingest/readings`   (routeur `ingest_router`) authentifié par `Authorization: Bearer <jeton>` (PAS par cookie de session) ; le jeton désigne l'usine
                            (le paramètre `?project=` est ignoré). Corps `{readings: [{sensor, ts, value}]}`, 5 000 lectures au plus ; réponse
                            `{accepted, duplicates, updated, rejected: [{index, sensor, reason}]}`. Un lot partiellement invalide est accepté pour ses lignes valides.
                            Erreurs : 401 `invalid_token` (jeton absent, inconnu ou révoqué : même réponse), 413 `batch_too_large`, 429 `rate_limited` (+ `Retry-After`).
* `GET  /sensors`           (routeur `router`, `data.read`) capteurs de flux et de niveau (`kind: flow | level`, stock concerné pour un niveau) : statut, protocole,
                            dernière valeur, et pour les capteurs réels : réglages de réception, dernière lecture reçue, nombre de lectures, dernière heure
                            agrégée, état `never` | `ok` | `silent`. Un capteur de niveau réel reçoit ses lectures comme les autres (NOTES_O.md §17.1).
* `GET|POST /ingest/tokens`, `DELETE /ingest/tokens/{id}`   (routeur `tokens_router`, `config.edit`) jetons de l'usine choisie par `?project=` ; le secret n'est
                            renvoyé que par le POST, une seule fois. Audit `config.ingest_token_create|revoke` (nom et préfixe, jamais le secret).

La logique (agrégation horaire, jetons) est dans `flowmon/ingest.py`.
"""
from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import audit, ingest
from ..live import utc_now
from .auth_deps import ApiError, IngestSession, ingest_session, require_permission
from .i18n import Names, get_names
from .util import get_conn, get_site, local_iso

router = APIRouter(tags=["Capteurs"])
ingest_router = APIRouter(tags=["Entrée des données réelles (jeton)"])
tokens_router = APIRouter(tags=["Jetons d'ingestion"], dependencies=[Depends(require_permission("config.edit"))])


def _now(request: Request):
    return getattr(request.app.state, "clock", utc_now)()


# --------------------------------------------------------------------------- réception des lectures
class ReadingsIn(BaseModel):
    """Chaque lecture est vérifiée une à une (`rejected`) : le corps ne fixe que la forme du lot."""
    model_config = ConfigDict(extra="forbid")
    readings: list[Any] = Field(description="lectures `{sensor: code, ts: ISO 8601 avec fuseau, value: nombre}` ; 5 000 au plus")


@ingest_router.post("/ingest/readings", summary="Envoyer des lectures brutes de capteurs (jeton d'ingestion en `Authorization: Bearer`)")
def post_readings(body: ReadingsIn, request: Request, session: IngestSession = Depends(ingest_session)):
    wait = request.app.state.ingest_limiter.hit(session.token["token_id"])
    if wait is not None:
        raise ApiError(429, "rate_limited", "Too many requests for this token, please retry later", headers={"Retry-After": str(max(1, math.ceil(wait)))})
    if len(body.readings) > ingest.MAX_BATCH:
        raise ApiError(413, "batch_too_large", f"A request carries at most {ingest.MAX_BATCH} readings")
    with session.conn.transaction():
        return ingest.ingest_batch(session.conn, body.readings, _now(request))


# --------------------------------------------------------------------------- état des capteurs
SENSORS_SQL = """
    SELECT s.code, s.model, s.protocol, s.status, s.installed_at, s.notes, f.code AS flow_code, f.measurement_mode,
           s.entity_code AS level_entity, s.resource_code AS level_resource, e.name AS level_entity_name,
           f.from_entity, f.to_entity, ef.name AS from_name, et.name AS to_name, lm.last_ts, lm.last_origin,
           s.flow_id, COALESCE(f.active, FALSE) AS flow_active, COALESCE(e.active, FALSE) AS entity_active, s.nature, s.factor, s.rollover, s.max_gap_minutes, r.unit,
           lr.ts AS reading_ts, lr.value AS reading_value, lr.received_at AS reading_received_at, COALESCE(rc.n, 0) AS reading_count,
           src.code AS source_code, src.stale_after_hours, agg.last_hour,
           COALESCE((SELECT array_agg(fs.source_id) FROM flow_source fs
                     WHERE fs.sensor_id = s.sensor_id AND fs.kind = 'sensor' AND fs.status <> 'retired'), '{}') AS source_ids
    FROM sensor s LEFT JOIN flow f ON f.flow_id = s.flow_id LEFT JOIN entity e ON e.code = s.entity_code
    LEFT JOIN entity ef ON ef.code = f.from_entity LEFT JOIN entity et ON et.code = f.to_entity
    LEFT JOIN resource r ON r.code = COALESCE(f.resource_code, s.resource_code)
    LEFT JOIN LATERAL (
        (SELECT ts AS last_ts, origin AS last_origin FROM measurement WHERE flow_id = s.flow_id ORDER BY ts DESC LIMIT 1)
        UNION ALL
        (SELECT ts, origin FROM storage_reading WHERE entity_code = s.entity_code AND resource_code = s.resource_code ORDER BY ts DESC LIMIT 1)
        ORDER BY last_ts DESC LIMIT 1) lm ON TRUE
    LEFT JOIN LATERAL (SELECT ts, value, received_at FROM sensor_reading WHERE sensor_id = s.sensor_id ORDER BY ts DESC LIMIT 1) lr ON TRUE
    LEFT JOIN LATERAL (SELECT count(*) AS n FROM sensor_reading WHERE sensor_id = s.sensor_id) rc ON TRUE
    LEFT JOIN LATERAL (SELECT fs.source_id, fs.code, fs.stale_after_hours FROM flow_source fs WHERE fs.sensor_id = s.sensor_id AND fs.kind = 'sensor'
                       ORDER BY (fs.status = 'retired'), fs.priority, fs.source_id LIMIT 1) src ON TRUE
    LEFT JOIN LATERAL (SELECT CASE WHEN s.flow_id IS NULL
                                   THEN (SELECT max(ts) FROM storage_reading sr WHERE sr.entity_code = s.entity_code AND sr.resource_code = s.resource_code
                                           AND sr.origin = 'sensor')
                                   ELSE (SELECT max(ts) FROM flow_source_value v WHERE v.source_id = src.source_id AND v.origin = 'sensor')
                              END AS last_hour) agg ON TRUE
    WHERE COALESCE(f.active, e.active, TRUE)          -- le capteur d'un flux ou d'un stock supprimé n'est plus à surveiller
    ORDER BY s.code"""


@router.get("/sensors", summary="Capteurs : statut, protocole, dernière valeur, et pour un capteur réel : réglages, dernière lecture reçue, état")
def sensors(request: Request, conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names)):
    """`kind` : `flow` (capteur d'un flux, `flow_code`) ou `level` (capteur de niveau d'un stock : `level_entity` + `level_resource`).
    `last_ts` / `last_origin` / `hours_since_last` : dernière valeur HORAIRE du flux (ou relevé de niveau). `ingestable` : le capteur reçoit des lectures
    (pas un capteur simulé ou retiré). Pour lui seulement : `nature`, `factor`, `rollover`, `max_gap_minutes`, `last_reading`
    (`{ts, value, received_at}`), `reading_count`, `last_hour` (dernière heure agrégée : valeur horaire du flux, ou niveau de fin d'heure `origin = sensor`)
    et `state` : `never` (aucune lecture reçue), `ok`, `silent` (dernière lecture plus vieille que `stale_after_hours`
    de sa source, 3 h pour un niveau, ET que `max_gap_minutes`, la durée de silence acceptée).
    Un capteur de niveau n'a ni `nature` ni `rollover` (null). Pour un capteur non ingérable, ces champs valent null (`reading_count` 0)."""
    return sensor_rows(request, conn, site, names)


def sensor_rows(request: Request, conn, site, names: Names) -> list[dict]:
    """Les lignes de `GET /sensors` (réutilisées par la création et la modification d'un capteur)."""
    rows = conn.execute(SENSORS_SQL).fetchall()
    db_now = conn.execute("SELECT now() AS n").fetchone()["n"]
    now, tz = _now(request), site["tz"]
    for r in rows:
        ingestable = ingest.unusable_reason({"flow_id": r["flow_id"], "protocol": r["protocol"], "status": r["status"], "source_ids": r["source_ids"],
                                             "flow_active": r["flow_active"], "entity_code": r["level_entity"],
                                             "entity_active": r["entity_active"]}) is None
        r["kind"] = "flow" if r["flow_id"] is not None else "level"
        from_entity, to_entity = r.pop("from_entity"), r.pop("to_entity")
        r["from_names"], r["to_names"] = (names.of("entity", from_entity), names.of("entity", to_entity)) if from_entity else (None, None)   # à quoi sert le capteur,
        r["level_entity_names"] = names.of("entity", r["level_entity"]) if r["level_entity"] else None                                       # noms traduits comme /flows/overview
        r["installed_at"] = r["installed_at"].isoformat() if r["installed_at"] else None
        r["hours_since_last"] = None if r["last_ts"] is None else max(0.0, round((db_now - r["last_ts"]).total_seconds() / 3600, 1))
        r["last_ts"] = local_iso(r["last_ts"], tz)
        r["ingestable"] = ingestable
        r["last_reading"] = None if r["reading_ts"] is None else {"ts": local_iso(r["reading_ts"], tz), "value": r["reading_value"],
                                                                  "received_at": local_iso(r["reading_received_at"], tz)}
        r["state"] = ingest.sensor_state(r["reading_count"], r["reading_ts"], now, r["stale_after_hours"], r["max_gap_minutes"]) if ingestable else None
        r["last_hour"] = local_iso(r["last_hour"], tz) if ingestable else None
        if r["flow_id"] is None:                                                            # capteur de niveau : ni nature ni rebouclage ;
            r["nature"] = r["rollover"] = None                                              # facteur et écart seulement s'il reçoit des lectures
            if not ingestable:
                r["factor"] = r["max_gap_minutes"] = None
        for key in ("reading_ts", "reading_value", "reading_received_at", "stale_after_hours", "source_ids", "flow_id", "flow_active", "entity_active"):
            del r[key]
    return rows


# --------------------------------------------------------------------------- jetons
class TokenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=ingest.NAME_MAX, description="à quel collecteur ou usage sert ce jeton (affiché dans la liste)")

    @field_validator("name")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


def _token_payload(token: dict, tz) -> dict:
    out = {**token}
    for key in ("created_at", "last_used_at", "revoked_at"):
        out[key] = local_iso(out[key], tz)
    return out


@tokens_router.get("/ingest/tokens", summary="Jetons d'ingestion de l'usine (jamais le secret) : nom, préfixe, dernier usage, révocation")
def list_tokens(request: Request, conn=Depends(get_conn), site=Depends(get_site)):
    return [_token_payload(t, site["tz"]) for t in ingest.list_tokens(conn, audit.project_code(request, conn))]


@tokens_router.post("/ingest/tokens", status_code=201, summary="Créer un jeton d'ingestion : le secret n'est renvoyé qu'ici, une seule fois")
def create_token(body: TokenIn, request: Request, response: Response, user=Depends(require_permission("config.edit")), conn=Depends(get_conn),
                 site=Depends(get_site)):
    project = audit.project_code(request, conn)
    with conn.transaction():
        token = ingest.create_token(conn, project, body.name, user["id"] if user else None)
        audit.record(conn, user, "config.ingest_token_create", project=project, target=("ingest_token", token["id"], token["name"]), request=request,
                     details={"id": token["id"], "name": token["name"], "prefix": token["prefix"]})
    response.headers["Cache-Control"] = "no-store"
    return _token_payload(token, site["tz"])


@tokens_router.delete("/ingest/tokens/{token_id}", status_code=204, summary="Révoquer un jeton (il reste dans la liste, refusé)")
def revoke_token(token_id: int, request: Request, user=Depends(require_permission("config.edit")), conn=Depends(get_conn)):
    project = audit.project_code(request, conn)
    before = ingest.get_token(conn, project, token_id)
    if before is None:
        raise ApiError(404, "unknown_token", f"Unknown ingestion token {token_id}")
    if before["revoked_at"] is not None:
        return Response(status_code=204)                                   # déjà révoqué : rien à faire, rien à journaliser
    with conn.transaction():
        ingest.revoke_token(conn, project, token_id, _now(request))
        audit.record(conn, user, "config.ingest_token_revoke", project=project, target=("ingest_token", token_id, before["name"]), request=request,
                     details={"id": token_id, "name": before["name"], "prefix": before["prefix"]})
    return Response(status_code=204)
