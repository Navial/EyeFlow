"""Middleware ASGI de l'API : défense CSRF (JSON obligatoire sur les requêtes qui modifient) et pas de cache sur les comptes.

Écrit en ASGI « pur » (pas de BaseHTTPMiddleware) : aucun surcoût sur les réponses volumineuses (CSV, séries).
"""
from __future__ import annotations

import json

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NO_STORE_PREFIXES = ("/api/v1/auth", "/api/v1/admin")


def is_json_content_type(value: str | None) -> bool:
    """`application/json`, avec ou sans paramètres (`; charset=utf-8`), sans tenir compte de la casse."""
    return bool(value) and value.split(";", 1)[0].strip().lower() == "application/json"


class ApiGuardMiddleware:
    """1. POST/PUT/PATCH/DELETE sous /api/ sans `Content-Type: application/json` : 415, la route n'est même pas appelée.
       Un formulaire HTML ou un `fetch` « simple » d'un autre site ne peut pas fabriquer ce type de contenu sans
       déclencher une requête préliminaire CORS (refusée) : avec le cookie SameSite=Lax, c'est la défense CSRF du contrat.
       2. Les réponses de /auth et /admin portent `Cache-Control: no-store` (profil, mots de passe temporaires)."""

    def __init__(self, app, api_prefix: str = "/api/"):
        self.app = app
        self.api_prefix = api_prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if scope["method"] in MUTATING_METHODS and path.startswith(self.api_prefix):
            content_type = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"content-type"), None)
            if not is_json_content_type(content_type):
                body = json.dumps({"detail": "Content-Type must be application/json", "code": "unsupported_media_type"},
                                  separators=(",", ":")).encode()
                await send({"type": "http.response.start", "status": 415,
                            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                                        (b"cache-control", b"no-store")]})
                await send({"type": "http.response.body", "body": body})
                return
        if path.startswith(NO_STORE_PREFIXES):
            async def send_no_store(message):
                if message["type"] == "http.response.start":
                    headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))
                    message = {**message, "headers": headers}
                await send(message)
            await self.app(scope, receive, send_no_store)
            return
        await self.app(scope, receive, send)
