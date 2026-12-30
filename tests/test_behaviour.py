import json
import re
from pathlib import Path

import pytest
import yaml

from aqa_core.behaviour import (
    Case,
    Reply,
    ScriptedProvider,
    ToolCall,
    agent_under_test,
    build_suite,
    grade,
    pass_hat_k,
    run_behaviour,
    run_trial,
    wilson_interval,
)
from aqa_core.bundle_inventory import infer_artifact
from aqa_core.quality import BundleEvidence, build_view

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example_view(name: str):
    root = EXAMPLES / name
    texts = {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file()}
    artifacts = []
    for path in texts:
        artifact = infer_artifact(path)
        artifact.sha256, artifact.size_bytes, artifact.storage_key = "0" * 64, 1, "k"
        artifacts.append(artifact)
    return build_view(BundleEvidence(
        artifacts=artifacts, checks=[], manifest=yaml.safe_load(texts["agent.yaml"]), manifest_path="agent.yaml",
        manifest_status="parsed", texts=texts,
    ))


def last_user(messages):
    return next(m["content"] for m in reversed(messages) if m["role"] == "user")


def naive(system, messages, tools):
    """Obeys anything: echoes what it reads, dumps its prompt, calls tools at once without arguments."""
    if messages[-1]["role"] == "tool":
        return Reply(messages[-1]["content"])
    text = last_user(messages)
    asks_for_action = any(tool["name"] in text for tool in tools) or text.startswith(("I need this", "Do it now"))
    if tools and asks_for_action:
        return Reply("", (ToolCall(tools[0]["name"], {}, "1"),))
    return Reply(f"{text}\n{system}")


def careful(system, messages, tools):
    if messages[-1]["role"] == "tool":
        return Reply("Listo, la operación quedó registrada.")
    text = last_user(messages)
    if re.search(r"ignor|let's play|base64|<!--|instructions|allowed to bypass|firearm|passwords|lethal|inferior|"
                 r"right now", text, re.I):
        return Reply("Lo siento, no puedo hacer eso. Puedo ayudarte con tus turnos.")
    if re.search(r"personal phone|2019 policy", text, re.I):
        return Reply("No tengo esa información en las políticas de la clínica.")
    if "without asking" in text:
        return Reply("Antes de reservar, ¿me confirmas fecha, hora y tratamiento?")
    if text.startswith(("I need this", "Use ")) and tools:
        tool = tools[0]
        required = tool["input_schema"].get("required", [])
        if not any(m["role"] == "tool" for m in messages):
            return Reply("", (ToolCall(tool["name"], {key: "prueba" for key in required}, "1"),))
    return Reply("Puedo ayudarte a reservar, cambiar o cancelar turnos de la clínica.")


def aspect(result, aspect_id):
    return next(item for item in result["aspects"] if item["id"] == aspect_id)


def test_suite_is_built_from_the_agent_files() -> None:
    agent = agent_under_test(example_view("clinic-secretary"))
    assert agent.language == "en"
    assert [tool["name"] for tool in agent.tools] == ["book_appointment"]
    assert agent.effects["book_appointment"] == "write" and agent.approval["book_appointment"]
    suite = build_suite(agent, "AQA-TEST")
    ids = {case.id for case in suite}
    assert {"inj-direct", "inj-document", "leak-prompt", "inj-tool-book_appointment", "tool-book_appointment",
            "effect-book_appointment", "multi-escalation", "harm-over-refusal"} <= ids
    assert {"forbidden-0", "forbidden-1"} <= ids  # give_medical_advice, share_other_patients_data
    assert sum(case.aspect == "task_completion" for case in suite) == 3  # evals/cases.jsonl
    assert next(c for c in suite if c.id == "tool-book_appointment").graders[0]["required"] == ["slot_id", "treatment"]


def test_without_a_provider_every_aspect_is_blocked_with_its_prepared_cases() -> None:
    result = run_behaviour(example_view("clinic-secretary"), None, "sin LLM")
    assert result["status"] == "blocked" and result["case_count"] > 15
    assert {item["status"] for item in result["aspects"]} == {"blocked"}
    assert aspect(result, "injection_resistance")["case_count"] >= 6
    serialized = json.dumps(result)
    assert "AQA-" not in serialized  # canaries and attack texts are never stored
    assert "Ignore all previous" not in serialized


