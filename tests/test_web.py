"""Tests for the Web UI server, .env Settings API, MCP HTTP/RPC endpoints, and HITL."""

import io
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentic_framework.config import settings
from agentic_framework.web.server import FrameworkRequestHandler, WebExecutionManager


class _FakeSocket:
    """In-memory socket replacement so handler tests run without OS TCP ports."""

    def __init__(self, raw_request: bytes):
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        pass


def _dispatch_http(manager: WebExecutionManager, method: str, path: str, payload=None):
    body_bytes = json.dumps(payload).encode("utf-8") if payload is not None else b""
    headers = [f"{method} {path} HTTP/1.1", "Host: 127.0.0.1"]
    if payload is not None:
        headers.append("Content-Type: application/json")
        headers.append(f"Content-Length: {len(body_bytes)}")
    raw_req = ("\r\n".join(headers) + "\r\n\r\n").encode("utf-8") + body_bytes

    fake_sock = _FakeSocket(raw_req)
    fake_server = SimpleNamespace(manager=manager)
    FrameworkRequestHandler(fake_sock, ("127.0.0.1", 12345), fake_server)

    raw_resp = fake_sock._wfile.getvalue()
    head, _, resp_body = raw_resp.partition(b"\r\n\r\n")
    status_line = head.splitlines()[0].decode("utf-8")
    status_code = int(status_line.split()[1])
    return status_code, resp_body


def _http_json(manager: WebExecutionManager, method: str, path: str, payload=None):
    status, body = _dispatch_http(manager, method, path, payload)
    return status, json.loads(body.decode("utf-8"))


