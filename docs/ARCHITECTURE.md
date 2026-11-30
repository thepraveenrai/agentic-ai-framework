# Agentic AI Framework — System Architecture

The **Agentic AI Framework** is a CLI-first, project-agnostic autonomous software engineering framework designed to operate safely and token-efficiently on any local codebase. It integrates a **Pre-Flight Prompt Compiler**, **Multi-Agent Orchestration with Regression Gating**, **Deterministic Codebase RAG**, **Model Context Protocol (MCP)** with **Enterprise SDLC Integrations**, **Multi-Tier Caching**, **Dual-Phase Guardrails**, **Human-in-the-Loop (HITL)** controls, and **JSON Trace Telemetry**.

---

## 1. High-Level Architecture Diagram

```mermaid
graph TD
    User["Developer / CLI / IDE"] --> PC["Pre-Flight Prompt Compiler (Policy Gate & RAG Pre-Scoping)"]

    subgraph Guardrails ["Security & Quality Guardrails"]
        IG["Input Guardrail: Prompt Injection & Secret Redaction"]
        OG["Output Guardrail: Workspace Sandbox, Command Blocker & AST/JSON Validator"]
    end

    PC --> IG --> Orchestrator["Multi-Agent Orchestrator (TaskPlanner & Regression Gate)"]

    subgraph Agents ["Specialized AI Agents"]
        BFA["BugFixAgent (Triage, Root-Cause, Surgical Patches)"]
        TRA["TechReviewAgent (Security Audits, Architecture, Code Health)"]
        FDA["FeatureDevAgent (Requirements, Scaffolding, Implementation)"]
        RTA["RegressionTestAgent (Targeted Regression Gatekeeper)"]
    end

    Orchestrator --> BFA
    Orchestrator --> TRA
    Orchestrator --> FDA
    Orchestrator --> RTA

    subgraph CoreEngine ["Core Capabilities"]
        RAG["RAG Engine (Python AST + Sliding Window, SHA-256 Feature Vectors, Hybrid Search)"]
        MCP["MCP Layer (JSON-RPC 2.0 Server, Client Adapter, 18 Tools)"]
        Cache["Multi-Tier Cache (SHA-256 LLM Cache, TTL, File Signatures)"]
        HITL["HITL Controller (Unified Diff Approvals / MCP Host Delegation)"]
        Obs["Observability Tracer (JSON Spans, Token Savings, Cost Telemetry)"]
    end

    BFA <--> CoreEngine
    TRA <--> CoreEngine
    FDA <--> CoreEngine
    RTA <--> CoreEngine

    CoreEngine --> OG --> TargetProject["Target Codebase & Enterprise Integrations"]
```

---

## 2. Core Architectural Pillars

### A. Pre-Flight Prompt Compiler (`guardrails/prompt_compiler.py`)
Runs locally at **0 LLM tokens** before orchestration:
- **Policy Enforcement:** Blocks unsafe/anti-pattern prompts (disabling auth/permissions, disabling SSL/TLS verification, deleting failing tests, hardcoding secrets) with remediation hints.
- **Typo & Reference Validation:** Checks filenames mentioned in the prompt against discovered workspace files using `difflib.get_close_matches`.
- **Context Pre-Scoping:** Attaches detected tech stack (`ProjectAnalyzer`) and top-3 hybrid RAG candidate locations (`CodeRetriever`) into a `[COMPILED ENGINEERING CONTRACT]` so agents avoid exploratory tool loops.

### B. The 4 Specialized AI Agents
1. **`BugFixAgent`**: Root-cause diagnosis, RAG reconnaissance, minimal surgical patches (`apply_patch`), and test verification.
2. **`TechReviewAgent`**: Read-only security, architecture, error-handling, and code-health audits producing a readiness score (`0–100`).
3. **`FeatureDevAgent`**: Requirement implementation via `apply_patch` / `write_file` preserving project patterns and backward compatibility.
4. **`RegressionTestAgent`**: Dedicated regression verification gatekeeper auto-chained after `BugFixAgent` or `FeatureDevAgent`, governed by `MultiAgentOrchestrator._evaluate_regression_gate()` (skips redundant runs on single-file $\le 12$-line high-confidence edits, and otherwise scopes execution exclusively to the matching test file).

