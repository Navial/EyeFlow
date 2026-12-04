"""Alertes (lot 1), horaires de l'usine et notifications par e-mail.

Lecture (`data.read`, rangée dans la boucle de `app.py`) :
* GET  /alerts            filtres `status` (liste séparée par des virgules), `severity`, `rule`, `flow`, `entity`, `resource`, `since`, `limit`, `offset`
* GET  /alerts/summary    {open, by_severity (NON acquittées), unacknowledged} pour la pastille
* GET  /alerts/rules      réglages effectifs de chaque règle + schéma des paramètres
* GET  /site/schedule     horaires hebdomadaires et fermetures (heures locales du site)
* GET  /me/alert-notifications (+ PUT : chacun règle les siennes ; refusé sans authentification, il n'y a alors aucun compte)
Écriture : `alerts.ack` (POST /alerts/{id}/ack et /unack), `config.edit` (PUT /alerts/rules/{rule}, PUT /site/schedule), `users.manage`
(PUT /users/{id}/alert-notifications). Chaque route porte sa permission en plus de `data.read`.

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


# --------------------------------------------------------------------------- notifications par e-mail
class NotifyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alert_email: bool | None = Field(None, description="recevoir les nouvelles alertes par e-mail ; absent = inchangé")
    alert_min_severity: Literal["info", "warning", "critical"] | None = Field(None, description="gravité minimale ; absente = inchangée")


def _notifications(conn, user_id: int) -> dict:
    row = conn.execute("SELECT alert_email, alert_min_severity FROM app_user WHERE id = %s", (user_id,)).fetchone()
    if row is None:
        raise ApiError(404, "not_found", f"User {user_id} not found")
    return {"alert_email": row["alert_email"], "alert_min_severity": row["alert_min_severity"],
            "smtp_configured": notify.smtp_settings() is not None}


def _save_notifications(conn, user_id: int, body: NotifyBody) -> dict:
    changes = body.model_dump(exclude_none=True)
    _notifications(conn, user_id)                                 # 404 si le compte n'existe pas
    if changes:
        sets = ", ".join(f"{k} = %s" for k in changes)
        conn.execute(f"UPDATE app_user SET {sets} WHERE id = %s", (*changes.values(), user_id))
    return _notifications(conn, user_id)


def _me(user: dict | None) -> int:
    if user is None:
        raise ApiError(403, "auth_disabled", "Notification settings belong to an account: unavailable while authentication is turned off")
    return user["id"]


@router.get("/me/alert-notifications", summary="Mes notifications d'alertes par e-mail")
def get_my_notifications(conn=Depends(get_conn), user: dict | None = Depends(require_permission("data.read"))):
    return _notifications(conn, _me(user))


@router.put("/me/alert-notifications", summary="Régler mes notifications d'alertes par e-mail")
def put_my_notifications(body: NotifyBody, conn=Depends(get_conn), user: dict | None = Depends(require_permission("data.read"))):
    return _save_notifications(conn, _me(user), body)


@router.put("/users/{user_id}/alert-notifications", summary="Régler les notifications d'alertes d'un compte (permission users.manage)")
def put_user_notifications(user_id: int, body: NotifyBody, request: Request, conn=Depends(get_conn), actor: dict | None = Depends(require_permission("users.manage"))):
    from .. import audit                              # import local : cette fonction est la seule de ce fichier tenue par accounts-back
    with conn.transaction():                          # réglage + journal dans la même transaction
        before = _notifications(conn, user_id)        # 404 si le compte n'existe pas
        after = _save_notifications(conn, user_id, body)
        changes = {k: [before[k], after[k]] for k in ("alert_email", "alert_min_severity") if before[k] != after[k]}
        if changes:                                   # `account.alert_settings` : seulement si quelque chose a VRAIMENT changé
            who = conn.execute("SELECT email FROM app_user WHERE id = %s", (user_id,)).fetchone()
            audit.record(conn, actor, "account.alert_settings", target=("user", str(user_id), who["email"]),
                         details={"changes": changes}, request=request)
    return after
