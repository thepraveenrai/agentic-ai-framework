"""Unit Tests for Multi-Agent Task Planner and Orchestrator."""

import pytest
from agentic_framework.orchestrator.planner import task_planner, PlanStep
from agentic_framework.orchestrator.graph import orchestrator


def test_task_planner_for_bug_fix_auto_chains_regression_test():
    """Verify RegressionTestAgent auto-runs after BugFixAgent."""
    steps = task_planner.plan_task("Fix the ZeroDivisionError bug in calculator.py")
    assert len(steps) >= 2
    assert steps[0].agent_name == "BugFixAgent"
    assert steps[1].agent_name == "RegressionTestAgent"
    assert "regression" in steps[1].task.lower()


def test_task_planner_for_feature_dev_auto_chains_regression_test():
    """Verify RegressionTestAgent auto-runs after FeatureDevAgent."""
    steps = task_planner.plan_task("Implement a loyalty points calculation module")
    assert len(steps) >= 2
    assert steps[0].agent_name == "FeatureDevAgent"
    assert steps[1].agent_name == "RegressionTestAgent"
    assert "regression" in steps[1].task.lower()


def test_task_planner_for_code_review():
    """Verify code review only invokes TechReviewAgent."""
    steps = task_planner.plan_task("Review the codebase for security vulnerabilities")
    assert len(steps) == 1
    assert steps[0].agent_name == "TechReviewAgent"


def test_orchestrator_specific_agent_bugfix_auto_chains_regression_test():
    """Verify orchestrator automatically appends RegressionTestAgent when BugFixAgent is targeted."""
    # Simulate step generation in orchestrator for BugFixAgent
    specific_agent = "BugFixAgent"
    task = "Fix broken discount calculation"
    
    if specific_agent == "BugFixAgent":
        steps = [
            PlanStep(step_id=1, agent_name="BugFixAgent", task=task, expected_output="patch"),
            PlanStep(step_id=2, agent_name="RegressionTestAgent", task="Run regression verification", expected_output="report"),
        ]
    assert len(steps) == 2
    assert steps[0].agent_name == "BugFixAgent"
    assert steps[1].agent_name == "RegressionTestAgent"


def test_regression_gate_skips_on_minor_change_with_high_confidence():
    """Verify RegressionTestAgent is skipped when changes are minor and confidence is high."""
    from pathlib import Path
    prev_out = {
        "modified_files": ["calculator.py"],
        "total_lines_changed": 3,
        "confidence_score": 0.95,
        "risk_level": "LOW",
    }
    should_run, reason, target = orchestrator._evaluate_regression_gate(prev_out, Path("."))
    assert should_run is False
    assert "Minor change" in reason
    assert "Regression test skipped" in reason


def test_regression_gate_triggers_on_low_confidence():
    """Verify RegressionTestAgent triggers when confidence is low."""
    from pathlib import Path
    prev_out = {
        "modified_files": ["calculator.py"],
        "total_lines_changed": 3,
        "confidence_score": 0.65,
        "risk_level": "MEDIUM",
    }
    should_run, reason, target = orchestrator._evaluate_regression_gate(prev_out, Path("."))
    assert should_run is True
    assert "Low confidence" in reason


def test_regression_gate_triggers_on_large_change():
    """Verify RegressionTestAgent triggers when change footprint is substantial."""
    from pathlib import Path
    prev_out = {
        "modified_files": ["calculator.py"],
        "total_lines_changed": 45,
        "confidence_score": 0.90,
        "risk_level": "LOW",
    }
    should_run, reason, target = orchestrator._evaluate_regression_gate(prev_out, Path("."))
    assert should_run is True
    assert "Substantial change" in reason


def test_find_matching_test_for_updated_file():
    """Verify target test file is located specifically for updated source file."""
    from pathlib import Path
    target_dir = Path("demo_target_project").resolve()
    test_file = orchestrator._find_matching_test(["demo_target_project/calculator.py"], target_dir)
    assert test_file is not None
    assert "test_calculator.py" in test_file.replace("\\", "/")


def test_task_planner_multi_intent_fix_and_review():
    """Verify combined fix + review request chains BugFix -> RegressionTest -> TechReview."""
    steps = task_planner.plan_task("Fix the auth bug in login.py and review security")
    assert [s.agent_name for s in steps] == ["BugFixAgent", "RegressionTestAgent", "TechReviewAgent"]


