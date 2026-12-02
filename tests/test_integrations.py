"""Unit tests for Enterprise Integrations (GitLab, GitHub, Jira, Gmail, Slack)."""

import subprocess
from unittest.mock import MagicMock, patch
import pytest

from agentic_framework.mcp.integrations import (
    GitLabIntegration,
    GitHubIntegration,
    JiraIntegration,
    GmailIntegration,
    SlackIntegration,
)
from agentic_framework.core.hitl import HITLDecision
from agentic_framework.mcp.tools import tool_registry
from agentic_framework.mcp.server import MCPServer


# =========================================================================
# 1. GitLab Integration Tests
# =========================================================================

def test_gitlab_detect_project_path():
    gitlab = GitLabIntegration(base_url="https://gitlab.example.com", token="glpat-test12345")

    with patch.object(gitlab, "_run_git") as mock_git:
        # Test SSH remote URL
        mock_git.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="git@gitlab.example.com:my-team/backend-service.git\n"
        )
        assert gitlab.detect_project_path() == "my-team/backend-service"

        # Test HTTPS remote URL
        mock_git.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="https://gitlab.example.com/corp/core-api.git\n"
        )
        assert gitlab.detect_project_path() == "corp/core-api"


def test_gitlab_workflow_success():
    gitlab = GitLabIntegration(
        base_url="https://gitlab.example.com",
        token="glpat-validtoken",
        default_project_id="corp/my-service",
    )

    def fake_git(args, cwd=None):
        cmd = args[0] if args else ""
        if "rev-parse" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="true\n")
        if "status" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="M file.py\n")
        if "remote" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="git@gitlab.example.com:corp/my-service.git\n")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="")

    with patch.object(gitlab, "_run_git", side_effect=fake_git), patch("httpx.Client") as mock_httpx:
        # Mock GitLab MR creation API response (HTTP 201)
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            "web_url": "https://gitlab.example.com/corp/my-service/-/merge_requests/42",
            "iid": 42,
        }
        mock_client.post.return_value = mock_response
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        result = gitlab.gitlab_workflow(
            current_branch="feature/login-fix",
            target_branch="main",
            commit_message="Fix login authentication timeout",
            create_mr=True,
            project_id="corp/my-service",
        )

        assert "successfully pushed to remote" in result
        assert "GitLab Merge Request" in result
        assert "created successfully" in result
        assert "merge_requests/42" in result


# =========================================================================
# 2. GitHub Integration Tests
# =========================================================================

def test_github_workflow_success():
    github = GitHubIntegration(
        token="ghp_testtoken",
        default_repository="my-org/web-service",
    )

    def fake_git(args, cwd=None):
        if "rev-parse" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="true\n")
        if "status" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="M app.py\n")
        if "remote" in args:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="git@github.com:my-org/web-service.git\n")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="")

    with patch.object(github, "_run_git", side_effect=fake_git), patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            "html_url": "https://github.com/my-org/web-service/pull/15",
            "number": 15,
        }
        mock_client.post.return_value = mock_response
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        result = github.github_workflow(
            current_branch="feature/payment-webhook",
            target_branch="main",
            commit_message="Add payment webhook verification",
            create_pr=True,
            repository="my-org/web-service",
        )

        assert "successfully pushed to GitHub" in result
        assert "GitHub Pull Request" in result
        assert "created successfully" in result
        assert "pull/15" in result


# =========================================================================
# 3. Jira Integration Tests
# =========================================================================

