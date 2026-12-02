"""Local Web UI & HTTP JSON API Server for Agentic AI Framework.

Exposes all CLI capabilities (run, fix, review, feature, test, compile,
RAG index/search, telemetry stats/traces, HITL approvals), the MCP JSON-RPC
server/playground, and a .env Settings manager over a zero-dependency stdlib
ThreadingHTTPServer.
"""

import json
import mimetypes
import re
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from dotenv import dotenv_values

from agentic_framework.config import settings
from agentic_framework.core.caching import cache
from agentic_framework.core.hitl import ActionRiskLevel, HITLDecision, hitl_manager
from agentic_framework.core.llm import llm_client
from agentic_framework.guardrails.prompt_compiler import prompt_compiler
from agentic_framework.mcp.server import mcp_server
from agentic_framework.mcp.tools import tool_registry
from agentic_framework.observability.tracer import tracer
from agentic_framework.rag.retriever import retriever
from agentic_framework.utils.project_analyzer import ProjectAnalyzer


STATIC_DIR = Path(__file__).resolve().parent / "static"

SECRET_SETTING_KEYS = {
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GITLAB_TOKEN",
    "GITHUB_TOKEN",
    "JIRA_API_TOKEN",
    "GMAIL_APP_PASSWORD",
    "SLACK_BOT_TOKEN",
}

SETTINGS_SCHEMA: List[Dict[str, Any]] = [
    # LLM Provider
    {"key": "LLM_PROVIDER", "group": "llm", "type": "select", "options": ["openrouter", "openai", "anthropic", "mock"], "label": "LLM Provider"},
    {"key": "MODEL_NAME", "group": "llm", "type": "text", "label": "Model ID"},
    {"key": "MODEL_TEMPERATURE", "group": "llm", "type": "number", "label": "Temperature"},
    {"key": "MAX_TOKENS", "group": "llm", "type": "number", "label": "Max Tokens"},
    {"key": "REQUEST_TIMEOUT_SECONDS", "group": "llm", "type": "number", "label": "Request Timeout (s)"},
    {"key": "OPENROUTER_API_KEY", "group": "llm", "type": "secret", "label": "OpenRouter API Key"},
    {"key": "OPENROUTER_BASE_URL", "group": "llm", "type": "text", "label": "OpenRouter Base URL"},
    {"key": "OPENROUTER_HTTP_REFERER", "group": "llm", "type": "text", "label": "OpenRouter HTTP Referer"},
    {"key": "OPENROUTER_APP_NAME", "group": "llm", "type": "text", "label": "OpenRouter App Name"},
    {"key": "OPENAI_API_KEY", "group": "llm", "type": "secret", "label": "OpenAI API Key"},
    {"key": "OPENAI_BASE_URL", "group": "llm", "type": "text", "label": "OpenAI Base URL"},
    {"key": "ANTHROPIC_API_KEY", "group": "llm", "type": "secret", "label": "Anthropic API Key"},
    # Execution & Safety
    {"key": "TARGET_PROJECT_PATH", "group": "execution", "type": "text", "label": "Default Target Project Path"},
    {"key": "HITL_ENABLED", "group": "execution", "type": "bool", "label": "Enable HITL Approval"},
    {"key": "HITL_MODE", "group": "execution", "type": "select", "options": ["on_modify", "always", "never"], "label": "HITL Mode"},
    {"key": "GUARDRAILS_ENABLED", "group": "execution", "type": "bool", "label": "Enable Input/Output Guardrails"},
    {"key": "ALLOW_DANGEROUS_COMMANDS", "group": "execution", "type": "bool", "label": "Allow Dangerous Commands"},
    {"key": "CACHE_ENABLED", "group": "execution", "type": "bool", "label": "Enable Response Cache"},
    {"key": "CACHE_TTL_SECONDS", "group": "execution", "type": "number", "label": "Cache TTL (seconds)"},
    {"key": "LOG_LEVEL", "group": "execution", "type": "select", "options": ["DEBUG", "INFO", "WARNING", "ERROR"], "label": "Log Level"},
    # GitLab
    {"key": "GITLAB_URL", "group": "gitlab", "type": "text", "label": "GitLab URL"},
    {"key": "GITLAB_TOKEN", "group": "gitlab", "type": "secret", "label": "GitLab Personal Access Token"},
    {"key": "GITLAB_PROJECT_ID", "group": "gitlab", "type": "text", "label": "GitLab Project ID / Path"},
    # GitHub
    {"key": "GITHUB_TOKEN", "group": "github", "type": "secret", "label": "GitHub Personal Access Token"},
    {"key": "GITHUB_API_URL", "group": "github", "type": "text", "label": "GitHub API URL"},
    {"key": "GITHUB_REPOSITORY", "group": "github", "type": "text", "label": "GitHub Repository (owner/repo)"},
    # Jira
    {"key": "JIRA_URL", "group": "jira", "type": "text", "label": "Jira URL"},
    {"key": "JIRA_EMAIL", "group": "jira", "type": "text", "label": "Jira Email"},
    {"key": "JIRA_API_TOKEN", "group": "jira", "type": "secret", "label": "Jira API Token"},
    # Gmail
    {"key": "GMAIL_USER", "group": "gmail", "type": "text", "label": "Gmail Address"},
    {"key": "GMAIL_APP_PASSWORD", "group": "gmail", "type": "secret", "label": "Gmail App Password"},
    {"key": "GMAIL_SMTP_HOST", "group": "gmail", "type": "text", "label": "SMTP Host"},
    {"key": "GMAIL_SMTP_PORT", "group": "gmail", "type": "number", "label": "SMTP Port (587 TLS / 465 SSL)"},
    # Slack
    {"key": "SLACK_BOT_TOKEN", "group": "slack", "type": "secret", "label": "Slack Bot Token"},
    {"key": "SLACK_DEFAULT_CHANNEL", "group": "slack", "type": "text", "label": "Default Slack Channel"},
]

