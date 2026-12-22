"""Entrée des données réelles : lectures brutes de capteurs -> valeurs horaires (NOTES_O.md §15.1).

Règle « on n'invente rien » : une heure sans donnée COMPLÈTE n'a AUCUNE ligne (jamais 0, jamais interpolée) ; seules les heures terminées sont écrites.

Chemin d'une lecture :
  `POST /ingest/readings` (jeton) -> `sensor_reading` (lectures brutes, une valeur par (capteur, seconde)) -> agrégation horaire (ce module)
  -> `flow_source_value` de la source capteur (origin `sensor`, qualité 0 = mesuré) -> `sources.refresh_all` (valeur de référence, bascules, dérives).
Rien n'est écrit directement dans `measurement`.

AGRÉGATION (heures UTC alignées, donc aucune dépendance au fuseau : une heure locale de 23 h ou 25 h n'a rien de particulier ici)
* `index` : valeur de l'heure H = (index à la borne de fin - index à la borne de début) x `factor`. L'index d'une borne B = la DERNIÈRE lecture dans
  ]B - max_gap, B]. Pas de lecture assez proche d'une des deux bornes (ou la même lecture pour les deux) : pas de ligne. On parcourt les lectures de l'heure
  deux à deux : une baisse de l'index est un rebouclage si `rollover` est défini (+ rollover), sinon une remise à zéro : pas de valeur pour l'heure
  (jamais négative). Avec un `rollover` déclaré, TOUTE baisse est lue comme un rebouclage (le critère `0 <= nouveau + rollover - ancien < rollover` est alors
  toujours vrai pour des valeurs de ]0, rollover[ ; une lecture >= rollover est refusée à la réception : `bad_value`).
* `rate` (grandeur par heure, dans l'unité de la ressource) : moyenne pondérée dans le temps, valeur maintenue jusqu'à la lecture suivante, x `factor` ; seulement
  si aucune plage de l'heure n'est sans lecture sur plus de `max_gap` (de la borne de début à la dernière lecture avant elle, entre deux lectures, de la dernière
  lecture à la borne de fin) ; sinon pas de ligne. Un résultat négatif donne aussi « pas de ligne » (la quantité d'un flux est positive ou nulle).

RECALCUL : après un lot, on recalcule pour chaque capteur touché (1) les heures que ses nouvelles lectures peuvent changer (celles dont une borne, moins
`max_gap`, contient la lecture), (2) les heures terminées depuis sa lecture précédente (rattrapage : une heure ne se termine que lorsque l'horloge passe l'heure,
la lecture suivante la complète). Les lignes qui ne changent pas ne sont pas réécrites ; une heure qui devient incomplète perd sa ligne (correction).
Limite connue : un capteur qui se tait pour toujours laisse sa dernière heure en suspens jusqu'à sa prochaine lecture (jamais une valeur fausse).

CAPTEUR DE NIVEAU D'UN STOCK (NOTES_O.md §17.1) : ligne `sensor` rattachée à un stock (`entity_code` + `resource_code`, `level_sensor:` du fichier d'usine).
* Réglages : `factor` (> 0 : unité du capteur -> unité de la ressource, conversion LINÉAIRE seulement : aucune conversion hauteur -> volume n'est faite) et
  `max_gap_minutes` ; `nature` et `rollover` ne s'appliquent pas (refusés dans le fichier d'usine, ignorés ici : nature interne `level`).
* Valeur de l'heure H (`storage_reading.level`, ts = H) = niveau À LA FIN de l'heure x `factor` = médiane, pondérée par la durée, des
  `LEVEL_WINDOW` dernières minutes (une sonde qui saute une seconde ne fausse rien) ; moins de 3 lectures dans ces minutes : la DERNIÈRE (dans ]H + 1 h - max_gap, H + 1 h]) ; aucune lecture
  assez proche : PAS de ligne. Lecture négative refusée (`bad_value`). Écrit avec `origin = 'sensor'` : remplace une ligne `simulated` de la même heure, jamais une
  ligne `manual` ; une heure devenue sans lecture perd sa ligne `sensor` (jamais celle d'une autre origine).
* Une sonde qui ne parle qu'au changement se tait tant que le niveau est stable : `settle_levels` (planificateur, chaque heure) écrit les heures terminées
  depuis sa dernière lecture, dans la limite de `max_gap_minutes`.
* Après écriture : `storage.sync_refills` (un plein se confirme quelques heures après la hausse ; un saut de la sonde n'en est pas un) puis
  `storage.rebuild_fill_tariffs`. Une heure sans lecture est « maintenue » : `storage.level_track` la distingue d'une heure lue.
SILENCE D'UN COMPTEUR D'INDEX (`silence_values`) : entre deux lectures séparées de plus d'une heure, l'avance de l'index est répartie à parts égales sur les heures
  du silence, en valeur estimée (qualité 1) : le total est exact. Un silence en cours ne donne rien.
"""
from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import hashlib
import hmac
import logging
import math
import re
import secrets
import threading
import time
from collections import defaultdict, deque

import psycopg
from psycopg.rows import dict_row

from .config import DEFAULT_SENSOR_FACTOR, DEFAULT_SENSOR_MAX_GAP_MINUTES, DEFAULT_SENSOR_NATURE

log = logging.getLogger("flowmon.ingest")

