# Agentic AI Framework

A project-agnostic, CLI- & Web-enabled **Autonomous Agentic AI Framework for Software Engineering**.

Built to **use fewer tokens**, **work faster**, and **eliminate vague or unsafe prompts** using **4 specialized AI agents**, a **Pre-Flight Prompt Compiler**, **deterministic local Codebase RAG**, **Model Context Protocol (MCP)** with **Enterprise SDLC Integrations** (GitLab, GitHub, Jira, Gmail, Slack), **Dual-Phase Guardrails**, **Multi-Tier Caching**, **Human-in-the-Loop (HITL)** controls, **Token Telemetry**, and a **built-in Web UI** (`agentic-ai web`).

---

## Key Framework Features

| Component | Capabilities |
|---|---|
| **Pre-Flight Prompt Compiler** | • Validates and compiles developer prompts **at 0 LLM tokens** before any agent runs.<br>• Blocks anti-pattern requests (e.g., disabling auth/SSL, deleting failing tests, hardcoding secrets).<br>• Catches misspelled filenames (`difflib`), scores prompt quality (`0–100`), and pre-scopes candidate files/symbols via local RAG so agents skip exploratory loops. |
| **4 Specialized AI Agents** | • **`BugFixAgent`**: Autonomous diagnosis, triage, surgical patching, and enterprise workflows.<br>• **`TechReviewAgent`**: Static analysis, security audits, architecture reviews, and read-only Jira ticket inspection.<br>• **`FeatureDevAgent`**: Translates specs into modular implementations and can invoke enterprise PR/MR/Jira/Slack/Gmail tools.<br>• **`RegressionTestAgent`**: **Regression Gatekeeper.** Auto-chained after `BugFixAgent` or `FeatureDevAgent`, governed by an **Intelligent Regression Gate** that skips redundant runs on minor ($\le 12$ line) high-confidence edits and scopes larger runs strictly to matching test files. |
| **Deterministic Codebase RAG** | Python AST parser (classes, functions, async functions), overlapping sliding-window chunks for JS/TS/Go/Rust/Java/configs, **128-dim SHA-256 signed feature-hash dense vectors** (zero-cost, offline, cross-process deterministic), and **full-corpus hybrid search** (`55% vector + 45% lexical/symbol`) with incremental file-signature caching. |
| **MCP Server & Enterprise Tools** | Standard **JSON-RPC 2.0** `mcp-serve` over stdio (pure stdout JSON-RPC + stderr logging) and HTTP (`POST /api/mcp/rpc`) exposing **18 tools**: 8 workspace-sandboxed code/test tools + **10 Enterprise SDLC tools** (`gitlab_workflow`, `github_workflow`, `jira_update_status`, `jira_add_comment`, `jira_get_issue`, `gmail_send`, `gmail_reply`, `slack_send_message`, `slack_edit_message`, `slack_delete_message`). |
| **Web UI & `.env` Settings** | Built-in zero-dependency web dashboard (`agentic-ai web`) with Workbench (all CLI modes + live HITL approvals), Prompt Compiler, Codebase RAG, MCP Server setup & form-based tool runner, Telemetry & Traces, and a masked `.env` Settings editor with hot-reload. |
| **Zero-Token Multi-Agent Orchestrator** | Deterministic single & multi-intent planner (`TaskPlanner`) that routes tasks (including combined fix + review requests) without LLM planner overhead, manages shared `OrchestratorState`, and enforces regression gating. |
| **Dual-Phase Guardrails** | • **Input Guardrail:** Blocks prompt injections/jailbreaks and redacts leaked credentials (`sk-`, `AKIA`, `ghp_`, private keys).<br>• **Output Guardrail:** Blocks destructive shell commands, blocks credential leaks in code/commands/outbound messages (commits, PR/MR descriptions, Jira comments, emails, Slack), enforces workspace path sandboxing, and validates Python (`ast.parse`) and JSON syntax before writing to disk. |
| **Multi-Tier Caching** | Exact SHA-256 LLM response caching with TTL, token telemetry, and incremental RAG file-signature caching in `.agentic_cache/`. |
| **Human-in-the-Loop (HITL)** | Interactive approval checkpoints in both CLI (`y` / `n` / `f`) and Web UI before modifying code, running shell commands, pushing branches, updating Jira, or sending Slack/Gmail messages. Delegates confirmation to the host IDE in `mcp-serve` stdio mode. |
| **Structured Trace & Token Telemetry** | Persists structured JSON execution traces (`TraceSession` / `SpanRecord`) in `.agentic_traces/`, tracking tokens used, cache hits, regression-gate & prompt-compiler savings, and estimated cost via `agentic-ai stats` or the Web UI. |
| **Project Agnostic** | Works on Python, TypeScript/JavaScript, Go, Rust, Java, and more—auto-detecting package managers and test runners (`pytest`, `npm test`, `cargo test`, `go test`). |