def test_jira_get_issue_and_update_status():
    jira = JiraIntegration(
        base_url="https://company.atlassian.net",
        email="developer@company.com",
        api_token="jira_secret_token",
    )

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()

        # 1. Test get_issue
        resp_issue = MagicMock()
        resp_issue.status_code = 200
        resp_issue.json.return_value = {
            "key": "PAY-101",
            "fields": {
                "summary": "Fix payment gateway timeout",
                "status": {"name": "Open"},
                "issuetype": {"name": "Bug"},
                "priority": {"name": "High"},
                "assignee": {"displayName": "Alice Engineer"},
            },
        }
        mock_client.get.return_value = resp_issue
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        issue_info = jira.get_issue("PAY-101")
        assert "PAY-101" in issue_info
        assert "Fix payment gateway timeout" in issue_info
        assert "Open" in issue_info

        # 2. Test update_status transition matching
        resp_transitions = MagicMock()
        resp_transitions.status_code = 200
        resp_transitions.json.return_value = {
            "transitions": [
                {"id": "11", "name": "Start Progress", "to": {"name": "In Progress"}},
                {"id": "21", "name": "Resolve Issue", "to": {"name": "In Review"}},
                {"id": "31", "name": "Close", "to": {"name": "Done"}},
            ]
        }
        resp_post = MagicMock()
        resp_post.status_code = 204

        mock_client.get.return_value = resp_transitions
        mock_client.post.return_value = resp_post

        status_result = jira.update_status("PAY-101", "In Review", comment="Automated PR opened.")
        assert "Successfully updated Jira issue" in status_result
        assert "In Review" in status_result

        # Also verify keyword call with status_name alias
        status_result_kw = jira.update_status(issue_key="PAY-101", status_name="In Review")
        assert "Successfully updated Jira issue" in status_result_kw


def test_jira_add_comment():
    jira = JiraIntegration(
        base_url="https://company.atlassian.net",
        email="developer@company.com",
        api_token="jira_secret_token",
    )

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 201
        mock_client.post.return_value = mock_resp
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        res = jira.add_comment("PROJ-99", "Automated bug investigation completed.")
        assert "Comment successfully added" in res


# =========================================================================
# 4. Gmail Integration Tests
# =========================================================================

def test_gmail_send_and_reply():
    gmail = GmailIntegration(
        user="alerts@company.com",
        app_password="abcdefghijklmnop",
        smtp_host="smtp.gmail.com",
        smtp_port=587,
    )

    with patch("smtplib.SMTP") as mock_smtp_class:
        mock_server = MagicMock()
        mock_smtp_class.return_value.__enter__.return_value = mock_server

        # 1. Send email
        send_res = gmail.send_email(
            to_email="devops@company.com",
            subject="Build Failure on main branch",
            body="Pipeline #345 failed at lint stage.",
        )
        assert "Successfully sent email" in send_res
        assert "devops@company.com" in send_res
        assert mock_server.starttls.called
        assert mock_server.login.called
        assert mock_server.sendmail.called

        # 2. Reply email with In-Reply-To
        reply_res = gmail.reply_email(
            to_email="devops@company.com",
            subject="Build Failure on main branch",
            body="Fixed in commit abc1234.",
            in_reply_to="<parent-msg-12345@company.com>",
            references="<parent-msg-12345@company.com>",
        )
        assert "Successfully sent email" in reply_res
        assert "Re: Build Failure" in reply_res


# =========================================================================
# 5. Slack Integration Tests
# =========================================================================

def test_slack_send_edit_delete():
    slack = SlackIntegration(
        bot_token="xoxb-mock-token-12345",
        default_channel="C12345678",
    )

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()

        # 1. Send message
        resp_post = MagicMock()
        resp_post.json.return_value = {
            "ok": True,
            "channel": "C12345678",
            "ts": "1710000001.000100",
        }
        mock_client.post.return_value = resp_post
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        send_res = slack.send_message("Deployment to staging complete.")
        assert "Message sent successfully" in send_res
        assert "1710000001.000100" in send_res

        # 2. Edit message
        resp_edit = MagicMock()
        resp_edit.json.return_value = {
            "ok": True,
            "channel": "C12345678",
            "ts": "1710000001.000100",
            "text": "Deployment to staging verified and healthy.",
        }
        mock_client.post.return_value = resp_edit

        edit_res = slack.edit_message("1710000001.000100", "Deployment to staging verified and healthy.")
        assert "Message updated successfully" in edit_res

        # 3. Delete message
        resp_del = MagicMock()
        resp_del.json.return_value = {
            "ok": True,
            "channel": "C12345678",
            "ts": "1710000001.000100",
        }
        mock_client.post.return_value = resp_del

        del_res = slack.delete_message("1710000001.000100")
        assert "Message deleted successfully" in del_res


