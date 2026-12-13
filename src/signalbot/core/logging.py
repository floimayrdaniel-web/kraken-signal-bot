"""Structured logging (structlog) with secret masking.

Every log event passes through :func:`mask_secrets`, which redacts values of sensitive keys and
token-like substrings in strings, so API keys or Discord tokens never reach log output even if a
caller passes them by mistake.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog
from pydantic import SecretStr

REDACTED = "***REDACTED***"

_SENSITIVE_KEY = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|apikey|authorization|auth|private[_-]?key|"
    r"signature|cookie|session|database_url|dsn|nonce|otp)",
    re.IGNORECASE,
)

_SENSITIVE_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # credentials in connection URLs: scheme://user:password@host
    re.compile(r"(?P<prefix>[a-z][a-z0-9+.-]*://[^:/@\s]+:)[^@\s]+(?=@)", re.IGNORECASE),
    # Bearer / Bot authorization headers
    re.compile(r"(?P<prefix>\b(?:Bearer|Bot)\s+)[A-Za-z0-9._~+/=-]{16,}"),
    # Discord bot token shape: three base64url segments separated by dots
    re.compile(r"(?P<prefix>)\b[A-Za-z0-9_-]{23,28}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,}\b"),
    # Anthropic / OpenAI style keys
    re.compile(r"(?P<prefix>)\bsk-[A-Za-z0-9_-]{16,}\b"),
)


def _mask_string(value: str) -> str:
    for pattern in _SENSITIVE_VALUE_PATTERNS:
        value = pattern.sub(lambda m: m.group("prefix") + REDACTED, value)
    return value


def _mask(value: Any, depth: int = 0) -> Any:
    if depth > 8:
        return value
    if isinstance(value, SecretStr):
        return REDACTED
    if isinstance(value, str):
        return _mask_string(value)
    if isinstance(value, Mapping):
        return {
            k: (
                REDACTED if isinstance(k, str) and _SENSITIVE_KEY.search(k) else _mask(v, depth + 1)
            )
            for k, v in value.items()
        }
    if isinstance(value, list | tuple | set):
        return type(value)(_mask(v, depth + 1) for v in value)
    return value


def mask_secrets(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: redact sensitive keys and token-like values."""
    for key in list(event_dict.keys()):
        if key == "event":
            event_dict[key] = _mask(event_dict[key])
        elif _SENSITIVE_KEY.search(key):
            event_dict[key] = REDACTED
        else:
            event_dict[key] = _mask(event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Configure structlog + stdlib logging. Timestamps are UTC ISO-8601."""
    shared: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        mask_secrets,
    ]
    renderer: structlog.types.Processor = (
        structlog.processors.JSONRenderer()
        if fmt == "json"
        else structlog.dev.ConsoleRenderer(colors=False)
    )

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # SQL echo would leak bound parameters; keep it quiet.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger
