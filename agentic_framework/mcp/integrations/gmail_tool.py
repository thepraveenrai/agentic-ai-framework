"""Gmail Enterprise Integration Tool.

Automates sending new emails and replying to existing email threads
using secure SMTP (TLS on 587 or SSL on 465) with Gmail App Passwords.
"""

import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from typing import Optional, List, Union
from agentic_framework.config import settings


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class GmailIntegration:
    """Manages composing and sending emails and threaded replies."""

    def __init__(
        self,
        user: Optional[str] = None,
        app_password: Optional[str] = None,
        smtp_host: Optional[str] = None,
        smtp_port: Optional[int] = None,
    ):
        self._user = user
        self._app_password = app_password
        self._smtp_host = smtp_host
        self._smtp_port = smtp_port

    @property
    def user(self) -> Optional[str]:
        return self._user or settings.GMAIL_USER

    @property
    def app_password(self) -> Optional[str]:
        return self._app_password or settings.GMAIL_APP_PASSWORD

    @property
    def smtp_host(self) -> str:
        return self._smtp_host or settings.GMAIL_SMTP_HOST or "smtp.gmail.com"

    @property
    def smtp_port(self) -> int:
        return int(self._smtp_port or settings.GMAIL_SMTP_PORT or 587)

    def _ensure_configured(self) -> Optional[str]:
        if not self.user or not self.app_password:
            return (
                "⚠️ Gmail not configured. Please set 'GMAIL_USER' and 'GMAIL_APP_PASSWORD' "
                "(16-character App Password from Google Account Security) in your .env file."
            )
        return None

    @staticmethod
    def _parse_addresses(addr_input: Optional[Union[str, List[str]]]) -> List[str]:
        if not addr_input:
            return []
        raw_items = addr_input if isinstance(addr_input, list) else str(addr_input).split(",")
        return [str(e).strip() for e in raw_items if str(e).strip()]

    def send_email(
        self,
        to_email: Union[str, List[str]],
        subject: str,
        body: str,
        cc: Optional[Union[str, List[str]]] = None,
        is_html: bool = False,
        in_reply_to: Optional[str] = None,
        references: Optional[str] = None,
    ) -> str:
        """Send an email or threaded reply via SMTP (TLS 587 or SSL 465)."""
        err = self._ensure_configured()
        if err or not self.user or not self.app_password:
            return err or (
                "⚠️ Gmail not configured. Please set 'GMAIL_USER' and 'GMAIL_APP_PASSWORD' "
                "(16-character App Password from Google Account Security) in your .env file."
            )

        user = self.user.strip()
        app_password = self.app_password

        recipients = self._parse_addresses(to_email)
        if not recipients:
            return "Error: 'to_email' must specify at least one valid recipient address."

        cc_list = self._parse_addresses(cc)
        for addr in recipients + cc_list:
            if not _EMAIL_RE.match(addr):
                return f"Error: Invalid email address format '{addr}'."

        if not (subject or "").strip():
            return "Error: 'subject' cannot be empty."
        if body is None or not str(body).strip():
            return "Error: 'body' cannot be empty."

        # Build MIME Message
        msg = MIMEMultipart("alternative")
        msg["From"] = user
        msg["To"] = ", ".join(recipients)
        msg["Subject"] = subject.strip()
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=user.split("@")[-1] if "@" in user else None)
        if cc_list:
            msg["Cc"] = ", ".join(cc_list)

        # Threading headers for replies
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to.strip()
        if references:
            msg["References"] = references.strip()

        mime_type = "html" if is_html else "plain"
        msg.attach(MIMEText(str(body), mime_type, "utf-8"))

        all_targets = recipients + cc_list

        try:
            port = self.smtp_port
            if port == 465:
                with smtplib.SMTP_SSL(self.smtp_host, port, timeout=25.0) as server:
                    server.ehlo()
                    server.login(user, app_password)
                    server.sendmail(user, all_targets, msg.as_string())
            else:
                with smtplib.SMTP(self.smtp_host, port, timeout=25.0) as server:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                    server.login(user, app_password)
                    server.sendmail(user, all_targets, msg.as_string())

            dest_str = ", ".join(recipients)
            return f"📧 Successfully sent email to '{dest_str}' with subject: '{msg['Subject']}'"

        except smtplib.SMTPAuthenticationError:
            return (
                "❌ Gmail SMTP Authentication Error: Invalid credentials. "
                "Ensure GMAIL_USER is your address and GMAIL_APP_PASSWORD is a generated 16-character App Password."
            )
        except Exception as e:
            return f"❌ Failed to send email via SMTP ({self.smtp_host}:{self.smtp_port}): {e}"

    def reply_email(
        self,
        to_email: str,
        subject: str,
        body: str,
        in_reply_to: Optional[str] = None,
        references: Optional[str] = None,
        message_id: Optional[str] = None,
        cc: Optional[Union[str, List[str]]] = None,
        is_html: bool = False,
    ) -> str:
        """Reply to an existing email thread setting In-Reply-To and Re: subject."""
        clean_subj = (subject or "").strip()
        if not clean_subj:
            return "Error: 'subject' cannot be empty."
        if not clean_subj.lower().startswith("re:"):
            clean_subj = f"Re: {clean_subj}"

        reply_id = in_reply_to or message_id
        ref_id = references or reply_id
        return self.send_email(
            to_email=to_email,
            subject=clean_subj,
            body=body,
            cc=cc,
            is_html=is_html,
            in_reply_to=reply_id,
            references=ref_id,
        )


gmail_integration = GmailIntegration()
