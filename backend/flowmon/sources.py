"""Sources de valeur d'un flux : capteurs, estimations, relevés manuels, valeur de référence, bascule automatique.

Contrat : NOTES_H.md (§2 valeur de référence, §3 signatures, §4 méthodes d'estimation, §5 fichier d'usine).

Un flux AVEC sources : chaque source écrit SA série dans `flow_source_value` ; la valeur de RÉFÉRENCE de chaque heure
(première source utilisable par ordre de priorité) est écrite dans `measurement` avec son `source_id`. Un flux SANS source
n'est pas concerné. Une ligne de `measurement` sans `source_id` (mesure directe, d'avant) n'est jamais écrasée ni supprimée.

Ce module ne dépend ni de la simulation ni de l'API. Les fonctions travaillent avec n'importe quelle connexion psycopg
(lignes-tuples ou dictionnaires), sont IDEMPOTENTES (rejouables sur la même fenêtre) et ouvrent leur propre transaction
(un point de sauvegarde si l'appelant en a déjà une) : tout ou rien.

1. ESTIMATIONS (`refresh_estimates`) : cinq méthodes (voir `_estimate_values`) qui lisent la valeur de référence d'AUTRES flux
   (`measurement`) et, pour `stock_balance`, le niveau relevé d'un stock (`storage_reading`). Sans entrée nécessaire, pas de ligne (jamais 0 inventé). La série d'une estimation est une fonction pure des
   paramètres, de la validité de la source et des entrées : les lignes `computed` de la fenêtre qui ne sont plus produites sont retirées.
2. SAISIES MANUELLES (`refresh_manual`) : la consommation entre deux relevés d'index est répartie sur les heures de l'intervalle, ou (`entry: day`)
   la quantité saisie pour un jour local est répartie sur les heures de ce jour.
3. RÉFÉRENCE (`resolve`) : voir `_resolve_flow`. Quand une source est ajoutée, retirée ou réordonnée, rejouer la fenêtre réécrit
   l'historique de référence avec les sources du moment (un statut `retired` ne fournit plus jamais de valeur, même passée :
   pour terminer une source en gardant l'historique, lui donner `valid_to`).
4. ORDRE : les flux sont traités dans l'ordre des dépendances (tri topologique : une estimation `flow_ratio` / `nominal_power` / `stock_balance` lit
   un AUTRE flux, qui doit être résolu avant). `refresh_all` est le point d'entrée (simulateur, API) : pour chaque flux, estimations
   puis référence, flux par flux.
5. VALIDATION (`value_sources_config_errors`) : les règles de la section `sources:` du fichier d'usine. L'API peut l'appeler avec un
   dictionnaire minimal `{"flows": [{"code": ..., "mode": ..., "sources": [...]}, ...]}` (sources non normalisées acceptées).
"""
from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import heapq
import math
from collections import defaultdict
from typing import NamedTuple
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb

from .config import (ALL_DAYS, DEFAULT_DRIFT_TOLERANCE_PCT, DEFAULT_STALE_AFTER_HOURS, ESTIMATE_METHODS, SENSOR_PROTOCOLS, SENSOR_STATUSES,
                     SENSOR_STATUS_ALIASES, SOURCE_CODE_RE, SOURCE_KINDS, SOURCE_STATUSES, _check_i18n, as_date)

HOUR = dt.timedelta(hours=1)
UTC = dt.timezone.utc
EPSILON = 1e-6                                   # secondes : tolérance pour juger qu'une heure est entièrement couverte
DRIFT_WINDOW_HOURS = 24                          # fenêtre glissante de la détection de dérive (NOTES_H.md §11.1)
DRIFT_MIN_COMMON_HOURS = 6                       # en dessous, pas de verdict


class SourceError(Exception):
    """Opération refusée (source inconnue, source qui n'est pas manuelle)."""


# ============================================================================ accès base
def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _tuples(conn, sql, params=None) -> list[tuple]:
    """Comme `_q`, en tuples (plus rapide : pour les lectures de milliers de lignes)."""
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _one(conn, sql, params=None) -> dict | None:
    rows = _q(conn, sql, params)
    return rows[0] if rows else None


def _x(conn, sql, params=None) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


