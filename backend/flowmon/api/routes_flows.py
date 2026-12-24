"""Page « Flux » : vue d'ensemble de tous les flux actifs et modification d'un flux existant.

Contrat : NOTES_H.md (§11.2) ; formes de réponse : frontend/src/api/types.ts (FlowOverview).

* GET   /flows/overview   (`router`, permission `data.read`, rangé dans la boucle de `app.py`) : une ligne par flux ACTIF, en un nombre
                          fixe de requêtes agrégées (jamais une requête par flux). Aucun euro.
* PATCH /flows/{code}     (`edit_router`, permission `config.edit`) : usage, maximum, seuil de stock bas (`low_pct`), perte, description. Le trajet (de / vers /
                          ressource) ne change pas : il fait le code du flux. Même mécanisme que PATCH /entities/{code} : le fichier
                          d'usine est réécrit, validé et rechargé en base dans une seule transaction (`routes_edit._apply`).

Les sources de valeur d'un flux (ajout, ordre, relevés) restent dans `routes_sources.py`.
"""
from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .. import audit
from .. import config_edit as ce
from ..config import I18N_LANGS
from ..source_names import source_names
from .auth_deps import ApiError, require_permission
from .i18n import Names, get_names
from .queries import share_of
from .routes_edit import FLOW_FIELDS, _apply
from .util import HOUR, data_end, get_conn, source_state

router = APIRouter(tags=["Flux"])
edit_router = APIRouter(tags=["Flux (édition)"], dependencies=[Depends(require_permission("config.edit"))])

RECENT_DAYS = 7                      # fenêtre de `estimated_share` et de la source de référence : les 7 derniers jours de données


# --------------------------------------------------------------------------- lecture
def _sensor_issues(conn, end: dt.datetime | None) -> dict[int, dict]:
    """Par flux, son premier capteur EN SERVICE (par priorité) qui ne parle pas : `{state: 'never' | 'silent', hours}` ; `hours` = heures sans valeur depuis la fin de sa
    dernière valeur (null si jamais reçu, ou si la bascule date de moins d'une heure). Même règle d'état que la fiche du flux (`source_state`). Deux requêtes pour tous les flux."""
    if end is None:
        return {}
    sources = conn.execute(
        """SELECT source_id, flow_id, stale_after_hours, status FROM flow_source WHERE kind = 'sensor' AND status = 'active' ORDER BY flow_id, priority, source_id""").fetchall()
    last = {r["source_id"]: r["last"] for r in conn.execute(
        "SELECT source_id, max(ts) AS last FROM flow_source_value WHERE ts < %s GROUP BY source_id", (end,)).fetchall()}
    relayed = {r["source_id"] for r in conn.execute(
        "SELECT source_id FROM flow_source_event WHERE kind = 'fallback' AND started_at < %s AND ended_at IS NULL", (end,)).fetchall()}
    out: dict[int, dict] = {}
    for r in sources:
        if r["flow_id"] in out:
            continue
        sid = r["source_id"]
        state = source_state(r["status"], r["stale_after_hours"], last.get(sid), end, sid in relayed)
        if state in ("never", "silent"):
            hours = None if last.get(sid) is None else max(0, round((end - (last[sid] + HOUR)).total_seconds() / 3600))
            out[r["flow_id"]] = {"state": state, "hours": hours or None}
    return out


