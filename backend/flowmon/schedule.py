"""Horaires d'ouverture de l'usine (NOTES_M.md §5.1) : tableau hebdomadaire + fermetures / ouvertures exceptionnelles.

Tout est en heures LOCALES du site (`site.timezone`), fins exclues, sans passage de minuit (un poste de nuit s'écrit en deux
intervalles sur deux jours : « 22:00 » -> « 24:00 » puis « 00:00 » -> « 06:00 »).

* Logique PURE (sans base) : `Schedule` (`is_open`, `hour_state`, `closure_on`), validation (`normalize_weekly`, `normalize_closures`),
  lecture du fichier d'usine (`from_file_site`) et conversions API <-> modèle. Testable sans PostgreSQL.
* Base : `load_schedule(conn)`, `save_schedule(conn, ...)` (enregistrement depuis l'application : origine `app`) et `apply_file_schedule(cur, site)`
  (chargement du fichier : origine `file`, n'écrase JAMAIS ce qui a été enregistré dans l'application).

Sans horaires déclarés (aucun intervalle), `is_open` répond None : les règles qui en dépendent sont inactives, le site n'est jamais « toujours fermé ».
Une ouverture exceptionnelle (`kind: open`) ouvre le site toute la journée ; une fermeture (`kind: closed`) le ferme toute la journée et l'emporte.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from psycopg.rows import dict_row

WEEKDAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")        # clés du fichier d'usine -> jours ISO 1..7
CLOSURE_KINDS = ("closed", "open")
DAY_MINUTES = 24 * 60
MAX_INTERVALS_PER_DAY = 8
MAX_CLOSURES = 400
MAX_LABEL = 120
_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")
_INTERVAL = re.compile(r"^\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\s*$")


class ScheduleError(Exception):
    """Horaires invalides : `errors` liste tous les problèmes (messages en français, comme `flowmon check-config`)."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("Horaires invalides : " + " ; ".join(self.errors))


# ============================================================================ heures « HH:MM »
def parse_hhmm(text) -> int | None:
    """« 06:30 » -> 390 minutes depuis minuit ; « 24:00 » -> 1440 (fin de journée) ; texte invalide -> None."""
    match = _HHMM.match(text.strip()) if isinstance(text, str) else None
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if minutes > 59 or hours > 24 or (hours == 24 and minutes != 0):
        return None
    return hours * 60 + minutes


def format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


# ============================================================================ validation
def _day_intervals(items, where: str, errors: list) -> list[tuple[int, int]]:
    """Liste d'intervalles d'un jour -> [(début, fin)] en minutes, triés. `items` : [["06:00","22:00"], ...] (API) ou ["06:00-22:00", ...] (fichier)."""
    if items is None:
        return []
    if not isinstance(items, (list, tuple)):
        errors.append(f"{where} : liste d'intervalles attendue")
        return []
    out = []
    for item in items:
        if isinstance(item, str):
            match = _INTERVAL.match(item)
            pair = (match.group(1), match.group(2)) if match else None
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            pair = (item[0], item[1])
        else:
            pair = None
        a, b = (parse_hhmm(pair[0]), parse_hhmm(pair[1])) if pair else (None, None)
        if a is None or b is None:
            errors.append(f"{where} : intervalle illisible {item!r} (attendu « HH:MM-HH:MM », de 00:00 à 24:00)")
        elif a >= b:
            errors.append(f"{where} : l'intervalle {format_hhmm(a)}-{format_hhmm(b)} doit commencer avant de finir (pas de passage de minuit : deux intervalles sur deux jours)")
        else:
            out.append((a, b))
    out.sort()
    if len(out) > MAX_INTERVALS_PER_DAY:
        errors.append(f"{where} : {MAX_INTERVALS_PER_DAY} intervalles au plus par jour")
    for (a1, b1), (a2, b2) in zip(out, out[1:]):
        if a2 < b1:
            errors.append(f"{where} : les intervalles {format_hhmm(a1)}-{format_hhmm(b1)} et {format_hhmm(a2)}-{format_hhmm(b2)} se chevauchent")
    return out