HOUR = dt.timedelta(hours=1)
UTC = dt.timezone.utc
MAX_BATCH = 5000                                    # lectures au plus par appel
FUTURE_TOLERANCE = dt.timedelta(minutes=5)          # une lecture plus loin dans le futur : `future_ts`
MAX_AGE = dt.timedelta(days=400)                    # une lecture plus ancienne : `too_old`
MAX_ECHO = 100                                      # longueur maximale du code de capteur recopié dans `rejected`
RATE_LIMIT_CALLS = 60                               # appels par jeton et par fenêtre
RATE_LIMIT_WINDOW = 60.0                            # secondes
ORIGIN = "sensor"                                   # `flow_source_value.origin` des valeurs tirées de lectures réelles (qualité 0)

REJECT_REASONS = ("unknown_sensor", "not_ingestable", "bad_ts", "future_ts", "too_old", "bad_value")
LEVEL_WINDOW = dt.timedelta(minutes=15)              # niveau de fin d'heure = médiane de ces dernières minutes
LEVEL = "level"                                     # nature interne d'un capteur de niveau (jamais en base : la colonne `nature` n'y a pas de sens)
LEVEL_INGESTABLE_STATUSES = ("installed", "faulty")  # un capteur de niveau prévu (`planned`), retiré ou au statut `simulated` ne reçoit rien
FLOW_REFUSED_STATUSES = ("planned", "faulty", "removed")  # un capteur de flux prévu, en défaut ou retiré ne reçoit rien (sa source ne fournit jamais de valeur)

TOKEN_PREFIX = "fmi_"
TOKEN_BYTES = 32
PREFIX_LENGTH = 8                                   # `fmi_` + 4 caractères : de quoi reconnaître un jeton dans la liste sans l'identifier
TOKEN_RE = re.compile(r"^fmi_[A-Za-z0-9_-]{43}$")   # 32 octets en base64 « URL-safe » sans remplissage = 43 caractères
NAME_MAX = 80


# ============================================================================ accès base
def _q(conn, sql, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _x(conn, sql, params=None) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC)


def _floor_hour(ts: dt.datetime) -> dt.datetime:
    return ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _rank(ts: dt.datetime) -> int:
    """Numéro de l'heure UTC contenant `ts` (heures écoulées depuis 1970)."""
    return int(ts.astimezone(UTC).timestamp() // 3600)


def _hour_of(rank: int) -> dt.datetime:
    return dt.datetime.fromtimestamp(rank * 3600, UTC)


# ============================================================================ jetons d'ingestion
def new_secret() -> str:
    """Un jeton : `fmi_` + 32 octets aléatoires en base64 « URL-safe » (47 caractères). Il n'existe en clair que dans la réponse de sa création."""
    return TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_BYTES)


def hash_secret(secret: str) -> str:
    """SHA-256 du jeton (hexadécimal) : seul ce hachage est stocké. Un secret de 256 bits aléatoires n'a besoin ni de sel ni de hachage lent."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _token_view(row: dict) -> dict:
    return {"id": row["token_id"], "name": row["name"], "prefix": row["prefix"], "created_at": row["created_at"],
            "created_by": row.get("created_by"), "created_by_name": row.get("created_by_name"),
            "last_used_at": row["last_used_at"], "revoked_at": row["revoked_at"]}


def create_token(conn, project: str, name: str, created_by: int | None) -> dict:
    """Crée un jeton pour l'usine `project` ; la réponse porte le secret (`token`), qu'on ne pourra plus jamais relire."""
    secret = new_secret()
    row = _q(conn, """INSERT INTO public.ingest_token (project, name, prefix, token_hash, created_by) VALUES (%s, %s, %s, %s, %s)
                      RETURNING token_id, name, prefix, created_at, created_by, last_used_at, revoked_at""",
             (project, name.strip(), secret[:PREFIX_LENGTH], hash_secret(secret), created_by))[0]
    return {**_token_view(row), "token": secret}


def list_tokens(conn, project: str) -> list[dict]:
    """Jetons d'une usine, du plus récent au plus ancien (révoqués compris) : jamais le secret ni son hachage."""
    return [_token_view(r) for r in _q(
        conn, """SELECT t.token_id, t.name, t.prefix, t.created_at, t.created_by, u.display_name AS created_by_name, t.last_used_at, t.revoked_at
                 FROM public.ingest_token t LEFT JOIN public.app_user u ON u.id = t.created_by
                 WHERE t.project = %s ORDER BY t.created_at DESC, t.token_id DESC""", (project,))]


def get_token(conn, project: str, token_id: int) -> dict | None:
    rows = _q(conn, """SELECT token_id, name, prefix, created_at, created_by, last_used_at, revoked_at FROM public.ingest_token
                       WHERE token_id = %s AND project = %s""", (token_id, project))
    return _token_view(rows[0]) if rows else None


def revoke_token(conn, project: str, token_id: int, now: dt.datetime | None = None) -> dict | None:
    """Révoque un jeton de l'usine : retourne sa fiche, ou None s'il n'existe pas (pour cette usine). Déjà révoqué : inchangé (`revoked_at` conservé)."""
    row = _q(conn, """UPDATE public.ingest_token SET revoked_at = COALESCE(revoked_at, %s) WHERE token_id = %s AND project = %s
                      RETURNING token_id, name, prefix, created_at, created_by, last_used_at, revoked_at""",
             (now or dt.datetime.now(UTC), token_id, project))
    return _token_view(row[0]) if row else None