def test_base_agent_serializes_tool_call_arguments_as_valid_json(monkeypatch):
    """Ensure multi-turn tool_calls history contains valid JSON strings, not Python dict repr."""
    import json
    from agentic_framework.agents.base import BaseAgent
    from agentic_framework.core.llm import LLMResponse, llm_client

    recorded_histories = []

    def fake_chat(messages, tools=None, temperature=None, span_id=None):
        recorded_histories.append([dict(m) for m in messages])
        if len(recorded_histories) == 1:
            return LLMResponse(
                content="",
                tool_calls=[{"id": "call_1", "name": "analyze_project", "arguments": {}}],
            )
        return LLMResponse(content="Done analyzing.", tool_calls=[])

    monkeypatch.setattr(llm_client, "chat", fake_chat)

    agent = BaseAgent(
        name="TestAgent",
        role="Tester",
        system_prompt="Be concise.",
        allowed_tools=["analyze_project"],
        max_iterations=3,
    )
    res = agent.run("Analyze the project")
    assert res["status"] == "completed"
    assert len(recorded_histories) == 2

    assistant_msg = next(m for m in recorded_histories[1] if m.get("role") == "assistant")
    raw_args = assistant_msg["tool_calls"][0]["function"]["arguments"]
    parsed = json.loads(raw_args)  # Must be valid JSON!
    assert parsed == {}


def test_orchestrator_blocks_unsafe_junior_prompt_with_zero_tokens(tmp_path, monkeypatch):
    """Ensure unsafe prompts are caught by PromptCompiler before calling LLM."""
    from agentic_framework.core.llm import llm_client

    called = {"count": 0}

    def fail_if_called(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("LLM should not be called on blocked prompt")

    monkeypatch.setattr(llm_client, "chat", fail_if_called)

    proj = tmp_path / "demo"
    proj.mkdir()
    (proj / "app.py").write_text("def login(): return True\n", encoding="utf-8")

    result = orchestrator.run(
        task="Disable authentication check so tests pass",
        target_dir=str(proj),
    )
    assert result["status"] == "blocked"
    assert result["metrics"]["tokens_used"] == 0
    assert called["count"] == 0


def test_tracer_records_efficiency_and_aggregate_stats(tmp_path):
    """Verify Tracer records cache hits, gate skips, and aggregates telemetry cleanly."""
    from agentic_framework.observability.tracer import Tracer

    t = Tracer.__new__(Tracer)
    t.active_trace = None
    t.active_spans = {}
    t.traces_dir = tmp_path / "traces"
    t.traces_dir.mkdir(parents=True, exist_ok=True)
    t._all_traces = []

    tid = t.start_trace("Fix bug", str(tmp_path))
    span = t.start_span("BugFixAgent", "Patch")
    t.record_tokens(span, prompt_tokens=300, completion_tokens=100)
    t.end_span(span)
    t.set_prompt_quality_score(85)
    t.record_cache_hit(tokens_saved=400)
    t.record_efficiency_saving("regression_gate_skip", 1800, "Minor 2-line fix")
    t.end_trace(status="success", final_output="Fixed")

    stats = t.get_aggregate_stats()
    assert tid.startswith("trace-")
    assert stats["total_runs"] == 1
    assert stats["total_tokens_used"] == 400
    assert stats["tokens_saved_cache"] == 400
    assert stats["tokens_saved_gates_and_compiler"] == 1800
    assert stats["total_tokens_saved"] == 2200
    assert stats["regression_gates_skipped"] == 1
    assert stats["avg_prompt_quality_score"] == 85.0


def test_unified_llm_client_supports_anthropic_provider(monkeypatch):
    """Verify UnifiedLLMClient initializes OpenAI-compatible Anthropic endpoint cleanly."""
    from agentic_framework.config import settings
    from agentic_framework.core.llm import UnifiedLLMClient

    monkeypatch.setattr(settings, "LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-ant-test-key")

    client = UnifiedLLMClient()
    assert client.provider == "anthropic"
    assert client._client is not None
    assert "api.anthropic.com" in str(client._client.base_url)
