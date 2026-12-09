"""Journal du collecteur : sur la sortie d'erreur (journal du module complémentaire HA), secrets masqués.

Tout message passe par `RedactFilter` : un jeton `fmi_…` (quel qu'il soit) et les secrets connus (jeton HA, jeton du Supervisor)
sont remplacés par `***` avant d'être écrits, y compris dans les traces d'exception.
"""
from __future__ import annotations

import logging
import re
import sys

LOGGER_NAME = "flowmon_collector"
FMI_RE = re.compile(r"fmi_[A-Za-z0-9_\-]+")
log = logging.getLogger(LOGGER_NAME)


def redact(text: str, secrets=()) -> str:
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, "***")
    return FMI_RE.sub("fmi_***", text)


class RedactFilter(logging.Filter):
    def __init__(self, secrets=()):
        super().__init__()
        self.secrets = tuple(secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if record.exc_info:
            message += "\n" + logging.Formatter().formatException(record.exc_info)
            record.exc_info, record.exc_text = None, None
        record.msg, record.args = redact(message, self.secrets), None
        return True


def setup(level: str = "info", secrets=(), stream=None) -> logging.Logger:
    """(Re)configure le journal du collecteur ; à rappeler quand les secrets sont connus."""
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    handler.addFilter(RedactFilter(secrets))
    log.handlers[:] = [handler]
    log.setLevel(level.upper())
    log.propagate = False
    return log
