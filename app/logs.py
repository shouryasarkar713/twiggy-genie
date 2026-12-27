"""Log lines as one JSON object each (LOG_FORMAT=json, the default when hosted) or as text, without credentials either way."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

from .config import env, settings

_SECRETS = re.compile(
    r"Bearer\s+\S+|(?<![A-Za-z0-9])(?:sk[-_]|nvapi[-_]|AIza|gsk_|xai[-_]|eyJ|cnf_|rcf_)[A-Za-z0-9._\-]{6,}"
    r"|(?i:(?<=[?&\"' ])(?:token|key|api_key|secret|password|invite)=)[^\s&\"']+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def clean(text: str) -> str:
    return _EMAIL.sub("[email]", _SECRETS.sub("[secret]", text))


class Text(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return clean(super().format(record))


class Json(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
                "level": record.levelname, "logger": record.name, "message": clean(record.getMessage())}
        if record.exc_info:
            line["exception"] = clean(self.formatException(record.exc_info))
        return json.dumps(line, ensure_ascii=False)


def config() -> dict:
    """For uvicorn and everything else in the process."""
    as_json = env("LOG_FORMAT", "json" if settings.hosted else "text") == "json"
    level = env("LOG_LEVEL", "INFO").upper()
    return {
        "version": 1, "disable_existing_loggers": False,
        "formatters": {"line": {"()": Json} if as_json else {"()": Text, "format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
        "handlers": {"out": {"class": "logging.StreamHandler", "formatter": "line", "stream": "ext://sys.stdout"}},
        "root": {"handlers": ["out"], "level": level},
        # httpx names every address it calls at INFO; the MCP library every request
        "loggers": {"httpx": {"level": "WARNING"}, "httpcore": {"level": "WARNING"}, "mcp": {"level": "WARNING"},
                    "uvicorn": {"level": level}, "uvicorn.access": {"level": level}},
    }