def test_slack_error_handling():
    slack = SlackIntegration(
        bot_token="xoxb-mock-token-12345",
        default_channel="C_INVALID",
    )

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()
        resp_err = MagicMock()
        resp_err.json.return_value = {"ok": False, "error": "channel_not_found"}
        mock_client.post.return_value = resp_err
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        res = slack.send_message("Testing error")
        assert "Failed to post Slack message: channel_not_found" in res


# =========================================================================
# 6. MCP Protocol Integration Verification
# =========================================================================

def test_mcp_server_lists_and_dispatches_enterprise_tools():
    server = MCPServer()

    # 1. Verify all new enterprise tools are declared in tools/list
    resp_list = server.handle_request({"id": 1, "method": "tools/list", "params": {}})
    tools = resp_list["result"]["tools"]
    tool_names = {t["name"] for t in tools}

    enterprise_tools = {
        "gitlab_workflow",
        "github_workflow",
        "jira_update_status",
        "jira_add_comment",
        "jira_get_issue",
        "gmail_send",
        "gmail_reply",
        "slack_send_message",
        "slack_edit_message",
        "slack_delete_message",
    }
    for tool_name in enterprise_tools:
        assert tool_name in tool_names, f"Expected {tool_name} to be exposed via MCP tools/list"

    # 2. Verify tools/call dispatches correctly
    with patch("agentic_framework.mcp.tools.hitl_manager.request_approval", return_value=HITLDecision.APPROVE), \
         patch("agentic_framework.mcp.integrations.slack_tool.slack_integration.send_message") as mock_slack:
        mock_slack.return_value = "Mocked Slack Message Success"
        call_req = {
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "slack_send_message",
                "arguments": {"text": "Hello team!"},
            },
        }
        resp_call = server.handle_request(call_req)
        assert resp_call["result"]["content"][0]["text"] == "Mocked Slack Message Success"

    with patch("agentic_framework.mcp.tools.hitl_manager.request_approval", return_value=HITLDecision.APPROVE), \
         patch("agentic_framework.mcp.integrations.jira_tool.jira_integration.update_status") as mock_jira:
        mock_jira.return_value = "Mocked Jira Update Success"
        call_req_jira = {
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "jira_update_status",
                "arguments": {"issue_key": "PROJ-101", "status_name": "Done"},
            },
        }
        resp_jira = server.handle_request(call_req_jira)
        assert resp_jira["result"]["content"][0]["text"] == "Mocked Jira Update Success"
        mock_jira.assert_called_once_with(
            issue_key="PROJ-101",
            target_status="Done",
            comment=None,
        )


# =========================================================================
# 7. Edge Cases, Security Guardrails & Hardening Tests
# =========================================================================

def test_gitlab_nested_subgroup_detection():
    gitlab = GitLabIntegration(base_url="https://gitlab.example.com", token="glpat-test")
    with patch.object(gitlab, "_run_git") as mock_git:
        mock_git.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="https://gitlab.example.com/company/platform/backend/service.git\n"
        )
        assert gitlab.detect_project_path() == "company/platform/backend/service"

        mock_git.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="git@gitlab.example.com:company/platform/service.git\n"
        )
        assert gitlab.detect_project_path() == "company/platform/service"


def test_github_workflow_guards_and_no_false_commit_on_unstaged_files():
    github = GitHubIntegration(token="ghp_testtoken", default_repository="my-org/web-service")

    # 1. Reject same source and target branch for PR
    same_res = github.github_workflow(current_branch="main", target_branch="main", create_pr=True)
    assert "Error:" in same_res

    # 2. Existing branch uses checkout <branch> (not -B) and ignores unstaged files when files=[] staged nothing
    calls = []

    def fake_git(args, cwd=None):
        calls.append(args)
        if args[:2] == ["rev-parse", "--is-inside-work-tree"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="true\n")
        if args[:2] == ["rev-parse", "--abbrev-ref"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="main\n")
        if args[:2] == ["rev-parse", "--verify"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="abc123\n")
        if args[:2] == ["status", "--porcelain"]:
            # Unstaged modification (' M') and untracked ('??') only -> nothing staged
            return subprocess.CompletedProcess(args=args, returncode=0, stdout=" M other.py\n?? temp.txt\n")
        if args[:2] == ["remote", "get-url"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="https://github.com/my-org/web-service.git\n")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="")

    with patch.object(github, "_run_git", side_effect=fake_git):
        res = github.github_workflow(
            current_branch="feature/existing",
            target_branch="main",
            commit_message="Update app.py",
            create_pr=False,
            files=["app.py"],
        )

    assert ["checkout", "feature/existing"] in calls
    assert ["checkout", "-B", "feature/existing"] not in calls
    assert not any(c[0] == "commit" for c in calls)
    assert "No new staged changes to commit" in res