# ============================================================================ temps
def _aware(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _utc(value):
    """Instant lu en base -> datetime UTC. OBLIGATOIRE avant d'en faire une clé de dictionnaire ou de soustraire deux instants : psycopg les rend
    dans le fuseau de la session, et Python ignore alors le décalage de deux datetimes de même fuseau (l'heure répétée au changement d'heure
    d'automne se confond avec la première, et une différence traverse le changement d'heure comme si de rien n'était)."""
    return None if value is None else value.astimezone(UTC)


def _floor_hour(ts: dt.datetime) -> dt.datetime:
    return _aware(ts).replace(minute=0, second=0, microsecond=0)


def _hours(start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    """Débuts d'heure UTC de [start, end[ (start ramené à l'heure pleine)."""
    first, stop = _floor_hour(start), _aware(end)
    out = []
    while first < stop:
        out.append(first)
        first += HOUR
    return out


class _Hour(NamedTuple):
    """Une heure UTC vue depuis le fuseau du site : jour ISO (1 = lundi), heure locale (fraction), heure entière, date locale, week-end."""
    ts: dt.datetime
    dow: int
    hour: float
    hour_int: int
    date: dt.date
    weekend: bool


def _hour_table(hours: list[dt.datetime], tz) -> list[_Hour]:
    table = []
    for ts in hours:
        local = ts.astimezone(tz)
        dow = local.isoweekday()
        table.append(_Hour(ts, dow, local.hour + local.minute / 60.0, local.hour, local.date(), dow >= 6))
    return table


def _local_hour_int(ts: dt.datetime, tz) -> int:
    return ts.astimezone(tz).hour


# Délai fixe (décision du 23/12/2026) : assez pour un compteur qui parle plusieurs fois par heure, sans retarder longtemps les dernières heures.
ESTIMATE_GRACE_HOURS = 1


# ============================================================================ sources en mémoire
@dataclasses.dataclass
class _Source:
    id: int
    code: str
    flow_id: int
    kind: str
    method: str | None
    params: dict
    priority: int
    status: str
    valid_from: dt.datetime | None
    valid_to: dt.datetime | None
    stale: int
    protocol: str | None                         # protocole du capteur (kind sensor) : 'simulated' -> origin 'simulated'
    drift_tol: float | None = None               # écart toléré (%) pour la dérive : None = défaut (15), 0 = contrôle désactivé

    @property
    def drift_tolerance(self) -> float:
        return DEFAULT_DRIFT_TOLERANCE_PCT if self.drift_tol is None else self.drift_tol

    def valid_at(self, ts) -> bool:
        return (self.valid_from is None or self.valid_from <= ts) and (self.valid_to is None or ts < self.valid_to)

    @property
    def origin(self) -> str:
        """`origin` de la ligne de référence (measurement) écrite depuis cette source."""
        if self.kind == "estimate":
            return "computed"
        if self.kind == "manual":
            return "manual"
        return "simulated" if self.protocol == "simulated" else "sensor"

    def origin_of(self, value_origin: str | None) -> str:
        """`origin` de la ligne de référence écrite depuis UNE valeur de cette source. Pour un capteur, c'est l'origine de la valeur qui compte,
        pas le protocole du moment : une valeur tirée de lectures réelles (`sensor`) ne devient jamais « simulée » quand le capteur repasse
        au protocole `simulated` (et une valeur simulée ne devient pas réelle quand il passe à un vrai protocole)."""
        if self.kind == "sensor" and value_origin in ("sensor", "simulated"):
            return value_origin
        return self.origin

    @property
    def watched(self) -> bool:
        """Source dont l'absence de valeur déclenche une bascule (et un événement) : capteur ou manuelle."""
        return self.kind != "estimate"

    @property
    def linked(self) -> bool:
        """Estimation tirée d'un autre flux ou du niveau d'un stock : son capteur peut être en retard, elle a donc un délai avant bascule (`ESTIMATE_GRACE_HOURS`)."""
        return self.kind == "estimate" and (self.method in ("flow_ratio", "stock_balance")
                                            or (self.method == "nominal_power" and bool((self.params or {}).get("running_flow"))))

    @property
    def grace(self) -> dt.timedelta:
        """Attente après la fin d'une heure sans valeur avant de passer à la source suivante."""
        return dt.timedelta(hours=self.stale if self.watched else ESTIMATE_GRACE_HOURS)


class _StockFlow(NamedTuple):
    """Flux actif, vu d'un stock : ses deux bouts, sa ressource, et s'il est la livraison déduite d'un stock livré (`storage.refill_flow_id`)."""
    id: int
    code: str
    source: str
    target: str
    resource: str
    delivery: bool


def _balance_terms(source: _Source, flows: dict[int, _StockFlow]):
    """Bilan de stock d'une estimation `stock_balance` : (ressource, signe, entrées, sorties) ; None si le flux ne touche pas le stock.

    signe = +1 : le flux estimé ENTRE dans le stock ; -1 : il en SORT. entrées / sorties : les AUTRES flux actifs du stock (même ressource), sans
    ceux que `ignore` déclare nuls."""
    p, own = source.params or {}, flows.get(source.flow_id)
    stock = p.get("stock")
    if own is None or stock not in (own.source, own.target):
        return None
    ignored = set(p.get("ignore") or [])
    others = [f for f in flows.values() if f.id != own.id and f.resource == own.resource and f.code not in ignored]
    return (own.resource, 1 if own.target == stock else -1, [f for f in others if f.target == stock], [f for f in others if f.source == stock])


def _flow_dependencies(source: _Source, flow_ids: dict[str, int], flows: dict[int, _StockFlow]) -> set[int]:
    """Flux (autres que le sien) dont la valeur de référence alimente cette estimation."""
    if source.kind != "estimate":
        return set()
    if source.method == "stock_balance":
        terms = _balance_terms(source, flows)
        return {f.id for f in terms[2] + terms[3]} if terms else set()
    key = {"flow_ratio": "flow", "nominal_power": "running_flow"}.get(source.method)
    fid = flow_ids.get((source.params or {}).get(key)) if key else None
    return {fid} if fid is not None and fid != source.flow_id else set()


class _Context:
    """Tout ce qu'il faut savoir des sources avant de calculer : fuseau du site, sources non retirées par flux, ordre de résolution."""

    def __init__(self, conn):
        site = _one(conn, "SELECT timezone FROM site")
        self.tz = ZoneInfo(site["timezone"]) if site else UTC
        flows = _q(conn, """SELECT f.flow_id, f.code, f.active, f.from_entity, f.to_entity, f.resource_code,
                                   f.measurement_mode = 'computed' AND COALESCE(z.boundary = 'in', FALSE) AS delivery
                            FROM flow f JOIN entity e ON e.code = f.from_entity LEFT JOIN zone z ON z.code = e.zone_code""")
        self.stock_flows = {f["flow_id"]: _StockFlow(f["flow_id"], f["code"], f["from_entity"], f["to_entity"], f["resource_code"], f["delivery"])
                            for f in flows if f["active"]}
        self.flow_ids = {f["code"]: f["flow_id"] for f in flows}
        self.flow_codes = {f["flow_id"]: f["code"] for f in flows}
        active = {f["flow_id"] for f in flows if f["active"]}
        rows = _q(conn, """SELECT s.source_id, s.code, s.flow_id, s.kind, s.method, s.params, s.priority, s.status, s.valid_from,
                                  s.valid_to, s.stale_after_hours, sn.protocol, s.drift_tolerance_pct
                           FROM flow_source s LEFT JOIN sensor sn ON sn.sensor_id = s.sensor_id""")
        self.by_flow: dict[int, list[_Source]] = defaultdict(list)       # sources non retirées des flux actifs, par priorité
        for r in rows:
            if r["status"] == "retired" or r["flow_id"] not in active:
                continue
            self.by_flow[r["flow_id"]].append(_Source(r["source_id"], r["code"], r["flow_id"], r["kind"], r["method"], r["params"] or {},
                                                      r["priority"], r["status"], _utc(r["valid_from"]), _utc(r["valid_to"]), r["stale_after_hours"],
                                                      r["protocol"], None if r["drift_tolerance_pct"] is None else float(r["drift_tolerance_pct"])))
        for srcs in self.by_flow.values():
            srcs.sort(key=lambda s: (s.priority, s.id))
        self.deps = {fid: set().union(*(_flow_dependencies(s, self.flow_ids, self.stock_flows) for s in srcs)) & set(self.by_flow)
                     for fid, srcs in self.by_flow.items()}
        self.order = self._topological()

    def _topological(self) -> list[int]:
        """Flux ayant des sources, dépendances d'abord (à égalité : identifiant de flux croissant). Un cycle (que la validation
        interdit) ne bloque pas : les flux restants sont ajoutés à la fin."""
        waiting = {fid: set(d) for fid, d in self.deps.items()}
        ready = [fid for fid, d in waiting.items() if not d]
        heapq.heapify(ready)
        order = []
        while ready:
            fid = heapq.heappop(ready)
            order.append(fid)
            for other, d in waiting.items():
                if fid in d:
                    d.discard(fid)
                    if not d:
                        heapq.heappush(ready, other)
        return order + sorted(set(waiting) - set(order))

    def select(self, flow_codes, with_dependents: bool = False) -> list[int]:
        """Identifiants des flux à traiter, dans l'ordre de résolution (None = tous ceux qui ont des sources)."""
        if flow_codes is None:
            return list(self.order)
        wanted = {self.flow_ids[c] for c in flow_codes if c in self.flow_ids}
        if with_dependents:                                      # les flux dont une estimation lit (même de loin) un flux demandé
            grew = True
            while grew:
                grew = False
                for fid, d in self.deps.items():
                    if fid not in wanted and d & wanted:
                        wanted.add(fid)
                        grew = True
        return [fid for fid in self.order if fid in wanted]

    def balances(self, flow_ids) -> dict[int, int]:
        """Parmi `flow_ids`, les flux portant une estimation `stock_balance` active -> sa fenêtre en heures (la plus longue)."""
        out: dict[int, int] = {}
        for fid in flow_ids:
            for s in self.by_flow.get(fid, []):
                if s.method == "stock_balance" and s.status == "active" and not estimate_params_errors(s.method, s.params):
                    out[fid] = max(out.get(fid, 0), int(s.params["window_hours"]))
        return out

    def balance_flows_of(self, stocks) -> list[str]:
        """Codes des flux dont une estimation `stock_balance` active lit le niveau d'un de ces stocks {(équipement, ressource)}."""
        return sorted({self.flow_codes[s.flow_id] for srcs in self.by_flow.values() for s in srcs
                       if s.method == "stock_balance" and s.status == "active" and s.flow_id in self.stock_flows
                       and ((s.params or {}).get("stock"), self.stock_flows[s.flow_id].resource) in stocks})


# ============================================================================ écriture des séries
# Les séries sont envoyées au serveur sous forme de tableaux écrits en texte (`{1,2,3}`), avec des heures données par leur rang depuis une base :
# l'adaptation de listes de datetimes par psycopg est ce qui coûte le plus cher sur une fenêtre de 90 jours. Seules les lignes qui changent sont écrites.
def _array(values) -> str:
    return "{" + ",".join(map(str, values)) + "}"


def _rank(ts: dt.datetime, base: dt.datetime) -> int:
    return (ts - base) // HOUR


def _store_values(conn, source_id: int, rows: dict, origin: str, quality: int, ws=None, we=None) -> None:
    """Écrit la série `rows` {ts: quantité} d'une source (origin / qualité donnés) et retire, dans [ws, we[ (ou partout), les lignes
    de même origine et qualité qui ne sont plus produites. Les lignes d'une autre origine ou qualité (valeur d'un capteur, saisie directe)
    ne sont jamais touchées. Seules les lignes nouvelles ou modifiées sont écrites."""
    existing = {_utc(ts): quantity for ts, quantity in _tuples(
        conn, """SELECT ts, quantity FROM flow_source_value WHERE source_id = %(sid)s AND origin = %(o)s AND quality = %(ql)s
                 AND (%(ws)s::timestamptz IS NULL OR ts >= %(ws)s) AND (%(we)s::timestamptz IS NULL OR ts < %(we)s)""",
        {"sid": source_id, "o": origin, "ql": quality, "ws": ws, "we": we})}
    stale = [ts for ts in existing if ts not in rows]
    if stale:
        _x(conn, "DELETE FROM flow_source_value WHERE source_id = %s AND origin = %s AND quality = %s AND ts = ANY(%s::timestamptz[])",
           (source_id, origin, quality, stale))
    changed = sorted(ts for ts, q in rows.items() if existing.get(ts) != q)
    if changed:
        base = changed[0]
        _x(conn, """INSERT INTO flow_source_value AS v (source_id, ts, quantity, quality, origin)
                    SELECT %(sid)s, %(base)s + i * interval '1 hour', q, %(ql)s, %(o)s FROM unnest(%(i)s::int[], %(q)s::float8[]) AS u(i, q)
                    ON CONFLICT (source_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity
                    WHERE v.origin = EXCLUDED.origin AND v.quality = EXCLUDED.quality AND v.quantity IS DISTINCT FROM EXCLUDED.quantity""",
           {"sid": source_id, "o": origin, "ql": quality, "base": base,
            "i": _array(_rank(ts, base) for ts in changed), "q": _array(repr(rows[ts]) for ts in changed)})


# ============================================================================ paramètres (règles communes à la validation et au calcul)
def _num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _weights_errors(params: dict) -> list[str]:
    """`weekday` et `weekend` : 24 poids >= 0 (un par heure locale) ; au moins l'un des deux profils a une somme > 0."""
    errors, sums = [], []
    for key in ("weekday", "weekend"):
        weights = params.get(key)
        if weights is None:
            errors.append(f"`{key}` manquant (24 poids >= 0, un par heure locale de 0 h à 23 h)")
        elif not isinstance(weights, list) or len(weights) != 24:
            errors.append(f"`{key}` doit contenir exactement 24 poids (un par heure locale de 0 h à 23 h)")
        elif not all(_num(w) and w >= 0 for w in weights):
            errors.append(f"`{key}` : les 24 poids doivent être des nombres >= 0")
        else:
            sums.append(sum(weights))
    if not errors and not any(s > 0 for s in sums):
        errors.append("`weekday` et `weekend` ont tous les poids à 0 : au moins un des deux profils doit avoir une somme > 0")
    return errors


def _schedule_errors(schedule) -> list[str]:
    if not isinstance(schedule, list) or not schedule:
        return ["`schedule` doit être une liste non vide de plages {days, from, to}"]
    errors = []
    for i, r in enumerate(schedule, start=1):
        where = f"`schedule`, plage {i}"
        if not isinstance(r, dict):
            errors.append(f"{where} : doit être un dictionnaire {{days, from, to}}")
            continue
        extra = sorted(set(r) - {"days", "from", "to"})
        if extra:
            errors.append(f"{where} : clés inconnues {', '.join(extra)}")
        days = r.get("days", ALL_DAYS)
        if not isinstance(days, list) or not days or not all(_int(d) and 1 <= d <= 7 for d in days):
            errors.append(f"{where} : `days` doit contenir des jours ISO de 1 (lundi) à 7 (dimanche)")
        a, b = r.get("from"), r.get("to")
        if not (_num(a) and _num(b) and 0 <= a < b <= 24):
            errors.append(f"{where} : `from` et `to` doivent être des heures locales avec 0 <= from < to <= 24 "
                          "(une plage qui passe minuit s'écrit en deux plages)")
    return errors


_ESTIMATE_KEYS = {
    "fixed_rate": {"quantity_per_hour", "schedule"},
    "flow_ratio": {"flow", "ratio", "offset_per_hour"},
    "nominal_power": {"power_per_hour", "running_flow", "running_threshold", "load", "idle_per_hour"},
    "hourly_profile": {"weekday", "weekend", "total_per_day", "anchor"},
    "stock_balance": {"stock", "window_hours", "ignore", "min_change"},
}
MAX_BALANCE_WINDOW = 168                          # une semaine : au-delà, la moyenne ne dit plus rien de l'heure affichée
_MANUAL_KEYS = {"entry", "distribute", "weekday", "weekend"}
MANUAL_ENTRIES = ("index", "day")                 # saisie : index cumulé d'un compteur (défaut) ou quantité par jour local


def estimate_params_errors(method: str, params) -> list[str]:
    """Erreurs de forme des paramètres d'une estimation (sans vérifier les autres flux ni la source ancre : voir la validation du fichier)."""
    if not isinstance(params, dict):
        return ["`params` doit être un dictionnaire"]
    if method not in _ESTIMATE_KEYS:
        return []
    errors = []
    extra = sorted(set(params) - _ESTIMATE_KEYS[method])
    if extra:
        errors.append(f"paramètres inconnus pour la méthode {method} : {', '.join(extra)}")
    given = {k: v for k, v in params.items() if v is not None}

    def need(key, check, text):
        if key not in given:
            errors.append(f"`{key}` manquant ({text})")
        elif not check(given[key]):
            errors.append(f"`{key}` invalide ({text})")

    def optional(key, check, text):
        if key in given and not check(given[key]):
            errors.append(f"`{key}` invalide ({text})")

    non_negative = lambda v: _num(v) and v >= 0
    text_code = lambda v: isinstance(v, str) and bool(v)
    if method == "fixed_rate":
        need("quantity_per_hour", non_negative, "nombre >= 0 : quantité par heure")
        if "schedule" in given:
            errors += _schedule_errors(given["schedule"])
    elif method == "flow_ratio":
        need("flow", text_code, "code d'un autre flux")
        need("ratio", non_negative, "nombre >= 0")
        optional("offset_per_hour", _num, "nombre")
    elif method == "nominal_power":
        need("power_per_hour", non_negative, "nombre >= 0 : débit à pleine charge par heure")
        need("running_flow", text_code, "code d'un autre flux")
        optional("running_threshold", non_negative, "nombre >= 0")
        optional("load", lambda v: _num(v) and 0 <= v <= 1, "nombre de 0 à 1")
        optional("idle_per_hour", non_negative, "nombre >= 0")
    elif method == "hourly_profile":
        errors += _weights_errors(given)
        if ("total_per_day" in given) == ("anchor" in given):
            errors.append("il faut `total_per_day` OU `anchor` (code d'une source manuelle du même flux), un seul des deux")
        else:
            optional("total_per_day", non_negative, "nombre >= 0 : quantité par jour local")
            optional("anchor", text_code, "code d'une source manuelle du même flux")
    elif method == "stock_balance":
        need("stock", text_code, "code du stock dont le niveau est mesuré : un des deux bouts du flux")
        need("window_hours", lambda v: _int(v) and 1 <= v <= MAX_BALANCE_WINDOW, f"nombre entier d'heures de 1 à {MAX_BALANCE_WINDOW}")
        optional("ignore", lambda v: isinstance(v, list) and all(text_code(c) for c in v), "liste de codes de flux du stock supposés nuls")
        optional("min_change", non_negative, "nombre >= 0 : variation de niveau négligée, dans l'unité de la ressource")
    return errors


def is_day_entry(params) -> bool:
    """Vrai pour une source manuelle dont la saisie est une quantité par jour (`params.entry: day`) ; sinon (défaut) des relevés d'index."""
    return isinstance(params, dict) and params.get("entry") == "day"


def manual_params_errors(params) -> list[str]:
    """Erreurs de forme des paramètres d'une source manuelle (`entry`: index | day ; `distribute`: flat | profile, avec `weekday` / `weekend` pour profile)."""
    if params is None:
        return []
    if not isinstance(params, dict):
        return ["`params` doit être un dictionnaire"]
    errors = []
    extra = sorted(set(params) - _MANUAL_KEYS)
    if extra:
        errors.append(f"paramètres inconnus pour une source manuelle : {', '.join(extra)}")
    if params.get("entry") is not None and params["entry"] not in MANUAL_ENTRIES:
        errors.append("`entry` doit valoir 'index' (relevés d'index cumulés) ou 'day' (quantité par jour)")
    distribute = params.get("distribute") or "flat"
    if distribute not in ("flat", "profile"):
        errors.append("`distribute` doit valoir 'flat' ou 'profile'")
    elif distribute == "profile":
        errors += _weights_errors({k: v for k, v in params.items() if v is not None})
    return errors


# ============================================================================ validation du fichier d'usine
def drift_tolerance_valid(value) -> bool:
    """Écart toléré d'une source (%) : 0 = contrôle de dérive désactivé, sinon un nombre de 1 à 100 (NOTES_H.md §11.1). Pas de booléen."""
    return _num(value) and (value == 0 or 1 <= value <= 100)


def value_sources_config_errors(cfg) -> list[str]:
    """Erreurs de la section `sources:` des flux d'un fichier d'usine (liste vide = valide).

    Vérifie : liste de dictionnaires, `code` obligatoire et unique dans toute l'usine (et différent des capteurs `sensor:`),
    `kind`, `name`, `priority` (entier >= 1), `status`, `valid_from` / `valid_to` (dates ISO, la seconde après la première),
    `stale_after_hours` (entier >= 1), `drift_tolerance_pct` (0 ou de 1 à 100), capteur (`protocol`, `model`, `connection`), estimation (`method` et paramètres de la méthode,
    flux référencés existants et différents du flux, source ancre manuelle du même flux), manuel (`params`), flux `mode: computed`
    (pas de sources) et cycles de dépendance entre flux.
    """
    errors: list[str] = []
    flows = [f for f in (cfg.get("flows") or []) if isinstance(f, dict)]
    flow_codes = {f["code"] for f in flows if isinstance(f.get("code"), str) and f["code"]}
    sensor_codes = {f["sensor"]["code"]: f.get("code") for f in flows
                    if isinstance(f.get("sensor"), dict) and f["sensor"].get("code")}
    seen: dict[str, str] = {}                                    # code de source -> flux
    edges: dict[str, set[str]] = defaultdict(set)                # flux -> flux dont une de ses estimations dépend
    for f in flows:
        if "sources" not in f or f["sources"] is None:
            continue
        fcode = f.get("code")
        sources = f["sources"]
        if not isinstance(sources, list):
            errors.append(f"flux '{fcode}' : `sources` doit être une liste")
            continue
        if sources and f.get("mode") == "computed":
            errors.append(f"flux '{fcode}' : un flux `mode: computed` (déduit d'un bilan) ne peut pas avoir de `sources`")
        manual_codes = {s.get("code") for s in sources if isinstance(s, dict) and s.get("kind") == "manual" and not is_day_entry(s.get("params"))}
        for i, s in enumerate(sources, start=1):
            if not isinstance(s, dict):
                errors.append(f"flux '{fcode}', source n°{i} : doit être un dictionnaire")
                continue
            code = s.get("code")
            where = f"flux '{fcode}', source '{code}'" if code else f"flux '{fcode}', source n°{i}"
            if not code or not isinstance(code, str):
                errors.append(f"{where} : `code` manquant")
            elif not SOURCE_CODE_RE.match(code):
                errors.append(f"{where} : code invalide (lettres, chiffres, '_', '-' et '.' seulement, sans espace)")
            elif code in seen:
                errors.append(f"source '{code}' en double (flux '{seen[code]}' et flux '{fcode}') : le code est unique dans toute l'usine")
            elif code in sensor_codes:
                errors.append(f"{where} : ce code est déjà celui du capteur du flux '{sensor_codes[code]}'")
            if isinstance(code, str) and code and code not in seen:
                seen[code] = fcode
            _check_i18n(s.get("name"), where, "name", errors, required=False)
            kind = s.get("kind")
            if kind not in SOURCE_KINDS:
                errors.append(f"{where} : kind '{kind}' invalide (attendu : {', '.join(SOURCE_KINDS)})")
            priority = s.get("priority")
            if priority is not None and not (_int(priority) and priority >= 1):
                errors.append(f"{where} : `priority` doit être un entier >= 1 (plus petit = prioritaire)")
            stale = s.get("stale_after_hours")
            if stale is not None and not (_int(stale) and stale >= 1):
                errors.append(f"{where} : `stale_after_hours` doit être un entier >= 1 (heures d'attente avant de basculer)")
            if s.get("drift_tolerance_pct") is not None and not drift_tolerance_valid(s["drift_tolerance_pct"]):
                errors.append(f"{where} : `drift_tolerance_pct` doit valoir 0 (pas de contrôle) ou un nombre de 1 à 100 (écart toléré en %)")
            status = s.get("status")
            if status is not None:
                if kind == "sensor":
                    if SENSOR_STATUS_ALIASES.get(status, status) not in SENSOR_STATUSES:
                        errors.append(f"{where} : statut '{status}' invalide pour un capteur "
                                      f"(statut du matériel : {', '.join(sorted(SENSOR_STATUSES))})")
                elif status not in SOURCE_STATUSES:
                    errors.append(f"{where} : statut '{status}' invalide (attendu : {', '.join(sorted(SOURCE_STATUSES))})")
            valid_from = as_date(s.get("valid_from")) if s.get("valid_from") is not None else None
            valid_to = as_date(s.get("valid_to")) if s.get("valid_to") is not None else None
            if s.get("valid_from") is not None and valid_from is None:
                errors.append(f"{where} : `valid_from` invalide (AAAA-MM-JJ)")
            if s.get("valid_to") is not None and valid_to is None:
                errors.append(f"{where} : `valid_to` invalide (AAAA-MM-JJ)")
            if valid_from and valid_to and valid_to <= valid_from:
                errors.append(f"{where} : `valid_to` doit être postérieure à `valid_from`")
            if kind != "estimate" and s.get("method") is not None:
                errors.append(f"{where} : `method` n'a de sens que pour une estimation")
            if kind == "sensor":
                if s.get("protocol") not in SENSOR_PROTOCOLS:
                    errors.append(f"{where} : protocole '{s.get('protocol')}' invalide (attendu : {', '.join(sorted(SENSOR_PROTOCOLS))})")
                if s.get("model") is not None and not isinstance(s["model"], str):
                    errors.append(f"{where} : `model` doit être un texte")
                if s.get("connection") is not None and not isinstance(s["connection"], dict):
                    errors.append(f"{where} : `connection` doit être un dictionnaire")
            elif kind == "estimate":
                _estimate_errors(s, f, where, flow_codes, manual_codes, errors, edges, flows)
            elif kind == "manual":
                errors += [f"{where} : {e}" for e in manual_params_errors(s.get("params"))]
    errors += _cycle_errors(edges)
    return errors


def _estimate_errors(s, flow, where, flow_codes, manual_codes, errors, edges, flows=()) -> None:
    method = s.get("method")
    if method not in ESTIMATE_METHODS:
        errors.append(f"{where} : méthode '{method}' invalide (attendu : {', '.join(ESTIMATE_METHODS)})")
        return
    params = s.get("params") if s.get("params") is not None else {}
    shape = estimate_params_errors(method, params)
    errors += [f"{where} : {e}" for e in shape]
    if not isinstance(params, dict):
        return
    own = flow.get("code")
    key = {"flow_ratio": "flow", "nominal_power": "running_flow"}.get(method)
    if key and isinstance(params.get(key), str) and params[key]:
        target = params[key]
        if target not in flow_codes:
            errors.append(f"{where} : `{key}` : flux inconnu '{target}'")
        elif target == own:
            errors.append(f"{where} : `{key}` : l'estimation dépend de son propre flux (cycle) : il faut un AUTRE flux")
        elif s.get("status") != "retired" and own:
            edges[own].add(target)
    anchor = params.get("anchor")
    if method == "hourly_profile" and isinstance(anchor, str) and anchor and anchor not in manual_codes:
        errors.append(f"{where} : `anchor` : '{anchor}' n'est pas une source manuelle à relevés d'index (kind: manual, sans `entry: day`) du même flux")
    if method == "stock_balance" and not shape:
        _balance_errors(s, flow, where, flows, errors, edges)


def _balance_errors(s, flow, where, flows, errors, edges) -> None:
    """Bilan de stock : `stock` est un bout du flux et reçoit bien cette ressource en `storage` ; `ignore` ne nomme que d'autres flux de ce stock ;
    l'estimation dépend de tous les flux du stock qu'elle n'ignore pas (cycles)."""
    stock, own, resource = s["params"]["stock"], flow.get("code"), flow.get("resource")
    if stock not in (flow.get("from"), flow.get("to")):
        errors.append(f"{where} : `stock` : '{stock}' n'est ni l'origine ni la destination de ce flux")
        return
    if not any(f.get("to") == stock and f.get("resource") == resource and f.get("usage") == "storage" for f in flows):
        errors.append(f"{where} : `stock` : '{stock}' n'est pas un stock de '{resource}' (aucun flux `usage: storage` de cette ressource n'y entre)")
        return
    others = {f["code"] for f in flows if f.get("code") and f["code"] != own and f.get("resource") == resource and stock in (f.get("from"), f.get("to"))}
    ignored = set(s["params"].get("ignore") or [])
    for code in sorted(ignored - others):
        errors.append(f"{where} : `ignore` : '{code}' n'est pas un autre flux du stock '{stock}' pour cette ressource")
    if s.get("status") != "retired" and own:
        edges[own] |= others - ignored


def _cycle_errors(edges: dict[str, set[str]]) -> list[str]:
    """Un message par cycle de dépendances entre flux (a lit b, b lit a...)."""
    errors, state = [], {}                                       # state : 1 = en cours, 2 = fini

    def visit(node, path):
        state[node] = 1
        for nxt in sorted(edges.get(node, ())):
            if state.get(nxt) == 1:
                cycle = path[path.index(nxt):] + [nxt]
                errors.append("cycle de dépendances entre flux : " + " -> ".join(f"'{c}'" for c in cycle)
                              + " (une estimation ne peut pas lire, même de loin, un flux qui dépend d'elle)")
            elif nxt not in state:
                visit(nxt, path + [nxt])
        state[node] = 2

    for node in sorted(edges):
        if node not in state:
            visit(node, [node])
    return errors


# ============================================================================ estimations
def _reference_of(conn, flow_id: int, ws, we) -> dict:
    """Valeur de référence d'un flux : sa ligne `measurement` de l'heure (écrite par le résolveur ou mesure directe)."""
    return {_utc(ts): quantity for ts, quantity in _tuples(
        conn, "SELECT ts, quantity FROM measurement WHERE flow_id = %s AND ts >= %s AND ts < %s", (flow_id, ws, we))}


def _readings(conn, source_id: int) -> list[dict]:
    """Relevés d'index d'une source, du plus ancien au plus récent (instants en UTC)."""
    rows = _q(conn, "SELECT ts, index_value FROM flow_source_reading WHERE source_id = %s ORDER BY ts", (source_id,))
    return [{"ts": _utc(r["ts"]), "index_value": r["index_value"]} for r in rows]


def _reading_intervals(conn, source_id: int):
    """Relevés d'index d'une source -> (relevés, [(début, fin, consommation moyenne par jour ou None si le compteur a été remis à zéro)])."""
    rows = _readings(conn, source_id)
    out = []
    for a, b in zip(rows, rows[1:]):
        days = (b["ts"] - a["ts"]).total_seconds() / 86400.0
        delta = b["index_value"] - a["index_value"]
        out.append((a["ts"], b["ts"], delta / days if delta >= 0 and days > 0 else None))
    return rows, out


def _estimate_values(conn, ctx: _Context, src: _Source, table: list[_Hour], ws, we) -> dict:
    """Série {ts: quantité} d'une estimation sur les heures valides de la fenêtre. Sans entrée nécessaire : pas de ligne.

    fixed_rate     quantity_per_hour si l'heure locale est dans une plage de `schedule` (toujours si absent), sinon 0
    flow_ratio     ratio x référence(flow) + offset_per_hour            (rien si l'autre flux n'a pas de valeur)
    nominal_power  power_per_hour x load si référence(running_flow) > seuil, sinon idle_per_hour  (rien sans valeur)
    hourly_profile total du jour x poids[heure locale] / somme des poids du type de jour (semaine / week-end) ; le total est
                   `total_per_day`, ou la consommation moyenne par jour de l'intervalle de relevés de la source `anchor`
    stock_balance  moyenne par heure, sur les `window_hours` heures qui FINISSENT avec l'heure, de ce que le niveau du stock impose à ce flux
                   (voir `_balance_values`)
    Les paramètres sont ceux que la validation a acceptés ; des paramètres invalides (écrits à la main en base) ne donnent aucune ligne.
    """
    p = src.params or {}
    if estimate_params_errors(src.method, p):
        return {}
    hours = [h for h in table if src.valid_at(h.ts)]
    out: dict = {}
    if src.method == "fixed_rate":
        rate = float(p["quantity_per_hour"])
        ranges = [(set(r.get("days") or ALL_DAYS), float(r["from"]), float(r["to"])) for r in p["schedule"]] if p.get("schedule") else None
        for h in hours:
            inside = ranges is None or any(h.dow in days and a <= h.hour < b for days, a, b in ranges)
            out[h.ts] = rate if inside else 0.0
    elif src.method == "flow_ratio":
        fid = ctx.flow_ids.get(p["flow"])
        if fid is not None and fid != src.flow_id:
            ref = _reference_of(conn, fid, ws, we)
            ratio, offset = float(p["ratio"]), float(p.get("offset_per_hour") or 0.0)
            for h in hours:
                if h.ts in ref:
                    out[h.ts] = max(0.0, ratio * ref[h.ts] + offset)
    elif src.method == "nominal_power":
        fid = ctx.flow_ids.get(p["running_flow"])
        if fid is not None and fid != src.flow_id:
            ref = _reference_of(conn, fid, ws, we)
            running = float(p["power_per_hour"]) * float(1.0 if p.get("load") is None else p["load"])
            idle, threshold = float(p.get("idle_per_hour") or 0.0), float(p.get("running_threshold") or 0.0)
            for h in hours:
                if h.ts in ref:
                    out[h.ts] = running if ref[h.ts] > threshold else idle
    elif src.method == "hourly_profile":
        weights = {"weekday": [float(w) for w in p["weekday"]], "weekend": [float(w) for w in p["weekend"]]}
        sums = {k: sum(w) for k, w in weights.items()}
        totals = None
        if p.get("anchor") is not None:
            anchor_id = _anchor_id(conn, src.flow_id, p["anchor"])
            totals = _anchor_totals(conn, anchor_id) if anchor_id is not None else None
            if totals is None:
                return {}                                          # ancre inconnue ou moins de deux relevés : rien
        for h in hours:
            total = float(p["total_per_day"]) if totals is None else totals(h.ts)
            if total is None:
                continue
            kind = "weekend" if h.weekend else "weekday"
            out[h.ts] = total * weights[kind][h.hour_int] / sums[kind] if sums[kind] > 0 else 0.0
    elif src.method == "stock_balance":
        out = _balance_values(conn, ctx, src, hours, ws, we)
    return out


def _balance_values(conn, ctx: _Context, src: _Source, hours: list[_Hour], ws, we) -> dict:
    """Bilan de stock : ce qui entre - ce qui sort = la variation du niveau. Le seul flux inconnu du stock s'en déduit.

    Entrée inconnue = hausse du niveau + sorties - autres entrées ; sortie inconnue = entrées - autres sorties - hausse du niveau. Le calcul porte sur les
    `window_hours` heures qui finissent avec l'heure (une sonde lit à 1 % près : sur une seule heure, l'arrondi l'emporterait sur le débit) et le résultat est
    étalé à parts égales : moyenne GLISSANTE, donc disponible dès la fin de l'heure et de total exact dans la durée. Négatif (bruit de la sonde) = 0.
    Pas de ligne s'il manque le niveau à un bout de la fenêtre, ou UNE valeur d'un autre flux du stock. Exceptions : la livraison d'un stock livré
    (pas de plein détecté = rien de livré) et les flux de `ignore` (supposés nuls par la personne qui règle l'estimation).
    `min_change` : une variation de niveau qui ne le dépasse pas compte pour nulle (tremblement de la sonde).
    Les niveaux viennent de `storage.balance_levels` : un silence entre deux lectures est une pente (la variation est répartie sur tout le silence), un silence
    en cours ne donne rien (recalculé à la lecture suivante), un saut de la sonde d'un stock livré est ignoré."""
    terms = _balance_terms(src, ctx.stock_flows)
    if terms is None or not hours:
        return {}
    resource, sign, entries, exits = terms
    window, floor = int(src.params["window_hours"]), float(src.params.get("min_change") or 0.0)
    start = ws - window * HOUR
    from . import storage
    levels, slopes = storage.balance_levels(conn, src.params["stock"], resource, start, we)
    if not levels:
        return {}
    known = [(f.delivery, 1 if side is entries else -1, _reference_of(conn, f.id, start, we)) for side in (entries, exits) for f in side]
    net: dict = {}                                                # entrées - sorties connues de l'heure ; absente = une valeur manque
    ts = start
    while ts < we:
        total = 0.0
        for delivery, way, values in known:
            quantity = values.get(ts, 0.0 if delivery else None)
            if quantity is None:
                break
            total += way * quantity
        else:
            net[ts] = total
        ts += HOUR
    out = {}
    for h in hours:
        before, after = levels.get(h.ts - window * HOUR), levels.get(h.ts)
        span = [net.get(h.ts - k * HOUR) for k in range(window)]
        if before is None or after is None or None in span:
            continue
        # Un long silence de la sonde donne une pente douce : c'est la variation de TOUT le silence qui se compare à `min_change`, pas celle de la fenêtre.
        slope = math.fsum(slopes[t][0] for t in (h.ts - k * HOUR for k in range(window)) if t in slopes and abs(slopes[t][1]) > floor + 1e-9)
        change = after - before
        if abs(change - slope) <= floor + 1e-9:
            change = slope
        out[h.ts] = max(0.0, sign * (change - math.fsum(span))) / window
    return out


def _anchor_id(conn, flow_id: int, code: str) -> int | None:
    """Identifiant de la source manuelle `anchor` du même flux (quel que soit son statut : seuls ses relevés comptent)."""
    row = _one(conn, "SELECT source_id FROM flow_source WHERE code = %s AND flow_id = %s AND kind = 'manual'", (code, flow_id))
    return row["source_id"] if row else None


def _anchor_totals(conn, source_id: int):
    """Fonction ts -> total par jour (consommation moyenne par jour de l'intervalle de relevés qui couvre l'heure), ou None.

    Avant le premier relevé : rien. Dans un intervalle où le compteur a été remis à zéro : rien. Après le dernier relevé : la dernière moyenne connue.
    """
    rows, intervals = _reading_intervals(conn, source_id)
    if len(rows) < 2:
        return None
    starts = [a for a, _, _ in intervals]
    last_valid = next((avg for _, _, avg in reversed(intervals) if avg is not None), None)
    last_ts = rows[-1]["ts"]

    def total(ts):
        if ts >= last_ts:
            return last_valid
        if ts < rows[0]["ts"]:
            return None
        return intervals[bisect.bisect_right(starts, ts) - 1][2]
    return total


def refresh_estimates(conn, start, end, flow_codes=None) -> int:
    """Calcule les estimations actives de [start, end[ (heures UTC pleines) -> flow_source_value (origin 'computed', qualité 1).

    Retourne le nombre de lignes calculées. Seules les estimations `active` sont calculées, et seulement sur leur période de validité.
    Une heure pour laquelle l'estimation ne peut plus être calculée (entrée absente) perd sa ligne `computed`.
    """
    hours = _hours(start, end)
    if not hours:
        return 0
    with conn.transaction():
        ctx = _Context(conn)
        table = _hour_table(hours, ctx.tz)
        return sum(_estimate_flow(conn, ctx, fid, table) for fid in ctx.select(flow_codes))


def _estimate_flow(conn, ctx: _Context, flow_id: int, table: list[_Hour]) -> int:
    ws, we = table[0].ts, table[-1].ts + HOUR
    count = 0
    for src in ctx.by_flow.get(flow_id, []):
        if src.kind == "estimate" and src.status == "active":
            values = _estimate_values(conn, ctx, src, table, ws, we)
            _store_values(conn, src.id, values, "computed", 1, ws, we)
            count += len(values)
    return count


# ============================================================================ relevés manuels
def _distribute(readings: list[dict], params: dict, tz) -> dict:
    """Répartit la consommation entre relevés consécutifs sur les heures de l'intervalle -> {ts: quantité}.

    Une baisse d'index (compteur remis à zéro) ignore l'intervalle. Voir `_spread` pour la répartition.
    """
    spans = [(a["ts"], b["ts"], b["index_value"] - a["index_value"]) for a, b in zip(readings, readings[1:])]
    return _spread(spans, params, tz)


def _day_spans(days: list[tuple[dt.date, float]], tz) -> list[tuple[dt.datetime, dt.datetime, float]]:
    """Quantités saisies par jour local -> intervalles (début du jour local, début du suivant, quantité), instants UTC.

    Un jour de changement d'heure dure 23 ou 25 heures : la quantité est répartie sur ses heures réelles.
    """
    midnight = lambda day: dt.datetime.combine(day, dt.time(), tzinfo=tz).astimezone(UTC)
    return [(midnight(day), midnight(day + dt.timedelta(days=1)), quantity) for day, quantity in days]


def _spread(spans: list[tuple[dt.datetime, dt.datetime, float]], params: dict, tz) -> dict:
    """Répartit une quantité sur les heures de son intervalle [début, fin[ -> {ts: quantité}.

    Répartition `flat` : à parts égales (au prorata des secondes) ; `profile` : selon les poids de l'heure locale (si tous les poids de
    l'intervalle sont nuls, à parts égales : la consommation ne disparaît pas). Une heure coupée par la limite de deux intervalles reçoit la
    part de chacun ; une heure qui n'est pas entièrement couverte par des intervalles valides (avant le premier, après le dernier, après un
    trou, ou touchant un intervalle ignoré : quantité négative = remise à zéro d'un compteur) n'est pas écrite.
    """
    profile = (params or {}).get("distribute") == "profile"

    def weight(hour):
        local = hour.astimezone(tz)
        return float(params["weekend" if local.isoweekday() >= 6 else "weekday"][local.hour])

    quantity: dict = defaultdict(float)
    covered: dict = defaultdict(float)
    for t0, t1, delta in spans:
        if delta < 0 or t1 <= t0:
            continue
        parts = []                                                # (heure, secondes de l'heure dans l'intervalle)
        h = _floor_hour(t0)
        while h < t1:
            parts.append((h, (min(h + HOUR, t1) - max(h, t0)).total_seconds()))
            h += HOUR
        share = [sec for _, sec in parts]
        if profile:
            by_profile = [weight(hour) * sec / 3600.0 for hour, sec in parts]
            if sum(by_profile) > 0:
                share = by_profile
        total = sum(share)
        for (hour, sec), s in zip(parts, share):
            quantity[hour] += delta * s / total
            covered[hour] += sec
    return {hour: q for hour, q in quantity.items() if covered[hour] >= 3600.0 - EPSILON}


def _day_entries(conn, source_id: int) -> list[tuple[dt.date, float]]:
    """Quantités saisies par jour local d'une source (`flow_source_day`), du plus ancien au plus récent."""
    return [(r["day"], r["quantity"]) for r in _q(conn, "SELECT day, quantity FROM flow_source_day WHERE source_id = %s ORDER BY day", (source_id,))]


def refresh_manual(conn, source_code: str) -> int:
    """(Re)répartit les saisies d'une source manuelle -> flow_source_value (origin 'manual', qualité 1) ; retourne le nombre de lignes.

    Deux modes (`params.entry`) : relevés d'index cumulés (défaut : la consommation entre deux relevés est répartie sur l'intervalle) ou quantité
    saisie par jour local (`day` : chaque jour est réparti sur ses propres heures, un jour sans saisie ne produit rien, jamais 0).
    Avec des relevés : avant le premier relevé et après le dernier : rien. Les lignes que les relevés ne produisent plus sont retirées ; les valeurs
    saisies directement (qualité 0) ne sont jamais touchées.
    """
    src = _one(conn, "SELECT source_id, kind, params FROM flow_source WHERE code = %s", (source_code,))
    if src is None:
        raise SourceError("unknown_source")
    if src["kind"] != "manual":
        raise SourceError("not_manual")
    params = src["params"] or {}
    if manual_params_errors(params):
        params = {}                                               # paramètres invalides (écrits à la main) : répartition à parts égales
    with conn.transaction():
        site = _one(conn, "SELECT timezone FROM site")
        tz = ZoneInfo(site["timezone"]) if site else UTC
        if is_day_entry(params):                                  # quantité saisie par jour local : répartie sur les heures de CE jour
            rows = _spread(_day_spans(_day_entries(conn, src["source_id"]), tz), params, tz)
        else:
            rows = _distribute(_readings(conn, src["source_id"]), params, tz)
        _store_values(conn, src["source_id"], rows, "manual", 1)
    return len(rows)


# ============================================================================ valeur de référence
def _never_spoke(conn, watched: list[_Source]) -> set[int]:
    """Identifiants des capteurs et des estimations liées qui n'ont encore jamais donné de valeur (aucune ligne `flow_source_value`) : pas de délai de grâce."""
    ids = [s.id for s in watched if s.kind != "manual"]
    if not ids:
        return set()
    spoke = {r[0] for r in _tuples(conn, "SELECT DISTINCT source_id FROM flow_source_value WHERE source_id = ANY(%s)", (ids,))}
    return set(ids) - spoke


def _resolve_flow(conn, ctx: _Context, flow_id: int, table: list[_Hour], now: dt.datetime) -> tuple[int, int, int]:
    """Écrit la valeur de référence de chaque heure du flux et met à jour ses événements ; retourne (écrites, ouverts, fermés).

    Pour chaque heure `ts` : candidates = sources `active` valides à `ts`, par (priorité, identifiant). Une source est utilisable si
    elle a une valeur de qualité < 2. Référence = première candidate utilisable ; mais une candidate de type capteur / manuelle qui
    n'a pas de valeur ATTEND jusqu'à `ts + 1 h + stale_after_hours` (tant que `now` est avant, l'heure reste sans ligne) ; après,
    la suivante prend le relais. Une estimation liée (`linked`) attend `ESTIMATE_GRACE_HOURS` ; les autres n'attendent pas. Aucune utilisable : pas de ligne.
    Un capteur qui n'a JAMAIS donné de valeur n'attend pas non plus : rien ne dit qu'il va répondre, et l'attendre laisserait vide la dernière
    heure de l'usine. Si ses premières valeurs arrivent plus tard, la référence revient à lui (les heures sont recalculées).
    """
    ws, we = table[0].ts, table[-1].ts + HOUR
    sources = ctx.by_flow.get(flow_id, [])
    candidates = [s for s in sources if s.status == "active"]
    values: dict[int, dict] = {s.id: {} for s in candidates}
    if candidates:
        for sid, ts, quantity, quality, origin in _tuples(conn, """SELECT source_id, ts, quantity, quality, origin FROM flow_source_value
                                                                  WHERE source_id = ANY(%s) AND ts >= %s AND ts < %s""",
                                                          ([s.id for s in candidates], ws, we)):
            values[sid][_utc(ts)] = (quantity, quality, origin)
    bounded = any(s.valid_from is not None or s.valid_to is not None for s in candidates)
    watched = [s for s in sources if s.watched or s.linked]
    mute = _never_spoke(conn, watched)                            # sans aucune valeur : pas de délai de grâce
    watched = [s for s in watched if s.watched or s.id not in mute]    # une estimation qui n'a jamais rien donné n'est pas une panne
    waiting = {s.id for s in watched} - mute
    states: dict[int, list] = {s.id: [] for s in watched}         # par source surveillée : [(ts, état, remplaçante)]
    reference: dict = {}
    for h in table:
        ts = h.ts
        cands = [s for s in candidates if s.valid_at(ts)] if bounded else candidates
        ref = None
        for s in cands:
            v = values[s.id].get(ts)
            if v is not None and v[1] < 2:
                ref = (s, v)
                break
            if s.id in waiting and now < ts + HOUR + s.grace:
                break                                             # elle peut encore répondre : l'heure reste en attente
        if ref is not None:
            reference[ts] = (ref[1][0], ref[1][1], ref[0].origin_of(ref[1][2]), ref[0].id)
        top = cands[0] if cands else None
        for w in watched:
            if w is not top:
                state = ("X", None)                               # pas (ou plus) la source de tête : plus sous surveillance
            elif ref is not None and ref[0] is w:
                state = ("OK", None)
            elif w.id in waiting and now < ts + HOUR + w.grace:
                state = ("PEND", None)                            # en attente de sa valeur
            elif ref is not None:
                state = ("FB", ref[0].code)                       # bascule : une autre la remplace
            else:
                state = ("NOREF", None)                           # muette et personne ne la remplace : pas d'événement
            states[w.id].append((ts, *state))

    existing = {_utc(ts): (quantity, quality, origin, sid) for ts, quantity, quality, origin, sid in _tuples(
        conn, "SELECT ts, quantity, quality, origin, source_id FROM measurement WHERE flow_id = %s AND ts >= %s AND ts < %s", (flow_id, ws, we))}
    rows = {ts: r for ts, r in reference.items() if not (ts in existing and existing[ts][3] is None)}      # une mesure directe n'est jamais écrasée
    stale = [ts for ts, r in existing.items() if r[3] is not None and ts not in rows]
    if stale:
        _x(conn, "DELETE FROM measurement WHERE flow_id = %s AND source_id IS NOT NULL AND ts = ANY(%s::timestamptz[])", (flow_id, stale))
    changed = sorted(ts for ts, r in rows.items() if existing.get(ts) != r)
    if changed:
        base = changed[0]
        _x(conn, """INSERT INTO measurement AS m (ts, flow_id, quantity, quality, origin, source_id)
                    SELECT %(base)s + i * interval '1 hour', %(fid)s, q, ql, o, s
                    FROM unnest(%(i)s::int[], %(q)s::float8[], %(ql)s::smallint[], %(o)s::text[], %(s)s::int[]) AS u(i, q, ql, o, s)
                    ON CONFLICT (flow_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = EXCLUDED.quality,
                        origin = EXCLUDED.origin, source_id = EXCLUDED.source_id WHERE m.source_id IS NOT NULL""",
           {"fid": flow_id, "base": base, "i": _array(_rank(ts, base) for ts in changed),
            "q": _array(repr(rows[ts][0]) for ts in changed), "ql": _array(rows[ts][1] for ts in changed),
            "o": _array(rows[ts][2] for ts in changed), "s": _array(rows[ts][3] for ts in changed)})
    opened, closed = _sync_events(conn, flow_id, watched, states, ws, we, now, {s.code for s in candidates})
    _sync_drift(conn, flow_id, sources, ws, we, now)             # dérive : événements `drift` (non comptés dans les ouverts / fermés, qui sont les bascules)
    return len(rows), opened, closed


def _runs(states: list) -> list[dict]:
    """Séquences d'heures « bascule » (FB) d'une source. Une heure OK ou X (plus sous surveillance) clôt la séquence ; PEND et NOREF sont neutres.
    `touches` : aucune heure OK / X ne précède la séquence dans la fenêtre (elle peut donc avoir commencé avant)."""
    runs, cur, broken = [], None, False
    for ts, state, fallback in states:
        if state == "FB":
            if cur is None:
                cur = {"first": ts, "last": ts, "end": None, "fallback": fallback, "touches": not broken}
            else:
                cur["last"] = ts
        elif state in ("OK", "X"):
            if cur is not None:
                cur["end"] = ts
                runs.append(cur)
                cur = None
            broken = True
    if cur is not None:
        runs.append(cur)
    return runs


def _sync_events(conn, flow_id: int, watched: list[_Source], states: dict, ws, we, now, live_codes: set | None = None) -> tuple[int, int]:
    """Met les événements `fallback` du flux d'accord avec les états heure par heure de la fenêtre ; retourne (ouverts, fermés).

    Un événement commence à la première heure de bascule d'une source et se ferme à la première heure où elle refournit une valeur
    (ou n'est plus la source de tête). Rejouer la fenêtre ne crée rien de plus ; des valeurs retardataires qui comblent les heures
    d'un événement le raccourcissent (ou le suppriment si toute sa période est comblée). Un seul événement ouvert par (flux, source).
    Plus AUCUNE source ne prend le relais (source de relais retirée, par exemple) : l'événement en cours se ferme à la première heure sans
    relais (supprimé si toute sa période a été recalculée sans relais) ; le relais nommé par un événement qui continue est toujours une source
    en service (`live_codes` : codes des sources actives du flux).
    """
    events = [{**e, "started_at": _utc(e["started_at"]), "ended_at": _utc(e["ended_at"])} for e in _q(
        conn, """SELECT event_id, source_id, started_at, ended_at, detail FROM flow_source_event
                 WHERE flow_id = %s AND kind = 'fallback' AND (ended_at IS NULL OR ended_at >= %s)
                   AND started_at < %s ORDER BY started_at, event_id""", (flow_id, ws, we))]
    opened = closed = 0
    watched_ids = {w.id for w in watched}
    stop = max(_floor_hour(now), ws)
    for e in events:                                              # source retirée (ou devenue une estimation non liée) : plus de surveillance
        if e["ended_at"] is None and e["source_id"] not in watched_ids:
            _x(conn, "UPDATE flow_source_event SET ended_at = GREATEST(started_at, %s) WHERE event_id = %s", (stop, e["event_id"]))
            closed += 1
    for w in watched:
        mine = [e for e in events if e["source_id"] == w.id]
        state_of = {ts: st for ts, st, _ in states[w.id]}
        used: set[int] = set()
        for run in _runs(states[w.id]):
            matching = [e for e in mine if e["event_id"] not in used and e["started_at"] <= run["last"]
                        and (run["touches"] or e["started_at"] >= ws)
                        and (e["ended_at"] is None or e["ended_at"] > run["first"] or (run["touches"] and e["ended_at"] >= run["first"]))]
            if not matching:
                _x(conn, """INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, ended_at, detail)
                            VALUES (%s, %s, 'fallback', %s, %s, %s)""",
                   (flow_id, w.id, run["first"], run["end"], Jsonb({"fallback_to": run["fallback"]})))
                opened += 1
                closed += run["end"] is not None
                continue
            main, extra = matching[0], matching[1:]
            used.update(e["event_id"] for e in matching)
            started = min(main["started_at"], run["first"]) if run["touches"] else run["first"]
            if run["end"] is not None:
                ended = run["end"]
            else:                                                 # la séquence va jusqu'à la fin de la fenêtre : la suite est inconnue
                ended = main["ended_at"] if main["ended_at"] is not None and main["ended_at"] > run["last"] else None
            keep = run["touches"] and main["started_at"] <= run["first"] \
                and (live_codes is None or (main["detail"] or {}).get("fallback_to") in live_codes)    # jamais une source retirée
            detail = main["detail"] if keep else {"fallback_to": run["fallback"]}
            if (started, ended, detail) != (main["started_at"], main["ended_at"], main["detail"]):
                _x(conn, "UPDATE flow_source_event SET started_at = %s, ended_at = %s, detail = %s WHERE event_id = %s",
                   (started, ended, Jsonb(detail), main["event_id"]))
                closed += main["ended_at"] is None and ended is not None
            for e in extra:
                _x(conn, "DELETE FROM flow_source_event WHERE event_id = %s", (e["event_id"],))
        for e in mine:                                            # événements que plus aucune séquence ne justifie
            if e["event_id"] in used:
                continue
            later = [ts for ts, st, _ in states[w.id] if ts > e["started_at"] and st in ("OK", "X")]
            healed_at_start = state_of.get(e["started_at"]) == "OK"
            if healed_at_start and e["started_at"] >= ws:         # les valeurs retardataires ont comblé toute sa période
                _x(conn, "DELETE FROM flow_source_event WHERE event_id = %s", (e["event_id"],))
                closed += e["ended_at"] is None
            elif e["ended_at"] is None and later:
                _x(conn, "UPDATE flow_source_event SET ended_at = %s WHERE event_id = %s", (later[0], e["event_id"]))
                closed += 1
            elif e["ended_at"] is None:
                alone = [ts for ts, st, _ in states[w.id] if ts >= e["started_at"] and st == "NOREF"]     # muette et plus personne ne la remplace
                if alone and state_of.get(e["started_at"]) == "NOREF" and e["started_at"] >= ws:
                    _x(conn, "DELETE FROM flow_source_event WHERE event_id = %s", (e["event_id"],))      # recalculée : aucune heure de relais
                    closed += 1
                elif alone:
                    _x(conn, "UPDATE flow_source_event SET ended_at = GREATEST(started_at, %s) WHERE event_id = %s", (alone[0], e["event_id"]))
                    closed += 1
    return opened, closed


# ============================================================================ dérive (écart entre deux sources, NOTES_H.md §11.1)
def _sync_drift(conn, flow_id: int, sources: list[_Source], ws, we, now) -> tuple[int, int]:
    """Met les événements `drift` du flux d'accord avec l'écart constaté sur les DERNIÈRES 24 h ; retourne (ouverts, fermés).
    Appelée à la fin de `_resolve_flow`, dans la même transaction.

    Source de comparaison = première source active de type capteur ou manuelle qui a des valeurs dans la fenêtre (24 h se terminant à
    `now` arrondi à l'heure). Chaque AUTRE source active ayant des valeurs lui est comparée sur les heures communes (au moins 6, sinon pas
    de verdict) : écart = |Σ autre - Σ comparaison| / Σ comparaison (Σ comparaison = 0 : 100 % dès que Σ autre > 0). Au-delà de la tolérance
    de la source comparée (`drift_tolerance_pct`, défaut 15 %, 0 = pas de contrôle) : événement ouvert, rattaché à la source comparée, un seul
    par (flux, source), commencé à la DERNIÈRE heure complète (`now` arrondi - 1 h : l'écart est constaté sur des heures terminées, et l'événement
    reste dans une période qui s'arrête à la fin des données). Retour dans la tolérance : `ended_at` = heure courante (`now` arrondi). Pas de dérive tant que la source de comparaison est elle-même en
    bascule (événement `fallback` ouvert) : sa série n'est plus fiable. Rien n'est évalué si la fenêtre recalculée [ws, we[ ne touche pas les
    dernières 24 h (rejouer un vieil historique ne change pas l'état d'aujourd'hui). Idempotent à `now` identique.
    """
    stop = _floor_hour(now)
    start = stop - dt.timedelta(hours=DRIFT_WINDOW_HOURS)
    if we <= start or ws >= stop:
        return 0, 0
    active = [s for s in sources if s.status == "active"]
    values: dict[int, dict] = {s.id: {} for s in active}
    if active:
        for sid, ts, quantity in _tuples(conn, """SELECT source_id, ts, quantity FROM flow_source_value
                                                  WHERE source_id = ANY(%s) AND quality < 2 AND ts >= %s AND ts < %s""", ([s.id for s in active], start, stop)):
            ts = _utc(ts)
            source = next(s for s in active if s.id == sid)
            if source.valid_at(ts):
                values[sid][ts] = quantity
    reference = next((s for s in active if s.watched and values[s.id]), None)
    drifting: dict[int, dict] = {}                                # sources en dérive -> détail de l'événement
    undecided: set[int] = set()                                   # valeurs présentes mais trop peu d'heures communes : l'état ne change pas
    if reference is not None and _one(conn, """SELECT 1 AS x FROM flow_source_event
                                               WHERE flow_id = %s AND source_id = %s AND kind = 'fallback' AND ended_at IS NULL""",
                                      (flow_id, reference.id)) is None:
        for other in active:
            if other is reference or not values[other.id] or other.drift_tolerance == 0:
                continue
            common = sorted(set(values[other.id]) & set(values[reference.id]))
            if len(common) < DRIFT_MIN_COMMON_HOURS:
                undecided.add(other.id)
                continue
            total_ref = sum(values[reference.id][ts] for ts in common)
            total_other = sum(values[other.id][ts] for ts in common)
            gap = (total_other - total_ref) / total_ref * 100.0 if total_ref > 0 else (100.0 if total_other > 0 else 0.0)
            if abs(gap) > other.drift_tolerance + 1e-9:
                drifting[other.id] = {"against": reference.code, "gap_pct": round(gap, 2), "tolerance_pct": other.drift_tolerance}
    opened = closed = 0
    seen: set[int] = set()
    for e in _q(conn, """SELECT event_id, source_id, detail FROM flow_source_event
                         WHERE flow_id = %s AND kind = 'drift' AND ended_at IS NULL ORDER BY started_at, event_id""", (flow_id,)):
        sid = e["source_id"]
        if sid in seen:                                           # doublon (ne devrait pas exister) : un seul événement ouvert par source
            keep = False
        else:
            seen.add(sid)
            keep = sid in drifting or sid in undecided
        if not keep:
            _x(conn, "UPDATE flow_source_event SET ended_at = GREATEST(started_at, %s) WHERE event_id = %s", (stop, e["event_id"]))
            closed += 1
        elif sid in drifting and e["detail"] != drifting[sid]:
            _x(conn, "UPDATE flow_source_event SET detail = %s WHERE event_id = %s", (Jsonb(drifting[sid]), e["event_id"]))
    for sid, detail in drifting.items():
        if sid not in seen:
            _x(conn, "INSERT INTO flow_source_event (flow_id, source_id, kind, started_at, detail) VALUES (%s, %s, 'drift', %s, %s)",
               (flow_id, sid, stop - HOUR, Jsonb(detail)))
            opened += 1
    return opened, closed


def _requested(ctx: _Context, flow_codes) -> set | None:
    return None if flow_codes is None else {ctx.flow_ids[c] for c in flow_codes if c in ctx.flow_ids}


def resolve(conn, start, end, now=None, flow_codes=None) -> dict:
    """Écrit la valeur de référence (measurement) et les événements de bascule sur [start, end[ ; now=None : l'heure courante.

    Retourne {"written": lignes de référence calculées, "events_opened": n, "events_closed": n} : ces compteurs sont ceux des événements de
    BASCULE (`fallback`) ; les événements de dérive (`drift`, voir `_sync_drift`) sont écrits dans `flow_source_event` sans être comptés ici.
    """
    now = _aware(now) if now is not None else dt.datetime.now(UTC)
    hours = _hours(start, end)
    result = {"written": 0, "events_opened": 0, "events_closed": 0}
    if not hours:
        return result
    with conn.transaction():
        ctx = _Context(conn)
        table = _hour_table(hours, ctx.tz)
        for fid in ctx.select(flow_codes):
            written, opened, closed = _resolve_flow(conn, ctx, fid, table, now)
            result["written"] += written
            result["events_opened"] += opened
            result["events_closed"] += closed
        result["events_closed"] += _close_orphan_events(conn, ctx, now, _requested(ctx, flow_codes))
    return result


def _close_orphan_events(conn, ctx: _Context, now, only: set | None = None) -> int:
    """Événements en cours d'un flux qui n'a plus aucune source non retirée : plus rien ne les alimente, ils se ferment.
    `only` : identifiants des flux concernés (None = tous)."""
    rows = _q(conn, "SELECT event_id, flow_id FROM flow_source_event WHERE ended_at IS NULL")
    todo = [r["event_id"] for r in rows if r["flow_id"] not in ctx.by_flow and (only is None or r["flow_id"] in only)]
    if todo:
        _x(conn, "UPDATE flow_source_event SET ended_at = GREATEST(started_at, %s) WHERE event_id = ANY(%s)", (_floor_hour(now), todo))
    return len(todo)


def refresh_all(conn, start, end, now=None, flow_codes=None) -> dict:
    """Point d'entrée du simulateur et de l'API : relevés manuels, puis, flux par flux dans l'ordre des dépendances, estimations et référence.

    Si `flow_codes` est donné, les flux dont une estimation lit (même de loin) un flux demandé sont recalculés aussi. Une estimation `stock_balance` lit les
    heures PRÉCÉDENTES : ses heures terminées qui suivent [start, end[ de moins d'une fenêtre sont donc rejouées aussi (avec les flux qui en dépendent).
    Retourne {"estimates", "manual", "written", "events_opened", "events_closed"}. À appeler dans la transaction de l'appelant.
    """
    now = _aware(now) if now is not None else dt.datetime.now(UTC)
    result = {"estimates": 0, "manual": 0, "written": 0, "events_opened": 0, "events_closed": 0}
    hours = _hours(start, end)
    with conn.transaction():
        ctx = _Context(conn)
        selected = ctx.select(flow_codes, with_dependents=True)
        for fid in selected:                                      # relevés d'index : les estimations `anchor` et la référence les lisent
            for src in ctx.by_flow[fid]:
                if src.kind == "manual":
                    result["manual"] += refresh_manual(conn, src.code)
        if hours:
            table = _hour_table(hours, ctx.tz)
            for fid in selected:
                result["estimates"] += _estimate_flow(conn, ctx, fid, table)
                written, opened, closed = _resolve_flow(conn, ctx, fid, table, now)
                result["written"] += written
                result["events_opened"] += opened
                result["events_closed"] += closed
            windows = ctx.balances(selected)
            later = _hours(table[-1].ts + HOUR, min(table[-1].ts + HOUR * (1 + sum(windows.values())), _floor_hour(now))) if windows else []
            if later:
                table = _hour_table(later, ctx.tz)
                affected = set(ctx.select([ctx.flow_codes[fid] for fid in windows], with_dependents=True))
                for fid in selected:
                    if fid in affected:
                        result["estimates"] += _estimate_flow(conn, ctx, fid, table)
                        _, opened, closed = _resolve_flow(conn, ctx, fid, table, now)
                        result["events_opened"] += opened
                        result["events_closed"] += closed
            result["events_closed"] += _close_orphan_events(conn, ctx, now, _requested(ctx, flow_codes))
    return result


def first_real_hour(conn) -> dt.datetime | None:
    """Première heure (UTC) où l'usine a une donnée RÉELLE : mesure qui n'est pas une estimation, valeur d'un capteur / d'une saisie
    (`flow_source_value` d'origine autre que `computed`), ou niveau relevé d'un stock (`storage_reading` : un capteur de niveau qui parle suffit,
    une usine dont seul le capteur de la citerne est branché a déjà des données). None : aucune. Avant cette heure, rien n'est calculé (on n'invente rien) :
    l'arrivée des premières lectures ne doit pas produire d'estimation ni de bascule sur les heures qui les précèdent."""
    row = _one(conn, """SELECT least((SELECT min(ts) FROM measurement WHERE origin <> 'computed'),
                                     (SELECT min(ts) FROM flow_source_value WHERE origin <> 'computed'),
                                     (SELECT min(ts) FROM storage_reading)) AS first""")
    return _floor_hour(_utc(row["first"])) if row and row["first"] is not None else None


def balance_flow_codes(conn, stocks) -> list[str]:
    """Flux dont une estimation « bilan de stock » lit le niveau d'un de ces stocks {(équipement, ressource)}."""
    return _Context(conn).balance_flows_of(set(stocks))


def refresh_stock(conn, stock: str, resource: str, start, end, now=None) -> dict | None:
    """Recalcule sur [start, end[ les flux qui se déduisent du niveau d'un stock (plein écarté...) ; None s'il n'y en a pas. Dans la transaction de l'appelant."""
    codes = balance_flow_codes(conn, {(stock, resource)})
    return refresh_all(conn, start, end, now=now, flow_codes=codes) if codes and start < end else None


def waiting_flows(conn) -> dict[int, dt.datetime]:
    """Flux qui ATTENDENT la prochaine lecture d'une sonde de niveau : {flow_id: première heure en attente}. Leur valeur (bilan de stock, ou estimation qui en
    dépend) sera calculée à cette lecture : l'absence n'est pas une panne tant que la sonde reste dans sa durée de silence acceptée."""
    from . import storage
    ctx = _Context(conn)
    since: dict[int, dt.datetime] = {}
    states: dict = {}
    for fid in ctx.order:
        found = [since[d] for d in ctx.deps.get(fid, ()) if d in since]
        for s in ctx.by_flow[fid]:
            if s.method != "stock_balance" or s.status != "active" or estimate_params_errors(s.method, s.params) or fid not in ctx.stock_flows:
                continue
            key = (s.params["stock"], ctx.stock_flows[fid].resource)
            if key not in states:
                states[key] = storage.waiting_since(conn, *key)
            if states[key] is not None:
                found.append(states[key])
        if found:
            since[fid] = min(found)
    return since


def source_flow_codes(conn) -> list[str]:
    """Flux ayant au moins une source non retirée, dans l'ordre de résolution (dépendances d'abord)."""
    ctx = _Context(conn)
    return [ctx.flow_codes[fid] for fid in ctx.order]