def authenticate(conn, presented: str | None, now: dt.datetime | None = None) -> dict | None:
    """Jeton présenté (`Authorization: Bearer ...`) -> {token_id, project, name} ou None (absent, mal formé, inconnu ou révoqué : même réponse, aucun détail).

    Recherche par préfixe (non secret) puis comparaison du hachage à temps constant (`hmac.compare_digest`) ; un jeton mal formé ne touche pas la base.
    `last_used_at` est mis à jour pour un jeton valide. Le secret n'est jamais journalisé."""
    digest = hash_secret(presented if presented else "")
    if not presented or not TOKEN_RE.match(presented):
        hmac.compare_digest(digest, digest)
        return None
    try:
        rows = _q(conn, "SELECT token_id, project, name, token_hash, revoked_at FROM public.ingest_token WHERE prefix = %s", (presented[:PREFIX_LENGTH],))
    except psycopg.errors.UndefinedTable:
        log.error("Table ingest_token absente : appliquer les migrations (flowmon load-config ou db/migrations/025_ingest_token.sql).")
        return None
    found = None
    for row in rows:                                    # pas d'arrêt anticipé : la durée ne dépend pas du rang du jeton trouvé
        if hmac.compare_digest(row["token_hash"], digest):
            found = row
    if found is None or found["revoked_at"] is not None:
        return None
    _x(conn, "UPDATE public.ingest_token SET last_used_at = %s WHERE token_id = %s", (now or dt.datetime.now(UTC), found["token_id"]))
    return {"token_id": found["token_id"], "project": found["project"], "name": found["name"]}


class RateLimiter:
    """Limite de débit PAR JETON, en mémoire du processus (fenêtre glissante) : `limit` appels par `window` secondes. `hit(key)` retourne None si l'appel
    passe, sinon le nombre de secondes à attendre. Avec plusieurs processus (workers), chacun a sa propre fenêtre."""

    def __init__(self, limit: int = RATE_LIMIT_CALLS, window: float = RATE_LIMIT_WINDOW, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._calls: dict = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key) -> float | None:
        with self._lock:
            now = self.clock()
            calls = self._calls[key]
            while calls and calls[0] <= now - self.window:
                calls.popleft()
            if len(calls) >= self.limit:
                return max(0.001, calls[0] + self.window - now)
            calls.append(now)
            return None


# ============================================================================ agrégation horaire (fonctions pures)
@dataclasses.dataclass(frozen=True)
class Settings:
    """Réglages d'un capteur (colonnes de `sensor`, NOTES_O.md §15.1)."""
    nature: str = DEFAULT_SENSOR_NATURE
    factor: float = DEFAULT_SENSOR_FACTOR
    rollover: float | None = None
    max_gap_minutes: int = DEFAULT_SENSOR_MAX_GAP_MINUTES

    @property
    def gap(self) -> dt.timedelta:
        return dt.timedelta(minutes=self.max_gap_minutes)


def _index_value(times: list, values: list, hour: dt.datetime, s: Settings) -> float | None:
    b0, b1 = hour, hour + HOUR
    i0, i1 = bisect.bisect_right(times, b0) - 1, bisect.bisect_right(times, b1) - 1       # dernière lecture <= borne
    if i0 < 0 or i1 <= i0:                                                               # rien avant la borne de début, ou la même lecture aux deux bornes
        return None
    if b0 - times[i0] >= s.gap or b1 - times[i1] >= s.gap:                               # la lecture d'une borne doit être dans ]borne - max_gap, borne]
        return None
    wraps = 0
    for k in range(i0 + 1, i1 + 1):
        if values[k] < values[k - 1]:                                                    # baisse : rebouclage du compteur, ou remise à zéro (heure sans valeur)
            if s.rollover is None or not 0 <= values[k] + s.rollover - values[k - 1] < s.rollover:
                return None
            wraps += 1
    return (values[i1] - values[i0] + wraps * (s.rollover or 0.0)) * s.factor


def _level_value(times: list, values: list, hour: dt.datetime, s: Settings) -> float | None:
    end = hour + HOUR
    i = bisect.bisect_right(times, end) - 1                                              # dernière lecture <= fin de l'heure
    if i < 0 or end - times[i] >= s.gap:                                                 # elle doit être dans ]fin - max_gap, fin]
        return None
    # Une sonde à ultrasons « clignote » (65 %, 69 % pendant une seconde, 65 %...) : la dernière lecture seule est un tirage au sort. On prend donc la valeur
    # centrale, médiane PONDÉRÉE PAR LA DURÉE, des dernières minutes. Avec une ou deux lectures, rien ne distingue un saut du vrai niveau : la dernière.
    held, until, start = [], end, end - LEVEL_WINDOW
    if i + 1 - bisect.bisect_right(times, start) < 3:
        return values[i] * s.factor
    while i >= 0 and until > start:
        held.append((values[i], (until - max(times[i], start)).total_seconds()))
        until, i = times[i], i - 1
    half, total = sum(d for _, d in held) / 2.0, 0.0
    for value, duration in sorted(held):
        total += duration
        if total >= half:
            break
    return value * s.factor


