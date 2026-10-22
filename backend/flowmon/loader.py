"""Chargement d'une configuration validée en base (idempotent).

Règles :
  * recharger le même fichier ne change rien (upsert par `code`) ;
  * ce qui n'est plus dans le fichier n'est JAMAIS supprimé : entités et flux sont
    désactivés (active = FALSE), l'historique des mesures reste lisible ;
  * les ressources et les tarifs ne sont jamais supprimés non plus : on termine un
    tarif en lui donnant `valid_to`, et on en ajoute un nouveau avec `valid_from` ;
  * une base ne contient qu'une usine : charger un autre `site.code` est refusé.

L'appelant ouvre la transaction (voir cli.py) : tout est annulé en cas d'erreur.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .config import ALL_DAYS, as_date

PRICE_QUANTUM = Decimal("0.000001")


class LoaderError(Exception):
    """Chargement impossible (conflit avec le contenu de la base)."""


def _midnight(value, tz):
    return dt.datetime.combine(as_date(value), dt.time(0), tzinfo=tz)


def _upsert(cur, sql, params):
    """Exécute un INSERT ... ON CONFLICT ... RETURNING et indique si la ligne est nouvelle."""
    cur.execute(sql, params)
    row = cur.fetchone()
    return row


def _stats():
    return {"created": 0, "existing": 0}


def _count(stats, inserted):
    stats["created" if inserted else "existing"] += 1


def apply_config(conn, cfg: dict, *, allow_site_change: bool = False) -> dict:
    """Écrit la configuration en base et retourne un résumé (compteurs, désactivations, alertes)."""
    summary = {"warnings": []}
    site = cfg["site"]
    tz = ZoneInfo(site["timezone"])

    with conn.cursor() as cur:
        # ---------------------------------------------------------------- site
        cur.execute("SELECT code FROM site")
        row = cur.fetchone()
        if row and row[0] != site["code"] and not allow_site_change:
            raise LoaderError(
                f"cette base contient déjà l'usine '{row[0]}' ; la configuration est celle de "
                f"'{site['code']}'. Une base = une usine (utilise --allow-site-change pour forcer).")
        cur.execute(
            """INSERT INTO site (id, code, name, timezone, currency, sampling_interval_minutes)
               VALUES (TRUE, %s, %s, %s, %s, %s)
               ON CONFLICT (id) DO UPDATE SET code = EXCLUDED.code, name = EXCLUDED.name,
                   timezone = EXCLUDED.timezone, currency = EXCLUDED.currency,
                   sampling_interval_minutes = EXCLUDED.sampling_interval_minutes""",
            (site["code"], site["name"], site["timezone"], site["currency"], site["sampling_interval_minutes"]))

        # ---------------------------------------------------------------- ressources
        stats = summary["resources"] = _stats()
        for r in cfg["resources"]:
            (inserted,) = _upsert(cur, """
                INSERT INTO resource (code, name, unit, category, color, description)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, unit = EXCLUDED.unit,
                    category = EXCLUDED.category, color = EXCLUDED.color, description = EXCLUDED.description
                RETURNING (xmax = 0)""",
                (r["code"], r["name"], r["unit"], r.get("category", "utility"), r["color"], r.get("description")))
            _count(stats, inserted)
        cur.execute("SELECT code FROM resource WHERE code <> ALL(%s::text[])",
                    ([r["code"] for r in cfg["resources"]],))
        stale = [c for (c,) in cur.fetchall()]
        if stale:
            summary["warnings"].append(
                f"ressources en base mais absentes du fichier (conservées) : {', '.join(stale)}")

        # ---------------------------------------------------------------- zones (parents d'abord)
        zones = {z["code"]: z for z in cfg["zones"]}

        def depth(code):
            d = 0
            while zones[code].get("parent"):
                code, d = zones[code]["parent"], d + 1
            return d

        stats = summary["zones"] = _stats()
        for z in sorted(cfg["zones"], key=lambda z: depth(z["code"])):
            (inserted,) = _upsert(cur, """
                INSERT INTO zone (code, name, parent_code, description) VALUES (%s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, parent_code = EXCLUDED.parent_code,
                    description = EXCLUDED.description
                RETURNING (xmax = 0)""",
                (z["code"], z["name"], z.get("parent"), z.get("description")))
            _count(stats, inserted)

        # ---------------------------------------------------------------- entités
        cur.execute("SELECT code FROM entity WHERE NOT active")
        was_inactive = {c for (c,) in cur.fetchall()}
        stats = summary["entities"] = _stats()
        for e in cfg["entities"]:
            (inserted,) = _upsert(cur, """
                INSERT INTO entity (code, name, kind, type, zone_code, description, attributes, display, active, retired_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, TRUE, NULL)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, kind = EXCLUDED.kind, type = EXCLUDED.type,
                    zone_code = EXCLUDED.zone_code, description = EXCLUDED.description,
                    attributes = EXCLUDED.attributes, display = EXCLUDED.display, active = TRUE, retired_at = NULL
                RETURNING (xmax = 0)""",
                (e["code"], e["name"], e["kind"], e.get("type"), e.get("zone"), e.get("description"),
                 Jsonb(e.get("attributes", {})), Jsonb(e.get("display", {}))))
            _count(stats, inserted)
        stats["reactivated"] = sorted(was_inactive & {e["code"] for e in cfg["entities"]})
        cur.execute("""UPDATE entity SET active = FALSE, retired_at = now()
                       WHERE active AND code <> ALL(%s::text[]) RETURNING code""",
                    ([e["code"] for e in cfg["entities"]],))
        stats["deactivated"] = sorted(c for (c,) in cur.fetchall())

        # ---------------------------------------------------------------- flux
        cur.execute("SELECT code FROM flow WHERE NOT active")
        was_inactive = {c for (c,) in cur.fetchall()}
        stats = summary["flows"] = _stats()
        flow_ids = {}
        for f in cfg["flows"]:
            flow_id, inserted = _upsert(cur, """
                INSERT INTO flow (code, from_entity, to_entity, resource_code, name, is_loss,
                                  measurement_mode, description, active, retired_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, TRUE, NULL)
                ON CONFLICT (code) DO UPDATE SET from_entity = EXCLUDED.from_entity, to_entity = EXCLUDED.to_entity,
                    resource_code = EXCLUDED.resource_code, name = EXCLUDED.name, is_loss = EXCLUDED.is_loss,
                    measurement_mode = EXCLUDED.measurement_mode, description = EXCLUDED.description,
                    active = TRUE, retired_at = NULL
                RETURNING flow_id, (xmax = 0)""",
                (f["code"], f["from"], f["to"], f["resource"], f.get("name"), f["loss"], f["mode"],
                 f.get("description")))
            flow_ids[f["code"]] = flow_id
            _count(stats, inserted)
        stats["reactivated"] = sorted(was_inactive & set(flow_ids))
        cur.execute("""UPDATE flow SET active = FALSE, retired_at = now()
                       WHERE active AND code <> ALL(%s::text[]) RETURNING code""", (list(flow_ids),))
        stats["deactivated"] = sorted(c for (c,) in cur.fetchall())

        # ---------------------------------------------------------------- capteurs
        stats = summary["sensors"] = _stats()
        for f in cfg["flows"]:
            s = f.get("sensor")
            if not s:
                continue
            (inserted,) = _upsert(cur, """
                INSERT INTO sensor (code, flow_id, model, protocol, connection, status)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET flow_id = EXCLUDED.flow_id, model = EXCLUDED.model,
                    protocol = EXCLUDED.protocol, connection = EXCLUDED.connection, status = EXCLUDED.status
                RETURNING (xmax = 0)""",
                (s["code"], flow_ids[f["code"]], s.get("model"), s["protocol"], Jsonb(s.get("connection", {})),
                 s.get("status", "planned")))
            _count(stats, inserted)

        # ---------------------------------------------------------------- rendements (sans historique : remplacés)
        stats = summary["conversions"] = _stats()
        for c in cfg["conversions"]:
            (inserted,) = _upsert(cur, """
                INSERT INTO conversion (entity_code, input_resource, output_resource, nominal_ratio, note)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (entity_code, input_resource, output_resource)
                DO UPDATE SET nominal_ratio = EXCLUDED.nominal_ratio, note = EXCLUDED.note
                RETURNING (xmax = 0)""",
                (c["entity"], c["input"], c["output"], c["nominal_ratio"], c.get("note")))
            _count(stats, inserted)
        keep = {(c["entity"], c["input"], c["output"]) for c in cfg["conversions"]}
        cur.execute("SELECT entity_code, input_resource, output_resource FROM conversion")
        removed = [k for k in cur.fetchall() if k not in keep]
        for k in removed:
            cur.execute("""DELETE FROM conversion
                           WHERE entity_code = %s AND input_resource = %s AND output_resource = %s""", k)
        stats["removed"] = len(removed)

        # ---------------------------------------------------------------- tarifs (jamais supprimés)
        stats = summary["tariffs"] = _stats()
        stats["modified_periods"] = []
        for t in cfg["tariffs"]:
            flow_id = flow_ids[t["flow"]] if t.get("flow") else None
            tariff_id, inserted = _upsert(cur, """
                INSERT INTO tariff (code, resource_code, entity_code, flow_id, is_revenue, valid_from, valid_to, description)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET resource_code = EXCLUDED.resource_code,
                    entity_code = EXCLUDED.entity_code, flow_id = EXCLUDED.flow_id,
                    is_revenue = EXCLUDED.is_revenue, valid_from = EXCLUDED.valid_from,
                    valid_to = EXCLUDED.valid_to, description = EXCLUDED.description
                RETURNING tariff_id, (xmax = 0)""",
                (t["code"], t["resource"], t.get("entity"), flow_id, t.get("is_revenue", False),
                 _midnight(t["valid_from"], tz), _midnight(t["valid_to"], tz) if t.get("valid_to") else None,
                 t.get("description")))
            _count(stats, inserted)

            new = sorted((p["name"], tuple(sorted(p.get("days", ALL_DAYS))), p["hours"][0], p["hours"][1],
                         Decimal(str(p["unit_price"])).quantize(PRICE_QUANTUM)) for p in t["periods"])
            cur.execute("""SELECT period_name, days_of_week, start_hour, end_hour, unit_price
                           FROM tariff_period WHERE tariff_id = %s""", (tariff_id,))
            old = sorted((n, tuple(sorted(d)), a, b, p.quantize(PRICE_QUANTUM)) for n, d, a, b, p in cur.fetchall())
            if new != old:
                if old:
                    stats["modified_periods"].append(t["code"])
                cur.execute("DELETE FROM tariff_period WHERE tariff_id = %s", (tariff_id,))
                for name, days, start, end, price in new:
                    cur.execute("""INSERT INTO tariff_period (tariff_id, period_name, days_of_week, start_hour,
                                                              end_hour, unit_price)
                                   VALUES (%s, %s, %s, %s, %s, %s)""",
                                (tariff_id, name, list(days), start, end, price))
        if stats["modified_periods"]:
            summary["warnings"].append(
                "prix modifiés sur des tarifs existants (l'historique sera revalorisé) : "
                + ", ".join(stats["modified_periods"])
                + " -> pour un changement de prix, ajoute plutôt un nouveau tarif avec une nouvelle `valid_from`")
        cur.execute("SELECT code FROM tariff WHERE code <> ALL(%s::text[])", ([t["code"] for t in cfg["tariffs"]],))
        stale = [c for (c,) in cur.fetchall()]
        if stale:
            summary["warnings"].append(f"tarifs en base mais absents du fichier (conservés) : {', '.join(stale)}")

        # ---------------------------------------------------------------- trace du chargement
        cur.execute("SELECT sha256 FROM config_load ORDER BY id DESC LIMIT 1")
        last = cur.fetchone()
        content = {k: v for k, v in cfg.items() if not k.startswith("_")}
        summary["config_changed"] = last is None or last[0] != cfg["_sha256"]
        if summary["config_changed"]:
            cur.execute("INSERT INTO config_load (sha256, content) VALUES (%s, %s)",
                        (cfg["_sha256"], Jsonb(json.loads(json.dumps(content, default=str)))))
    return summary
