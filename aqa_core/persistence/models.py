"""Portable SQLAlchemy models for packages, artifact references, and audit runs."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Base metadata used by explicit Alembic migrations."""


class AgentPackageRecord(Base):
    """A single immutable package version and its metadata-only inventory."""

    __tablename__ = "agent_packages"
    __table_args__ = (
        UniqueConstraint("package_id", "version", name="uq_agent_packages_identity_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    package_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(255), nullable=False)
    manifest_json: Mapped[dict[str, Any] | None] = mapped_column("manifest", JSON)
    extra_fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
    )
    package_fingerprint: Mapped[str | None] = mapped_column(String(64))

    artifacts: Mapped[list["ArtifactMetadataRecord"]] = relationship(
        back_populates="package",
        cascade="all, delete-orphan",
        order_by="ArtifactMetadataRecord.position",
    )


class ArtifactMetadataRecord(Base):
    """An ordered artifact reference; artifact bytes are stored elsewhere."""

    __tablename__ = "artifact_metadata"
    __table_args__ = (
        UniqueConstraint("package_record_id", "position", name="uq_artifact_package_position"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    package_record_id: Mapped[int] = mapped_column(
        ForeignKey("agent_packages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    path: Mapped[str] = mapped_column(String(2048), nullable=False)
    kind: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str | None] = mapped_column(String(255))
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, nullable=False, default=dict)
    extra_fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    storage_key: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )

    package: Mapped[AgentPackageRecord] = relationship(back_populates="artifacts")


class AuditRunRecord(Base):
    """Persist one completed static package preflight and its serialized evidence."""

    __tablename__ = "audit_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    package_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(255), nullable=False)
    overall_state: Mapped[str] = mapped_column(String(32), nullable=False)
    overall_outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.current_timestamp()
    )
    results_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
