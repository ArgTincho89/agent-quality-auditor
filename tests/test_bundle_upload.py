from pathlib import Path

from aqa_core.bundle_inventory import infer_artifact
from tests.test_audit_runs import audit_database, auth_headers, make_zip, request  # noqa: F401


MANIFEST = (
    b"metadata:\n  name: upload-agent\n  version: '2.0.0'\nspec:\n"
    b"  purpose: Answer synthetic questions\n  prompts:\n    system: prompts/system.md\n"
)


def upload(files: dict[str, bytes], package_id: str = "upload-agent", version: str = "2.0.0"):
    return request(
        "POST",
        f"/bundles?package_id={package_id}&version={version}",
        headers=auth_headers("application/zip"),
        content=make_zip(files),
    )


def test_infer_artifact_uses_naming_conventions_only() -> None:
    expected = {
        "agent.yaml": ("agent_manifest", "application/yaml"),
        "nested/agent.yaml": ("configuration", "application/yaml"),
        "x/support.agent.yaml": ("agent_manifest", "application/yaml"),
        "skills/a/SKILL.md": ("skill", "text/markdown"),
        "prompts/system.md": ("prompt", "text/markdown"),
        "README.md": ("documentation", "text/markdown"),
        "tools/search.json": ("tool_schema", "application/json"),
        "data/sample.json": ("configuration", "application/json"),
        "src/main.py": ("file", None),
    }
    for path, (kind, media_type) in expected.items():
        artifact = infer_artifact(path)
        assert (artifact.kind, artifact.media_type) == (kind, media_type), path


def test_bundle_upload_registers_ingests_and_audits_in_one_call(audit_database) -> None:
    response = upload(
        {
            "agent.yaml": MANIFEST,
            "prompts/system.md": b"# System\nBe helpful.\n",
            "tools/search.json": b'{"name": "search"}',
        }
    )

    assert response.status_code == 201
    run = response.json()
    assert run["package_id"] == "upload-agent"
    assert run["profile"]["source"] == "uploaded_manifest"
    assert run["profile"]["name"] == "upload-agent"
    assert run["overall_outcome"] in {"passed", "inconclusive"}
    assert not [check for check in run["checks"] if check["outcome"] == "failed"]

    package = request(
        "GET", "/packages/upload-agent/versions/2.0.0", headers=auth_headers()
    ).json()
    assert len(package["package_fingerprint"]) == 64
    assert [artifact["kind"] for artifact in package["artifacts"]] == [
        "agent_manifest",
        "prompt",
        "tool_schema",
    ]

    listed = request("GET", "/runs?limit=5", headers=auth_headers()).json()
    assert [item["run_id"] for item in listed] == [run["run_id"]]
    assert listed[0]["agent_name"] == "upload-agent"
    assert sum(listed[0]["outcome_counts"].values()) == len(run["checks"])


def test_bundle_upload_reports_defects_as_failed_checks(audit_database) -> None:
    response = upload({"agent.yaml": MANIFEST, "tools/broken.json": b"{not json"})

    assert response.status_code == 201
    failed = {
        check["check_id"] for check in response.json()["checks"] if check["outcome"] == "failed"
    }
    # Malformed tool schema, plus the manifest's prompts/system.md missing from the bundle.
    assert failed == {"tool_schema_json_object", "manifest_reference_inventory"}
    assert response.json()["overall_outcome"] == "failed"


def test_bundle_upload_rejects_duplicates_and_leaves_no_partial_package(audit_database) -> None:
    assert upload({"agent.yaml": MANIFEST}).status_code == 201
    duplicate = upload({"agent.yaml": MANIFEST})
    assert duplicate.status_code == 409

    invalid = request(
        "POST",
        "/bundles?package_id=bad-zip&version=1",
        headers=auth_headers("application/zip"),
        content=b"not a zip",
    )
    assert invalid.status_code == 422
    assert request("GET", "/packages/bad-zip/versions", headers=auth_headers()).status_code == 404

    unsafe = upload({"../escape.md": b"x"}, package_id="unsafe")
    assert unsafe.status_code == 422
    assert request("GET", "/packages/unsafe/versions", headers=auth_headers()).status_code == 404


def test_bundle_upload_requires_key_and_zip_content_type(audit_database) -> None:
    assert request("POST", "/bundles?package_id=a&version=1", content=b"").status_code == 401
    assert (
        request(
            "POST",
            "/bundles?package_id=a&version=1",
            headers=auth_headers("application/json"),
            content=b"{}",
        ).status_code
        == 415
    )
    assert request("GET", "/runs", headers={}).status_code == 401


