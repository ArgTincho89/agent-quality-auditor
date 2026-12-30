import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aqa_core import (
    AgentPackage,
    Applicability,
    AuditPipelineState,
    AuditStageState,
    EvidenceMode,
    ExecutionStatus,
    Outcome,
)


FIXTURES = Path(__file__).parent / "fixtures" / "bundles"


@pytest.mark.parametrize(
    ("fixture_name", "expected_domain", "minimum_artifacts"),
    [
        ("software_engineering_agent.json", "software_engineering", 4),
        ("clinic_secretary_agent.json", "clinic_administration", 3),
    ],
)
def test_example_bundles_preserve_multiple_artifact_references(
    fixture_name: str, expected_domain: str, minimum_artifacts: int
) -> None:
    package = AgentPackage.model_validate_json(
        (FIXTURES / fixture_name).read_text(encoding="utf-8")
    )

    assert package.manifest is not None
    assert package.manifest.model_extra["domain"] == expected_domain
    assert len(package.artifacts) >= minimum_artifacts
    assert all(artifact.path and artifact.kind for artifact in package.artifacts)


def test_manifest_is_optional() -> None:
    package = AgentPackage(
        package_id="manifest-free-agent",
        version="1",
        artifacts=[{"path": "instructions.md", "kind": "prompt"}],
    )

    assert package.manifest is None


def test_unknown_artifact_kinds_and_manifest_fields_are_retained() -> None:
    package = AgentPackage.model_validate(
        {
            "package_id": "extensible-agent",
            "version": "2",
            "manifest": {"custom_domain_field": {"region": "example"}},
            "artifacts": [
                {
                    "path": "custom/agent-card.toml",
                    "kind": "vendor.agent_card.v2",
                    "vendor_metadata": {"revision": 7},
                }
            ],
        }
    )

    assert package.manifest is not None
    assert package.manifest.model_extra["custom_domain_field"] == {"region": "example"}
    assert package.artifacts[0].kind == "vendor.agent_card.v2"
    assert package.artifacts[0].model_extra["vendor_metadata"] == {"revision": 7}


def test_pipeline_contract_keeps_state_dimensions_separate() -> None:
    stage = AuditStageState(
        stage_id="policy-check",
        applicability=Applicability.APPLICABLE,
        execution_status=ExecutionStatus.COMPLETED,
        outcome=Outcome.PASSED,
        evidence_mode=EvidenceMode.SUPPORTED,
        evidence_refs=["evidence://sample/1"],
    )
    pipeline = AuditPipelineState(
        pipeline_id="future-audit-1",
        execution_status=ExecutionStatus.COMPLETED,
        stages=[stage],
    )

    assert pipeline.stages[0].applicability is Applicability.APPLICABLE
    assert pipeline.stages[0].execution_status is ExecutionStatus.COMPLETED
    assert pipeline.stages[0].outcome is Outcome.PASSED
    assert pipeline.stages[0].evidence_mode is EvidenceMode.SUPPORTED
    assert pipeline.stages[0].evidence_refs == ["evidence://sample/1"]


@pytest.mark.parametrize(
    "state",
    [
        {"applicability": "inapplicable", "execution_status": "completed", "evidence_mode": "supported"},
        {"applicability": "applicable", "execution_status": "unsupported", "evidence_mode": "supported"},
        {"applicability": "applicable", "execution_status": "not_run", "evidence_mode": "supported"},
        {"applicability": "applicable", "execution_status": "degraded", "evidence_mode": "supported"},
        {"applicability": "applicable", "execution_status": "completed", "evidence_mode": "degraded"},
    ],
)
def test_nonpassing_states_cannot_be_labeled_passed(state: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        AuditStageState(
            stage_id="invalid-pass",
            outcome=Outcome.PASSED,
            **state,
        )


def test_invalid_enum_values_are_rejected() -> None:
    with pytest.raises(ValidationError):
        AuditStageState(
            stage_id="invalid-enum",
            applicability="maybe",
            execution_status="completed",
            outcome="passed",
            evidence_mode="supported",
        )


def test_fixtures_are_metadata_only() -> None:
    for fixture_path in FIXTURES.glob("*.json"):
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        assert "content" not in fixture
        assert all("content" not in artifact for artifact in fixture["artifacts"])

    clinic = json.loads(
        (FIXTURES / "clinic_secretary_agent.json").read_text(encoding="utf-8")
    )
    assert clinic["manifest"]["data_handling"]["patient_data_included"] is False
