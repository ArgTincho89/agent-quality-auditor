"""Metadata-only contracts for agent packages and future audit state."""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ExtensibleModel(BaseModel):
    """Base for contracts that preserve domain-specific fields."""

    model_config = ConfigDict(extra="allow")


class AgentManifest(ExtensibleModel):
    """Loose manifest data; unrecognized fields are retained as metadata."""


class ArtifactMetadata(ExtensibleModel):
    """A reference to an artifact, not its contents or executable form."""

    path: str
    kind: str
    media_type: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    sha256: str | None = None
    size_bytes: int | None = None
    storage_key: str | None = None


class AgentPackage(ExtensibleModel):
    """A versioned package inventory with an optional manifest."""

    package_id: str
    version: str
    manifest: AgentManifest | None = None
    artifacts: list[ArtifactMetadata]
    package_fingerprint: str | None = None


class Applicability(str, Enum):
    APPLICABLE = "applicable"
    INAPPLICABLE = "inapplicable"
    UNDETERMINED = "undetermined"


class ExecutionStatus(str, Enum):
    NOT_RUN = "not_run"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    UNSUPPORTED = "unsupported"
    DEGRADED = "degraded"
    FAILED = "failed"


class Outcome(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    NOT_ASSESSED = "not_assessed"


class EvidenceMode(str, Enum):
    SUPPORTED = "supported"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    NOT_REQUIRED = "not_required"


class AuditStageState(ExtensibleModel):
    """State and result dimensions for one future pipeline stage."""

    stage_id: str
    applicability: Applicability
    execution_status: ExecutionStatus
    outcome: Outcome
    evidence_mode: EvidenceMode
    evidence_refs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def passed_requires_supported_completion(self) -> "AuditStageState":
        if self.outcome is Outcome.PASSED and (
            self.applicability is not Applicability.APPLICABLE
            or self.execution_status is not ExecutionStatus.COMPLETED
            or self.evidence_mode
            not in (EvidenceMode.SUPPORTED, EvidenceMode.NOT_REQUIRED)
        ):
            raise ValueError(
                "A passed outcome requires an applicable, completed stage "
                "with supported or not-required evidence."
            )
        return self


class AuditPipelineState(ExtensibleModel):
    """Future pipeline execution state; it does not imply a running service."""

    pipeline_id: str
    execution_status: ExecutionStatus
    stages: list[AuditStageState]
