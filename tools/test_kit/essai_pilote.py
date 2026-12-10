#!/usr/bin/env python3
"""[REMPLACÉ pour l'usine pilote complète par simulation_pilote.py (voir SIMULATION_PILOTE.md) ; ce fichier reste utilisé pour `simulate`/`show_events` de la citerne, et pour un essai « citerne seule ».]
Essai de l'usine pilote (Raspberry Pi + Home Assistant) : rejoue l'HISTORIQUE de la citerne simulée par Home Assistant, puis vérifie flowmon.

Usage (PowerShell, depuis la racine du dépôt) :
    python tools\\test_kit\\essai_pilote.py historique --token fmi_... --days 5      # envoie le niveau de la citerne, toutes les 5 minutes
    python tools\\test_kit\\essai_pilote.py verifier --days 5 [--email ... --password ...]   # contrôle ce que flowmon affiche

* À utiliser SANS Home Assistant branché (ou sur une base où il n'a encore rien envoyé) : le script joue le rôle de HA et du collecteur, avec EXACTEMENT
  les règles du paquet `collector/ha-simulation/flowmon_citerne.yaml` (même consommation, même plein). Avec le vrai HA, ne lancer que `verifier`.
* Usine attendue : `usine_pilote` (config/projects/usine_pilote.yaml, installée par `flowmon load-project`), jeton créé POUR ce projet :
  `flowmon ingest-token create --name essai --project usine_pilote`. Le jeton peut venir de la variable FLOWMON_INGEST_TOKEN (jamais dans le dépôt).
* Bibliothèque standard seulement. Python 3.9 ou plus récent.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:                                   # pragma: no cover
    ZoneInfo = None

UTC = dt.timezone.utc
STEP = dt.timedelta(minutes=5)
PROJECT = "usine_pilote"
SENSOR = "niv_citerne_mazout"
STOCK = "citerne_mazout"
CAPACITY_L = 10000.0

# --- Règles de la simulation (identiques à collector/ha-simulation/flowmon_citerne.yaml) -----------------------------------------------------------
RATE_OPEN = 32.0          # L/h du lundi au vendredi, de 4 h à 22 h (heure locale)
RATE_IDLE = 0.0           # L/h le reste du temps (nuit, week-end) : la chaudière ne consomme pas
OPEN_FROM, OPEN_TO = 4, 22
REFILL_AT = (10, 0)       # contrôle à 10 h 00, du lundi au vendredi
REFILL_BELOW = 20.0       # un plein est commandé si le niveau est sous 20 %
REFILL_STEP_PCT = 10.0    # le camion remplit par paliers de +10 % ...
REFILL_STEPS = 6          # ... 6 fois, toutes les 5 minutes (+60 % = 6 000 L en 25 minutes)
LEVEL_MAX = 95.0

try:
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


def local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo("Europe/Brussels")
        except Exception:                             # tzdata absent (Windows sans paquet tzdata)
            pass
    print("Avertissement : fuseau Europe/Brussels introuvable (pip install tzdata) : décalage fixe +01:00 utilisé.")
    return dt.timezone(dt.timedelta(hours=1))


def rate_l_per_h(local: dt.datetime) -> float:
    return RATE_OPEN if local.weekday() < 5 and OPEN_FROM <= local.hour < OPEN_TO else RATE_IDLE


def simulate(now: dt.datetime, days: int, start_level: float, tz):
    """Niveau (%) toutes les 5 minutes depuis `days` jours jusqu'à `now`. Retourne (échantillons [(instant UTC, %)], événements)."""
    end = now.replace(second=0, microsecond=0, minute=now.minute - now.minute % 5)
    t = end - dt.timedelta(days=days)
    level = start_level
    samples, events, left = [], {"low_cross": None, "refills": []}, 0
    while t <= end:                                         # une étape = un passage de l'automatisation de HA (toutes les 5 minutes)
        local = t.astimezone(tz)
        if level > 0:
            start = left == 0 and local.weekday() < 5 and (local.hour, local.minute) == REFILL_AT and level < REFILL_BELOW   # niveau AVANT l'étape
            steps = REFILL_STEPS if start else left
            if start:
                events["refills"].append(t)
            level = round(max(min(level - rate_l_per_h(local) / 12.0 / CAPACITY_L * 100.0 + (REFILL_STEP_PCT if steps > 0 else 0.0), LEVEL_MAX), 0.0), 3)
            left = max(steps - 1, 0)
        if events["low_cross"] is None and level < REFILL_BELOW:
            events["low_cross"] = t
        samples.append((t, level))
        t += STEP
    return samples, events