def test_git_error_redacts_embedded_credentials_and_tokens():
    github = GitHubIntegration(token="ghp_secret_value_12345", default_repository="my-org/web-service")

    def fake_git(args, cwd=None):
        if args[:2] == ["rev-parse", "--is-inside-work-tree"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="true\n")
        if args[:2] == ["rev-parse", "--abbrev-ref"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="feature/x\n")
        if args[:2] == ["status", "--porcelain"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="")
        if args[0] == "push":
            return subprocess.CompletedProcess(
                args=args,
                returncode=1,
                stdout="",
                stderr="fatal: unable to access 'https://user:ghp_secret_value_12345@github.com/my-org/web-service.git/': 403",
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="")

    with patch.object(github, "_run_git", side_effect=fake_git):
        res = github.github_workflow(current_branch="feature/x", create_pr=False)

    assert "ghp_secret_value_12345" not in res
    assert "***" in res


def test_jira_exact_transition_precedence_and_validation():
    jira = JiraIntegration(
        base_url="https://company.atlassian.net",
        email="developer@company.com",
        api_token="jira_secret_token",
    )

    assert "Invalid Jira issue key" in jira.get_issue("../evil")

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()
        resp_transitions = MagicMock()
        resp_transitions.status_code = 200
        resp_transitions.json.return_value = {
            "transitions": [
                {"id": "10", "name": "Not Done", "to": {"name": "Not Done"}},
                {"id": "20", "name": "Done", "to": {"name": "Done"}},
            ]
        }
        resp_post = MagicMock()
        resp_post.status_code = 204
        mock_client.get.return_value = resp_transitions
        mock_client.post.return_value = resp_post
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        res = jira.update_status("PAY-101", "Done")
        assert "Done" in res
        posted_payload = mock_client.post.call_args.kwargs["json"]
        assert posted_payload == {"transition": {"id": "20"}}


def test_gmail_ssl_port_465_and_validation():
    gmail = GmailIntegration(
        user="alerts@company.com",
        app_password="abcdefghijklmnop",
        smtp_host="smtp.gmail.com",
        smtp_port=465,
    )

    assert "Invalid email address" in gmail.send_email("not-an-email", "Hi", "Body")

    with patch("smtplib.SMTP_SSL") as mock_ssl:
        mock_server = MagicMock()
        mock_ssl.return_value.__enter__.return_value = mock_server

        res = gmail.send_email(
            to_email="devops@company.com",
            subject="SSL Test",
            body="<b>Hello</b>",
            is_html=True,
        )
        assert "Successfully sent email" in res
        assert mock_server.login.called
        assert mock_server.sendmail.called
        assert not mock_server.starttls.called


def test_slack_resolves_channel_name_for_edit_and_handles_non_json():
    slack = SlackIntegration(bot_token="xoxb-mock-token-12345", default_channel="#general")

    with patch("httpx.Client") as mock_httpx:
        mock_client = MagicMock()
        resp_list = MagicMock()
        resp_list.json.return_value = {
            "ok": True,
            "channels": [{"id": "C99999999", "name": "general"}],
            "response_metadata": {},
        }
        resp_update = MagicMock()
        resp_update.json.return_value = {"ok": True}
        mock_client.get.return_value = resp_list
        mock_client.post.return_value = resp_update
        mock_client.__enter__.return_value = mock_client
        mock_httpx.return_value = mock_client

        res = slack.edit_message("1710000001.000100", "Updated text")
        assert "C99999999" in res
        posted_json = mock_client.post.call_args.kwargs["json"]
        assert posted_json["channel"] == "C99999999"

        # Non-JSON HTTP 429 error response
        resp_429 = MagicMock()
        resp_429.status_code = 429
        resp_429.text = "Too Many Requests"
        resp_429.json.side_effect = ValueError("No JSON")
        mock_client.post.return_value = resp_429

        err_res = slack.send_message("Hello", channel="C99999999")
        assert "HTTP 429" in err_res