def normalize_weekly(weekly, errors: list | None = None) -> dict[int, list[tuple[int, int]]]:
    """Tableau hebdomadaire -> {1..7: [(début, fin) en minutes]}. Clés acceptées : « 1 »..« 7 » / 1..7 (API) ou mon..sun (fichier). Jours absents = fermés.

    Sans `errors`, lève ScheduleError à la première série d'erreurs."""
    problems: list[str] = [] if errors is None else errors
    result: dict[int, list[tuple[int, int]]] = {d: [] for d in range(1, 8)}
    if weekly is None:
        weekly = {}
    if not isinstance(weekly, dict):
        problems.append("horaires : dictionnaire jour -> intervalles attendu")
    else:
        for key, items in weekly.items():
            text = str(key).strip().lower()
            if text in WEEKDAY_KEYS:
                day = WEEKDAY_KEYS.index(text) + 1
            elif text.isdigit() and 1 <= int(text) <= 7:
                day = int(text)
            else:
                problems.append(f"horaires : jour inconnu {key!r} (attendu 1 à 7, ou {', '.join(WEEKDAY_KEYS)})")
                continue
            result[day] = _day_intervals(items, f"horaires, jour {day}", problems)
    if errors is None and problems:
        raise ScheduleError(problems)
    return result


@dataclass(frozen=True)
class Closure:
    date_from: dt.date
    date_to: dt.date
    label: str = ""
    kind: str = "closed"
    id: int | None = None

    def covers(self, day: dt.date) -> bool:
        return self.date_from <= day <= self.date_to


def _as_date(value) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def normalize_closures(items, errors: list | None = None) -> list[Closure]:
    """Fermetures / ouvertures exceptionnelles -> liste de `Closure` triée par date. Clés : `from`, `to`, `label`, `kind` (`closed` par défaut), `id` facultatif.

    Dates incluses ; les périodes peuvent se recouper (la plus courte l'emporte, voir `Schedule.closure_on`). Sans `errors`, lève ScheduleError."""
    problems: list[str] = [] if errors is None else errors
    out: list[Closure] = []
    if items is None:
        items = []
    if not isinstance(items, (list, tuple)):
        problems.append("fermetures : liste attendue")
        items = []
    if len(items) > MAX_CLOSURES:
        problems.append(f"fermetures : {MAX_CLOSURES} au plus")
        items = items[:MAX_CLOSURES]
    for i, item in enumerate(items):
        where = f"fermetures[{i}]"
        if not isinstance(item, dict):
            problems.append(f"{where} : dictionnaire attendu")
            continue
        start, end = _as_date(item.get("from")), _as_date(item.get("to", item.get("from")))
        kind = item.get("kind") or "closed"
        label = item.get("label") or ""
        if start is None or end is None:
            problems.append(f"{where} : dates `from` / `to` invalides (attendu AAAA-MM-JJ)")
            continue
        if end < start:
            problems.append(f"{where} : `to` ({end}) précède `from` ({start})")
            continue
        if kind not in CLOSURE_KINDS:
            problems.append(f"{where} : `kind` doit valoir {' ou '.join(CLOSURE_KINDS)}")
            continue
        if not isinstance(label, str) or len(label) > MAX_LABEL:
            problems.append(f"{where} : `label` : texte de {MAX_LABEL} caractères au plus")
            continue
        ident = item.get("id")
        out.append(Closure(start, end, label.strip(), kind, ident if isinstance(ident, int) and not isinstance(ident, bool) else None))
    out.sort(key=lambda c: (c.date_from, c.date_to))     # des périodes qui se recoupent sont ACCEPTÉES (un férié dans une fermeture annuelle) : voir `closure_on`
    if errors is None and problems:
        raise ScheduleError(problems)
    return out


