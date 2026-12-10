"""Outils communs de l'API : horodatages, périodes, granularités, réponses JSON ou CSV."""
from __future__ import annotations

import csv
import datetime as dt
import io
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from fastapi import Depends, HTTPException, Query, Request
from fastapi.responses import Response

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
GRANULARITIES = ("hour", "day", "week", "month", "year")
MAX_SERIES = 200


# ----------------------------------------------------------------------------- connexion
PROJECT_PARAM = "project"
AUDIT_PATH = "/admin/audit"          # GET /admin/audit : le paramètre `project` filtre le journal (routes_audit.py)


def get_conn(request: Request):
    """Une connexion du pool par requête (autocommit), réglée sur le projet demandé.

    Le projet est choisi par le paramètre `?project=<code>` (absent = projet par défaut, schéma `public`) : `search_path` =
    schéma du projet puis `public` (les comptes y sont communs), rétabli avant de rendre la connexion au pool. Projet inconnu : 404.
    `request.state.project` = ligne de la table `project` (None pour le projet par défaut sans paramètre)."""
    from .. import projects
    code = request.query_params.get(PROJECT_PARAM)
    if code and request.url.path.rstrip("/").endswith(AUDIT_PATH):
        code = None                   # `?project=` est ici un FILTRE du journal d'audit (code, ou `none`, y compris d'un projet supprimé), pas le choix d'un projet
    with request.app.state.pool.connection() as conn:
        project = None
        if code:
            project = projects.get_project(conn, code)
            if project is None:
                raise HTTPException(404, f"projet inconnu : '{code}'")
        request.state.project = project
        schema = project["schema_name"] if project else "public"
        if schema == "public":
            yield conn
            return
        conn.execute("SELECT set_config('search_path', %s, false)", (f'"{schema}", public',))
        try:
            yield conn
        finally:
            try:
                conn.execute("RESET search_path")
            except Exception:              # connexion cassée : le pool l'écartera, elle ne repartira pas avec ce search_path
                conn.close()


def get_site(conn=Depends(get_conn)) -> dict:
    row = conn.execute("SELECT code, name, timezone, currency, sampling_interval_minutes FROM site").fetchone()
    if row is None:
        raise HTTPException(503, "Base vide : charger d'abord l'usine (flowmon load-config <fichier>).")
    row["tz"] = ZoneInfo(row["timezone"])
    return row


# ----------------------------------------------------------------------------- dates
def parse_time(text: str, tz: ZoneInfo, name: str = "date") -> dt.datetime:
    """`AAAA-MM-JJ` (minuit local), `AAAA-MM-JJTHH:MM` (heure locale) ou ISO avec décalage."""
    try:
        if len(text) == 10:
            return dt.datetime.combine(dt.date.fromisoformat(text), dt.time(0), tzinfo=tz)
        value = dt.datetime.fromisoformat(text)
    except ValueError:
        raise HTTPException(422, f"`{name}` invalide : '{text}' (attendu AAAA-MM-JJ ou AAAA-MM-JJTHH:MM)") from None
    return value if value.tzinfo else value.replace(tzinfo=tz)


def floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def local_iso(ts: dt.datetime | None, tz: ZoneInfo) -> str | None:
    return None if ts is None else ts.astimezone(tz).isoformat()


def source_state(status: str, stale_after_hours: int, last: dt.datetime | None, ref_end: dt.datetime, in_open_fallback: bool) -> str:
    """État d'une source de valeur : `status` hors service (planned, faulty...) tel quel ; en service : `never` (aucune valeur fournie), `silent` (dernière valeur trop
    ancienne ou bascule en cours), sinon `ok`. Une seule règle pour la fiche du flux et pour la liste des flux."""
    if status != "active":
        return status
    if last is None:
        return "never"
    return "silent" if last < ref_end - dt.timedelta(hours=stale_after_hours) or in_open_fallback else "ok"


def data_end(conn) -> dt.datetime | None:
    """Fin (exclue) des données : heure suivant la dernière mesure."""
    row = conn.execute("SELECT max(ts) AS last FROM measurement").fetchone()
    return None if row["last"] is None else row["last"] + HOUR


@dataclass
class Period:
    start: dt.datetime
    end: dt.datetime
    tz: ZoneInfo

    @property
    def hours(self) -> int:
        return int((self.end - self.start) / HOUR)

    def meta(self) -> dict:
        return {"from": local_iso(self.start, self.tz), "to": local_iso(self.end, self.tz)}


def _period(from_: str | None, to: str | None, conn, site) -> Period:
    tz = site["tz"]
    end = parse_time(to, tz, "to") if to else (data_end(conn) or dt.datetime.now(UTC).replace(minute=0, second=0, microsecond=0))
    start = parse_time(from_, tz, "from") if from_ else end - dt.timedelta(days=7)
    if start >= end:
        raise HTTPException(422, "`from` doit précéder `to` (`to` est exclu)")
    # En UTC : deux dates de même fuseau se soustraient « à l'heure du mur » en Python (faux au changement d'heure).
    return Period(start.astimezone(UTC), end.astimezone(UTC), tz)


