"""Metadata-only persistence for versioned agent packages."""

from aqa_core.persistence.database import (
    DEFAULT_DATABASE_URL,
    build_engine,
    create_session_factory,
    get_database_url,
)
from aqa_core.persistence.models import ArtifactMetadataRecord, Base, AgentPackageRecord
from aqa_core.persistence.repository import (
    DuplicatePackageVersionError,
    ImmutablePackageVersionError,
    PackageRepository,
)

__all__ = [
    "ArtifactMetadataRecord",
    "AgentPackageRecord",
    "Base",
    "DEFAULT_DATABASE_URL",
    "DuplicatePackageVersionError",
    "ImmutablePackageVersionError",
    "PackageRepository",
    "build_engine",
    "create_session_factory",
    "get_database_url",
]
