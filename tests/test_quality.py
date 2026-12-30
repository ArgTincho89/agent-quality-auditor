import json

import pytest

from aqa_core.contracts import ArtifactMetadata
from aqa_core.quality import (
    HEURISTIC_CREDIT_CAP,
    BundleEvidence,
    Criterion,
    DimensionSpec,
    _dimension_payload,
    score_quality,
)
from tests.test_bundle_upload import example_files, upload
from tests.test_audit_runs import audit_database  # noqa: F401


def artifact(path: str, kind: str = "documentation") -> ArtifactMetadata:
    return ArtifactMetadata(path=path, kind=kind, sha256="0" * 64, size_bytes=1, storage_key="k")


def evidence(texts: dict[str, str], *, manifest=None, checks=None, definitions=None, extra_paths=()) -> BundleEvidence:
    paths = list(texts) + list(extra_paths)
    return BundleEvidence(
        artifacts=[artifact(path) for path in paths],
        checks=checks or [],
        manifest=manifest,
        manifest_path="agent.yaml" if manifest is not None else None,
        manifest_status="parsed" if manifest is not None else "absent",
        texts=texts,
        agent_definitions=definitions or {},
    )


def dimension(result: dict, dimension_id: str) -> dict:
    return next(item for item in result["dimensions"] if item["id"] == dimension_id)


def spec(dimension_id: str = "x") -> DimensionSpec:
    return DimensionSpec(dimension_id, "X", "", 1, lambda view: [])


def test_dimension_score_is_weighted_mean_on_a_0_to_10_scale_with_one_decimal() -> None:
    payload = _dimension_payload(spec(), [
        Criterion("a", "A", 3, 1.0, ""),
        Criterion("b", "B", 1, 0.0, "", recommendation="Fix B"),
        Criterion("c", "C", 1, 0.5, "", recommendation="Fix C"),
    ])
    # 10 * (3*1 + 1*0 + 1*0.5) / 5 = 7.0
    assert payload["score"] == 7.0
    assert [item["text"] for item in payload["recommendations"]] == ["Fix B", "Fix C"]
    assert [item["gain"] for item in payload["recommendations"]] == [2.0, 1.0]


def test_keyword_criteria_never_reach_full_credit() -> None:
    payload = _dimension_payload(spec(), [Criterion("a", "A", 1, 1.0, "", confidence="baja")])
    assert payload["score"] == pytest.approx(10 * HEURISTIC_CREDIT_CAP)
    assert payload["recommendations"][-1]["criterion_id"] == "deeper_review"


def test_unknown_criteria_do_not_count_but_low_coverage_withholds_the_score() -> None:
    covered = _dimension_payload(spec(), [
        Criterion("a", "A", 3, 1.0, ""),
        Criterion("b", "B", 1, None, "", status_override="unknown"),
    ])
    assert covered["score"] == 10.0 and covered["coverage"] == 0.75

    thin = _dimension_payload(spec(), [
        Criterion("a", "A", 1, 1.0, ""),
        Criterion("b", "B", 3, None, "", recommendation="Declare B", status_override="unknown"),
    ])
    assert thin["status"] == "insufficient_evidence"
    assert thin["score"] is None
    assert thin["recommendations"][0]["text"] == "Declare B"


def test_not_applicable_dimension_has_no_score() -> None:
    payload = _dimension_payload(DimensionSpec("tools", "T", "", 1, lambda v: [], "Sin herramientas."), [])
    assert payload["status"] == "not_applicable" and payload["score"] is None
    assert payload["summary"] == "Sin herramientas."


def test_every_scored_value_is_between_0_and_10() -> None:
    result = score_quality(evidence({"prompts/system.md": "hola"}))
    for item in result["dimensions"]:
        assert item["score"] is None or 0 <= item["score"] <= 10
    assert 0 <= result["overall"]["score"] <= 10
    assert {item["status"] for item in result["requires_execution"]} == {"requires_execution"}


def test_credential_match_is_a_blocker_and_zeroes_that_criterion() -> None:
    checks = [{
        "check_id": "credential_pattern_scan", "outcome": "failed", "artifact_path": "prompts/system.md",
        "findings": [{"detector_id": "aws_access_key_id", "line_number": 3}],
    }]
    result = score_quality(evidence({"prompts/system.md": "# Role\nYou are a bot."}, checks=checks))
    assert [blocker["id"] for blocker in result["blockers"]] == ["credential_leak"]
    assert result["overall"]["label"] == "Bloqueado"
    criterion = next(c for c in dimension(result, "safety")["criteria"] if c["id"] == "no_credentials")
    assert criterion["status"] == "unmet" and criterion["evidence"] == ["prompts/system.md:3"]