def period_params(from_: str | None = Query(None, alias="from", description="début inclus : AAAA-MM-JJ (minuit local) ou ISO"),
                  to: str | None = Query(None, description="fin exclue ; défaut : fin des données"),
                  conn=Depends(get_conn), site=Depends(get_site)) -> Period:
    """Période demandée. Par défaut : les 7 derniers jours de données."""
    return _period(from_, to, conn, site)


def granularity_param(granularity: str = Query("hour", description="hour | day | week | month | year")) -> str:
    if granularity not in GRANULARITIES:
        raise HTTPException(422, f"`granularity` doit être l'une de : {', '.join(GRANULARITIES)}")
    return granularity



def bucket_sql(granularity: str, column: str = "m.ts") -> str:
    """Expression SQL du début de période (heure locale). `tz` est un paramètre nommé %(tz)s."""
    if granularity == "hour":
        return column
    if granularity not in GRANULARITIES:
        raise ValueError(granularity)
    return f"date_trunc('{granularity}', {column} AT TIME ZONE %(tz)s)::date"


def bucket_label(value, granularity: str, tz: ZoneInfo) -> str:
    if granularity == "hour":
        return value.astimezone(tz).isoformat()
    return value.isoformat()


# ----------------------------------------------------------------------------- réponses
def table_response(rows: list[dict], columns: list[str], fmt: str, meta: dict | None = None,
                   filename: str = "export") -> Response | dict:
    """JSON `{meta, rows}` ou CSV (séparateur `;`, UTF-8 avec BOM : s'ouvre correctement dans Excel)."""
    if fmt == "csv":
        out = io.StringIO()
        writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if row.get(c) is None else row.get(c) for c in columns])
        return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}.csv"'})
    if fmt != "json":
        raise HTTPException(422, "`format` doit être json ou csv")
    return {"meta": meta or {}, "rows": rows}


def format_param(format: str = Query("json", description="json | csv")) -> str:  # noqa: A002
    return format


# ----------------------------------------------------------------------------- sélection de flux
def zone_codes(conn, zone: str) -> list[str]:
    """La zone et toutes ses sous-zones."""
    rows = conn.execute(
        """WITH RECURSIVE z AS (SELECT code FROM zone WHERE code = %s
                                UNION ALL SELECT c.code FROM zone c JOIN z ON c.parent_code = z.code)
           SELECT code FROM z""", (zone,)).fetchall()
    if not rows:
        raise HTTPException(404, f"zone inconnue : '{zone}'")
    return [r["code"] for r in rows]


def select_flows(conn, flows: str | None = None, entity: str | None = None, zone: str | None = None,
                 direction: str = "both", resource: str | None = None, include_losses: bool = True) -> list[dict]:
    """Flux actifs choisis par code (`flows=a,b`), par entité, ou par zone, avec filtres."""
    if direction not in ("in", "out", "both"):
        raise HTTPException(422, "`direction` doit être in, out ou both")
    where, params = ["f.active"], {}
    if flows:
        where.append("f.code = ANY(%(codes)s)")
        params["codes"] = [c.strip() for c in flows.split(",") if c.strip()]
    if entity:
        where.append({"in": "f.to_entity = %(entity)s", "out": "f.from_entity = %(entity)s",
                      "both": "(f.to_entity = %(entity)s OR f.from_entity = %(entity)s)"}[direction])
        params["entity"] = entity
    if zone:
        params["zones"] = zone_codes(conn, zone)
        where.append({"in": "te.zone_code = ANY(%(zones)s)", "out": "fe.zone_code = ANY(%(zones)s)",
                      "both": "(te.zone_code = ANY(%(zones)s) OR fe.zone_code = ANY(%(zones)s))"}[direction])
    if resource:
        where.append("f.resource_code = ANY(%(resources)s)")
        params["resources"] = [c.strip() for c in resource.split(",") if c.strip()]
    if not include_losses:
        where.append("NOT f.is_loss")
    rows = conn.execute(
        f"""SELECT f.flow_id, f.code, f.name, f.from_entity, f.to_entity, f.resource_code, f.is_loss,
                   f.measurement_mode, f.usage, r.unit, r.color, r.name AS resource_name
            FROM flow f JOIN entity fe ON fe.code = f.from_entity JOIN entity te ON te.code = f.to_entity
            JOIN resource r ON r.code = f.resource_code
            WHERE {' AND '.join(where)} ORDER BY f.code""", params).fetchall()
    if len(rows) > MAX_SERIES:
        raise HTTPException(422, f"trop de flux sélectionnés ({len(rows)} > {MAX_SERIES}) : préciser la sélection")
    return rows
