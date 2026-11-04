"""Réglages d'authentification, lus dans l'environnement.

FLOWMON_AUTH            on (défaut) | off : `off` désactive TOUTE exigence d'authentification (développement seulement)
FLOWMON_SESSION_HOURS   durée d'une session en heures (défaut 168 = 7 jours, durée absolue : elle ne se prolonge pas)
FLOWMON_COOKIE_SECURE   1 : cookie réservé à HTTPS (défaut 0, car le développement local est en http)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

DEFAULT_SESSION_HOURS = 168
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class SettingsError(ValueError):
    """Valeur d'environnement illisible : on refuse de démarrer plutôt que de deviner (surtout pour FLOWMON_AUTH)."""


def parse_bool(name: str, raw: str | None, default: bool) -> bool:
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise SettingsError(f"{name} doit valoir on ou off (1/0, true/false), pas {raw!r}")


@dataclass(frozen=True)
class AuthSettings:
    enabled: bool = True
    session_hours: int = DEFAULT_SESSION_HOURS
    cookie_secure: bool = False

    def __post_init__(self):
        if self.session_hours <= 0:
            raise SettingsError("FLOWMON_SESSION_HOURS doit être un nombre d'heures strictement positif")

    @property
    def session_seconds(self) -> int:
        return self.session_hours * 3600

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "AuthSettings":
        env = os.environ if env is None else env
        raw_hours = env.get("FLOWMON_SESSION_HOURS")
        try:
            hours = int(raw_hours) if raw_hours and raw_hours.strip() else DEFAULT_SESSION_HOURS
        except ValueError:
            raise SettingsError(f"FLOWMON_SESSION_HOURS doit être un nombre entier d'heures, pas {raw_hours!r}") from None
        return cls(enabled=parse_bool("FLOWMON_AUTH", env.get("FLOWMON_AUTH"), True),
                   session_hours=hours,
                   cookie_secure=parse_bool("FLOWMON_COOKIE_SECURE", env.get("FLOWMON_COOKIE_SECURE"), False))
