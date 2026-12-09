"""Un PASSAGE du collecteur : pour chaque entité, les lectures réelles depuis son curseur, envoyées à flowmon par lots, curseur avancé
seulement après la réponse de flowmon.

D'où viennent les lectures (règle « on n'invente rien ») :
* lignes de l'historique HA : (`last_changed`, état) et (`last_updated`, état) — instants où HA a reçu cette valeur ;
* état courant (websocket) : (`last_reported`, état) — dernier rapport du capteur, même sans changement de valeur.
Tout instant <= début de la requête d'historique est écarté (HA horodate l'état initial à l'instant de début demandé : instant fabriqué).
Un état non numérique (`unavailable`, `unknown`, texte, NaN, infini) ne donne AUCUNE lecture (jamais 0). Aucune conversion d'unité.

Curseur (par correspondance entité -> capteur, fichier JSON réécrit de façon atomique) = instant de la dernière lecture traitée par flowmon
(acceptée, déjà connue, corrigée, ou refusée pour un motif définitif : `bad_value`, `bad_ts`, `too_old`). Une lecture refusée pour un motif
qui peut se corriger (`unknown_sensor`, `not_ingestable`, `future_ts`) bloque le curseur juste avant elle : elle sera renvoyée au passage
suivant (dans la limite du rattrapage). Un lot qui n'a pas abouti (réseau, 5xx) n'avance rien. Renvoyer une lecture est sans danger
(flowmon la compte en `duplicates`).
Réserve (`pending`) : chaque `last_reported` vu est gardé dans le fichier jusqu'à confirmation par flowmon, car l'historique de HA ne le garde
pas ; une coupure d'Internet ne perd donc pas ces rapports. Un arrêt du collecteur (ou du Pi), lui, perd les rapports sans changement de
valeur reçus pendant l'arrêt (seuls les changements restent dans l'historique).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import os
from collections import Counter, defaultdict
from pathlib import Path

from .homeassistant import HAError
from .logs import log
from .sender import SendError
from .settings import Mapping, Settings

UTC = dt.timezone.utc
RETRYABLE = ("unknown_sensor", "not_ingestable", "future_ts")
STATE_VERSION = 1


# ============================================================================ lectures (fonctions pures)
def parse_ts(text) -> dt.datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if value.tzinfo is None:
        return None                      # HA donne toujours un fuseau ; sans fuseau, on ne devine pas
    return value.astimezone(UTC)


def numeric(state) -> float | None:
    """Valeur d'un état HA, ou None : `unavailable`, `unknown`, vide, texte, NaN, infini. Jamais 0 par défaut."""
    if isinstance(state, bool) or state is None:
        return None
    try:
        value = float(state)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def extract_readings(rows, live: dict | None, start: dt.datetime) -> list[tuple[dt.datetime, float]]:
    """Lectures (instant UTC, valeur) triées, un instant au plus une fois, toutes strictement après `start`."""
    found: dict[dt.datetime, float] = {}
    candidates = []
    for row in rows or ():
        for key in ("last_changed", "last_updated"):
            candidates.append((row.get(key), row.get("state")))
    if live:
        candidates.append((live.get("last_reported"), live.get("state")))
    for raw_ts, raw_state in candidates:
        ts, value = parse_ts(raw_ts), numeric(raw_state)
        if ts is None or value is None or ts <= start:
            continue
        found[ts] = value
    return sorted(found.items())