ALLOWED_SETTING_KEYS = {item["key"] for item in SETTINGS_SCHEMA}


def _mask_secret(value: Optional[str]) -> str:
    if not value:
        return ""
    v = str(value)
    if len(v) <= 8:
        return "•" * len(v)
    return f"{v[:4]}••••{v[-4:]}"


def _format_env_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    s = str(value).replace("\r", "").replace("\n", " ")
    return s


def _coerce_setting_value(key: str, raw: str) -> Any:
    schema = next((s for s in SETTINGS_SCHEMA if s["key"] == key), None)
    ftype = schema["type"] if schema else "text"
    val = (raw or "").strip()
    if ftype == "bool":
        return val.lower() in ("true", "1", "yes", "on")
    if ftype == "number":
        if not val:
            return getattr(settings, key)
        if key in ("MAX_TOKENS", "CACHE_TTL_SECONDS", "GMAIL_SMTP_PORT"):
            return int(float(val))
        return float(val)
    return val if val != "" else (None if key in SECRET_SETTING_KEYS or key in (
        "OPENAI_BASE_URL", "GITLAB_PROJECT_ID", "GITHUB_REPOSITORY",
        "JIRA_URL", "JIRA_EMAIL", "GMAIL_USER", "SLACK_DEFAULT_CHANNEL",
    ) else val)


