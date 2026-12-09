"""Envoi à flowmon : `POST /api/v1/ingest/readings` avec `Authorization: Bearer fmi_…`.

* 200 : réponse `{accepted, duplicates, updated, rejected: [{index, sensor, reason}]}`.
* 429 : attendre `Retry-After` secondes puis renvoyer le même lot.
* erreur réseau, délai dépassé, 5xx : nouvel essai après une attente croissante (5 s, 10 s, 20 s… 5 min au plus), `MAX_ATTEMPTS` essais.
* 401 (jeton refusé), 413, autre 4xx : abandon immédiat du passage (un nouvel essai ne changerait rien).
Le jeton n'apparaît dans aucun message d'erreur.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from . import __version__
from .logs import log

PATH = "/api/v1/ingest/readings"
TIMEOUT = 60
MAX_ATTEMPTS = 6
BACKOFF_START, BACKOFF_MAX = 5.0, 300.0
MAX_RATE_WAITS = 10
PROBE_SENSOR_REASONS = {"bad_ts": "connu, reçoit des lectures", "unknown_sensor": "INCONNU de flowmon (unknown_sensor)",
                        "not_ingestable": "REFUSE les lectures (not_ingestable : simulé, prévu, en défaut, retiré ou sans source en service)"}


class SendError(Exception):
    """Envoi impossible pendant ce passage : `fatal` = inutile de réessayer avant une correction (jeton, réglages)."""

    def __init__(self, message: str, fatal: bool = False):
        super().__init__(message)
        self.fatal = fatal


class Flowmon:
    def __init__(self, base_url: str, token: str, sleep=time.sleep, timeout: float = TIMEOUT):
        self.url = base_url.rstrip("/") + PATH
        self._token, self.sleep, self.timeout = token, sleep, timeout

    def _post(self, body: dict) -> tuple[int, dict | None, dict]:
        data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        req = urllib.request.Request(self.url, data=data, method="POST", headers={
            "Authorization": f"Bearer {self._token}", "Content-Type": "application/json", "Accept": "application/json",
            "User-Agent": f"flowmon-collector/{__version__}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "null"), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8") or "null")
            except (ValueError, OSError):
                payload = None
            return exc.code, payload, dict(exc.headers or {})

    def send(self, readings: list[dict], max_attempts: int = MAX_ATTEMPTS) -> dict:
        """Envoie UN lot (<= 5 000 lectures) ; retourne la réponse de flowmon ou lève SendError."""
        delay, attempts, rate_waits = BACKOFF_START, 0, 0
        while True:
            attempts += 1
            try:
                status, payload, headers = self._post({"readings": readings})
            except (urllib.error.URLError, OSError, ValueError) as exc:
                status, payload, headers, problem = None, None, {}, f"flowmon injoignable : {getattr(exc, 'reason', exc)}"
            else:
                problem = f"flowmon a répondu {status}"
            if status == 200 and isinstance(payload, dict):
                return payload
            code = payload.get("code") if isinstance(payload, dict) else None
            if status == 429:
                rate_waits += 1
                if rate_waits > MAX_RATE_WAITS:
                    raise SendError("flowmon limite toujours le débit (429) : passage interrompu, reprise au suivant")
                wait = _retry_after(headers)
                log.warning("flowmon limite le débit (429) : nouvel essai dans %s s", int(wait))
                self.sleep(wait)
                attempts -= 1
                continue
            if status == 401:
                raise SendError("flowmon refuse le jeton d'envoi (401) : jeton faux, révoqué, ou d'une autre usine", fatal=True)
            if status is not None and status < 500:
                raise SendError(f"flowmon refuse le lot ({status}{', ' + code if code else ''})", fatal=True)
            if attempts >= max_attempts:
                raise SendError(f"{problem} ; abandon après {attempts} essais, reprise au passage suivant")
            log.warning("%s ; nouvel essai dans %s s", problem, int(delay))
            self.sleep(delay)
            delay = min(delay * 2, BACKOFF_MAX)

    def probe(self, codes) -> dict:
        """Vérifie le jeton et chaque code de capteur SANS rien écrire : chaque lecture porte un instant vide, que flowmon refuse.
        flowmon contrôle d'abord le capteur (`unknown_sensor`, puis `not_ingestable`) et seulement ensuite l'instant (`bad_ts`) :
        `bad_ts` signifie donc « capteur connu qui reçoit des lectures ». Retourne {code: raison} ; lève SendError (401...)."""
        codes = list(dict.fromkeys(codes))
        answer = self.send([{"sensor": code, "ts": "", "value": None} for code in codes], max_attempts=2)
        reasons = {r.get("index"): r.get("reason") for r in answer.get("rejected", []) if isinstance(r, dict)}
        return {code: reasons.get(i, "unexpected") for i, code in enumerate(codes)}


def _retry_after(headers: dict) -> float:
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                return min(max(float(value), 1.0), BACKOFF_MAX)
            except ValueError:
                break
    return 60.0
