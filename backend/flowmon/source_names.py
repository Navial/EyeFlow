"""Noms des sources de valeur d'un flux, DÉDUITS de leur méthode et de leur donnée principale (DECISIONS.md, 23/12/2026).

Le nom n'est jamais stocké : il suit donc toujours les réglages. Seul un capteur peut porter un nom saisi (rien dans les données ne dit
lequel de deux appareils est le « principal ») ; sans nom saisi, c'est son modèle, sinon son code.
"""
from __future__ import annotations

import re

from psycopg.rows import dict_row

from .config import I18N_LANGS

WORDS = {
    "fr": {"sensor": "Capteur", "fixed_rate": "Débit fixe", "flow_ratio": "Ratio", "nominal_power": "Puissance nominale", "hourly_profile": "Profil horaire",
           "stock_balance": "Bilan de stock", "estimate": "Estimation", "index": "Relevé de compteur", "day": "Saisie par jour",
           "of": "de", "per_day": "jour", "anchored": "selon relevés"},
    "en": {"sensor": "Sensor", "fixed_rate": "Fixed rate", "flow_ratio": "Ratio", "nominal_power": "Nominal power", "hourly_profile": "Hourly profile",
           "stock_balance": "Stock balance", "estimate": "Estimate", "index": "Meter reading", "day": "Daily entry",
           "of": "of", "per_day": "day", "anchored": "from readings"},
    "it": {"sensor": "Sensore", "fixed_rate": "Portata fissa", "flow_ratio": "Rapporto", "nominal_power": "Potenza nominale", "hourly_profile": "Profilo orario",
           "stock_balance": "Bilancio della scorta", "estimate": "Stima", "index": "Lettura del contatore", "day": "Inserimento giornaliero",
           "of": "di", "per_day": "giorno", "anchored": "da letture"},
}


def _number(value, lang: str) -> str:
    text = f"{value:.4g}" if abs(value) < 1000 else f"{value:.10g}"
    if "e" in text:
        text = f"{value:.12f}".rstrip("0").rstrip(".")
    return text if lang == "en" else text.replace(".", ",")


def _unit(unit: str) -> str:
    return re.sub(r"m([23])\b", lambda m: "m" + "²³"[int(m[1]) - 2], unit)


def _short(text: str) -> str:
    """Sans les précisions entre parenthèses : « Cuve C3 (eau osmosée) » -> « Cuve C3 »."""
    return re.sub(r"\s*\([^()]*\)", "", text).strip() or text


def ratio_text(ratio, other: str, lang: str) -> str:
    """« = X », « 10 × X », « 1/10 de X » (seulement si l'inverse est un entier) ou « 0,08 × X »."""
    if ratio == 1:
        return f"= {other}"
    inverse = 1 / ratio if ratio else 0
    if inverse > 1 and abs(inverse - round(inverse)) < 1e-9 * inverse:
        return f"1/{round(inverse)} {WORDS[lang]['of']} {other}"
    return f"{_number(ratio, lang)} × {other}"


def derived_name(source: dict, lang: str, flows: dict, entities: dict) -> str:
    """Nom d'une source sans nom saisi. `flows` : code -> {resource, to} et `entities` : code -> nom, dans la langue `lang`."""
    words, params, kind, method = WORDS[lang], source["params"] or {}, source["kind"], source["method"]
    if kind == "sensor":
        return f"{words['sensor']} · {_short(source['model'] or '') or source['code']}"
    if kind == "manual":
        return words["day" if params.get("entry") == "day" else "index"]
    unit, detail = _unit(source["unit"]), None
    if method == "fixed_rate":
        detail = f"{_number(params['quantity_per_hour'], lang)} {unit}/h"
    elif method == "flow_ratio":
        flow = flows.get(params["flow"])
        detail = ratio_text(params["ratio"], f"{_short(flow['resource'])} → {_short(flow['to'])}" if flow else params["flow"], lang)
    elif method == "nominal_power":
        detail = f"{_number(params['power_per_hour'], lang)} {unit}/h"
    elif method == "hourly_profile":
        detail = words["anchored"] if params.get("anchor") else f"{_number(params['total_per_day'], lang)} {unit}/{words['per_day']}"
    elif method == "stock_balance":
        detail = _short(entities.get(params["stock"], params["stock"]))
    label = words.get(method, words["estimate"])
    return f"{label} · {detail}" if detail else label


def source_names(conn) -> dict[str, dict]:
    """Nom affiché de chaque source : code -> {name, names}. `name` est en français pour un nom déduit ; `names` vaut None pour un nom saisi en
    texte simple. Deux noms déduits identiques sur un même flux : « (2) » au second (les sources en service d'abord, puis par ancienneté)."""
    with conn.cursor(row_factory=dict_row) as cur:
        sources = cur.execute("""SELECT s.code, s.flow_id, s.kind, s.method, s.params, s.name, s.name_i18n, h.model, r.unit
                                 FROM flow_source s JOIN flow f ON f.flow_id = s.flow_id JOIN resource r ON r.code = f.resource_code
                                      LEFT JOIN sensor h ON h.sensor_id = s.sensor_id
                                 ORDER BY (s.status = 'retired'), s.source_id""").fetchall()
        flows = cur.execute("""SELECT f.code, f.to_entity, r.name, r.name_i18n FROM flow f JOIN resource r ON r.code = f.resource_code""").fetchall()
        entities = cur.execute("SELECT code, name, name_i18n FROM entity").fetchall()
    pick = lambda row, lang: (row["name_i18n"] or {}).get(lang) or row["name"]
    entity_names = {lang: {e["code"]: pick(e, lang) for e in entities} for lang in I18N_LANGS}
    flow_names = {lang: {f["code"]: {"resource": pick(f, lang), "to": entity_names[lang][f["to_entity"]]} for f in flows} for lang in I18N_LANGS}
    out, seen = {}, {}
    for s in sources:
        if s["kind"] == "sensor" and s["name"]:
            out[s["code"]] = {"name": s["name"], "names": s["name_i18n"]}
            continue
        names = {lang: derived_name(s, lang, flow_names[lang], entity_names[lang]) for lang in I18N_LANGS}
        key = (s["flow_id"], names["fr"])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            names = {lang: f"{text} ({seen[key]})" for lang, text in names.items()}
        out[s["code"]] = {"name": names["fr"], "names": names}
    return out