@router.get("/flows/overview", summary="Tous les flux actifs : trajet, usage, sources, valeur actuelle, alertes en cours")
def flows_overview(conn=Depends(get_conn), names: Names = Depends(get_names)):
    end = data_end(conn)
    start = None if end is None else end - dt.timedelta(days=RECENT_DAYS)
    flows = conn.execute(
        """SELECT f.flow_id, f.code, f.resource_code AS resource, f.from_entity, f.to_entity, ef.name AS from_name, et.name AS to_name,
                  f.is_loss, f.usage, f.max_quantity, f.low_level_pct, f.measurement_mode, r.unit,
                  EXISTS (SELECT 1 FROM measurement m WHERE m.flow_id = f.flow_id) AS has_data
           FROM flow f JOIN resource r ON r.code = f.resource_code
                       JOIN entity ef ON ef.code = f.from_entity JOIN entity et ON et.code = f.to_entity
           WHERE f.active ORDER BY f.flow_id""").fetchall()
    counts = {r["flow_id"]: r for r in conn.execute(
        """SELECT flow_id, count(*) AS n, count(*) FILTER (WHERE status = 'active') AS active_n
           FROM flow_source WHERE status <> 'retired' GROUP BY flow_id""").fetchall()}
    reference: dict = {}
    shares: dict = {}
    if end is not None:
        reference = {r["flow_id"]: r for r in conn.execute(      # source de la dernière valeur de chaque flux (dans la fenêtre)
            """SELECT DISTINCT ON (m.flow_id) m.flow_id, s.code, s.kind, (m.source_id IS NOT NULL AND m.origin = 'simulated') AS simulated
               FROM measurement m LEFT JOIN flow_source s ON s.source_id = m.source_id
               WHERE m.ts >= %s AND m.ts < %s ORDER BY m.flow_id, m.ts DESC""", (start, end)).fetchall()}
        shares = {r["flow_id"]: share_of(r["est"], r["q"], r["est_n"], r["n"]) for r in conn.execute(
            """SELECT flow_id, sum(quantity) AS q, sum(quantity) FILTER (WHERE quality = 1) AS est,
                      count(*) AS n, count(*) FILTER (WHERE quality = 1) AS est_n
               FROM measurement WHERE ts >= %s AND ts < %s GROUP BY flow_id""", (start, end)).fetchall()}
    sensor_issues = _sensor_issues(conn, end)
    open_events: dict = {}
    for r in conn.execute("SELECT flow_id, kind, count(*) AS n FROM flow_source_event WHERE ended_at IS NULL GROUP BY flow_id, kind").fetchall():
        open_events.setdefault(r["flow_id"], {})[r["kind"]] = r["n"]
    out, labels = [], source_names(conn)
    for f in flows:
        fid, code = f["flow_id"], f["code"]
        description, descriptions = names.flow_description(code)
        ref = reference.get(fid)
        label = labels.get(ref["code"]) if ref else None
        c = counts.get(fid)
        out.append({
            "code": code, "resource": f["resource"], "from": f["from_entity"], "to": f["to_entity"],
            "from_name": f["from_name"], "from_names": names.of("entity", f["from_entity"]),
            "to_name": f["to_name"], "to_names": names.of("entity", f["to_entity"]),
            "loss": f["is_loss"], "usage": f["usage"], "max": f["max_quantity"],
            "low_pct": None if f["low_level_pct"] is None else float(f["low_level_pct"]),      # seuil de « stock bas » (% de la capacité) de l'entrée d'un stock ; null = seuil par défaut de la règle
            "description": description, "descriptions": descriptions,
            "mode": "computed" if f["measurement_mode"] == "computed" else "measured",
            "unit": f["unit"],
            "sources_count": c["n"] if c else 0, "active_sources_count": c["active_n"] if c else 0,
            "reference_kind": ref["kind"] if ref else None, "reference_source": ref["code"] if ref else None,
            "reference_name": label and label["name"], "reference_names": label and label["names"],
            "sensor_issue": sensor_issues.get(fid),          # capteur en service (le premier par priorité) qui ne parle pas : {state: never | silent, hours}
            "simulated": bool(ref and ref["simulated"]),     # la référence vient d'un capteur au protocole « simulated » (démo) : badge « Simulé » (NOTES_L.md §A)
            "estimated_share": shares.get(fid, 0.0),
            "open_events": {"fallback": open_events.get(fid, {}).get("fallback", 0), "drift": open_events.get(fid, {}).get("drift", 0)},
            "has_data": f["has_data"]})
    return out


# --------------------------------------------------------------------------- écriture
class FlowPatch(BaseModel):
    """Corps de PATCH /flows/{code} : seuls les champs présents changent ; `max: null` retire le maximum, `description: null` la retire."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    usage: Literal["consumption", "transit", "storage"] | None = Field(None, description="comment la destination utilise le flux")
    max: float | None = Field(None, gt=0, allow_inf_nan=False, description="consommation maximale par heure, ou capacité du stock ; null = retirer")
    low_pct: float | None = Field(None, gt=0, lt=100, allow_inf_nan=False,
                                  description="seuil de stock bas (% de la capacité) d'une entrée de stock ; null = retirer (seuil par défaut de la règle d'alerte)")
    loss: bool | None = Field(None, description="true = perte (ni usage ni maximum)")
    description: str | dict[str, str] | None = Field(None, description="texte, ou {en, fr, it} ; null ou vide = retirer")

    @field_validator("description")
    @classmethod
    def _description(cls, v):
        if isinstance(v, str):
            if len(v) > 500:
                raise ValueError("description : 500 caractères au plus")
            return v
        if isinstance(v, dict):
            texts = {k: t.strip() for k, t in v.items() if isinstance(t, str) and t.strip()}
            unknown = [k for k in texts if k not in I18N_LANGS]
            if unknown:
                raise ValueError(f"description : langue inconnue '{unknown[0]}' (attendu : {', '.join(I18N_LANGS)})")
            if any(len(t) > 500 for t in texts.values()):
                raise ValueError("description : 500 caractères au plus")
            return texts
        return v


@edit_router.patch("/flows/{code}", summary="Modifier un flux existant : usage, maximum, perte, description (le trajet ne change pas)")
def update_flow(code: str, body: FlowPatch, request: Request, conn=Depends(get_conn), user=Depends(require_permission("config.edit"))):
    given = body.model_fields_set
    for key in ("usage", "loss"):                          # absents = inchangés, mais jamais `null`
        if key in given and getattr(body, key) is None:
            raise ApiError(422, "edit_invalid", f"`{key}` ne peut pas être vide (omettez-le pour ne pas le changer)")
    fields = {key: getattr(body, key) for key in ("usage", "max", "low_pct", "loss", "description") if key in given}

    def journal(before: dict, after: dict):
        find = lambda data: next((f for f in data.get("flows") or [] if ce.flow_code(f) == code), None)
        changes = audit.diff(find(before), find(after), FLOW_FIELDS)
        return ("config.flow_edit", ("flow", code, None), {"changes": changes}) if changes else None
    return {"code": code, **_apply(request, conn, lambda text: ce.update_flow(text, code, fields), user, journal)}
