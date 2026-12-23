"""Socle : santé, site, ressources, arborescence, entités."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..live import DEFAULT_MARGIN, last_simulated_hour, live_status, utc_now
from .auth_deps import costs_visible, hide_costs
from .routes_edit import editor_of, is_default_project, site_settings
from .i18n import NO_ZONE_NAME, NO_ZONE_NAMES, Names, get_names
from .util import HOUR, data_end, get_conn, get_site, local_iso

router = APIRouter(tags=["Socle"])


RECENT = 24 * HOUR      # données « actuelles » : la dernière mesure réelle a moins d'un jour de retard sur l'horloge


def clock_hour():
    """Dernière heure terminée de l'horloge (début de l'heure, UTC)."""
    return utc_now().replace(minute=0, second=0, microsecond=0) - HOUR


def last_real_ts(conn):
    """Début de la dernière heure qui a une donnée réelle : mesure (capteur, saisie, simulation ; pas une valeur calculée) ou relevé de niveau
    d'un stock (un capteur de niveau qui parle est une donnée réelle de l'usine)."""
    return conn.execute("""SELECT max(ts) AS ts FROM (SELECT max(ts) AS ts FROM measurement WHERE origin <> 'computed'
                                                      UNION ALL SELECT max(ts) FROM storage_reading) t""").fetchone()["ts"]


def latest_complete_hour(conn):
    """L'« instant présent » des écrans.

    - Données actuelles (dernière mesure réelle à moins de 24 h de l'horloge) : la dernière heure terminée de l'HORLOGE. Les flux sans
      valeur à cette heure (capteur muet, saisie par jour pas encore faite, lecture en retard) y sont simplement sans valeur : on ne
      recule pas toute l'usine pour eux.
    - Sans AUCUNE mesure (usine neuve, données simulées purgées) : idem, l'écran garde une heure à montrer, rien n'est inventé.
    - Données anciennes (historique importé, simulation arrêtée depuis longtemps) : la dernière heure où TOUS les flux actifs mesurés ont
      une mesure ; à défaut, la dernière heure mesurée. Les mesures déduites d'un niveau (origin 'computed' sur un flux `mode: computed`)
      ne comptent pas ; une estimation (origin 'computed' sur un flux mesuré) compte comme une mesure."""
    clock = clock_hour()
    last = last_real_ts(conn)
    if last is None:
        if conn.execute("SELECT 1 FROM measurement LIMIT 1").fetchone() is not None:
            return None
        return clock
    if last >= clock - RECENT:
        return clock
    row = conn.execute(
        """SELECT m.ts FROM measurement m JOIN flow f USING (flow_id)
           WHERE f.active AND NOT (m.origin = 'computed' AND f.measurement_mode = 'computed') AND m.ts >= %s
           GROUP BY m.ts HAVING count(*) = (SELECT count(DISTINCT m2.flow_id) FROM measurement m2 JOIN flow f2 USING (flow_id)
                                            WHERE f2.active AND NOT (m2.origin = 'computed' AND f2.measurement_mode = 'computed') AND m2.ts >= %s)
           ORDER BY m.ts DESC LIMIT 1""", (last - 48 * HOUR, last - 48 * HOUR)).fetchone()
    return row["ts"] if row else last


# GET /health est dans routes_auth.py : c'est une route OUVERTE (sans authentification).


@router.get("/site", summary="Usine, fuseau, couverture des données, heure « instant présent », état de la simulation en continu")
def site(request: Request, conn=Depends(get_conn), site=Depends(get_site), names: Names = Depends(get_names),
         costs: bool = Depends(costs_visible)):
    tz = site["tz"]
    cov = conn.execute("""SELECT min(ts) AS first, max(ts) AS last, count(*) AS n,
                                 COALESCE(bool_or(origin = 'simulated'), false) AS simulated FROM measurement""").fetchone()
    load = conn.execute("SELECT id, loaded_at, left(sha256, 12) AS sha FROM config_load ORDER BY id DESC LIMIT 1").fetchone()
    counts = conn.execute(
        """SELECT (SELECT count(*) FROM entity WHERE active) AS entities, (SELECT count(*) FROM flow WHERE active) AS flows,
                  (SELECT count(*) FROM zone WHERE active) AS zones, (SELECT count(*) FROM resource WHERE active) AS resources""").fetchone()
    prices = conn.execute("SELECT series_code, min(ts) AS first, max(ts) AS last FROM price_hourly GROUP BY 1 ORDER BY 1").fetchall()
    current = latest_complete_hour(conn)
    return {
        "code": site["code"], "name": site["name"], "names": names.of("site", site["code"]),
        "timezone": site["timezone"], "currency": site["currency"],
        "sampling_interval_minutes": site["sampling_interval_minutes"], "counts": counts,
        "measurements": {"first": local_iso(cov["first"], tz), "last": local_iso(cov["last"], tz),
                         "end_exclusive": local_iso(data_end(conn), tz), "rows": cov["n"],
                         "simulated": cov["simulated"],      # au moins une mesure simulée : l'écran affiche « Données simulées » (NOTES_L.md §A)
                         "current_hour": local_iso(current, tz),
                         # Données qui arrivent : la dernière heure terminée de l'horloge a au moins une mesure réelle (barre de temps : « En direct »).
                         "fresh": (lambda lr: lr is not None and lr >= clock_hour())(last_real_ts(conn))},
        "prices": [{"series": p["series_code"], "first": local_iso(p["first"], tz), "last": local_iso(p["last"], tz)} for p in prices] if costs else [],
        "config_load": None if load is None else {"id": load["id"], "loaded_at": local_iso(load["loaded_at"], tz), "sha": load["sha"]},
        # État de la simulation en continu, lu en base : tous les workers répondent la même chose (voir live.live_status).
        "live": live_status(last_simulated_hour(conn), getattr(request.app.state, "clock", utc_now)(), tz,
                            enabled=getattr(request.app.state, "live", None) is not None and is_default_project(request),
                            margin=getattr(request.app.state, "live_margin", DEFAULT_MARGIN)),
        # Édition depuis l'interface : possible quand l'API connaît le fichier d'usine (et avec la permission config.edit).
        "editing": {"enabled": editor_of(request) is not None},
    }


@router.get("/site/settings", summary="Paramètres de l'usine du projet : identité, fuseau, devise, couverture des données, droits d'édition et de suppression")
def site_settings_route(request: Request, conn=Depends(get_conn)):
    return site_settings(request, conn)


@router.get("/resources", summary="Ressources : unité, catégorie (= groupe), couleur, icône, valorisation en euros (légende, cases à cocher). Dans l'ordre d'affichage choisi ; `group_position` = rang du groupe")
def resources(conn=Depends(get_conn), names: Names = Depends(get_names), costs: bool = Depends(costs_visible)):
    rows = conn.execute(
        """SELECT r.code, r.name, r.unit, r.category, r.color, r.description, r.icon, r.valuation, r.active,
                  COALESCE(g.position, 99) AS group_position
           FROM resource r LEFT JOIN resource_group g ON g.code = r.category
           ORDER BY COALESCE(g.position, 99), r.category, r.position, r.code""").fetchall()
    return hide_costs(costs, names.add(rows, "resource"))


@router.get("/zones", summary="Zones (liste à plat avec parent)")
def zones(conn=Depends(get_conn), names: Names = Depends(get_names)):
    rows = conn.execute("SELECT code, name, parent_code, description, boundary FROM zone WHERE active ORDER BY position, code").fetchall()
    return names.add(rows, "zone")


@router.get("/tree", summary="Arborescence usine > zone > équipement, pour le menu déroulant à cases à cocher")
def tree(include_inactive: bool = Query(False), conn=Depends(get_conn), site=Depends(get_site),
         names: Names = Depends(get_names)):
    zones_ = conn.execute("SELECT code, name, parent_code FROM zone WHERE active ORDER BY position, code").fetchall()
    entities = conn.execute(
        f"""SELECT code, name, zone_code, display->>'icon' AS icon
            FROM entity {'' if include_inactive else 'WHERE active'} ORDER BY position, code""").fetchall()
    nodes = {z["code"]: {"type": "zone", "code": z["code"], "name": z["name"], "names": names.of("zone", z["code"]),
                         "children": []} for z in zones_}
    root = {"type": "site", "code": site["code"], "name": site["name"], "names": names.of("site", site["code"]), "children": []}
    for z in zones_:
        (nodes[z["parent_code"]]["children"] if z["parent_code"] in nodes else root["children"]).append(nodes[z["code"]])
    orphans = []
    for e in entities:
        leaf = {"type": "entity", "code": e["code"], "name": e["name"], "names": names.of("entity", e["code"]),
                "icon": e["icon"]}
        (nodes[e["zone_code"]]["children"] if e["zone_code"] in nodes else orphans).append(leaf)
    if orphans:
        root["children"].append({"type": "zone", "code": "_none", "name": NO_ZONE_NAME, "names": NO_ZONE_NAMES,
                                 "children": orphans})
    return root


@router.get("/entities", summary="Équipements (chaudières, réseau, stockages, sorties...)")
def entities(zone: str | None = Query(None, description="zone et sous-zones"),
             include_inactive: bool = False, conn=Depends(get_conn), names: Names = Depends(get_names)):
    where, params = [], {}
    if not include_inactive:
        where.append("e.active")
    if zone:
        from .util import zone_codes
        where.append("e.zone_code = ANY(%(zones)s)")
        params["zones"] = zone_codes(conn, zone)
    sql = ("SELECT e.code, e.name, e.zone_code, e.active, e.description, e.display "
           "FROM entity e " + ("WHERE " + " AND ".join(where) if where else "") + " ORDER BY e.position, e.code")
    return names.add(conn.execute(sql, params).fetchall(), "entity")


@router.get("/entities/{code}", summary="Fiche d'un équipement : flux entrants et sortants (avec leur usage), rendements nominaux, capteurs")
def entity(code: str, conn=Depends(get_conn), names: Names = Depends(get_names)):
    e = conn.execute("""SELECT e.code, e.name, e.zone_code, z.name AS zone_name, e.description,
                               e.display, e.active, e.retired_at
                        FROM entity e LEFT JOIN zone z ON z.code = e.zone_code WHERE e.code = %s""", (code,)).fetchone()
    if e is None:
        raise HTTPException(404, f"entité inconnue : '{code}'")
    flows = conn.execute(
        """SELECT flow_code AS code, flow_name AS name, from_entity, from_name, to_entity, to_name, resource_code,
                  resource_name, unit, color, is_loss, measurement_mode, usage, max_quantity
           FROM v_flow_graph WHERE from_entity = %(c)s OR to_entity = %(c)s ORDER BY flow_code""", {"c": code}).fetchall()
    names.add(flows, "flow")
    names.add(flows, "entity", "from_entity", "from_names")
    names.add(flows, "entity", "to_entity", "to_names")
    names.add(flows, "resource", "resource_code", "resource_names")
    e["names"], e["zone_names"] = names.of("entity", code), names.of("zone", e["zone_code"])
    e["inputs"] = [f for f in flows if f["to_entity"] == code]
    e["outputs"] = [f for f in flows if f["from_entity"] == code]
    e["conversions"] = conn.execute(
        "SELECT input_resource, output_resource, nominal_ratio, note FROM conversion WHERE entity_code = %s ORDER BY 1, 2", (code,)).fetchall()
    # capteurs des flux de l'équipement + capteur de niveau s'il est un stock (`flow_code` vide, `level_resource` renseignée)
    e["sensors"] = conn.execute(
        """SELECT s.code, s.model, s.protocol, s.status, f.code AS flow_code, s.resource_code AS level_resource
           FROM sensor s LEFT JOIN flow f ON f.flow_id = s.flow_id
           WHERE f.from_entity = %(c)s OR f.to_entity = %(c)s OR s.entity_code = %(c)s ORDER BY s.code""", {"c": code}).fetchall()
    return e
