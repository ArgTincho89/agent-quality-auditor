"""Repository operations for metadata-only agent package persistence."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from aqa_core.contracts import AgentManifest, AgentPackage, ArtifactMetadata
from aqa_core.persistence.models import (
    AgentPackageRecord,
    ArtifactMetadataRecord,
    AuditRunRecord,
)


class DuplicatePackageVersionError(ValueError):
    """Raised when a package identity/version has already been stored."""


class ImmutablePackageVersionError(ValueError):
    """Raised when ingested bytes differ from an immutable package version."""


class PackageRepository:
    """Persist and reconstruct package contracts without touching artifact bytes."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, package: AgentPackage) -> AgentPackage:
        """Insert a package version, preserving extensible fields and artifact order."""
        existing = self._session.scalar(
            select(AgentPackageRecord.id).where(
                AgentPackageRecord.package_id == package.package_id,
                AgentPackageRecord.version == package.version,
            )
        )
        if existing is not None:
            raise self._duplicate_error(package)

        record = AgentPackageRecord(
            package_id=package.package_id,
            version=package.version,
            manifest_json=(
                package.manifest.model_dump(mode="json") if package.manifest is not None else None
            ),
            extra_fields=dict(package.model_extra or {}),
            artifacts=[
                self._artifact_record(artifact, position)
                for position, artifact in enumerate(package.artifacts)
            ],
            package_fingerprint=package.package_fingerprint,
        )
        try:
            with self._session.begin_nested():
                self._session.add(record)
                self._session.flush()
        except IntegrityError as error:
            duplicate_exists = self._session.scalar(
                select(AgentPackageRecord.id).where(
                    AgentPackageRecord.package_id == package.package_id,
                    AgentPackageRecord.version == package.version,
                )
            )
            if duplicate_exists is not None:
                raise self._duplicate_error(package) from error
            raise
        return self._to_contract(record)

    def get(self, package_id: str, version: str) -> AgentPackage | None:
        """Return one exact package version, or None when it does not exist."""
        record = self._session.scalar(
            select(AgentPackageRecord)
            .options(selectinload(AgentPackageRecord.artifacts))
            .where(
                AgentPackageRecord.package_id == package_id,
                AgentPackageRecord.version == version,
            )
        )
        return self._to_contract(record) if record is not None else None

    def record_ingestion(
        self,
        package_id: str,
        version: str,
        fingerprint: str,
        artifacts: dict[str, tuple[str, int, str]],
    ) -> AgentPackage | None:
        """Attach verified blob metadata once, or return an identical ingestion."""
        record = self._session.scalar(
            select(AgentPackageRecord)
            .options(selectinload(AgentPackageRecord.artifacts))
            .where(
                AgentPackageRecord.package_id == package_id,
                AgentPackageRecord.version == version,
            )
            .with_for_update()
        )
        if record is None:
            return None
        if record.package_fingerprint is not None:
            if record.package_fingerprint != fingerprint:
                raise ImmutablePackageVersionError
            return self._to_contract(record)

        if len(artifacts) != len(record.artifacts):
            raise ValueError("Ingestion inventory does not match stored package metadata.")
        for item in record.artifacts:
            details = artifacts.get(item.path)
            if details is None:
                raise ValueError("Ingestion inventory does not match stored package metadata.")
            item.sha256, item.size_bytes, item.storage_key = details
        record.package_fingerprint = fingerprint
        self._session.flush()
        return self._to_contract(record)

    def list(self, limit: int | None = None, offset: int = 0) -> list[AgentPackage]:
        """List packages in deterministic order, optionally as a bounded page."""
        statement = (
            select(AgentPackageRecord)
            .options(selectinload(AgentPackageRecord.artifacts))
            .order_by(AgentPackageRecord.package_id, AgentPackageRecord.version)
        )
        if limit is not None:
            statement = statement.limit(limit)
        if offset:
            statement = statement.offset(offset)
        records = self._session.scalars(statement).all()
        return [self._to_contract(record) for record in records]

    def list_versions(self, package_id: str) -> list[str] | None:
        """List versions in deterministic order, or return None for an unknown package."""
        versions = self._session.scalars(
            select(AgentPackageRecord.version)
            .where(AgentPackageRecord.package_id == package_id)
            .order_by(AgentPackageRecord.version)
        ).all()
        return list(versions) if versions else None

    @staticmethod
    def _artifact_record(artifact: ArtifactMetadata, position: int) -> ArtifactMetadataRecord:
        return ArtifactMetadataRecord(
            position=position,
            path=artifact.path,
            kind=artifact.kind,
            media_type=artifact.media_type,
            metadata_json=artifact.metadata,
            extra_fields=dict(artifact.model_extra or {}),
            sha256=artifact.sha256,
            size_bytes=artifact.size_bytes,
            storage_key=artifact.storage_key,
        )

    @classmethod
    def _to_contract(cls, record: AgentPackageRecord) -> AgentPackage:
        manifest = (
            AgentManifest.model_validate(record.manifest_json)
            if record.manifest_json is not None
            else None
        )
        artifacts = [
            ArtifactMetadata.model_validate(
                {
                    "path": item.path,
                    "kind": item.kind,
                    "media_type": item.media_type,
                    "metadata": item.metadata_json,
                    "sha256": item.sha256,
                    "size_bytes": item.size_bytes,
                    "storage_key": item.storage_key,
                    **item.extra_fields,
                }
            )
            for item in record.artifacts
        ]
        return AgentPackage.model_validate(
            {
                "package_id": record.package_id,
                "version": record.version,
                "manifest": manifest,
                "artifacts": artifacts,
                "package_fingerprint": record.package_fingerprint,
                **record.extra_fields,
            }
        )

    @staticmethod
    def _duplicate_error(package: AgentPackage) -> DuplicatePackageVersionError:
        return DuplicatePackageVersionError(
            f"Package version already exists: {package.package_id}@{package.version}"
        )


class AuditRunRepository:
    """Persist and retrieve completed audit-run snapshots."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        *,
        run_id: str,
        package_id: str,
        version: str,
        overall_state: str,
        overall_outcome: str,
        results: dict[str, object],
    ) -> AuditRunRecord:
        record = AuditRunRecord(
            run_id=run_id,
            package_id=package_id,
            version=version,
            overall_state=overall_state,
            overall_outcome=overall_outcome,
            results_json=results,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def get(self, run_id: str) -> AuditRunRecord | None:
        return self._session.get(AuditRunRecord, run_id)

    def list_recent(self, limit: int) -> list[AuditRunRecord]:
        statement = (
            select(AuditRunRecord)
            .order_by(AuditRunRecord.created_at.desc(), AuditRunRecord.run_id)
            .limit(limit)
        )
        return list(self._session.scalars(statement))
