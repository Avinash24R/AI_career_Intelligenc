"""Structured JSON logs. Only ids, counts and status codes are logged: never
prompts, answers, resume text, contact details or API keys."""
import json
import logging
import re
import sys
import time

_SECRET = re.compile(r"(?i)(api_key=|bearer\s+)[^&\s\"']+")


def redact(text: str) -> str:
    return _SECRET.sub(r"\1[redacted]", str(text))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        row = {"ts": round(time.time(), 3), "level": record.levelname, "event": record.getMessage()}
        row.update(getattr(record, "fields", {}))
        return redact(json.dumps(row, default=str))


log = logging.getLogger("career")


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    log.handlers[:] = [handler]
    log.setLevel(level)
    log.propagate = False


def event(name: str, **fields) -> None:
    log.info(name, extra={"fields": fields})
