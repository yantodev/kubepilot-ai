"""Private, atomic Prometheus setup overrides shared by API workers.

The operator controls the storage path and destination allowlist through the
environment. Browser clients never choose filesystem paths or read tokens.
"""

import fcntl
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from kubepilot.core.config import get_settings
from kubepilot.observability.prometheus import PrometheusClient

MAX_CONFIG_BYTES = 32768
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")


class ConfigurationUnavailable(Exception):
    """Saved state cannot safely be used; never fall back silently."""


class PrometheusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prometheus_url: str = Field(min_length=1, max_length=2048)
    prometheus_token: SecretStr | None = None
    clear_token: StrictBool = False


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prometheus_url: str = Field(min_length=1, max_length=2048)
    prometheus_token: SecretStr = SecretStr("")


def allowed_hosts() -> list[str]:
    settings = get_settings()
    configured_host = urlsplit(settings.prometheus_url).hostname or ""
    return sorted({"localhost", "127.0.0.1", "::1", configured_host.lower(),
                   *(host.strip().lower() for host in settings.prometheus_allowed_hosts.split(",") if host.strip())} - {""})


def _validate(connection: Connection) -> Connection:
    url = connection.prometheus_url.strip().rstrip("/")
    try:
        parsed = urlsplit(url)
        port = parsed.port
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.hostname.lower() not in allowed_hosts() or port == 0
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
                or "?" in url or "#" in url or "\\" in url):
            raise ValueError
        url.encode("utf-8")
    except ValueError:
        raise ValueError("Invalid Prometheus URL or host not allowed; configure PROMETHEUS_ALLOWED_HOSTS on the API server.") from None
    token = connection.prometheus_token.get_secret_value()
    if token and (len(token) > 16384 or not _BEARER.fullmatch(token)):
        raise ValueError("Invalid Prometheus bearer credential format")
    if token and parsed.scheme != "https" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Prometheus bearer authentication requires HTTPS for remote hosts")
    return Connection(prometheus_url=url, prometheus_token=token)


def effective_connection() -> tuple[Connection, str]:
    settings = get_settings()
    try:
        descriptor = os.open(settings.prometheus_config_file, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return _validate(Connection(prometheus_url=settings.prometheus_url,
                                    prometheus_token=settings.prometheus_bearer_token)), "environment"
    except OSError:
        raise ConfigurationUnavailable from None
    try:
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ConfigurationUnavailable
            connection = Connection.model_validate_json(stream.read(MAX_CONFIG_BYTES + 1))
        return _validate(connection), "setup"
    except (OSError, ValueError):
        raise ConfigurationUnavailable from None


def configuration_view() -> dict:
    connection, source = effective_connection()
    return {"prometheus_url": connection.prometheus_url,
            "token_configured": bool(connection.prometheus_token.get_secret_value()),
            "source": source, "allowed_hosts": allowed_hosts()}


def candidate_connection(update: PrometheusUpdate) -> Connection:
    current, _source = effective_connection()
    supplied = update.prometheus_token.get_secret_value() if update.prometheus_token is not None else ""
    if supplied and update.clear_token:
        raise ValueError("Choose either a replacement token or removal")
    target = update.prometheus_url.strip().rstrip("/")
    current_token = current.prometheus_token.get_secret_value()
    if target != current.prometheus_url.rstrip("/") and current_token and not supplied and not update.clear_token:
        raise ValueError("Re-enter or remove the Prometheus token when changing the URL")
    token = "" if update.clear_token else (supplied or current_token)
    return _validate(Connection(prometheus_url=target, prometheus_token=token))


def save_configuration(update: PrometheusUpdate) -> dict:
    path: Path = get_settings().prometheus_config_file
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_descriptor = os.open(path.with_suffix(".lock"), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_descriptor, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        connection = candidate_connection(update)
        serialized = json.dumps({"prometheus_url": connection.prometheus_url,
                                 "prometheus_token": connection.prometheus_token.get_secret_value()},
                                ensure_ascii=False).encode("utf-8")
        if len(serialized) > MAX_CONFIG_BYTES:
            raise ValueError("Prometheus setup exceeds the storage size limit")
        descriptor, temporary = tempfile.mkstemp(prefix=".prometheus-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return configuration_view()


def prometheus_client() -> PrometheusClient:
    connection, _source = effective_connection()
    return PrometheusClient(connection.prometheus_url, get_settings().prometheus_timeout_seconds,
                            bearer_token=connection.prometheus_token)
