# Agentic AI Framework

A project-agnostic, CLI-first **Autonomous Agentic AI Framework for Software Engineering**.

Built to **use fewer tokens**, **work faster**, and **eliminate vague or unsafe prompts** from developers using **4 specialized AI agents**, a **Pre-Flight Prompt Compiler**, **deterministic local Codebase RAG**, **Model Context Protocol (MCP)** with **Enterprise SDLC Integrations** (GitLab, GitHub, Jira, Gmail, Slack), **Dual-Phase Guardrails**, **Multi-Tier Caching**, **Human-in-the-Loop (HITL)** controls, and **Token Telemetry**.

---

## 🚀 Key Framework Features

| Component | Capabilities |
|---|---|
| **🎯 Pre-Flight Prompt Compiler** | • Validates and compiles developer prompts **at 0 LLM tokens** before any agent runs.<br>• Blocks anti-pattern requests (e.g. disabling auth/SSL, deleting failing tests, hardcoding secrets).<br>• Catches misspelled filenames (`difflib`), scores prompt quality (`0–100`), and pre-scopes candidate files/symbols via local RAG so agents skip exploratory loops. |
| **🤖 4 Specialized AI Agents** | • **`BugFixAgent`**: Autonomous diagnosis, triage & surgical patch application.<br>• **`TechReviewAgent`**: Static analysis, security audits, architecture & code smell reviews.<br>• **`FeatureDevAgent`**: Translates specs into modular implementations while maintaining compatibility.<br>• **`RegressionTestAgent`**: **Regression Gatekeeper.** Auto-chained after `BugFixAgent` or `FeatureDevAgent`, governed by an **Intelligent Regression Gate** that skips redundant runs on minor ($\le 12$ line) high-confidence edits and scopes larger runs strictly to matching test files. |
| **🧠 Deterministic Codebase RAG** | Python AST parser (classes, functions, async functions), overlapping sliding-window chunks for JS/TS/Go/Rust/Java/configs, **128-dim SHA-256 signed feature-hash dense vectors** (zero-cost, offline, cross-process deterministic), and **full-corpus hybrid search** (`55% vector + 45% lexical/symbol`) with incremental file-signature caching. |
| **🔌 MCP Server & Enterprise Tools** | Standard **JSON-RPC 2.0** `mcp-serve` over stdio (pure stdout JSON-RPC + stderr logging) exposing **18 tools**: 8 workspace-sandboxed code/test tools + **10 Enterprise SDLC tools** (`gitlab_workflow`, `github_workflow`, `jira_update_status`, `jira_add_comment`, `jira_get_issue`, `gmail_send`, `gmail_reply`, `slack_send_message`, `slack_edit_message`, `slack_delete_message`). |
| **🎼 Zero-Token Multi-Agent Orchestrator** | Deterministic single & multi-intent planner (`TaskPlanner`) that routes tasks (including combined fix + review requests) without LLM planner overhead, manages shared `OrchestratorState`, and enforces regression gating. |
| **🛡️ Dual-Phase Guardrails** | • **Input Guardrail:** Blocks prompt injections/jailbreaks and redacts leaked credentials (`sk-`, `AKIA`, `ghp_`, private keys).<br>• **Output Guardrail:** Blocks destructive shell commands and credential leaks, enforces workspace path sandboxing, and validates Python (`ast.parse`) and JSON syntax before writing to disk. |
| **⚡ Multi-Tier Caching** | Exact SHA-256 LLM response caching with TTL, token telemetry, and incremental RAG file-signature caching in `.agentic_cache/`. |
| **👤 Human-in-the-Loop (HITL)** | Interactive terminal approval checkpoints before modifying code, running shell commands, pushing branches, or sending emails. Displays unified diffs with **Approve `[y]`**, **Reject `[n]`**, or **Feedback `[f]`**. Automatically delegates confirmation to the host IDE during `mcp-serve` stdio mode. |
| **📊 Structured Trace & Token Telemetry** | Persists structured JSON execution traces (`TraceSession` / `SpanRecord`) in `.agentic_traces/`, tracking tokens used, cache hits, regression-gate & prompt-compiler savings, and estimated cost via `agentic-ai stats`. |
| **🌐 Project Agnostic** | Works on Python, TypeScript/JavaScript, Go, Rust, Java, and more—auto-detecting package managers and test runners (`pytest`, `npm test`, `cargo test`, `go test`). |

