"""Validation and Prometheus clients for database-backed clusters."""

import ipaddress
from urllib.parse import urlsplit

from pydantic import SecretStr
from sqlalchemy import select

from kubepilot.audit.store import Cluster, SessionLocal
from kubepilot.observability.prometheus import PrometheusClient


class NoMonitoringCluster(RuntimeError):
    """Raised when no enabled database-backed monitoring target exists."""


def validate_prometheus_url(value: str) -> str:
    """Validate a Prometheus base URL entered by an administrator."""
    url = value.strip().rstrip("/")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        if (
            parsed.scheme not in {"http", "https"}
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.port == 0
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
            or "\\" in url
        ):
            raise ValueError
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified):
            raise ValueError
    except (ValueError, UnicodeError):
        raise ValueError(
            "Invalid Prometheus URL. Use an HTTP(S) endpoint without credentials, query parameters, "
            "or a loopback/link-local IP address."
        ) from None
    return url


def cluster_prometheus_client(cluster: Cluster, timeout_seconds: float) -> PrometheusClient:
    return PrometheusClient(
        cluster.prometheus_url,
        timeout_seconds,
        bearer_token=SecretStr(cluster.prometheus_token or ""),
    )


def resolve_cluster(cluster_id: str | None = None) -> Cluster:
    """Return an enabled target, preferring the requested cluster."""
    with SessionLocal() as db:
        if cluster_id:
            row = db.get(Cluster, cluster_id)
        else:
            row = db.scalar(
                select(Cluster)
                .where(Cluster.enabled.is_(True))
                .order_by(Cluster.created_at.asc())
                .limit(1)
            )
        if row is None or not row.enabled:
            raise NoMonitoringCluster("No enabled monitoring cluster is configured")
        return row