def _rate_value(times: list, values: list, hour: dt.datetime, s: Settings) -> float | None:
    b0, b1 = hour, hour + HOUR
    i0 = bisect.bisect_right(times, b0) - 1
    if i0 < 0 or b0 - times[i0] > s.gap:                                                 # aucune lecture récente à la borne de début
        return None
    last_read, cursor, held, integral = times[i0], b0, values[i0], 0.0
    for k in range(i0 + 1, bisect.bisect_left(times, b1)):                               # lectures strictement dans l'heure
        if times[k] - last_read > s.gap:
            return None
        integral += held * (times[k] - cursor).total_seconds()
        last_read, cursor, held = times[k], times[k], values[k]
    if b1 - last_read > s.gap:
        return None
    integral += held * (b1 - cursor).total_seconds()
    return integral / 3600.0 * s.factor


def hour_value(times: list, values: list, hour: dt.datetime, s: Settings) -> float | None:
    """Valeur de l'heure UTC `hour` (début, alignée) d'après les lectures triées (`times` en UTC, `values` parallèle), ou None : heure incomplète, remise à
    zéro, résultat négatif ou non fini. Voir l'en-tête du module pour les règles."""
    if s.nature == LEVEL:
        value = _level_value(times, values, hour, s)
    else:
        value = _index_value(times, values, hour, s) if s.nature == "index" else _rate_value(times, values, hour, s)
    if value is None or not math.isfinite(value) or value < 0:
        return None
    return value + 0.0                                                                   # -0.0 -> 0.0