---

## 🏛️ System Architecture

```mermaid
graph TD
    User["Developer / CLI / IDE"] --> PC["Pre-Flight Prompt Compiler & Policy Gate (0 LLM Tokens)"]

    subgraph Guardrails ["Security & Quality Guardrails"]
        IG["Input Guardrail: Prompt Injection & Secret Redaction"]
        OG["Output Guardrail: Workspace Sandbox, Command Blocker & AST/JSON Validator"]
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
        HITL["HITL Controller (Interactive Diff Approvals / MCP Host Delegation)"]
        Obs["Telemetry Tracer (JSON Spans, Token Savings, Cost Tracking)"]
    end

    BFA <--> CoreEngine
    TRA <--> CoreEngine
    FDA <--> CoreEngine
    RTA <--> CoreEngine

    CoreEngine --> OG --> TargetProject["Target Codebase / GitLab / GitHub / Jira / Slack / Gmail"]
```

---

## ⚡ Quickstart

### 1. Installation
```bash
cd agentic-ai-framework

# Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1    # On Windows PowerShell
# source .venv/bin/activate     # On Linux / macOS

# Install package in editable mode
pip install -e .
```

### 2. Configure Environment (`.env`)
Copy `.env.example` to `.env`. Supports **OpenRouter**, **OpenAI**, **Anthropic**, or offline **Mock** mode (`mock`):
```env
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=your-api-key-here
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=deepseek/deepseek-v4-flash-0731
MODEL_TEMPERATURE=0.0

GUARDRAILS_ENABLED=true
CACHE_ENABLED=true
HITL_ENABLED=true
```
For GitLab, GitHub, Jira, Gmail, and Slack MCP tools, fill in the enterprise keys documented in [`.env.example`](file:///c:/Workspace/my-workpace/ArtificialIntelligence/agentic-ai-framework/.env.example).

---

## 💻 CLI Usage Guide

Run `agentic-ai --help` to see all commands:

### 1. Pre-Flight Prompt Check (`compile`, 0 LLM Tokens)
```bash
agentic-ai compile --target-dir "demo_target_project" --task "fix bulk price bug"
```
Validates against unsafe engineering anti-patterns, checks referenced filenames, scores prompt specificity, and pre-scopes candidate files via local RAG without calling an LLM.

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

### 8. Run as a Model Context Protocol (MCP) Server (`mcp-serve`)
```bash
agentic-ai mcp-serve
```
Exposes all 18 codebase and enterprise workflow tools over stdio JSON-RPC 2.0 to VS Code, Claude Desktop, Cursor, or Antigravity.

---

## 🧑‍💻 Human-in-the-Loop (HITL) Workflow

Before modifying files or running shell commands in CLI mode, the framework displays a unified diff approval gate:
- **`y` (Approve):** Executes the patch or command.
- **`n` (Reject):** Cancels the action and notifies the agent.
- **`f` (Feedback):** Prompts for custom guidance so the agent adapts immediately.

*Use `--no-hitl` for autonomous CI/CD runs.*

---

## 🧪 Running Tests

```bash
pytest -v
```
Runs the full test suite covering the demo target project, caching, input/output guardrails, prompt compiler, RAG determinism & hybrid retrieval, MCP stdio/sandboxing, enterprise integrations, and multi-agent orchestration.

---

## 📚 Detailed Documentation

- 📐 **[System Architecture](file:///c:/Workspace/my-workpace/ArtificialIntelligence/agentic-ai-framework/docs/ARCHITECTURE.md)**
- 📖 **[User Guide & Tutorial](file:///c:/Workspace/my-workpace/ArtificialIntelligence/agentic-ai-framework/docs/USER_GUIDE.md)**
- 🤖 **[Specialized Agents Specification](file:///c:/Workspace/my-workpace/ArtificialIntelligence/agentic-ai-framework/docs/AGENTS_SPEC.md)**

---

## 📄 License
Apache-2.0
