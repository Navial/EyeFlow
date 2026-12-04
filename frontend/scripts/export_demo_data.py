"""Fige les réponses de l'API réelle dans un seul fichier JSON pour la démo statique (aucun serveur ni base à héberger).

Usage : python scripts/export_demo_data.py [URL_API] [fichier_sortie]
L'API (flowmon serve) doit tourner sur une base remplie par le simulateur. Le fichier produit alimentait l'ancienne démo statique du navigateur
(`src/api/staticDemo.ts`, supprimée : NOTES_O.md §9.1).
"""
import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

API = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/") + "/api/v1"
OUT = sys.argv[2] if len(sys.argv) > 2 else "demo/demo-data.json"


def get(path, **params):
    qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    with urllib.request.urlopen(f"{API}{path}" + (f"?{qs}" if qs else ""), timeout=60) as r:
        return json.load(r)


site, resources, tree = get("/site"), get("/resources"), get("/tree")
tz = ZoneInfo(site["timezone"])
first = dt.datetime.fromisoformat(site["measurements"]["first"]).astimezone(dt.timezone.utc)
last = dt.datetime.fromisoformat(site["measurements"]["last"]).astimezone(dt.timezone.utc)
hours = []
t = first
while t <= last:
    hours.append(t)
    t += dt.timedelta(hours=1)
print(len(hours), "heures", first, "->", last)


def graph_at(t):
    return get("/graph", level="flows", at=t.strftime("%Y-%m-%dT%H:%M:%SZ"))


with ThreadPoolExecutor(8) as ex:
    graphs = list(ex.map(graph_at, hours))

base = graphs[-1]
edge_codes = [e["code"] for e in base["edges"]]
meta_keys = ("code", "name", "from_entity", "to_entity", "resource", "unit", "color", "is_loss", "mode")
edges_meta = [{k: e[k] for k in meta_keys} for e in base["edges"]]
storage_codes = [n["code"] for n in base["nodes"] if n["storage"]]
nodes_meta = [{k: v for k, v in n.items() if k != "storage"} for n in base["nodes"]]
storage_meta = {n["code"]: [{"resource": s["resource"], "capacity": s["capacity"]} for s in n["storage"]] for n in base["nodes"] if n["storage"]}

values, levels, labels = [], [], []
for t, g in zip(hours, graphs):
    assert [e["code"] for e in g["edges"]] == edge_codes
    labels.append(g["at"])
    # [quantité, qualité, prix unitaire, période tarifaire, coût] par flèche
    values.append([[e["quantity"], e["quality"], e["unit_price"], e["price_period"], e["cost"]] for e in g["edges"]])
    lv = {n["code"]: [s["level"] for s in n["storage"]] for n in g["nodes"] if n["storage"]}
    levels.append([lv[c] for c in storage_codes])

days = []
d = first.astimezone(tz).date()
end = last.astimezone(tz).date()
while d <= end:
    days.append(d.isoformat())
    d += dt.timedelta(days=1)
print(len(days), "jours")


def bill(day):
    nd = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    return get("/costs/bill", **{"from": day, "to": nd, "group_by": "resource"})


def balance(arg):
    code, day = arg
    f = (dt.date.fromisoformat(day) - dt.timedelta(days=6)).isoformat()
    nd = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    return get(f"/entities/{code}/balance", **{"from": f, "to": nd})


with ThreadPoolExecutor(8) as ex:
    bills = list(ex.map(bill, days))
    jobs = [(n["code"], day) for n in nodes_meta for day in days]
    balances = list(ex.map(balance, jobs))

data = {
    "site": site, "resources": resources, "tree": tree,
    "graph": {"timezone": base["timezone"], "currency": base["currency"], "resources": base["resources"], "zones": base["zones"],
              "nodes": nodes_meta, "storage": storage_meta, "storageOrder": storage_codes, "edges": edges_meta},
    "hours": [int(t.timestamp() * 1000) for t in hours], "labels": labels, "values": values, "levels": levels,
    "days": days, "bills": dict(zip(days, bills)),
    "balances": {f"{c}|{day}": b for (c, day), b in zip(jobs, balances)},
}
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
import os
print(OUT, round(os.path.getsize(OUT) / 1e6, 2), "Mo")