def silence_values(times: list, values: list, s: Settings, low: int, high: int) -> dict[int, float]:
    """Compteur d'index resté silencieux : consommation MOYENNE des heures de rang [low, high[ situées entre deux lectures : {rang: quantité par heure}.

    L'index avance de la dernière lecture d'avant le silence à la première d'après : ce total est exact, seule sa répartition est inconnue ; il est donc réparti
    à parts égales sur les heures entières du silence (valeur ESTIMÉE, qualité 1). Une heure qui a sa propre lecture juste après une autre n'est pas concernée.
    Baisse sans `rollover` (remise à zéro) : rien. Silence en cours : rien, on ne sait pas encore."""
    if s.nature != "index":
        return {}
    bounds: dict[int, int] = {}                                                          # borne d'heure (rang) -> dernière lecture dans l'heure qui y finit
    for i, t in enumerate(times):
        bounds[-((-int(t.timestamp())) // 3600)] = i
    ordered = sorted(bounds)
    out: dict[int, float] = {}
    for a, b in zip(ordered, ordered[1:]):
        if b - a <= 1 or b <= low or a >= high:
            continue
        total = 0.0
        for k in range(bounds[a] + 1, bounds[b] + 1):
            step = values[k] - values[k - 1]
            if step < 0:
                if s.rollover is None:
                    total = None
                    break
                step += s.rollover
            total += step
        if total is not None and math.isfinite(total * s.factor):
            for rank in range(max(a, low), min(b, high)):
                out[rank] = total * s.factor / (b - a)
    return out


def influenced_ranks(t: dt.datetime, s: Settings) -> tuple[int, int]:
    """Heures (rangs, [début, fin[) dont la valeur peut dépendre d'une lecture à l'instant `t` : celles dont une borne, moins `max_gap`, atteint `t`."""
    first = -((-int((t - HOUR).timestamp())) // 3600)                                    # plafond de (t - 1 h) en heures : h >= t - 1 h
    last = int((t + s.gap).timestamp() // 3600) + 1                                      # h <= t + max_gap (borne incluse : large pour ne rien manquer)
    return first, max(first, last)


def merge_ranges(ranges) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for a, b in sorted(r for r in ranges if r[1] > r[0]):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def sensor_state(count: int, last_ts: dt.datetime | None, now: dt.datetime, stale_after_hours: int | None, max_gap_minutes: int | None = None) -> str:
    """`never` : aucune lecture reçue ; `silent` : la dernière lecture date de plus de `stale_after_hours` heures (celles de sa source, 3 h pour un niveau) ET
    de plus de `max_gap_minutes`, la durée pendant laquelle on tient sa dernière lecture pour vraie ; sinon `ok`. Une sonde qui ne parle qu'au changement est
    donc `ok` tant que cette durée n'est pas dépassée."""
    if not count or last_ts is None:
        return "never"
    limit = max(dt.timedelta(hours=stale_after_hours if stale_after_hours else 3), dt.timedelta(minutes=max_gap_minutes or 0))
    return "silent" if now - last_ts > limit else "ok"


# ============================================================================ capteurs
@dataclasses.dataclass
class SensorInfo:
    sensor_id: int
    code: str
    flow_id: int | None
    flow_code: str | None
    settings: Settings
    source_ids: list[int]
    reason: str | None            # None = ingérable ; sinon le motif de refus des lectures (`REJECT_REASONS`)
    entity_code: str | None = None      # capteur de niveau : le stock et sa ressource
    resource_code: str | None = None

    @property
    def kind(self) -> str:
        return "flow" if self.flow_id is not None else "level"


def settings_of(row: dict) -> Settings:
    if row.get("flow_id") is None:                                                       # capteur de niveau : seuls `factor` et `max_gap_minutes` comptent
        return Settings(nature=LEVEL, factor=float(row["factor"]) if row.get("factor") is not None else DEFAULT_SENSOR_FACTOR, rollover=None,
                        max_gap_minutes=row.get("max_gap_minutes") or DEFAULT_SENSOR_MAX_GAP_MINUTES)
    return Settings(nature=row.get("nature") or DEFAULT_SENSOR_NATURE, factor=float(row["factor"]) if row.get("factor") is not None else DEFAULT_SENSOR_FACTOR,
                    rollover=None if row.get("rollover") is None else float(row["rollover"]),
                    max_gap_minutes=row.get("max_gap_minutes") or DEFAULT_SENSOR_MAX_GAP_MINUTES)


def unusable_reason(row: dict) -> str | None:
    """Pourquoi un capteur ne reçoit pas de lectures (`not_ingestable`) : simulé ; capteur de flux prévu, en défaut ou retiré, sans source capteur
    en service ou sur un flux retiré ; capteur de niveau dont le statut n'est pas `installed` / `faulty` ou dont le stock est retiré. None s'il est
    ingérable. (Un capteur de niveau en défaut reste ingérable : le stock garde son capteur, voir `storage.LEVEL_SENSOR_ACTIVE`.)"""
    if row["flow_id"] is None:                                                           # capteur de niveau d'un stock (NOTES_O.md §17.1)
        if row["protocol"] == "simulated" or row["status"] not in LEVEL_INGESTABLE_STATUSES or not row.get("entity_code") \
                or not row.get("entity_active"):
            return "not_ingestable"
        return None
    if row["protocol"] == "simulated" or row["status"] in FLOW_REFUSED_STATUSES or not row["source_ids"] or not row["flow_active"]:
        return "not_ingestable"
    return None


_SENSOR_SQL = """SELECT s.sensor_id, s.code, s.flow_id, f.code AS flow_code, COALESCE(f.active, FALSE) AS flow_active, s.protocol, s.status,
                        s.nature, s.factor, s.rollover, s.max_gap_minutes, s.entity_code, s.resource_code, COALESCE(e.active, FALSE) AS entity_active,
                        COALESCE((SELECT array_agg(fs.source_id ORDER BY fs.priority, fs.source_id) FROM flow_source fs
                                  WHERE fs.sensor_id = s.sensor_id AND fs.kind = 'sensor' AND fs.status <> 'retired'), '{}') AS source_ids
                 FROM sensor s LEFT JOIN flow f ON f.flow_id = s.flow_id LEFT JOIN entity e ON e.code = s.entity_code"""


def _info(row: dict) -> SensorInfo:
    return SensorInfo(row["sensor_id"], row["code"], row["flow_id"], row["flow_code"], settings_of(row), list(row["source_ids"] or []), unusable_reason(row),
                      row["entity_code"], row["resource_code"])


def load_sensors(conn, codes=None, ids=None) -> dict:
    """Capteurs par code (`codes`) ou par identifiant (`ids`) : {code: SensorInfo} (par identifiant pour `ids`)."""
    if ids is not None:
        rows = _q(conn, _SENSOR_SQL + " WHERE s.sensor_id = ANY(%s::int[])", (list(ids),))
        return {r["sensor_id"]: _info(r) for r in rows}
    rows = _q(conn, _SENSOR_SQL + " WHERE s.code = ANY(%s::text[])", (list(codes),))
    return {r["code"]: _info(r) for r in rows}


# ============================================================================ réception d'un lot
def parse_ts(text) -> dt.datetime | None:
    """ISO 8601 AVEC fuseau -> instant UTC à la seconde (la fraction de seconde est ignorée) ; None si absent, illisible ou sans fuseau."""
    if not isinstance(text, str) or not text or len(text) > 64:
        return None
    try:
        value = dt.datetime.fromisoformat(text.strip())
        if value.tzinfo is None or value.utcoffset() is None:
            return None
        return value.astimezone(UTC).replace(microsecond=0)
    except (ValueError, OverflowError):
        return None


def _value_of(raw, info: SensorInfo) -> float | None:
    """Valeur numérique reçue : un nombre JSON fini (ni booléen ni texte) ; un index n'est jamais négatif et reste sous son rebouclage ; un niveau n'est
    jamais négatif."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    try:
        value = float(raw)
    except OverflowError:
        return None
    if not math.isfinite(value):
        return None
    if info.settings.nature == LEVEL and value < 0:
        return None
    if info.settings.nature == "index":
        if value < 0 or (info.settings.rollover is not None and value >= info.settings.rollover):
            return None
    return value


def ingest_batch(conn, readings: list, now: dt.datetime) -> dict:
    """Reçoit un lot de lectures `{sensor, ts, value}` : `{accepted, duplicates, updated, rejected: [{index, sensor, reason}]}`.

    Idempotent : même (capteur, instant, valeur) = `duplicates` sans écriture ; même instant et autre valeur = `updated` ; une lecture invalide est refusée
    seule, les autres sont acceptées. À appeler dans UNE transaction (lecture, agrégation et référence se valident ensemble). Le lot ne doit pas dépasser MAX_BATCH."""
    result: dict = {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": []}
    codes = {r["sensor"] for r in readings if isinstance(r, dict) and isinstance(r.get("sensor"), str)}
    sensors = load_sensors(conn, codes) if codes else {}
    oldest, newest = now - MAX_AGE, now + FUTURE_TOLERANCE
    valid: list[tuple[int, SensorInfo, dt.datetime, float]] = []

    def reject(index, raw, reason):
        shown = raw.get("sensor") if isinstance(raw, dict) else None
        result["rejected"].append({"index": index, "sensor": shown[:MAX_ECHO] if isinstance(shown, str) else None, "reason": reason})

    for index, raw in enumerate(readings):
        info = sensors.get(raw.get("sensor")) if isinstance(raw, dict) and isinstance(raw.get("sensor"), str) else None
        if info is None:
            reject(index, raw, "unknown_sensor")
        elif info.reason is not None:
            reject(index, raw, info.reason)
        elif (ts := parse_ts(raw.get("ts"))) is None:
            reject(index, raw, "bad_ts")
        elif ts > newest:
            reject(index, raw, "future_ts")
        elif ts < oldest:
            reject(index, raw, "too_old")
        elif (value := _value_of(raw.get("value"), info)) is None:
            reject(index, raw, "bad_value")
        else:
            valid.append((index, info, ts, value))
    if not valid:
        return result

    ids = sorted({info.sensor_id for _, info, _, _ in valid})
    _x(conn, "SELECT sensor_id FROM sensor WHERE sensor_id = ANY(%s::int[]) ORDER BY sensor_id FOR NO KEY UPDATE", (ids,))     # un seul lot à la fois par capteur
    previous_last = {r["sensor_id"]: r["last"] for r in _q(
        conn, "SELECT sensor_id, max(ts) AS last FROM sensor_reading WHERE sensor_id = ANY(%s::int[]) GROUP BY sensor_id", (ids,))}
    keys = sorted({(info.sensor_id, ts) for _, info, ts, _ in valid})
    stored = {(r["sensor_id"], _utc(r["ts"])): r["value"] for r in _q(
        conn, """SELECT r.sensor_id, r.ts, r.value FROM sensor_reading r JOIN unnest(%s::int[], %s::timestamptz[]) AS k(sensor_id, ts)
                 ON k.sensor_id = r.sensor_id AND k.ts = r.ts""", ([k[0] for k in keys], [k[1] for k in keys]))}

    final: dict[tuple[int, dt.datetime], float] = {}                 # valeur finale de chaque (capteur, instant) à écrire
    changed: dict[int, list[dt.datetime]] = defaultdict(list)
    state = dict(stored)
    for _, info, ts, value in valid:
        key = (info.sensor_id, ts)
        if key not in state:
            result["accepted"] += 1
        elif state[key] == value:
            result["duplicates"] += 1
            continue
        else:
            result["updated"] += 1
        state[key] = value
        final[key] = value
    for (sensor_id, ts), value in final.items():
        if stored.get((sensor_id, ts)) != value:
            changed[sensor_id].append(ts)
    if final:
        items = sorted(final.items())
        _x(conn, """INSERT INTO sensor_reading (sensor_id, ts, value, received_at)
                    SELECT k.sensor_id, k.ts, k.value, %s::timestamptz FROM unnest(%s::int[], %s::timestamptz[], %s::float8[]) AS k(sensor_id, ts, value)
                    ON CONFLICT (sensor_id, ts) DO UPDATE SET value = EXCLUDED.value, received_at = EXCLUDED.received_at""",
           (now, [k[0] for k, _ in items], [k[1] for k, _ in items], [v for _, v in items]))
    by_id = {info.sensor_id: info for _, info, _, _ in valid}
    ranges = {}
    for sensor_id, times in changed.items():
        info = by_id[sensor_id]
        found = [influenced_ranks(t, info.settings) for t in times]
        around = _q(conn, """SELECT (SELECT max(ts) FROM sensor_reading WHERE sensor_id = %s AND ts < %s) AS before,
                                    (SELECT min(ts) FROM sensor_reading WHERE sensor_id = %s AND ts > %s) AS after""",
                    (sensor_id, min(times), sensor_id, max(times)))[0]
        found.append((_rank(around["before"] or min(times)), _rank(around["after"] or max(times)) + 1))     # les silences voisins changent aussi de pente
        last = previous_last.get(sensor_id)
        if last is not None:                                          # rattrapage : les heures terminées depuis la lecture précédente
            found.append((_rank(last), _rank(now)))
        ranges[sensor_id] = found
    aggregate(conn, by_id, ranges, now)
    return result


# ============================================================================ écriture des valeurs horaires
def _compute_hours(conn, info: SensorInfo, ranges, now: dt.datetime) -> tuple[dict, tuple[dt.datetime, dt.datetime] | None]:
    """Valeurs recalculées des heures `ranges` (rangs [début, fin[, bornées aux heures TERMINÉES) : ({heure: (valeur, qualité) ou None}, [début, fin[ ou None).
    Qualité 0 = mesurée ; 1 = moyenne d'un silence entre deux lectures (`silence_values`)."""
    limit = _rank(now)                                                # heures terminées : rang < rang de l'heure courante
    merged = merge_ranges((a, min(b, limit)) for a, b in ranges)
    if not merged:
        return {}, None
    s = info.settings
    low, high = _hour_of(merged[0][0]), _hour_of(merged[-1][1])       # [low, high[ : heures à recalculer
    rows = _q(conn, """SELECT ts, value FROM sensor_reading WHERE sensor_id = %(s)s
                         AND ts >= COALESCE((SELECT max(ts) FROM sensor_reading WHERE sensor_id = %(s)s AND ts < %(a)s), %(a)s)
                         AND ts <= COALESCE((SELECT min(ts) FROM sensor_reading WHERE sensor_id = %(s)s AND ts > %(b)s), %(b)s) ORDER BY ts""",
              {"s": info.sensor_id, "a": low - s.gap, "b": high})
    times, values = [_utc(r["ts"]) for r in rows], [r["value"] for r in rows]
    computed = {}
    silent = silence_values(times, values, s, merged[0][0], merged[-1][1])
    for a, b in merged:
        for rank in range(a, b):
            value = hour_value(times, values, _hour_of(rank), s) if rank not in silent else None
            computed[_hour_of(rank)] = (silent[rank], 1) if rank in silent else None if value is None else (value, 0)
    return computed, (low, high)


def _settle_level(conn, info: SensorInfo, computed: dict) -> list[dt.datetime]:
    """Écrit les niveaux de fin d'heure d'un capteur de niveau dans `storage_reading` (origin `sensor`) ; retourne les heures dont la ligne a changé.
    Une ligne `manual` n'est jamais touchée ; une ligne `simulated` est remplacée par la mesure réelle ; une heure sans valeur perd sa ligne `sensor`."""
    if not computed:
        return []
    hours = sorted(computed)
    existing = {_utc(r["ts"]): (r["level"], r["origin"]) for r in _q(
        conn, """SELECT ts, level, origin FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND ts >= %s AND ts <= %s""",
        (info.entity_code, info.resource_code, hours[0], hours[-1]))}
    upsert = [h for h in hours if computed[h] is not None and existing.get(h, (None, None))[1] != "manual"
              and existing.get(h) != (computed[h], ORIGIN)]
    delete = [h for h in hours if computed[h] is None and existing.get(h, (None, None))[1] == ORIGIN]
    if delete:
        _x(conn, "DELETE FROM storage_reading WHERE entity_code = %s AND resource_code = %s AND origin = %s AND ts = ANY(%s::timestamptz[])",
           (info.entity_code, info.resource_code, ORIGIN, delete))
    if upsert:
        _x(conn, """INSERT INTO storage_reading AS r (entity_code, resource_code, ts, level, origin)
                    SELECT %s, %s, k.ts, k.level, %s FROM unnest(%s::timestamptz[], %s::float8[]) AS k(ts, level)
                    ON CONFLICT (entity_code, resource_code, ts) DO UPDATE SET level = EXCLUDED.level, origin = EXCLUDED.origin
                    WHERE r.origin <> 'manual'""",
           (info.entity_code, info.resource_code, ORIGIN, upsert, [computed[h] for h in upsert]))
    return sorted(set(upsert) | set(delete))


def _settle_sensor(conn, info: SensorInfo, ranges, now: dt.datetime) -> tuple[list[dt.datetime], tuple[dt.datetime, dt.datetime] | None]:
    """Recalcule les heures `ranges` (rangs [début, fin[, bornées aux heures TERMINÉES) d'un capteur et écrit les lignes qui changent dans `flow_source_value`
    de ses sources ; retourne (heures dont la ligne a changé, étendue [début, fin[ des heures recalculées ou None))."""
    computed, span = _compute_hours(conn, info, ranges, now)
    if span is None:
        return [], None
    low, high = span
    if info.kind == LEVEL:
        return _settle_level(conn, info, {h: None if v is None else v[0] for h, v in computed.items()}), span
    changed: set[dt.datetime] = set()
    for source_id in info.source_ids:
        existing = {_utc(r["ts"]): (r["quantity"], r["quality"]) for r in _q(
            conn, "SELECT ts, quantity, quality FROM flow_source_value WHERE source_id = %s AND ts >= %s AND ts < %s AND origin = %s",
            (source_id, low, high, ORIGIN))}
        upsert = sorted(h for h, v in computed.items() if v is not None and existing.get(h) != v)
        delete = sorted(h for h, v in computed.items() if v is None and h in existing)
        if delete:
            _x(conn, "DELETE FROM flow_source_value WHERE source_id = %s AND origin = %s AND ts = ANY(%s::timestamptz[])",
               (source_id, ORIGIN, delete))
        if upsert:
            _x(conn, """INSERT INTO flow_source_value AS v (source_id, ts, quantity, quality, origin)
                        SELECT %s::int, k.ts, k.quantity, k.quality, %s::text FROM unnest(%s::timestamptz[], %s::float8[], %s::smallint[]) AS k(ts, quantity, quality)
                        ON CONFLICT (source_id, ts) DO UPDATE SET quantity = EXCLUDED.quantity, quality = EXCLUDED.quality, origin = EXCLUDED.origin""",
               (source_id, ORIGIN, upsert, [computed[h][0] for h in upsert], [computed[h][1] for h in upsert]))
        changed.update(upsert)
        changed.update(delete)
    return sorted(changed), (low, high)


def aggregate(conn, infos: dict, ranges_by_sensor: dict, now: dt.datetime) -> dict:
    """Agrège les heures demandées de chaque capteur puis rejoue la valeur de référence des flux touchés (`sources.refresh_all`, sur la fenêtre modifiée) ;
    pour un capteur de niveau : détection des pleins et tarifs dérivés du stock (`storage.detect_refills` / `rebuild_fill_tariffs`).
    `infos` : {sensor_id: SensorInfo} ; `ranges_by_sensor` : {sensor_id: [(rang_début, rang_fin), ...]}.
    Retourne {"hours": heures modifiées, "flows": flux rafraîchis, "refills": pleins nouvellement détectés}."""
    from . import sources, storage
    touched: dict[str, list[tuple[dt.datetime, dt.datetime]]] = defaultdict(list)
    levels: list[tuple[dt.datetime, dt.datetime]] = []
    stocks: dict[tuple[str, str], dt.datetime] = {}
    total = 0
    for sensor_id, ranges in sorted(ranges_by_sensor.items()):
        info = infos[sensor_id]
        hours, span = _settle_sensor(conn, info, ranges, now)
        total += len(hours)
        if info.kind == LEVEL:
            if span is not None:                   # même si aucun niveau ne change : une lecture identique met fin à un silence
                key = (info.entity_code, info.resource_code)
                stocks[key] = min(span[0], stocks.get(key, span[0]))
                levels.append(span)
        elif hours and info.flow_code:
            touched[info.flow_code].append(span)
    refills: list[int] = []
    for (entity, resource), since in sorted(stocks.items()):
        found = storage.sync_refills(conn, entity, resource, since=since)
        storage.rebuild_fill_tariffs(conn, entity, resource)
        refills.extend(found["created"])
        if found["first"] is not None:             # plein confirmé (ou retiré) après coup : la consommation est recalculée depuis la hausse
            levels.append((found["first"], since + HOUR))
    if stocks:                                     # un niveau a changé : les flux estimés par le bilan de ce stock sont recalculés
        for code in sources.balance_flow_codes(conn, stocks):
            touched[code].extend(levels)
    if touched:                                    # toute l'étendue recalculée : les heures SANS valeur de capteur y basculent aussi sur la source suivante
        every = [edge for spans in touched.values() for span in spans for edge in span]
        # ... mais jamais avant la première donnée réelle de l'usine : l'heure qui précède la première lecture n'a pas de valeur de capteur, et une
        # estimation sans entrée (profil, débit fixe) y produirait une valeur et une bascule inventées.
        first = sources.first_real_hour(conn)
        start = max(min(every), first) if first is not None else None
        if start is not None and start < max(every):
            sources.refresh_all(conn, start, max(every), now=now, flow_codes=sorted(touched))
    return {"hours": total, "flows": sorted(touched), "refills": refills}


def settle_levels(conn, now: dt.datetime) -> dict:
    """Écrit les niveaux des heures terminées depuis la dernière lecture de chaque capteur de niveau, tant que cette lecture est assez récente (`max_gap_minutes`).

    Une sonde qui ne parle qu'au changement n'envoie rien pendant qu'un niveau est stable : sans cette passe (planificateur, chaque heure), la courbe et les
    bilans de stock attendraient sa prochaine lecture. À appeler dans une transaction."""
    rows = _q(conn, """SELECT s.sensor_id, max(r.ts) AS last FROM sensor s JOIN sensor_reading r ON r.sensor_id = s.sensor_id
                       WHERE s.flow_id IS NULL GROUP BY s.sensor_id""")
    if not rows:
        return {"hours": 0, "flows": [], "refills": []}
    _x(conn, "SELECT sensor_id FROM sensor WHERE sensor_id = ANY(%s::int[]) ORDER BY sensor_id FOR NO KEY UPDATE", ([r["sensor_id"] for r in rows],))
    infos = {k: v for k, v in load_sensors(conn, ids=[r["sensor_id"] for r in rows]).items() if v.reason is None}
    ranges = {r["sensor_id"]: [(_rank(r["last"]), min(_rank(now), _rank(r["last"] + infos[r["sensor_id"]].settings.gap) + 1))]
              for r in rows if r["sensor_id"] in infos}
    return aggregate(conn, infos, ranges, now)


def recompute_window(conn, start: dt.datetime, now: dt.datetime) -> dict:
    """Rejoue depuis `start` les lectures de tous les capteurs réels : valeurs horaires, niveaux, pleins, bilans (`flowmon evaluate`). Dans une transaction."""
    ids = [r["sensor_id"] for r in _q(conn, "SELECT DISTINCT sensor_id FROM sensor_reading WHERE ts >= %s", (start,))]
    if not ids:
        return {"hours": 0, "flows": [], "refills": []}
    infos = {k: v for k, v in load_sensors(conn, ids=ids).items() if v.reason is None}
    return aggregate(conn, infos, {k: [(_rank(start), _rank(now))] for k in infos}, now)


def recompute_sensors(conn, sensor_ids, now: dt.datetime) -> dict:
    """Recalcule TOUTES les heures terminées d'un capteur d'après ses lectures (après un changement de `nature`, `factor`, `rollover` ou `max_gap_minutes`),
    capteurs de niveau compris (`storage_reading`)."""
    infos = load_sensors(conn, ids=list(sensor_ids))
    ranges = {}
    for sensor_id, info in infos.items():
        first = _q(conn, "SELECT min(ts) AS first FROM sensor_reading WHERE sensor_id = %s", (sensor_id,))[0]["first"]
        if first is not None and info.reason is None:
            ranges[sensor_id] = [(influenced_ranks(_utc(first), info.settings)[0], _rank(now))]    # une lecture pile à l'heure donne aussi le niveau de l'heure qui finit
    return aggregate(conn, infos, ranges, now)
