"""Validation and read-only Kubernetes clients for database-backed clusters."""

from sqlalchemy import select

from kubepilot.audit.store import Cluster, SessionLocal
from kubepilot.core.kubernetes import (
    ConfigurationUnavailable,
    KubernetesClient,
    cluster_kubernetes_client,
)


class NoKubernetesCluster(RuntimeError):
    """Raised when no enabled kubeconfig-backed cluster exists."""


NoMonitoringCluster = NoKubernetesCluster


def resolve_cluster(cluster_id: str | None = None) -> Cluster:
    """Return an enabled cluster, preferring the requested cluster."""
    with SessionLocal() as db:
        if cluster_id:
            row = db.get(Cluster, cluster_id)
        else:
            row = db.scalar(
                select(Cluster)
                .where(Cluster.enabled.is_(True), Cluster.kubeconfig_ciphertext.is_not(None))
                .order_by(Cluster.created_at.asc())
                .limit(1)
            )
        if row is None or not row.enabled or not row.kubeconfig_ciphertext:
            raise NoKubernetesCluster("No enabled Kubernetes cluster is configured")
        return row


def cluster_client(cluster: Cluster, timeout_seconds: float) -> KubernetesClient:
    return cluster_kubernetes_client(cluster, timeout_seconds)


__all__ = [
    "ConfigurationUnavailable",
    "NoKubernetesCluster",
    "NoMonitoringCluster",
    "cluster_client",
    "resolve_cluster",
]
