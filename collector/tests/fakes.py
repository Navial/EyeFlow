"""Faux Home Assistant et faux flowmon pour les tests, sur de vrais sockets HTTP / websocket (localhost).

Faux HA, fidèle au comportement mesuré sur Home Assistant 2026.2.3 :
* `write(entity, state, ts)` = un rapport du capteur. Même état qu'avant : aucune nouvelle ligne d'historique, seul `last_reported` avance.
* `GET /api/history/period/<début>` : l'état en vigueur au début (s'il existe) est renvoyé avec last_changed = last_updated = début DEMANDÉ
  (horodatage fabriqué par HA), puis les lignes dont last_updated est dans ]début, fin] ; pas de `last_reported` dans l'historique.
* websocket `/api/websocket` : auth_required -> auth -> auth_ok ; `render_template` -> `result` puis `event` {result: dict}.
  Le modèle n'est pas interprété : l'entité est retrouvée dans le texte (`states.<entité> `).
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from flowmon_collector.wsclient import GUID, OP_CLOSE, OP_TEXT, decode_frame

UTC = dt.timezone.utc


def _server_frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 1 << 16:
        head += bytes([126]) + n.to_bytes(2, "big")
    else:
        head += bytes([127]) + n.to_bytes(8, "big")
    return head + payload


class _Server:
    def __init__(self, handler_cls):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.httpd.owner = self
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


# ============================================================================ faux Home Assistant
class Entity:
    def __init__(self, entity_id, unit="%", state_class="measurement"):
        self.entity_id, self.unit, self.state_class = entity_id, unit, state_class
        self.rows: list[dict] = []          # lignes d'historique (état, last_changed, last_updated)
        self.last_reported: dt.datetime | None = None
        self.reports: list[dt.datetime] = []

    def write(self, state: str, ts: dt.datetime):
        self.reports.append(ts)
        self.last_reported = ts
        if self.rows and self.rows[-1]["state"] == state:
            return
        self.rows.append({"state": state, "last_changed": ts, "last_updated": ts})


class FakeHA(_Server):
    def __init__(self, token="ha-token-for-tests-0123456789"):
        self.token = token
        self.entities: dict[str, Entity] = {}
        self.history_calls: list[tuple[str, dt.datetime, dt.datetime]] = []
        self.ws_enabled = True
        super().__init__(_HAHandler)

    def entity(self, entity_id, **kw) -> Entity:
        return self.entities.setdefault(entity_id, Entity(entity_id, **kw))

    def history(self, entity_id, start, end):
        e = self.entities.get(entity_id)
        if e is None:
            return []
        out = []
        before = [r for r in e.rows if r["last_updated"] <= start]
        if before:
            out.append({"entity_id": entity_id, "state": before[-1]["state"], "attributes": {},
                        "last_changed": start.isoformat(), "last_updated": start.isoformat()})
        for r in e.rows:
            if start < r["last_updated"] <= end:
                out.append({"entity_id": entity_id, "state": r["state"], "attributes": {},
                            "last_changed": r["last_changed"].isoformat(), "last_updated": r["last_updated"].isoformat()})
        return [out] if out else []

    def live(self, entity_id):
        e = self.entities.get(entity_id)
        if e is None or not e.rows:
            return None
        r = e.rows[-1]
        return {"state": r["state"], "last_reported": e.last_reported.isoformat(), "last_changed": r["last_changed"].isoformat(),
                "last_updated": r["last_updated"].isoformat(), "unit": e.unit, "state_class": e.state_class, "device_class": None,
                "friendly_name": entity_id}


class _HAHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        ha: FakeHA = self.server.owner
        parts = urlsplit(self.path)
        if parts.path == "/api/websocket":
            return self._websocket(ha)
        if self.headers.get("Authorization") != f"Bearer {ha.token}":
            return self._json(401, {"message": "401: Unauthorized"})
        if parts.path == "/api/config":
            return self._json(200, {"version": "fake-2026.2"})
        m = re.match(r"^/api/history/period/(.+)$", parts.path)
        if m:
            q = parse_qs(parts.query, keep_blank_values=True)
            start = dt.datetime.fromisoformat(unquote(m.group(1)))
            end = dt.datetime.fromisoformat(q["end_time"][0])
            entity = q["filter_entity_id"][0]
            ha.history_calls.append((entity, start, end))
            return self._json(200, ha.history(entity, start, end))
        return self._json(404, {"message": "not found"})

    def _websocket(self, ha: FakeHA):
        if not ha.ws_enabled:
            return self._json(404, {"message": "not found"})
        key = self.headers["Sec-WebSocket-Key"]
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.wfile.flush()
        sock = self.connection

        def read(n):
            buf = b""
            while len(buf) < n:
                chunk = sock.recv(n - len(buf))
                if not chunk:
                    raise ConnectionError
                buf += chunk
            return buf

        def send(obj):
            sock.sendall(_server_frame(OP_TEXT, json.dumps(obj).encode()))

        try:
            send({"type": "auth_required", "ha_version": "fake"})
            while True:
                _fin, opcode, data = decode_frame(read)
                if opcode == OP_CLOSE:
                    return
                msg = json.loads(data)
                if msg.get("type") == "auth":
                    send({"type": "auth_ok"} if msg.get("access_token") == ha.token else {"type": "auth_invalid"})
                elif msg.get("type") == "render_template":
                    entity = re.search(r"states\.([a-z0-9_]+\.[a-z0-9_]+) ", msg["template"]).group(1)
                    send({"id": msg["id"], "type": "result", "success": True, "result": None})
                    send({"id": msg["id"], "type": "event", "event": {"result": ha.live(entity), "listeners": {}}})
        except (ConnectionError, OSError):
            return
        finally:
            self.close_connection = True


# ============================================================================ faux flowmon
class FakeFlowmon(_Server):
    """Reproduit `POST /api/v1/ingest/readings` : jeton, contrôle capteur puis instant puis valeur, doublons à la seconde.
    `script` : liste de réponses forcées consommées dans l'ordre (statut, corps, en-têtes) avant le comportement normal."""

    def __init__(self, token="fmi_" + "t" * 43, sensors=None):
        self.token = token
        self.sensors = dict(sensors or {})          # code -> None (reçoit) ou raison de refus ("not_ingestable")
        self.stored: dict[tuple[str, str], float] = {}
        self.calls: list[list] = []
        self.script: list[tuple[int, dict, dict]] = []
        super().__init__(_FlowmonHandler)

    def ingest(self, readings):
        result = {"accepted": 0, "duplicates": 0, "updated": 0, "rejected": []}
        for i, r in enumerate(readings):
            code = r.get("sensor")
            if code not in self.sensors:
                result["rejected"].append({"index": i, "sensor": code, "reason": "unknown_sensor"})
                continue
            if self.sensors[code]:
                result["rejected"].append({"index": i, "sensor": code, "reason": self.sensors[code]})
                continue
            try:
                ts = dt.datetime.fromisoformat(r.get("ts") or "")
                assert ts.tzinfo is not None
            except (ValueError, AssertionError, TypeError):
                result["rejected"].append({"index": i, "sensor": code, "reason": "bad_ts"})
                continue
            value = r.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                result["rejected"].append({"index": i, "sensor": code, "reason": "bad_value"})
                continue
            key = (code, ts.astimezone(UTC).replace(microsecond=0).isoformat())
            if key not in self.stored:
                result["accepted"] += 1
            elif self.stored[key] == value:
                result["duplicates"] += 1
                continue
            else:
                result["updated"] += 1
            self.stored[key] = float(value)
        return result


class _FlowmonHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        fm: FakeFlowmon = self.server.owner
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        fm.calls.append(body.get("readings"))
        if fm.script:
            status, payload, headers = fm.script.pop(0)
        elif self.path != "/api/v1/ingest/readings":
            status, payload, headers = 404, {"code": "not_found"}, {}
        elif self.headers.get("Authorization") != f"Bearer {fm.token}":
            status, payload, headers = 401, {"code": "invalid_token"}, {}
        elif len(body.get("readings") or []) > 5000:
            status, payload, headers = 413, {"code": "batch_too_large"}, {}
        else:
            status, payload, headers = 200, fm.ingest(body.get("readings") or []), {}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)
