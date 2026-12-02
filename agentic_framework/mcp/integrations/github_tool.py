"""GitHub Enterprise Integration Tool.

Automates staging changes, committing, pushing branches to GitHub,
and creating or linking Pull Requests (PR) via GitHub REST API v3.
"""

import base64
import os
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Dict, Any, Optional, List
import httpx

from agentic_framework.config import settings


def _sanitize_git_text(text: str, token: Optional[str] = None) -> str:
    """Redact embedded URL credentials and known tokens from git output."""
    if not text:
        return ""
    cleaned = re.sub(r"(https?://)([^/\s:@]+):([^/\s@]+)@", r"\1***:***@", text)
    if token:
        cleaned = cleaned.replace(token, "***")
    return cleaned


def _parse_remote_repo_path(remote: str) -> Optional[str]:
    """Extract repository path (e.g. 'owner/repo' or 'group/sub/repo') from a git remote URL."""
    remote = remote.strip()
    if not remote:
        return None

    if "://" in remote:
        parsed = urllib.parse.urlparse(remote)
        path = parsed.path.lstrip("/")
    elif ":" in remote and not re.match(r"^[A-Za-z]:[\\/]", remote):
        # SCP-style SSH remote: git@github.com:owner/repo.git
        path = remote.split(":", 1)[1].lstrip("/")
    else:
        return None

    if path.endswith(".git"):
        path = path[:-4]
    path = path.strip("/")
    return path if "/" in path else None


def _safe_response_json(resp: httpx.Response) -> Any:
    """Safely parse JSON from an HTTP response, returning None on non-JSON bodies."""
    try:
        return resp.json()
    except Exception:
        return None


class GitHubIntegration:
    """Manages Git local workflow and GitHub remote Pull Requests."""

    def __init__(
        self,
        api_url: Optional[str] = None,
        token: Optional[str] = None,
        default_repository: Optional[str] = None,
    ):
        self._api_url = api_url
        self._token = token
        self._default_repository = default_repository
        self._transient_env: Optional[Dict[str, str]] = None

    @property
    def api_url(self) -> str:
        return (self._api_url or settings.GITHUB_API_URL or "https://api.github.com").rstrip("/")

    @property
    def token(self) -> Optional[str]:
        return self._token or settings.GITHUB_TOKEN

    @property
    def default_repository(self) -> Optional[str]:
        return self._default_repository or settings.GITHUB_REPOSITORY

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
            creds = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("ascii")
            return {
                "GIT_CONFIG_COUNT": "1",
                "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Basic {creds}",
            }
        return {}

    def detect_repository(self, cwd: Optional[Path] = None) -> Optional[str]:
        """Auto-detect owner/repo (e.g. 'octocat/hello-world') from git remote origin."""
        res = self._run_git(["remote", "get-url", "origin"], cwd=cwd)
        if res.returncode != 0 or not res.stdout.strip():
            return self.default_repository

        parsed = _parse_remote_repo_path(res.stdout.strip())
        if parsed:
            parts = [p for p in parsed.split("/") if p]
            if len(parts) >= 2:
                return f"{parts[-2]}/{parts[-1]}"
        return self.default_repository

    def github_workflow(
        self,
        current_branch: str,
        target_branch: str = "main",
        commit_message: str = "Automated changes via Agentic AI",
        create_pr: bool = True,
        pr_title: Optional[str] = None,
        pr_description: Optional[str] = None,
        files: Optional[List[str]] = None,
        repository: Optional[str] = None,
    ) -> str:
        """Stage, commit, push branch, and optionally create a GitHub Pull Request."""
        branch = (current_branch or "").strip()
        target = (target_branch or "main").strip()
        if not branch:
            return "Error: 'current_branch' is required."
        if create_pr and branch == target:
            return (
                f"Error: 'current_branch' and 'target_branch' are both '{branch}'. "
                "Please specify a separate feature/fix branch to open a Pull Request."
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
            f"✅ Branch '{branch}' successfully pushed to GitHub.",
            f"• {commit_info}",
        ]

        # 6. Create Pull Request if requested
        if create_pr:
            pr_result = self.create_pull_request(
                head_branch=branch,
                base_branch=target,
                title=pr_title or commit_message,
                description=pr_description or f"Automated Pull Request created by Agentic AI Framework.\n\nCommit: {commit_message}",
                repository=repository,
                cwd=target_dir,
            )
            result_lines.append(pr_result)

        return "\n".join(result_lines)

    def create_pull_request(
        self,
        head_branch: str,
        base_branch: str = "main",
        title: str = "Pull Request",
        description: str = "",
        repository: Optional[str] = None,
        cwd: Optional[Path] = None,
    ) -> str:
        """Call GitHub REST API to open a Pull Request."""
        token = self.token
        if not token:
            return "⚠️ GitHub Token not found. Set 'GITHUB_TOKEN' in your .env to automatically create Pull Requests."

        repo = (repository or self.detect_repository(cwd=cwd) or "").strip()
        if not repo or "/" not in repo:
            return "⚠️ GitHub repository could not be detected. Set 'GITHUB_REPOSITORY' (owner/repo) in .env or provide 'repository'."

        owner = repo.split("/")[0]
        endpoint = f"{self.api_url}/repos/{repo}/pulls"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        payload = {
            "head": head_branch,
            "base": base_branch,
            "title": title,
            "body": description,
        }

        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(endpoint, headers=headers, json=payload)

                if resp.status_code == 201:
                    data = _safe_response_json(resp) or {}
                    pr_url = data.get("html_url", "")
                    pr_number = data.get("number", "")
                    return f"🚀 GitHub Pull Request #{pr_number} created successfully:\n  {pr_url}"

                # 422 Unprocessable Entity - often means PR already exists or validation failed
                if resp.status_code == 422:
                    list_resp = client.get(
                        endpoint,
                        params={"head": f"{owner}:{head_branch}", "state": "open"},
                        headers=headers,
                    )
                    existing_list = _safe_response_json(list_resp) if list_resp.status_code == 200 else None
                    if isinstance(existing_list, list) and existing_list:
                        existing_pr = existing_list[0]
                        return f"ℹ️ An open Pull Request already exists for '{head_branch}':\n  {existing_pr.get('html_url')}"
                    err_data = _safe_response_json(resp)
                    if isinstance(err_data, dict):
                        details = [
                            e.get("message") for e in (err_data.get("errors") or [])
                            if isinstance(e, dict) and e.get("message")
                        ]
                        err_msg = err_data.get("message", resp.text)
                        if details:
                            err_msg = f"{err_msg} ({'; '.join(details)})"
                    else:
                        err_msg = resp.text
                    return f"⚠️ GitHub PR creation blocked: {err_msg}"

                return f"❌ GitHub API Error ({resp.status_code}): {resp.text}"

        except Exception as e:
            return f"❌ Failed to connect to GitHub API: {e}"


github_integration = GitHubIntegration()