---

## System Architecture

```mermaid
graph TD
    User["Developer / CLI / Web UI / IDE"] --> PC["Pre-Flight Prompt Compiler & Policy Gate (0 LLM Tokens)"]

    subgraph Guardrails ["Security & Quality Guardrails"]
        IG["Input Guardrail: Prompt Injection & Secret Redaction"]
        OG["Output Guardrail: Workspace Sandbox, Command/Outbound Blocker & AST/JSON Validator"]
    end

    PC --> IG --> Orchestrator["Multi-Agent Orchestrator & Regression Gate"]

    subgraph Agents ["Specialized AI Agents"]
        BFA["BugFixAgent"]
        TRA["TechReviewAgent"]
        FDA["FeatureDevAgent"]
        RTA["RegressionTestAgent (Gatekeeper)"]
    end

    Orchestrator --> BFA
    Orchestrator --> TRA
    Orchestrator --> FDA
    Orchestrator --> RTA

    subgraph CoreEngine ["Core Capabilities"]
        RAG["Deterministic Hybrid RAG (AST + SHA-256 Feature Vectors + Lexical)"]
        MCP["MCP Layer (JSON-RPC 2.0 Server + 18 Core & Enterprise Tools)"]
        Cache["Multi-Tier Cache (SHA-256 LLM Cache & File Signatures)"]
        HITL["HITL Controller (CLI / Web Diff Approvals / MCP Host Delegation)"]
        Obs["Telemetry Tracer (JSON Spans, Token Savings, Cost Tracking)"]
    end

    BFA <--> CoreEngine
    TRA <--> CoreEngine
    FDA <--> CoreEngine
    RTA <--> CoreEngine

    CoreEngine --> OG --> TargetProject["Target Codebase / GitLab / GitHub / Jira / Slack / Gmail"]
```

---

## Quickstart

### 1. Installation
```bash
cd agentic-ai-framework

# Create and activate virtual environment (Python >= 3.10)
python -m venv .venv
.\.venv\Scripts\Activate.ps1    # On Windows PowerShell
# source .venv/bin/activate     # On Linux / macOS

# Install package in editable mode
pip install -e .
```

### 2. Configure Environment (`.env`)
Copy `.env.example` to `.env` (or configure everything directly from the **Settings (.env)** page in `agentic-ai web`). Supports **OpenRouter**, **OpenAI**, **Anthropic**, or offline **Mock** mode (`mock`):
```env
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=your-openrouter-api-key-here
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=deepseek/deepseek-v4-flash-0731
MODEL_TEMPERATURE=0.0

GUARDRAILS_ENABLED=true
CACHE_ENABLED=true
HITL_ENABLED=true
```
For GitLab, GitHub, Jira, Gmail, and Slack tools, configure the optional credentials documented in [.env.example](.env.example).

> **Note:** [config.py](agentic_framework/config.py) always loads the framework's `.env` file regardless of your current working directory, while process environment variables (such as `TARGET_PROJECT_PATH` from an IDE MCP config) take precedence over `.env`.

---

## Web UI (`agentic-ai web`)

Launch the local web dashboard (opens `http://127.0.0.1:8080` by default):
```bash
agentic-ai web
# Optional flags: --host 127.0.0.1 --port 8080 --target-dir "C:/path/to/project" --no-open
```

The Web UI includes:
- **Workbench:** Run `run`, `fix`, `feature`, `review`, and `test` workflows with per-run model/provider/HITL overrides, a 0-token Pre-Flight Check preview, and interactive browser HITL approvals (`Approve`, `Send Feedback`, `Reject`).
- **Prompt Compiler:** Validate prompts against policy rules, catch filename typos, and inspect RAG context at 0 LLM tokens.
- **Codebase RAG:** Index/rebuild any repository and run hybrid semantic + lexical search.
- **MCP Server:** Copy-ready terminal & IDE configs (`VS Code`, `Cursor`, `Claude`, `Antigravity`), category-filtered tool catalog, auto-generated parameter form runner, and a raw JSON-RPC 2.0 tester (`POST /api/mcp/rpc`).
- **Telemetry & Traces:** View token consumption, cache hit rate, gate savings, recent traces, and clear cache.
- **Settings (`.env`):** Safely view masked secrets, update or clear credentials, and hot-reload `.env` settings without restarting.

---

## CLI Usage Guide

Run `agentic-ai --help` to see all commands:

### 1. Pre-Flight Prompt Check (`compile`, 0 LLM Tokens)
```bash
agentic-ai compile --target-dir "demo_target_project" --task "fix bulk price bug"
```

### 2. Fix a Bug (`fix`)
```bash
agentic-ai fix --target-dir "demo_target_project" --issue "ZeroDivisionError when quantity is 0 in calculator.py"
```