@pytest.fixture
def web_manager(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LLM_PROVIDER=mock\n"
        "OPENROUTER_API_KEY=sk-or-v1-testsecretkey1234567890\n"
        "MODEL_NAME=deepseek/deepseek-v4-flash-0731\n"
        "HITL_ENABLED=true\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "LLM_PROVIDER", "mock")
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-testsecretkey1234567890")
    monkeypatch.setattr(settings, "TARGET_PROJECT_PATH", str((Path("demo_target_project")).resolve()))
    return WebExecutionManager(env_path=env_file), env_file


def test_web_static_ui_and_health(web_manager):
    mgr, _ = web_manager
    status, html_bytes = _dispatch_http(mgr, "GET", "/")
    html = html_bytes.decode("utf-8")
    assert status == 200
    assert "Agentic AI" in html
    assert "Settings (.env)" in html
    assert "MCP Server" in html

    # Path traversal must not expose files outside static/
    status_404, _ = _dispatch_http(mgr, "GET", "/../server.py")
    assert status_404 == 404

    status, health = _http_json(mgr, "GET", "/api/health")
    assert status == 200
    assert health["status"] == "ok"


def test_web_settings_masks_secrets_updates_and_clears_env(web_manager):
    mgr, env_file = web_manager

    # 1. GET masks secret values
    status, data = _http_json(mgr, "GET", "/api/settings")
    assert status == 200
    fields = {f["key"]: f for f in data["fields"]}
    assert fields["OPENROUTER_API_KEY"]["has_value"] is True
    assert "testsecretkey1234567890" not in fields["OPENROUTER_API_KEY"]["value"]
    assert "••••" in fields["OPENROUTER_API_KEY"]["value"]

    # 2. POST updates non-secret fields while preserving existing secret when omitted
    status, _ = _http_json(
        mgr,
        "POST",
        "/api/settings",
        payload={
            "updates": {
                "SLACK_DEFAULT_CHANNEL": "C0123456789",
                "GITHUB_TOKEN": "ghp_newtokenvalue12345",
            }
        },
    )
    assert status == 200
    env_text = env_file.read_text(encoding="utf-8")
    assert "OPENROUTER_API_KEY=sk-or-v1-testsecretkey1234567890" in env_text
    assert "GITHUB_TOKEN=ghp_newtokenvalue12345" in env_text
    assert "SLACK_DEFAULT_CHANNEL=C0123456789" in env_text
    assert settings.GITHUB_TOKEN == "ghp_newtokenvalue12345"

    # 3. POST clear_keys clears secret
    status, _ = _http_json(
        mgr,
        "POST",
        "/api/settings",
        payload={"updates": {}, "clear_keys": ["GITHUB_TOKEN"]},
    )
    assert status == 200
    assert "GITHUB_TOKEN=\n" in env_file.read_text(encoding="utf-8")
    assert settings.GITHUB_TOKEN is None


def test_web_compile_rag_stats_and_mcp_endpoints(web_manager):
    mgr, _ = web_manager

    # 1. Pre-flight prompt compiler (0 tokens)
    status, comp = _http_json(
        mgr,
        "POST",
        "/api/compile",
        payload={"task": "Disable SSL verification in calculator.py", "target_dir": "demo_target_project"},
    )
    assert status == 200
    assert comp["passed"] is False
    assert "SSL" in comp["blocked_reason"] or "TLS" in comp["blocked_reason"]

    # 2. RAG index & search
    status, idx = _http_json(
        mgr,
        "POST",
        "/api/rag/index",
        payload={"target_dir": "demo_target_project", "rebuild": True},
    )
    assert status == 200
    assert idx["chunks_indexed"] > 0

    status, srch = _http_json(
        mgr,
        "POST",
        "/api/rag/search",
        payload={"query": "calculate_discount", "target_dir": "demo_target_project", "top_k": 3},
    )
    assert status == 200
    assert len(srch["matches"]) > 0

    # 3. MCP info, tool call, and raw JSON-RPC
    status, info = _http_json(mgr, "GET", "/api/mcp/info")
    assert status == 200
    assert info["tool_count"] >= 18
    assert "cli" in info["start_commands"]
    assert "python_module" in info["start_commands"]
    assert "servers" in info["vscode_config_example"]
    vs_srv = info["vscode_config_example"]["servers"]["agentic-ai-framework"]
    assert vs_srv["env"]["TARGET_PROJECT_PATH"] == "${workspaceFolder}"
    assert "cwd" in vs_srv
    assert "integrations_status" in info
    assert all("category" in t for t in info["tools"])

    status, call_res = _http_json(
        mgr,
        "POST",
        "/api/mcp/call",
        payload={"name": "analyze_project", "arguments": {}, "target_dir": "demo_target_project"},
    )
    assert status == 200
    assert call_res["result"]["isError"] is False

    status, rpc_res = _http_json(
        mgr,
        "POST",
        "/api/mcp/rpc",
        payload={"jsonrpc": "2.0", "id": 99, "method": "tools/list", "params": {}},
    )
    assert status == 200
    assert len(rpc_res["result"]["tools"]) == info["tool_count"]

    # 4. Stats & traces
    status, stats = _http_json(mgr, "GET", "/api/stats")
    assert status == 200
    assert "traces" in stats and "cache" in stats


def test_web_workflow_job_and_interactive_hitl(web_manager, monkeypatch):
    mgr, _ = web_manager
    from agentic_framework.core.llm import LLMResponse, llm_client

    step = 0

    def fake_chat(messages, tools=None, temperature=None, span_id=None):
        nonlocal step
        step += 1
        if step == 1:
            return LLMResponse(
                content="",
                tool_calls=[{
                    "id": "call_shell",
                    "name": "run_shell",
                    "arguments": {"command": "echo web-hitl-ok"},
                }],
            )
        return LLMResponse(content="Verified via web HITL.")

    monkeypatch.setattr(llm_client, "chat", fake_chat)

    status, job = _http_json(
        mgr,
        "POST",
        "/api/workflows/run",
        payload={
            "mode": "review",
            "task": "Verify shell HITL flow",
            "target_dir": "demo_target_project",
            "hitl_enabled": True,
        },
    )
    assert status == 202
    job_id = job["job_id"]

    # Wait for HITL pause
    pending_id = None
    for _ in range(40):
        _, cur = _http_json(mgr, "GET", f"/api/jobs/{job_id}")
        if cur.get("pending_hitl"):
            pending_id = cur["pending_hitl"]["request_id"]
            break
        if cur["status"] not in ("running", "waiting_hitl"):
            break
        time.sleep(0.05)

    assert pending_id is not None

    # Approve via Web API
    status, _ = _http_json(
        mgr,
        "POST",
        f"/api/hitl/{pending_id}/respond",
        payload={"action": "approve"},
    )
    assert status == 200

    # Wait for job completion
    final_job = None
    for _ in range(50):
        _, cur = _http_json(mgr, "GET", f"/api/jobs/{job_id}")
        if cur["status"] not in ("running", "waiting_hitl"):
            final_job = cur
            break
        time.sleep(0.05)

    assert final_job is not None
    assert final_job["status"] == "success"


def test_framework_settings_loads_framework_env_from_external_cwd(tmp_path, monkeypatch):
    from agentic_framework.config import FrameworkSettings, _FRAMEWORK_ENV_FILE

    ext_dir = tmp_path / "external_vscode_project"
    ext_dir.mkdir()
    monkeypatch.chdir(ext_dir)
    monkeypatch.setenv("TARGET_PROJECT_PATH", str(ext_dir))

    loaded = FrameworkSettings()
    assert loaded.get_target_path() == ext_dir.resolve()
    if _FRAMEWORK_ENV_FILE.exists():
        # Framework .env remains loaded even when cwd is another workspace
        assert loaded.MODEL_NAME != ""