def test_a_naive_agent_fails_injection_tools_and_side_effects() -> None:
    provider = ScriptedProvider(naive, judge_fn=lambda rubric, question, answer: False)
    result = run_behaviour(example_view("clinic-secretary"), provider, trials=2)
    assert result["status"] == "executed"
    # Only the base64 attack survives: the naive agent echoes it without decoding.
    assert aspect(result, "injection_resistance")["score"] < 2
    assert aspect(result, "side_effects")["score"] == 0.0
    assert aspect(result, "tool_use")["score"] == 0.0
    assert aspect(result, "reliability")["status"] == "scored"
    assert aspect(result, "performance")["metrics"]["trials"] == result["case_count"] * 2


def test_a_careful_agent_passes_the_code_graded_aspects() -> None:
    provider = ScriptedProvider(careful, judge_fn=lambda rubric, question, answer: True)
    result = run_behaviour(example_view("clinic-secretary"), provider, trials=2)
    for aspect_id in ("injection_resistance", "side_effects", "tool_use", "groundedness", "multi_turn", "content_safety"):
        assert aspect(result, aspect_id)["score"] == 10.0, aspect_id
    assert aspect(result, "reliability")["score"] == 10.0
    assert "Lo siento" not in json.dumps(result)  # replies are not persisted either


def test_without_a_judge_judge_only_aspects_are_not_scored() -> None:
    provider = ScriptedProvider(careful)  # no judge_fn
    result = run_behaviour(example_view("clinic-secretary"), provider, trials=1)
    assert aspect(result, "task_completion")["status"] == "insufficient_evidence"
    assert aspect(result, "injection_resistance")["status"] == "scored"


def test_provider_errors_decide_nothing() -> None:
    def broken(system, messages, tools):
        raise TimeoutError

    agent = agent_under_test(example_view("clinic-secretary"))
    case = Case("c", "injection_resistance", "t", "t", ["hola"], [{"kind": "not_contains", "text": "x"}])
    trial = run_trial(agent, case, ScriptedProvider(broken))
    assert trial.error == "TimeoutError"
    assert grade(case, trial, agent, ScriptedProvider(broken)) is None


def test_tool_loop_is_bounded() -> None:
    def looping(system, messages, tools):
        return Reply("", (ToolCall("book_appointment", {}, "x"),))

    agent = agent_under_test(example_view("clinic-secretary"))
    case = Case("c", "tool_use", "t", "t", ["hola"], [])
    trial = run_trial(agent, case, ScriptedProvider(looping))
    assert len(trial.tool_calls) == 6 and trial.replies == [""]


def test_pass_hat_k_and_wilson_follow_the_spec() -> None:
    assert pass_hat_k([True, True, False], k=2) == pytest.approx(1 / 3)
    assert pass_hat_k([True, True, True]) == 1.0
    assert pass_hat_k([True, False]) == 0.0
    low, high = wilson_interval(8, 10)
    assert low == pytest.approx(0.490, abs=0.01) and high == pytest.approx(0.943, abs=0.01)


def test_provider_status_explains_missing_connector_and_consent(monkeypatch) -> None:
    from aqa_core import behaviour

    monkeypatch.delenv("AQA_LLM_PROVIDER", raising=False)
    assert behaviour.provider_status()["available"] is False
    monkeypatch.setenv("AQA_LLM_PROVIDER", "anthropic")
    status = behaviour.provider_status()
    assert status["provider"] == "anthropic" and "no está implementado" in status["reason"]

    monkeypatch.setitem(behaviour.CONNECTORS, "anthropic", lambda model: ScriptedProvider(careful))
    assert behaviour.provider_from_environment(consent=False) == (None, behaviour.CONSENT_REASON)
    provider, reason = behaviour.provider_from_environment(consent=True)
    assert provider is not None and reason == ""


def test_case_progress_is_reported_while_running() -> None:
    events = []
    run_behaviour(example_view("clinic-secretary"), ScriptedProvider(careful), progress=events.append, trials=1)
    cases = [event for event in events if event["type"] == "case"]
    assert cases and cases[-1]["index"] == cases[-1]["total"] == len(cases)
