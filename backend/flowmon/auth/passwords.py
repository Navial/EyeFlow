"""Mots de passe : politique, hachage scrypt (bibliothèque standard uniquement), mot de passe temporaire.

Aucune dépendance : `hashlib.scrypt` existe sous Windows, Linux et macOS (Python 3.11 à 3.14).
Format stocké : `scrypt$n$r$p$sel$hash`, sel et hash en base64 standard (l'alphabet base64 ne contient pas `$`).
"""
from __future__ import annotations

import base64
import binascii
import functools
import hashlib
import hmac
import secrets

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
HASH_BYTES = 32
# Bornes acceptées en LECTURE d'un hachage stocké (un hachage altéré ne doit pas pouvoir réclamer des gigaoctets).
_MAX_N, _MAX_R, _MAX_P = 2 ** 20, 32, 16

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 256        # au-delà : refusé (évite de faire hacher des textes énormes)

# Sans 0/O, 1/l/I : un mot de passe temporaire se lit à voix haute ou sur un papier.
READABLE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


class WeakPassword(ValueError):
    """Mot de passe refusé par la politique ; le message (anglais) est destiné à l'utilisateur final."""


def check_password_policy(password: str) -> None:
    """Lève `WeakPassword` si le mot de passe n'est pas acceptable (8 caractères minimum)."""
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPassword(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    # maxmem explicite : la valeur par défaut d'OpenSSL (32 Mio) serait dépassée si n ou r augmentent un jour.
    maxmem = 128 * r * (n + p + 2) + (1 << 20)
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=length, maxmem=maxmem)


def hash_password(password: str) -> str:
    """Hache un mot de passe avec un sel aléatoire. La politique n'est PAS vérifiée ici (voir `check_password_policy`)."""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, HASH_BYTES)
    b64 = lambda raw: base64.b64encode(raw).decode("ascii")
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${b64(salt)}${b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    """Vrai si `password` correspond au hachage stocké. Ne lève jamais : un hachage illisible ou altéré donne False."""
    try:
        scheme, n, r, p, salt_b64, hash_b64 = stored.split("$")
        n, r, p = int(n), int(r), int(p)
        if scheme != "scrypt" or not (1 < n <= _MAX_N and n & (n - 1) == 0 and 1 <= r <= _MAX_R and 1 <= p <= _MAX_P):
            return False
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(hash_b64, validate=True)
        if not expected or len(password) > MAX_PASSWORD_LENGTH:
            return False
        actual = _scrypt(password, salt, n, r, p, len(expected))
    except (ValueError, TypeError, AttributeError, binascii.Error, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


@functools.cache
def dummy_hash() -> str:
    """Hachage « factice » : vérifier un mot de passe contre lui quand l'e-mail est inconnu fait durer la réponse
    aussi longtemps que pour un vrai compte (sinon le temps de réponse révèle quels e-mails existent)."""
    return hash_password(secrets.token_urlsafe(16))


def generate_temporary_password() -> str:
    """12 caractères lisibles tirés au hasard (~69 bits), en 3 groupes de 4 séparés par des tirets : 14 caractères."""
    chars = [secrets.choice(READABLE_ALPHABET) for _ in range(12)]
    return "-".join("".join(chars[i:i + 4]) for i in range(0, 12, 4))
