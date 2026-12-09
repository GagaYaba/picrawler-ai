"""Start-up configuration. The mode has no default, like ROBOT_MODE in the backend."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ConfigError(Exception):
    """The configuration is missing or invalid: the service does not start."""


class Mode(StrEnum):
    # Scripted answers, for tests and trials only. The status says so.
    FAKE = "fake"
    OFF = "off"


NOT_AVAILABLE_YET = {"local", "fallback"}


@dataclass(frozen=True, slots=True)
class Settings:
    mode: Mode
    host: str
    port: int
    timezone: ZoneInfo | None


def read_settings(environ: Mapping[str, str] = os.environ) -> Settings:
    raw = environ.get("AI_MODE", "").strip().lower()
    if not raw:
        raise ConfigError("AI_MODE must be set explicitly: fake or off")
    if raw in NOT_AVAILABLE_YET:
        raise ConfigError(f"AI_MODE={raw} is not available yet: no real adapter exists")
    try:
        mode = Mode(raw)
    except ValueError as error:
        raise ConfigError(f"AI_MODE={raw!r} is unknown: use fake or off") from error
    try:
        port = int(environ.get("AI_PORT", "8765"))
    except ValueError as error:
        raise ConfigError("AI_PORT must be a number") from error
    zone_name = environ.get("AI_TIMEZONE", "").strip()
    try:
        zone = ZoneInfo(zone_name) if zone_name else None
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ConfigError(f"AI_TIMEZONE={zone_name!r} is not a known time zone") from error
    return Settings(mode, environ.get("AI_HOST", "127.0.0.1").strip(), port, zone)