def validate_site_schedule(site: dict) -> list[str]:
    """Erreurs de `site.hours` et `site.closures` du fichier d'usine (liste vide = valide ; clés absentes = horaires non déclarés)."""
    errors: list[str] = []
    if site.get("hours") is not None:
        normalize_weekly(site["hours"], errors)
    if site.get("closures") is not None:
        normalize_closures(site["closures"], errors)
    return errors


# ============================================================================ le calendrier
@dataclass
class Schedule:
    """Horaires d'un site. `weekly` : {1..7: [(début, fin) en minutes depuis minuit local]}. Aucun intervalle = non déclaré."""

    tz: ZoneInfo
    weekly: dict[int, list[tuple[int, int]]] = field(default_factory=lambda: {d: [] for d in range(1, 8)})
    closures: list[Closure] = field(default_factory=list)
    _hours: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def declared(self) -> bool:
        return any(self.weekly.get(d) for d in range(1, 8))

    def closure_on(self, day: dt.date) -> Closure | None:
        """Fermeture ou ouverture exceptionnelle qui couvre ce jour local (None = jour ordinaire).

        Si plusieurs périodes couvrent le jour (un férié dans une fermeture annuelle), la plus COURTE l'emporte (c'est la plus précise) ;
        à durée égale, l'ouverture exceptionnelle l'emporte sur la fermeture, puis la plus récemment commencée."""
        covering = [c for c in self.closures if c.covers(day)]
        if not covering:
            return None
        return min(covering, key=lambda c: ((c.date_to - c.date_from).days, c.kind == "closed", -c.date_from.toordinal()))

    def is_closed_day(self, day: dt.date) -> bool:
        """Jour de fermeture DÉCLARÉ (arrêt planifié) : les règles de consommation anormale l'ignorent."""
        c = self.closure_on(day)
        return c is not None and c.kind == "closed"

    def _open_minutes(self, day: dt.date, a: int, b: int) -> int:
        """Minutes ouvertes dans [a, b[ (minutes locales du jour `day`)."""
        if b <= a:
            return 0
        c = self.closure_on(day)
        if c is not None:
            return 0 if c.kind == "closed" else b - a
        return sum(max(0, min(b, e) - max(a, s)) for s, e in self.weekly.get(day.isoweekday(), ()))

    def is_open(self, ts: dt.datetime) -> bool | None:
        """Le site est-il ouvert à l'instant `ts` (date avec fuseau) ? None = horaires non déclarés."""
        if not self.declared:
            return None
        local = ts.astimezone(self.tz)
        minute = local.hour * 60 + local.minute
        return self._open_minutes(local.date(), minute, minute + 1) > 0

    def open_minutes(self, hour_start: dt.datetime) -> int | None:
        """Minutes d'ouverture (0..60) pendant l'heure qui commence à `hour_start` ; None = horaires non déclarés."""
        if not self.declared:
            return None
        got = self._hours.get(hour_start)
        if got is None:
            local = hour_start.astimezone(self.tz)
            m0 = local.hour * 60 + local.minute
            end = m0 + 60
            got = self._open_minutes(local.date(), m0, min(end, DAY_MINUTES))
            if end > DAY_MINUTES:
                got += self._open_minutes(local.date() + dt.timedelta(days=1), 0, end - DAY_MINUTES)
            self._hours[hour_start] = got
        return got

    def hour_state(self, hour_start: dt.datetime) -> str | None:
        """`open` (ouvert toute l'heure), `closed` (fermé toute l'heure), `partial` (ouverture ou fermeture dans l'heure), None = non déclaré."""
        minutes = self.open_minutes(hour_start)
        if minutes is None:
            return None
        return "closed" if minutes == 0 else ("open" if minutes >= 60 else "partial")

    def local_day(self, ts: dt.datetime) -> dt.date:
        return ts.astimezone(self.tz).date()

    # ------------------------------------------------------------------ conversions
    def to_api(self) -> dict:
        """Forme de `GET /site/schedule` (sans `declared`, ajouté par la route)."""
        return {"timezone": self.tz.key,
                "weekly": {str(d): [[format_hhmm(a), format_hhmm(b)] for a, b in self.weekly.get(d, ())] for d in range(1, 8)},
                "closures": [{"id": c.id, "from": c.date_from.isoformat(), "to": c.date_to.isoformat(), "label": c.label, "kind": c.kind}
                             for c in self.closures],
                "declared": self.declared}


