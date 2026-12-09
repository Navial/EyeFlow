"""Accès à Home Assistant : API REST (historique, version) et websocket (état courant avec `last_reported`).

* Historique : `GET /api/history/period/<début>?filter_entity_id=<entité>&end_time=<fin>&significant_changes_only=0&no_attributes`.
  Chaque ligne = un état enregistré, avec `last_changed` (la valeur a changé) et `last_updated` (état ou attributs réécrits). HA n'enregistre une
  ligne que si l'état CHANGE : un capteur qui renvoie la même valeur n'ajoute aucune ligne. PIÈGE : la première ligne renvoyée est l'état en
  vigueur au début de la période, avec `last_changed` = `last_updated` = l'instant de début DEMANDÉ (horodatage fabriqué par HA) ; le collecteur
  écarte donc tout instant <= début (voir collector.extract_readings). L'API d'historique n'expose pas `last_reported`.
* État courant : commande websocket `render_template` (autorisée à un utilisateur non administrateur) qui renvoie l'état, `last_reported`
  (dernier rapport du capteur, même sans changement de valeur ; HA >= 2024.3), `last_changed`, l'unité, `state_class` et `device_class`.
"""
from __future__ import annotations

import datetime as dt
import json
import urllib.error
import urllib.request
from urllib.parse import quote

from . import __version__
from .wsclient import WebSocket, WsError

TIMEOUT = 60
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))    # HA est sur le réseau local : jamais de proxy

TEMPLATE = ("{%% set s = states.%s %%}{%% if s %%}{{ {'state': s.state, 'last_reported': s.last_reported.isoformat(), "
            "'last_changed': s.last_changed.isoformat(), 'last_updated': s.last_updated.isoformat(), "
            "'unit': s.attributes.get('unit_of_measurement'), 'state_class': s.attributes.get('state_class'), "
            "'device_class': s.attributes.get('device_class'), 'friendly_name': s.attributes.get('friendly_name')} | tojson }}"
            "{%% else %%}null{%% endif %%}")


class HAError(Exception):
    """Erreur d'accès à HA (réseau, jeton refusé, réponse inattendue)."""


def iso(ts: dt.datetime) -> str:
    return ts.astimezone(dt.timezone.utc).isoformat()


class HomeAssistant:
    def __init__(self, api: str, ws_url: str, token: str, timeout: float = TIMEOUT):
        self.api, self.ws_url, self._token, self.timeout = api.rstrip("/"), ws_url, token, timeout

    # ------------------------------------------------------------------ REST
    def get(self, path: str):
        req = urllib.request.Request(self.api + path, headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json",
                                                               "User-Agent": f"flowmon-collector/{__version__}"})
        try:
            with _NO_PROXY.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise HAError(f"Home Assistant refuse l'accès ({exc.code}) : jeton invalide ou droits insuffisants") from None
            raise HAError(f"Home Assistant a répondu {exc.code} sur {path.split('?')[0]}") from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise HAError(f"Home Assistant injoignable ({self.api}) : {getattr(exc, 'reason', exc)}") from None

    def config(self) -> dict:
        return self.get("/config")

    def history(self, entity_id: str, start: dt.datetime, end: dt.datetime) -> list[dict]:
        """Lignes d'historique de l'entité entre `start` et `end` (la première peut être l'état au début, horodaté `start` par HA)."""
        path = (f"/history/period/{quote(iso(start), safe='')}?filter_entity_id={quote(entity_id)}&end_time={quote(iso(end), safe='')}"
                "&significant_changes_only=0&no_attributes")
        data = self.get(path)
        if not isinstance(data, list):
            raise HAError("réponse d'historique inattendue")
        rows = data[0] if data and isinstance(data[0], list) else []
        return [r for r in rows if isinstance(r, dict) and r.get("entity_id", entity_id) == entity_id]

    # ------------------------------------------------------------------ websocket
    def live_states(self, entity_ids) -> dict[str, dict | None]:
        """État courant de chaque entité (None : entité inconnue de HA), lu en une connexion websocket."""
        out: dict[str, dict | None] = {}
        try:
            with WebSocket(self.ws_url, timeout=self.timeout) as ws:
                first = ws.recv_json()
                if first.get("type") != "auth_required":
                    raise HAError("websocket HA : message d'accueil inattendu")
                ws.send_json({"type": "auth", "access_token": self._token})
                answer = ws.recv_json()
                if answer.get("type") != "auth_ok":
                    raise HAError("websocket HA : jeton refusé")
                for n, entity_id in enumerate(entity_ids, 1):
                    ws.send_json({"id": n, "type": "render_template", "template": TEMPLATE % entity_id})
                    out[entity_id] = self._template_result(ws, n)
        except (WsError, OSError, ValueError) as exc:
            raise HAError(f"websocket HA indisponible ({self.ws_url}) : {exc}") from None
        return out

    @staticmethod
    def _template_result(ws: WebSocket, n: int):
        while True:
            msg = ws.recv_json()
            if msg.get("id") != n:
                continue
            if msg.get("type") == "result":
                if not msg.get("success"):
                    raise HAError(f"websocket HA : render_template refusé ({(msg.get('error') or {}).get('code')})")
                continue                                                  # le rendu arrive ensuite, dans un événement
            if msg.get("type") == "event":
                event = msg.get("event") or {}
                if "error" in event:
                    raise HAError(f"websocket HA : erreur de modèle ({event['error']})")
                result = event.get("result")
                if isinstance(result, str):
                    result = json.loads(result)
                if result is not None and not isinstance(result, dict):
                    raise HAError("websocket HA : rendu inattendu")
                return result
