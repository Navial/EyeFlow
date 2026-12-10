"""Alertes (lot 1), horaires de l'usine et notifications par e-mail.

Lecture (`data.read`, rangée dans la boucle de `app.py`) :
* GET  /alerts            filtres `status` (liste séparée par des virgules), `severity`, `rule`, `flow`, `entity`, `resource`, `since`, `limit`, `offset`
* GET  /alerts/summary    {open, by_severity (NON acquittées), unacknowledged} pour la pastille
* GET  /alerts/rules      réglages effectifs de chaque règle + schéma des paramètres
* GET  /site/schedule     horaires hebdomadaires et fermetures (heures locales du site)
Écriture : `alerts.ack` (POST /alerts/{id}/ack et /unack), `config.edit` (PUT /alerts/rules/{rule}, PUT /site/schedule). Destinataires des e-mails (liste de l'usine) :
`users.manage` (GET, POST /alert-recipients, PATCH et DELETE /alert-recipients/{id}). Chaque route porte sa permission en plus de `data.read`.

Les messages ne sont jamais du texte : `message = {"key": "alerts.msg.<variante>", "params": {...}}` (voir `alerts.message_of`) ; l'interface les traduit.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .. import alerts, audit, notify
from .. import schedule as sched
from .auth_deps import ApiError, require_permission
from .util import UTC, get_conn

router = APIRouter(tags=["Alertes"])

STATUSES = ("open", "acknowledged", "resolved")
MAX_COMMENT = 500
MAX_LIMIT = 500


def _iso(ts: dt.datetime | None) -> str | None:
    return None if ts is None else ts.astimezone(UTC).isoformat()


def alert_row(r: dict) -> dict:
    """Forme d'une alerte dans `GET /alerts` (dates ISO en UTC)."""
    detail = r["detail"] or {}
    ack = None
    if r["ack_at"] is not None:
        ack = {"user": r["ack_name"], "at": _iso(r["ack_at"]), "comment": r["ack_comment"]}
    return {"id": r["alert_id"], "rule": r["rule"], "severity": r["severity"], "status": r["status"], "flow": r["flow_code"],
            "entity": r["entity_code"], "resource": r["resource_code"], "message": alerts.message_of(r["rule"], detail),
            "started_at": _iso(r["started_at"]), "last_seen_at": _iso(r["last_seen_at"]), "ended_at": _iso(r["ended_at"]),
            "detail": detail, "ack": ack}


SELECT_ALERT = """SELECT a.alert_id, a.rule, a.severity, a.status, a.entity_code, a.resource_code, a.started_at, a.last_seen_at, a.ended_at,
                         a.detail, a.ack_name, a.ack_at, a.ack_comment, f.code AS flow_code
                  FROM alert a LEFT JOIN flow f ON f.flow_id = a.flow_id"""


def _csv(value: str | None, allowed: tuple[str, ...] | None, name: str) -> list[str]:
    items = [x.strip() for x in (value or "").split(",") if x.strip()]
    if allowed is not None:
        bad = [x for x in items if x not in allowed]
        if bad:
            raise ApiError(422, "invalid_filter", f"`{name}`: unknown value {bad[0]!r} (expected {', '.join(allowed)})")
    return items