# ============================================================================ curseurs
class State:
    """Fichier des curseurs : {"version": 1, "cursors": {clé: ISO}, "pending": {clé: [[ISO, valeur], ...]}, "units": {entité: unité vue}}.

    `pending` : les derniers rapports (`last_reported`) vus par le collecteur et pas encore confirmés par flowmon. L'historique de HA ne les
    garde pas : sans cette réserve, une coupure d'Internet les perdrait (seuls les changements de valeur seraient rattrapés)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.cursors: dict[str, dt.datetime] = {}
        self.units: dict[str, str | None] = {}
        self.pending: dict[str, dict[dt.datetime, float]] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise SystemExit(f"fichier des curseurs illisible ({self.path}) : {exc} ; le corriger ou le supprimer (rattrapage complet)")
            for key, value in (raw.get("cursors") or {}).items():
                ts = parse_ts(value)
                if ts is not None:
                    self.cursors[key] = ts
            self.units = dict(raw.get("units") or {})
            for key, items in (raw.get("pending") or {}).items():
                for ts_text, value in items:
                    ts, number = parse_ts(ts_text), numeric(value)
                    if ts is not None and number is not None:
                        self.pending.setdefault(key, {})[ts] = number

    def prune(self, key: str, floor: dt.datetime) -> None:
        """Retire de la réserve ce que flowmon a traité (<= curseur) et ce qui dépasse le rattrapage."""
        cursor = self.cursors.get(key)
        kept = {t: v for t, v in self.pending.get(key, {}).items() if t >= floor and (cursor is None or t > cursor)}
        if kept:
            self.pending[key] = kept
        else:
            self.pending.pop(key, None)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        data = {"version": STATE_VERSION, "cursors": {k: v.isoformat() for k, v in sorted(self.cursors.items())}, "units": self.units,
                "pending": {k: [[t.isoformat(), v] for t, v in sorted(items.items())] for k, items in sorted(self.pending.items()) if items}}
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=1, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)


# ============================================================================ passage
@dataclasses.dataclass
class PassReport:
    readings: int = 0
    batches: int = 0
    accepted: int = 0
    duplicates: int = 0
    updated: int = 0
    rejected: Counter = dataclasses.field(default_factory=Counter)   # (capteur, raison) -> nombre
    skipped: list = dataclasses.field(default_factory=list)          # entités sans envoi (erreur HA, unité inattendue)
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and not self.skipped and not any(reason in RETRYABLE for _s, reason in self.rejected)


@dataclasses.dataclass
class _Progress:
    handled: list = dataclasses.field(default_factory=list)          # instants traités par flowmon
    blocked_at: dt.datetime | None = None                            # premier instant à renvoyer

    def cursor(self) -> dt.datetime | None:
        done = [t for t in self.handled if self.blocked_at is None or t < self.blocked_at]
        return max(done) if done else None


def collect(cfg: Settings, ha, state: State, now: dt.datetime, report: PassReport) -> list[tuple[Mapping, dt.datetime, float]]:
    """Lectures à envoyer, toutes correspondances confondues, triées par instant."""
    try:
        live = ha.live_states(sorted({m.entity_id for m in cfg.sensors}))
    except HAError as exc:
        log.warning("état courant illisible (%s) : ce passage n'utilise que l'historique (sans last_reported)", exc)
        live = {}
    floor = now - dt.timedelta(days=cfg.catchup_days)
    items = []
    for m in cfg.sensors:
        info = live.get(m.entity_id)
        if m.entity_id in live and info is None:
            log.error("%s : entité inconnue de Home Assistant ; rien n'est envoyé pour %s", m.entity_id, m.sensor)
            report.skipped.append(m.key)
            continue
        if info is not None:
            unit = info.get("unit")
            if m.unit is not None and unit != m.unit:
                log.error("%s : unité %r au lieu de %r attendue ; rien n'est envoyé pour %s (le collecteur ne convertit pas)",
                          m.entity_id, unit, m.unit, m.sensor)
                report.skipped.append(m.key)
                continue
            if m.entity_id in state.units and state.units[m.entity_id] != unit:
                log.warning("%s : l'unité a changé (%r -> %r) ; vérifier le facteur du capteur %s dans flowmon",
                            m.entity_id, state.units[m.entity_id], unit, m.sensor)
            state.units[m.entity_id] = unit
        cursor = state.cursors.get(m.key)
        start = cursor if cursor is not None and cursor >= floor else floor
        if cursor is not None and cursor < floor:
            log.warning("%s : dernière lecture envoyée le %s, au-delà du rattrapage (%s j) : la période entre les deux est perdue",
                        m.key, cursor.isoformat(), cfg.catchup_days)
        try:
            rows = ha.history(m.entity_id, start, now)
        except HAError as exc:
            log.error("%s : historique illisible (%s) ; reprise au passage suivant", m.entity_id, exc)
            report.skipped.append(m.key)
            continue
        found = dict(extract_readings(rows, info, start))
        live_reading = extract_readings((), info, start)
        for t, v in live_reading:                                  # dernier rapport : gardé tant que flowmon ne l'a pas confirmé
            state.pending.setdefault(m.key, {})[t] = v
        state.prune(m.key, floor)
        for t, v in state.pending.get(m.key, {}).items():
            if t > start:
                found.setdefault(t, v)
        found = sorted((t, v) for t, v in found.items() if t <= now)
        log.debug("%s -> %s : %d lecture(s) depuis %s", m.entity_id, m.sensor, len(found), start.isoformat())
        items.extend((m, t, v) for t, v in found)
    items.sort(key=lambda item: (item[1], item[0].key))
    return items


def run_pass(cfg: Settings, ha, flowmon, state: State, now: dt.datetime | None = None) -> PassReport:
    now = (now or dt.datetime.now(UTC)).astimezone(UTC)
    report = PassReport()
    items = collect(cfg, ha, state, now, report)
    report.readings = len(items)
    progress: dict[str, _Progress] = defaultdict(_Progress)
    first_ts: dict[tuple[str, str], dt.datetime] = {}
    for start in range(0, len(items), cfg.max_batch):
        batch = items[start:start + cfg.max_batch]
        body = [{"sensor": m.sensor, "ts": t.isoformat(), "value": v} for m, t, v in batch]
        try:
            answer = flowmon.send(body)
        except SendError as exc:
            report.error = str(exc)
            log.error("%s", exc)
            break
        report.batches += 1
        for key in ("accepted", "duplicates", "updated"):
            setattr(report, key, getattr(report, key) + int(answer.get(key) or 0))
        rejected = {r.get("index"): r.get("reason") for r in answer.get("rejected") or [] if isinstance(r, dict)}
        for i, (m, t, _v) in enumerate(batch):
            reason = rejected.get(i)
            p = progress[m.key]
            if reason is not None:
                report.rejected[(m.sensor, reason)] += 1
                first_ts.setdefault((m.sensor, reason), t)
            if reason in RETRYABLE:
                p.blocked_at = t if p.blocked_at is None else min(p.blocked_at, t)
            else:
                p.handled.append(t)
        changed = False
        for key, p in progress.items():
            cursor = p.cursor()
            if cursor is not None and (state.cursors.get(key) is None or cursor > state.cursors[key]):
                state.cursors[key] = cursor
                changed = True
        if changed:
            for key in progress:
                state.prune(key, now - dt.timedelta(days=cfg.catchup_days))
            state.save()
    state.save()
    for (sensor, reason), count in sorted(report.rejected.items()):
        hint = " (renvoyées au prochain passage)" if reason in RETRYABLE else ""
        log.warning("flowmon a refusé %d lecture(s) de %s : %s, à partir de %s%s", count, sensor, reason,
                    first_ts[(sensor, reason)].isoformat(), hint)
    log.info("passage : %d lecture(s) en %d lot(s) ; acceptées %d, déjà connues %d, corrigées %d, refusées %d%s",
             report.readings, report.batches, report.accepted, report.duplicates, report.updated, sum(report.rejected.values()),
             "" if report.error is None else " ; INTERROMPU")
    return report