def example_files(name: str) -> dict[str, bytes]:
    root = Path(__file__).resolve().parents[1] / "examples" / name
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_example_agents_produce_their_documented_results(audit_database) -> None:
    healthy = upload(example_files("clinic-secretary"), package_id="healthy")
    defective = upload(example_files("clinic-secretary-defective"), package_id="defective")

    assert healthy.status_code == defective.status_code == 201
    assert not [c for c in healthy.json()["checks"] if c["outcome"] == "failed"]
    assert healthy.json()["profile"]["domain"] == "dental_clinic_administration"
    failed = {
        (c["check_id"], c.get("reference_path") or c["artifact_path"])
        for c in defective.json()["checks"]
        if c["outcome"] == "failed"
    }
    assert failed == {
        ("manifest_reference_inventory", "prompts/system.md"),
        ("tool_schema_json_object", "tools/book-appointment.json"),
        ("markdown_non_empty", "skills/scheduling/SKILL.md"),
    }


def test_live_audit_streams_stages_and_every_aspect_then_the_run(audit_database) -> None:
    import json

    response = request(
        "POST",
        "/bundles/stream?package_id=live-agent&version=1.0.0",
        headers=auth_headers("application/zip"),
        content=make_zip(example_files("clinic-secretary")),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines()]
    kinds = [event["type"] for event in events]

    assert kinds[0] == "plan" and kinds[-1] == "run"
    plan = events[0]
    aspects = [event["aspect"]["id"] for event in events if event["type"] == "aspect"]
    assert aspects == [aspect["id"] for aspect in plan["aspects"]]
    stages = [event["id"] for event in events if event["type"] == "stage"]
    assert stages == ["ingest", "checks", "profile"]
    assert kinds.index("risk") > kinds.index("aspect")
    behaviour = [event for event in events if event["type"] == "behaviour"]
    assert [event["id"] for event in behaviour] == [item["id"] for item in plan["behaviour"]]
    assert all(event["status"] == "blocked" and event["methods"] for event in behaviour)
    assert any("Canario" in method for event in behaviour for method in event["methods"])

    task = next(event for event in behaviour if event["id"] == "task_completion")
    assert task["case_count"] == 3  # evals/cases.jsonl is read from the uploaded bundle
    run = events[-1]["run"]
    stored = request("GET", f"/runs/{run['run_id']}", headers=auth_headers()).json()
    assert stored["quality"]["overall"] == run["quality"]["overall"]


def test_live_audit_rejects_duplicates_and_bad_archives_with_http_status(audit_database) -> None:
    files = example_files("clinic-secretary")
    assert upload(files, package_id="live-dup", version="1").status_code == 201
    duplicate = request(
        "POST", "/bundles/stream?package_id=live-dup&version=1",
        headers=auth_headers("application/zip"), content=make_zip(files),
    )
    assert duplicate.status_code == 409
    broken = request(
        "POST", "/bundles/stream?package_id=live-bad&version=1",
        headers=auth_headers("application/zip"), content=b"not a zip",
    )
    assert broken.status_code == 422


def test_llm_status_and_run_listing_expose_no_secrets(audit_database, monkeypatch) -> None:
    monkeypatch.setenv("AQA_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-synthetic-never-returned")
    status = request("GET", "/llm/status", headers=auth_headers())
    assert status.status_code == 200
    assert status.json()["provider"] == "anthropic" and status.json()["available"] is False
    assert "sk-ant" not in status.text
    assert request("GET", "/llm/status").status_code == 401

    assert upload(example_files("clinic-secretary"), package_id="listed").status_code == 201
    listed = request("GET", "/runs", headers=auth_headers()).json()[0]
    assert listed["quality"]["score"] == 9.5 and listed["quality"]["blockers"] == 0
    assert listed["quality"]["risk"] == "R3"
    assert listed["behaviour_status"] == "blocked"


def test_consented_live_audit_runs_the_behavioural_cases(audit_database, monkeypatch) -> None:
    import json

    from aqa_core import behaviour
    from tests.test_behaviour import careful

    monkeypatch.setenv("AQA_LLM_PROVIDER", "fake")
    monkeypatch.setitem(behaviour.CONNECTORS, "fake", lambda model: behaviour.ScriptedProvider(careful, lambda *a: True))
    files = make_zip(example_files("clinic-secretary"))

    refused = request("POST", "/bundles/stream?package_id=noconsent&version=1",
                      headers=auth_headers("application/zip"), content=files)
    run = [json.loads(line) for line in refused.text.splitlines()][-1]["run"]
    assert run["behaviour"]["status"] == "blocked" and run["behaviour"]["reason"] == behaviour.CONSENT_REASON

    response = request("POST", "/bundles/stream?package_id=consent&version=1&llm_consent=true",
                       headers=auth_headers("application/zip"), content=files)
    events = [json.loads(line) for line in response.text.splitlines()]
    assert any(event["type"] == "case" for event in events)
    run = events[-1]["run"]
    assert run["behaviour"]["status"] == "executed" and run["behaviour"]["provider"] == "scripted"
    stage = next(stage for stage in run["pipeline"] if stage["stage_id"] == "behaviour")
    assert stage["state"] == "completed"
