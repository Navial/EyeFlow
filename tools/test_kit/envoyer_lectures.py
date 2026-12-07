#!/usr/bin/env python3
"""Kit de test « données réelles » de flowmon : envoie des lectures de capteurs fabriquées, relatives à MAINTENANT.

Usage (PowerShell, depuis la racine du dépôt) :
    python tools\\test_kit\\envoyer_lectures.py --token fmi_... --email admin@exemple.be --password ...
    python tools\\test_kit\\envoyer_lectures.py --token fmi_... --ping        # teste seulement le jeton (401 attendu s'il est révoqué)

* Usine attendue : tools/test_kit/usine_test.yaml chargée par `flowmon load-config` (capteurs réels, codes S1 à S15 ci-dessous).
* Aucune dépendance : bibliothèque standard seulement (urllib). Python 3.9 ou plus récent.
* Les lectures ne sont jamais dans le futur ; les instants sont envoyés en ISO 8601 UTC (`+00:00`). Les valeurs sont déterministes pour une heure
  donnée ; les positions des scénarios (silence, trou, plein...) sont comptées depuis H = début de l'heure en cours.
* Avec `--email` / `--password` (compte admin ou responsable) : connexion par la route de session (`/api/v1/auth/login`, cookie), lecture du fuseau
  de l'usine, puis parties manuelles : relevés d'index (S14) et quantités par jour (S13). Sans eux : décalage horaire pris dans `--utc-offset`.
* Le jeton peut aussi venir de la variable d'environnement FLOWMON_INGEST_TOKEN (évite de le laisser dans l'historique du terminal).
* Prévu pour UN envoi sur une base propre : un deuxième lancement plus tard décale les scénarios (lectures « corrigées », trous comblés).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.request

UTC = dt.timezone.utc
HOUR = dt.timedelta(hours=1)
MIN = dt.timedelta(minutes=1)
CHUNK = 2000                           # lectures par appel (l'API en accepte 5 000)
CAPACITY_L = 10000.0                   # capacité de la citerne de mazout (usine_test.yaml)

try:                                   # console Windows : jamais d'erreur d'affichage à cause d'un caractère accentué
    sys.stdout.reconfigure(errors="replace")
except (AttributeError, ValueError):
    pass


# ============================================================================ HTTP
class Api:
    def __init__(self, base: str, token: str | None):
        self.base = base.rstrip("/")
        self.token = token
        self.cookie: str | None = None

    def call(self, method: str, path: str, body=None, auth: str = "session"):
        """(statut, JSON ou texte). `auth` : `token` (Bearer) ou `session` (cookie de connexion)."""
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", "flowmon-test-kit")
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

    def login(self, email: str, password: str) -> None:
        status, body = self.call("POST", "/api/v1/auth/login", {"email": email, "password": password})
        if status != 200 or not self.cookie:
            sys.exit(f"Erreur : connexion refusée ({status} {_code(body)}). Vérifier --email / --password (compte actif).")


def _code(body) -> str:
    if isinstance(body, dict):
        detail = body.get("detail", body)
        if isinstance(detail, dict):
            return str(detail.get("code") or detail.get("message") or detail)
        return str(body.get("code") or detail)
    return str(body)[:200]


# ============================================================================ temps et profils
def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).replace(microsecond=0).isoformat()


def floor_hour(t: dt.datetime) -> dt.datetime:
    return t.replace(minute=0, second=0, microsecond=0)


def parse_offset(text: str) -> dt.timedelta:
    sign = -1 if text.startswith("-") else 1
    hh, _, mm = text.lstrip("+-").partition(":")
    return sign * dt.timedelta(hours=int(hh), minutes=int(mm or 0))


class Clock:
    """Heures UTC et heure locale de l'usine (décalage fixe sur la période : pas de changement d'heure en quelques jours, sauf fin mars / fin octobre)."""

    def __init__(self, now: dt.datetime, days: int, offset: dt.timedelta):
        self.now = now.replace(microsecond=0)
        self.H = floor_hour(self.now)
        self.T0 = self.H - dt.timedelta(days=days)
        self.offset = offset

    def local(self, t: dt.datetime) -> dt.datetime:
        return (t + self.offset).replace(tzinfo=None)

    def show(self, t: dt.datetime) -> str:
        lt = self.local(t)
        return ("lun", "mar", "mer", "jeu", "ven", "sam", "dim")[lt.weekday()] + lt.strftime(" %d/%m %H:%M")

    def hours(self):
        h = self.T0
        while h < self.H + HOUR:
            yield h
            h += HOUR

    def _in(self, h: dt.datetime, week: tuple, sat: tuple) -> bool:
        lt = self.local(h)
        wd, hr = lt.isoweekday(), lt.hour
        if wd <= 5:
            return week[0] <= hr < week[1]
        if wd == 6:
            return sat[0] <= hr < sat[1]
        return False

    def plant_open(self, h) -> bool:          # horaires d'ouverture de l'usine (site.hours) : lun-ven 4-22 h, sam 4-14 h
        return self._in(h, (4, 22), (4, 14))

    def moulding(self, h) -> bool:            # formeuse : lun-ven 6-22 h, sam 6-14 h (aussi le planning de l'estimation à débit fixe de l'eau de ville)
        return self._in(h, (6, 22), (6, 14))

    def pre_expander(self, h) -> bool:        # prémousseur : lun-ven 4-16 h, sam 4-10 h
        return self._in(h, (4, 16), (4, 10))


def wobble(h: dt.datetime, k: float) -> float:
    """Variation déterministe de +-3 % selon l'heure (même heure = même valeur à chaque lancement)."""
    rank = int(h.timestamp() // 3600)
    return 1.0 + 0.03 * math.sin(rank * 1.7 + k)


# ============================================================================ séries
class Plan:
    """Quantité de chaque heure, par capteur, et instants clés des scénarios."""

    def __init__(self, c: Clock):
        self.c = c
        H, T0 = c.H, c.T0

        def at(back: int, minimum: int = 2) -> dt.datetime:          # H - back, jamais avant T0 + minimum heures
            return max(H - back * HOUR, T0 + minimum * HOUR)
        self.max_hour = at(30)            # S1 : heure au-dessus du maximum
        self.grid_stop = at(8)            # S2 : dernier instant du compteur principal
        self.boiler_stop = at(6)          # S3
        self.wrap_hour = at(40)           # S4 : rebouclage à la demi-heure
        self.reset_hour = at(15)          # S5 : remise à zéro à H+20 min
        self.hole_hour = at(20)           # S7 : trou de 40 min
        self.fix_hour = at(12)            # S8 : lecture fausse à la FIN de cette heure
        self.late_hour = at(6)            # S9 : lectures manquantes autour de la fin de cette heure
        self.refill_hour = at(10, 4)      # S10 : plein
        self.steam_stop = at(5)           # S12
        q = {}
        for h in c.hours():
            op, mo, pe = c.plant_open(h), c.moulding(h), c.pre_expander(h)
            grid = (95.0 if op else 22.0) * wobble(h, 0)
            q[h] = {
                "cpt_compresseur_elec": 41.5 if h == self.max_hour else (28.0 if op else 7.0) * wobble(h, 1),
                "cpt_reseau": grid,
                "cpt_reseau_secours": grid * 1.01,
                "cpt_chaudiere_elec": (4.4 if op else 3.0) * wobble(h, 2),
                "debitmetre_mazout": round((32.0 if op else 1.5) * wobble(h, 3), 2),
                "cpt_vapeur_formeuse": round(260.0 * wobble(h, 4), 1) if mo else 0.0,
                "cpt_vapeur_premousseur": round(120.0 * wobble(h, 5), 1) if pe else 0.0,
                "cpt_eau_pluie": (0.30 if op else 0.02) * wobble(h, 6),
                "cpt_rejet_regeneration": (0.08 if op else 0.04) * wobble(h, 7),
                "cpt_premousseur_elec": (14.5 if pe else 0.8) * wobble(h, 8),
                "cpt_formeuse_elec": (22.0 if mo else 1.2) * wobble(h, 9),
            }
        self.q = q
        # S10 : niveau de fin d'heure = niveau précédent - mazout brûlé (+ 7 000 L l'heure du plein) ; 1 700 L juste avant le plein (17 %, sous le seuil de 20 %)
        before = sum(q[h]["debitmetre_mazout"] for h in c.hours() if h < self.refill_hour)
        self.level_start = 1700.0 + before
        self.delivery = 7000.0


def grid_times(c: Clock, step_min: int, until: dt.datetime | None = None):
    end = min(c.now, until) if until else c.now
    t = c.T0
    while t <= end:
        yield t
        t += step_min * MIN


def index_readings(c: Clock, plan: Plan, code: str, start: float, step_min: int = 5, scale: float = 1.0, until=None, digits: int = 3):
    """Index cumulé (en unité du capteur = quantité / facteur) aux instants de la grille ; linéaire dans chaque heure."""
    out = []
    cum, h = start, c.T0
    for t in grid_times(c, step_min, until):
        while h + HOUR <= t:
            cum += plan.q[h][code] * scale
            h += HOUR
        frac = (t - h) / HOUR
        out.append((t, round(cum + plan.q[h][code] * scale * frac, digits)))
    return out


def rate_readings(c: Clock, plan: Plan, code: str, step_min: int, until=None):
    """Débit : la valeur de l'heure à chaque lecture de cette heure (moyenne exacte = valeur de l'heure)."""
    return [(t, plan.q[floor_hour(t)][code]) for t in grid_times(c, step_min, until)]


def as_batch(code: str, pairs) -> list[dict]:
    return [{"sensor": code, "ts": iso(t), "value": v} for t, v in pairs]


# ============================================================================ envoi et compte rendu
class Report:
    def __init__(self, api: Api):
        self.api = api
        self.problems = 0

    def send(self, label: str, readings: list[dict], expect: dict | None = None) -> dict:
        total = {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": []}
        for i in range(0, len(readings), CHUNK) or [0]:
            part = readings[i:i + CHUNK]
            status, body = self.api.call("POST", "/api/v1/ingest/readings", {"readings": part}, auth="token")
            if status == 401:
                sys.exit("Erreur : jeton refusé (401 invalid_token) : inconnu, révoqué, ou d'une autre base. Créer un jeton : flowmon ingest-token create --name test")
            if status != 200:
                sys.exit(f"Erreur : {label} : réponse {status} {_code(body)}")
            for key in ("accepted", "duplicates", "updated"):
                total[key] += body[key]
            total["rejected"] += [{**r, "index": r["index"] + i} for r in body["rejected"]]
        line = (f"{label} : {len(readings)} lecture(s) -> acceptées {total['accepted']}, doublons {total['duplicates']}, "
                f"corrigées {total['updated']}, refusées {len(total['rejected'])}")
        verdict = ""
        if expect is not None:
            got = {"accepted": total["accepted"], "duplicates": total["duplicates"], "updated": total["updated"], "rejected": len(total["rejected"])}
            wrong = {k: (got[k], v) for k, v in expect.items() if got[k] != v}
            verdict = "  [OK]" if not wrong else "  [INATTENDU : " + ", ".join(f"{k} {g} au lieu de {e}" for k, (g, e) in wrong.items()) + "]"
            self.problems += bool(wrong)
        print(line + verdict)
        return total

    def manual(self, label: str, method: str, path: str, body: dict, ok=(200, 201)) -> bool:
        status, answer = self.api.call(method, path, body)
        if status in ok:
            return True
        if status == 422 and _code(answer) == "reading_exists":
            print(f"    {label} : déjà saisi (sans effet)")
            return True
        print(f"    {label} : REFUSÉ {status} {_code(answer)}")
        self.problems += 1
        return False


def run(args) -> int:
    api = Api(args.url, args.token)
    if args.ping:
        status, body = api.call("POST", "/api/v1/ingest/readings", {"readings": []}, auth="token")
        print(f"Jeton : réponse {status} {'(accepté)' if status == 200 else _code(body)}")
        return 0 if status == 200 else 1
    if not args.token:
        sys.exit("Erreur : --token fmi_... obligatoire (ou variable FLOWMON_INGEST_TOKEN). Créer un jeton : flowmon ingest-token create --name test")

    offset = parse_offset(args.utc_offset)
    tz_name = None
    if args.email:
        api.login(args.email, args.password or "")
        status, site = api.call("GET", "/api/v1/site")
        if status == 200 and isinstance(site, dict):
            tz_name = site.get("timezone")
            current = (site.get("measurements") or {}).get("current_hour")
            if current:
                offset = dt.datetime.fromisoformat(current).utcoffset() or offset
    c = Clock(dt.datetime.now(UTC), args.days, offset)
    plan = Plan(c)
    rep = Report(api)
    sign = "+" if offset >= dt.timedelta(0) else "-"
    off_txt = f"UTC{sign}{abs(offset) // HOUR:02d}:{(abs(offset) % HOUR) // MIN:02d}"
    print(f"Usine : {tz_name or 'fuseau non lu (pas de connexion)'} ; heures affichées en heure locale ({off_txt}).")
    print(f"Période : {c.show(c.T0)} -> maintenant {c.show(c.now)} ; H = {c.show(c.H)} (heure en cours, jamais calculée).\n")

    # ---- capteurs : le débit de mazout d'abord (l'estimation de la chaudière et le niveau de la citerne s'en servent)
    rep.send("S6  débit normal (debitmetre_mazout, L/h)", as_batch("debitmetre_mazout", rate_readings(c, plan, "debitmetre_mazout", 5)))

    level = []                                                       # S10 : % de la capacité toutes les 10 minutes
    lvl_end = {}
    current = plan.level_start
    for h in c.hours():
        current += -plan.q[h]["debitmetre_mazout"] + (plan.delivery if h == plan.refill_hour else 0.0)
        lvl_end[h] = current
    for t in grid_times(c, 10):
        h = floor_hour(t)
        start = plan.level_start if h == c.T0 else lvl_end[h - HOUR]
        litres = start + (lvl_end[h] - start) * ((t - h) / HOUR)
        level.append((t, round(litres / 100.0, 4)))                 # facteur 100 : % -> L
    rep.send("S10 niveau de la citerne (niv_citerne_mazout, % ; plein de 7 000 L)", as_batch("niv_citerne_mazout", level))

    rep.send("S1  index normal (cpt_compresseur_elec, kWh)", as_batch("cpt_compresseur_elec", index_readings(c, plan, "cpt_compresseur_elec", 152340.0)))
    rep.send("S2  compteur principal, muet ensuite (cpt_reseau, kWh)",
             as_batch("cpt_reseau", index_readings(c, plan, "cpt_reseau", 884120.0, until=plan.grid_stop)))
    rep.send("S2  compteur de secours (cpt_reseau_secours, impulsions de 0,1 kWh)",
             as_batch("cpt_reseau_secours", index_readings(c, plan, "cpt_reseau_secours", 3012345.0, scale=10.0, digits=0)))
    rep.send("S3  compteur de la chaudière, muet ensuite (cpt_chaudiere_elec, kWh)",
             as_batch("cpt_chaudiere_elec", index_readings(c, plan, "cpt_chaudiere_elec", 61200.0, until=plan.boiler_stop)))

    # S4 : index en litres sur 5 chiffres ; le départ est choisi pour que le compteur repasse par 0 au milieu de l'heure `wrap_hour`
    raw = index_readings(c, plan, "cpt_eau_pluie", 0.0, scale=1000.0, digits=1)
    at_wrap = next(v for t, v in raw if t == plan.wrap_hour + 30 * MIN)
    start = 100000.0 - at_wrap
    rep.send("S4  rebouclage connu (cpt_eau_pluie, litres, rollover 100000)",
             as_batch("cpt_eau_pluie", [(t, round(round(start + v, 1) % 100000.0, 1)) for t, v in raw]))

    # S5 : remise à zéro à `reset_hour` + 20 min
    reset_at = plan.reset_hour + 20 * MIN
    raw = index_readings(c, plan, "cpt_rejet_regeneration", 4321.5)
    zero = next(v for t, v in raw if t == reset_at)
    rep.send("S5  remise à zéro (cpt_rejet_regeneration, m3)",
             as_batch("cpt_rejet_regeneration", [(t, v if t < reset_at else round(v - zero, 3)) for t, v in raw]))

    # S7 : débit toutes les 2 min, rien entre +10 et +50 min dans l'heure `hole_hour`
    hole = (plan.hole_hour + 10 * MIN, plan.hole_hour + 50 * MIN)
    steam = [(t, v) for t, v in rate_readings(c, plan, "cpt_vapeur_formeuse", 2) if not hole[0] < t < hole[1]]
    rep.send("S7  débit avec un trou de 40 min (cpt_vapeur_formeuse, kg/h)", as_batch("cpt_vapeur_formeuse", steam))

    # S8 : une lecture fausse (+40 kWh) à la fin de `fix_hour`, corrigée plus bas
    pre = index_readings(c, plan, "cpt_premousseur_elec", 20480.0)
    wrong_at = plan.fix_hour + HOUR
    right = dict(pre)[wrong_at]
    rep.send("S8  index avec une lecture fausse (cpt_premousseur_elec, kWh)",
             as_batch("cpt_premousseur_elec", [(t, round(v + 40.0, 3) if t == wrong_at else v) for t, v in pre]))

    # S9 : lectures de [fin - 15 min, fin + 15 min] de `late_hour` retenues, envoyées plus bas
    late = (plan.late_hour + 45 * MIN, plan.late_hour + 75 * MIN)
    form = index_readings(c, plan, "cpt_formeuse_elec", 98760.0)
    held = [(t, v) for t, v in form if late[0] <= t <= late[1]]
    rep.send("S9  index sans les lectures de fin d'heure (cpt_formeuse_elec, kWh)",
             as_batch("cpt_formeuse_elec", [(t, v) for t, v in form if not late[0] <= t <= late[1]]))

    rep.send("S12 débit, muet ensuite sans relais (cpt_vapeur_premousseur, kg/h)",
             as_batch("cpt_vapeur_premousseur", rate_readings(c, plan, "cpt_vapeur_premousseur", 5, until=plan.steam_stop)))
    print("S11 cpt_osmoseur_elec : rien n'est envoyé (capteur jamais reçu).")

    print()
    rep.send("S8  correction de la lecture fausse (même instant, bonne valeur)", as_batch("cpt_premousseur_elec", [(wrong_at, right)]),
             expect={"accepted": 0, "duplicates": 0, "updated": 1, "rejected": 0})
    rep.send("S9  lectures en retard", as_batch("cpt_formeuse_elec", held), expect={"accepted": len(held), "duplicates": 0, "updated": 0, "rejected": 0})

    # ---- S15 : refus attendus (une lecture valide déjà connue dans le lot : le reste du lot n'est pas bloqué)
    print()
    last = index_readings(c, plan, "cpt_compresseur_elec", 152340.0)
    t_ok, v_ok = last[-1]
    bad = [
        ({"sensor": "capteur_inconnu", "ts": iso(t_ok), "value": 1.0}, "unknown_sensor"),
        ({"sensor": "cpt_eau_douce_osmoseur", "ts": iso(t_ok), "value": 1.0}, "not_ingestable"),          # capteur simulé
        ({"sensor": "niv_silo_pse_brut", "ts": iso(t_ok), "value": 50.0}, "not_ingestable"),             # capteur de niveau simulé
        ({"sensor": "cpt_compresseur_elec", "ts": iso(t_ok), "value": -5.0}, "bad_value"),               # index négatif
        ({"sensor": "cpt_compresseur_elec", "ts": iso(t_ok), "value": "12"}, "bad_value"),               # texte au lieu d'un nombre
        ({"sensor": "cpt_eau_pluie", "ts": iso(t_ok), "value": 100000.0}, "bad_value"),                  # >= valeur de rebouclage
        ({"sensor": "cpt_compresseur_elec", "ts": iso(c.now + 2 * HOUR), "value": v_ok}, "future_ts"),
        ({"sensor": "cpt_compresseur_elec", "ts": (c.now - HOUR).replace(tzinfo=None).isoformat(timespec="seconds"), "value": v_ok}, "bad_ts"),  # sans fuseau
        ({"sensor": "cpt_compresseur_elec", "ts": iso(c.now - dt.timedelta(days=500)), "value": 1.0}, "too_old"),
        ({"sensor": "cpt_compresseur_elec", "ts": iso(t_ok), "value": v_ok}, None),                     # valide et déjà connue : doublon
    ]
    got = rep.send("S15 lot avec des lectures invalides", [r for r, _ in bad], expect={"accepted": 0, "duplicates": 1, "updated": 0, "rejected": len(bad) - 1})
    reasons = {r["index"]: r["reason"] for r in got["rejected"]}
    for i, (r, expected) in enumerate(bad):
        if expected is None:
            continue
        mark = "OK" if reasons.get(i) == expected else f"INATTENDU (reçu : {reasons.get(i)})"
        rep.problems += reasons.get(i) != expected
        print(f"    {r['sensor']:<24} {str(r['ts']):<26} {str(r['value']):<10} -> {expected:<15} {mark}")
    rep.send("S15 renvoi identique des 12 dernières lectures du compresseur", as_batch("cpt_compresseur_elec", last[-12:]),
             expect={"accepted": 0, "duplicates": 12, "updated": 0, "rejected": 0})

    # ---- parties manuelles (session)
    print()
    if not args.email:
        print("S13 / S14 : sautés (sans --email / --password : pas de session pour les saisies manuelles).")
    else:
        # S14 : relevés d'index de l'eau de ville toutes les 12 h depuis le début, puis un dernier à H-4 ; consommation = 0,5 m3/h aux heures de la formeuse
        # (exactement l'estimation à débit fixe qui prend le relais après le dernier relevé)
        stamps = []
        t = c.T0
        while t < c.H - 4 * HOUR:
            stamps.append(t)
            t += 12 * HOUR
        stamps.append(c.H - 4 * HOUR)
        index, h, ok = 18250.0, c.T0, 0
        for ts in stamps:
            while h < ts:
                index += 0.5 if c.moulding(h) else 0.0
                h += HOUR
            ok += rep.manual(f"relevé {c.show(ts)}", "POST", "/api/v1/sources/rel_eau_ville_index/readings", {"ts": iso(ts), "index_value": round(index, 3)})
        print(f"S14 relevés d'index (rel_eau_ville_index) : {ok}/{len(stamps)} enregistrés, dernier le {c.show(stamps[-1])}")
        # S13 : quantité expédiée par jour local, pour les jours entièrement dans la période et terminés
        today = c.local(c.now).date()
        day, ok, n, entered = c.local(c.T0).date(), 0, 0, []
        while day < today:
            midnight_utc = dt.datetime.combine(day, dt.time(0), tzinfo=UTC) - offset
            if midnight_utc >= c.T0:
                qty = {6: 1300.0, 7: 0.0}.get(day.isoweekday(), 2700.0)
                n += 1
                if rep.manual(f"jour {day}", "PUT", f"/api/v1/sources/saisie_expedition_jour/days/{day.isoformat()}", {"quantity": qty}):
                    ok += 1
                    entered.append(f"{day.strftime('%d/%m')} = {qty:g} kg")
            day += dt.timedelta(days=1)
        print(f"S13 quantités par jour (saisie_expedition_jour) : {ok}/{n} enregistrées : {', '.join(entered) or 'aucune'}")

    # ---- repères pour la batterie de tests
    print("\nRepères (heure locale de l'usine) :")
    marks = [
        ("S1  heure au-dessus du max 37 kWh (41,5 kWh)", plan.max_hour),
        ("S2  cpt_reseau muet à partir de l'heure", plan.grid_stop),
        ("S3  cpt_chaudiere_elec muet à partir de l'heure", plan.boiler_stop),
        ("S4  rebouclage du compteur d'eau de pluie dans l'heure", plan.wrap_hour),
        ("S5  remise à zéro du compteur de rejet dans l'heure", plan.reset_hour),
        ("S7  heure sans valeur (trou de 40 min)", plan.hole_hour),
        ("S8  heures de la lecture corrigée", plan.fix_hour),
        ("S9  heures complétées par les lectures en retard", plan.late_hour),
        ("S10 heure du plein de la citerne", plan.refill_hour),
        ("S12 cpt_vapeur_premousseur muet à partir de l'heure", plan.steam_stop),
    ]
    for label, t in marks:
        extra = f" et {c.show(t + HOUR)[-5:]}" if label.startswith(("S8", "S9")) else ""
        print(f"  {label:<56} {c.show(t)}{extra}")
    low = min((v, h) for h, v in lvl_end.items() if h < plan.refill_hour)
    print(f"  S10 niveau le plus bas avant le plein : {low[0]:.0f} L ({low[0] / CAPACITY_L:.0%}) ; après le plein : {lvl_end[plan.refill_hour]:.0f} L")
    print("\nÉtape suivante : `flowmon evaluate` (bascules et alertes tout de suite), puis la batterie de tests de SCENARIOS.md.")
    if rep.problems:
        print(f"\nATTENTION : {rep.problems} réponse(s) inattendue(s) ci-dessus.")
        return 1
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Kit de test flowmon : envoie des lectures réelles fabriquées (voir tools/test_kit/SCENARIOS.md).")
    p.add_argument("--url", default="http://127.0.0.1:8000", help="adresse de l'API (défaut : http://127.0.0.1:8000)")
    p.add_argument("--token", default=os.environ.get("FLOWMON_INGEST_TOKEN"), help="jeton d'ingestion fmi_... (ou variable FLOWMON_INGEST_TOKEN)")
    p.add_argument("--days", type=int, default=3, help="jours de lectures avant maintenant (2 à 14, défaut 3)")
    p.add_argument("--email", help="compte admin ou responsable : saisies manuelles (S13, S14) et fuseau de l'usine")
    p.add_argument("--password", help="mot de passe du compte")
    p.add_argument("--utc-offset", default="+01:00", help="décalage de l'heure locale de l'usine si pas de connexion (défaut +01:00)")
    p.add_argument("--ping", action="store_true", help="teste seulement le jeton (lot vide) : 200 accepté, 401 refusé")
    args = p.parse_args(argv)
    if not 2 <= args.days <= 14:
        p.error("--days : entre 2 et 14")
    if args.email and not args.password:
        p.error("--password est obligatoire avec --email")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
