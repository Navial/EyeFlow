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
from pathlib import Path
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

from .config import ALL_DAYS, DEFAULT_STALE_AFTER_HOURS, as_date, group_order, i18n_split, level_sensor_target, source_status_of

PRICE_QUANTUM = Decimal("0.000001")


class LoaderError(Exception):
    """Chargement impossible (conflit avec le contenu de la base)."""


def migrations_folder() -> Path | None:
    folder = Path(__file__).resolve().parents[2] / "db" / "migrations"
    return folder if folder.is_dir() else None


def apply_migrations(conn) -> list[str]:
    """Applique les scripts de db/migrations/*.sql (idempotents, ordre alphabétique) ; retourne leurs noms.

    Une base neuve les a déjà (db/schema.sql) ; une base créée avant une évolution du schéma les reçoit ici,
    sans perdre ses données. Dossier absent (paquet installé hors dépôt) : rien à faire.
    Les tables du projet par défaut (schéma `public`) reçoivent tous les scripts ; ensuite chaque schéma de projet reçoit ceux qu'il
    n'a pas encore reçus, sauf les scripts des tables communes (voir projects.py).
    """
    folder = migrations_folder()
    if folder is None:
        return []
    applied = []
    for path in sorted(folder.glob("*.sql")):
        conn.execute(path.read_text(encoding="utf-8"))
        applied.append(path.name)
    from .projects import migrate_projects
    migrate_projects(conn)
    return applied


def _midnight(value, tz):
    return dt.datetime.combine(as_date(value), dt.time(0), tzinfo=tz)


def _rhythm(t: dict) -> str:
    """Rythme d'un tarif du fichier d'usine : indexé sur une série = market ; plusieurs plages horaires = schedule ; sinon fixed."""
    if t.get("series"):
        return "market"
    return "schedule" if len(t.get("periods") or []) > 1 else "fixed"


def _upsert(cur, sql, params):
    """Exécute un INSERT ... ON CONFLICT ... RETURNING et indique si la ligne est nouvelle."""
    cur.execute(sql, params)
    row = cur.fetchone()
    return row


def _jsonb(value):
    """Traductions d'un nom : dictionnaire -> JSONB ; None -> NULL SQL (et non le JSON `null`)."""
    return None if value is None else Jsonb(value)


def _stats():
    return {"created": 0, "existing": 0}


def _count(stats, inserted):
    stats["created" if inserted else "existing"] += 1


