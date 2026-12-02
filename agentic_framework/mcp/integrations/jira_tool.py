"""Jira Enterprise Integration Tool.

Automates updating Jira issue statuses, retrieving issue details,
and adding comments via Jira REST API v3 (with v2 fallback for Server/DC).
"""

import base64
import re
import urllib.parse
from typing import Dict, Any, Optional, Tuple
import httpx

from agentic_framework.config import settings


_JIRA_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*-\d+$")


class JiraIntegration:
    """Manages Jira issue transitions, comments, and inspection."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        email: Optional[str] = None,
        api_token: Optional[str] = None,
    ):
        self._base_url = base_url
        self._email = email
        self._api_token = api_token

    @property
    def base_url(self) -> str:
        return (self._base_url or settings.JIRA_URL or "").rstrip("/")

    @property
    def email(self) -> Optional[str]:
        return self._email or settings.JIRA_EMAIL

    @property
    def api_token(self) -> Optional[str]:
        return self._api_token or settings.JIRA_API_TOKEN

    def _get_headers(self) -> Dict[str, str]:
        """Generate Jira basic auth header (Email:Token)."""
        if not self.email or not self.api_token:
            raise ValueError(
                "Missing Jira credentials. Please set 'JIRA_EMAIL' and 'JIRA_API_TOKEN' in your .env file."
            )
        auth_str = f"{self.email}:{self.api_token}"
        encoded = base64.b64encode(auth_str.encode("utf-8")).decode("utf-8")
        return {
            "Authorization": f"Basic {encoded}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _ensure_configured(self) -> Optional[str]:
        if not self.base_url or not self.email or not self.api_token:
            return (
                "⚠️ Jira not fully configured. Please set 'JIRA_URL', 'JIRA_EMAIL', "
                "and 'JIRA_API_TOKEN' in your .env file."
            )
        return None

    @staticmethod
    def _validate_issue_key(issue_key: str) -> Tuple[Optional[str], Optional[str]]:
        key = (issue_key or "").strip()
        if not key:
            return None, "Error: 'issue_key' is required."
        if not _JIRA_KEY_RE.match(key):
            return None, f"Error: Invalid Jira issue key format '{key}' (expected e.g. 'PROJ-123')."
        return urllib.parse.quote(key, safe=""), None

    def get_issue(self, issue_key: str) -> str:
        """Fetch current summary, status, and details of a Jira ticket."""
        err = self._ensure_configured()
        if err:
            return err

        encoded_key, key_err = self._validate_issue_key(issue_key)
        if key_err or not encoded_key:
            return key_err or "Error: Invalid issue key."

        try:
            with httpx.Client(timeout=30.0) as client:
                headers = self._get_headers()
                endpoint = f"{self.base_url}/rest/api/3/issue/{encoded_key}"
                resp = client.get(endpoint, headers=headers)
                if resp.status_code == 404:
                    # Fallback to REST API v2 for older Jira Server/Data Center
                    v2_resp = client.get(f"{self.base_url}/rest/api/2/issue/{encoded_key}", headers=headers)
                    if v2_resp.status_code == 200:
                        resp = v2_resp
                    else:
                        return f"❌ Jira issue '{issue_key.strip()}' not found."
                if resp.status_code != 200:
                    return f"❌ Jira API error ({resp.status_code}): {resp.text}"

                data = resp.json()
                fields = data.get("fields", {})
                summary = fields.get("summary", "No summary")
                status = (fields.get("status") or {}).get("name", "Unknown")
                priority = (fields.get("priority") or {}).get("name", "None")
                assignee = (fields.get("assignee") or {}).get("displayName", "Unassigned")
                issue_type = (fields.get("issuetype") or {}).get("name", "Issue")

                return (
                    f"📋 **Jira Issue {data.get('key')}** [{issue_type}]\n"
                    f"• **Summary:** {summary}\n"
                    f"• **Status:** {status}\n"
                    f"• **Assignee:** {assignee}\n"
                    f"• **Priority:** {priority}\n"
                    f"• **Link:** {self.base_url}/browse/{data.get('key')}"
                )
        except Exception as e:
            return f"❌ Failed to connect to Jira at {self.base_url}: {e}"

    def update_status(
        self,
        issue_key: str,
        target_status: str = "",
        comment: Optional[str] = None,
        status_name: Optional[str] = None,
    ) -> str:
        """Dynamically transition a Jira issue to a new status (e.g. 'In Review', 'Done')."""
        err = self._ensure_configured()
        if err:
            return err

        resolved_status = (target_status or status_name or "").strip()
        if not resolved_status:
            return "Error: Missing required argument 'target_status'."

        encoded_key, key_err = self._validate_issue_key(issue_key)
        if key_err or not encoded_key:
            return key_err or "Error: Invalid issue key."
        key = issue_key.strip()

        try:
            with httpx.Client(timeout=30.0) as client:
                headers = self._get_headers()
                api_version = "3"
                transitions_url = f"{self.base_url}/rest/api/3/issue/{encoded_key}/transitions"

                # 1. Fetch available workflow transitions for this issue (with v2 fallback)
                get_resp = client.get(transitions_url, headers=headers)
                if get_resp.status_code == 404:
                    v2_url = f"{self.base_url}/rest/api/2/issue/{encoded_key}/transitions"
                    v2_resp = client.get(v2_url, headers=headers)
                    if v2_resp.status_code == 200:
                        api_version = "2"
                        transitions_url = v2_url
                        get_resp = v2_resp
                    else:
                        return f"❌ Jira issue '{key}' not found."
                if get_resp.status_code != 200:
                    return f"❌ Failed to fetch available transitions ({get_resp.status_code}): {get_resp.text}"

                transitions = get_resp.json().get("transitions", [])
                if not transitions:
                    return f"⚠️ No transitions currently available for issue '{key}'."

                # 2. Match target status: prefer exact match over substring match
                matched_id = None
                matched_name = None
                target_clean = resolved_status.lower()

                for t in transitions:
                    t_name = t.get("name", "")
                    to_status = (t.get("to") or {}).get("name", "")
                    if target_clean == t_name.lower() or target_clean == to_status.lower():
                        matched_id = t.get("id")
                        matched_name = to_status or t_name
                        break

                if not matched_id:
                    for t in transitions:
                        t_name = t.get("name", "")
                        to_status = (t.get("to") or {}).get("name", "")
                        if target_clean in t_name.lower() or target_clean in to_status.lower():
                            matched_id = t.get("id")
                            matched_name = to_status or t_name
                            break

                if not matched_id:
                    available = [
                        f"'{t.get('name')}' -> '{(t.get('to') or {}).get('name', '')}'"
                        for t in transitions
                    ]
                    return (
                        f"⚠️ Status '{resolved_status}' is not a valid transition for '{key}'.\n"
                        f"Available transitions right now: {', '.join(available)}"
                    )

                # 3. Post transition
                post_payload = {"transition": {"id": matched_id}}
                post_resp = client.post(transitions_url, headers=headers, json=post_payload)

                if post_resp.status_code in (204, 200):
                    comment_info = ""
                    if comment:
                        c_res = self._post_comment(client, headers, encoded_key, key, comment, prefer_v2=(api_version == "2"))
                        comment_info = f"\n• {c_res}"
                    return f"✅ Successfully updated Jira issue '{key}' status to: **{matched_name}**{comment_info}"

                return f"❌ Failed to transition Jira issue ({post_resp.status_code}): {post_resp.text}"

        except Exception as e:
            return f"❌ Failed to update Jira status: {e}"

    def _post_comment(
        self,
        client: httpx.Client,
        headers: Dict[str, str],
        encoded_key: str,
        display_key: str,
        comment: str,
        prefer_v2: bool = False,
    ) -> str:
        """Post a comment using Jira Cloud ADF (v3) or plain text (v2)."""
        adf_payload = {
            "body": {
                "type": "doc",
                "version": 1,
                "content": [
                    {
                        "type": "paragraph",
                        "content": [{"type": "text", "text": comment}],
                    }
                ],
            }
        }
        v2_payload = {"body": comment}

        if prefer_v2:
            resp = client.post(f"{self.base_url}/rest/api/2/issue/{encoded_key}/comment", headers=headers, json=v2_payload)
        else:
            resp = client.post(f"{self.base_url}/rest/api/3/issue/{encoded_key}/comment", headers=headers, json=adf_payload)
            if resp.status_code in (400, 404):
                resp = client.post(f"{self.base_url}/rest/api/2/issue/{encoded_key}/comment", headers=headers, json=v2_payload)

        if resp.status_code in (201, 200):
            return f"✅ Comment successfully added to Jira issue '{display_key}'."
        return f"❌ Failed to post comment to Jira ({resp.status_code}): {resp.text}"

    def add_comment(self, issue_key: str, comment: str) -> str:
        """Add a comment to a Jira issue."""
        err = self._ensure_configured()
        if err:
            return err

        encoded_key, key_err = self._validate_issue_key(issue_key)
        if key_err or not encoded_key:
            return key_err or "Error: Invalid issue key."

        if not (comment or "").strip():
            return "Error: 'comment' cannot be empty."

        try:
            with httpx.Client(timeout=30.0) as client:
                headers = self._get_headers()
                return self._post_comment(client, headers, encoded_key, issue_key.strip(), comment)
        except Exception as e:
            return f"❌ Failed to add comment to Jira: {e}"


jira_integration = JiraIntegration()