# ============================================================================ HTTP
class Api:
    def __init__(self, base: str, token: str | None):
        self.base, self.token, self.cookie = base.rstrip("/"), token, None

    def call(self, method: str, path: str, body=None, auth: str = "session"):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        if auth == "token" and self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if auth == "session" and self.cookie:
            req.add_header("Cookie", self.cookie)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                status, raw, headers = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            status, raw, headers = exc.code, exc.read(), exc.headers
        except urllib.error.URLError as exc:
            sys.exit(f"Erreur : API injoignable à {self.base} ({exc.reason}). `flowmon serve` tourne-t-il ?")
        for value in headers.get_all("Set-Cookie") or []:
            first = value.split(";", 1)[0]
            if first.startswith("flowmon_session="):
                self.cookie = first
        text = raw.decode("utf-8", errors="replace")
        try:
            return status, json.loads(text) if text else None
        except ValueError:
            return status, text

    def get(self, path: str, **params):
        params = {"project": PROJECT, **params}
        status, body = self.call("GET", path + "?" + urllib.parse.urlencode(params))
        if status != 200:
            sys.exit(f"Erreur : GET {path} : {status} {body if isinstance(body, str) else json.dumps(body)[:200]}")
        return body

    def login(self, email: str, password: str) -> None:
        status, _ = self.call("POST", "/api/v1/auth/login", {"email": email, "password": password})
        if status != 200 or not self.cookie:
            sys.exit(f"Erreur : connexion refusée ({status}). Vérifier --email / --password.")


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).isoformat()


