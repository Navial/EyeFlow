"""Client websocket minimal (RFC 6455, bibliothèque standard), juste ce qu'il faut pour l'API websocket de Home Assistant :
messages texte JSON, réponse aux ping, fermeture. Pas de proxy, pas d'extension (pas de compression).

Pourquoi un websocket : c'est le seul accès, pour un utilisateur HA NON administrateur, à `last_reported` à jour (commande `render_template`).
L'API REST `/api/states` renvoie un JSON mis en cache dont `last_reported` reste figé, et `/api/template` est réservée aux administrateurs
(vérifié sur Home Assistant 2026.2.3, voir README.md).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_MESSAGE = 16 * 1024 * 1024


class WsError(Exception):
    pass


def encode_frame(opcode: int, payload: bytes, mask: bytes | None = None) -> bytes:
    """Trame finale (FIN), masquée comme l'exige un client."""
    mask = os.urandom(4) if mask is None else mask
    head = bytes([0x80 | opcode])
    n = len(payload)
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 1 << 16:
        head += bytes([0x80 | 126]) + struct.pack("!H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack("!Q", n)
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))


def decode_frame(read) -> tuple[bool, int, bytes]:
    """Lit une trame avec `read(n)` (n octets exactement) : (fin, opcode, données démasquées)."""
    b0, b1 = read(2)
    fin, opcode, masked, n = bool(b0 & 0x80), b0 & 0x0F, bool(b1 & 0x80), b1 & 0x7F
    if n == 126:
        n = struct.unpack("!H", read(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", read(8))[0]
    if n > MAX_MESSAGE:
        raise WsError("message websocket trop grand")
    mask = read(4) if masked else None
    data = read(n) if n else b""
    if mask:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    return fin, opcode, data


class WebSocket:
    def __init__(self, url: str, timeout: float = 30.0):
        parts = urlsplit(url)
        if parts.scheme not in ("ws", "wss"):
            raise WsError(f"adresse websocket invalide : {url}")
        secure = parts.scheme == "wss"
        host, port = parts.hostname, parts.port or (443 if secure else 80)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        sock = socket.create_connection((host, port), timeout=timeout)
        if secure:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        self.sock = sock
        key = base64.b64encode(os.urandom(16)).decode()
        host_header = host if parts.port is None else f"{host}:{parts.port}"
        request = (f"GET {path} HTTP/1.1\r\nHost: {host_header}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: flowmon-collector\r\n\r\n")
        sock.sendall(request.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = sock.recv(1)
            if not chunk:
                raise WsError("connexion websocket fermée pendant l'ouverture")
            head += chunk
            if len(head) > 65536:
                raise WsError("réponse d'ouverture websocket trop longue")
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WsError(f"ouverture websocket refusée : {lines[0]}")
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if line)}
        expected = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if headers.get("sec-websocket-accept") != expected:
            raise WsError("ouverture websocket : clé d'acceptation invalide")

    def _read(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise WsError("connexion websocket fermée")
            buf += chunk
        return buf

    def send_json(self, obj) -> None:
        self.sock.sendall(encode_frame(OP_TEXT, json.dumps(obj).encode("utf-8")))

    def recv_json(self):
        parts: list[bytes] = []
        while True:
            fin, opcode, data = decode_frame(self._read)
            if opcode == OP_PING:
                self.sock.sendall(encode_frame(OP_PONG, data))
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                raise WsError("connexion websocket fermée par Home Assistant")
            if opcode in (OP_TEXT, OP_BINARY, OP_CONT):
                parts.append(data)
                if fin:
                    return json.loads(b"".join(parts).decode("utf-8"))

    def close(self) -> None:
        try:
            self.sock.sendall(encode_frame(OP_CLOSE, struct.pack("!H", 1000)))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