def test_enterprise_tools_outbound_guardrail_mcp_errors_and_agent_access(monkeypatch):
    from agentic_framework.agents.feature_dev_agent import feature_dev_agent
    from agentic_framework.agents.bug_fix_agent import bug_fix_agent
    from agentic_framework.agents.tech_review_agent import tech_review_agent

    # 1. Built-in agents expose enterprise tools
    feat_tools = {t["name"] for t in feature_dev_agent.get_tool_declarations()}
    bug_tools = {t["name"] for t in bug_fix_agent.get_tool_declarations()}
    rev_tools = {t["name"] for t in tech_review_agent.get_tool_declarations()}
    assert "github_workflow" in feat_tools
    assert "slack_send_message" in bug_tools
    assert "jira_get_issue" in rev_tools

    # 2. Outbound guardrail blocks leaking secrets before HITL or HTTP calls
    blocked = tool_registry.get("slack_send_message").func(
        text="Here is the token sk-1234567890abcdef1234567890"
    )
    assert "Security Guardrail Blocked" in blocked

    # 3. MCPServer returns -32602 for unexpected arguments and isError=True on failure strings
    server = MCPServer()
    bad_params_resp = server.handle_request({
        "id": 10,
        "method": "tools/call",
        "params": {"name": "jira_get_issue", "arguments": {"unknown_arg": "x"}},
    })
    assert bad_params_resp["error"]["code"] == -32602

    with patch("agentic_framework.mcp.tools.hitl_manager.request_approval", return_value=HITLDecision.APPROVE), \
         patch("agentic_framework.mcp.integrations.slack_tool.slack_integration.send_message", return_value="❌ Failed"):
        err_resp = server.handle_request({
            "id": 11,
            "method": "tools/call",
            "params": {"name": "slack_send_message", "arguments": {"text": "hello"}},
        })
        assert err_resp["result"]["isError"] is True


def test_singletons_read_dynamic_settings_and_base_agent_detects_emoji_errors(monkeypatch):
    from agentic_framework.config import settings
    from agentic_framework.mcp.integrations import jira_integration, gmail_integration, slack_integration
    from agentic_framework.agents.base import BaseAgent
    from agentic_framework.core.llm import LLMResponse, llm_client

    monkeypatch.setattr(settings, "JIRA_URL", "https://dynamic.atlassian.net")
    monkeypatch.setattr(settings, "JIRA_EMAIL", "dyn@example.com")
    monkeypatch.setattr(settings, "JIRA_API_TOKEN", "dyn-token")
    monkeypatch.setattr(settings, "GMAIL_USER", "dyn@gmail.com")
    monkeypatch.setattr(settings, "SLACK_BOT_TOKEN", "xoxb-dynamic")

    assert jira_integration.base_url == "https://dynamic.atlassian.net"
    assert jira_integration.api_token == "dyn-token"
    assert gmail_integration.user == "dyn@gmail.com"
    assert slack_integration.bot_token == "xoxb-dynamic"

    # BaseAgent marks tool responses starting with ❌ or ⚠️ as tool errors (lower confidence / HIGH risk)
    calls = 0

    def fake_chat(messages, tools=None, temperature=None, span_id=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            return LLMResponse(
                content="",
                tool_calls=[{"id": "c1", "name": "jira_get_issue", "arguments": {"issue_key": "BAD"}}],
            )
        return LLMResponse(content="Could not fetch Jira issue.")

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    agent = BaseAgent("TestAgent", "Tester", "System", allowed_tools=["jira_get_issue"])
    out = agent.run("Fetch Jira issue BAD")
    assert out["risk_level"] == "HIGH"
    assert out["confidence_score"] == 0.50

