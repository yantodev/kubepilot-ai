from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, Integer, String, Text, create_engine, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from kubepilot.core.config import get_settings


class Base(DeclarativeBase):
    pass


class Cluster(Base):
    __tablename__ = "clusters"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Legacy Prometheus columns remain nullable for additive upgrades. New code
    # never reads them; kubeconfig_ciphertext is the source of truth.
    prometheus_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    prometheus_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    kubeconfig_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    kube_context: Mapped[str | None] = mapped_column(String(253), nullable=True)
    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="unknown", nullable=False)
    status_message: Mapped[str] = mapped_column(String(255), default="Not tested", nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class ChangeRequest(Base):
    __tablename__ = "change_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    cluster_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    namespace: Mapped[str] = mapped_column(String(63), nullable=False)
    workload: Mapped[str] = mapped_column(String(253), nullable=False)
    proposed_cpu_millicores: Mapped[int] = mapped_column(Integer, nullable=False)
    proposed_memory_mib: Mapped[int] = mapped_column(Integer, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    requested_by: Mapped[str] = mapped_column(String(255), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(36), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


_settings = get_settings()
_engine = create_engine(_settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)


def init_store() -> None:
    Base.metadata.create_all(_engine)
    # Additive migration: retain old records without guessing a cluster identity.
    with _engine.begin() as connection:
        if connection.dialect.name == "postgresql":
            connection.execute(text("ALTER TABLE change_requests ADD COLUMN IF NOT EXISTS cluster_id VARCHAR(36)"))
            connection.execute(text("ALTER TABLE clusters ADD COLUMN IF NOT EXISTS kubeconfig_ciphertext TEXT"))
            connection.execute(text("ALTER TABLE clusters ADD COLUMN IF NOT EXISTS kube_context VARCHAR(253)"))
        elif "cluster_id" not in {column["name"] for column in inspect(connection).get_columns("change_requests")}:
            connection.execute(text("ALTER TABLE change_requests ADD COLUMN cluster_id VARCHAR(36)"))
        if connection.dialect.name != "postgresql":
            columns = {column["name"] for column in inspect(connection).get_columns("clusters")}
            if "kubeconfig_ciphertext" not in columns:
                connection.execute(text("ALTER TABLE clusters ADD COLUMN kubeconfig_ciphertext TEXT"))
            if "kube_context" not in columns:
                connection.execute(text("ALTER TABLE clusters ADD COLUMN kube_context VARCHAR(253)"))


def record_event(db, actor: str, action: str, resource_type: str, resource_id: str, detail: str, *, commit: bool = True) -> None:
    db.add(AuditEvent(actor=actor, action=action, resource_type=resource_type, resource_id=resource_id, detail=detail))
    if commit:
        db.commit()


def list_requests(db) -> list[ChangeRequest]:
    return list(db.scalars(select(ChangeRequest).order_by(ChangeRequest.created_at.desc())).all())


def list_events(db) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(200)).all())
