"""Unit Tests for MCP Tools and JSON-RPC Server."""

import pytest
from agentic_framework.mcp.tools import tool_registry
from agentic_framework.mcp.server import mcp_server


def test_mcp_tools_registration():
    tools = tool_registry.list_tools()
    tool_names = [t["name"] for t in tools]
    assert "read_file" in tool_names
    assert "apply_patch" in tool_names
    assert "run_shell" in tool_names
    assert "search_code" in tool_names


def test_mcp_server_initialize():
    req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {},
    }
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 1
    assert "protocolVersion" in resp["result"]
    assert resp["result"]["serverInfo"]["name"] == "agentic-ai-framework-mcp"


def test_mcp_server_tools_list():
    req = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/list",
        "params": {},
    }
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 2
    assert "tools" in resp["result"]
    assert len(resp["result"]["tools"]) > 0


def test_mcp_server_tools_call():
    req = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {
            "name": "analyze_project",
            "arguments": {},
        },
    }
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 3
    assert not resp["result"]["isError"]
    assert "languages" in resp["result"]["content"][0]["text"].lower()


def test_mcp_server_tools_call_missing_or_invalid_name():
    # Missing name
    req = {
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {},
    }
    resp = mcp_server.handle_request(req)
    assert resp["id"] == 4
    assert "error" in resp
    assert resp["error"]["code"] == -32602

    # None name
    req_none = {
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {"name": None},
    }
    resp_none = mcp_server.handle_request(req_none)
    assert resp_none["id"] == 5
    assert "error" in resp_none
    assert resp_none["error"]["code"] == -32602


def test_mcp_tools_enforce_workspace_sandbox(tmp_path, monkeypatch):
    """Ensure read/write/list tools block escaping TARGET_PROJECT_PATH."""
    from agentic_framework.config import settings

    workspace = tmp_path / "sandbox_proj"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET=123", encoding="utf-8")

    monkeypatch.setattr(settings, "TARGET_PROJECT_PATH", str(workspace))

    read_res = tool_registry.get("read_file").func(file_path="../secret.txt")
    write_res = tool_registry.get("write_file").func(file_path="../pwned.py", content="x = 1")
    list_res = tool_registry.get("list_directory").func(directory_path="..")

    assert "Security Error" in read_res
    assert "Security Error" in write_res
    assert "Security Error" in list_res
    assert not (tmp_path / "pwned.py").exists()


def test_mcp_run_stdio_does_not_hang_on_hitl_or_corrupt_stdout(tmp_path, monkeypatch):
    """Verify mcp-serve keeps stdout pure JSON-RPC and skips interactive Prompt.ask."""
    import io
    import json
    import sys
    from agentic_framework.config import settings
    from agentic_framework.core.hitl import hitl_manager

    workspace = tmp_path / "mcp_ws"
    workspace.mkdir()
    monkeypatch.setattr(settings, "TARGET_PROJECT_PATH", str(workspace))
    monkeypatch.setattr(hitl_manager, "enabled", True)
    monkeypatch.setattr(settings, "HITL_ENABLED", True)

    requests = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}),
        json.dumps({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "write_file",
                "arguments": {"file_path": "hello.py", "content": "def greet():\n    return 'hi'\n"},
            },
        }),
    ]) + "\n"

    fake_stdin = io.StringIO(requests)
    fake_stdout = io.StringIO()
    fake_stderr = io.StringIO()

    monkeypatch.setattr(sys, "stdin", fake_stdin)
    monkeypatch.setattr(sys, "stdout", fake_stdout)
    monkeypatch.setattr(sys, "stderr", fake_stderr)

    mcp_server.run_stdio()

    # Every line written to stdout MUST parse cleanly as JSON-RPC, with no notification response
    lines = [line for line in fake_stdout.getvalue().splitlines() if line.strip()]
    assert len(lines) == 2
    resp1 = json.loads(lines[0])
    resp2 = json.loads(lines[1])
    assert resp1["id"] == 1
    assert resp2["id"] == 2
    assert "Successfully wrote" in resp2["result"]["content"][0]["text"]
    assert (workspace / "hello.py").exists()


def test_mcp_client_manifest_adapter_with_executor_and_unconfigured():
    """Verify MCPClient dispatches through bound executor and fails clearly when unbound."""
    from agentic_framework.mcp.client import MCPClient

    manifest = [{"name": "ping_service", "description": "Ping remote", "inputSchema": {"type": "object"}}]

    # Unbound client returns explicit adapter error instead of fake success
    unbound = MCPClient(server_name="unbound_test")
    assert unbound.register_remote_tools(manifest) == 1
    res_unbound = tool_registry.get("mcp_unbound_test_ping_service").func()
    assert "Error:" in res_unbound

    # Bound client invokes real executor callback
    bound = MCPClient(
        server_name="bound_test",
        executor=lambda name, args: f"ok:{name}:{args.get('x')}",
    )
    assert bound.register_remote_tools(manifest) == 1
    res_bound = tool_registry.get("mcp_bound_test_ping_service").func(x=42)
    assert res_bound == "ok:ping_service:42"
