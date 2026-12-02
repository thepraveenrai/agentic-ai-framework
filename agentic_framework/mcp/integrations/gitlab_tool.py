"""GitLab Enterprise Integration Tool.

Automates staging changes, committing, pushing branches to GitLab,
and creating or linking Merge Requests (MR) via GitLab REST API v4.
"""

import base64
import os
import subprocess
import urllib.parse
from pathlib import Path
from typing import Optional, List, Dict
import httpx

from agentic_framework.config import settings
from agentic_framework.mcp.integrations.github_tool import (
    _parse_remote_repo_path,
    _safe_response_json,
    _sanitize_git_text,
)


class GitLabIntegration:
    """Manages Git local workflow and GitLab remote Merge Requests."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        default_project_id: Optional[str] = None,
    ):
        self._base_url = base_url
        self._token = token
        self._default_project_id = default_project_id
        self._transient_env: Optional[Dict[str, str]] = None

    @property
    def base_url(self) -> str:
        return (self._base_url or settings.GITLAB_URL or "https://gitlab.com").rstrip("/")

    @property
    def token(self) -> Optional[str]:
        return self._token or settings.GITLAB_TOKEN

    @property
    def default_project_id(self) -> Optional[str]:
        return self._default_project_id or settings.GITLAB_PROJECT_ID

    def _run_git(
        self,
        args: List[str],
        cwd: Optional[Path] = None,
    ) -> subprocess.CompletedProcess:
        """Execute a git command safely without interactive credential prompts."""
        repo_dir = str(cwd or settings.get_target_path())
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if self._transient_env:
            env.update(self._transient_env)
        try:
            return subprocess.run(
                ["git"] + args,
                cwd=repo_dir,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(
                args=["git"] + args,
                returncode=124,
                stdout="",
                stderr="Git command timed out after 60 seconds.",
            )

    def _build_push_env(self, cwd: Path) -> Dict[str, str]:
        """Provide token via GIT_CONFIG_COUNT extraHeader for HTTPS remotes without embedded creds."""
        token = self.token
        if not token:
            return {}
        res = self._run_git(["remote", "get-url", "origin"], cwd=cwd)
        if res.returncode != 0:
            return {}
        remote = res.stdout.strip()
        if remote.startswith(("https://", "http://")) and "@" not in urllib.parse.urlparse(remote).netloc:
            creds = base64.b64encode(f"oauth2:{token}".encode("utf-8")).decode("ascii")
            return {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {creds}",
            }
        return {}

    def detect_project_path(self, cwd: Optional[Path] = None) -> Optional[str]:
        """Auto-detect project path (including nested subgroups) from git remote origin."""
        res = self._run_git(["remote", "get-url", "origin"], cwd=cwd)
        if res.returncode != 0 or not res.stdout.strip():
            return self.default_project_id

        parsed = _parse_remote_repo_path(res.stdout.strip())
        return parsed or self.default_project_id

    def gitlab_workflow(
        self,
        current_branch: str,
        target_branch: str = "main",
        commit_message: str = "Automated changes via Agentic AI",
        create_mr: bool = True,
        mr_title: Optional[str] = None,
        mr_description: Optional[str] = None,
        files: Optional[List[str]] = None,
        project_id: Optional[str] = None,
    ) -> str:
        """Stage, commit, push branch, and optionally create a GitLab Merge Request."""
        branch = (current_branch or "").strip()
        target = (target_branch or "main").strip()
        if not branch:
            return "Error: 'current_branch' is required."
        if create_mr and branch == target:
            return (
                f"Error: 'current_branch' and 'target_branch' are both '{branch}'. "
                "Please specify a separate feature/fix branch to open a Merge Request."
            )

        target_dir = settings.get_target_path()

        # 1. Verify this is a Git repository
        check_repo = self._run_git(["rev-parse", "--is-inside-work-tree"], cwd=target_dir)
        if check_repo.returncode != 0:
            return f"Error: '{target_dir}' is not a valid Git repository."

        # 2. Switch to existing branch without resetting it, or create a new branch
        active_res = self._run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=target_dir)
        active_branch = active_res.stdout.strip() if active_res.returncode == 0 else ""
        if active_branch != branch:
            exists_res = self._run_git(["rev-parse", "--verify", f"refs/heads/{branch}"], cwd=target_dir)
            checkout_cmd = ["checkout", branch] if exists_res.returncode == 0 else ["checkout", "-b", branch]
            checkout_res = self._run_git(checkout_cmd, cwd=target_dir)
            if checkout_res.returncode != 0:
                err = _sanitize_git_text(checkout_res.stderr.strip(), self.token)
                return f"Error checking out branch '{branch}': {err}"

        # 3. Stage changes
        add_args = ["add", "--"] + files if files else ["add", "-A"]
        add_res = self._run_git(add_args, cwd=target_dir)
        if add_res.returncode != 0:
            err = _sanitize_git_text(add_res.stderr.strip(), self.token)
            return f"Error staging files: {err}"

        # 4. Check specifically if staged (index) changes exist
        status_res = self._run_git(["status", "--porcelain"], cwd=target_dir)
        has_staged_changes = any(
            len(line) >= 2 and line[0] not in (" ", "?")
            for line in status_res.stdout.splitlines()
        )

        if has_staged_changes:
            commit_res = self._run_git(["commit", "-m", commit_message], cwd=target_dir)
            if commit_res.returncode != 0:
                err = _sanitize_git_text(commit_res.stderr.strip() or commit_res.stdout.strip(), self.token)
                return f"Error committing changes: {err}"
            commit_info = f"Committed: '{commit_message}'"
        else:
            commit_info = "No new staged changes to commit (working tree clean)."

        # 5. Push to remote
        push_env = self._build_push_env(target_dir)
        self._transient_env = push_env or None
        try:
            push_res = self._run_git(["push", "-u", "origin", branch], cwd=target_dir)
        finally:
            self._transient_env = None
        if push_res.returncode != 0:
            err = _sanitize_git_text(push_res.stderr.strip(), self.token)
            return f"Error pushing branch '{branch}' to origin: {err}"

        result_lines = [
            f"✅ Branch '{branch}' successfully pushed to remote.",
            f"• {commit_info}",
        ]

        # 6. Create Merge Request if requested
        if create_mr:
            mr_result = self.create_merge_request(
                source_branch=branch,
                target_branch=target,
                title=mr_title or commit_message,
                description=mr_description or f"Automated Merge Request created by Agentic AI Framework.\n\nCommit: {commit_message}",
                project_id=project_id,
                cwd=target_dir,
            )
            result_lines.append(mr_result)

        return "\n".join(result_lines)

    def create_merge_request(
        self,
        source_branch: str,
        target_branch: str = "main",
        title: str = "Merge Request",
        description: str = "",
        project_id: Optional[str] = None,
        cwd: Optional[Path] = None,
    ) -> str:
        """Call GitLab REST API v4 to open a Merge Request."""
        token = self.token
        if not token:
            return "⚠️ GitLab Token not found. Set 'GITLAB_TOKEN' in your .env to automatically create Merge Requests."

        proj = project_id or self.detect_project_path(cwd=cwd)
        if not proj:
            return "⚠️ GitLab project_id could not be detected. Set 'GITLAB_PROJECT_ID' in .env or provide 'project_id'."

        # URL-encode project path (e.g. 'org/repo' -> 'org%2Frepo')
        encoded_project = urllib.parse.quote(str(proj), safe="")
        endpoint = f"{self.base_url}/api/v4/projects/{encoded_project}/merge_requests"

        headers = {
            "PRIVATE-TOKEN": token,
            "Content-Type": "application/json",
        }
        payload = {
            "source_branch": source_branch,
            "target_branch": target_branch,
            "title": title,
            "description": description,
            "remove_source_branch": False,
        }

        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(endpoint, headers=headers, json=payload)

                if resp.status_code == 201:
                    data = _safe_response_json(resp) or {}
                    mr_url = data.get("web_url", "")
                    iid = data.get("iid", "")
                    return f"🚀 GitLab Merge Request !{iid} created successfully:\n  {mr_url}"

                # If MR already exists (409 Conflict)
                if resp.status_code == 409:
                    list_resp = client.get(
                        endpoint,
                        params={"source_branch": source_branch, "state": "opened"},
                        headers=headers,
                    )
                    existing_list = _safe_response_json(list_resp) if list_resp.status_code == 200 else None
                    if isinstance(existing_list, list) and existing_list:
                        existing_mr = existing_list[0]
                        return f"ℹ️ An open Merge Request already exists for '{source_branch}':\n  {existing_mr.get('web_url')}"
                    return f"⚠️ Conflict: Merge request already exists for branch '{source_branch}'."

                return f"❌ GitLab API Error ({resp.status_code}): {resp.text}"

        except Exception as e:
            return f"❌ Failed to connect to GitLab API at {self.base_url}: {e}"


gitlab_integration = GitLabIntegration()