### 3. Conduct a Technical & Security Review (`review`)
```bash
agentic-ai review --target-dir "C:/path/to/project" --file "app.py"
```

### 4. Implement a New Feature (`feature`)
```bash
agentic-ai feature --target-dir "C:/path/to/project" --spec "Add calculate_tax(amount, rate=8.0) in calculator.py"
```

### 5. Run Targeted Regression Verification (`test`)
```bash
agentic-ai test --target-dir "C:/path/to/project" --focus "calculator.py"
```

### 6. Multi-Agent Orchestration (`run`)
```bash
agentic-ai run --target-dir "C:/path/to/project" --task "Fix discount calculation bug and review security"
```

### 7. Index Codebase (`index`) & View Token Telemetry (`stats`)
```bash
agentic-ai index --target-dir "C:/path/to/project" --rebuild
agentic-ai stats
```

### 8. Launch Web Dashboard (`web`)
```bash
agentic-ai web
```

### 9. Run as a Model Context Protocol (MCP) Server (`mcp-serve`)
```bash
agentic-ai mcp-serve
```

---

## VS Code & IDE MCP Setup

To use the framework's 18 tools on **whichever project you currently have open in VS Code**, point `TARGET_PROJECT_PATH` to `${workspaceFolder}` and keep `cwd` on your `agentic-ai-framework` directory:

```json
{
  "servers": {
    "agentic-ai-framework": {
      "type": "stdio",
      "command": "/path/to/agentic-ai-framework/.venv/Scripts/python.exe",
      "args": ["-m", "agentic_framework.mcp.server"],
      "cwd": "/path/to/agentic-ai-framework",
      "env": {
        "TARGET_PROJECT_PATH": "${workspaceFolder}"
      }
    }
  }
}
```
*(You can copy a pre-filled snippet with your exact local paths from the **MCP Server** tab in `agentic-ai web`.)*

### How GitLab / GitHub Project Detection Works
When you invoke `gitlab_workflow` or `github_workflow`:
1. Git operations run inside `TARGET_PROJECT_PATH` (your open `${workspaceFolder}`).
2. The remote project (`owner/repo` or nested GitLab subgroup path like `org/platform/service`) is **auto-detected from `git remote get-url origin`** in that repository.
3. `GITLAB_PROJECT_ID` / `GITHUB_REPOSITORY` in `.env` is only used as a fallback if an explicit argument isn't provided and `origin` cannot be detected.

---

## Enterprise Integrations Summary

- **GitLab & GitHub (`gitlab_workflow`, `github_workflow`):** Safely creates/checks out branches without resetting existing branch history, prevents PR/MR creation when `current_branch == target_branch`, verifies staged index changes, injects HTTPS PAT auth via `GIT_CONFIG_COUNT` with non-interactive `GIT_TERMINAL_PROMPT=0` and credential-redacted errors, supports nested GitLab subgroups, and handles existing PR/MR `422`/`409` conflicts.
- **Jira (`jira_get_issue`, `jira_update_status`, `jira_add_comment`):** Validates issue keys, prioritizes exact workflow transition matches before substring matching, supports Jira Cloud (`v3` + ADF) with `v2` fallback for Jira Server/Data Center.
- **Gmail (`gmail_send`, `gmail_reply`):** Validates email addresses, sets RFC 2822 `Date`, `Message-ID`, `In-Reply-To`, `References`, and `Re:` headers, and supports both `STARTTLS` (port `587`) and implicit `SMTP_SSL` (port `465`).
- **Slack (`slack_send_message`, `slack_edit_message`, `slack_delete_message`):** Resolves `#channel-name` to Channel ID via `conversations.list` for `chat.update` / `chat.delete` and handles non-JSON HTTP errors cleanly.

---

## Human-in-the-Loop (HITL) Workflow

Before modifying files, running shell commands, pushing branches, or sending external messages:
- **CLI mode:** Displays a unified diff/details gate with **`y` (Approve)**, **`n` (Reject)**, or **`f` (Feedback)**. Use `--no-hitl` for autonomous CI/CD runs.
- **Web UI mode:** Pauses and displays an interactive approval card in the browser.
- **MCP stdio mode (`mcp-serve`):** Delegates user confirmation cleanly to your MCP host IDE.

---

## Running Tests

```bash
pytest tests -v
```
Runs the test suite covering caching, input/output/outbound guardrails, prompt compiler, deterministic hybrid RAG, MCP stdio/HTTP/sandboxing, enterprise integrations, web UI/API/HITL, and multi-agent orchestration.

---

## Detailed Documentation

- [System Architecture](docs/ARCHITECTURE.md)
- [User Guide & Tutorial](docs/USER_GUIDE.md)
- [Specialized Agents Specification](docs/AGENTS_SPEC.md)

---

## License
Apache-2.0