def _since(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        ts = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(422, "invalid_filter", "`since`: ISO date or datetime expected (e.g. 2026-11-01 or 2026-11-01T06:00:00Z)") from None
    return ts if ts.tzinfo else ts.replace(tzinfo=UTC)


# --------------------------------------------------------------------------- alertes
@router.get("/alerts", summary="Alertes (les en cours d'abord, puis les plus graves, puis les plus récentes)")
def list_alerts(status: str | None = Query(None, description="open, acknowledged, resolved ; plusieurs séparés par des virgules (défaut : toutes)"),
                severity: str | None = Query(None, description="info, warning, critical ; plusieurs séparés par des virgules"),
                rule: str | None = Query(None, description="code de règle ; plusieurs séparés par des virgules"),
                flow: str | None = Query(None, description="code du flux"), entity: str | None = Query(None, description="code de l'équipement"),
                resource: str | None = Query(None, description="code de la ressource"),
                since: str | None = Query(None, description="AAAA-MM-JJ ou ISO : alertes encore en cours à cet instant ou terminées après lui"),
                limit: int = Query(100, ge=1, le=MAX_LIMIT), offset: int = Query(0, ge=0), conn=Depends(get_conn)):
    where, params = [], []
    for column, values in (("a.status", _csv(status, STATUSES, "status")), ("a.severity", _csv(severity, alerts.SEVERITIES, "severity")),
                           ("a.rule", _csv(rule, tuple(alerts.RULES), "rule"))):
        if values:
            where.append(f"{column} = ANY(%s)")
            params.append(values)
    for column, value in (("f.code", flow), ("a.entity_code", entity), ("a.resource_code", resource)):
        if value:
            where.append(f"{column} = %s")
            params.append(value)
    since_ts = _since(since)
    if since_ts is not None:
        where.append("(a.ended_at IS NULL OR a.ended_at > %s)")
        params.append(since_ts)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = conn.execute(f"SELECT count(*) AS n FROM alert a LEFT JOIN flow f ON f.flow_id = a.flow_id {clause}", params).fetchone()["n"]
    rows = conn.execute(
        f"""{SELECT_ALERT} {clause}
            ORDER BY CASE a.status WHEN 'open' THEN 0 WHEN 'acknowledged' THEN 1 ELSE 2 END,
                     CASE a.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, a.started_at DESC, a.alert_id DESC
            LIMIT %s OFFSET %s""", params + [limit, offset]).fetchall()
    return {"total": total, "rows": [alert_row(r) for r in rows]}


@router.get("/alerts/summary", summary="Pastille : alertes en cours, non acquittées par gravité")
def alerts_summary(conn=Depends(get_conn)):
    return alerts.summary_counts(conn)


class AckBody(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    comment: str | None = Field(None, max_length=MAX_COMMENT, description="commentaire facultatif (500 caractères au plus)")


def _one(conn, alert_id: int) -> dict:
    row = conn.execute(f"{SELECT_ALERT} WHERE a.alert_id = %s", (alert_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", f"Alert {alert_id} not found")
    return row


@router.post("/alerts/{alert_id}/ack", summary="Acquitter une alerte ouverte (permission alerts.ack)")
def acknowledge(alert_id: int, body: AckBody | None = None, conn=Depends(get_conn), user: dict | None = Depends(require_permission("alerts.ack"))):
    comment = (body.comment if body else None) or None
    done = conn.execute("""UPDATE alert SET status = 'acknowledged', ack_user = %s, ack_name = %s, ack_at = now(), ack_comment = %s
                           WHERE alert_id = %s AND status = 'open' RETURNING alert_id""",
                        (user["id"] if user else None, (user["display_name"] or user["email"]) if user else None, comment, alert_id)).fetchone()
    row = _one(conn, alert_id)
    if done is None:
        if row["status"] == "resolved":
            raise ApiError(409, "alert_resolved", "This alert is already resolved: there is nothing to acknowledge")
        raise ApiError(409, "already_acknowledged", "This alert is already acknowledged")
    return alert_row(row)


@router.post("/alerts/{alert_id}/unack", summary="Annuler l'acquittement d'une alerte (permission alerts.ack)")
def unacknowledge(alert_id: int, conn=Depends(get_conn), user: dict | None = Depends(require_permission("alerts.ack"))):
    done = conn.execute("""UPDATE alert SET status = 'open', ack_user = NULL, ack_name = NULL, ack_at = NULL, ack_comment = NULL
                           WHERE alert_id = %s AND status = 'acknowledged' RETURNING alert_id""", (alert_id,)).fetchone()
    row = _one(conn, alert_id)
    if done is None:
        if row["status"] == "resolved":
            raise ApiError(409, "alert_resolved", "This alert is already resolved: its acknowledgement can no longer be cancelled")
        raise ApiError(409, "not_acknowledged", "This alert is not acknowledged")
    return alert_row(row)


# --------------------------------------------------------------------------- règles
@router.get("/alerts/rules", summary="Règles d'alerte : activation, gravité, paramètres (valeurs effectives, défauts, schéma)")
def list_rules(conn=Depends(get_conn)):
    settings = alerts.rule_settings(conn)
    return [alerts.rule_to_api(settings[code]) for code in alerts.RULES]


class RuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = Field(None, description="absent = inchangé")
    severity: Literal["info", "warning", "critical"] | None = Field(None, description="absent = inchangée")
    params: dict | None = Field(None, description="réglages à changer ; ceux qui sont absents gardent leur valeur actuelle")


@router.put("/alerts/rules/{rule}", summary="Régler une règle d'alerte (permission config.edit) ; effet à la prochaine évaluation")
def put_rule(rule: str, body: RuleBody, request: Request, conn=Depends(get_conn), user: dict | None = Depends(require_permission("config.edit"))):
    if rule not in alerts.RULES:
        raise ApiError(404, "not_found", f"Unknown rule: {rule}")
    current = alerts.rule_settings(conn)[rule]
    try:
        enabled, severity, stored = alerts.validate_rule_update(
            rule, current["enabled"] if body.enabled is None else body.enabled, body.severity or current["severity"],
            {**current["params"], **(body.params or {})})
    except alerts.RuleError as exc:
        raise ApiError(422, "rule_invalid", "Invalid rule settings: " + "; ".join(exc.errors), extra={"errors": exc.errors}) from None
    with conn.transaction():
        settings = alerts.save_rule(conn, rule, enabled, severity, stored, user["id"] if user else None)
        flat = lambda s: {"enabled": s["enabled"], "severity": s["severity"], **{f"params.{k}": v for k, v in s["params"].items()}}
        old, new = flat(current), flat(settings)
        changes = audit.diff(old, new, ["enabled", "severity", *sorted((old.keys() | new.keys()) - {"enabled", "severity"})])
        if changes:
            audit.record(conn, user, "config.alert_rule_edit", project=audit.project_code(request, conn), target=("alert_rule", rule, rule), request=request,
                         details={"changes": changes})
    return alerts.rule_to_api(settings)


# --------------------------------------------------------------------------- horaires de l'usine
@router.get("/site/schedule", summary="Horaires d'ouverture (heures locales du site) et fermetures / ouvertures exceptionnelles")
def get_schedule(conn=Depends(get_conn)):
    schedule = sched.load_schedule(conn)
    if schedule is None:
        raise ApiError(503, "no_site", "Empty database: load the factory first (flowmon load-config <file>)")
    return schedule.to_api()


class ScheduleBody(BaseModel):
    model_config = ConfigDict(extra="ignore")           # `timezone` et `declared` renvoyés par le GET peuvent être renvoyés tels quels
    weekly: dict = Field(description='{"1": [["06:00","22:00"]], ..., "7": []} : lundi = 1 ; "24:00" permis en fin ; [] = fermé')
    closures: list = Field(default_factory=list, description='[{"from": "2026-12-24", "to": "2027-01-02", "label": "...", "kind": "closed"|"open"}]')


@router.put("/site/schedule", summary="Remplacer les horaires et les fermetures (permission config.edit) ; l'usine déclarée dans le fichier n'y touche plus")
def put_schedule(body: ScheduleBody, request: Request, conn=Depends(get_conn), user: dict | None = Depends(require_permission("config.edit"))):
    errors: list[str] = []
    weekly = sched.normalize_weekly(body.weekly, errors)
    closures = sched.normalize_closures(body.closures, errors)
    if errors:
        raise ApiError(422, "schedule_invalid", "Invalid schedule: " + "; ".join(errors), extra={"errors": errors})
    with conn.transaction():
        if conn.execute("SELECT 1 AS ok FROM site").fetchone() is None:
            raise ApiError(503, "no_site", "Empty database: load the factory first (flowmon load-config <file>)")
        previous = sched.load_schedule(conn)
        saved = sched.save_schedule(conn, weekly, closures)
        changes = audit.diff(None if previous is None else previous.to_api(), saved.to_api(), ("weekly", "closures"))
        if changes:
            audit.record(conn, user, "config.schedule_edit", project=audit.project_code(request, conn), target=("schedule", None, None), request=request,
                         details={"changes": changes})
    return saved.to_api()


# --------------------------------------------------------------------------- destinataires des e-mails d'alerte (Administration > Notifications)
Severity = Literal["info", "warning", "critical"]
Language = Literal["fr", "en", "it"]
EMAIL_MAX = 254


class RecipientIn(BaseModel):
    """Un compte (`user_id`) OU une adresse libre (`email`, avec sa `language`, `fr` par défaut) ; `min_severity` : `warning` par défaut."""
    model_config = ConfigDict(extra="forbid")
    user_id: int | None = Field(None, description="compte actif de l'application")
    email: str | None = Field(None, max_length=EMAIL_MAX, description="adresse libre (sans compte)")
    language: Language | None = Field(None, description="langue des e-mails d'une adresse libre (défaut fr) ; refusée pour un compte, qui a la sienne")
    min_severity: Severity = "warning"


class RecipientPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_severity: Severity | None = None
    language: Language | None = Field(None, description="adresse libre seulement")


def _clean_email(raw: str) -> str:
    email = raw.strip().lower()
    if not (3 <= len(email) <= EMAIL_MAX) or email.count("@") != 1 or " " in email or email.startswith("@") or email.endswith("@") or "." not in email.split("@")[1]:
        raise ApiError(422, "invalid_email", "The e-mail address is not valid")
    return email


RECIPIENT_SQL = """SELECT r.recipient_id AS id, r.user_id, u.display_name AS name, COALESCE(u.email, r.email) AS email, u.status AS account_status,
                          COALESCE(u.language, r.language) AS language, r.min_severity
                   FROM public.alert_recipient r LEFT JOIN public.app_user u ON u.id = r.user_id"""


def _recipient(row: dict) -> dict:
    """Forme d'un destinataire : `kind` = `account` (nom, adresse et langue du compte ; `account_status` ≠ `active` : il ne reçoit rien) ou `email` (adresse libre)."""
    return {"id": row["id"], "kind": "account" if row["user_id"] is not None else "email", "user_id": row["user_id"], "name": row["name"], "email": row["email"],
            "account_status": row["account_status"], "language": row["language"], "min_severity": row["min_severity"]}


def _by_id(conn, project: str, recipient_id: int) -> dict:
    row = conn.execute(RECIPIENT_SQL + " WHERE r.recipient_id = %s AND r.project = %s", (recipient_id, project)).fetchone()
    if row is None:
        raise ApiError(404, "unknown_recipient", f"Unknown recipient {recipient_id}")
    return _recipient(row)



@router.get("/alert-recipients", summary="Destinataires des e-mails d'alerte de l'usine (permission users.manage)")
def list_recipients(request: Request, conn=Depends(get_conn), user: dict | None = Depends(require_permission("users.manage"))):
    project = audit.project_code(request, conn)
    rows = conn.execute(RECIPIENT_SQL + " WHERE r.project = %s ORDER BY r.recipient_id", (project,)).fetchall()
    return {"recipients": [_recipient(r) for r in rows], "smtp_configured": notify.smtp_settings() is not None}


@router.post("/alert-recipients", status_code=201, summary="Ajouter un destinataire : un compte actif ou une adresse libre (permission users.manage)")
def add_recipient(body: RecipientIn, request: Request, conn=Depends(get_conn), actor: dict | None = Depends(require_permission("users.manage"))):
    if (body.user_id is None) == (body.email is None):
        raise ApiError(422, "recipient_invalid", "Give either a user_id or an email, not both and not neither")
    if body.user_id is not None and body.language is not None:
        raise ApiError(422, "recipient_invalid", "An account has its own language")
    project = audit.project_code(request, conn)
    with conn.transaction():
        if body.user_id is not None:
            account = conn.execute("SELECT status FROM public.app_user WHERE id = %s", (body.user_id,)).fetchone()
            if account is None:
                raise ApiError(404, "unknown_user", f"User {body.user_id} not found")
            if account["status"] != "active":
                raise ApiError(422, "user_not_active", "Only an active account can receive alerts")
            email, language = None, None
        else:
            email, language = _clean_email(body.email or ""), body.language or "fr"
        taken = conn.execute("SELECT 1 FROM public.alert_recipient WHERE project = %s AND (user_id = %s OR email = %s)", (project, body.user_id, email)).fetchone()
        if taken:
            raise ApiError(409, "already_recipient", "This recipient is already in the list")
        made = conn.execute("""INSERT INTO public.alert_recipient (project, user_id, email, language, min_severity, created_by) VALUES (%s, %s, %s, %s, %s, %s)
                               RETURNING recipient_id""", (project, body.user_id, email, language, body.min_severity, actor["id"] if actor else None)).fetchone()
        out = _by_id(conn, project, made["recipient_id"])
        audit.record(conn, actor, "config.alert_recipient_add", project=project, target=("alert_recipient", out["id"], out["name"] or out["email"]), request=request,
                     details={"kind": out["kind"], "min_severity": out["min_severity"]})
    return out


@router.patch("/alert-recipients/{recipient_id}", summary="Changer la gravité minimale (et la langue d'une adresse libre) d'un destinataire (permission users.manage)")
def patch_recipient(recipient_id: int, body: RecipientPatch, request: Request, conn=Depends(get_conn),
                    actor: dict | None = Depends(require_permission("users.manage"))):
    project = audit.project_code(request, conn)
    changes = body.model_dump(exclude_none=True)
    with conn.transaction():
        before = _by_id(conn, project, recipient_id)
        if "language" in changes and before["kind"] != "email":
            raise ApiError(422, "recipient_invalid", "An account has its own language")
        changes = {k: v for k, v in changes.items() if before[k] != v}
        if not changes:
            return before
        column = {"min_severity": "min_severity", "language": "language"}
        sets = ", ".join(f"{column[k]} = %s" for k in changes)
        conn.execute(f"UPDATE public.alert_recipient SET {sets} WHERE recipient_id = %s", (*changes.values(), recipient_id))
        after = _by_id(conn, project, recipient_id)
        audit.record(conn, actor, "config.alert_recipient_edit", project=project, target=("alert_recipient", recipient_id, before["name"] or before["email"]), request=request,
                     details={"changes": {k: [before[k], after[k]] for k in changes}})
    return after


@router.delete("/alert-recipients/{recipient_id}", status_code=204, summary="Retirer un destinataire (permission users.manage)")
def remove_recipient(recipient_id: int, request: Request, conn=Depends(get_conn), actor: dict | None = Depends(require_permission("users.manage"))):
    project = audit.project_code(request, conn)
    with conn.transaction():
        before = _by_id(conn, project, recipient_id)
        conn.execute("DELETE FROM public.alert_recipient WHERE recipient_id = %s", (recipient_id,))
        audit.record(conn, actor, "config.alert_recipient_remove", project=project, target=("alert_recipient", recipient_id, before["name"] or before["email"]), request=request,
                     details={"kind": before["kind"], "min_severity": before["min_severity"]})
