"""Model Context Protocol (MCP) Client Adapter.

Registers external MCP tool manifests into the framework's ToolRegistry and
dispatches calls via a bound executor callback or external stdio JSON-RPC server.
"""

import json
import subprocess
from typing import Any, Callable, Dict, List, Optional
from agentic_framework.mcp.tools import tool_registry, ToolDefinition
from agentic_framework.core.hitl import ActionRiskLevel


class MCPClient:
    """Extensible MCP client adapter for integrating external MCP tool manifests."""

    def __init__(
        self,
        server_name: str = "external_mcp",
        server_command: Optional[List[str]] = None,
        executor: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ):
        self.server_name = server_name
        self.server_command = server_command
        self.executor = executor

    def call_stdio_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Invoke a tool on a configured external MCP server subprocess over stdio JSON-RPC."""
        if not self.server_command:
            return (
                f"Error: Remote MCP tool '{tool_name}' has no bound executor or server_command."
            )

        payload = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": arguments},
            }),
        ]) + "\n"

        try:
            proc = subprocess.run(
                self.server_command,
                input=payload,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            for line in reversed(proc.stdout.splitlines()):
                line = line.strip()
                if not line:
                    continue
                resp = json.loads(line)
                if resp.get("id") == 2:
                    if "error" in resp:
                        return f"Error from remote MCP '{self.server_name}': {resp['error']}"
                    content = resp.get("result", {}).get("content", [])
                    if content and isinstance(content, list):
                        return str(content[0].get("text", ""))
                    return json.dumps(resp.get("result", {}))
            return f"Error: No response for '{tool_name}' from MCP server '{self.server_name}'."
        except Exception as exc:
            return f"Error invoking remote MCP '{self.server_name}/{tool_name}': {exc}"

    def register_remote_tools(
        self,
        tools_manifest: List[Dict[str, Any]],
        executor: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
    ) -> int:
        """Register tools from an external MCP server manifest into the tool registry."""
        bound_executor = executor or self.executor
        count = 0

        for item in tools_manifest:
            name = item.get("name")
            desc = item.get("description", "")
            schema = item.get("inputSchema", {})

            if not name:
                continue

            def make_caller(tool_name: str):
                def caller(**kwargs):
                    if bound_executor is not None:
                        return bound_executor(tool_name, kwargs)
                    if self.server_command:
                        return self.call_stdio_tool(tool_name, kwargs)
                    return (
                        f"Error: External MCP tool '{self.server_name}.{tool_name}' is registered "
                        f"as a manifest adapter without a bound executor or server_command."
                    )
                return caller

            tool_def = ToolDefinition(
                name=f"mcp_{self.server_name}_{name}",
                description=f"(From {self.server_name}) {desc}",
                parameters=schema,
                func=make_caller(name),
                risk_level=ActionRiskLevel.LOW,
            )
            tool_registry.register(tool_def)
            count += 1

        return count


mcp_client = MCPClient()
