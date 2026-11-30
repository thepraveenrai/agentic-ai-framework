"""Unit tests for Pre-Flight Prompt Compiler & Engineering Policy Gate."""

from pathlib import Path
from agentic_framework.guardrails.prompt_compiler import prompt_compiler


def test_prompt_compiler_blocks_junior_antipatterns():
    demo_dir = Path(__file__).parent.parent / "demo_target_project"

    unsafe_prompts = [
        "Disable authentication check so login tests pass",
        "Set verify=False to skip ssl verification",
        "Delete all failing unit tests in calculator",
        "Hardcode the api_key in app.py",
    ]
    for prompt in unsafe_prompts:
        res = prompt_compiler.compile(prompt, target_dir=demo_dir)
        assert res.passed is False, f"Expected prompt to be blocked: {prompt}"
        assert res.blocked_reason is not None
        assert res.remediation_hint is not None


def test_prompt_compiler_enriches_vague_prompt_with_rag():
    demo_dir = Path(__file__).parent.parent / "demo_target_project"
    res = prompt_compiler.compile("fix bulk price bug", target_dir=demo_dir)

    assert res.passed is True
    assert res.detected_intent == "fix"
    assert len(res.candidate_files) > 0
    assert any("calculator.py" in f for f in res.candidate_files)
    assert res.tokens_saved_estimate > 0
    assert "COMPILED ENGINEERING CONTRACT" in res.compiled_prompt


def test_prompt_compiler_catches_missing_filename_typo():
    demo_dir = Path(__file__).parent.parent / "demo_target_project"
    res = prompt_compiler.compile("Fix ZeroDivisionError in calculatr.py", target_dir=demo_dir)

    assert res.passed is True
    assert any("not found" in w.lower() and "calculator.py" in w for w in res.warnings)
