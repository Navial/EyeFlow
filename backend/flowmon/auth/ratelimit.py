"""Limitation de débit des connexions : en mémoire, par couple (adresse IP, e-mail).

5 échecs de suite bloquent le couple pendant 60 s. Des échecs espacés de plus de `window` secondes ne s'additionnent pas.
Limites assumées : l'état est propre au processus (perdu au redémarrage, non partagé entre plusieurs processus) ; derrière
un proxy inverse, toutes les requêtes semblent venir de l'adresse du proxy (le blocage joue alors par e-mail seulement).
"""
from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Callable

MAX_FAILURES = 5
BLOCK_SECONDS = 60.0
WINDOW_SECONDS = 15 * 60.0
MAX_ENTRIES = 10_000


@dataclass
class _Entry:
    failures: int = 0
    last_failure: float = 0.0
    blocked_until: float = 0.0


class LoginRateLimiter:
    def __init__(self, max_failures: int = MAX_FAILURES, block_seconds: float = BLOCK_SECONDS,
                 window_seconds: float = WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic,
                 max_entries: int = MAX_ENTRIES):
        self.max_failures = max_failures
        self.block_seconds = block_seconds
        self.window_seconds = window_seconds
        self.max_entries = max_entries
        self._clock = clock
        self._entries: dict[tuple[str, str], _Entry] = {}
        self._lock = threading.Lock()

    @staticmethod
    def key(ip: str | None, email: str) -> tuple[str, str]:
        return (ip or "unknown", email.strip().lower())

    def retry_after(self, key: tuple[str, str]) -> int:
        """Secondes à attendre (arrondies au-dessus) si le couple est bloqué ; 0 sinon."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return 0
            remaining = entry.blocked_until - self._clock()
            return math.ceil(remaining) if remaining > 0 else 0

    def record_failure(self, key: tuple[str, str]) -> None:
        now = self._clock()
        with self._lock:
            if len(self._entries) >= self.max_entries:
                self._purge(now)
            entry = self._entries.setdefault(key, _Entry())
            if entry.failures and now - entry.last_failure > self.window_seconds and entry.blocked_until <= now:
                entry.failures = 0                     # échecs trop anciens : on repart de zéro
            entry.failures += 1
            entry.last_failure = now
            if entry.failures >= self.max_failures:
                entry.blocked_until = now + self.block_seconds
                entry.failures = 0                     # après le blocage, un nouveau cycle de 5 essais commence

    def record_success(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._entries.pop(key, None)

    def _purge(self, now: float) -> None:
        """Oublie les entrées sans blocage en cours et sans échec récent ; au pire, les plus anciennes."""
        for k in [k for k, e in self._entries.items()
                  if e.blocked_until <= now and now - e.last_failure > self.window_seconds]:
            del self._entries[k]
        if len(self._entries) >= self.max_entries:
            oldest = sorted(self._entries, key=lambda k: self._entries[k].last_failure)
            for k in oldest[: len(oldest) // 2]:
                del self._entries[k]
