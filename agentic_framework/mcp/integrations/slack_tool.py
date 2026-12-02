"""Slack Enterprise Integration Tool.

Automates sending messages, editing messages, and deleting messages
in Slack channels or threads via Slack Web API.
"""

import re
from typing import Dict, Any, Optional
import httpx

from agentic_framework.config import settings
from agentic_framework.observability.logger import logger


_SLACK_CHANNEL_ID_RE = re.compile(r"^[CGD][A-Z0-9]{8,}$")


class SlackIntegration:
    """Manages Slack chat operations (send, edit, delete)."""

    SLACK_API_BASE = "https://slack.com/api"

    def __init__(
        self,
        bot_token: Optional[str] = None,
        default_channel: Optional[str] = None,
    ):
        self._bot_token = bot_token
        self._default_channel = default_channel

    @property
    def bot_token(self) -> Optional[str]:
        return self._bot_token or settings.SLACK_BOT_TOKEN

    @property
    def default_channel(self) -> Optional[str]:
        return self._default_channel or settings.SLACK_DEFAULT_CHANNEL

    def _get_headers(self) -> Dict[str, str]:
        """Generate Slack authorization headers."""
        token = self.bot_token
        if not token:
            raise ValueError(
                "Missing Slack token. Please configure 'SLACK_BOT_TOKEN' in your .env file."
            )
        return {
            "Authorization": f"Bearer {token.strip()}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def _ensure_configured(self) -> Optional[str]:
        if not self.bot_token:
            return (
                "⚠️ Slack not configured. Please set 'SLACK_BOT_TOKEN' (e.g. xoxb-...) "
                "in your .env file."
            )
        return None

    @staticmethod
    def _parse_slack_response(resp: httpx.Response) -> Dict[str, Any]:
        """Safely parse Slack API JSON or surface HTTP errors."""
        try:
            data = resp.json()
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}

    def _resolve_channel_id(self, client: httpx.Client, target_channel: str) -> Optional[str]:
        """Resolve a #channel-name to its Channel ID (required by chat.update/chat.delete)."""
        chan = target_channel.strip()
        if _SLACK_CHANNEL_ID_RE.match(chan):
            return chan
        chan_name = chan.lstrip("#").lower()
        cursor: Optional[str] = None
        for _ in range(5):
            params: Dict[str, Any] = {"types": "public_channel,private_channel", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            resp = client.get(
                f"{self.SLACK_API_BASE}/conversations.list",
                params=params,
                headers=self._get_headers(),
            )
            data = self._parse_slack_response(resp)
            if not data.get("ok"):
                return None
            for c in data.get("channels", []):
                if str(c.get("name", "")).lower() == chan_name and c.get("id"):
                    return str(c["id"])
            cursor = (data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        return None

    def send_message(
        self,
        text: str,
        channel: Optional[str] = None,
        thread_ts: Optional[str] = None,
    ) -> str:
        """Send a message to a Slack channel or reply in a thread."""
        err = self._ensure_configured()
        if err:
            return err

        if not (text or "").strip():
            return "Error: 'text' cannot be empty."

        target_channel = channel or self.default_channel
        if not target_channel:
            return "⚠️ No Slack channel specified and SLACK_DEFAULT_CHANNEL is not set."

        endpoint = f"{self.SLACK_API_BASE}/chat.postMessage"
        payload: Dict[str, Any] = {
            "channel": target_channel.strip(),
            "text": text,
        }
        if thread_ts:
            payload["thread_ts"] = thread_ts.strip()

        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(endpoint, json=payload, headers=self._get_headers())
                data = self._parse_slack_response(resp)

                if not data.get("ok"):
                    error_msg = data.get("error", "Unknown Slack error")
                    logger.error(f"Slack postMessage failed: {error_msg}")
                    return f"❌ Failed to post Slack message: {error_msg}"

                ts = data.get("ts", "")
                chan = data.get("channel", target_channel)
                thread_info = f" (thread: {thread_ts})" if thread_ts else ""
                logger.info(f"Slack message posted to {chan} (ts: {ts})")
                return (
                    f"✅ Message sent successfully to Slack!\n"
                    f"- Channel: `{chan}`\n"
                    f"- Timestamp (ts): `{ts}`{thread_info}\n"
                    f"- Text: {text[:100]}..."
                )
        except Exception as exc:
            logger.error(f"Slack postMessage error: {exc}")
            return f"❌ Error sending Slack message: {str(exc)}"

    def edit_message(
        self,
        timestamp: str,
        text: str,
        channel: Optional[str] = None,
    ) -> str:
        """Edit an existing Slack message."""
        err = self._ensure_configured()
        if err:
            return err

        target_channel = channel or self.default_channel
        if not target_channel:
            return "⚠️ No Slack channel specified and SLACK_DEFAULT_CHANNEL is not set."

        if not (timestamp or "").strip():
            return "⚠️ Missing message timestamp 'ts' to edit."
        if not (text or "").strip():
            return "Error: 'text' cannot be empty."

        endpoint = f"{self.SLACK_API_BASE}/chat.update"

        try:
            with httpx.Client(timeout=30.0) as client:
                resolved_channel = self._resolve_channel_id(client, target_channel) or target_channel.strip()
                payload = {
                    "channel": resolved_channel,
                    "ts": timestamp.strip(),
                    "text": text,
                }
                resp = client.post(endpoint, json=payload, headers=self._get_headers())
                data = self._parse_slack_response(resp)

                if not data.get("ok"):
                    error_msg = data.get("error", "Unknown Slack error")
                    logger.error(f"Slack update failed: {error_msg}")
                    return f"❌ Failed to edit Slack message: {error_msg}"

                logger.info(f"Slack message {timestamp} updated in {resolved_channel}")
                return (
                    f"✅ Message updated successfully in Slack!\n"
                    f"- Channel: `{resolved_channel}`\n"
                    f"- Timestamp (ts): `{timestamp}`\n"
                    f"- New Text: {text[:100]}..."
                )
        except Exception as exc:
            logger.error(f"Slack update error: {exc}")
            return f"❌ Error editing Slack message: {str(exc)}"

    def delete_message(
        self,
        timestamp: str,
        channel: Optional[str] = None,
    ) -> str:
        """Delete an existing message in a Slack channel."""
        err = self._ensure_configured()
        if err:
            return err

        target_channel = channel or self.default_channel
        if not target_channel:
            return "⚠️ No Slack channel specified and SLACK_DEFAULT_CHANNEL is not set."

        if not (timestamp or "").strip():
            return "⚠️ Missing message timestamp 'ts' to delete."

        endpoint = f"{self.SLACK_API_BASE}/chat.delete"

        try:
            with httpx.Client(timeout=30.0) as client:
                resolved_channel = self._resolve_channel_id(client, target_channel) or target_channel.strip()
                payload = {
                    "channel": resolved_channel,
                    "ts": timestamp.strip(),
                }
                resp = client.post(endpoint, json=payload, headers=self._get_headers())
                data = self._parse_slack_response(resp)

                if not data.get("ok"):
                    error_msg = data.get("error", "Unknown Slack error")
                    logger.error(f"Slack delete failed: {error_msg}")
                    return f"❌ Failed to delete Slack message: {error_msg}"

                logger.info(f"Slack message {timestamp} deleted from {resolved_channel}")
                return (
                    f"✅ Message deleted successfully from Slack!\n"
                    f"- Channel: `{resolved_channel}`\n"
                    f"- Timestamp (ts): `{timestamp}`"
                )
        except Exception as exc:
            logger.error(f"Slack delete error: {exc}")
            return f"❌ Error deleting Slack message: {str(exc)}"


# Global singleton instance
slack_integration = SlackIntegration()
