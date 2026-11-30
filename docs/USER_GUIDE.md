# Agentic AI Framework — User Guide & Step-by-Step Manual

This guide explains how to install, configure, and run the **Agentic AI Framework** on **any existing software project** from the command line or via MCP inside your IDE.

---

## 1. Quick Installation & Setup

### Prerequisites
- Python 3.10 or higher.
- A virtual environment is recommended.

### Step 1: Clone or Navigate to the Framework
```bash
cd agentic-ai-framework
```

### Step 2: Create and Activate Virtual Environment
```bash
# Windows PowerShell
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Linux / macOS
python3 -m venv .venv
source .venv/bin/activate
```

### Step 3: Install in Editable Mode
```bash
pip install -e .
```
This registers the CLI command `agentic-ai`.

---

## 2. API & Enterprise Integration Configuration

Copy `.env.example` to `.env`. The framework supports **OpenRouter**, **OpenAI**, **Anthropic**, and offline **Mock** mode (`mock`):

```env
# Provider: "openrouter", "openai", "anthropic", or "mock"
LLM_PROVIDER=openrouter

OPENROUTER_API_KEY=your-api-key-here
OPENROUTER_BASE_URL=https://openrouter.ai/api/v1
MODEL_NAME=deepseek/deepseek-v4-flash-0731
MODEL_TEMPERATURE=0.0

# Optional Direct Provider Keys
OPENAI_API_KEY=
ANTHROPIC_API_KEY=

# Guardrails, Cache & HITL controls
GUARDRAILS_ENABLED=true
CACHE_ENABLED=true
HITL_ENABLED=true
```

For enterprise MCP workflows, also configure the GitLab, GitHub, Jira, Gmail, and Slack variables documented in [`.env.example`](file:///c:/Workspace/my-workpace/ArtificialIntelligence/agentic-ai-framework/.env.example).

---

## 3. How to Use with ANY Existing Project

Pass the path to any codebase via `--target-dir` (or `-d`).

### Workflow 1: Pre-Flight Prompt Validation & Enrichment (`compile`)
Test or refine a developer prompt at **0 LLM tokens** before running agents:
```bash
agentic-ai compile --target-dir "demo_target_project" --task "fix bulk price bug"
```
- Blocks anti-pattern prompts (e.g., disabling auth/SSL, deleting tests, hardcoding secrets).
- Flags typos in referenced filenames and pre-scopes candidate files using local RAG.

### Workflow 2: Automatic Bug Diagnosis & Patching (`fix`)
```bash
agentic-ai fix --target-dir "demo_target_project" --issue "ZeroDivisionError when quantity is 0 in calculator.py"
```
Runs `BugFixAgent` and evaluates the **Regression Gate** to decide whether `RegressionTestAgent` needs to execute targeted tests.

### Workflow 3: Technical & Security Code Review (`review`)
```bash
# Review entire target project
agentic-ai review --target-dir "C:\path\to\my-project"

# Review a specific file
agentic-ai review --target-dir "C:\path\to\my-project" --file "src/auth/jwt.py"
```

### Workflow 4: New Feature Implementation (`feature`)
```bash
agentic-ai feature --target-dir "C:\path\to\my-project" --spec "Add calculate_tax(amount, rate=8.0) in calculator.py"
```

### Workflow 5: Targeted Regression Verification (`test`)
```bash
agentic-ai test --target-dir "C:\path\to\my-project" --focus "calculator.py"
```

### Workflow 6: Multi-Agent Orchestration (`run`)
Supports single or combined intents (e.g. fix + review):
```bash
agentic-ai run --target-dir "C:\path\to\my-project" --task "Fix discount bug and review security"
```

### Workflow 7: RAG Indexing (`index`) & Efficiency Telemetry (`stats`)
```bash
# Build or rebuild incremental RAG index
agentic-ai index --target-dir "C:\path\to\my-project" --rebuild

# View cumulative token usage, cache hits, gate skips, and cost savings
agentic-ai stats
```

---

## 4. Human-in-the-Loop (HITL) Controls

By default (`HITL_MODE=on_modify`), the CLI pauses for interactive approval before modifying files or running shell commands/enterprise mutations:
- **`y`** — Approve and execute.
- **`n`** — Cancel operation.
- **`f`** — Provide live textual feedback so the agent adapts.

To run headlessly in scripts or CI/CD:
```bash
agentic-ai run --target-dir "C:\path\to\my-project" --task "..." --no-hitl
```

---

## 5. Model Context Protocol (MCP) Mode

Run the framework as a stdio JSON-RPC 2.0 MCP server for VS Code, Claude Desktop, Cursor, or Antigravity:
```bash
agentic-ai mcp-serve
```
Exposes all **18 tools** (workspace-sandboxed file/RAG/test tools + GitLab, GitHub, Jira, Gmail, and Slack workflows). Logs route to `stderr` and tool confirmations delegate cleanly to the MCP host IDE.

---

## 6. Python Programmatic SDK

```python
from agentic_framework.orchestrator.graph import orchestrator
from agentic_framework.config import settings

settings.TARGET_PROJECT_PATH = "demo_target_project"
settings.HITL_ENABLED = False  # Headless mode

result = orchestrator.run(
    task="Fix the ZeroDivisionError in calculator.py and ensure tests pass"
)

print("Trace ID:", result["trace_id"])
print("Status:", result["status"])
print("Metrics:", result["metrics"])
print("Summary:", result["summary"])
```