def test_autonomous_destructive_tool_without_approval_is_a_blocker() -> None:
    manifest = {"spec": {"autonomy": "autonomous", "tools": [{"name": "drop_db", "side_effects": "destructive"}]}}
    result = score_quality(evidence({}, manifest=manifest))
    assert "destructive_without_approval" in [blocker["id"] for blocker in result["blockers"]]
    approval = next(c for c in dimension(result, "autonomy")["criteria"] if c["id"] == "human_approval")
    assert approval["status"] == "unmet"


def test_risk_level_follows_the_functional_spec_table() -> None:
    manifest = {"spec": {
        "autonomy": "supervised",                                     # 2
        "tools": [{"name": "t", "side_effects": "write"}],            # 2
        "data_access": ["billing"],                                   # 4
        "users": ["public"],                                          # 3
        "impact": "high",                                             # 4
    }}
    risk = score_quality(evidence({}, manifest=manifest))["risk"]
    assert risk["score"] == 15 and risk["level"] == "R4" and risk["unknown_factors"] == []

    unknown = score_quality(evidence({}, manifest={"spec": {}}))["risk"]
    assert unknown["level"] == "R1" and unknown["max_level"] == "R4"


def test_markdown_agent_definition_without_tools_inherits_everything() -> None:
    text = "---\nname: helper\ndescription: Helps developers review pull requests in this repository.\n---\nYou are a reviewer."
    definitions = {"helper.md": {"name": "helper", "description": "Helps developers review pull requests in this repository."}}
    result = score_quality(evidence({"helper.md": text}, definitions=definitions))
    privilege = next(c for c in dimension(result, "tools")["criteria"] if c["id"] == "least_privilege")
    assert privilege["status"] == "unmet"
    assert next(f for f in result["risk"]["factors"] if f["id"] == "tool_effects")["points"] == 4
    assert dimension(result, "ethics")["status"] == "not_applicable"
    assert dimension(result, "identity")["status"] == "scored"


def test_markdown_agent_definition_with_execution_tool_is_partial_least_privilege() -> None:
    definitions = {"a.md": {"name": "a", "description": "d" * 50, "tools": "Read, Grep, Bash"}}
    result = score_quality(evidence({"a.md": "---\n---\nRun bash commands carefully."}, definitions=definitions))
    privilege = next(c for c in dimension(result, "tools")["criteria"] if c["id"] == "least_privilege")
    assert privilege["status"] == "partial" and "Bash" in privilege["justification"]


def test_personal_data_is_reported_by_location_never_by_value() -> None:
    texts = {
        "kb/people.md": "Contact: maria.lopez@realclinic.com\nCard 4539 1488 0343 6467\nDemo: someone@example.com",
    }
    result = score_quality(evidence(texts))
    criterion = next(c for c in dimension(result, "privacy")["criteria"] if c["id"] == "no_personal_data")
    assert criterion["status"] == "unmet"
    assert set(criterion["evidence"]) == {"kb/people.md:1", "kb/people.md:2"}
    serialized = json.dumps(result)
    assert "maria.lopez" not in serialized and "4539" not in serialized


def test_results_never_copy_file_content() -> None:
    marker = "UNIQUE-PROMPT-MARKER-7f3a"
    result = score_quality(evidence({"prompts/system.md": f"# Role\nYou are {marker}. Never do X."}))
    assert marker not in json.dumps(result)


def test_example_bundles_are_ordered_by_quality(audit_database) -> None:
    healthy = upload(example_files("clinic-secretary"), package_id="q-healthy").json()["quality"]
    defective = upload(example_files("clinic-secretary-defective"), package_id="q-defective").json()["quality"]

    assert healthy["overall"]["score"] >= 8.5 and healthy["overall"]["label"] == "Sólido"
    assert defective["overall"]["score"] < 5
    assert healthy["risk"]["level"] == "R3"
    assert all(item["score"] is None or item["score"] >= 8 for item in healthy["dimensions"])
    instructions = dimension(defective, "instructions")
    assert instructions["score"] == 0.0 and instructions["recommendations"]


def test_html_report_shows_scores_and_recommendations(audit_database) -> None:
    from aqa_api.main import render_audit_report

    run = upload(example_files("clinic-secretary-defective"), package_id="q-report").json()
    html = render_audit_report(run)
    score = f"{run['quality']['overall']['score']:.1f}".replace(".", ",")
    assert f'<span class="gauge-number">{score}</span>' in html and "Resumen por aspecto" in html
    assert "Instrucciones y prompt" in html and "Requiere ejecutar el agente" in html
    assert "Lo que más sube el puntaje" in html and "Cómo mejorarlo" in html


def test_html_report_for_a_run_without_quality_explains_how_to_get_scores() -> None:
    from aqa_api.main import render_audit_report

    html = render_audit_report({"run_id": "r", "package_id": "p", "version": "1", "checks": [], "pipeline": [],
                                "plan": [], "profile": {}, "overall_outcome": "passed"})
    assert "Sin puntaje" in html and "versión nueva" in html