class WebExecutionManager:
    """Coordinates background workflow runs and interactive web HITL prompts."""

    def __init__(self, env_path: Optional[Path] = None):
        self.env_path = env_path or (Path(__file__).resolve().parent.parent.parent / ".env")
        self._lock = threading.Lock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._active_job_id: Optional[str] = None
        self._pending_hitl: Dict[str, Dict[str, Any]] = {}

    def get_settings_payload(self) -> Dict[str, Any]:
        env_map = dotenv_values(self.env_path) if self.env_path.exists() else {}
        items = []
        for item in SETTINGS_SCHEMA:
            key = item["key"]
            cur_val = getattr(settings, key, None)
            if cur_val is None and key in env_map and env_map[key] != "":
                cur_val = env_map[key]
            is_secret = key in SECRET_SETTING_KEYS
            has_val = bool(cur_val)
            items.append({
                **item,
                "has_value": has_val,
                "value": _mask_secret(str(cur_val)) if is_secret and has_val else ("" if cur_val is None else str(cur_val)),
            })

        integrations_status = {
            "llm": bool(
                settings.LLM_PROVIDER == "mock"
                or (settings.LLM_PROVIDER == "openrouter" and settings.OPENROUTER_API_KEY)
                or (settings.LLM_PROVIDER == "openai" and settings.OPENAI_API_KEY)
                or (settings.LLM_PROVIDER == "anthropic" and settings.ANTHROPIC_API_KEY)
            ),
            "gitlab": bool(settings.GITLAB_TOKEN),
            "github": bool(settings.GITHUB_TOKEN),
            "jira": bool(settings.JIRA_URL and settings.JIRA_EMAIL and settings.JIRA_API_TOKEN),
            "gmail": bool(settings.GMAIL_USER and settings.GMAIL_APP_PASSWORD),
            "slack": bool(settings.SLACK_BOT_TOKEN),
        }
        return {
            "env_file": str(self.env_path.resolve()),
            "env_exists": self.env_path.exists(),
            "fields": items,
            "integrations_status": integrations_status,
        }

    def update_settings(self, updates: Dict[str, Any], clear_keys: Optional[List[str]] = None) -> Dict[str, Any]:
        """Persist validated settings to .env and hot-reload runtime singletons."""
        clear_set = set(clear_keys or []) & ALLOWED_SETTING_KEYS
        existing_lines: List[str] = []
        if self.env_path.exists():
            existing_lines = self.env_path.read_text(encoding="utf-8").splitlines()

        current_env = dotenv_values(self.env_path) if self.env_path.exists() else {}
        new_values: Dict[str, str] = {}

        for key in ALLOWED_SETTING_KEYS:
            if key in clear_set:
                new_values[key] = ""
                continue
            if key in updates:
                raw_val = updates[key]
                # For secrets, blank string means "keep existing" unless explicitly cleared
                if key in SECRET_SETTING_KEYS and (raw_val is None or str(raw_val).strip() == "" or "••••" in str(raw_val)):
                    prev = getattr(settings, key, None) or current_env.get(key) or ""
                    new_values[key] = str(prev)
                else:
                    new_values[key] = _format_env_value(raw_val)
            else:
                prev = current_env.get(key)
                if prev is None:
                    prev_attr = getattr(settings, key, None)
                    prev = _format_env_value(prev_attr) if prev_attr is not None else ""
                new_values[key] = str(prev)

        # Rewrite .env preserving existing comments & key order where possible
        seen_keys = set()
        out_lines: List[str] = []
        kv_pattern = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
        for line in existing_lines:
            m = kv_pattern.match(line)
            if m and m.group(1) in ALLOWED_SETTING_KEYS:
                k = m.group(1)
                seen_keys.add(k)
                out_lines.append(f"{k}={new_values.get(k, '')}")
            else:
                out_lines.append(line)

        for item in SETTINGS_SCHEMA:
            k = item["key"]
            if k not in seen_keys:
                out_lines.append(f"{k}={new_values.get(k, '')}")

        self.env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

        # Hot-reload settings singleton
        for k, v in new_values.items():
            try:
                coerced = _coerce_setting_value(k, v)
                setattr(settings, k, coerced)
            except Exception as exc:
                raise ValueError(f"Invalid value for '{k}': {exc}") from exc

        # Refresh stateful singletons
        cache.enabled = settings.CACHE_ENABLED
        cache.ttl = settings.CACHE_TTL_SECONDS
        hitl_manager.enabled = settings.HITL_ENABLED
        hitl_manager.mode = settings.HITL_MODE
        llm_client.provider = settings.LLM_PROVIDER.lower()
        llm_client.model = settings.MODEL_NAME
        llm_client._init_client()

        return self.get_settings_payload()

    def _create_hitl_callback(self, job_id: str):
        def web_hitl_callback(action_name: str, details: str, risk: ActionRiskLevel, payload: Dict[str, Any]) -> HITLDecision:
            req_id = f"hitl-{uuid.uuid4().hex[:8]}"
            event = threading.Event()
            entry = {
                "request_id": req_id,
                "job_id": job_id,
                "action_name": action_name,
                "risk_level": risk.value if hasattr(risk, "value") else str(risk),
                "details": details,
                "payload": payload,
                "created_at": time.time(),
                "event": event,
                "decision": None,
            }
            with self._lock:
                self._pending_hitl[req_id] = entry
                if job_id in self._jobs:
                    self._jobs[job_id]["status"] = "waiting_hitl"
                    self._jobs[job_id]["pending_hitl_id"] = req_id

            # Wait up to 10 minutes for user response in browser
            signaled = event.wait(timeout=600.0)
            with self._lock:
                popped = self._pending_hitl.pop(req_id, None)
                if job_id in self._jobs:
                    self._jobs[job_id]["pending_hitl_id"] = None
                    if self._jobs[job_id]["status"] == "waiting_hitl":
                        self._jobs[job_id]["status"] = "running"

            if not signaled or not popped or not popped.get("decision"):
                return HITLDecision(approved=False, user_feedback="HITL approval timed out in Web UI.")
            return popped["decision"]

        return web_hitl_callback

    def start_workflow_job(self, body: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        mode = str(body.get("mode", "run")).lower()
        task = str(body.get("task", "")).strip()
        target_dir = str(body.get("target_dir") or settings.TARGET_PROJECT_PATH or ".").strip()
        file_arg = str(body.get("file", "")).strip()
        focus_arg = str(body.get("focus", "")).strip()
        hitl_override = body.get("hitl_enabled")
        model_override = str(body.get("model", "")).strip()
        provider_override = str(body.get("provider", "")).strip()

        if mode in ("run", "fix", "feature") and not task:
            return HTTPStatus.BAD_REQUEST, {"error": f"'task' is required for '{mode}' mode."}

        # Build exact CLI-equivalent prompt and agent selection
        specific_agent: Optional[str] = None
        if mode == "fix":
            effective_task = f"Fix issue: {task}"
            specific_agent = "BugFixAgent"
        elif mode == "review":
            effective_task = "Conduct comprehensive technical and security review"
            if file_arg:
                effective_task += f" on file: {file_arg}"
            if task:
                effective_task += f" — {task}"
            specific_agent = "TechReviewAgent"
        elif mode == "feature":
            effective_task = f"Implement feature: {task}"
            specific_agent = "FeatureDevAgent"
        elif mode == "test":
            effective_task = "Discover test suite, run regression tests, and report results"
            if focus_arg:
                effective_task += f" focusing on: {focus_arg}"
            if task:
                effective_task += f" — {task}"
            specific_agent = "RegressionTestAgent"
        else:
            effective_task = task

        with self._lock:
            if self._active_job_id and self._jobs.get(self._active_job_id, {}).get("status") in ("running", "waiting_hitl"):
                return HTTPStatus.CONFLICT, {
                    "error": "Another workflow job is currently running.",
                    "active_job_id": self._active_job_id,
                }
            job_id = f"job-{uuid.uuid4().hex[:8]}"
            self._active_job_id = job_id
            self._jobs[job_id] = {
                "job_id": job_id,
                "mode": mode,
                "task": effective_task,
                "target_dir": str(Path(target_dir).resolve()),
                "status": "running",
                "started_at": time.time(),
                "finished_at": None,
                "pending_hitl_id": None,
                "result": None,
                "error": None,
            }

        def runner():
            from agentic_framework.orchestrator.graph import orchestrator

            prev_target = settings.TARGET_PROJECT_PATH
            prev_hitl = settings.HITL_ENABLED
            prev_mgr_hitl = hitl_manager.enabled
            prev_model = settings.MODEL_NAME
            prev_provider = settings.LLM_PROVIDER

            try:
                settings.TARGET_PROJECT_PATH = str(Path(target_dir).resolve())
                if hitl_override is not None:
                    settings.HITL_ENABLED = bool(hitl_override)
                    hitl_manager.enabled = bool(hitl_override)
                if model_override:
                    settings.MODEL_NAME = model_override
                if provider_override:
                    settings.LLM_PROVIDER = provider_override

                hitl_manager.set_callback(self._create_hitl_callback(job_id))
                res = orchestrator.run(
                    task=effective_task,
                    target_dir=settings.TARGET_PROJECT_PATH,
                    specific_agent=specific_agent,
                )
                with self._lock:
                    self._jobs[job_id]["status"] = res.get("status", "completed")
                    self._jobs[job_id]["result"] = res
                    self._jobs[job_id]["finished_at"] = time.time()
            except Exception as exc:
                with self._lock:
                    self._jobs[job_id]["status"] = "failed"
                    self._jobs[job_id]["error"] = str(exc)
                    self._jobs[job_id]["finished_at"] = time.time()
            finally:
                hitl_manager.set_callback(None)
                settings.TARGET_PROJECT_PATH = prev_target
                settings.HITL_ENABLED = prev_hitl
                hitl_manager.enabled = prev_mgr_hitl
                settings.MODEL_NAME = prev_model
                settings.LLM_PROVIDER = prev_provider

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        return HTTPStatus.ACCEPTED, self.get_job_payload(job_id)

    def get_job_payload(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            payload = dict(job)
            hitl_id = job.get("pending_hitl_id")
            if hitl_id and hitl_id in self._pending_hitl:
                h = self._pending_hitl[hitl_id]
                payload["pending_hitl"] = {
                    "request_id": h["request_id"],
                    "action_name": h["action_name"],
                    "risk_level": h["risk_level"],
                    "details": h["details"],
                    "payload": h["payload"],
                }
            else:
                payload["pending_hitl"] = None
            return payload

    def list_pending_hitl(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [
                {
                    "request_id": h["request_id"],
                    "job_id": h["job_id"],
                    "action_name": h["action_name"],
                    "risk_level": h["risk_level"],
                    "details": h["details"],
                    "payload": h["payload"],
                }
                for h in self._pending_hitl.values()
            ]

    def respond_hitl(self, req_id: str, action: str, feedback: str = "") -> Tuple[int, Dict[str, Any]]:
        with self._lock:
            entry = self._pending_hitl.get(req_id)
            if not entry:
                return HTTPStatus.NOT_FOUND, {"error": f"No pending HITL request '{req_id}'."}

            act = (action or "").lower()
            if act == "approve":
                entry["decision"] = HITLDecision.approve()
            elif act == "feedback":
                entry["decision"] = HITLDecision.reject(feedback or "User requested changes.")
            else:
                entry["decision"] = HITLDecision.reject(feedback or "Operation was cancelled by user.")
            entry["event"].set()
            return HTTPStatus.OK, {"status": "recorded", "request_id": req_id, "action": act}


class FrameworkWebServer(ThreadingHTTPServer):
    """ThreadingHTTPServer holding shared WebExecutionManager state."""

    def __init__(self, server_address: Tuple[str, int], env_path: Optional[Path] = None):
        self.manager = WebExecutionManager(env_path=env_path)
        super().__init__(server_address, FrameworkRequestHandler)


class FrameworkRequestHandler(BaseHTTPRequestHandler):
    """HTTP Request Handler for Web UI and JSON APIs."""

    server_version = "AgenticFrameworkWeb/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console output clean
        return

    def _send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, "Invalid Content-Length header."
        if length <= 0:
            return {}, None
        if length > 2 * 1024 * 1024:
            return None, "Request body exceeds 2 MB limit."
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
            if not isinstance(parsed, dict):
                return None, "JSON body must be an object."
            return parsed, None
        except Exception as exc:
            return None, f"Invalid JSON body: {exc}"

    def _serve_static(self, rel_path: str) -> None:
        clean = rel_path.lstrip("/") or "index.html"
        target = (STATIC_DIR / clean).resolve()
        if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        mgr: WebExecutionManager = self.server.manager  # type: ignore[attr-defined]

        if path == "/" or path in ("/index.html", "/styles.css", "/app.js"):
            self._serve_static(path)
            return

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {
                "status": "ok",
                "provider": settings.LLM_PROVIDER,
                "model": settings.MODEL_NAME,
                "target_project": str(settings.get_target_path()),
            })
            return

        if path == "/api/settings":
            self._send_json(HTTPStatus.OK, mgr.get_settings_payload())
            return

        if path == "/api/stats":
            limit = int(qs.get("limit", ["100"])[0])
            trace_stats = tracer.get_aggregate_stats(limit=limit)
            cache_stats = cache.get_stats()
            self._send_json(HTTPStatus.OK, {
                "traces": trace_stats,
                "cache": cache_stats,
            })
            return

        if path == "/api/traces":
            limit = int(qs.get("limit", ["20"])[0])
            self._send_json(HTTPStatus.OK, {"traces": tracer.get_recent_traces(limit=limit)})
            return

        if path.startswith("/api/traces/"):
            trace_id = path.split("/api/traces/", 1)[1].strip("/")
            trace_obj = tracer.get_trace_by_id(trace_id)
            if not trace_obj:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Trace '{trace_id}' not found."})
                return
            self._send_json(HTTPStatus.OK, trace_obj)
            return

        if path == "/api/project/analyze":
            target_dir = qs.get("target_dir", [settings.TARGET_PROJECT_PATH])[0]
            info = ProjectAnalyzer(Path(target_dir)).analyze()
            self._send_json(HTTPStatus.OK, info)
            return

        if path == "/api/mcp/info":
            init_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            tools = tool_registry.list_tools()

            def _tool_category(name: str) -> str:
                if name in ("read_file", "write_file", "apply_patch", "list_directory", "search_code", "analyze_project"):
                    return "files"
                if name in ("run_shell", "run_project_tests"):
                    return "execution"
                if name.startswith(("github_", "gitlab_")):
                    return "git"
                if name.startswith("jira_"):
                    return "jira"
                if name.startswith("gmail_"):
                    return "gmail"
                if name.startswith("slack_"):
                    return "slack"
                return "external"

            py_exe = sys.executable
            py_dir = Path(py_exe).parent
            cli_candidate = py_dir / ("agentic-ai.exe" if sys.platform == "win32" else "agentic-ai")
            cli_cmd = str(cli_candidate) if cli_candidate.exists() else "agentic-ai"
            target_proj = str(settings.get_target_path())

            self._send_json(HTTPStatus.OK, {
                "server": init_resp.get("result", {}),
                "tool_count": len(tools),
                "tools": [
                    {
                        **t,
                        "category": _tool_category(t["name"]),
                        "risk_level": getattr(tool_registry.get(t["name"]), "risk_level", ActionRiskLevel.LOW).value,
                    }
                    for t in tools
                ],
                "integrations_status": mgr.get_settings_payload()["integrations_status"],
                "runtime": {
                    "python_executable": py_exe,
                    "cli_command": cli_cmd,
                    "workspace_root": str(Path.cwd().resolve()),
                    "target_project": target_proj,
                },
                "start_commands": {
                    "cli": f'"{cli_cmd}" mcp-serve',
                    "python_module": f'"{py_exe}" -m agentic_framework.mcp.server',
                },
                "stdio_config_example": {
                    "mcpServers": {
                        "agentic-ai-framework": {
                            "command": py_exe,
                            "args": ["-m", "agentic_framework.mcp.server"],
                            "cwd": str(Path(__file__).resolve().parent.parent.parent),
                            "env": {"TARGET_PROJECT_PATH": target_proj},
                        }
                    }
                },
                "vscode_config_example": {
                    "servers": {
                        "agentic-ai-framework": {
                            "type": "stdio",
                            "command": py_exe,
                            "args": ["-m", "agentic_framework.mcp.server"],
                            "cwd": str(Path(__file__).resolve().parent.parent.parent),
                            "env": {"TARGET_PROJECT_PATH": "${workspaceFolder}"},
                        }
                    }
                },
            })
            return

        if path == "/api/hitl/pending":
            self._send_json(HTTPStatus.OK, {"pending": mgr.list_pending_hitl()})
            return

        if path.startswith("/api/jobs/"):
            job_id = path.split("/api/jobs/", 1)[1].strip("/")
            payload = mgr.get_job_payload(job_id)
            if not payload:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Job '{job_id}' not found."})
                return
            self._send_json(HTTPStatus.OK, payload)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint '{path}' not found."})

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        mgr: WebExecutionManager = self.server.manager  # type: ignore[attr-defined]

        body, err = self._read_json_body()
        if err or body is None:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Invalid request."})
            return

        if path == "/api/settings":
            try:
                updated = mgr.update_settings(
                    updates=body.get("updates", body),
                    clear_keys=body.get("clear_keys", []),
                )
                self._send_json(HTTPStatus.OK, updated)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/compile":
            task = str(body.get("task", "")).strip()
            target_dir = str(body.get("target_dir") or settings.TARGET_PROJECT_PATH or ".").strip()
            if not task:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'task' is required."})
                return
            res = prompt_compiler.compile(task, target_dir=Path(target_dir).resolve())
            self._send_json(HTTPStatus.OK, {
                "passed": res.passed,
                "original_prompt": res.original_prompt,
                "compiled_prompt": res.compiled_prompt,
                "detected_intent": res.detected_intent,
                "quality_score": res.quality_score,
                "warnings": res.warnings,
                "blocked_reason": res.blocked_reason,
                "remediation_hint": res.remediation_hint,
                "preloaded_context": res.preloaded_context,
                "candidate_files": res.candidate_files,
                "tokens_saved_estimate": res.tokens_saved_estimate,
            })
            return

        if path == "/api/workflows/run":
            status, payload = mgr.start_workflow_job(body)
            self._send_json(status, payload)
            return

        if path.startswith("/api/hitl/") and path.endswith("/respond"):
            req_id = path[len("/api/hitl/"):-len("/respond")].strip("/")
            status, payload = mgr.respond_hitl(
                req_id=req_id,
                action=str(body.get("action", "reject")),
                feedback=str(body.get("feedback", "")),
            )
            self._send_json(status, payload)
            return

        if path == "/api/rag/index":
            target_dir = str(body.get("target_dir") or settings.TARGET_PROJECT_PATH or ".").strip()
            rebuild = bool(body.get("rebuild", False))
            prev = settings.TARGET_PROJECT_PATH
            try:
                settings.TARGET_PROJECT_PATH = str(Path(target_dir).resolve())
                count = retriever.initialize_index(force_rebuild=rebuild)
                analysis = ProjectAnalyzer(Path(settings.TARGET_PROJECT_PATH)).analyze()
                self._send_json(HTTPStatus.OK, {
                    "target_dir": settings.TARGET_PROJECT_PATH,
                    "chunks_indexed": count,
                    "rebuilt": rebuild,
                    "analysis": analysis,
                })
            finally:
                settings.TARGET_PROJECT_PATH = prev
            return

        if path == "/api/rag/search":
            query = str(body.get("query", "")).strip()
            target_dir = str(body.get("target_dir") or settings.TARGET_PROJECT_PATH or ".").strip()
            top_k = int(body.get("top_k", 5))
            if not query:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'query' is required."})
                return
            prev = settings.TARGET_PROJECT_PATH
            try:
                settings.TARGET_PROJECT_PATH = str(Path(target_dir).resolve())
                matches = retriever.search(query, top_k=top_k)
                self._send_json(HTTPStatus.OK, {"query": query, "matches": matches})
            finally:
                settings.TARGET_PROJECT_PATH = prev
            return

        if path == "/api/cache/clear":
            cache.clear()
            self._send_json(HTTPStatus.OK, {"status": "cleared", "cache": cache.get_stats()})
            return

        if path == "/api/mcp/rpc":
            # Raw JSON-RPC 2.0 endpoint backed by MCPServer
            auto_approve = bool(body.pop("_web_auto_approve", False)) if "_web_auto_approve" in body else False
            prev_cb = hitl_manager._custom_callback
            if auto_approve:
                hitl_manager.set_callback(lambda *a, **kw: HITLDecision.APPROVE)
            else:
                hitl_manager.set_callback(lambda action, details, risk, p: HITLDecision.reject(
                    "HITL confirmation required: enable 'Approve write/external action' in MCP Playground or disable HITL."
                ))
            try:
                rpc_resp = mcp_server.handle_request(body)
            finally:
                hitl_manager.set_callback(prev_cb)
            self._send_json(HTTPStatus.OK, rpc_resp)
            return

        if path == "/api/mcp/call":
            tool_name = str(body.get("name", "")).strip()
            arguments = body.get("arguments") or {}
            auto_approve = bool(body.get("auto_approve", False))
            target_dir = str(body.get("target_dir") or settings.TARGET_PROJECT_PATH or ".").strip()
            if not tool_name:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'name' is required."})
                return
            prev_target = settings.TARGET_PROJECT_PATH
            prev_cb = hitl_manager._custom_callback
            settings.TARGET_PROJECT_PATH = str(Path(target_dir).resolve())
            if auto_approve:
                hitl_manager.set_callback(lambda *a, **kw: HITLDecision.APPROVE)
            else:
                hitl_manager.set_callback(lambda action, details, risk, p: HITLDecision.reject(
                    f"Action '{action}' requires confirmation. Check 'Approve write/external action' to execute."
                ))
            try:
                rpc_resp = mcp_server.handle_request({
                    "jsonrpc": "2.0",
                    "id": str(uuid.uuid4()),
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                })
            finally:
                hitl_manager.set_callback(prev_cb)
                settings.TARGET_PROJECT_PATH = prev_target
            self._send_json(HTTPStatus.OK, rpc_resp)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Endpoint '{path}' not found."})


def create_server(host: str = "127.0.0.1", port: int = 8080, env_path: Optional[Path] = None) -> FrameworkWebServer:
    """Create a configured FrameworkWebServer instance."""
    return FrameworkWebServer((host, port), env_path=env_path)


def run_web_server(host: str = "127.0.0.1", port: int = 8080, open_browser: bool = True) -> None:
    """Start the local Web UI server and block until interrupted."""
    server = create_server(host=host, port=port)
    url = f"http://{host}:{server.server_port}"
    print(f"Agentic AI Framework Web UI running at {url} (Press Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
