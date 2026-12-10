"""Contrôles de `simulation_pilote.py verifier` : ce que flowmon affiche pour l'usine pilote (appelé par simulation_pilote.py, pas à lancer seul).

Chaque ligne est [OK], [ÉCHEC] ou [À VÉRIFIER] (dépend du moment ou de Home Assistant) ; code de sortie 0 si aucun échec.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.parse

UTC = dt.timezone.utc

LOSS_FLOWS_EXPECTED = 2                  # au moins 2 flux de perte fonctionnels
FUNCTIONAL_SHARE = 0.90                  # au moins 90 % des flux avec une valeur sur la période
ELEC_CONSUMERS = ("tableau_elec>compresseur:elec", "tableau_elec>chaudiere:elec", "tableau_elec>osmoseur:elec",
                  "tableau_elec>premousseur:elec", "tableau_elec>formeuse:elec")
ELEC_SOURCES = ("reseau_elec>tableau_elec:elec", "panneau_solaire>tableau_elec:elec")
FALLBACK_FLOWS = {                       # flux dont un capteur se tait chaque semaine (SILENCES de simulation_pilote.py)
    "reseau_elec>tableau_elec:elec": "compteur de secours",
    "tableau_elec>chaudiere:elec": "estimation « puissance nominale »",
    "adoucisseur>osmoseur:eau_douce": "estimation « ratio de l'eau osmosée »",
}
DRIFT_FLOW = "compresseur>premousseur:air"


class Check:
    def __init__(self):
        self.failed = 0
        self.warned = 0

    def ok(self, label: str, good: bool, detail: str = "", warn_only: bool = False) -> None:
        if good:
            print(f"  [OK] {label}" + (f" : {detail}" if detail else ""))
        elif warn_only:
            self.warned += 1
            print(f"  [À VÉRIFIER] {label}" + (f" : {detail}" if detail else ""))
        else:
            self.failed += 1
            print(f"  [ÉCHEC] {label}" + (f" : {detail}" if detail else ""))


def rows_of(body, *keys):
    if isinstance(body, list):
        return body
    for key in ("rows",) + keys:
        if isinstance(body, dict) and body.get(key) is not None:
            return body[key]
    return []


def run(args, Api, tz) -> int:
    api = Api(args.url, None, args.project)
    if args.sans_compte:
        pass
    elif args.email:
        api.login(args.email, args.password or "")
    chk = Check()
    now = dt.datetime.now(UTC)
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - dt.timedelta(hours=args.hours)
    window = {"from": start.astimezone(tz).isoformat(), "to": end.astimezone(tz).isoformat()}
    print(f"Période contrôlée : {start.astimezone(tz):%a %d/%m %H:%M} -> {end.astimezone(tz):%a %d/%m %H:%M} ({args.hours} h)\n")

    print("1. Capteurs")
    sensors = rows_of(api.get("/api/v1/sensors"), "sensors")
    by_state: dict = {}
    for s in sensors:
        by_state.setdefault((s.get("state"), s.get("status")), []).append(s["code"])
    ok_count = len(by_state.get(("ok", "installed"), []))
    chk.ok("capteurs qui envoient (état « ok »)", ok_count >= 24, f"{ok_count} sur {len(sensors)}")
    silent = by_state.get(("silent", "installed"), [])
    chk.ok("capteurs muets en ce moment = bascules prévues du calendrier", all(c in ("cpt_reseau", "cpt_chaudiere_elec", "cpt_eau_douce_osmoseur") for c in silent),
           ", ".join(silent) or "aucun")
    never = by_state.get(("never", "installed"), [])
    chk.ok("capteurs « jamais reçu » (Home Assistant pas encore branché ?)", not never, ", ".join(never), warn_only=True)
    chk.ok("capteurs « prévu » et « en défaut » déclarés mais sans lecture (voulu)", len(by_state.get((None, "planned"), [])) == 1 and len(by_state.get((None, "faulty"), [])) == 1)

    print("2. Flux fonctionnels")
    flows = rows_of(api.get("/api/v1/flows/overview"), "flows")
    values: dict = {}
    for f in flows:
        q = urllib.parse.urlencode({"flow": f["code"], **window})
        hours = api.get("/api/v1/data/hours?" + q)["hours"]
        values[f["code"]] = [h for h in hours if h.get("quantity") is not None]
    functional = [f for f in flows if values[f["code"]]]
    share = len(functional) / len(flows) if flows else 0.0
    chk.ok(f"au moins {FUNCTIONAL_SHARE:.0%} des flux ont une valeur sur la période", share >= FUNCTIONAL_SHARE, f"{len(functional)} sur {len(flows)} ({share:.0%})")
    missing = [f["code"] for f in flows if not values[f["code"]]]
    if missing:
        print("      sans valeur : " + ", ".join(missing))
    losses = [f for f in functional if f.get("loss")]
    chk.ok(f"au moins {LOSS_FLOWS_EXPECTED} flux de perte fonctionnels", len(losses) >= LOSS_FLOWS_EXPECTED, f"{len(losses)} sur {sum(1 for f in flows if f.get('loss'))}")
    by_kind: dict = {}
    for f in functional:
        by_kind[f.get("reference_kind") or "livraison"] = by_kind.get(f.get("reference_kind") or "livraison", 0) + 1
    print("      origine de la valeur de référence : " + ", ".join(f"{n} {k}" for k, n in sorted(by_kind.items())))

    print("3. Bilan électrique (tableau général)")
    def hourly(code):
        return {h["t"]: h["quantity"] for h in values.get(code, [])}
    used = {c: hourly(c) for c in ELEC_CONSUMERS}
    supplied = {c: hourly(c) for c in ELEC_SOURCES}
    common = set.intersection(*[set(v) for v in used.values()]) & set(supplied[ELEC_SOURCES[0]])
    if common:
        total_used = sum(sum(v[t] for v in used.values()) for t in common)
        total_in = sum(supplied[ELEC_SOURCES[0]][t] + supplied[ELEC_SOURCES[1]].get(t, 0.0) for t in common)
        gap = (total_in - total_used) / total_used * 100.0
        chk.ok("consommations = réseau + solaire (écart <= 1 %)", abs(gap) <= 1.0, f"{len(common)} heures, écart {gap:+.2f} %")
    else:
        chk.ok("heures communes aux flux du tableau", False, "aucune")

    print("4. Bascules et dérive")
    events = rows_of(api.get("/api/v1/sources/events"), "events")
    for code, label in FALLBACK_FLOWS.items():
        n = sum(1 for e in events if e.get("flow_code") == code and e.get("kind") == "fallback")
        chk.ok(f"bascule sur {label}", n >= 1, f"{n} événement(s) : {code}", warn_only=args.hours < 168)
    drift = [e for e in events if e.get("flow_code") == DRIFT_FLOW and e.get("kind") == "drift" and not e.get("ended_at")]
    chk.ok("dérive du débitmètre d'air du prémousseur (+25 % contre l'estimation)", bool(drift), "ouverte" if drift else "pas ouverte : lancer `flowmon evaluate` (la dérive se juge sur les dernières 24 h)",
           warn_only=True)

    print("5. Alertes")
    alerts = []
    for status in ("open", "acknowledged", "resolved"):
        alerts += rows_of(api.get("/api/v1/alerts", status=status), "alerts")
    counts: dict = {}
    for a in alerts:
        counts[a["rule"]] = counts.get(a["rule"], 0) + 1
    print("      " + (", ".join(f"{n} {r}" for r, n in sorted(counts.items())) or "aucune"))
    chk.ok("« Maximum dépassé » sur le compresseur (pic du mardi 15 h)",
           any(a["rule"] == "max_exceeded" and "compresseur" in str(a.get("flow") or a.get("entity")) for a in alerts),
           warn_only=args.hours < 168)
    chk.ok("« Bascule de source » ouvertes ou résolues", counts.get("source_fallback", 0) >= 1, f"{counts.get('source_fallback', 0)}")
    print("      « Consommation hors ouverture » (formeuse laissée en marche le dimanche 1 h-5 h) : évaluable dès 2 semaines de données.")

    print("6. Stocks")
    refills = [r for r in rows_of(api.get("/api/v1/storage/refills")) if r.get("kind") == "refill"]
    silo = [r for r in refills if r.get("entity") == "silo_pse_brut"]
    chk.ok("pleins du silo de billes brutes détectés (mardi et vendredi 10 h)", len(silo) >= 1, f"{len(silo)} plein(s), {sum(1 for r in silo if r.get('status') == 'pending')} à chiffrer", warn_only=args.hours < 120)
    try:
        cons = api.get("/api/v1/storage/silo_pse_brut/consistency")
        chk.ok("niveau du silo recoupé avec la sortie mesurée", cons.get("status") == "ok", f"écart {cons.get('difference_pct')} %", warn_only=not cons.get("available"))
    except SystemExit:
        chk.ok("recoupement du silo", False, "indisponible", warn_only=True)
    citerne = [r for r in refills if r.get("entity") == "citerne_mazout"]
    chk.ok("niveau de la citerne (Home Assistant) reçu", any(s["code"] == "niv_citerne_mazout" and s.get("state") == "ok" for s in sensors), warn_only=True)
    print(f"      pleins de la citerne détectés : {len(citerne)}")
    deliveries = [r for r in rows_of(api.get("/api/v1/storage/refills")) if r.get("kind") == "delivery" and r.get("entity") == "stock_sel"]
    chk.ok("livraison de sel saisie (stock sans capteur)", len(deliveries) >= 1, f"{len(deliveries)} livraison(s)", warn_only=True)

    print()
    print("Contrôle terminé : " + ("tout est conforme" if not chk.failed else f"{chk.failed} écart(s)") + (f", {chk.warned} point(s) à vérifier à la main" if chk.warned else "") + ".")
    return 1 if chk.failed else 0