### C. Codebase RAG (`rag/`)
1. **Codebase Indexer (`indexer.py`):** Discovers supported source/config files while skipping `settings.EXCLUDED_DIRS` (`.git`, `.venv`, `node_modules`, `__pycache__`, etc.). Uses Python `ast.parse()` to extract `FunctionDef`, `AsyncFunctionDef`, and `ClassDef` chunks, and overlapping line windows (`RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`) for JS/TS/Go/Rust/Java/SQL/YAML/JSON/Markdown.
2. **Deterministic Vectorizer & Store (`embeddings.py`, `vector_store.py`):** Tokenizes identifiers (including camelCase/snake_case splitting and bigrams) into **128-dimensional L2-normalized dense vectors** via deterministic SHA-256 signed feature hashing—requiring zero external embedding API calls or cost. Indexes persist per target project in `.agentic_cache/rag_index_<hash>.json` with `mtime_ns:size` file signatures for incremental reuse.
3. **Full-Corpus Hybrid Retriever (`retriever.py`):** Evaluates **every** indexed chunk combining cosine similarity (`55%`) with lexical/symbol/path matching (`45%`), ensuring exact identifiers are never missed.

### D. Model Context Protocol (MCP) & Enterprise Integrations (`mcp/`)
- **`MCPServer` (`server.py`):** JSON-RPC 2.0 server (`initialize`, `tools/list`, `tools/call`, `ping`, and `notifications/*` handling). `run_stdio()` routes Rich logs to `sys.stderr` and sets `HITLManager` into stdio delegation mode so `sys.stdout` stays 100% valid JSON-RPC.
- **`MCPClient` (`client.py`):** Extensible MCP manifest adapter supporting bound executor callbacks or external stdio JSON-RPC server commands.
- **18 Registered Tools (`tools.py`):**
  - *Workspace-Sandboxed Code & Execution Tools (8):* `read_file`, `write_file`, `apply_patch`, `list_directory`, `search_code`, `run_shell`, `run_project_tests`, `analyze_project` (`_resolve_path` enforces `is_relative_to(target_root)`).
  - *Enterprise SDLC Integration Tools (`mcp/integrations/`, 10):* `gitlab_workflow`, `github_workflow`, `jira_update_status`, `jira_add_comment`, `jira_get_issue`, `gmail_send`, `gmail_reply`, `slack_send_message`, `slack_edit_message`, `slack_delete_message`.

### E. Input and Output Guardrails (`guardrails/`)
- **Input Guardrails (`input_guardrails.py`):** Regex-based prompt injection/jailbreak detection and automatic redaction of OpenAI, OpenRouter, AWS (`AKIA...`), GitHub (`ghp_...`), private key headers, and inline credential assignments.
- **Output Guardrails (`output_guardrails.py`):** Blocks destructive shell commands and credential leaks in commands/files, and validates **Python AST** (`ast.parse`) and **JSON** (`json.loads`) syntax prior to saving changes.

### F. Multi-Tier Caching (`core/caching.py`)
- **LLM Exact Hash Cache:** SHA-256 of `(model, messages, temperature, tools)` persisted in `.agentic_cache/llm_cache.json` with configurable TTL (default 24h), tracking hits, misses, tokens saved, and estimated cost savings.
- **File Hash Tracking:** SHA-256 file hash cache utility (`file_hashes.json`) alongside RAG `mtime_ns:size` signatures.

### G. Human-in-the-Loop (`core/hitl.py`)
- **Risk Levels:** `LOW` (auto-approved in `on_modify`), `MEDIUM` (patches, file writes, Jira status, Slack delete), `HIGH` (shell commands, tests, GitLab/GitHub push/MR/PR, Gmail send/reply).
- **Interactive Modes:** `always`, `on_modify`, `never` (`--no-hitl`), plus custom callback hooks and non-blocking MCP host delegation during `mcp-serve`.

### H. Structured Trace & Efficiency Telemetry (`observability/tracer.py`)
- Records `TraceSession` and `SpanRecord` objects (agent thoughts, tool calls, latencies, token usage, cache hits, gate/compiler token savings, and prompt quality score) as JSON files in `.agentic_traces/`.
- Aggregates cross-run metrics via `tracer.get_aggregate_stats()` and `agentic-ai stats`.