# ============================================================================ historique
def cmd_historique(args) -> int:
    if not args.token:
        sys.exit("Erreur : --token fmi_... obligatoire (ou variable FLOWMON_INGEST_TOKEN). Créer : flowmon ingest-token create --name essai --project usine_pilote")
    api = Api(args.url, args.token)
    now = dt.datetime.now(UTC)
    samples, events = simulate(now, args.days, args.start_level, local_tz())
    sent = {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": 0}
    for i in range(0, len(samples), 2000):
        part = [{"sensor": SENSOR, "ts": iso(t), "value": v} for t, v in samples[i:i + 2000]]
        status, body = api.call("POST", "/api/v1/ingest/readings", {"readings": part}, auth="token")
        if status == 401:
            sys.exit("Erreur : jeton refusé (401) : inconnu, révoqué, ou créé pour une autre usine (--project usine_pilote).")
        if status != 200:
            sys.exit(f"Erreur : envoi refusé {status} {json.dumps(body)[:300]}")
        for key in ("accepted", "duplicates", "updated"):
            sent[key] += body[key]
        sent["rejected"] += len(body["rejected"])
        if body["rejected"]:
            print("  refus :", json.dumps(body["rejected"][:3]))
    print(f"{len(samples)} niveaux de la citerne envoyés ({args.days} jours, toutes les 5 minutes) : {sent}")
    print(f"Niveau de départ {args.start_level:.1f} %, niveau final {samples[-1][1]:.1f} %.")
    show_events(events, local_tz())
    return 0 if not sent["rejected"] else 1


def show_events(events, tz) -> None:
    fmt = lambda t: t.astimezone(tz).strftime("%a %d/%m %H:%M")
    print("Repères : " + (f"niveau sous 20 % depuis {fmt(events['low_cross'])}" if events["low_cross"] else "le niveau ne passe pas sous 20 %")
          + " ; " + (("plein commandé à " + ", ".join(fmt(t) for t in events["refills"])) if events["refills"] else "aucun plein déclenché sur la période"))
    print("Pour voir un plein : lancer avec --start-level plus bas (ex. 22) ou allonger --days.")


# ============================================================================ vérification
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


def rows_of(body, key="rows"):
    return body if isinstance(body, list) else body.get(key) or body.get("sensors") or body.get("flows") or []


def cmd_verifier(args) -> int:
    api = Api(args.url, None)
    if args.email:
        api.login(args.email, args.password or "")
    chk = Check()
    now = dt.datetime.now(UTC)
    tz = local_tz()
    samples, events = simulate(now, args.days, args.start_level, tz)
    at_time = dict(samples)                                # niveau (%) simulé à chaque instant de la grille de 5 minutes

    print("1. Capteurs")
    rows = rows_of(api.get("/api/v1/sensors"))
    by_code = {s["code"]: s for s in rows}
    level = by_code.get(SENSOR)
    chk.ok("capteur de niveau de la citerne déclaré", level is not None)
    if level:
        chk.ok("le niveau de la citerne reçoit des lectures", level.get("state") == "ok", f"état « {level.get('state')} », dernière lecture {(level.get('last_reading') or {}).get('ts')}")
    talking = [s["code"] for s in rows if s["code"] != SENSOR and s.get("ingestable") and s.get("state") in ("ok", "silent")]
    chk.ok("tous les autres capteurs sont silencieux (jamais reçu)", not talking, ", ".join(talking))
    never = [s for s in rows if s["code"] != SENSOR and s.get("state") == "never"]
    chk.ok("une vingtaine de capteurs « jamais reçu »", len(never) >= 20, f"{len(never)} capteurs")

    print("2. Citerne de mazout")
    state = api.get(f"/api/v1/storage/{STOCK}/state")
    chk.ok("capteur de niveau relié à la citerne", (state.get("sensor") or {}).get("code") == SENSOR and state.get("capacity") == CAPACITY_L)
    frm = (now - dt.timedelta(hours=26)).astimezone(tz).isoformat()
    lv = rows_of(api.get(f"/api/v1/storage/{STOCK}/level", **{"from": frm, "to": now.astimezone(tz).isoformat()}))
    seen = {dt.datetime.fromisoformat(r["t"]).astimezone(UTC): r["level"] for r in lv if r.get("level") is not None}
    chk.ok("des niveaux horaires sur les dernières 24 h", len(seen) >= 20, f"{len(seen)} heures")
    off = []
    for h, got in seen.items():
        want_pct = at_time.get(h + dt.timedelta(hours=1))      # niveau de fin d'heure = lecture pile à l'heure suivante
        if want_pct is not None and abs(got - want_pct / 100.0 * CAPACITY_L) > 5.0:
            off.append((h.astimezone(tz).strftime("%d/%m %H h"), round(got), round(want_pct / 100.0 * CAPACITY_L)))
    chk.ok("niveaux conformes à la simulation (écart <= 5 L)", not off, str(off[:3]), warn_only=True)

    done = [t for t in events["refills"] if t < now - dt.timedelta(hours=3)]
    refills = [r for r in rows_of(api.get("/api/v1/storage/refills")) if r.get("entity") == STOCK]
    if events["refills"]:
        chk.ok("pleins détectés = pleins simulés", len(refills) == len(done), f"{len(refills)} détecté(s), {len(done)} attendu(s)", warn_only=len(done) == 0)
        if refills:
            r0 = refills[-1]
            chk.ok("un plein détecté de 6 000 L environ (prix à saisir ou saisi)", 4500 <= (r0.get("quantity") or 0) <= 7000 and r0.get("status") in ("pending", "priced"),
                   f"{round(r0.get('quantity') or 0)} L, statut {r0.get('status')}")
    else:
        print("  (aucun plein simulé sur la période : relancer avec un niveau de départ plus bas pour tester la détection)")

    print("3. Alertes")
    alerts = []
    for status in ("open", "acknowledged", "resolved"):
        alerts += rows_of(api.get("/api/v1/alerts", status=status))
    low = events["low_cross"]
    if low is not None and low > now - dt.timedelta(hours=44):
        chk.ok("« Stock bas » ouverte sur la citerne", any(a["rule"] == "stock_low" and a.get("entity") == STOCK for a in alerts))
    else:
        print("  (niveau passé sous 20 % il y a longtemps ou jamais : l'alerte « Stock bas » n'est pas contrôlée)")
    bad = [a for a in alerts if a["rule"] in ("max_exceeded", "abnormal_high", "off_hours_consumption")]
    chk.ok("aucune alerte de consommation anormale", not bad, ", ".join(f"{a['rule']} {a.get('flow')}" for a in bad[:3]), warn_only=True)

    print("4. Flux")
    flows = rows_of(api.get("/api/v1/flows/overview"))
    chk.ok("37 flux de l'usine pilote", len(flows) == 37, f"{len(flows)} flux")
    ref = {f["code"]: f for f in flows}
    mazout = ref.get("citerne_mazout>chaudiere:mazout") or {}
    src = mazout.get("reference_source")
    src = src.get("code") if isinstance(src, dict) else src
    chk.ok("débit de mazout : l'estimation sert de référence (débitmètre silencieux)", mazout.get("reference_kind") == "estimate" and src == "est_mazout_fixe", f"{mazout.get('reference_kind')} / {src}")
    quiet = ref.get("tableau_elec>compresseur:elec") or {}
    chk.ok("compresseur (capteur silencieux, sans estimation) : aucune valeur de référence", quiet.get("reference_kind") is None, str(quiet.get("reference_kind")))
    hrs = api.get("/api/v1/data/hours", flow="tableau_elec>compresseur:elec", **{"from": (now - dt.timedelta(hours=24)).astimezone(tz).isoformat(), "to": now.astimezone(tz).isoformat()})
    chk.ok("compresseur : aucune heure avec une valeur (jamais 0)", all(h.get("quantity") is None for h in hrs["hours"]))

    print("5. Prix")
    over = api.get("/api/v1/pricing/overview")
    priced = {}
    for r in over["resources"]:
        for line in r["lines"]:
            if (line.get("now") or {}).get("unit_price") is not None:
                priced[r["code"]] = max(priced.get(r["code"], 0.0), line["now"]["unit_price"])
    chk.ok("prix en vigueur pour l'électricité, le mazout, l'eau, le polystyrène et le sel", all(c in priced for c in ("elec", "mazout", "eau_brute", "polystyrene", "sel")),
           ", ".join(f"{k} {v}" for k, v in sorted(priced.items())))

    print()
    print("Contrôle terminé : " + ("tout est conforme" if not chk.failed else f"{chk.failed} écart(s)") + (f", {chk.warned} point(s) à vérifier à la main" if chk.warned else "") + ".")
    return 1 if chk.failed else 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8000", help="adresse de l'API (défaut : http://127.0.0.1:8000)")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("historique", help="envoie l'historique de la citerne simulée (joue HA + le collecteur)")
    h.add_argument("--token", default=os.environ.get("FLOWMON_INGEST_TOKEN"))
    h.add_argument("--days", type=int, default=5)
    h.add_argument("--start-level", type=float, default=30.0, help="niveau de départ en %% (défaut 30)")
    h.set_defaults(func=cmd_historique)
    v = sub.add_parser("verifier", help="contrôle ce que flowmon affiche pour l'usine pilote")
    v.add_argument("--days", type=int, default=5)
    v.add_argument("--start-level", type=float, default=30.0)
    v.add_argument("--email")
    v.add_argument("--password")
    v.set_defaults(func=cmd_verifier)
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
