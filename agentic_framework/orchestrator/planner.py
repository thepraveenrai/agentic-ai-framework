"""Zero-Token Deterministic Task Planner for Multi-Agent Orchestration.

Decomposes single or multi-intent engineering requests into an executable
directed sequence of specialized agents without spending LLM planning tokens.
"""

from dataclasses import dataclass
from typing import List


@dataclass
class PlanStep:
    step_id: int
    agent_name: str  # BugFixAgent, TechReviewAgent, FeatureDevAgent, RegressionTestAgent
    task: str
    expected_output: str


class TaskPlanner:
    """Decomposes engineering goals into multi-agent workflows."""

    def plan_task(self, user_task: str) -> List[PlanStep]:
        """Generate structured multi-agent execution plan supporting single or combined intents."""
        task_lower = user_task.lower()
        steps: List[PlanStep] = []

        wants_review = any(k in task_lower for k in ["review", "audit", "security check", "code smell"])
        wants_fix = any(k in task_lower for k in ["fix", "bug", "error", "crash", "broken", "issue", "exception"])
        wants_feature = any(k in task_lower for k in ["create", "add", "implement", "feature", "build", "new"])

        # 1. Pure review request (no fix/feature modification)
        if wants_review and not wants_fix and not wants_feature:
            return [
                PlanStep(
                    step_id=1,
                    agent_name="TechReviewAgent",
                    task=f"Conduct technical review on target project: {user_task}",
                    expected_output="Technical review report with security, architecture, and code quality recommendations.",
                )
            ]

        # 2. Bug fix (+ optional review if requested together)
        if wants_fix:
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="BugFixAgent",
                    task=f"Diagnose and patch bug: {user_task}",
                    expected_output="Root cause analysis and surgical code patch.",
                )
            )
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="RegressionTestAgent",
                    task="Run regression verification on the bug fix made by BugFixAgent. Verify that all existing tests pass and no regression issues were introduced.",
                    expected_output="Regression verification report confirming zero regressions.",
                )
            )

        # 3. Feature development (+ regression verification + review)
        if wants_feature:
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="FeatureDevAgent",
                    task=f"Design and implement requested feature: {user_task}",
                    expected_output="Feature code implementation and integration.",
                )
            )
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="RegressionTestAgent",
                    task="Run regression verification on the feature implemented by FeatureDevAgent. Verify that all existing tests pass and no regression issues were introduced.",
                    expected_output="Regression verification report confirming zero regressions.",
                )
            )
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="TechReviewAgent",
                    task="Review new feature implementation for security, clean architecture, and best practices.",
                    expected_output="Architecture and security review report.",
                )
            )
        elif wants_review and wants_fix:
            steps.append(
                PlanStep(
                    step_id=len(steps) + 1,
                    agent_name="TechReviewAgent",
                    task="Review the bug fix for security, edge-case safety, and best practices.",
                    expected_output="Architecture and security review report.",
                )
            )

        if steps:
            return steps

        # Default fallback: FeatureDevAgent followed by RegressionTestAgent
        return [
            PlanStep(
                step_id=1,
                agent_name="FeatureDevAgent",
                task=f"Analyze and execute task: {user_task}",
                expected_output="Task implementation.",
            ),
            PlanStep(
                step_id=2,
                agent_name="RegressionTestAgent",
                task="Run regression verification on the modifications to ensure no regression issues were introduced.",
                expected_output="Regression verification report confirming zero regressions.",
            ),
        ]


task_planner = TaskPlanner()