def from_file_site(site: dict) -> tuple[dict[int, list[tuple[int, int]]], list[Closure]]:
    """(horaires, fermetures) du bloc `site` d'un fichier d'usine validé."""
    return normalize_weekly(site.get("hours")), normalize_closures(site.get("closures"))


def make_schedule(tz, weekly=None, closures=None) -> Schedule:
    """Fabrique pour les tests et le code : `weekly` au format fichier / API, `closures` en dictionnaires."""
    zone = tz if isinstance(tz, ZoneInfo) else ZoneInfo(tz)
    return Schedule(zone, normalize_weekly(weekly), normalize_closures(closures))


# ============================================================================ base de données
def _rows(conn, sql, params=()):
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def load_schedule(conn) -> Schedule | None:
    """Horaires du site en base ; None si la base n'a pas d'usine."""
    site = _rows(conn, "SELECT timezone, schedule_origin FROM site")
    if not site:
        return None
    weekly: dict[int, list[tuple[int, int]]] = {d: [] for d in range(1, 8)}
    for r in _rows(conn, """SELECT weekday, to_char(start_time, 'HH24:MI') AS s, to_char(end_time, 'HH24:MI') AS e
                            FROM site_hours ORDER BY weekday, start_time"""):
        weekly[r["weekday"]].append((parse_hhmm(r["s"]), parse_hhmm(r["e"])))
    closures = [Closure(r["date_from"], r["date_to"], r["label"], r["kind"], r["closure_id"]) for r in _rows(
        conn, "SELECT closure_id, date_from, date_to, label, kind FROM site_closure ORDER BY date_from, date_to")]
    return Schedule(ZoneInfo(site[0]["timezone"]), weekly, closures)


def schedule_origin(conn) -> str | None:
    rows = _rows(conn, "SELECT schedule_origin FROM site")
    return rows[0]["schedule_origin"] if rows else None


def _write(conn, weekly, closures, origin: str) -> None:
    conn.execute("DELETE FROM site_hours")
    conn.execute("DELETE FROM site_closure")
    for day in range(1, 8):
        for a, b in weekly.get(day, ()):
            conn.execute("INSERT INTO site_hours (weekday, start_time, end_time) VALUES (%s, %s::time, %s::time)",
                         (day, format_hhmm(a), format_hhmm(b)))
    for c in closures:
        conn.execute("INSERT INTO site_closure (date_from, date_to, label, kind, origin) VALUES (%s, %s, %s, %s, %s)",
                     (c.date_from, c.date_to, c.label, c.kind, origin))


def save_schedule(conn, weekly, closures) -> Schedule:
    """Remplace tout (enregistrement depuis l'application) : origine `app`, le fichier d'usine n'y touche plus. `weekly` / `closures` déjà normalisés.
    À appeler dans une transaction."""
    _write(conn, weekly, closures, "app")
    conn.execute("UPDATE site SET schedule_origin = 'app'")
    return load_schedule(conn)


def apply_file_schedule(conn, site: dict) -> dict:
    """Chargement du fichier d'usine : remplace horaires et fermetures SAUF si l'application les a enregistrés (`site.schedule_origin = 'app'`).

    Un fichier sans `hours` ni `closures` vide ce qui venait du fichier (les horaires redeviennent « non déclarés »). Retourne un résumé pour le CLI."""
    if schedule_origin(conn) == "app":
        return {"kept_app": True, "intervals": 0, "closures": 0}
    weekly, closures = from_file_site(site)
    _write(conn, weekly, closures, "file")
    return {"kept_app": False, "intervals": sum(len(v) for v in weekly.values()), "closures": len(closures)}
