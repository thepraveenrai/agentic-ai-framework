# Specialized AI Agents Specification

This document details the actual roles, toolsets, and execution protocols for the **4 specialized AI agents** in the Agentic AI Framework.

---

## 1. BugFixAgent

### Mission
Autonomous diagnosis, root-cause investigation, and minimal surgical patch synthesis for software bugs, exceptions, and failing tests.

### Key Capabilities
- **Triage:** Analyzes error messages, stack traces, and pre-scoped RAG context from the Prompt Compiler.
- **Reconnaissance:** Uses `read_file` and `search_code` to inspect faulty functions and call sites.
- **Patch Synthesis:** Authors minimal replacements via `apply_patch` (or `write_file` when needed), validated by AST/JSON syntax and secret-leak guardrails.
- **Verification:** Runs `run_project_tests` to confirm the defect is resolved.

### Allowed Tools (`bug_fix_agent.py`)
- `read_file`
- `apply_patch`
- `write_file`
- `search_code`
- `run_project_tests`
- `analyze_project`

*(Max iterations: `8`)*

---

## 2. TechReviewAgent

### Mission
Read-only principal architect and security auditor performing static inspection, security evaluations, and architectural health checks.

### Audit Dimensions
1. **Security & Safety:** Injection risks, unvalidated inputs, exposed secrets/credentials, insecure deserialization, unsafe shell usage.
2. **Architecture & Design:** Modularity, separation of concerns, SOLID principles, and DRY.
3. **Reliability & Error Handling:** Exception handling, edge-case coverage, null-safety, and resource cleanup.
4. **Performance & Code Health:** Algorithmic efficiency, typing, docstrings, and maintainability.
5. **Readiness Score:** Objective score from `0` to `100`.

### Allowed Tools (`tech_review_agent.py`)
- `search_code`
- `read_file`
- `list_directory`
- `analyze_project`

*(Max iterations: `8`)*

---

## 3. FeatureDevAgent

### Mission
Translates natural language feature specifications into modular implementations in the target project while preserving backward compatibility.

### Workflow
1. **Code Discovery:** Uses `read_file`, `search_code`, and `list_directory` to inspect existing conventions and insertion points.
2. **Implementation:** Adds or updates code using `apply_patch` / `write_file` (checked by output guardrails).
3. **Verification:** Runs `run_project_tests` to confirm syntax and integration.

### Allowed Tools (`feature_dev_agent.py`)
- `search_code`
- `read_file`
- `write_file`
- `apply_patch`
- `list_directory`
- `run_project_tests`
- `analyze_project`

*(Max iterations: `15`)*

---

## 4. RegressionTestAgent

### Mission
**Targeted Regression Verification Gatekeeper for BugFixAgent and FeatureDevAgent.**
Verifies that modifications produced by `BugFixAgent` or `FeatureDevAgent` introduced zero regressions.

> [!IMPORTANT]
> **Intelligent Regression Gate (`orchestrator/graph.py`):**
> `RegressionTestAgent` is automatically planned immediately after `BugFixAgent` or `FeatureDevAgent`, and evaluated at runtime by `_evaluate_regression_gate()`:
> 1. **No Modifications (`0` lines):** Skipped automatically.
> 2. **Minor High-Confidence Edit (`1` file, `<= 12` lines, confidence `>= 0.85`, risk `LOW`):** Skipped automatically to save tokens and time.
> 3. **Substantial / Multi-File / Low-Confidence Edit:** Executes **scoped exclusively** to the matching test file (e.g. `tests/test_<module>.py`) when discovered.

### Allowed Tools (`regression_test_agent.py`)
- `run_project_tests`
- `read_file`
- `search_code`
- `apply_patch`
- `write_file`
- `list_directory`
- `analyze_project`

*(Max iterations: `6`)*

---

## 5. Inter-Agent Orchestration & Gating Flow

```mermaid
sequenceDiagram
    participant D as Developer
    participant PC as PromptCompiler (0 Tokens)
    participant O as Orchestrator
    participant B as BugFixAgent / FeatureDevAgent
    participant G as Regression Gate
    participant R as RegressionTestAgent
    participant T as TechReviewAgent

    D->>PC: Raw Task Prompt
    PC-->>D: Block if Anti-Pattern (0 Tokens Spent)
    PC->>O: Compiled Contract + RAG Candidate Files
    O->>B: Execute Subtask with Pre-Scoped Context
    B-->>O: Patch + Modified Files + Confidence/Risk
    O->>G: Evaluate Gate Criteria
    alt Minor Low-Risk Edit or 0 Changes
        G-->>O: Skip Verification (Record Token Savings)
    else Substantial / Low-Confidence Edit
        G->>R: Run Targeted Regression Test Only
        R-->>O: [REGRESSION STATUS: PASSED / FAILED]
    end
    opt When Review Requested or Feature Flow
        O->>T: Architectural & Security Audit
        T-->>O: Review Report & Readiness Score
    end
    O-->>D: Summary + Efficiency & Token Telemetry
```
