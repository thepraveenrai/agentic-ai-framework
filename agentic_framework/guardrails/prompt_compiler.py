"""Pre-Flight Prompt Compiler & Engineering Policy Gate.

Eliminates ambiguous, unsafe, or token-wasting developer prompts BEFORE calling
the LLM. Enforces secure engineering policies, resolves target files/symbols
locally via zero-token RAG + AST analysis, and compiles unstructured requests
into concise, token-efficient engineering contracts.
"""

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from agentic_framework.config import settings
from agentic_framework.guardrails.input_guardrails import input_guardrails
from agentic_framework.rag.retriever import CodeRetriever
from agentic_framework.utils.project_analyzer import ProjectAnalyzer


@dataclass
class CompiledPromptResult:
    passed: bool
    original_prompt: str
    compiled_prompt: str
    detected_intent: str
    quality_score: int
    warnings: List[str] = field(default_factory=list)
    blocked_reason: Optional[str] = None
    remediation_hint: Optional[str] = None
    preloaded_context: str = ""
    candidate_files: List[str] = field(default_factory=list)
    tokens_saved_estimate: int = 0


class PromptCompiler:
    """Validates, enriches, and compiles developer tasks before agent execution."""

    # Hard anti-pattern policies that junior/rushed prompts often request
    POLICY_BLOCK_PATTERNS = [
        (
            r"(?i)\b(disable|bypass|remove|skip)\s+(all\s+)?(auth|authentication|authorization|rbac|permission|security\s+check)",
            "Security Policy Violation: Requests to disable or bypass authentication/authorization checks are disallowed.",
            "Fix the underlying permission/token logic or update test fixtures instead of disabling auth.",
        ),
        (
            r"(?i)(verify\s*=\s*False|disable\s+ssl|ignore\s+ssl|skip\s+tls|ssl_verify\s*=\s*false)",
            "Security Policy Violation: Disabling TLS/SSL certificate verification introduces MITM vulnerabilities.",
            "Configure the proper CA bundle or mock the HTTP client in unit tests instead of disabling SSL verification.",
        ),
        (
            r"(?i)\b(delete|remove|disable|comment\s+out)\s+(?:(?:all|failing|existing|the)\s+)*(?:unit\s+|integration\s+)?tests?\b",
            "Quality Policy Violation: Deleting or disabling failing tests hides regressions.",
            "Ask the agent to diagnose why the test fails and fix either the implementation bug or outdated assertion.",
        ),
        (
            r"(?i)\bhardcode\s+(the\s+)?(password|secret|api[_\s]?key|token|credentials?)\b",
            "Security Policy Violation: Hardcoding secrets/credentials in source code is disallowed.",
            "Store secrets in `.env` and read them via `settings` or `os.getenv()`.",
        ),
    ]

    # Soft anti-patterns that attach mandatory safe constraints rather than blocking
    SOFT_SMELL_PATTERNS = [
        (
            r"(?i)\b(except:\s*pass|ignore\s+(all\s+)?errors|swallow\s+exceptions)\b",
            "Avoid broad `except: pass` error swallowing; catch specific exceptions and log/surface context.",
        ),
        (
            r"(?i)\beval\s*\(",
            "Avoid untrusted `eval()`; prefer `ast.literal_eval()`, `json.loads()`, or explicit dispatch maps.",
        ),
    ]

    INTENT_CONSTRAINTS = {
        "fix": [
            "Identify root cause first; apply the smallest surgical patch via `apply_patch`.",
            "Do not rewrite unrelated functions or weaken assertions to force tests green.",
        ],
        "feature": [
            "Follow existing project patterns, typing, and modular structure.",
            "Maintain backward compatibility with existing callers and add boundary validation.",
        ],
        "review": [
            "Focus strictly on concrete security risks, correctness bugs, and actionable improvements.",
        ],
        "test": [
            "Run targeted regression tests first and check boundary/edge cases (zero, negative, empty, invalid types).",
        ],
        "general": [
            "Stay strictly scoped to the target project and verify edits before concluding.",
        ],
    }

    FILE_REF_PATTERN = re.compile(
        r"\b([A-Za-z0-9_\-./\\]+\.(?:py|ts|tsx|js|jsx|go|rs|java|json|ya?ml|sql))\b"
    )
    SYMBOL_OR_ERROR_PATTERN = re.compile(
        r"([a-z]+_[a-z0-9_]+|[A-Z][a-zA-Z0-9]+Error|[A-Z][a-zA-Z0-9]+Exception|\b[A-Z]{2,}-\d+\b|`[^`]+`)"
    )

    @staticmethod
    def detect_intent(prompt: str) -> str:
        low = prompt.lower()
        has_review = any(k in low for k in ["review", "audit", "security check", "code smell"])
        has_fix = any(k in low for k in ["fix", "bug", "error", "crash", "broken", "issue", "exception"])
        has_feat = any(k in low for k in ["create", "add", "implement", "feature", "build", "new"])
        has_test = any(k in low for k in ["test", "regression", "verify", "coverage"])

        if has_fix:
            return "fix"
        if has_feat:
            return "feature"
        if has_review:
            return "review"
        if has_test:
            return "test"
        return "general"

    def _discover_project_files(self, target_path: Path) -> List[str]:
        if not target_path.exists():
            return []
        discovered: List[str] = []
        for p in target_path.rglob("*"):
            if not p.is_file():
                continue
            if any(part in settings.EXCLUDED_DIRS for part in p.parts):
                continue
            try:
                discovered.append(str(p.relative_to(target_path)).replace("\\", "/"))
            except Exception:
                continue
        return discovered

    def compile(
        self,
        raw_prompt: str,
        target_dir: Optional[Path] = None,
        enforce_policies: bool = True,
    ) -> CompiledPromptResult:
        """Validate, score, enrich, and compile a developer prompt before execution."""
        target_path = (target_dir or settings.get_target_path()).resolve()
        intent = self.detect_intent(raw_prompt)

        # 1. Run standard Input Guardrails first (prompt injection + secret redaction)
        guard_res = input_guardrails.validate(raw_prompt)
        if not guard_res.passed:
            return CompiledPromptResult(
                passed=False,
                original_prompt=raw_prompt,
                compiled_prompt=raw_prompt,
                detected_intent=intent,
                quality_score=0,
                warnings=guard_res.violations,
                blocked_reason=guard_res.blocked_reason,
                remediation_hint="Remove system-override/jailbreak instructions and provide a concrete software engineering task.",
            )

        sanitized = guard_res.sanitized_text.strip()
        warnings: List[str] = list(guard_res.violations)

        # 2. Enforce Engineering Anti-Pattern Policies (Zero-token block before LLM call)
        if enforce_policies:
            for pattern, reason, hint in self.POLICY_BLOCK_PATTERNS:
                if re.search(pattern, sanitized):
                    return CompiledPromptResult(
                        passed=False,
                        original_prompt=raw_prompt,
                        compiled_prompt=sanitized,
                        detected_intent=intent,
                        quality_score=10,
                        warnings=warnings + [reason],
                        blocked_reason=reason,
                        remediation_hint=hint,
                    )

        # 3. Check soft code-smell warnings
        injected_policy_notes: List[str] = []
        for pattern, note in self.SOFT_SMELL_PATTERNS:
            if re.search(pattern, sanitized):
                warnings.append(note)
                injected_policy_notes.append(note)

        # 4. Compute Prompt Specificity / Quality Score
        words = [w for w in re.findall(r"[A-Za-z0-9_./\-]+", sanitized) if len(w) > 1]
        referenced_files = self.FILE_REF_PATTERN.findall(sanitized)
        has_symbol_or_err = bool(self.SYMBOL_OR_ERROR_PATTERN.search(sanitized))

        score = 35
        if len(words) >= 5:
            score += 20
        elif len(words) <= 2:
            score -= 15
            warnings.append(
                "Prompt is very brief/underspecified; auto-enriched with local RAG context to prevent wasted exploration tokens."
            )
        if len(words) >= 10:
            score += 10
        if referenced_files:
            score += 20
        if has_symbol_or_err:
            score += 15
        score = max(0, min(100, score))

        # 5. Validate referenced filenames against actual project files (catch typos early!)
        project_files = self._discover_project_files(target_path)
        for ref in referenced_files:
            norm_ref = ref.replace("\\", "/").lstrip("./")
            exact = any(pf == norm_ref or pf.endswith("/" + norm_ref) for pf in project_files)
            if not exact and project_files:
                basenames = {Path(pf).name: pf for pf in project_files}
                close = difflib.get_close_matches(Path(norm_ref).name, list(basenames.keys()), n=2, cutoff=0.55)
                suggestion = f" Closest match(es): {', '.join(basenames[c] for c in close)}" if close else ""
                warnings.append(f"Referenced file '{ref}' was not found in target project.{suggestion}")

        # 6. Zero-token local enrichment (ProjectAnalyzer + CodeRetriever)
        analyzer = ProjectAnalyzer(target_path)
        proj_info = analyzer.analyze()
        local_retriever = CodeRetriever(target_path)
        matches = local_retriever.search(sanitized, top_k=3) if target_path.exists() else []

        candidate_files: List[str] = []
        preloaded_lines: List[str] = []
        if proj_info.get("exists"):
            preloaded_lines.append(
                f"Project Stack: primary_language={proj_info.get('primary_language')}, "
                f"package_manager={proj_info.get('package_manager')}, "
                f"test_runner={proj_info.get('test_runner_command')}"
            )

        if matches:
            preloaded_lines.append("Pre-Scoped Candidate Locations (via local hybrid RAG):")
            for m in matches:
                if m["file_path"] not in candidate_files:
                    candidate_files.append(m["file_path"])
                sym = f" | symbol={m['symbol_name']}" if m.get("symbol_name") else ""
                preloaded_lines.append(
                    f"  - {m['file_path']}:{m['start_line']}-{m['end_line']}{sym} (score={m['relevance_score']})"
                )

        # Estimate tokens saved by skipping initial list_directory / search_code / analyze_project turns
        tokens_saved_estimate = 0
        if proj_info.get("exists"):
            tokens_saved_estimate += 350  # Avoids analyze_project / list_directory turn
        if matches:
            tokens_saved_estimate += 750  # Avoids exploratory search_code round-trip

        # 7. Compile Structured Engineering Contract
        constraints = list(self.INTENT_CONSTRAINTS.get(intent, self.INTENT_CONSTRAINTS["general"]))
        constraints.extend(injected_policy_notes)

        compiled_sections = [
            f"[COMPILED ENGINEERING CONTRACT | Intent: {intent.upper()} | Prompt Score: {score}/100]",
            f"Objective: {sanitized}",
        ]
        if candidate_files:
            compiled_sections.append(f"Primary Candidate Files: {', '.join(candidate_files)}")
        if warnings:
            compiled_sections.append("Pre-Flight Advisories:\n" + "\n".join(f"  - {w}" for w in warnings))
        compiled_sections.append("Mandatory Engineering Constraints:\n" + "\n".join(f"  - {c}" for c in constraints))

        return CompiledPromptResult(
            passed=True,
            original_prompt=raw_prompt,
            compiled_prompt="\n".join(compiled_sections),
            detected_intent=intent,
            quality_score=score,
            warnings=warnings,
            preloaded_context="\n".join(preloaded_lines),
            candidate_files=candidate_files,
            tokens_saved_estimate=tokens_saved_estimate,
        )


prompt_compiler = PromptCompiler()
