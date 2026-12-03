"""Validated non-secret settings; no profile, environment or network side effects."""

import ipaddress
import math
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

MAX_ITEMS = 200


class PluginError(Exception):
    """Expected failure containing only a stable code and operator-safe message."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _validate_url(value: Any) -> str:
    failure = PluginError("invalid_settings", "Configure a valid KubePilot API URL; remote services require HTTPS.")
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise failure
    if any(ord(char) <= 32 or ord(char) >= 127 for char in value) or any(
        char in value for char in "\\?#%"
    ):
        raise failure
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme not in {"http", "https"} or not host
                or parsed.username is not None or parsed.password is not None
                or parsed.port == 0 or parsed.netloc.endswith(":")):
            raise failure
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if len(host) > 253 or any(
                not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in host.split(".")
            ):
                raise failure from None
        if parsed.scheme == "http" and not is_loopback(host):
            raise failure
        if "//" in parsed.path or any(part in {".", ".."} for part in parsed.path.split("/")):
            raise failure
        if not re.fullmatch(r"[A-Za-z0-9/_~.\-]*", parsed.path):
            raise failure
    except ValueError:
        raise failure from None
    return value.rstrip("/")


@dataclass(frozen=True)
class Settings:
    api_url: str
    timeout_seconds: float = 10.0
    max_items: int = 50
    allow_unauthenticated_local: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "api_url", _validate_url(self.api_url))
        if (type(self.timeout_seconds) not in {int, float}
                or not 0.1 <= self.timeout_seconds <= 60
                or not math.isfinite(self.timeout_seconds)):
            raise PluginError("invalid_settings", "timeout_seconds must be a number from 0.1 through 60.")
        if type(self.max_items) is not int or not 1 <= self.max_items <= MAX_ITEMS:
            raise PluginError("invalid_settings", "max_items must be an integer from 1 through 200.")
        if type(self.allow_unauthenticated_local) is not bool:
            raise PluginError("invalid_settings", "allow_unauthenticated_local must be a boolean.")
        if self.allow_unauthenticated_local and not is_loopback(urlsplit(self.api_url).hostname):
            raise PluginError("invalid_settings", "Unauthenticated development access requires a loopback endpoint.")

    @classmethod
    def from_context(cls, ctx: Any) -> "Settings":
        return cls(
            api_url=ctx.get_config("api_url", ""),
            timeout_seconds=ctx.get_config("timeout_seconds", 10.0),
            max_items=ctx.get_config("max_items", 50),
            allow_unauthenticated_local=ctx.get_config("allow_unauthenticated_local", False),
        )