def _apply_sources(cur, cfg: dict, flow_ids: dict, tz, summary: dict) -> None:
    """Sources `sources:` des flux : créées / mises à jour (origin 'file'), capteurs compris ; celles qui ne sont plus dans le fichier passent
    en `retired` (leurs valeurs restent) ; celles créées dans l'application (origin 'app') ne sont JAMAIS touchées.

    Un capteur (kind sensor) est aussi une ligne de `sensor` (code = code de la source) : elle est comptée avec les capteurs.
    Le statut du capteur du fichier est celui du matériel ; la source en découle (installed / simulated -> active, planned, faulty, removed -> retired).
    """
    stats = summary["sources"] = _stats()
    stats.update({"retired": [], "kept_app": []})
    sensors = summary["sensors"]
    kept = []
    for f in cfg["flows"]:
        for src in f.get("sources") or []:
            kept.append(src["code"])
            cur.execute("SELECT origin FROM flow_source WHERE code = %s", (src["code"],))
            existing = cur.fetchone()
            if existing is not None and existing[0] != "file":       # même code, créée dans l'application : le fichier n'y touche pas
                stats["kept_app"].append(src["code"])
                summary["warnings"].append(f"source '{src['code']}' du fichier ignorée : une source du même code a été créée dans l'application")
                continue
            sensor_id = None
            if src["kind"] == "sensor":
                (inserted,) = _upsert(cur, """
                    INSERT INTO sensor (code, flow_id, model, protocol, connection, status)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (code) DO UPDATE SET flow_id = EXCLUDED.flow_id, model = EXCLUDED.model,
                        protocol = EXCLUDED.protocol, connection = EXCLUDED.connection, status = EXCLUDED.status
                    RETURNING (xmax = 0)""",
                    (src["code"], flow_ids[f["code"]], src.get("model"), src["protocol"], Jsonb(src.get("connection") or {}), src["status"]))
                _count(sensors, inserted)
                cur.execute("SELECT sensor_id FROM sensor WHERE code = %s", (src["code"],))
                sensor_id = cur.fetchone()[0]
            name, names = i18n_split(src.get("name"))
            (inserted,) = _upsert(cur, """
                INSERT INTO flow_source (code, flow_id, kind, name, name_i18n, sensor_id, method, params, priority, status,
                                         valid_from, valid_to, stale_after_hours, drift_tolerance_pct, origin)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'file')
                ON CONFLICT (code) DO UPDATE SET flow_id = EXCLUDED.flow_id, kind = EXCLUDED.kind, name = EXCLUDED.name,
                    name_i18n = EXCLUDED.name_i18n, sensor_id = EXCLUDED.sensor_id, method = EXCLUDED.method,
                    params = EXCLUDED.params, priority = EXCLUDED.priority, status = EXCLUDED.status,
                    valid_from = EXCLUDED.valid_from, valid_to = EXCLUDED.valid_to,
                    stale_after_hours = EXCLUDED.stale_after_hours, drift_tolerance_pct = EXCLUDED.drift_tolerance_pct,
                    updated_at = now()
                RETURNING (xmax = 0)""",
                (src["code"], flow_ids[f["code"]], src["kind"], name, _jsonb(names), sensor_id, src.get("method"),
                 Jsonb(src.get("params") or {}), src["priority"], source_status_of(src),
                 _midnight(src["valid_from"], tz) if src.get("valid_from") else None,
                 _midnight(src["valid_to"], tz) if src.get("valid_to") else None,
                 src.get("stale_after_hours") or DEFAULT_STALE_AFTER_HOURS, src.get("drift_tolerance_pct")))
            _count(stats, inserted)
    cur.execute("""UPDATE flow_source SET status = 'retired', updated_at = now()
                   WHERE origin = 'file' AND status <> 'retired' AND code <> ALL(%s::text[]) RETURNING code""", (kept,))
    stats["retired"] = sorted(c for (c,) in cur.fetchall())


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
        site_name, site_names = i18n_split(site["name"])
        cur.execute(
            """INSERT INTO site (id, code, name, name_i18n, timezone, currency, sampling_interval_minutes)
               VALUES (TRUE, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (id) DO UPDATE SET code = EXCLUDED.code, name = EXCLUDED.name, name_i18n = EXCLUDED.name_i18n,
                   timezone = EXCLUDED.timezone, currency = EXCLUDED.currency,
                   sampling_interval_minutes = EXCLUDED.sampling_interval_minutes""",
            (site["code"], site_name, _jsonb(site_names), site["timezone"], site["currency"],
             site["sampling_interval_minutes"]))

        # ---------------------------------------------------------------- ressources
        stats = summary["resources"] = _stats()
        for position, r in enumerate(cfg["resources"]):
            name, names = i18n_split(r["name"])
            (inserted,) = _upsert(cur, """
                INSERT INTO resource (code, name, name_i18n, unit, category, color, description, icon, valuation, position)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, name_i18n = EXCLUDED.name_i18n,
                    unit = EXCLUDED.unit, category = EXCLUDED.category, color = EXCLUDED.color,
                    description = EXCLUDED.description, icon = EXCLUDED.icon, valuation = EXCLUDED.valuation,
                    position = EXCLUDED.position
                RETURNING (xmax = 0)""",
                (r["code"], name, _jsonb(names), r["unit"], r.get("category", "utility"), r["color"],
                 r.get("description"), r.get("icon"), r.get("valuation"), position))
            _count(stats, inserted)
        for position, group in enumerate(group_order(cfg)):
            cur.execute("""INSERT INTO resource_group (code, position) VALUES (%s, %s)
                           ON CONFLICT (code) DO UPDATE SET position = EXCLUDED.position""", (group, position))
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
        rank = {z["code"]: i for i, z in enumerate(cfg["zones"])}
        for z in sorted(cfg["zones"], key=lambda z: depth(z["code"])):
            name, names = i18n_split(z["name"])
            (inserted,) = _upsert(cur, """
                INSERT INTO zone (code, name, name_i18n, parent_code, description, boundary, position)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, name_i18n = EXCLUDED.name_i18n,
                    parent_code = EXCLUDED.parent_code, description = EXCLUDED.description, boundary = EXCLUDED.boundary,
                    position = EXCLUDED.position
                RETURNING (xmax = 0)""",
                (z["code"], name, _jsonb(names), z.get("parent"), z.get("description"), z.get("boundary"), rank[z["code"]]))
            _count(stats, inserted)

        # ---------------------------------------------------------------- entités
        cur.execute("SELECT code FROM entity WHERE NOT active")
        was_inactive = {c for (c,) in cur.fetchall()}
        stats = summary["entities"] = _stats()
        for position, e in enumerate(cfg["entities"]):
            name, names = i18n_split(e["name"])
            (inserted,) = _upsert(cur, """
                INSERT INTO entity (code, name, name_i18n, zone_code, description, display, active, retired_at, position)
                VALUES (%s, %s, %s, %s, %s, %s, TRUE, NULL, %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, name_i18n = EXCLUDED.name_i18n,
                    zone_code = EXCLUDED.zone_code, description = EXCLUDED.description,
                    display = EXCLUDED.display, active = TRUE, retired_at = NULL, position = EXCLUDED.position
                RETURNING (xmax = 0)""",
                (e["code"], name, _jsonb(names), e.get("zone"), e.get("description"), Jsonb(e.get("display", {})), position))
            _count(stats, inserted)
        stats["reactivated"] = sorted(was_inactive & {e["code"] for e in cfg["entities"]})
        cur.execute("""UPDATE entity SET active = FALSE, retired_at = now()
                       WHERE active AND code <> ALL(%s::text[]) RETURNING code""",
                    ([e["code"] for e in cfg["entities"]],))
        stats["deactivated"] = sorted(c for (c,) in cur.fetchall())
        # Une zone qui n'est plus dans le fichier (ex. l'ancienne « Extérieur » scindée en entrée / sortie) disparaît si plus rien ne s'y rattache.
        cur.execute("""DELETE FROM zone WHERE code <> ALL(%s::text[])
                       AND NOT EXISTS (SELECT 1 FROM entity e WHERE e.zone_code = zone.code)
                       AND NOT EXISTS (SELECT 1 FROM zone c WHERE c.parent_code = zone.code)""", ([z["code"] for z in cfg["zones"]],))

        # ---------------------------------------------------------------- flux
        cur.execute("SELECT code FROM flow WHERE NOT active")
        was_inactive = {c for (c,) in cur.fetchall()}
        stats = summary["flows"] = _stats()
        flow_ids = {}
        for f in cfg["flows"]:
            name, names = i18n_split(f.get("name"))
            description, descriptions = i18n_split(f.get("description"))
            flow_id, inserted = _upsert(cur, """
                INSERT INTO flow (code, from_entity, to_entity, resource_code, name, name_i18n, is_loss,
                                  measurement_mode, description, description_i18n, usage, max_quantity, active, retired_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, NULL)
                ON CONFLICT (code) DO UPDATE SET from_entity = EXCLUDED.from_entity, to_entity = EXCLUDED.to_entity,
                    resource_code = EXCLUDED.resource_code, name = EXCLUDED.name, name_i18n = EXCLUDED.name_i18n,
                    is_loss = EXCLUDED.is_loss, measurement_mode = EXCLUDED.measurement_mode,
                    description = EXCLUDED.description, description_i18n = EXCLUDED.description_i18n,
                    usage = EXCLUDED.usage, max_quantity = EXCLUDED.max_quantity, active = TRUE, retired_at = NULL
                RETURNING flow_id, (xmax = 0)""",
                (f["code"], f["from"], f["to"], f["resource"], name, _jsonb(names), f["loss"], f["mode"],
                 description, _jsonb(descriptions), f["usage"], f.get("max")))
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

        # ---------------------------------------------------------------- capteurs de niveau des stocks (`level_sensor:` d'un équipement, NOTES_L.md §B)
        level_codes = []
        for e in cfg["entities"]:
            s = e.get("level_sensor")
            resource = level_sensor_target(cfg, e)
            if not s or resource is None:
                continue
            level_codes.append(s["code"])
            (inserted,) = _upsert(cur, """
                INSERT INTO sensor (code, flow_id, entity_code, resource_code, model, protocol, connection, status)
                VALUES (%s, NULL, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (code) DO UPDATE SET flow_id = NULL, entity_code = EXCLUDED.entity_code, resource_code = EXCLUDED.resource_code,
                    model = EXCLUDED.model, protocol = EXCLUDED.protocol, connection = EXCLUDED.connection, status = EXCLUDED.status
                RETURNING (xmax = 0)""",
                (s["code"], e["code"], resource, s.get("model"), s["protocol"], Jsonb(s.get("connection", {})), s.get("status", "installed")))
            _count(summary["sensors"], inserted)
        # un capteur de niveau qui n'est plus dans le fichier est retiré (statut `removed`) : le stock repasse en niveau déduit
        cur.execute("""UPDATE sensor SET status = 'removed' WHERE entity_code IS NOT NULL AND code <> ALL(%s::text[]) AND status <> 'removed'""", (level_codes,))

        # ---------------------------------------------------------------- sources de valeur des flux (NOTES_H.md)
        _apply_sources(cur, cfg, flow_ids, tz, summary)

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

        # ---------------------------------------------------------------- séries de prix (jamais supprimées)
        stats = summary["price_series"] = _stats()
        for ps in cfg["price_series"]:
            (inserted,) = _upsert(cur, """
                INSERT INTO price_series (series_code, name, resource_code, description, origin) VALUES (%s, %s, %s, %s, 'file')
                ON CONFLICT (series_code) DO UPDATE SET name = EXCLUDED.name,
                    resource_code = EXCLUDED.resource_code, description = EXCLUDED.description
                RETURNING (xmax = 0)""",
                (ps["code"], ps["name"], ps["resource"], ps.get("description")))
            _count(stats, inserted)

        # ---------------------------------------------------------------- tarifs (jamais supprimés)
        stats = summary["tariffs"] = _stats()
        stats["modified_periods"] = []
        for t in cfg["tariffs"]:
            flow_id = flow_ids[t["flow"]] if t.get("flow") else None
            multiplier = Decimal(str(t["multiplier"])).quantize(PRICE_QUANTUM)
            adder = Decimal(str(t["adder"])).quantize(PRICE_QUANTUM)
            cur.execute("SELECT series_code, series_multiplier, series_adder FROM tariff WHERE code = %s",
                        (t["code"],))
            before = cur.fetchone()
            tariff_id, inserted = _upsert(cur, """
                INSERT INTO tariff (code, resource_code, entity_code, flow_id, is_revenue, series_code,
                                    series_multiplier, series_adder, valid_from, valid_to, description, rhythm, origin)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'file')
                ON CONFLICT (code) DO UPDATE SET resource_code = EXCLUDED.resource_code,
                    entity_code = EXCLUDED.entity_code, flow_id = EXCLUDED.flow_id,
                    is_revenue = EXCLUDED.is_revenue, rhythm = EXCLUDED.rhythm,
                    series_code = EXCLUDED.series_code, series_multiplier = EXCLUDED.series_multiplier,
                    series_adder = EXCLUDED.series_adder, valid_from = EXCLUDED.valid_from,
                    valid_to = EXCLUDED.valid_to, description = EXCLUDED.description
                RETURNING tariff_id, (xmax = 0)""",
                (t["code"], t["resource"], t.get("entity"), flow_id, t.get("is_revenue", False),
                 t.get("series"), multiplier, adder,
                 _midnight(t["valid_from"], tz), _midnight(t["valid_to"], tz) if t.get("valid_to") else None,
                 t.get("description"), _rhythm(t)))
            _count(stats, inserted)
            if before is not None and (before[0], before[1].quantize(PRICE_QUANTUM),
                                       before[2].quantize(PRICE_QUANTUM)) != (t.get("series"), multiplier, adder):
                stats["modified_periods"].append(t["code"])

            new = sorted((p["name"], tuple(sorted(p.get("days", ALL_DAYS))), p["hours"][0], p["hours"][1],
                         Decimal(str(p["unit_price"])).quantize(PRICE_QUANTUM)) for p in t.get("periods") or [])
            cur.execute("""SELECT period_name, days_of_week, start_hour, end_hour, unit_price
                           FROM tariff_period WHERE tariff_id = %s""", (tariff_id,))
            old = sorted((n, tuple(sorted(d)), a, b, p.quantize(PRICE_QUANTUM)) for n, d, a, b, p in cur.fetchall())
            if new != old:
                if old and t["code"] not in stats["modified_periods"]:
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
        # origin 'delivery' (plein_* / achat_*, dérivés des prix de remplissage, flowmon/storage.py) et 'app' (prix saisis dans l'application) : jamais dans le fichier
        cur.execute("""SELECT code FROM tariff WHERE code <> ALL(%s::text[]) AND origin = 'file'""", ([t["code"] for t in cfg["tariffs"]],))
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
