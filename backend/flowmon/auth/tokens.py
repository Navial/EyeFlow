"""Jetons de session : aléatoires, jamais stockés en clair."""
from __future__ import annotations

import hashlib
import secrets

TOKEN_BYTES = 32
MAX_TOKEN_LENGTH = 128          # un jeton `token_urlsafe(32)` fait 43 caractères ; au-delà, on ne cherche même pas en base


def new_token() -> str:
    """Valeur du cookie : 32 octets aléatoires, encodés en base64 « URL-safe » (43 caractères)."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(token: str) -> str:
    """Hachage SHA-256 (hexadécimal) : c'est lui, et lui seul, qui est stocké dans `app_session.token_hash`.

    Un hachage rapide suffit ici (contrairement aux mots de passe) : le jeton est déjà aléatoire sur 256 bits.
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def plausible_token(token: str | None) -> bool:
    return bool(token) and len(token) <= MAX_TOKEN_LENGTH
